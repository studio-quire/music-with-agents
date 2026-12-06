"""bms_convert.py: a BMS package (a chart plus its keysound audio) as a compact text score (format: ../FORMAT.md).

  python -I bms_convert.py <package folder | chart file> <out dir> [--slug NAME]
  python -I bms_convert.py --each <folder of package folders> <out dir>

Given a package folder, picks a chart (best_chart: the fewest tempo changes, then the most sound objects; every chart
of a song carries its whole music, but gimmick charts with dozens of BPM jumps bend the bars), runs bms_to_notes.py
on it (events from the chart, pitches from keysound names, the rest detected from the audio by keysound_pitch.py),
then bms_score.py. Writes <out dir>/notes.json, song.mid, pitch_cache.json, score.txt and score_stats.json.
Downloads are untrusted data: nothing in a package is run, and Python runs as python -I with this script outside it.
Built by Claude Sonnet 5.5 agents (2026-11-18); made standalone by Claude Opus 5.5 (2026-12-05).
"""
import os, sys, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bmslib as B
import bms_to_notes
import bms_score

EXT = (".bms", ".bme", ".bml", ".pms", ".bmx")


def charts(folder):
    for r, _, fs in os.walk(folder):
        for f in fs:
            if f.lower().endswith(EXT):
                yield os.path.join(r, f)


def best_chart(folder):
    """The chart with the most sound objects among those with the fewest tempo changes."""
    found = []
    for c in charts(folder):
        try:
            objs = B.parse_chart(c)["objects"]
        except Exception:
            continue
        n = sum(1 for o in objs if o[3] != "00")
        tempo = sum(1 for o in objs if o[1] in ("03", "08"))
        found.append((tempo, n, c))
    if not found:
        return None
    least = min(t for t, _, _ in found)
    best, bn = None, -1
    for t, n, c in found:  # first found wins a tie
        if t <= least + 2 and n > bn:
            best, bn = c, n
    return best


def convert(src, out, slug=None):
    chart = src if os.path.isfile(src) else best_chart(src)
    if not chart:
        print(src, "no chart found")
        return None
    slug = slug or os.path.basename(os.path.normpath(src if os.path.isdir(src) else os.path.dirname(src)))
    print(slug, "->", chart, flush=True)
    bms_to_notes.main(chart, out)
    bms_score.main(os.path.join(out, "notes.json"), os.path.join(out, "score.txt"), slug)
    return os.path.join(out, "score.txt")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # chart paths are often Japanese
    ap = argparse.ArgumentParser(description="A BMS package as a compact text score.")
    ap.add_argument("src", help="a package folder or a chart file (with --each: a folder of package folders)")
    ap.add_argument("out", help="output folder (with --each: one subfolder per package)")
    ap.add_argument("--slug", help="short name for the score's header (default: the folder's name)")
    ap.add_argument("--each", action="store_true", help="convert every package folder inside src")
    a = ap.parse_args()
    if a.each:
        for d in sorted(os.listdir(a.src)):
            p = os.path.join(a.src, d)
            if os.path.isdir(p):
                try:
                    convert(p, os.path.join(a.out, d), d)
                except Exception as ex:
                    print(d, "FAILED", type(ex).__name__, ex)
    else:
        convert(a.src, a.out, a.slug)
