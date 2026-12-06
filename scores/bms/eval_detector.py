"""eval_detector.py <package folder> [chart] [-v] [--offset N]: keysound_pitch.py's detector against the pitches a
BMS package's keysound names give, on one package whose sounds are named by pitch (Mid2BMS style, 'piano_v100_l4_o4_c'
for single notes, pitch-class letters for chords). Runs the detector on every keysound the chart uses and reports, for
single notes, how often the named pitch is the detector's main pitch, is among its pitches, or is right only up to an
octave; for chords, how often the detected pitch classes are exactly the named ones, a subset, or wrong, with pitch-class
precision and recall. The figures "single notes 95-100% right, dense chords exact 64% of the time and a correct subset
24%" were measured this way. --offset adds semitones to the named pitch, to test a package's octave convention.
Written by Claude Sonnet 5.5 agents (2026-11-18) for one package; takes paths since Claude Opus 5.5's pass (2026-12-05).
"""
import os, sys, json, collections, time, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bmslib as B
import keysound_pitch as K
import bms_convert

OFFSET = 0


def main():
    global OFFSET
    ap = argparse.ArgumentParser(description="The keysound pitch detector against pitch-named keysounds.")
    ap.add_argument("package", help="a BMS package folder whose keysounds are named by pitch")
    ap.add_argument("chart", nargs="?", help="the chart to take keysounds from (default: bms_convert's choice)")
    ap.add_argument("-v", action="store_true", help="list the misses")
    ap.add_argument("--offset", type=int, default=0, help="semitones added to the name-decoded pitch")
    a = ap.parse_args()
    OFFSET = a.offset
    chart = a.chart or bms_convert.best_chart(a.package)
    ch = B.parse_chart(chart)
    folder = os.path.dirname(os.path.abspath(chart))
    names = sorted(set(ch["wav"].values()))
    t = time.time()
    res = {}
    for n in names:
        p = B.resolve_audio(folder, n)
        if p:
            res[n] = K.detect(p)
    print("detected", len(res), "in %.0fs" % (time.time() - t))
    report(res, a.v)


def report(res, verbose=False):
    single, chords, drums = [], [], []
    for n, r in res.items():
        d = B.decode_name(n)
        if d["scheme"] == "mid2bms":
            (drums if B.DRUM_RE.search(d["group"]) else single).append((n, d, r))
        elif d["scheme"] == "pitch_class_letters":
            chords.append((n, d, r))
    print("singles", len(single), "chords", len(chords), "drum-named pitched", len(drums))
    # singles
    stat = collections.Counter()
    errs = []
    deltas = collections.Counter()
    for n, d, r in single:
        if not r["pitches"]:
            stat["none"] += 1
            errs.append((n, d["pitch"], r))
            continue
        tp = d["pitch"] + OFFSET
        low = r["main"]
        if r["main"] == tp:
            stat["main_exact"] += 1
        elif (r["main"] - tp) % 12 == 0:
            stat["main_octave_off"] += 1
        dd = low - tp
        deltas[dd] += 1
        if tp in r["pitches"]:
            stat["has_exact"] += 1
        if len(r["pitches"]) == 1 and r["pitches"][0] == tp:
            stat["exact_single"] += 1
        elif any((p - tp) % 12 == 0 for p in r["pitches"]):
            stat["pc_ok_octave_wrong"] += 1
            errs.append((n, tp, r))
        else:
            stat["wrong"] += 1
            errs.append((n, tp, r))
    N = len(single)
    print("SINGLE:", {k: "%d (%.0f%%)" % (v, 100 * v / N) for k, v in stat.items()})
    print("delta (detected lowest - named):", deltas.most_common(8))
    # by group
    byg = collections.defaultdict(collections.Counter)
    for n, d, r in single:
        tp = d["pitch"] + OFFSET
        ok = tp in r["pitches"]
        byg[d["group"]]["n"] += 1
        byg[d["group"]]["ok"] += ok
    print("by group:", {g: "%d/%d" % (c["ok"], c["n"]) for g, c in byg.items()})
    # chords
    cs = collections.Counter()
    cerr = []
    for n, d, r in chords:
        truth = set(d["pcs"])
        got = set(p % 12 for p in r["pitches"])
        if got == truth:
            cs["exact"] += 1
        elif got & truth:
            cs["partial"] += 1
            if len(got & truth) == len(truth):
                cs["superset"] += 1
            cerr.append((n, truth, r))
        else:
            cs["none"] += 1
            cerr.append((n, truth, r))
    N = len(chords)
    print("CHORD pcs:", {k: "%d (%.0f%%)" % (v, 100 * v / N) for k, v in cs.items()})
    # chord recall/precision
    tp_ = fp = fn = 0
    for n, d, r in chords:
        truth = set(d["pcs"])
        got = set(p % 12 for p in r["pitches"])
        tp_ += len(truth & got)
        fp += len(got - truth)
        fn += len(truth - got)
    print("chord pc precision %.2f recall %.2f" % (tp_ / max(1, tp_ + fp), tp_ / max(1, tp_ + fn)))
    # drums-named
    k = collections.Counter(r["kind"] for n, d, r in drums)
    print("drum-named kinds:", dict(k))
    kd = collections.Counter(r["kind"] for n, d, r in single)
    print("single kinds:", dict(kd))
    kc = collections.Counter(r["kind"] for n, d, r in chords)
    print("chord kinds:", dict(kc))
    if verbose:
        for n, tp, r in errs[:60]:
            print("S", n, B.note_name(tp) if tp is not None else tp, r["kind"], [B.note_name(p) for p in r["pitches"]], r.get("scores"), r["dur"])
        for n, tr, r in cerr[:60]:
            print("C", n, sorted(tr), r["kind"], sorted(set(p % 12 for p in r["pitches"])), [B.note_name(p) for p in r["pitches"]], r["dur"])


if __name__ == "__main__":
    main()
