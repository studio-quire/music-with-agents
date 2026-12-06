"""Does a render keep the notes? A transcription of it (Basic Pitch) scored against the exact score, in one stretch.

    python notes_kept.py ref PIECE BAR0 BAR1 ref.json [--skip TRACK ...]     the score's notes in that stretch
    python notes_kept.py check ref.json render.wav OFFSET [render2.wav OFFSET2 ...]

OFFSET is the render's own time (s) at the stretch's start. `check` needs basic-pitch and mir_eval (a Python
3.11 environment was used; requirements-check.txt). Transcription of a dense mix is far from exact, so a render
that keeps the notes by construction (a sampled one) is measured the same way as the baseline: another render
keeps the notes about as well as its score is followed when it scores near that baseline, and recomposes when it
falls well under it.

Two scores, each for exact pitch (within 50 cents) and pitch class (octaves folded, for music that doubles its
lines in octaves):
- onsets: mir_eval's note matching, onset within 100 ms. This fails for slow-attack choirs and strings (they
  miss the window), so it favours a clean-attack render;
- sounding: pitches sounding frame by frame (50 ms frames), each score note counted from 150 ms after its onset,
  so a slow attack isn't held against a render, and a transcribed pitch near a score note's attack or tail not
  counted as wrong. This is the one that counted.

Claude Opus 5.5, 2026-11-20.
"""
import argparse
import json
import os
import sys

import numpy as np


def ref(piece, b0, b1, out, skip=()):
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from score import load
    sc = load(piece)
    t0, t1 = sc.bar_time(b0), sc.bar_time(b1)
    notes = [(n.start - t0, n.dur, n.midi, name) for name, tr in sc.tracks.items() if tr.pitched and name not in skip
             for n in tr.notes if n.start < t1 and n.start + n.dur > t0]
    json.dump({"piece": sc.name, "t0": t0, "t1": t1, "notes": notes}, open(out, "w"), indent=0)
    print(f"{len(notes)} notes in bars {b0}-{b1}")


def check(ref_path, wavs):
    import mir_eval
    from basic_pitch.inference import predict
    R = json.load(open(ref_path))
    span = R["t1"] - R["t0"]
    rn = R["notes"]
    hz = lambda m: 440.0 * 2 ** ((np.asarray(m, float) - 69) / 12)

    def score(est, fold):
        def norm(ns):
            seen, out = set(), []
            for s, e, m in ns:
                m = 60 + m % 12 if fold else m
                k = (round(s, 2), m)
                if k not in seen:
                    seen.add(k)
                    out.append((s, e, m))
            return out
        r = norm([(s, s + max(d, 0.05), m) for s, d, m, _ in rn if s >= 0])
        e = norm(est)
        if not e:
            return 0.0, 0.0, 0.0
        p, rc, f, _ = mir_eval.transcription.precision_recall_f1_overlap(
            np.array([[s, t] for s, t, _ in r]), hz([m for *_, m in r]),
            np.array([[s, t] for s, t, _ in e]), hz([m for *_, m in e]),
            onset_tolerance=0.1, pitch_tolerance=50.0, offset_ratio=None)
        return p, rc, f

    def frames(est, fold, hop=0.05, settle=0.15):
        """Pitches sounding, frame by frame: the score's (each note from `settle` s after its onset,
        so a slow attack isn't counted against a render) against the transcription's."""
        ts = np.arange(0, span, hop)
        f = (lambda m: m % 12) if fold else (lambda m: m)
        tp = fp = fn = 0
        for t in ts:
            want = {f(m) for s, d, m, _ in rn if s + settle <= t < s + d}
            near = {f(m) for s, d, m, _ in rn if s - 0.1 <= t < s + d + 0.4}     # don't punish attacks and tails
            got = {f(m) for s, e, m in est if s <= t < e}
            tp += len(want & got)
            fn += len(want - got)
            fp += len(got - near)
        p = tp / max(1, tp + fp)
        r = tp / max(1, tp + fn)
        return p, r, 2 * p * r / max(1e-9, p + r)

    for wav, off in wavs:
        _, _, events = predict(wav)
        est = [(s - off, e - off, int(m)) for s, e, m, *_ in events if e - off > 0 and s - off < span]
        on = [x for x in est if x[0] >= 0]
        ex, pc = score(on, False), score(on, True)
        fe, fpc = frames(est, False), frames(est, True)
        print(f"{os.path.basename(wav):34s} onsets: exact F {ex[2]:.2f}, pitch class F {pc[2]:.2f} | "
              f"sounding: exact P {fe[0]:.2f} R {fe[1]:.2f} F {fe[2]:.2f}, "
              f"pitch class P {fpc[0]:.2f} R {fpc[1]:.2f} F {fpc[2]:.2f}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("ref", help="write the score's notes in a stretch")
    r.add_argument("piece")
    r.add_argument("bar0", type=float)
    r.add_argument("bar1", type=float)
    r.add_argument("out")
    r.add_argument("--skip", nargs="*", default=[], help="tracks to leave out (a bell's partials, say)")
    c = sub.add_parser("check", help="score renders against a ref")
    c.add_argument("ref")
    c.add_argument("pairs", nargs="+", help="render.wav OFFSET [render.wav OFFSET ...]")
    a = ap.parse_args()
    if a.cmd == "ref":
        ref(a.piece, a.bar0, a.bar1, a.out, set(a.skip))
    else:
        if len(a.pairs) % 2:
            ap.error("give each render with its offset")
        check(a.ref, [(a.pairs[i], float(a.pairs[i + 1])) for i in range(0, len(a.pairs), 2)])


if __name__ == "__main__":
    main()
