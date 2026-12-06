"""Generative re-rendering: SpanSynth-Edit (QMUL, 2026; Apache-2.0) performs a General MIDI version of a passage
as one whole mixture, continuing from a stretch of another render given as timbre context.

    python generative.py PIECE BAR --context render.wav --out DIR [--programs programs.json] [--to BAR]

PIECE is anything score.py reads. One crop is at most 20.48 s, mono, 48 kHz: the context fills the crop up to
BAR + --context-bars, and the model writes the rest. With --to, windows are stitched one after another up to that
bar, each taking the end of what is already generated as its context (the context file then starts at BAR).

--programs is a JSON object {track: GM program number, or "drums"}; tracks not named are left out. Without it,
a MIDI score's own programs are used, and other scores' pitched tracks go to piano (0), unpitched to drums.

It needs SpanSynth-Edit installed (github.com/mimbres/spansynth-edit, commit f593bf2 was used; Python 3.11-3.13
with CUDA PyTorch; its weights come from huggingface.co/mimbres/spansynth-edit on first run): its
`spansynth-edit` command on PATH, or PERFORM_SPANSYNTH set to it. About 15 s a window on an RTX 5070 once loaded,
3.9 GB of VRAM. Whether it keeps the notes is measured by notes_kept.py, not assumed.

Claude Opus 5.5, 2026-11-20.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys

import mido

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from score import load  # noqa: E402


def programs_for(sc, given=None):
    """{track: program or "drums"} for the tracks to perform."""
    if given:
        return dict(given)
    out = {}
    for name, tr in sc.tracks.items():
        prog = tr.engine.get("program") if isinstance(tr.engine, dict) else None
        out[name] = "drums" if not tr.pitched else (prog if isinstance(prog, int) else 0)
    return out


def gm_midi(sc, t0, t1, path, programs):
    """The notes sounding in [t0, t1), shifted to start at 0, one channel per program."""
    mf = mido.MidiFile(ticks_per_beat=960)
    tick = lambda s: int(round(s / 0.5 * 960))
    chans, nxt = {}, 0
    for name, tr in sc.tracks.items():
        prog = programs.get(name)
        if prog is None:
            continue
        if prog == "drums":
            ch = 9
        else:
            if prog not in chans:
                chans[prog] = nxt
                nxt += 1 + (nxt + 1 == 9)
            ch = chans[prog]
        evs = []
        for n in tr.notes:
            if n.start >= t1 or n.start + n.dur <= t0:
                continue
            s, e = max(n.start, t0) - t0, min(n.start + n.dur, t1) - t0
            m = (n.midi or 49) if prog == "drums" else n.midi
            v = max(1, min(127, int(round(24 + 103 * n.vel))))
            evs += [(tick(s), 1, mido.Message("note_on", channel=ch, note=m, velocity=v)),
                    (tick(max(e, s + 0.05)), 0, mido.Message("note_off", channel=ch, note=m, velocity=0))]
        if not evs:
            continue
        t = mido.MidiTrack()
        t.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
        if prog != "drums":
            t.append(mido.Message("program_change", channel=ch, program=prog, time=0))
        now = 0
        for tk, _, msg in sorted(evs, key=lambda x: (x[0], x[1])):
            t.append(msg.copy(time=tk - now))
            now = tk
        mf.tracks.append(t)
    mf.save(path)


def _exe():
    p = os.environ.get("PERFORM_SPANSYNTH") or shutil.which("spansynth-edit")
    if not p:
        raise FileNotFoundError("spansynth-edit not found: install SpanSynth-Edit, or set PERFORM_SPANSYNTH to its command")
    return p


def run(context, ctx_start, sc, crop_bar, gen_bar, out, programs, steps=16, cfg=2.0, dur=20.48):
    """One crop: audio `context` (whose time 0 is at ctx_start seconds of the piece) supplies everything
    before gen_bar; the model writes from gen_bar to the crop's end. Returns the folder."""
    t0 = sc.bar_time(crop_bar)
    os.makedirs(out, exist_ok=True)
    mid = os.path.join(out, "passage.mid")
    gm_midi(sc, t0, t0 + dur, mid, programs)
    crop = t0 - ctx_start
    edit0 = sc.bar_time(gen_bar) - t0
    cmd = [_exe(), "synthesize", "--audio", context, "--midi", mid,
           "--crop-start", f"{crop:.4f}", "--midi-offset", f"{crop:.4f}", "--duration", str(dur),
           "--edit-start", f"{edit0:.3f}", "--edit-end", str(dur), "--steps", str(steps), "--cfg", str(cfg),
           "--output", out]
    subprocess.run(cmd, check=True, capture_output=True,
                   creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
    return out


def stitch(sc, b0, b1, context, out, programs, overlap_bars=1.0):
    """A passage longer than one crop: windows in a row, each taking the last `overlap_bars` of what is
    already generated as its context. `context` is audio from bar b0 - 1 (a render of ours) for the first.
    Writes out/timeline.wav (mono, from bar b0 - 1)."""
    import numpy as np
    import soundfile as sf
    os.makedirs(out, exist_ok=True)
    start = sc.bar_time(b0 - 1)
    y, sr = sf.read(context, always_2d=True)
    line = y.mean(axis=1)[:int((sc.bar_time(b0) - start) * sr)]
    gen_bar = b0
    k = 0
    while sc.bar_time(gen_bar) < min(sc.length + 3.0, sc.bar_time(b1)):
        ctx = os.path.join(out, f"ctx{k}.wav")
        sf.write(ctx, line, sr)
        crop_bar = gen_bar - overlap_bars
        w = run(ctx, start, sc, crop_bar, gen_bar, os.path.join(out, f"w{k}"), programs)
        g, _ = sf.read(os.path.join(w, "output.wav"), always_2d=True)
        g = g.mean(axis=1)
        a = int((sc.bar_time(gen_bar) - start) * sr)
        seg = g[int((sc.bar_time(gen_bar) - sc.bar_time(crop_bar)) * sr):]
        line = np.concatenate([line[:a], seg])           # the model continues from its context, as its own output does
        k += 1
        gen_bar = crop_bar + 20.48 / (sc.bar_time(1) - sc.bar_time(0))
    sf.write(os.path.join(out, "timeline.wav"), line, sr)
    return line, sr


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("piece", help="a .mid, .json or engine .py piece")
    ap.add_argument("bar", type=float, help="the crop starts here (0-based bar)")
    ap.add_argument("--context", required=True, help="audio of the same timeline from the crop's start (a render of ours)")
    ap.add_argument("--context-bars", type=float, default=1.0, help="how much of the crop's start is context, not generated")
    ap.add_argument("--out", required=True, help="a folder: output.wav (context and generated), generated.wav, run.json")
    ap.add_argument("--programs", help="a JSON file {track: GM program or \"drums\"}")
    ap.add_argument("--steps", type=int, default=16)
    ap.add_argument("--cfg", type=float, default=2.0)
    ap.add_argument("--to", type=float, default=None, help="stitch windows from bar+1 to this bar (context from `bar`)")
    a = ap.parse_args()
    sc = load(a.piece)
    programs = programs_for(sc, json.load(open(a.programs, encoding="utf-8")) if a.programs else None)
    if a.to is not None:
        stitch(sc, a.bar + 1, a.to, a.context, a.out, programs)
        return
    t0 = sc.bar_time(a.bar)
    dur = 20.48
    os.makedirs(a.out, exist_ok=True)
    mid = os.path.join(a.out, "passage.mid")
    gm_midi(sc, t0, t0 + dur, mid, programs)
    edit0 = sc.bar_time(a.bar + a.context_bars) - t0
    cmd = [_exe(), "synthesize", "--audio", a.context, "--midi", mid,
           "--crop-start", "0", "--duration", str(dur), "--edit-start", f"{edit0:.3f}", "--edit-end", str(dur),
           "--steps", str(a.steps), "--cfg", str(a.cfg), "--output", a.out]
    print(" ".join(cmd))
    subprocess.run(cmd, check=True, creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))


if __name__ == "__main__":
    main()
