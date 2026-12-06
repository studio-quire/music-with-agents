"""The listening room from the command line: snapshot a piece for it, read the marks made on it, write your own.

  python room.py export PIECE AUDIO [--name walk] [--title "A Short Walk"] [--label "after the first marks"]
  python room.py versions [name]
  python room.py read walk [--version v2|all] [--by listener|others|all|"<name>"] [--id ID] [--notes] [--no-pictures]
  python room.py mark walk --by composer (--at 3:2 | --span 3-4 | --whole | --link 1-2 7:3)
                           [--version v2] [--tracks tune,bass] [--pitch E5|C5-A5] "words"
  python room.py edit ID --piece walk "new words"      python room.py delete ID --piece walk

PIECE is the notes: a MIDI file, a score JSON ({"bpm": 96, "tracks": {"tune": {"notes": [[start_s, dur_s, midi,
vel_0_to_1], ...]}}}, with optional "title", "bar_starts", "sections", "grid" and per track "label" and "pitched"),
or a script for perform/engine.py (which is imported and run). AUDIO is that piece rendered, in anything ffmpeg
reads; a wav or flac keeps sample 0 at sample 0. The room assumes one tempo throughout.

Places are as the app shows them: bars from 1, beats from 1, so 33 is the start of bar 33, 33:2 its second beat,
33:2+1/2 halfway through that beat; a span 33-36 runs from the start of bar 33 to the end of bar 36, and 33:3-35:2
to the end of beat 2 of bar 35.
"""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import lib  # noqa: E402

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

# ---------------------------------------------------------------- reading a piece

# engine.py's instruments that are drums or effects, not pitches
DRUM_INST = {"kick", "snare", "clap", "hat", "crash", "tom", "timpani"}
EFFECT_INST = {"riser", "swell", "impact", "gust"}
UNPITCHED = {"kick", "snare", "clap", "chh", "ohh", "ride", "crash", "tom", "riser", "swell", "impact", "gust", "drums"}
GM_DRUMS = {35: "kick", 36: "kick", 37: "side stick", 38: "snare", 39: "clap", 40: "snare", 41: "low tom",
            42: "closed hi-hat", 43: "low tom", 44: "pedal hi-hat", 45: "mid tom", 46: "open hi-hat", 47: "mid tom",
            48: "high tom", 49: "crash", 50: "high tom", 51: "ride", 52: "china", 53: "ride bell", 54: "tambourine",
            55: "splash", 56: "cowbell", 57: "crash", 59: "ride"}
# drum lanes from the top down, cymbals over the kick
LANE_ORDER = ["crash", "splash", "china", "ride", "ride bell", "ohh", "open hi-hat", "chh", "closed hi-hat",
              "pedal hi-hat", "snare", "side stick", "clap", "high tom", "mid tom", "low tom", "tom", "timp", "kick"]
LABELS = {
    "piano": "piano", "ep": "electric piano", "pluck": "pluck", "pad": "pad", "gpad": "glass pad",
    "strings": "strings", "spicc": "short strings", "bass": "bass", "lead": "lead", "bell": "bell",
    "glass": "glass", "choir": "choir", "kick": "kick drum", "snare": "snare", "chh": "closed hi-hat",
    "ohh": "open hi-hat", "ride": "ride cymbal", "crash": "crash cymbal", "tom": "toms", "timp": "timpani",
    "clap": "clap", "riser": "riser", "swell": "swell", "impact": "impact", "gust": "gust",
}
# (colour, thickness, level) for tracks with these names, in drawing order (the first drawn furthest back)
DEFAULT_LOOK = {
    "pad": ((70, 110, 170), 3, 0.55), "gpad": ((70, 90, 130), 3, 0.5), "choir": ((150, 160, 210), 3, 0.6),
    "bass": ((90, 140, 230), 6, 0.9), "spicc": ((185, 170, 240), 4, 0.8), "pluck": ((130, 225, 200), 3, 0.85),
    "strings": ((245, 170, 190), 4, 0.9), "ep": ((150, 220, 235), 4, 0.9), "piano": ((240, 246, 255), 5, 1.0),
    "lead": ((255, 215, 140), 3, 0.8), "glass": ((225, 240, 255), 3, 1.0), "bell": ((255, 245, 200), 3, 1.0),
}
# for every other pitched track, in turn; none of them the marks' rose and amber or the playing blue
PALETTE = [(240, 246, 255), (130, 225, 200), (255, 215, 140), (185, 170, 240), (150, 220, 235), (245, 170, 190),
           (90, 140, 230), (200, 235, 150), (225, 190, 255), (160, 200, 255)]
DEFAULT_DRUMS = {
    "kick": (0, 5, (235, 240, 255)), "snare": (0, 4, (255, 225, 205)), "chh": (0, 1.5, (190, 215, 235)),
    "ohh": (0, 2, (200, 225, 240)), "ride": (0, 1.5, (255, 235, 190)), "tom": (0, 3, (220, 200, 240)),
    "crash": (0, 3, (255, 250, 230)), "timp": (0, 4, (160, 175, 215)), "clap": (0, 3, (250, 215, 215)),
}
for _gm, _as in {"closed hi-hat": "chh", "pedal hi-hat": "chh", "open hi-hat": "ohh", "ride bell": "ride",
                 "splash": "crash", "china": "crash", "side stick": "snare", "low tom": "tom", "mid tom": "tom",
                 "high tom": "tom"}.items():
    DEFAULT_DRUMS[_gm] = DEFAULT_DRUMS[_as]
EFFECT_COLOUR = (200, 210, 235)


def piece(name, title, bpm, tracks, bar_lens=(), grid=None, sections=None, look=None, drums=None, labels=None):
    """What every reader returns. tracks: [(name, kind, inst, [[pos16, dur16, midi, vel], ...])], kind pitched, drum
    or effect; bar_lens: the written bars' lengths in sixteenths (bars of 16 after them)."""
    return {"name": name, "title": title, "bpm": float(bpm), "tracks": [t for t in tracks if t[3]],
            "bar_lens": list(bar_lens), "grid": grid or {"beats": 4, "sub": 4},
            "sections": sections or [[0, ""]], "look": look or {}, "drums": drums or {}, "labels": labels or {}}


def drum_lanes(track, notes, alone):
    """An unpitched track holding several drums (a MIDI drum channel) as one lane per drum, by General MIDI's
    names; a track with only one note number stays one lane."""
    if len({n[2] for n in notes}) <= 1:
        return [(track, "drum", "drums", notes)]
    by = {}
    for n in notes:
        by.setdefault(GM_DRUMS.get(n[2], f"drum {n[2]}"), []).append(n)
    order = sorted(by, key=lambda k: LANE_ORDER.index(k) if k in LANE_ORDER else len(LANE_ORDER))
    return [(k if alone else f"{track} {k}", "drum", "drums", by[k]) for k in order]


def one_tempo(bpms, what):
    """The piece's one tempo, or a stop: the picture and every bar and beat assume one."""
    if bpms and max(bpms) - min(bpms) > 0.05:
        sys.exit(f"{what} changes tempo ({min(bpms):.1f} to {max(bpms):.1f} bpm); the room assumes one tempo "
                 f"throughout, so export a version at one tempo")
    return bpms[0] if bpms else 120.0


def read_midi(path, stem):
    import mido
    mf = mido.MidiFile(path, clip=True)
    per16 = mf.ticks_per_beat / 4
    tempos, sigs, marks, groups, title = [], [], [], {}, ""
    for ti, tr in enumerate(mf.tracks):
        tick, name, open_ = 0, "", {}
        for msg in tr:
            tick += msg.time
            if msg.type == "set_tempo":
                tempos.append((tick, 60e6 / msg.tempo))
            elif msg.type == "time_signature":
                sigs.append((tick, msg.numerator, msg.denominator))
            elif msg.type == "marker" and msg.text.strip():
                marks.append([round(tick / per16, 3), msg.text.strip()])
            elif msg.type == "track_name" and not name:
                name = msg.name.strip()
            elif msg.type == "note_on" and msg.velocity > 0:
                open_.setdefault((msg.channel, msg.note), []).append((tick, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                q = open_.get((msg.channel, msg.note))
                if q:
                    on, v = q.pop(0)
                    groups.setdefault((ti, msg.channel), {"notes": []})["notes"].append([round(on / per16, 4), round(max(tick - on, 1) / per16, 4), msg.note,
                                       round(v / 127, 3)])
        mine = [k for k in groups if k[0] == ti]
        if mf.type == 0 or (ti == 0 and not mine):
            title = name                # a single-track file's name, or a first track holding no notes
        for k in mine:
            base = name if name and mf.type != 0 else ("drums" if k[1] == 9 else f"track {ti + 1}")
            groups[k]["name"] = base + (f" ch{k[1] + 1}" if k[1] != 9 and (len(mine) > 1 or mf.type == 0) else "")
    bpm = round(one_tempo([b for _, b in sorted(tempos)], os.path.basename(path)), 4)
    sigs = sorted(sigs) or [(0, 4, 4)]
    if sigs[0][0] > 0:
        sigs.insert(0, (0, 4, 4))
    end = max((n[0] + n[1] for g in groups.values() for n in g["notes"]), default=0)
    lens, pos, si = [], 0.0, 0
    while pos < end - 1e-6:
        while si + 1 < len(sigs) and sigs[si + 1][0] / per16 <= pos + 1e-6:
            si += 1
        lens.append(sigs[si][1] * 16 / sigs[si][2])
        pos += lens[-1]
    # one beat length for the whole piece, from the first time signature: a dotted quarter in 6/8, 9/8 and 12/8
    n, d = sigs[0][1], sigs[0][2]
    beat16, sub = (6, 3) if d == 8 and n % 3 == 0 and n > 3 else (16 / d, 4 if d <= 4 else 2)
    grid = {"beats": round(n * 16 / d / beat16), "sub": sub, "beat16": beat16}
    pitched = [(k, g) for k, g in sorted(groups.items()) if k[1] != 9]
    drums = [(k, g) for k, g in sorted(groups.items()) if k[1] == 9]
    tracks, seen = [], set()
    for k, g in pitched + drums:
        nm, i = g["name"], 2
        while nm in seen:
            nm, i = f"{g['name']} {i}", i + 1
        seen.add(nm)
        if k[1] == 9:
            tracks += drum_lanes(nm, sorted(g["notes"]), len(drums) == 1)
        else:
            tracks.append((nm, "pitched", "", sorted(g["notes"])))
    return piece(stem, title or stem, bpm, tracks, lens, grid, sorted(marks) or None)


def read_json(path, stem):
    d = lib.read_json(path)
    if d.get("tempo") and len(d["tempo"]) > 1:
        one_tempo([60 / s / 4 for _, _, s in d["tempo"]], os.path.basename(path))
    bpm = float(d.get("bpm", 120))
    s16 = 60 / bpm / 4
    tracks, labels = [], {}
    unpitched = [n for n, t in d["tracks"].items() if not t.get("pitched", n not in UNPITCHED)]
    for name, t in d["tracks"].items():
        notes = sorted([round(x[0] / s16, 4), round(x[1] / s16, 4), int(x[2]), float(x[3]) if len(x) > 3 else 0.8]
                       for x in t["notes"])
        if t.get("label"):
            labels[name] = t["label"]
        if name in unpitched:
            tracks += drum_lanes(name, notes, len(unpitched) == 1)
        else:
            tracks.append((name, "pitched", t.get("inst", ""), notes))
    starts = d.get("bar_starts") or []
    lens = [b - a for a, b in zip(starts, starts[1:])]
    return piece(d.get("name") or stem, d.get("title") or stem, bpm, tracks, lens, d.get("grid"),
                 [[float(a), n] for a, n in d.get("sections", [])] or None, labels=labels)


def read_engine(path, stem):
    """A script for perform/engine.py: imported, its make() called, and what it placed on each track read back. Its
    `from engine import *` finds engine.py beside it or one folder up (perform/examples/ in this repository)."""
    path = os.path.abspath(path)
    sys.path[:0] = [os.path.dirname(path), os.path.dirname(os.path.dirname(path))]
    spec = importlib.util.spec_from_file_location("piece_" + stem.replace("-", "_"), path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    part = mod.make()
    grid = dict(getattr(mod, "GRID", {"beats": 4, "sub": 4}))
    grid.pop("key", None)
    short = {int(k): float(v) for k, v in (grid.pop("short_bars", None) or {}).items()}
    lens = [short.get(i, 16.0) for i in range(part.bars)]
    tracks = []
    for name, t in part.tracks.items():
        inst = t.inst.__name__
        kind = "drum" if inst in DRUM_INST else "effect" if inst in EFFECT_INST else "pitched"
        tracks.append((name, kind, inst, sorted([round(s, 4), round(d, 4), int(m), round(v, 3)]
                                                for s, d, m, v in t.events)))
    # SECTIONS count in bars of sixteen sixteenths
    sections = [[round(start * 16, 3), nm] for start, nm in getattr(mod, "SECTIONS", [])]
    return piece(getattr(mod, "NAME", stem), getattr(mod, "TITLE", None) or stem, part.bpm, tracks, lens, grid,
                 sections or None, getattr(mod, "LOOK", {}), getattr(mod, "DRUMS", {}), getattr(mod, "LABELS", {}))


def read_piece(path, name=None):
    stem = re.sub(r"[^a-z0-9_-]+", "-", (name or os.path.splitext(os.path.basename(path))[0]).lower()).strip("-")[:40]
    ext = os.path.splitext(path)[1].lower()
    reader = {".mid": read_midi, ".midi": read_midi, ".json": read_json, ".py": read_engine}.get(ext)
    if not reader:
        sys.exit(f"{path}: a .mid, .json or engine .py piece, please")
    p = reader(path, stem or "piece")
    if name:
        p["name"] = stem
    if not lib.PIECE_RE.match(p["name"]):
        sys.exit(f"{p['name']!r} won't do as a name: lowercase letters, digits, - and _ (--name)")
    return p


# ---------------------------------------------------------------- export

def envelope(audio, step=0.05, sr=8000):
    """The render's loudness every `step` seconds (for the overview strip), and its length."""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", audio, "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"],
                       capture_output=True)
    if r.returncode:
        sys.exit("ffmpeg couldn't read the audio: " + r.stderr.decode(errors="replace")[-800:])
    x = np.frombuffer(r.stdout, dtype=np.float32)
    hop = int(sr * step)
    m = len(x) // hop
    rms = np.sqrt((x[:m * hop].reshape(m, hop) ** 2).mean(axis=1))
    rms = rms / (rms.max() or 1)
    return {"step": step, "values": [round(float(v), 3) for v in rms ** 0.7]}, len(x) / sr


def export(path, audio, name=None, title=None, label=""):
    p = read_piece(path, name)
    piece_name, bpm = p["name"], p["bpm"]
    env, duration = envelope(audio)
    labels = {**LABELS, **p["labels"]}
    look = {**p["look"], **{k: v for k, v in DEFAULT_LOOK.items() if k not in p["look"]}}
    drums = {**DEFAULT_DRUMS, **p["drums"]}

    # bars as written, then bars of 16 to the end of the audio or the last note, whichever is later
    end16 = max([duration * bpm * 4 / 60] + [n[0] + n[1] for t in p["tracks"] for n in t[3]])
    bars, pos, i = [], 0.0, 0
    while pos < end16 - 1e-6:
        ln = p["bar_lens"][i] if i < len(p["bar_lens"]) else 16.0
        bars.append([pos, ln])
        pos += ln
        i += 1

    pitched = [t for t in p["tracks"] if t[1] == "pitched"]
    lanes = [t for t in p["tracks"] if t[1] == "drum"]
    lanes.sort(key=lambda t: LANE_ORDER.index(t[0]) if t[0] in LANE_ORDER else len(LANE_ORDER))
    effects = [t for t in p["tracks"] if t[1] == "effect"]
    lo = min((n[2] for t in pitched for n in t[3]), default=60) - 1
    hi = max((n[2] for t in pitched for n in t[3]), default=60) + 1
    lane_u = {t[0]: round(lo - 2.4 - k * 2.0, 2) for k, t in enumerate(lanes)}
    fx_u = round(lo - 2.4 - len(lanes) * 2.0 - 0.4, 2)

    tracks = []
    pitched.sort(key=lambda t: list(look).index(t[0]) if t[0] in look else len(look))
    unlooked = 0
    for nm, kind, inst, ev in pitched + lanes + effects:
        tr = {"name": nm, "label": labels.get(nm, nm), "inst": inst, "events": ev}
        if kind == "pitched":
            if nm in look:
                colour, h, level = look[nm]
            else:
                colour, h, level = PALETTE[unlooked % len(PALETTE)], 4, 0.9
                unlooked += 1
            tr.update(kind="pitched", colour=list(colour), h=h, level=level)
        elif kind == "drum":
            _, r, colour = drums.get(nm, (0, 3, (220, 220, 235)))
            tr.update(kind="drum", colour=list(colour), r=r, u=lane_u[nm])
        else:
            tr.update(kind="effect", colour=list(EFFECT_COLOUR), u=fx_u)
        tracks.append(tr)

    notes_hash = hashlib.sha1(json.dumps([[t["name"], t["events"]] for t in tracks]).encode()).hexdigest()[:12]
    with open(audio, "rb") as f:
        audio_hash = hashlib.sha1(f.read()).hexdigest()[:12]
    prev = lib.versions(piece_name)
    if prev and prev[-1]["source"].get("notes") == notes_hash and prev[-1]["source"].get("audio") == audio_hash:
        print(f"{piece_name}: the notes and the audio are the same as {prev[-1]['version']}; nothing exported")
        return prev[-1]["version"]

    version = f"v{int(prev[-1]['version'][1:]) + 1 if prev else 1}"
    meta = {"piece": piece_name, "title": title or p["title"], "version": version, "label": label,
            "made": lib.now_iso(), "source": {"notes_file": os.path.basename(path), "audio_file": os.path.basename(audio),
                                              "notes": notes_hash, "audio": audio_hash}}
    notes = {**meta, "bpm": bpm, "duration": round(duration, 3), "grid": p["grid"], "bars": bars,
             "sections": p["sections"], "rows": {"lo": lo, "hi": hi, "bottom": round(fx_u - 1.0, 2)},
             "tracks": tracks, "envelope": env}

    out = os.path.join(lib.VERSIONS, piece_name, version)
    tmp = out + ".partial"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    # Opus in Ogg: its header says how many priming samples to drop, and browsers drop them, so sample 0 of the
    # decoded audio is sample 0 of the render (an mp3's encoder delay is honoured or not depending on the decoder).
    r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", audio, "-c:a", "libopus", "-b:a", "160k",
                        os.path.join(tmp, "audio.opus")], capture_output=True, text=True)
    if r.returncode:
        shutil.rmtree(tmp, ignore_errors=True)
        sys.exit("ffmpeg failed: " + r.stderr[-800:])
    lib.write_json(os.path.join(tmp, "notes.json"), notes, indent=None)
    lib.write_json(os.path.join(tmp, "meta.json"), meta)
    os.replace(tmp, out)
    n = sum(len(t["events"]) for t in tracks)
    print(f"{piece_name} {version}: {n} notes in {len(tracks)} tracks, {len(bars)} bars, {duration:.1f} s -> {out}")
    return version


# ---------------------------------------------------------------- reading marks

def kind_of_track(notes):
    return {t["name"]: t for t in notes["tracks"]}


def note_end(e):
    return e[0] + e[1]


def beats_text(score, d16):
    """How long a note is held, to the nearest quarter (or third, in 12/8) of a beat: lines are played a little
    short of their written length (the engine's gate), so ~ marks a length that was rounded."""
    b = d16 / score.beat16
    step = 1 / score.n["grid"].get("sub", 4)
    r = max(step, round(b / step) * step)
    fr = Fraction(r).limit_denominator(12)
    whole, part = divmod(fr.numerator, fr.denominator)
    s = (f"{whole}" if whole else "") + (f"{' ' if whole else ''}{part}/{fr.denominator}" if part else "")
    return ("" if abs(r - b) < 0.01 else "~") + s + (" beat" if r <= 1 else " beats")


def note_text(score, tr, e, held=True):
    if tr["kind"] == "pitched":
        s = f"{lib.note_name(e[2])} {score.where(e[0])}"
        if held and e[1] >= score.beat16 * 0.74:
            s += f" ({beats_text(score, e[1])})"
        return s
    return score.where(e[0])


def group_notes(score, notes, hits, cap=20):
    """hits: [(track, event)] -> lines, one per track, in the order the tracks are drawn."""
    by = {}
    for tr, e in hits:
        by.setdefault(tr["name"], (tr, []))[1].append(e)
    lines = []
    for t in notes["tracks"]:
        if t["name"] not in by:
            continue
        tr, evs = by[t["name"]]
        evs.sort()
        if tr["kind"] == "pitched":
            shown = ", ".join(note_text(score, tr, e) for e in evs[:cap])
            more = f", and {len(evs) - cap} more" if len(evs) > cap else ""
            lo_, hi_ = min(e[2] for e in evs), max(e[2] for e in evs)
            rng = f" [{lib.note_name(lo_)}-{lib.note_name(hi_)}]" if len(evs) > cap else ""
            lines.append(f"{t['name']} ({len(evs)}){rng}: {shown}{more}")
        else:
            shown = " ".join(score.where(e[0]) for e in evs[:cap])
            more = f" and {len(evs) - cap} more" if len(evs) > cap else ""
            lines.append(f"{t['name']} x{len(evs)}: {shown}{more}")
    return lines


def row_name(notes, u):
    rows = notes["rows"]
    if u >= rows["lo"] - 1:
        return lib.note_name(u)
    best = min((t for t in notes["tracks"] if t["kind"] != "pitched"), key=lambda t: abs(t["u"] - u), default=None)
    return best["name"] if best else "below the notes"


def in_rows(tr, e, u0, u1):
    u = e[2] if tr["kind"] == "pitched" else tr["u"]
    return u0 - 0.5 <= u <= u1 + 0.5


def point_in_poly(x, y, poly):
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L = dx * dx + dy * dy
    t = 0 if L == 0 else max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / L))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def ink_hits(notes, place):
    """Notes a drawing encloses (closed shapes) or passes over (lines), judged in the pixels the person saw."""
    view = place.get("view") or {"x": 9.0, "y": 8.0}
    sx, sy = view["x"], view["y"]
    tracks = notes["tracks"]
    enclosed, near, shapes = [], [], []
    for stroke in place["strokes"]:
        pts = [(x * sx, -y * sy) for x, y in stroke]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        diag = max(1.0, ((max(xs) - min(xs)) ** 2 + (max(ys) - min(ys)) ** 2) ** 0.5)
        gap = ((pts[0][0] - pts[-1][0]) ** 2 + (pts[0][1] - pts[-1][1]) ** 2) ** 0.5
        closed = len(pts) > 6 and (gap < 0.3 * diag or gap < 30)
        shapes.append("a closed shape" if closed else ("a dot" if diag < 12 else "a line"))
        x0, x1 = min(x for x, _ in stroke), max(x for x, _ in stroke)
        for tr in tracks:
            for e in tr["events"]:
                if e[0] > x1 + 1 or note_end(e) < x0 - 1:
                    continue
                u = e[2] if tr["kind"] == "pitched" else tr["u"]
                ny = -u * sy
                a, b = e[0] * sx, max(e[0] * sx + 4, note_end(e) * sx)
                samples = [a, (a + b) / 2, b] if b - a > 8 else [a]
                if closed and any(point_in_poly(px, ny, pts) for px in samples):
                    enclosed.append((tr, e))
                elif not closed or diag < 12:
                    d = min(seg_dist(px, ny, *pts[i], *pts[min(i + 1, len(pts) - 1)])
                            for px in samples for i in range(len(pts)))
                    if d < 9:
                        near.append((tr, e))
    seen = set()
    dedup = lambda hs: [h for h in hs if not (id(h[1]) in seen or seen.add(id(h[1])))]
    return dedup(enclosed), dedup(near), shapes


def in_sections(names):
    names = [n for n in names if n]
    return f" ({', '.join(names)})" if names else ""


def describe_place(score, notes, place, full=False, pic=None):
    """Lines saying where a place is and what's under it."""
    out = []
    tracks = notes["tracks"]
    t = place["type"]
    if t == "moment":
        at = place["at"]
        live = " (marked while it played: what was heard just before counts too)" if place.get("live") else ""
        line = f"at {score.where(at)}{in_sections([score.section(at)])}, {lib.time_text(score.sec(at))}{live}"
        if "u" in place:
            line += f", pointing at {row_name(notes, place['u'])}"
        out.append(line)
        sounding = [(tr, e) for tr in tracks for e in tr["events"]
                    if e[0] <= at + 0.05 and (note_end(e) > at or (tr["kind"] != "pitched" and at - e[0] < 0.5))]
        if "u" in place:
            u = place["u"]
            nearest = sorted(((tr, e) for tr in tracks for e in tr["events"] if in_rows(tr, e, u - 1.5, u + 1.5)
                              and e[0] - score.beat16 <= at <= note_end(e) + score.beat16),
                             key=lambda h: (abs((h[1][2] if h[0]["kind"] == "pitched" else h[0]["u"]) - u)
                                            + (0 if h[1][0] <= at <= note_end(h[1]) else 1)
                                            + abs(h[1][0] - at) / 32))
            if nearest:
                out.append("under the point: " + "; ".join(f"{tr['name']} {note_text(score, tr, e)}"
                                                             for tr, e in nearest[:3]))
        out.append("sounding then:")
        out += ["  " + s for s in group_notes(score, notes, sounding, cap=12)] or ["  nothing"]
        if place.get("live"):
            back = 2.0 * score.bpm * 4 / 60
            before = [(tr, e) for tr in tracks for e in tr["events"] if at - back <= e[0] < at - 0.05]
            out.append("begun in the 2 seconds before:")
            out += ["  " + s for s in group_notes(score, notes, before, cap=12)] or ["  nothing"]
    elif t == "span":
        a, b = place["start"], place["end"]
        out.append(f"{score.span_text(a, b)}{in_sections(score.sections_over(a, b))}, "
                   f"{lib.time_text(score.sec(a))}-{lib.time_text(score.sec(b))}")
        hits = [(tr, e) for tr in tracks for e in tr["events"] if a - 0.01 <= e[0] < b]
        held = [(tr, e) for tr in tracks if tr["kind"] == "pitched" for e in tr["events"]
                if e[0] < a - 0.01 < note_end(e) - 0.05]
        short = (b - a) <= 32 or full
        out.append("notes starting inside:" + ("" if short else " (counts and the first few; --notes lists all)"))
        out += ["  " + s for s in group_notes(score, notes, hits, cap=10_000 if full else (24 if short else 6))] \
            or ["  none"]
        if held:
            out.append("already sounding when it starts: " + "; ".join(
                f"{tr['name']} {note_text(score, tr, e)}" for tr, e in held[:12]))
    elif t == "ink":
        xs = [x for s in place["strokes"] for x, _ in s]
        us = [u for s in place["strokes"] for _, u in s]
        a, b = min(xs), max(xs)
        enclosed, near, shapes = ink_hits(notes, place)
        kinds = ", ".join(shapes) if len(shapes) < 5 else f"{len(shapes)} strokes"
        out.append(f"a drawing ({kinds}) from about {score.where(a, rough=True)} to {score.where(b, rough=True)}"
                   f"{in_sections(score.sections_over(a, b))}, "
                   f"{lib.time_text(score.sec(a))}-{lib.time_text(score.sec(b))}; "
                   f"from {row_name(notes, max(us))} down to {row_name(notes, min(us))}")
        if enclosed:
            out.append("inside the shape:")
            out += ["  " + s for s in group_notes(score, notes, enclosed, cap=10_000 if full else 24)]
        if near:
            out.append("on or next to the line:")
            out += ["  " + s for s in group_notes(score, notes, near, cap=10_000 if full else 24)]
        if not enclosed and not near:
            out.append("no notes inside or under it")
        if pic:
            out.append(f"picture: {pic}")
    return out


def describe(m, notes, full=False, pictures=True):
    if m.get("tracks"):
        # a mark that names its tracks lists only theirs
        notes = {**notes, "tracks": [t for t in notes["tracks"] if t["name"] in m["tracks"]]}
    score = lib.Score(notes)
    who = "the listener" if m["by"] == lib.LISTENER else m["by"]
    kind = {"moment": "a moment", "span": "a passage", "ink": "a drawing", "link": "a link between two places",
            "piece": "the whole piece"}[m["kind"]]
    lines = [f"[{m['id']}] {kind}, by {who}, {lib.stamp(m.get('made'))}"
             + (f" (edited {lib.stamp(m['edited'])})" if m.get("edited") else "")]
    pic = None
    if pictures and (m["kind"] == "ink" or (m["kind"] == "link" and any(e["type"] == "ink" for e in m["ends"]))):
        try:
            import picture
            pic = picture.draw(m, notes)
        except Exception as ex:  # a picture is a help, never a reason to lose the text
            lines.append(f"  (no picture: {ex})")
    if m["kind"] == "link":
        for label, end, k in (("from", m["ends"][0], 0), ("to", m["ends"][1], 1)):
            sub = describe_place(score, notes, end, full, pic=pic[k] if isinstance(pic, list) else None)
            lines.append(f"  {label}: {sub[0]}")
            lines += ["    " + s for s in sub[1:]]
    elif m["kind"] != "piece":
        lines += ["  " + s for s in describe_place(score, notes, m["place"], full, pic=pic)]
    if m.get("tracks"):
        lines.append(f"  about: {', '.join(m['tracks'])}")
    text = m.get("text", "").strip()
    lines.append("  words: " + (json.dumps(text, ensure_ascii=False) if text else "(none: just the mark)"))
    return lines


def by_filter(m, who):
    if who in (None, "all"):
        return True
    if who == "listener":
        return m["by"] == lib.LISTENER
    if who == "others":
        return m["by"] != lib.LISTENER
    return m["by"].lower() == who.lower()


def read(args):
    piece = args.piece
    vs = lib.versions(piece)
    if not vs:
        sys.exit(f"no versions of {piece}: export one first")
    want = [v["version"] for v in vs] if args.version == "all" else [args.version or vs[-1]["version"]]
    printed = 0
    for meta in vs:
        if meta["version"] not in want:
            continue
        ms = [m for m in lib.marks(piece, meta["version"]) if by_filter(m, args.by)]
        if args.id:
            ms = [m for m in ms if m["id"] == args.id]
        if not ms:
            continue
        notes = lib.load_notes(piece, meta["version"])
        score = lib.Score(notes)

        def pos(m):
            if m["kind"] == "piece":
                return -1
            p = m["place"] if m["kind"] != "link" else m["ends"][0]
            return p.get("at", p.get("start", min((x for s in p.get("strokes", [[[0, 0]]]) for x, _ in s))))
        label = f' "{meta["label"]}"' if meta.get("label") else ""
        print(f"== {meta['title']} {meta['version']}{label}, exported {lib.stamp(meta['made'])}"
              f" from {meta['source'].get('notes_file') or '?'}"
              f" | {score.bpm:g} bpm, {notes['grid'].get('beats', 4)} beats a bar"
              f"{', each in three' if notes['grid'].get('sub') == 3 else ''}")
        print("   bars count from 1 as in the app (a script counting from 0 is one less); beats from 1;"
              " +1/2 is half a beat on; pitches as they sound")
        for m in sorted(ms, key=pos):
            print()
            print("\n".join(describe(m, notes, full=args.notes, pictures=not args.no_pictures)))
            printed += 1
        print()
    if not printed:
        print("no marks" + (f" by {args.by}" if args.by not in (None, "all") else "")
              + f" on {piece} {'(any version)' if args.version == 'all' else want[0]}")


# ---------------------------------------------------------------- writing marks

def parse_point(score, text):
    """33 | 33:2 | 33:2+1/2 | 33:2.5 -> pos16 (bars and beats from 1)."""
    text = text.strip()
    bar, _, beat = text.partition(":")
    i = int(bar) - 1
    if not 0 <= i < len(score.bars):
        sys.exit(f"bar {bar} isn't in the piece (1-{len(score.bars)})")
    pos = score.bars[i][0]
    if beat:
        whole, _, frac = beat.partition("+")
        b = float(Fraction(whole)) - 1 + (float(Fraction(frac)) if frac else 0)
        beats = round(score.bars[i][1] / score.beat16)
        if not 0 <= b < beats:
            sys.exit(f"bar {bar} has {beats} beats")
        pos += b * score.beat16
    return pos, i, bool(beat)


def parse_place(score, text):
    if "-" in text:
        a, b = text.split("-", 1)
        start, _, _ = parse_point(score, a)
        end, i, has_beat = parse_point(score, b)
        if has_beat:
            end += score.beat16
        else:
            end = score.bars[i][0] + score.bars[i][1]
        return {"type": "span", "start": start, "end": end}
    at, _, _ = parse_point(score, text)
    return {"type": "moment", "at": at}


def parse_pitch(text):
    """E5 or C5-A5 -> [lo, hi] as MIDI numbers."""
    found = re.findall(r"([A-Ga-g])([#b]?)(\d)", text)
    if not found or len(found) > 2:
        sys.exit(f"pitch as E5 or C5-A5, not {text}")
    nums = [lib.NAMES.index(n.upper()) + {"#": 1, "b": -1, "": 0}[acc] + 12 * (int(o) + 1) for n, acc, o in found]
    return sorted(nums) if len(nums) == 2 else nums * 2


def mark(args):
    version = args.version or lib.latest(args.piece)
    if not version:
        sys.exit(f"no versions of {args.piece}: export one first")
    notes = lib.load_notes(args.piece, version)
    score = lib.Score(notes)
    text = " ".join(args.words)
    tracks = [t.strip() for t in args.tracks.split(",")] if args.tracks else None
    if tracks:
        names = {t["name"] for t in notes["tracks"]}
        bad = [t for t in tracks if t not in names]
        if bad:
            sys.exit(f"no track {', '.join(bad)} in {args.piece} {version} (it has {', '.join(sorted(names))})")
    if args.whole:
        m = lib.make_mark(args.piece, version, args.by, "piece", text, tracks=tracks)
    elif args.link:
        m = lib.make_mark(args.piece, version, args.by, "link", text,
                          ends=[parse_place(score, args.link[0]), parse_place(score, args.link[1])], tracks=tracks)
    else:
        where = args.at or args.span
        if not where:
            sys.exit("say where: --at, --span, --link or --whole")
        place = parse_place(score, where)
        if args.span and place["type"] != "span":
            p = place["at"]
            i = score.bar_index(p)
            place = {"type": "span", "start": p, "end": score.bars[i][0] + score.bars[i][1]}
        if args.pitch and place["type"] == "moment":
            lo_, hi_ = parse_pitch(args.pitch)
            place["u"] = (lo_ + hi_) / 2
        m = lib.make_mark(args.piece, version, args.by, place["type"], text, place=place, tracks=tracks)
        if args.pitch and place["type"] == "span":
            m["pitches"] = [lib.note_name(p) for p in parse_pitch(args.pitch)]
    lib.save_mark(m)
    print("\n".join(describe(m, notes, pictures=False)))


def edit(args):
    m = lib.get_mark(args.piece, args.id)
    m["text"] = " ".join(args.words)
    m["edited"] = lib.now_iso()
    lib.save_mark(m)
    print("\n".join(describe(m, lib.load_notes(m["piece"], m["version"]), pictures=False)))


def delete(args):
    m = lib.get_mark(args.piece, args.id)
    if m["by"] == lib.LISTENER and not args.theirs:
        sys.exit("that mark is the listener's; pass --theirs if they asked you to remove it")
    lib.delete_mark(args.piece, args.id)
    print(f"deleted {args.id}")


def list_versions(args):
    for piece in [args.piece] if args.piece else lib.pieces():
        for v in lib.versions(piece):
            ms = lib.marks(piece, v["version"])
            counts = {}
            for m in ms:
                who = "the listener" if m["by"] == lib.LISTENER else m["by"]
                counts[who] = counts.get(who, 0) + 1
            c = ", ".join(f"{n} by {w}" for w, n in counts.items()) or "no marks"
            label = f' "{v["label"]}"' if v.get("label") else ""
            print(f"{piece} {v['version']}{label}  {lib.stamp(v['made'])}  from {v['source'].get('notes_file') or '?'}"
                  f"  {c}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="snapshot a piece (its notes and its rendered audio) as a new version")
    e.add_argument("notes", help="a .mid, a score .json, or a script for perform/engine.py")
    e.add_argument("audio", help="the piece rendered: wav, flac, or anything ffmpeg reads")
    e.add_argument("--name", help="what to call the piece here (default: from the file name)")
    e.add_argument("--title", help="the title the app shows (default: from the file, else its name)")
    e.add_argument("--label", default="", help="a few words the app shows beside the version")
    v = sub.add_parser("versions", help="the versions of each piece and how many marks each has")
    v.add_argument("piece", nargs="?")
    r = sub.add_parser("read", help="the marks on a piece, as text")
    r.add_argument("piece")
    r.add_argument("--version", help="v2, or all (default: the latest)")
    r.add_argument("--by", help="listener, others, all (default), or an author's name")
    r.add_argument("--id")
    r.add_argument("--notes", action="store_true", help="list every note under a passage, not just the first few")
    r.add_argument("--no-pictures", action="store_true")
    m = sub.add_parser("mark", help="write a mark of your own")
    m.add_argument("piece")
    m.add_argument("--by", required=True, help='your name as the app should show it, e.g. "composer" or a model name')
    m.add_argument("--version")
    g = m.add_mutually_exclusive_group()
    g.add_argument("--at", help="a moment: 33, 33:2, 33:2+1/2")
    g.add_argument("--span", help="a passage: 33-36, 33:3-35:2")
    g.add_argument("--link", nargs=2, metavar=("FROM", "TO"), help="two places, each a moment or a passage")
    g.add_argument("--whole", action="store_true", help="about the whole piece")
    m.add_argument("--tracks", help="the tracks it's about, by their names as read prints them: tune,bass")
    m.add_argument("--pitch", help="a pitch or range at that place: E5, C5-A5")
    m.add_argument("words", nargs="+")
    ed = sub.add_parser("edit", help="replace a mark's words")
    ed.add_argument("id")
    ed.add_argument("--piece", required=True)
    ed.add_argument("words", nargs="+")
    d = sub.add_parser("delete", help="remove a mark")
    d.add_argument("id")
    d.add_argument("--piece", required=True)
    d.add_argument("--theirs", action="store_true")
    args = ap.parse_args()
    {"export": lambda a: export(a.notes, a.audio, a.name, a.title, a.label), "versions": list_versions, "read": read,
     "mark": mark, "edit": edit, "delete": delete}[args.cmd](args)


if __name__ == "__main__":
    main()
