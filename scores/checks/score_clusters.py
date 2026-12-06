"""score_clusters.py <score.txt> ...: per track, the share of chords holding two pitches a semitone apart, and of
chords reaching c7 or spanning more than 30 semitones.

Detection on supersaw, acid, detuned or distorted leads often comes out confident and wrong: chords like f#4+g4+g#4
or c2+f#5+g#5+e7 with no '?' on them. A melody track where a third or more of its chords are clusters is not to be
read as a tune whatever its '?' share. Piano and pitch-named tracks can span wide legitimately; the measure is for
detected leads. Counts as written (an =N repeat counts once). Run as: python -I score_clusters.py <folder>/*/score.txt
(Claude Opus 5.5, 2026-11-19.)"""
import collections, re, sys

PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
TOK = re.compile(r"^((?:[a-g]#?-?\d\??\+?)+)(?:/|$)")


def midi(n):
    m = re.match(r"([a-g])(#?)(-?\d)", n)
    return 12 * (int(m.group(3)) + 1) + PC[m.group(1)] + (1 if m.group(2) else 0)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scores", nargs="+", help="score.txt files")
    paths = ap.parse_args().scores
    for path in paths:
        chords, clus, wide = collections.Counter(), collections.Counter(), collections.Counter()
        for line in open(path, encoding="utf-8"):
            m = re.match(r"^([^#\[\s][^:]*): (.*)$", line.rstrip("\n"))
            if not m or m.group(1) == "drums":
                continue
            for tok in m.group(2).split():
                t = TOK.match(tok)
                if not t or "+" not in t.group(1):
                    continue
                ps = sorted(midi(x) for x in t.group(1).split("+") if x)
                chords[m.group(1)] += 1
                clus[m.group(1)] += any(b - a == 1 for a, b in zip(ps, ps[1:]))
                wide[m.group(1)] += ps[-1] >= 96 or ps[-1] - ps[0] > 30
        tot = sum(chords.values())
        name = path.replace("\\", "/").rstrip("/").split("/")[-2]
        print("%s: %d chords, %.0f%% with a semitone cluster, %.0f%% very high or wide" % (
            name, tot, 100 * sum(clus.values()) / max(tot, 1), 100 * sum(wide.values()) / max(tot, 1)))
        print("   " + "  ".join("%s %d/%.0f%%/%.0f%%" % (t, c, 100 * clus[t] / c, 100 * wide[t] / c) for t, c in chords.most_common(10)))
