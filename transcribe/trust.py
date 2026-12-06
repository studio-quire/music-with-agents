"""trust.py: assemble every analysed recording of a test set with the given route options, measure each against its
ground truth, and print one row per piece and the medians per group.

  python trust.py <set.json> [key=value ...] [--out results.json]

set.json is a list of {"truth": truth.json, "work": route.py work dir, "kind": multitrack | leadsheet | line,
"group": a name to take medians over (optional), "roles": {...} (optional, multitrack only)}. The key=value options
are route.py's assemble options, so the same set can be measured under each alternative and compared:
  python trust.py set.json                   the defaults
  python trust.py set.json octaves=0         the tune's octave left as SheetSage2 gives it
  python trust.py set.json bass=mt3          the bass from YourMT3+ on the whole mix
Assembling rewrites each work dir's route.json. Written by Claude Opus 5.5 (2026-11-20) for Studio Quire.
"""
import os
import sys
import json
import collections
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import route as R
import measure as M

COLS = ["grid.beat_f", "grid.downbeat_f", "tune.exact.recall", "tune.exact.precision", "tune.pc.recall",
        "tune.pc.precision", "tune.onset.recall", "tune.exact.chance_recall", "tune.exact_unshifted",
        "tune.broad_exact.recall", "tune.broad_pc.recall", "tune.one_line_exact", "tune.one_line_pc",
        "bass.exact.recall", "bass.exact.precision", "bass.pc.recall", "bass.pc.precision", "bass.pc.chance_recall",
        "bass.pc80.recall", "bass.beat_pc", "bass.beat_pc_chance", "drums.k.f", "drums.s.f", "drums.h.f",
        "chords.root", "chords.majmin", "chords.chance_root", "form.recall", "form.precision", "form.precision_near",
        "tune.marked.sure_right", "tune.marked.unsure_right", "tune.marked.unsure", "tune.marked.sure"]


def get(r, path):
    for k in path.split("."):
        if not isinstance(r, dict) or k not in r:
            return None
        r = r[k]
    return r


def short(c):
    for a, b in (("tune.", "t."), ("bass.", "b."), ("drums.", "d."), ("chords.", "ch."), ("recall", "R"),
                 ("precision", "P"), ("exact", "x"), ("chance_", "~"), ("grid.", ""), ("marked.", "m.")):
        c = c.replace(a, b)
    return c


def main(set_path, out=None, **opt):
    with open(set_path, encoding="utf-8") as fh:
        items = json.load(fh)
    base = os.path.dirname(os.path.abspath(set_path))
    rows = []
    for it in items:
        truth = os.path.join(base, it["truth"])
        work = os.path.join(base, it["work"])
        if not os.path.exists(os.path.join(work, "ss2", "chord.lab")):
            print("skipped (not analysed):", work, file=sys.stderr)
            continue
        R.assemble(work, **opt)
        rp = os.path.join(work, "route.json")
        if it["kind"] == "multitrack":
            r = M.multitrack(truth, rp, it.get("roles"))
        else:
            r = getattr(M, it["kind"])(truth, rp)
        r["group"] = it.get("group") or r.get("group") or it["kind"]
        rows.append(r)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(dict(options=opt, rows=rows), fh, indent=1, ensure_ascii=False)
    cols = [c for c in COLS if any(get(r, c) is not None for r in rows)]
    print("%-34s" % "piece", " ".join("%7s" % short(c)[:7] for c in cols))
    groups = collections.defaultdict(list)
    for r in rows:
        groups[r["group"]].append(r)
        print("%-34s" % str(r["piece"])[:34],
              " ".join("%7s" % ("" if get(r, c) is None else "%.2f" % get(r, c)) for c in cols))
    for gname, rs in sorted(groups.items()):
        vals = lambda c: [get(r, c) for r in rs if get(r, c) is not None]
        print("%-34s" % ("MEDIAN " + gname + " (%d)" % len(rs)),
              " ".join("%7s" % ("%.2f" % np.median(vals(c)) if vals(c) else "") for c in cols))
    return rows


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, epilog=R.OPTIONS,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set", help="the test set: a JSON list of {truth, work, kind, group, roles}")
    ap.add_argument("options", nargs="*", help="route.py assemble options, key=value")
    ap.add_argument("--out", help="also write every row as JSON here")
    a = ap.parse_args()
    main(a.set, a.out, **dict(x.split("=", 1) for x in a.options))
