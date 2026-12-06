"""How well each part can be made out in a mix: its glimpse share.

Cooke's glimpsing model of hearing speech in noise (2006) says a voice is followed through the
time-frequency spots where it is locally stronger than everything else. Here, for each part's stem
(as it reaches the mix, its own reverb included), a spot on a 64-band mel grid in 25 ms frames counts
when the part is within 25 dB of its own loudest and at least 3 dB above the sum of every other stem;
the share is counted spots over spots where the part is present. It's a guide to whether a part can be
made out, not a verdict: a homophonic choir meant to fuse will score low on its inner parts by design,
and the mel grid starts at 80 Hz, so a part whose identity is below that reads near zero at any level.

    report({name: stem, ...})      prints each part's share (render.py --glimpse does this)

Claude Opus 5.5, 2026-11-20.
"""
import numpy as np
import scipy.signal as sig

SR = 48000


def _mel_fb(n_fft, sr, bands=64, lo=80.0, hi=12000.0):
    mel = lambda f: 2595 * np.log10(1 + f / 700)
    imel = lambda m: 700 * (10 ** (m / 2595) - 1)
    edges = imel(np.linspace(mel(lo), mel(hi), bands + 2))
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    fb = np.zeros((bands, len(freqs)))
    for i in range(bands):
        a, c, b = edges[i], edges[i + 1], edges[i + 2]
        fb[i] = np.clip(np.minimum((freqs - a) / (c - a), (b - freqs) / (b - c)), 0, None)
    return fb


def power(x, sr=SR):
    """Mel power of a stem (mono sum), bands x frames."""
    x = np.asarray(x, np.float64)
    if x.ndim == 2:
        x = x.mean(axis=1)
    n = int(0.025 * sr)
    _, _, z = sig.stft(x, sr, nperseg=n, noverlap=n // 2, nfft=2048, boundary=None)
    return _mel_fb(2048, sr) @ (np.abs(z) ** 2)


def shares(stems, sr=SR, margin_db=3.0, floor_db=25.0):
    """stems: {name: array}. Returns {name: glimpse share 0..1} for every stem."""
    pw = {k: power(v, sr) for k, v in stems.items()}
    total = sum(pw.values())
    out = {}
    for k, p in pw.items():
        rest = total - p
        present = p > p.max() * 10 ** (-floor_db / 10)
        if not present.any():
            continue
        glimpsed = present & (p > rest * 10 ** (margin_db / 10))
        out[k] = float(glimpsed.sum() / present.sum())
    return out


def report(stems, groups=None, sr=SR):
    """Print each part's share; `groups` merges stems into named parts first ({part: [stems]})."""
    if groups:
        stems = {g: sum(stems[n] for n in names if n in stems) for g, names in groups.items()
                 if any(n in stems for n in names)}
    s = shares(stems, sr)
    for k in sorted(s, key=lambda k: -s[k]):
        print(f"  {k:14s} {s[k] * 100:5.1f}%")
    return s
