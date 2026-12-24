"""A piece's notes, read into one form the performer's players work from.

    python score.py PIECE [--out DIR]        writes DIR/score.json and DIR/score.mid, and prints what it found

PIECE can be:
- a MIDI file (.mid, .midi): one track per MIDI track (split by channel if a track holds several), the
  tempo map and time signatures kept, channel 10 unpitched, track names and GM programs as labels;
- a score JSON (.json), as this script writes it, or written by hand or by an agent:
      {"title": "...", "bpm": 96, "tracks": {"tune": {"notes": [[start_s, dur_s, midi, vel_0_to_1], ...]}}}
  with optional "bar_starts" (in sixteenths, one per bar plus the end; default bars of 16), "sections"
  [[sixteenth, name]], "doc" (what should be heard, in words), and per track "label" and "pitched";
- a piece written for engine.py (.py): the script is imported, its `make()` called, and what it placed on
  each track read back, with the module's own constants (NAME, TITLE, SECTIONS, GRID, LABELS, docstring).
  Nothing in the script has to change. Its cuts (`p.cut()`) come along as `cuts`, and the engine settings
  each track was given (instrument, gain, pan, reverb send, sweeps, fades) as `engine`, which a performer
  reads as hints of near and far, not as a mix.

In Python, `load(path)` returns a Score.

Claude Opus 5.5, 2026-11-20 (engine scripts); the MIDI and JSON readers 2026-12-05.
"""
import argparse
import bisect
import importlib.util
import json
import os
import sys
from dataclasses import dataclass, field
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
UNPITCHED = {"kick", "snare", "clap", "chh", "ohh", "ride", "crash", "tom", "riser", "swell", "impact", "gust"}


@dataclass
class Note:
    start: float      # seconds
    dur: float        # seconds held
    midi: int
    vel: float        # 0..1
    pos16: float      # where it is in the piece's own count of sixteenths
    dur16: float


@dataclass
class Track:
    name: str
    label: str
    inst: str         # what it was written for (an engine instrument, a GM program name), if known
    pitched: bool
    notes: list
    engine: dict = field(default_factory=dict)


@dataclass
class Cut:
    t: float          # seconds
    pos16: float
    tracks: tuple     # the tracks the composer cut there, or None for every track


@dataclass
class Score:
    name: str
    title: str
    bpm: float        # the opening tempo
    s16: float        # seconds per sixteenth at the opening tempo
    bar_starts: list  # in sixteenths, one per bar, plus the end
    sections: list    # (sixteenth, name)
    key: str
    doc: str
    tracks: dict
    cuts: list = field(default_factory=list)   # an engine script's p.cut() calls, as Cut, in order
    tempo: list = None                         # [(sixteenth, seconds there, seconds per sixteenth from there)]
    source: str = ""                           # the file it was read from

    def time_at(self, pos16):
        """Seconds at a point in the piece's count of sixteenths (the tempo map followed)."""
        if not self.tempo:
            return pos16 * self.s16
        i = max(0, bisect.bisect_right([p for p, _, _ in self.tempo], pos16) - 1)
        p, t, s = self.tempo[i]
        return t + (pos16 - p) * s

    def bar_time(self, bar):
        """Seconds at the start of bar `bar` (0-based, fractional allowed within the bar)."""
        last = len(self.bar_starts) - 2                    # bar_starts ends with the piece's end
        if bar >= last + 1:                                # past the end: bars as long as the last one
            ln = self.bar_starts[-1] - self.bar_starts[-2]
            return self.time_at(self.bar_starts[-1] + (bar - last - 1) * ln)
        b = int(bar)
        s = self.bar_starts[b]
        if bar != b:
            s += (bar - b) * (self.bar_starts[b + 1] - self.bar_starts[b])
        return self.time_at(s)

    def in_bar(self, pos16):
        """Sixteenths from the start of the bar that pos16 falls in."""
        i = max(0, bisect.bisect_right(self.bar_starts, pos16 + 1e-6) - 1)
        return pos16 - self.bar_starts[min(i, len(self.bar_starts) - 1)]

    @property
    def length(self):
        return self.time_at(self.bar_starts[-1])

    def notes_between(self, t0, t1):
        """Every track's notes that sound at all inside [t0, t1)."""
        return {n: [x for x in tr.notes if x.start < t1 and x.start + x.dur > t0] for n, tr in self.tracks.items()}

    def to_json(self):
        out = {
            "name": self.name, "title": self.title, "bpm": self.bpm, "s16": self.s16, "key": self.key,
            "bar_starts": self.bar_starts, "sections": self.sections, "doc": self.doc,
            "tracks": {n: {"label": t.label, "inst": t.inst, "pitched": t.pitched, "engine": t.engine,
                           "notes": [[round(x.start, 4), round(x.dur, 4), x.midi, round(x.vel, 3)] for x in t.notes]}
                       for n, t in self.tracks.items()},
            "cuts": [{"t": round(c.t, 4), "pos16": c.pos16, "tracks": None if c.tracks is None else list(c.tracks)}
                     for c in self.cuts],
        }
        if self.tempo and len(self.tempo) > 1:
            out["tempo"] = [[round(p, 4), round(t, 5), round(s, 6)] for p, t, s in self.tempo]
        return out


# ------------------------------------------------------------------ engine scripts

def _import(path):
    path = os.path.abspath(path)
    sys.path.insert(0, HERE)                     # so a piece's `import engine` finds perform/engine.py
    sys.path.insert(0, os.path.dirname(path))
    try:
        spec = importlib.util.spec_from_file_location("piece_" + os.path.splitext(os.path.basename(path))[0], path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
    finally:
        sys.path.pop(0)
        sys.path.pop(0)
    return mod


def _make(mod):
    """mod.make(), noting each p.cut() it calls: the cut shortens the notes (which the score shows), but a
    performer also has to stop what rings on past them, so it needs to know where they were."""
    cuts = []
    cls = getattr(mod, "Part", None)
    orig = getattr(cls, "cut", None)
    if orig is None:
        return mod.make(), cuts

    def noted(self, pos16, names=None):
        cuts.append((float(pos16), None if names is None else tuple(names)))
        return orig(self, pos16, names)
    cls.cut = noted
    try:
        return mod.make(), cuts
    finally:
        cls.cut = orig


def load_engine(path):
    mod = _import(path)
    p, cuts = _make(mod)
    s16 = 60.0 / p.bpm / 4
    grid = getattr(mod, "GRID", {})
    short = grid.get("short_bars", {})
    starts, pos, i = [], 0.0, 0
    while pos < p.bars * 16 - 1e-6:
        starts.append(pos)
        pos += short.get(i, 16)
        i += 1
    starts.append(p.bars * 16)
    labels = getattr(mod, "LABELS", {})
    tracks = {}
    for name, tr in p.tracks.items():
        if not tr.events:
            continue
        notes = [Note(s * s16, d * s16, m, v, s, d) for s, d, m, v in sorted(tr.events)]
        inst = getattr(tr.inst, "__name__", str(tr.inst))
        engine = {"gain": tr.gain, "pan": tr.pan, "rev": tr.rev, "dly": tr.dly, "kw": dict(tr.kw)}
        if tr.cutoff:
            engine["cutoff"] = [(a * s16, b) for a, b in tr.cutoff]
        if tr.level:
            engine["level"] = [(a * s16, b) for a, b in tr.level]
        tracks[name] = Track(name, labels.get(name, name), inst, name not in UNPITCHED and inst not in UNPITCHED,
                             notes, engine)
    # SECTIONS count in units of sixteen sixteenths, also in pieces whose bars are unequal
    sections = [(float(a) * 16, b) for a, b in getattr(mod, "SECTIONS", [])]
    return Score(getattr(mod, "NAME", os.path.splitext(os.path.basename(path))[0]), getattr(mod, "TITLE", ""),
                 float(p.bpm), s16, starts, sections, grid.get("key", ""), (mod.__doc__ or "").strip(), tracks,
                 [Cut(a * s16, a, names) for a, names in cuts], source=os.path.abspath(path))


# ------------------------------------------------------------------ MIDI

GM = ("Acoustic Grand Piano,Bright Acoustic Piano,Electric Grand Piano,Honky-tonk Piano,Electric Piano 1,Electric Piano 2,"
      "Harpsichord,Clavinet,Celesta,Glockenspiel,Music Box,Vibraphone,Marimba,Xylophone,Tubular Bells,Dulcimer,"
      "Drawbar Organ,Percussive Organ,Rock Organ,Church Organ,Reed Organ,Accordion,Harmonica,Tango Accordion,"
      "Nylon Guitar,Steel Guitar,Jazz Guitar,Clean Guitar,Muted Guitar,Overdriven Guitar,Distortion Guitar,"
      "Guitar Harmonics,Acoustic Bass,Fingered Bass,Picked Bass,Fretless Bass,Slap Bass 1,Slap Bass 2,Synth Bass 1,"
      "Synth Bass 2,Violin,Viola,Cello,Contrabass,Tremolo Strings,Pizzicato Strings,Orchestral Harp,Timpani,"
      "String Ensemble 1,String Ensemble 2,Synth Strings 1,Synth Strings 2,Choir Aahs,Voice Oohs,Synth Voice,"
      "Orchestra Hit,Trumpet,Trombone,Tuba,Muted Trumpet,French Horn,Brass Section,Synth Brass 1,Synth Brass 2,"
      "Soprano Sax,Alto Sax,Tenor Sax,Baritone Sax,Oboe,English Horn,Bassoon,Clarinet,Piccolo,Flute,Recorder,"
      "Pan Flute,Blown Bottle,Shakuhachi,Whistle,Ocarina,Square Lead,Saw Lead,Calliope Lead,Chiff Lead,Charang Lead,"
      "Voice Lead,Fifths Lead,Bass Lead,New Age Pad,Warm Pad,Polysynth Pad,Choir Pad,Bowed Pad,Metallic Pad,Halo Pad,"
      "Sweep Pad,Rain,Soundtrack,Crystal,Atmosphere,Brightness,Goblins,Echoes,Sci-fi,Sitar,Banjo,Shamisen,Koto,"
      "Kalimba,Bagpipe,Fiddle,Shanai,Tinkle Bell,Agogo,Steel Drums,Woodblock,Taiko Drum,Melodic Tom,Synth Drum,"
      "Reverse Cymbal,Guitar Fret Noise,Breath Noise,Seashore,Bird Tweet,Telephone Ring,Helicopter,Applause,"
      "Gunshot").split(",")


def load_midi(path):
    import mido
    mf = mido.MidiFile(path, clip=True)
    tpb = mf.ticks_per_beat
    per16 = tpb / 4
    tempos, sigs, keys, marks = [], [], [], []
    raw = []                              # (track index, channel, name, program, [(on tick, off tick, note, vel)])
    for ti, tr in enumerate(mf.tracks):
        tick, name, open_, prog, by_ch = 0, "", {}, {}, {}
        for msg in tr:
            tick += msg.time
            if msg.type == "set_tempo":
                tempos.append((tick, msg.tempo))
            elif msg.type == "time_signature":
                sigs.append((tick, msg.numerator, msg.denominator))
            elif msg.type == "key_signature":
                keys.append((tick, msg.key))
            elif msg.type == "marker":
                marks.append((tick, msg.text))
            elif msg.type == "track_name" and not name:
                name = msg.name.strip()
            elif msg.type == "program_change":
                prog.setdefault(msg.channel, msg.program)
            elif msg.type == "note_on" and msg.velocity > 0:
                open_.setdefault((msg.channel, msg.note), []).append((tick, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                q = open_.get((msg.channel, msg.note))
                if q:
                    on, v = q.pop(0)
                    by_ch.setdefault(msg.channel, []).append((on, max(tick, on + 1), msg.note, v))
        for ch, notes in by_ch.items():
            raw.append((ti, ch, name, prog.get(ch), notes))
    tempos = sorted(set(tempos)) or [(0, 500000)]
    if tempos[0][0] > 0:
        tempos.insert(0, (0, 500000))
    # the tempo map in sixteenths: (sixteenth, seconds there, seconds per sixteenth from there)
    tmap, t = [], 0.0
    for i, (tick, us) in enumerate(tempos):
        if i:
            pt, pus = tempos[i - 1]
            t += (tick - pt) / tpb * pus / 1e6
        if tmap and abs(tmap[-1][0] - tick / per16) < 1e-9:
            tmap.pop()
        tmap.append((tick / per16, t, us / 1e6 / 4))
    end16 = max((off for *_, ns in raw for _, off, _, _ in ns), default=0) / per16
    # bars from the time signatures (4/4 until the first)
    sigs = sorted(sigs) or [(0, 4, 4)]
    if sigs[0][0] > 0:
        sigs.insert(0, (0, 4, 4))
    starts, pos, si = [], 0.0, 0
    while pos < end16 - 1e-6 or not starts:
        while si + 1 < len(sigs) and sigs[si + 1][0] / per16 <= pos + 1e-6:
            si += 1
        starts.append(pos)
        pos += sigs[si][1] * 16 / sigs[si][2]
    starts.append(pos)
    sc = Score(os.path.splitext(os.path.basename(path))[0], "", 60e6 / tempos[0][1], tempos[0][1] / 1e6 / 4, starts,
               [(m[0] / per16, m[1]) for m in sorted(marks)], keys[0][1] if keys else "", "", {}, tempo=tmap,
               source=os.path.abspath(path))
    if len(tmap) == 1:
        sc.tempo = None
    names = {}
    for ti, ch, name, prog, ns in sorted(raw, key=lambda r: (r[0], r[1])):
        base = name or (GM[prog] if prog is not None and ch != 9 else ("drums" if ch == 9 else f"track{ti}"))
        multi = sum(1 for r in raw if r[0] == ti) > 1
        key = (base + (f" ch{ch + 1}" if multi else "")).strip()
        k, n = key, 2
        while k in names:
            k, n = f"{key} {n}", n + 1
        names[k] = 1
        notes = []
        for on, off, m, v in sorted(ns):
            a, b = on / per16, off / per16
            s = sc.time_at(a)
            notes.append(Note(s, sc.time_at(b) - s, m, v / 127, a, b - a))
        inst = "drums" if ch == 9 else (GM[prog] if prog is not None else "")
        label = name or inst or k
        sc.tracks[k] = Track(k, label, inst, ch != 9, notes, {"channel": ch, "program": prog})
    return sc


# ------------------------------------------------------------------ JSON

def load_json(path):
    d = json.load(open(path, encoding="utf-8"))
    bpm = float(d.get("bpm", 120))
    s16 = 60.0 / bpm / 4
    tempo = [tuple(x) for x in d["tempo"]] if d.get("tempo") else None
    sc = Score(d.get("name") or os.path.splitext(os.path.basename(path))[0], d.get("title", ""), bpm, s16, [],
               [tuple(x) for x in d.get("sections", [])], d.get("key", ""), d.get("doc", ""), {}, tempo=tempo,
               source=os.path.abspath(path))

    def pos_of(t):                                   # seconds back to sixteenths, through the tempo map
        if not tempo:
            return t / s16
        i = max(0, bisect.bisect_right([x[1] for x in tempo], t) - 1)
        p, t0, s = tempo[i]
        return p + (t - t0) / s
    end = 0.0
    for name, tr in d["tracks"].items():
        pitched = tr.get("pitched", name not in UNPITCHED)
        notes = []
        for x in sorted(tr["notes"]):
            s, dur, m = float(x[0]), float(x[1]), int(x[2])
            v = float(x[3]) if len(x) > 3 else 0.8
            a = pos_of(s)
            notes.append(Note(s, dur, m, v, a, pos_of(s + dur) - a))
            end = max(end, a + notes[-1].dur16)
        sc.tracks[name] = Track(name, tr.get("label", name), tr.get("inst", ""), pitched, notes, tr.get("engine", {}))
    bars = max(1, int(-(-(end - 1e-6) // 16)))
    sc.bar_starts = [float(x) for x in d["bar_starts"]] if d.get("bar_starts") else [16.0 * i for i in range(bars + 1)]
    sc.cuts = [Cut(c["t"], c["pos16"], None if c.get("tracks") is None else tuple(c["tracks"])) for c in d.get("cuts", [])]
    return sc


def load(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".mid", ".midi"):
        return load_midi(path)
    if ext == ".json":
        return load_json(path)
    if ext == ".py":
        return load_engine(path)
    raise ValueError(f"{path}: a .mid, .json or engine .py piece, please")


def _meters(score):
    """[(sixteenth, numerator, denominator)] wherever the bars change length; none for 4/4 throughout, MIDI's default."""
    out, last = [], None
    for a, b in zip(score.bar_starts, score.bar_starts[1:]):
        size = Fraction((b - a) / 16).limit_denominator(64)
        d = max(4, size.denominator)
        if size != last and size > 0 and d & (d - 1) == 0:
            out.append((a, int(size * d), d))
            last = size
    return [] if all(n == d for _, n, d in out) else out


def write_midi(score, path, names=None):
    """One MIDI track per score track, 480 ticks a beat, the piece's tempo map and bar lengths; unpitched tracks on
    channel 10. A Score keeps how long each bar is, not how it was written, so 6/8 comes out as 3/4."""
    import mido
    tpb = 480
    per16 = tpb / 4
    mf = mido.MidiFile(ticks_per_beat=tpb)
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("track_name", name=score.title or score.name, time=0))
    events = [(int(round(p * per16)), 1, "set_tempo", {"tempo": int(round(s * 4 * 1e6))})
              for p, _, s in (score.tempo or [(0.0, 0.0, score.s16)])]
    events += [(int(round(p * per16)), 0, "time_signature", {"numerator": n, "denominator": d}) for p, n, d in _meters(score)]
    now = 0
    for tick, _, kind, values in sorted(events, key=lambda e: e[:2]):
        meta.append(mido.MetaMessage(kind, time=tick - now, **values))
        now = tick
    mf.tracks.append(meta)
    chan = 0
    for name, tr in score.tracks.items():
        if names and name not in names:
            continue
        ch = 9 if not tr.pitched else chan
        if tr.pitched:
            chan = (chan + 1) % 16
            if chan == 9:
                chan = 10
        evs = []
        for x in tr.notes:
            a = int(round(x.pos16 * per16))
            b = max(a + 1, int(round((x.pos16 + x.dur16) * per16)))
            m = x.midi if tr.pitched else (x.midi or 49)
            v = max(1, min(127, int(round(x.vel * 127))))
            evs.append((a, 1, m, v))
            evs.append((b, 0, m, 0))
        evs.sort()
        t = mido.MidiTrack()
        t.append(mido.MetaMessage("track_name", name=name, time=0))
        prog = tr.engine.get("program") if isinstance(tr.engine, dict) else None
        if tr.pitched and prog is not None:
            t.append(mido.Message("program_change", channel=ch, program=prog, time=0))
        now = 0
        for tick, on, m, v in evs:
            t.append(mido.Message("note_on" if on else "note_off", channel=ch, note=m, velocity=v, time=tick - now))
            now = tick
        mf.tracks.append(t)
    mf.save(path)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("piece", help="a .mid, .json or engine .py piece")
    ap.add_argument("--out", help="folder for score.json and score.mid (default out/<name>)")
    a = ap.parse_args()
    sc = load(a.piece)
    out = a.out or os.path.join("out", sc.name)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "score.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(sc.to_json(), f, indent=1)
    write_midi(sc, os.path.join(out, "score.mid"))
    print(f"{sc.name}: {len(sc.bar_starts) - 1} bars, {sc.length:.1f} s, "
          + ", ".join(f"{n}({len(t.notes)})" for n, t in sc.tracks.items()))
    for c in sc.cuts:
        print(f"  cut at {c.t:.3f} s (sixteenth {c.pos16:g}): {', '.join(c.tracks) if c.tracks else 'everything'}")
    print(f"wrote {os.path.join(out, 'score.json')} and score.mid")


if __name__ == "__main__":
    main()
