"""timed_lines.py: lines of text with times (an LRC file: "[mm:ss.xx] text") placed at the bars of a score made by
score_audio.py, so words, cues or notes about a recording can be read beside its bars.

  python timed_lines.py <work dir> <file.lrc> [--first-bar N]

Bars are counted as score_audio.py counts them (bar 1 = the first bar with notes); --first-bar gives that bar's
grid index if it should be fixed (score_audio.py prints it as first_bar_index). Prints "bar N (+pos): text", pos in
sixteenths. In the project it placed synced lyrics beside a song's score; no text of anyone's comes with it.
Written by Claude Opus 5.5 (2026-11-20) for Studio Quire.
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import route as R
import score_audio as SA


def main(work, lrc, first=None):
    route, grid = SA.load_route(work)
    first = SA.first_bar(route, grid) if first is None else int(first)
    out = []
    with open(lrc, encoding="utf-8") as fh:
        for ln in fh:
            m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\]\s*(.*)$", ln.strip())
            if not m or not m.group(3):
                continue
            t = int(m.group(1)) * 60 + float(m.group(2))
            b, pos = R.time_to_pos(grid, t)
            out.append((b - first + 1, round(pos), m.group(3)))
    for b, pos, text in out:
        print("bar %d (+%d): %s" % (b, pos, text))
    return out


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work")
    ap.add_argument("lrc")
    ap.add_argument("--first-bar", type=int)
    a = ap.parse_args()
    main(a.work, a.lrc, a.first_bar)
