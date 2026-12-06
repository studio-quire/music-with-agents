"""midi_truth.py: an exact line from a MIDI file (a producer's own guide melody, say) placed on its recording, as
ground truth for the transcribed tune, in the format measure.py line reads.

  python midi_truth.py <file.mid> <work dir> <out truth.json> [--track NAME] [--min-pitch 41] [--id ID] [--with-stem]

The work dir is route.py's for the recording, after at least the ss2 stage (assembled here if needed). A guide
MIDI is usually one tempo and starts at its own first note, while the recording has its own lead-in, so the line is
placed by one constant offset: the offset at which the route's tune agrees with it most by pitch class (coarse 20 ms
steps over -20 to +60 s scored at 100 ms, then 2 ms steps scored at 30 ms). That uses the transcription to place its
own reference, which could flatter it; with a single offset over a whole song the effect is small, and where the
recording departs from the MIDI (an extra bar, a drift) the per-tenth figures measure.py prints show it as a sag.
Check the printed match count is a good share of the notes.

--with-stem also counts Basic Pitch's notes on the vocal stem (stage bp). The code was written to use both, but the
eight references measured were placed before the stem notes existed, so by the tune alone; added afterwards, the stem
notes pulled one song's offset 40 ms later, toward Basic Pitch's onsets, which were measured the less accurate of the
two. With a 50 ms matching window that is not a small change, so the tune alone is the default.

--track picks the MIDI track by name (default: one named "lead melo" or "lead", else the track with most notes).
truth.json: id, song, bpm (the MIDI's first tempo), offset, match_score, n_ref, melody [(t, pitch)], beats and
downbeats from the MIDI's tempo (4/4 assumed). Written by Claude Opus 5.5 (2026-11-20) for Studio Quire.
"""
import os
import sys
import json
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import measure as M


def lead_notes(midi_path, track=None, min_pitch=41):
    import pretty_midi
    m = pretty_midi.PrettyMIDI(midi_path)
    if track:
        cands = [i for i in m.instruments if i.name.strip().lower() == track.lower()]
        if not cands:
            raise SystemExit("no track named %r; tracks: %s" % (track, ", ".join(i.name for i in m.instruments)))
    else:
        cands = [i for i in m.instruments if i.name.strip().lower() in ("lead melo", "lead")]
    ins = cands[0] if cands else max(m.instruments, key=lambda i: len(i.notes))
    notes = sorted((n.start, n.pitch) for n in ins.notes if n.pitch >= min_pitch)
    return notes, float(m.get_tempo_changes()[1][0]), m.get_end_time()


def place(midi_path, work, out, track=None, min_pitch=41, ident=None, with_stem=False):
    rp = os.path.join(work, "route.json")
    if not os.path.exists(rp):
        import route
        route.assemble(work)
    with open(rp, encoding="utf-8") as fh:
        R = json.load(fh)
    ref, bpm, end = lead_notes(midi_path, track, min_pitch)
    est = [(n[0], n[2]) for n in R["melody"]]
    bpf = os.path.join(work, "bp_vocals.json")
    est2 = []
    if with_stem and os.path.exists(bpf):
        with open(bpf, encoding="utf-8") as fh:
            est2 = [(n["on"], n["pitch"]) for n in json.load(fh)]
    best = None
    for off in np.arange(-20, 60, 0.02):
        sh = [(t + off, p) for t, p in ref]
        s = M.match(sh, est, tol=0.1, mode="pc") + M.match(sh, est2, tol=0.1, mode="pc")
        if best is None or s > best[0]:
            best = (s, off)
    s0, off0 = best
    best = (-1, off0)
    for off in np.arange(off0 - 0.15, off0 + 0.15, 0.002):
        sh = [(t + off, p) for t, p in ref]
        s = M.match(sh, est, tol=0.03, mode="pc") + M.match(sh, est2, tol=0.03, mode="pc")
        if s > best[0] or (s == best[0] and abs(off - off0) < abs(best[1] - off0)):
            best = (s, off)
    off = float(best[1])
    beat = 60.0 / bpm
    beats = [off + k * beat for k in range(int(end / beat) + 1)]
    name = ident or os.path.splitext(os.path.basename(midi_path))[0]
    tr = dict(id=name, song=name, group="line", bpm=bpm, offset=off, match_score=int(best[0]), n_ref=len(ref),
              melody=[(round(t + off, 4), p) for t, p in ref], beats=beats, downbeats=beats[::4])
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(tr, fh)
    print("%s: offset %.3f s, %d matches of %d possible" % (name, off, best[0], len(ref) * (2 if est2 else 1)))
    return tr


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("midi"); ap.add_argument("work"); ap.add_argument("out")
    ap.add_argument("--track"); ap.add_argument("--min-pitch", type=int, default=41); ap.add_argument("--id")
    ap.add_argument("--with-stem", action="store_true", help="also place by Basic Pitch's notes on the vocal stem")
    a = ap.parse_args()
    place(a.midi, a.work, a.out, a.track, a.min_pitch, a.id, a.with_stem)
