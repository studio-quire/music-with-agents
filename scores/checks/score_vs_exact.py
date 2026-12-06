"""score_vs_exact.py <detected score.txt> <exact score.txt>: how well a BMS score's pitches match an exact (MIDI) score
of the same music, such as a BMS chart's copy of a game tune against the composer's own sequence.

Per half bar, the pitch classes struck in either score. Finds the bar offset and transposition that line them up best,
then reports how many of the BMS score's notes (unmarked and '?' separately) fall in the exact score's half bar, how
many of the exact pitch classes were found, and the chance level. Only meaningful for the same piece in the same
arrangement: an arrangement against its original scores somewhere between the two. Run as:
python -I score_vs_exact.py <bms score.txt> <exact score.txt>
(Claude Opus 5.5, 2026-11-19.)"""
import collections, re, sys

PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
NOTE = re.compile(r"(?<![\w#])([a-g])(#?)(-?\d)(\??)")


def half_bars(path):
    """{(bar, 0 or 1): [(pitch class, marked '?')]}, repeats (=N, =track) expanded."""
    bars, cur = {}, None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        m = re.match(r"^\[(\d+)\]", line)
        if m:
            cur = int(m.group(1))
            bars[cur] = {}
            continue
        if cur is None or line.startswith("#") or ":" not in line:
            continue
        name, body = (x.strip() for x in line.split(":", 1))
        if name == "drums":
            continue
        m = re.match(r"^=(\d+)$", body)
        if m:
            bars[cur][name] = list(bars.get(int(m.group(1)), {}).get(name, []))
            continue
        m = re.match(r"^=([^\s(]+)", body)
        if m:
            bars[cur][name] = list(bars[cur].get(m.group(1), []))
            continue
        evs, toks = [], body.split()
        for i in range(0, len(toks) - 1):
            try:
                pos = float(toks[i])
            except ValueError:
                continue
            for n in NOTE.finditer(toks[i + 1].split("/")[0]):
                evs.append((pos, PC[n.group(1)] + (1 if n.group(2) else 0), n.group(4) == "?"))
        bars[cur][name] = evs
    out = collections.defaultdict(list)
    for b, tracks in bars.items():
        for evs in tracks.values():
            for pos, pc, q in evs:
                out[(b, int(pos >= 8))].append((pc % 12, q))
    return out


def main(det_path, ex_path):
    det, ex = half_bars(det_path), half_bars(ex_path)
    exs = {k: set(pc for pc, _ in v) for k, v in ex.items()}
    db, eb = sorted(set(b for b, _ in det)), sorted(set(b for b, _ in ex))
    best = None
    for tr in range(12):
        for off in range(eb[0] - db[-1], eb[-1] - db[0] + 1):
            hit = tot = 0
            for (b, h), v in det.items():
                e = exs.get((b + off, h))
                if e is not None:
                    tot += len(v)
                    hit += sum((pc + tr) % 12 in e for pc, _ in v)
            if tot > 200 and (best is None or hit / tot > best[0]):
                best = (hit / tot, tr, off)
    if best is None:
        print("too little overlap to compare")
        return
    _, tr, off = best
    c = collections.Counter()
    found = need = 0
    for (b, h), v in det.items():
        e = exs.get((b + off, h))
        if e is None:
            continue
        for pc, q in v:
            c[(q, (pc + tr) % 12 in e)] += 1
        found += len(e & set((pc + tr) % 12 for pc, _ in v))
        need += len(e)
    sure, unsure = c[(False, True)] + c[(False, False)], c[(True, True)] + c[(True, False)]
    avg = sum(len(s) for s in exs.values()) / max(1, len(exs))
    print("transposed %+d, bars offset %+d" % (tr if tr <= 6 else tr - 12, off))
    print("unmarked notes in the exact half bar: %d/%d (%.0f%%); '?' notes: %d/%d (%.0f%%)" % (
        c[(False, True)], sure, 100 * c[(False, True)] / max(1, sure), c[(True, True)], unsure, 100 * c[(True, True)] / max(1, unsure)))
    print("exact pitch classes found: %.0f%%; chance level about %.0f%% (%.1f pitch classes per exact half bar)" % (
        100 * found / max(1, need), 100 * avg / 12, avg))


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="A detected score's pitches against an exact score of the same music.")
    ap.add_argument("detected")
    ap.add_argument("exact")
    a = ap.parse_args()
    main(a.detected, a.exact)
