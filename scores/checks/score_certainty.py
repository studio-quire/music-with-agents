"""score_certainty.py <score.txt> ...: how much of a score a reader sees marked '?', overall and per track.

Counts the pitches as written (an =N repeat counts once, where it was first written out). This is what a reader
meets, and it runs well above score_stats.json's det_uncertain share: every note cut from a multi-note slice
(a phrase) is marked '?', and so is each unsure note inside an otherwise confident chord.
Run as: python -I score_certainty.py <folder>/*/score.txt (Claude Opus 5.5, 2026-11-19.)
"""
import sys, re, collections

NOTE = re.compile(r"^[a-g]#?-?\d")

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("scores", nargs="+", help="score.txt files")
    paths = ap.parse_args().scores
    for path in paths:
        n, q = collections.Counter(), collections.Counter()
        for line in open(path, encoding="utf-8"):
            m = re.match(r"^([^#\[\s][^:]*): (.*)$", line.rstrip("\n"))
            if not m or m.group(1) == "drums":
                continue
            for tok in m.group(2).split():
                if NOTE.match(tok):
                    for p in tok.split("/")[0].split("+"):
                        n[m.group(1)] += 1
                        q[m.group(1)] += p.endswith("?")
        tot = sum(n.values())
        name = path.replace("\\", "/").rstrip("/").split("/")[-2]
        print("%s: %d pitches written, %.0f%% marked '?'" % (name, tot, 100 * sum(q.values()) / max(tot, 1)))
        print("   " + "  ".join("%s %d/%.0f%%" % (t, c, 100 * q[t] / c) for t, c in n.most_common(12)))
