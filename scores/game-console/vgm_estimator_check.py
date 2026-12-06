"""vgm_estimator_check.py: how often does a sample's own pitch, measured from the sample alone (vgm_tuning.py's
estimate, the only method for rips no emulator here plays: PlayStation, DS), give the octave the emulated sound chip
shows?

Reads the audit.json files vgm_score.py writes for SPC rips, where both readings are kept per sample, and counts over
the samples the chip reading is sure of (agreement >= 0.6 on >= 50 frames): the estimate rounded to whole octaves equal
to the chip's offset; the estimate rounded to semitones equal to it; how often the chip's offset isn't a whole number
of octaves at all; and how often leaving the notes as written would have been right.
Run as: python -I vgm_estimator_check.py <out dir or audit.json> [...] [-v]"""
import os, sys, json, collections, argparse

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="The sample-pitch octave estimate against the chip reading, over "
                                             "vgm_score.py runs on SPC rips.")
    ap.add_argument("paths", nargs="+", help="vgm_score.py output folders, or their audit.json files")
    ap.add_argument("-v", action="store_true", help="list every sample counted")
    a = ap.parse_args()
    rows = []
    for path in a.paths:
        f = os.path.join(path, "audit.json") if os.path.isdir(path) else path
        au = json.load(open(f, encoding="utf-8"))
        cal = au.get("calibration") or {}
        for s, c in cal.get("samples", {}).items():
            d = au["decisions"].get(s)
            if not d or c["share"] < 0.6 or c["frames"] < 50:
                continue
            rows.append((path, s, c["offset"], d[3]))
    n = len(rows)
    nonoct = sum(1 for r in rows if r[2] % 12)
    pitched = [r for r in rows if r[3] is not None]
    octave_ok = sum(1 for r in pitched if 12 * round(r[3] / 12) == r[2])
    exact_ok = sum(1 for r in pitched if round(r[3]) == r[2])
    zero_ok = sum(1 for r in rows if r[2] == 0)
    print("samples the chip reading is sure of: %d (in %d pieces)" % (n, len(set(r[0] for r in rows))))
    print("chip offset not a whole number of octaves: %d (%s)" % (
        nonoct, collections.Counter(r[2] for r in rows if r[2] % 12).most_common(8)))
    print("estimate readable: %d; its whole-octave rounding right: %d (%.0f%%); its semitone rounding right: %d (%.0f%%)" % (
        len(pitched), octave_ok, 100.0 * octave_ok / max(1, len(pitched)), exact_ok, 100.0 * exact_ok / max(1, len(pitched))))
    print("leaving notes as written would be right for %d (%.0f%%)" % (zero_ok, 100.0 * zero_ok / max(1, n)))
    errs = collections.Counter((r[2] - 12 * round(r[3] / 12)) for r in pitched if 12 * round(r[3] / 12) != r[2])
    print("estimate's errors (chip minus estimate):", errs.most_common(10))
    if a.v:
        for r in rows:
            print(r)
