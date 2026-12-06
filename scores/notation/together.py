"""together.py: many short scores of one kind in one file, the format's explanation said once, to read many tunes
of a type (reels, chorales, polskas) at a sitting.

  python -I together.py <out.txt> <score.txt or folder holding one> ... [--title "irish reels"]

Each piece keeps its own header facts that differ from the others (BPM, meter, bars, key) under a '## n. name' line;
header lines all the pieces share are given once at the top. Built for the written-score genres, where a tune is a
few hundred characters and dozens fit in one reading; works on any scores in the format.
Written by a Claude Opus 5.5 agent (2026-11-20), as part of run_written.py.
"""
import os, sys, argparse


def read_score(path):
    if os.path.isdir(path):
        path = os.path.join(path, "score.txt")
    lines = open(path, encoding="utf-8").read().rstrip("\n").split("\n")
    head = [l for l in lines if l.startswith("#")]
    name = os.path.basename(os.path.dirname(os.path.abspath(path))) if path.endswith("score.txt") else \
        os.path.splitext(os.path.basename(path))[0]
    first = head[0][2:].split(" | ")
    # BPM, meter, bars; title, slug and genre are the reader's to look up
    keep = [x for x in first[3:] if not x.startswith("source:")]
    return name, keep, head[1:], lines[len(head):]


def together(paths, title):
    got = [read_score(p) for p in paths]
    common = set(got[0][2])
    for _, _, h, _ in got[1:]:
        common &= set(h)
    fmt = next((h for h in got[0][2] if h.startswith("# bar numbers")), None)
    top = ["# %s: %d pieces, each its whole score one after another" % (title, len(got))]
    if fmt:
        top.append("# in each piece, bar numbers count from 1 at its start, or from 0 where bar 0 is a pickup;" +
                   fmt.split(";", 1)[1])
    top += [h for h in got[0][2] if h in common and not h.startswith("# bar numbers")]
    top += [h for h in sorted({h for _, _, hs, _ in got for h in hs if h.startswith("# ornaments are listed")})
            if h not in common][:1]
    body = []
    for i, (name, keep, hs, rest) in enumerate(got):
        body += ["", "## %d. %s | %s" % (i + 1, name, " | ".join(keep))]
        body += [h for h in hs if h not in common and not h.startswith(("# bar numbers", "# ornaments are listed"))]
        body += rest
    return "\n".join(top + body) + "\n"


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Many scores in one file, shared header lines said once.")
    ap.add_argument("out", help="the file to write")
    ap.add_argument("scores", nargs="+", help="score.txt files, or folders each holding one")
    ap.add_argument("--title", default="scores", help="what the pieces are, for the first line")
    a = ap.parse_args()
    text = together(a.scores, a.title)
    open(a.out, "w", encoding="utf-8").write(text)
    print(a.out, len(a.scores), "pieces,", len(text), "chars")
