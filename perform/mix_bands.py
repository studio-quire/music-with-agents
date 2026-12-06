"""Loudness, peak-to-average, stereo width and the share of energy in nine frequency bands, for chosen stretches of
rendered audio, to set a new mix's tone beside one a listener has approved.

    python mix_bands.py FILE NAME:START:END [NAME:START:END ...] [FILE NAME:START:END ...]

START and END in seconds. Each band's figure is its share of the stretch's energy, in dB.

Claude Fable 5.2; any audio format and the argument form by Claude Opus 5.5, 2026-12-05.
"""
import sys

import numpy as np

EDGES = [0, 60, 120, 250, 500, 1000, 2000, 4000, 8000, 24000]


def load(path):
    import soundfile as sf
    x, sr = sf.read(path, always_2d=True, dtype="float64")
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return x[:, :2], sr


def bands(seg, sr):
    mono = seg.mean(axis=1)
    n = 1 << 15
    acc = np.zeros(n // 2 + 1)
    for i in range(0, max(1, len(mono) - n), n // 2):
        w = mono[i:i + n]
        w = np.pad(w, (0, n - len(w)))
        acc += np.abs(np.fft.rfft(w * np.hanning(n))) ** 2
    f = np.fft.rfftfreq(n, 1 / sr)
    tot = acc.sum() + 1e-20
    out = [10 * np.log10(acc[(f >= a) & (f < b)].sum() / tot + 1e-12) for a, b in zip(EDGES, EDGES[1:])]
    rms = 20 * np.log10(np.sqrt((seg ** 2).mean()) + 1e-9)
    crest = 20 * np.log10(np.abs(seg).max() + 1e-9) - rms
    side = seg[:, 0] - seg[:, 1]
    width = 10 * np.log10((side ** 2).mean() / ((seg.sum(axis=1)) ** 2).mean() + 1e-12)
    return out, rms, crest, width


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    args = sys.argv[1:]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return
    print("band edges Hz:", EDGES)
    print(f"{'':26s} {'rms':>6s} {'crest':>5s} {'side/mid':>8s} | share of energy per band, dB")
    x = sr = None
    for arg in args:
        parts = arg.rsplit(":", 2)
        if len(parts) == 3 and x is not None:
            try:
                label, a, b = parts[0], float(parts[1]), float(parts[2])
            except ValueError:
                label = None
            if label is not None:
                o, rms, crest, width = bands(x[int(a * sr):int(b * sr)], sr)
                print(f"{label[:26]:26s} {rms:6.1f} {crest:5.1f} {width:8.1f} | " + " ".join(f"{v:6.1f}" for v in o))
                continue
        x, sr = load(arg)
        print(arg)


if __name__ == "__main__":
    main()
