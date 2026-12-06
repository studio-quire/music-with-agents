"""The performer's render: each part made dry by its own player, placed in a room, mixed, mastered.

    python render.py PIECE PLAN [--from BAR --to BAR --tail S] [--out file.mp3] [--lufs -16] [--variant NAME]
                     [--glimpse] [--wav] [--stems DIR] [--cache DIR]

PIECE is anything score.py reads (MIDI, a score JSON, an engine.py script). PLAN is a Python file saying who plays
each track and where they stand; it is imported with this folder on the path, so it can `from players import ...`.
What a plan defines:

    parts(sc)        required: a list of players.Part, each a player (SFZ, Sing, Bowed, Synth...) and a place
    hall()           optional: the room's impulse response (hall.load_ir(path)); default a synthetic hall
    WET              optional: how loud the room is against the direct sound (default 0.35)
    ROOMS            optional: {name: (ir loader, wet)} for parts in more than one place, the first the default;
                     a part's place names its own with room=...
    CUT              optional: (bar, {part names}): those parts and their room's answer stop dead at that bar
    MASTER           optional: a function (mix, a0, sc) -> mix, the plan's own processing of the whole mix
    PREROLL, TAIL    optional: seconds rendered before a window (so notes already sounding carry their tails into
                     it) and after the piece's end (default 4 and 4)

--variant sets PERFORM_VARIANT before the plan is imported, for plans that offer more than one route. --cache keeps
each part's dry render in a folder, so re-balancing is only a re-mix (clear it when a player's settings change).
--stems writes each part as placed (its own room included) to a folder, for the listener or the mix tools.

Claude Opus 5.5, 2026-11-20.
"""
import argparse
import importlib.util
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import clip  # noqa: E402
import glimpse  # noqa: E402
import hall as hall_mod  # noqa: E402
from score import load  # noqa: E402

SR = 48000


def master(x):
    """A high-pass at 25 Hz; loudness and the limiter are applied where the file is written (clip.save_mp3)."""
    import scipy.signal as sig
    return sig.sosfilt(sig.butter(2, 25 / (SR / 2), "high", output="sos"), x, axis=0).astype(np.float32)


def _gate(t, n, fade=0.004):
    """1 until t seconds, then down to 0 over `fade` (a cut, not a fade-out)."""
    g = np.ones(n, np.float32)
    i = int(max(0.0, t) * SR)
    f = int(fade * SR)
    g[i:i + f] = np.linspace(1, 0, f)[:max(0, min(f, n - i))]
    g[i + f:] = 0
    return g


def load_plan(path, variant=None):
    if variant is not None:
        os.environ["PERFORM_VARIANT"] = variant
    path = os.path.abspath(path)
    sys.path.insert(0, os.path.dirname(path))
    spec = importlib.util.spec_from_file_location("plan_" + os.path.splitext(os.path.basename(path))[0], path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def perform(sc, plan, t0=0.0, t1=None, cache=None, report=True):
    """Render [t0, t1) of a score (seconds) by a plan (a module, or a path to one).
    Returns (mix, {part: placed stem}), both starting at t0."""
    if isinstance(plan, str):
        plan = load_plan(plan)
    if isinstance(sc, str):
        sc = load(sc)
    tail = getattr(plan, "TAIL", 4.0)
    t1 = sc.length + tail if t1 is None else t1
    pre = getattr(plan, "PREROLL", 4.0)      # notes already sounding carry their own tails into the window
    a0 = max(0.0, t0 - pre)
    rooms = getattr(plan, "ROOMS", None) or {"": (getattr(plan, "hall", None) or hall_mod.synthetic_ir,
                                                  getattr(plan, "WET", 0.35))}
    first = next(iter(rooms))
    irs = {}
    # CUT = (bar, part names): those parts stop dead there, their room's answer with them, so they get a room
    # of their own whose whole output is gated (the same IR: one space, heard as one)
    cut_bar, cut_names = getattr(plan, "CUT", (None, ()))
    halls = {}

    def hall_for(room, cut):
        if room not in irs:
            irs[room] = rooms[room][0]()
        if (room, cut) not in halls:
            halls[(room, cut)] = hall_mod.Hall(irs[room], wet=rooms[room][1])
        return halls[(room, cut)]

    placed = {}
    for part in plan.parts(sc):
        t = time.time()
        y = part.render(sc, a0, t1, cache)   # dry, stereo or mono, starting at a0
        if y is None:
            continue
        place = dict(part.place)
        h = hall_for(place.pop("room", first), part.name in cut_names)
        before = len(h.parts)
        h.place(y, **place)
        st, wet, pan = h.parts[before]
        placed[part.name] = st
        if report:
            print(f"  {part.name:16s} {time.time() - t:5.1f} s")
    if not halls:
        raise ValueError("the plan's parts played nothing in this stretch")
    mix = np.zeros((1, 2), np.float32)
    for (room, cut), h in halls.items():
        m2 = h.mix()
        if cut:
            m2 = m2 * _gate(sc.bar_time(cut_bar) - a0, len(m2))[:, None]
        n = max(len(mix), len(m2))
        mix = np.pad(mix, ((0, n - len(mix)), (0, 0))) + np.pad(m2, ((0, n - len(m2)), (0, 0)))
    if cut_names:
        gate = _gate(sc.bar_time(cut_bar) - a0, max(len(v) for v in placed.values()))
        for k in cut_names:
            if k in placed:
                placed[k] = placed[k] * gate[:len(placed[k]), None]
    if getattr(plan, "MASTER", None):         # the plan's own processing of the whole mix (tone, mostly)
        mix = plan.MASTER(mix, a0, sc)        # the mix starts at a0 seconds into the piece
    cut = int((t0 - a0) * SR)
    mix = mix[cut:cut + int((t1 - t0) * SR)]
    placed = {k: np.pad(v[cut:cut + len(mix)], ((0, max(0, len(mix) - len(v[cut:cut + len(mix)]))), (0, 0)))
              for k, v in placed.items()}
    return mix, placed


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("piece", help="a .mid, .json or engine .py piece")
    ap.add_argument("plan", help="a performance plan (.py)")
    ap.add_argument("--from", dest="b0", type=float, default=None, help="first bar (0-based)")
    ap.add_argument("--to", dest="b1", type=float, default=None, help="bar to stop at")
    ap.add_argument("--tail", type=float, default=0.0, help="seconds kept after --to")
    ap.add_argument("--out", default=None, help="mp3 to write (default out/<name>.mp3)")
    ap.add_argument("--lufs", type=float, default=-16.0, help="integrated loudness of the result")
    ap.add_argument("--variant", default=None, help="sets PERFORM_VARIANT for the plan")
    ap.add_argument("--glimpse", action="store_true", help="print each part's glimpse share")
    ap.add_argument("--wav", action="store_true", help="also keep a 16-bit WAV beside the mp3")
    ap.add_argument("--stems", default=None, help="folder to write each placed part to, as WAV")
    ap.add_argument("--cache", default=None, help="folder to keep each part's dry render in between runs")
    a = ap.parse_args()
    plan = load_plan(a.plan, a.variant)
    sc = load(a.piece)
    t0 = sc.bar_time(a.b0) if a.b0 is not None else 0.0
    t1 = sc.bar_time(a.b1) + a.tail if a.b1 is not None else None
    mix, placed = perform(sc, plan, t0, t1, a.cache)
    if a.glimpse:
        glimpse.report(placed)
    if a.stems:
        import soundfile as sf
        os.makedirs(a.stems, exist_ok=True)
        for k, v in placed.items():
            sf.write(os.path.join(a.stems, k.replace("/", "-").replace(" ", "_") + ".wav"), v, SR, subtype="FLOAT")
    out = a.out or os.path.join("out", f"{sc.name}.mp3")
    whole = a.b0 is None and a.b1 is None
    y = master(mix)
    y = clip.cut(y, SR, 0, len(y) / SR, fade_in=0.0 if whole else 0.4, fade_out=3.0 if whole else 2.5)
    clip.save_mp3(y, SR, out, a.lufs, wav=os.path.splitext(out)[0] + ".wav" if a.wav else None)
    print(f"{out}: {len(y) / SR:.1f} s")


if __name__ == "__main__":
    main()
