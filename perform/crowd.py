"""A crowd's feet and hands, made here: no free recording of a party walking or clapping in time fits.

Each is several people, every one with their own timing, strength and sound (shoes, hands), so the
crowd is heard as people and not as one hit copied:

- feet: a step is a heel's low thud (a short burst ringing a low mode of the ground, 55-110 Hz), a dull
  knock above it, and the crunch of a dry road (a cluster of tiny clicks over 20-60 ms), then the toe;
- hands: a clap is a burst of noise through the resonance of cupped hands (800-2400 Hz, its own for each
  person) with a crack on top, dying in 5-12 ms.

    Feet("feet", people=10, seed=1), Hands("clap", people=9, seed=2)     players for players.py

Claude Opus 5.5, 2026-11-20, for a walking tune with a wedding party in it.
"""
import numpy as np
import scipy.signal as sig

SR = 48000


def _bp(x, lo, hi, order=2):
    return sig.sosfilt(sig.butter(order, [lo / (SR / 2), hi / (SR / 2)], "band", output="sos"), x)


def _pan(x, p):
    a = (p + 1) * np.pi / 4
    return np.stack([x * np.cos(a), x * np.sin(a)], axis=1) * np.sqrt(2)


class _Crowd:
    def __init__(self, track, people, seed, spread, timing, keep=None):
        self.track, self.people, self.seed, self.spread, self.timing, self.keep = track, people, seed, spread, timing, keep
        rng = np.random.default_rng(seed)
        self.who = [self.person(rng) for _ in range(people)]

    def __call__(self, sc, a0, t1):
        if self.track not in sc.tracks:
            return None
        notes = [n for n in sc.tracks[self.track].notes if self.keep is None or self.keep(n)]
        if not any(a0 - 0.5 <= n.start < t1 for n in notes):
            return None
        out = np.zeros((int((t1 - a0 + 1.5) * SR), 2), np.float32)
        rng = np.random.default_rng(self.seed + 1000)
        for k, n in enumerate(notes):
            for p in self.who:
                # every hit draws its randomness whatever the window, so a window renders like the whole
                dt = p["late"] + rng.normal(0, self.timing)
                g = n.vel * p["gain"] * np.exp(rng.normal(0, 0.18))
                hrng = np.random.default_rng(rng.integers(1 << 31))
                miss = rng.uniform() < p["miss"]
                t = n.start + dt
                if miss or not (a0 - 0.3 <= t < t1):
                    continue
                y = self.hit(p, g, hrng)
                i = int((t - a0) * SR)
                if i < 0:
                    y, i = y[-i:], 0
                seg = _pan(y, p["pan"])[:len(out) - i]
                out[i:i + len(seg)] += seg
        return out


class Feet(_Crowd):
    """A party walking in step. vel is how firmly the step lands (the beat pattern's accents)."""

    def __init__(self, track, people=10, seed=1, spread=0.8, timing=0.016, keep=None):
        super().__init__(track, people, seed, spread, timing, keep)

    def person(self, rng):
        return dict(late=rng.normal(0, 0.012), gain=np.exp(rng.normal(0, 0.3)), pan=rng.uniform(-self.spread, self.spread),
                    thud=rng.uniform(55, 110), knock=rng.uniform(180, 420), dec=rng.uniform(0.025, 0.05),
                    crunch=rng.uniform(0.25, 0.6), grit=rng.uniform(1800, 3800), toe=rng.uniform(0.05, 0.09),
                    miss=0.03)

    def hit(self, p, g, rng):
        n = int(0.25 * SR)
        t = np.arange(n) / SR
        y = np.zeros(n)
        # heel: a low mode of the ground rung by a soft blow, and a duller knock
        y += np.sin(2 * np.pi * p["thud"] * t * (1 + 0.25 * np.exp(-t / 0.01))) * np.exp(-t / p["dec"]) * np.minimum(1, t / 0.002)
        burst = rng.normal(0, 1, n) * np.exp(-t / 0.004)
        y += 0.9 * sig.sosfilt(sig.butter(2, [p["knock"] / (SR / 2), p["knock"] * 2.2 / (SR / 2)], "band", output="sos"), burst) * 3
        # the road: tiny clicks scattered over the step, falling away; then the toe's smaller crunch
        for t0, amt, ln in ((0.0, 1.0, rng.uniform(0.025, 0.06)), (p["toe"], 0.55, rng.uniform(0.02, 0.04))):
            k = int(rng.uniform(14, 34) * amt)
            for c in rng.uniform(0, ln, k):
                i = int((t0 + c) * SR)
                L = int(rng.uniform(0.0003, 0.0012) * SR)
                if i + L < n:
                    y[i:i + L] += rng.normal(0, 1, L) * np.exp(-c / ln * 2.5) * p["crunch"] * amt * 0.5
        y -= 0.7 * _bp(y, 6500, 20000)                        # dust, not hiss: the highest clicks softened
        return (y * g * 0.25).astype(np.float32)


class Hands(_Crowd):
    """People clapping in time."""

    def __init__(self, track, people=9, seed=2, spread=0.8, timing=0.012, keep=None):
        super().__init__(track, people, seed, spread, timing, keep)

    def person(self, rng):
        return dict(late=rng.normal(0, 0.009), gain=np.exp(rng.normal(0, 0.3)), pan=rng.uniform(-self.spread, self.spread),
                    f=rng.uniform(800, 2400), q=rng.uniform(1.5, 4.0), dec=rng.uniform(0.005, 0.012),
                    crack=rng.uniform(0.2, 0.6), miss=0.02)

    def hit(self, p, g, rng):
        n = int(0.08 * SR)
        t = np.arange(n) / SR
        noise = rng.normal(0, 1, n)
        f = p["f"] * np.exp(rng.normal(0, 0.06))
        bw = f / p["q"]
        body = sig.sosfilt(sig.butter(2, [(f - bw / 2) / (SR / 2), (f + bw / 2) / (SR / 2)], "band", output="sos"), noise)
        env = np.minimum(1, t / 0.0006) * np.exp(-t / p["dec"])
        crack = _bp(noise, 2500, 9000) * np.exp(-t / 0.0015) * p["crack"]
        y = body * env * 2.5 + crack
        return (y * g * 0.3).astype(np.float32)
