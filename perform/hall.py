"""Putting parts in a room: direction, distance and a shared hall.

In a real hall the reverberant sound is about the same wherever a singer stands, while the direct
sound falls 6 dB with each doubling of distance and loses its highs to the air; a far source's first
reflections also arrive close behind its direct sound, a near one's well after. Those are what the
ear uses to hear near and far, so `place` models them and nothing else:

    place(x, pan=-0.6, dist=4)    direct sound panned and attenuated, plus what it sends to the hall

`Hall.mix` sums the direct sounds and convolves the summed sends with the hall's impulse response
(a recorded stereo IR if one is given, else a synthetic one). `load_ir` drops a recorded IR's own direct
sound, since the direct sound is placed here.

Claude Opus 5.5, 2026-11-20.
"""
import numpy as np
import scipy.signal as sig
import soundfile as sf

SR = 48000


def _mono(x):
    x = np.asarray(x, np.float32)
    return x.mean(axis=1) if x.ndim == 2 else x


def synthetic_ir(rt60=3.6, sr=SR, seed=11, predelay=0.0):
    """Exponentially decaying stereo noise, darker as it decays (air and walls take the highs first)."""
    rng = np.random.default_rng(seed)
    n = int(rt60 * 1.3 * sr)
    t = np.arange(n) / sr
    noise = rng.standard_normal((n, 2))
    lo = sig.sosfilt(sig.butter(2, 1800 / (sr / 2), "low", output="sos"), noise, axis=0)
    mixw = np.exp(-t / (rt60 / 3))[:, None]           # bright early, dark late
    y = (noise * mixw + lo * 2.2 * (1 - mixw)) * np.exp(-6.9 * t / rt60)[:, None]
    y *= np.minimum(1, t / 0.012)[:, None]
    y = np.concatenate([np.zeros((int(predelay * sr), 2)), y])
    return (y / np.sqrt((y ** 2).sum(axis=0).mean())).astype(np.float32)


def load_ir(path, sr=SR):
    y, r = sf.read(path, always_2d=True, dtype="float32")
    if r != sr:
        y = sig.resample_poly(y, sr, r, axis=0).astype(np.float32)
    if y.shape[1] == 1:
        y = np.repeat(y, 2, axis=1)
    elif y.shape[1] > 2:
        y = y[:, :2]
    onset = int(np.argmax(np.abs(y).max(axis=1) > np.abs(y).max() * 0.05))
    y = y[max(0, onset - int(0.001 * sr)):].copy()         # start at the IR's direct sound...
    y[:int(0.004 * sr)] = 0                                # ...and leave it out: the direct sound is placed by us
    return (y / np.sqrt((y ** 2).sum(axis=0).mean())).astype(np.float32)


class Hall:
    def __init__(self, ir=None, sr=SR, wet=0.35):
        self.sr = sr
        self.ir = synthetic_ir(sr=sr) if ir is None else ir
        self.wet = wet
        self.parts = []

    def place(self, x, pan=0.0, dist=1.0, behind=False, send=1.0, width=0.0, gain=1.0):
        """Add a part. `dist` in units of the nearest singer's distance (1 near, 4 at the back of a
        large hall). `width` spreads a stereo source instead of collapsing it to one point."""
        sr = self.sr
        x = np.asarray(x, np.float32)
        m = _mono(x)
        d = max(1.0, dist)
        direct = m * (gain / d)
        # air and distance take the highs; from behind the head shadows them further
        cut = min(18000.0, 22000.0 / d ** 0.8) * (0.45 if behind else 1.0)
        if cut < 18000:
            direct = sig.sosfilt(sig.butter(1, cut / (sr / 2), "low", output="sos"), direct)
        a = (pan + 1) * np.pi / 4
        st = np.stack([direct * np.cos(a), direct * np.sin(a)], axis=1) * np.sqrt(2)
        if width and x.ndim == 2:
            side = (x[:, 0] - x[:, 1]) * 0.5 * width * gain / d
            st += np.stack([side, -side], axis=1)
        # first reflections: a near source's arrive well after its direct sound, a far one's close behind
        gap = int(sr * max(0.004, 0.024 - 0.005 * (d - 1)))
        wet = np.concatenate([np.zeros(gap, np.float32), m * gain * send])
        self.parts.append((st.astype(np.float32), wet.astype(np.float32), pan))

    def mix(self):
        n = max(len(p[0]) for p in self.parts)
        nw = max(len(p[1]) for p in self.parts)
        out = np.zeros((max(n, nw) + len(self.ir), 2), np.float32)
        send = np.zeros((nw, 2), np.float32)
        for st, wet, pan in self.parts:
            out[:len(st)] += st
            # the hall answers a little from the source's side
            a = (pan * 0.5 + 1) * np.pi / 4
            send[:len(wet), 0] += wet * np.cos(a) * np.sqrt(2)
            send[:len(wet), 1] += wet * np.sin(a) * np.sqrt(2)
        for c in range(2):
            r = sig.oaconvolve(send[:, c], self.ir[:, c])
            out[:len(r), c] += r * self.wet
        return out
