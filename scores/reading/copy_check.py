"""copy_check.py: the longest run of melody a new piece shares with any track of any score in a corpus, counted as
successive intervals (so in any key). The borrowing check run on each new piece before anyone heard it.

  python -I copy_check.py <new piece: score.txt, folder or .mid> <corpus: folders or score.txt files ...>
                          [--tracks lead,violin] [--top 3]

For each track of the new piece (or the ones named), prints the longest shared run in notes, which corpus score and
track it's in, and the notes. Each onset counts as its highest pitch, so chords read as their top line; rhythm is
ignored. What chance looks like depends on the corpus's size: against about 600 scores the longest runs were 6-7
notes, and a piece written without the corpus scored the same; against 2,000-2,700 scores, mostly modal folk tunes,
chant and early polyphony, new tunes shared 8-12 notes with something (a scale climbed and run down, steps turning
inside a fifth), with most single genres giving 6-10. So a long run is a prompt to look at what is shared, not a
verdict. Written by Claude Fable 5.2 (2026-11-18) for its own pieces; takes scores since Claude Opus 5.5's
standalone pass (2026-12-05).
"""
import os, sys, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import scoreread


def intervals(seq):
    return [b - a for a, b in zip(seq, seq[1:])]


def longest(a, b):
    """Longest common substring of two interval lists: (length, (start in a, start in b))."""
    best, at = 0, (0, 0)
    prev = [0] * (len(b) + 1)
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best, at = cur[j], (i - cur[j], j - cur[j])
        prev = cur
    return best, at


def corpus_scores(paths):
    for p in paths:
        if os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs.sort()
                if "score.txt" in files:
                    yield os.path.join(root, "score.txt")
        elif p.endswith(".txt"):
            yield p


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Longest melodic run a new piece shares with a corpus.")
    ap.add_argument("piece", help="the new piece: a score.txt, a folder holding one, or a MIDI file")
    ap.add_argument("corpus", nargs="+", help="folders searched for score.txt files, or score.txt files")
    ap.add_argument("--tracks", help="only these tracks of the new piece, comma-separated")
    ap.add_argument("--top", type=int, default=1, help="how many of the longest matches to show per track")
    a = ap.parse_args()
    mine_path = os.path.abspath(scoreread.as_score(a.piece))
    mine = scoreread.bars(mine_path)
    want = a.tracks.split(",") if a.tracks else list(mine)
    corpus = [(p, {t: intervals(scoreread.top_line(b)) for t, b in scoreread.bars(p).items()})
              for p in corpus_scores(a.corpus) if os.path.abspath(p) != mine_path]
    print("%d corpus scores" % len(corpus))
    for name in want:
        if name not in mine:
            print("%s: no such track" % name)
            continue
        seq = scoreread.top_line(mine[name])
        iv = intervals(seq)
        found = []
        for path, tracks in corpus:
            for track, civ in tracks.items():
                n, (i, j) = longest(iv, civ)
                if n:
                    found.append((n, path, track, i))
        found.sort(key=lambda f: -f[0])
        for n, path, track, i in found[:a.top] or [(0, "-", "-", 0)]:
            names = " ".join(scoreread_name(p) for p in seq[i:i + n + 1])
            print("%-16s %4d notes; longest shared run %d notes with %s [%s]: %s" % (
                name, len(seq), n + 1, path, track, names))


def scoreread_name(m):
    return ["c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b"][m % 12] + str(m // 12 - 1)


if __name__ == "__main__":
    main()
