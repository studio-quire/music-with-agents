"""Small mixing tools for a part's dry stem: filters, a shelf, a compressor. Stereo float32 at 48 kHz in and out.

Each returns a function of the stem, so a plan can hand a chain to a Part as `fx=chain(...)`.

Claude Opus 5.5, 2026-11-20.
"""
import numpy as np
import scipy.signal as sig

SR = 48000


def _st(x):
    x = np.asarray(x, np.float32)
    return x if x.ndim == 2 else np.repeat(x[:, None], 2, axis=1)


def highpass(hz, order=2):
    sos = sig.butter(order, hz / (SR / 2), "high", output="sos")
    return lambda x: sig.sosfilt(sos, _st(x), axis=0).astype(np.float32)


def lowpass(hz, order=2):
    sos = sig.butter(order, hz / (SR / 2), "low", output="sos")
    return lambda x: sig.sosfilt(sos, _st(x), axis=0).astype(np.float32)


def shelf(hz, db, kind="high"):
    """A first-order shelf: `db` above (or below) `hz`, flat on the other side."""
    g = 10 ** (db / 20)
    sos = sig.butter(1, hz / (SR / 2), kind, output="sos")

    def f(x):
        x = _st(x)
        return (x + (g - 1) * sig.sosfilt(sos, x, axis=0)).astype(np.float32)
    return f


def peak(hz, db, q=1.0):
    """A peaking bell (RBJ cookbook)."""
    a = 10 ** (db / 40)
    w = 2 * np.pi * hz / SR
    al = np.sin(w) / (2 * q)
    b = [1 + al * a, -2 * np.cos(w), 1 - al * a]
    d = [1 + al / a, -2 * np.cos(w), 1 - al / a]
    return lambda x: sig.lfilter(np.array(b) / d[0], np.array(d) / d[0], _st(x), axis=0).astype(np.float32)


def compress(threshold_db=-18.0, ratio=3.0, attack=0.01, release=0.08, makeup_db=0.0, knee_db=6.0):
    """A feed-forward compressor on the louder channel's level, smoothed in dB."""
    blk = 32                           # the gain is worked out on 32-sample blocks (0.7 ms), then interpolated

    def f(x):
        x = _st(x)
        n = len(x)
        m = np.abs(x).max(axis=1)
        m = np.pad(m, (0, -n % blk)).reshape(-1, blk).max(axis=1)
        over = 20 * np.log10(m + 1e-9) - threshold_db
        gr = np.where(over <= -knee_db / 2, 0.0,
                      np.where(over >= knee_db / 2, over * (1 - 1 / ratio),
                               (1 - 1 / ratio) * (over + knee_db / 2) ** 2 / (2 * knee_db)))
        a, r = np.exp(-blk / (attack * SR)), np.exp(-blk / (release * SR))
        env = _smooth(gr, a, r)
        env = np.interp(np.arange(n) / blk, np.arange(len(env)), env)
        return (x * (10 ** ((makeup_db - env) / 20))[:, None]).astype(np.float32)
    return f


def _smooth(gr, a, r):
    """Reduction follows a rise with the attack's time constant and a fall with the release's."""
    out = np.empty(len(gr))
    y = 0.0
    for i, g in enumerate(gr.tolist()):
        y = (a if g > y else r) * (y - g) + g
        out[i] = y
    return out


def gain(db):
    g = 10 ** (db / 20)
    return lambda x: (_st(x) * g).astype(np.float32)


def chain(*fs):
    def f(x):
        for g in fs:
            x = g(x)
        return x
    return f
