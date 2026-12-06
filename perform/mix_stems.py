"""Each part's level inside chosen stretches, so one mix's balance can be set beside another's: a mix can't be
heard by a model, but it can be compared, number by number, with one a listener has approved.

    python mix_stems.py SOURCE --span NAME START END [--span ...]

SOURCE is an engine.py piece (each track rendered dry, after its gain, fades and the kick's ducking, as in its
mix) or a folder of stems (render.py --stems: each part as placed, its room included). START and END in seconds.
Prints each part's RMS level (dB) in each stretch, loudest first.

Claude Fable 5.2 (for engine pieces); stems and seconds added by Claude Opus 5.5, 2026-12-05.
"""
import argparse
import copy
import glob
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def engine_levels(path, spans):
    sys.path.insert(0, HERE)
    sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
    import importlib.util
    import engine
    spec = importlib.util.spec_from_file_location("piece", os.path.abspath(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    p = mod.make()
    none = np.zeros((2, 2), np.float32)              # no hall: the dry level
    rows = {}
    kick = p.tracks.get("kick")
    for name, tr in p.tracks.items():
        if not tr.events:
            continue
        q = copy.copy(p)
        q.tracks = {name: tr}
        if kick is not None and name != "kick":      # keep the ducking the full mix has
            silent = copy.copy(kick)
            silent.gain = 0.0
            q.tracks = {name: tr, "kick": silent}
        x = q.render(none, delay16=3)
        rows[name] = [_db(x[int(a * engine.SR):int(b * engine.SR)]) for _, a, b in spans]
    return rows


def stem_levels(folder, spans):
    import soundfile as sf
    rows = {}
    for f in sorted(glob.glob(os.path.join(folder, "*.wav"))):
        x, sr = sf.read(f, always_2d=True, dtype="float32")
        rows[os.path.splitext(os.path.basename(f))[0]] = [_db(x[int(a * sr):int(b * sr)]) for _, a, b in spans]
    return rows


def _db(x):
    return 20 * np.log10(np.sqrt((x.astype(np.float64) ** 2).mean()) + 1e-9) if len(x) else -120.0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("source", help="an engine .py piece, or a folder of stem WAVs")
    ap.add_argument("--span", nargs=3, action="append", metavar=("NAME", "START", "END"), required=True)
    a = ap.parse_args()
    spans = [(n, float(s), float(e)) for n, s, e in a.span]
    rows = stem_levels(a.source, spans) if os.path.isdir(a.source) else engine_levels(a.source, spans)
    w = max([len(k) for k in rows] + [8])
    print(f"{'':{w}s}" + "".join(f"{label:>12s}" for label, _, _ in spans))
    for name, vals in sorted(rows.items(), key=lambda kv: -max(kv[1])):
        if max(vals) > -60:
            print(f"{name:{w}s}" + "".join(f"{v:12.1f}" if v > -80 else f"{'-':>12s}" for v in vals))


if __name__ == "__main__":
    main()
