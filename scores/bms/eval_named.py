"""eval_named.py <notes.json> ...: the audio pitch detector against the pitches decoded from keysound names, for
packages whose keysounds are named by pitch (Mid2BMS style). bms_to_notes.py runs the detector on every keysound and
stores its answer beside the name-decoded pitch in notes.json, so the named files are ground truth for it.

Prints, per package and per keysound group: how often the true pitch is among the detected ones (exact), its pitch
class is (pc), the detector's main pitch is the true one (main), and the octave errors seen. eval_detector.py does the
same from a package folder, chords included.
Written by Claude Sonnet 5.5 agents (2026-11-18); takes paths since Claude Opus 5.5's standalone pass (2026-12-05).
"""
import os, sys, json, collections, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bmslib as B
import keysound_pitch as K


def report(path):
    doc = json.load(open(path, encoding="utf-8"))
    seen = {}
    for e in doc["events"]:
        if e["pitch"] is not None and not B.DRUM_RE.search(e["group"]):
            seen[e["file"]] = (e["group"], e["pitch"])
    g = collections.defaultdict(collections.Counter)
    for f, (grp, tp) in seen.items():
        d = doc["detect"].get(f, {})
        ps = d.get("pitches") or d.get("alt_pitches") or []
        c = g[grp]
        c["n"] += 1
        c["exact"] += tp in ps
        c["pc"] += any((p - tp) % 12 == 0 for p in ps)
        c["main"] += d.get("main") == tp
        c["unp"] += d.get("kind") == "unpitched" or ('cent' in d and K.unpitched_rule(d))
        if ps and tp not in ps and any((p - tp) % 12 == 0 for p in ps):
            c["oct%+d" % (min((p for p in ps if (p - tp) % 12 == 0), key=lambda p: abs(p - tp)) - tp)] += 1
    tot = collections.Counter()
    for c in g.values():
        tot.update(c)
    n = max(1, tot["n"])
    print(path, "named files", tot["n"], "exact-in-set %.0f%%" % (100 * tot["exact"] / n),
          "pc-in-set %.0f%%" % (100 * tot["pc"] / n), "main %.0f%%" % (100 * tot["main"] / n))
    for k, c in sorted(g.items(), key=lambda kv: -kv[1]["n"])[:14]:
        print("   %-28s n=%3d exact %3d pc %3d main %3d unp %2d %s" % (
            k[:28], c["n"], c["exact"], c["pc"], c["main"], c["unp"], {x: y for x, y in c.items() if x.startswith("oct")}))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Audio pitch detection against pitch-named keysounds.")
    ap.add_argument("notes_json", nargs="+", help="notes.json files written by bms_to_notes.py")
    for p in ap.parse_args().notes_json:
        report(p)
