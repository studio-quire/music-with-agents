"""melody_profile.py: a tune's habits as a few numbers, to set a new tune beside the corpus's: notes per bar, how often a
bar's first note falls on beat 1 or later, steps against leaps, how pentatonic its pitches are, how many bars repeat.

  python -I melody_profile.py <score.txt | folder | .mid>[:track,track] ...

With no tracks named, every pitched track with 20 notes or more is profiled. Each onset counts as its highest sure
pitch at or above c4 (left hands and basses drop out of the line but still count in the chord size); '?' notes are
skipped. Columns: notes, notes per bar, share of bars with a note on beat 1, share whose first note comes an eighth or
more after the bar line, steps (a tone or less), leaps (a fourth or more), the best pentatonic's share of the notes, bars repeated.
Written by Claude Fable 5.2 (2026-11-18) to compare its tunes with the artcore leads; takes scores since Claude Opus
5.5's standalone pass (2026-12-05).
"""
import os, sys, argparse
from collections import Counter
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scoreread


def line_bars(track_bars):
    """{bar: [(pos, top sure pitch >= c4, n pitch classes)]}"""
    out = {}
    for b, onsets in track_bars.items():
        seq = []
        for pos, ps, us, L in onsets:
            sure = [p for p, u in zip(ps, us) if not u]
            hi = [p for p in sure if p >= 60]
            if hi:
                seq.append((pos, max(hi), len({p % 12 for p in sure})))
        out[b] = seq
    return out


def profile(label, bars):
    notes = [(b, p, m) for b in sorted(bars) for p, m, _ in bars[b]]
    if len(notes) < 20:
        return
    live = [b for b in bars if bars[b]]
    down = sum(1 for b in live if any(p == 0 for p, *_ in bars[b])) / len(live)
    first = Counter(min(p for p, *_ in bars[b]) for b in live)
    late = sum(v for k, v in first.items() if k >= 2) / len(live)
    iv = [abs(b[2] - a[2]) for a, b in zip(notes, notes[1:])]
    iv = [x for x in iv if x]
    step = sum(1 for x in iv if x <= 2) / max(1, len(iv))
    leap = sum(1 for x in iv if x >= 5) / max(1, len(iv))
    pcs = Counter(m % 12 for _, _, m in notes)
    total = sum(pcs.values())
    penta = max(sum(pcs[(t + d) % 12] for d in (0, 2, 4, 7, 9)) for t in range(12)) / total
    repeat = 1 - len({tuple((p, m) for p, m, _ in bars[b]) for b in live}) / len(live)
    print(f"{label:36s} {len(notes):4d} notes  {len(notes)/len(live):4.1f}/bar  on beat 1 {down:4.0%}  "
          f"first note at 2+ {late:4.0%}  steps {step:4.0%}  leaps>=4th {leap:4.0%}  pentatonic {penta:4.0%}  "
          f"bars repeated {repeat:4.0%}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="A tune's habits as a few numbers.")
    ap.add_argument("items", nargs="+", help="score.txt, folder or MIDI file, optionally :track,track")
    for item in ap.parse_args().items:
        path, _, names = item.rpartition(":") if ":" in item[2:] else (item, "", "")
        sb = scoreread.bars(scoreread.as_score(path))
        label = os.path.basename(os.path.dirname(os.path.abspath(path))) if path.endswith(".txt") else os.path.basename(path)
        for n in (names.split(",") if names else sorted(sb)):
            if n in sb:
                profile(f"{label}/{n}", line_bars(sb[n]))
            else:
                print(f"{label}/{n}: no such track")


if __name__ == "__main__":
    main()
