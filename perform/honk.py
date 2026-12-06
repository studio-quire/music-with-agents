"""A goose, built from scratch: its honk, its hiss and the slap of its feet. Players for players.py.

    Honk("honk")      each run of rising notes with no gap between them is one call: "ha-HONK" on two notes
    Hiss("hiss"), Slap("feet")

The honk is one creature's two-part call, built after real geese: 31 recordings from xeno-canto (analysis only),
mostly Canada geese (eight recordings, 44 clean calls), with greylag and swan geese, the farmyard goose's stock,
for the held calls. What a Canada goose's call is, measured (medians):
- two parts: a rough "ha" (under a quarter of its energy in harmonics), crescendoing from about -16 dB, mostly
  a third to a fourth under the "HONK", then a switch in one or two 5 ms frames to the tonal "HONK" (HNR 17.5 dB
  by autocorrelation) whose level peaks about 70% of the way through the call and then falls 15 dB in its last
  fifth; a whole call is 0.15-0.3 s;
- the HONK's pitch arrives 25 cents or so under, rises 10 and comes back, wanders 4-8 cents, and falls 40-75
  cents as the call closes;
- dark and narrow: the harmonics strongest from 0.8 to 1.6 kHz, -9 to -12 dB at 400-800 Hz, -16 at 1.8 kHz and
  -28 to -36 above 2 kHz (2-5 kHz is 21-23 dB under the whole); the centroid 1.12 kHz, rising to 1.25 as the
  call peaks (the bill opening) and back as it closes;
- long calls (the farmyard birds' 0.5-0.8 s) hold their pitch within about 50 cents but keep catching: stretches
  of period doubling and of breaking up (harmonic share falling from 0.8 to 0.15 and back), HNR 6-10 dB;
- the fundamental at 450-650 Hz for Canada geese, 750-1300 Hz for greylag and swan geese.
The first build (not kept) was a steady, bright reed tone (centroid 1.8 kHz, 2-5 kHz only 4 dB under the whole,
every harmonic to 2.5 kHz within 3 dB of the strongest), the same from its blat to its close; the listener heard
it as a car horn.

So, as built here:
- the ha: the first written note, rough (HNR 7 dB, period doubling 0.2, jitter 0.8%, shimmer 15%, its pitch
  wobbling 15 cents) but still on its pitch, crescendoing 8 dB into the switch;
- the HONK: switched into in 8 ms on the written note, arriving 25 cents under; clean (HNR 17), its level
  peaking 0.1 s in, pitch up 8 cents and back, a 4-cent wander;
- held past 0.12 s, it strains: HNR down to 10 dB, a pulsed rasp, more shimmer and jitter, a slow 5-cent drift,
  the level unsteady by 1.5 dB, and every 0.12-0.3 s a catch (a rattle of period doubling, or a break into noise
  with a 20-cent wobble);
- the close (the last 60 ms): the pitch falls 60 cents, the level 16 dB, rougher, the bill shutting (the whole
  resonance 0.13 octave lower);
- the throat: one fixed curve over absolute frequency, the measured one (env), through which the harmonics and
  the noise both pass, so the call can be put at any pitch and keeps its darkness. At E flat 5 the second
  harmonic (1245 Hz) is the strongest and the fundamental 10 dB under it, as in real Canada geese (74 calls at a
  median 606 Hz: harmonics 1-6 at -10, 0, -14, -27, -30, -32 dB re the strongest; this build -10, 0, -19, -28,
  -30, -30); an octave lower, at E flat 4, harmonics 3-5 carried it with the fundamental 13 dB under. Clearly
  pitched though dark either way (an unconstrained pitch tracker finds the written note, not the octave above).
  Write it where geese honk (B flat 4 to E flat 5 worked): an octave lower even real calls stop reading as geese.
The call is the same every time for the same written lengths (every random line is drawn from fixed seeds on the
call's own clock, so a short honk is a long one's beginning with its close); only its level follows the
velocity. Measured on the built calls: the HONK's held pitch within a few cents of the note on average, YIN
aperiodicity about 0.03 in the honk, 0.1-0.2 held, 0.27 in the ha (0.20 an octave up, where the same jitter on
lower harmonic numbers roughens it a little less: the ha's HNR 6.6 dB against 5). The listener's tagger still
never names it a goose (listen/README.md), though CLAP's general model ranks "a goose honking" first for it alone.

Claude Opus 5.5, 2026-11-20 (the second build, from real geese; the first was another Opus 5.5 performer's).
"""
import numpy as np
import scipy.signal as sig

SR = 48000
MAX_S = 1.8              # the longest call made; every random line is drawn this long, so a call's start is the
                         # same whatever its length

STYLE = dict(
    lead=0.010,          # s: the call starts this much before its first written sixteenth
    vel_db=24.0,         # dB of level per unit of velocity
    # the throat and bill: harmonic level (dB) over log2(f / 1 kHz), from Canada geese's tonal stretches
    env=((-2.5, -24), (-1.75, -12), (-1.0, -10), (-0.5, -9.5), (-0.15, -2), (0.1, 0), (0.35, 0), (0.5, -2.5),
         (0.85, -16), (1.2, -27), (1.5, -31), (1.85, -34), (2.2, -36), (2.6, -45), (3.3, -60), (4.2, -90)),
    shut_oct=-0.13,      # the curve this far lower (octaves) when the bill is nearly shut, as at the ends
    hnr_tonal=17.0,      # dB harmonics over noise: the HONK at its peak
    hnr_hold=10.0,       # ... once it is held past its honk
    hnr_rough=7.0,       # ... the "ha"
    hnr_close=7.0,       # ... in the closing "-nk"
    sub_rough=0.2, sub_tonal=0.03, sub_close=0.2, sub_hold=0.10,   # period doubling (alternate cycles' amplitude)
    jit_rough=0.008, jit_tonal=0.002, jit_hold=0.005,               # per-cycle f0 jitter, relative std
    shim_rough=0.15, shim_tonal=0.04, shim_hold=0.10,               # per-cycle amplitude, relative std
    wobble=15.0,         # cents std of the ha's pitch wobble (10-30 Hz)
    wander=4.0,          # cents std of the HONK's fine wander (6-15 Hz)
    drift=5.0,           # cents std of a held honk's slow wander (0.7-3 Hz)
    rise=8.0,            # cents up toward the peak, and back
    land=-25.0,          # cents under where the HONK arrives (settles in ~25 ms)
    scoop=-40.0,         # cents under where the ha starts
    fall=-60.0,          # cents down over the close
    ha_from=-8.0,        # dB: the ha's crescendo from here to 0 at the switch
    honk_from=-3.0,      # dB: the HONK's level at the switch, rising to its peak
    peak_by=0.10,        # s (or 60% of the syllable, if sooner): the HONK's peak
    ease=-2.0,           # dB/s after the peak
    close=0.06,          # s: the close at the end (or 22% of a short syllable), level down 16 dB
    hold_after=0.12,     # s into the HONK when a held one starts to strain
    hold_in=0.08,        # s it takes to get there
    # while held: the voice catches, rattling into period doubling or breaking up, every 0.12-0.3 s
    ep_gap=(0.12, 0.30), ep_len=(0.05, 0.12),
    ep_sub=0.35,         # period doubling in a rattle
    ep_hnr=-8.0,         # dB of HNR lost in a break
    ep_jit=0.012,        # jitter added in a break
    ep_wobble=20.0,      # cents of fast pitch wobble in a break
    flutter_db=1.5,      # dB std of the held level's unsteadiness (3-10 Hz)
    rasp_hold=-12.0,     # dB re the harmonics: a held honk's rasp, noise in sharp pulses at the cycle, brighter
    rasp_break=-2.0,     # ... in a break
    rasp_tilt=((-1.0, -12), (0.0, 0), (1.0, 0), (1.6, -3), (2.2, -12), (3.0, -30), (4.0, -60)),   # its spectrum
    disperse=0.5,        # share of Schroeder phase spread (crest factor)
    clip=10.0,           # dB over the peak level where a soft clip takes the peaks
)


def _hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def _ramp(t, a, b):
    """0 before a, 1 after b, a raised cosine between."""
    return 0.5 - 0.5 * np.cos(np.pi * np.clip((t - a) / max(b - a, 1e-6), 0, 1))


def _bump(t, a, b):
    """0 outside [a, b], a raised cosine up and down inside it."""
    return np.where((t > a) & (t < b), 0.5 - 0.5 * np.cos(2 * np.pi * (t - a) / max(b - a, 1e-6)), 0.0)


def env_db(f, shift, st):
    """The throat's gain (dB) at frequencies f, the whole curve moved by `shift` octaves."""
    x = np.log2(np.maximum(f, 20.0) / 1000.0) - shift
    bx, bd = zip(*st["env"])
    return np.interp(x, bx, bd)


def _res(f, fc, bw):
    """|H| of a two-pole resonance, 1 at DC (the analog prototype of Klatt's resonator)."""
    w, wc, s = 2 * np.pi * f, 2 * np.pi * fc, np.pi * bw
    return (s * s + wc * wc) / np.sqrt((s * s + wc * wc - w * w) ** 2 + (2 * s * w) ** 2)


def _lowpassed_noise(rng, n, lo, hi):
    x = rng.standard_normal(n + 4000)
    sos = sig.butter(2, [lo / (SR / 2), hi / (SR / 2)], "band", output="sos") if lo else \
        sig.butter(2, hi / (SR / 2), output="sos")
    y = sig.sosfilt(sos, x)[4000:]
    return y / (np.std(y) + 1e-12)


class _Lines:
    """Seeded random lines MAX_S long, one per key, so a key gives the same line in every call."""

    def __init__(self, seed):
        self.seed, self.n = seed, int(MAX_S * SR)
        self._band = {}

    def rng(self, k):
        return np.random.default_rng([self.seed, k])

    def band(self, k, lo, hi):
        if (k, lo, hi) not in self._band:
            x = self.rng(k).standard_normal(self.n + 6000)
            sos = sig.butter(2, [lo / (SR / 2), hi / (SR / 2)], "band", output="sos")
            y = sig.sosfilt(sos, x)[6000:]
            self._band[(k, lo, hi)] = y / (np.std(y) + 1e-12)
        return self._band[(k, lo, hi)]

    @staticmethod
    def at(line, i0, n):
        """line[i0:i0+n], zero where it runs out (before 0 too)."""
        out = np.zeros(n)
        a, b = max(0, i0), min(len(line), i0 + n)
        if b > a:
            out[a - i0:b - i0] = line[a:b]
        return out


class Honk:
    """A player: the track's notes as calls (see `calls`)."""

    def __init__(self, *tracks, style=None, seed=0):
        self.tracks, self.seed = tracks, seed
        self.st = dict(STYLE, **(style or {}))
        self._one = {}
        self._lines = _Lines(seed)

    def calls(self, sc):
        """A call's syllables follow on without a gap and climb (the honk always goes up); a note that starts
        lower again is the next honk, even with no gap (two honks written back to back)."""
        notes = sorted((n for t in self.tracks if t in sc.tracks for n in sc.tracks[t].notes), key=lambda n: n.start)
        out = []
        for n in notes:
            if out and abs(out[-1][-1].start + out[-1][-1].dur - n.start) < 0.005 and n.midi > out[-1][-1].midi:
                out[-1].append(n)
            else:
                out.append([n])
        return out

    def __call__(self, sc, a0, t1):
        st = self.st
        tail = 0.3
        n_out = int((t1 - a0 + tail + 1.0) * SR)
        out = np.zeros((n_out, 2), np.float32)
        any_note = False
        for call in self.calls(sc):
            t_on = call[0].start - st["lead"]
            if t_on >= t1 or call[-1].start + call[-1].dur + tail < a0:
                continue
            any_note = True
            y = self.call([(n.start - call[0].start, n.dur, n.midi) for n in call], [n.vel for n in call])
            i0 = int(round((t_on - a0) * SR))
            if i0 < 0:
                y, i0 = y[-i0:], 0
            seg = y[:max(0, n_out - i0)]
            out[i0:i0 + len(seg)] += seg[:, None]
        return out if any_note else None

    def call(self, syllables, vels):
        """syllables: [(start s from the call's first, dur s, midi)]; the same shape for the same notes, the
        level from the velocities only (each syllable's own, changing in the 10 ms before the switch)."""
        key = tuple((round(a, 4), round(d, 4), m) for a, d, m in syllables)
        if key not in self._one:
            self._one[key] = self._shape(syllables)
        y = self._one[key]
        st = self.st
        g = np.full(len(y), 10 ** ((vels[0] - 1) * st["vel_db"] / 20), np.float32)
        t = np.arange(len(y)) / SR - st["lead"]
        for (a, _, _), v in zip(syllables[1:], vels[1:]):
            w = _ramp(t, a - 0.012, a - 0.002)
            g = g * (1 - w) + w * 10 ** ((v - 1) * st["vel_db"] / 20)
        return (y * g).astype(np.float32)

    def _episodes(self):
        """A held honk's catches on its own clock (s from the switch): [(start, end, kind)], kind 0 a rattle
        (period doubling), 1 a break (noise, jitter, wobble). The same list for every call."""
        st = self.st
        rng = np.random.default_rng([self.seed, 99])
        out, u, kind = [], st["hold_after"] + 0.05, 0
        while u < MAX_S:
            ln = rng.uniform(*st["ep_len"])
            out.append((u, u + ln, kind))
            kind = int(rng.uniform() < 0.45) if kind == 0 else 0
            u += ln + rng.uniform(*st["ep_gap"])
        return out

    def _shape(self, syllables):
        st = self.st
        ln = self._lines
        L = st["lead"]
        end = syllables[-1][0] + syllables[-1][1]
        n = int((end + L + 0.08) * SR)
        t = np.arange(n) / SR - L                       # 0 at the first syllable's written start
        two = len(syllables) > 1
        sw = syllables[-1][0] if two else 0.0           # the switch into the HONK
        hd = syllables[-1][1]                           # the HONK's written length
        i_sw = int(round((sw + L) * SR))                # lines tied to the HONK start at the switch
        line = lambda k, lo, hi, tied: ln.at(ln.band(k, lo, hi), (-i_sw if tied else 0), n)
        # which part of the call: the ha (rough), the HONK (tonal), its straining (hold), the close
        if two:
            rough = 1 - _ramp(t, sw - 0.006, sw + 0.002)
        else:                                           # a lone HONK still starts rough for a moment
            rough = 1 - _ramp(t, -L + 0.004, 0.02)
        u = t - sw                                      # time in the HONK
        cl = min(st["close"], 0.22 * hd)
        close = _ramp(t, end - cl, end + 0.01)
        hold = _ramp(u, st["hold_after"], st["hold_after"] + st["hold_in"]) * (1 - close)
        rattle, brk = np.zeros(n), np.zeros(n)
        for a, b, kind in self._episodes():
            if a > hd:
                break
            (rattle if kind == 0 else brk)[:] += _bump(u, a, b)
        rattle *= hold
        brk *= hold
        pk = min(st["peak_by"], 0.6 * hd)
        # level, dB
        lev = np.where(t < sw, st["ha_from"] * (1 - _ramp(t, -L, sw)), 0.0) if two else np.zeros(n)
        honk_lev = st["honk_from"] * (1 - _ramp(u, 0.0, pk)) + st["ease"] * np.maximum(u - pk, 0)
        lev = np.where(u >= -0.004, honk_lev, lev)
        lev = lev + st["flutter_db"] * hold * line(1, 3, 10, True)
        lev = lev - 16.0 * close ** 1.3
        amp = 10 ** (lev / 20) * _ramp(t, -L, -L + (0.008 if two else 0.012))
        amp *= 1 - _ramp(t, end + 0.005, end + 0.03)
        opening = np.clip((lev + 16) / 16, 0, 1)        # the bill: open toward the peak, shut at the ends
        shift = st["shut_oct"] * (1 - opening)
        # pitch, semitones
        semis = np.full(n, float(syllables[0][2]))
        for (a, d, m), (pa, pd, pm) in zip(syllables[1:], syllables):
            semis += (m - pm) * _ramp(t, a - 0.008, a)
        semis += st["scoop"] / 100 * np.exp(-np.maximum(t + L, 0) / 0.03) * (1 if two else 0.5)
        semis += st["land"] / 100 * np.exp(-np.maximum(u, 0) / 0.012) * (u > -0.002)
        semis += st["rise"] / 100 * _ramp(u, 0.0, pk) * (1 - _ramp(u, pk, 2.5 * pk)) * (1 - close)
        semis += st["fall"] / 100 * close ** 1.5
        semis += st["wobble"] / 100 * rough * line(2, 10, 30, False)
        semis += st["wander"] / 100 * (1 - rough) * line(3, 6, 15, True)
        semis += st["drift"] / 100 * hold * line(4, 0.7, 3, True)
        semis += st["ep_wobble"] / 100 * brk * line(5, 10, 30, True)
        # roughness along the call
        tonal = 1 - rough

        def along(r, to, h, c):
            return (r * rough + to * tonal * (1 - hold) + h * tonal * hold) * (1 - close) + c * close
        hnr = along(st["hnr_rough"], st["hnr_tonal"], st["hnr_hold"], st["hnr_close"]) + st["ep_hnr"] * brk
        sub = along(st["sub_rough"], st["sub_tonal"], st["sub_hold"], st["sub_close"]) + st["ep_sub"] * rattle
        jit = along(st["jit_rough"], st["jit_tonal"], st["jit_hold"], st["jit_rough"] * 0.5) + st["ep_jit"] * brk
        shim = along(st["shim_rough"], st["shim_tonal"], st["shim_hold"], st["shim_rough"] * 0.5)
        # the vibration: f0, then per-cycle jitter, shimmer and period doubling (drawn per cycle: the same cycles
        # in every call)
        f0 = _hz(semis)
        ph0 = 2 * np.pi * np.cumsum(f0) / SR
        cyc = np.floor(ph0 / (2 * np.pi)).astype(int)
        rj, rs = ln.rng(6).standard_normal(4000), ln.rng(7).standard_normal(4000)
        f0 = f0 * (1 + jit * rj[np.minimum(cyc, 3999)])
        phase = 2 * np.pi * np.cumsum(f0) / SR
        cyc = np.minimum(np.floor(phase / (2 * np.pi)).astype(int), 3999)
        A = (1 + shim * rs[cyc]) * (1 + sub * np.where(cyc % 2, 1.0, -1.0))
        k = int(0.0004 * SR)
        A = np.convolve(A, np.hanning(2 * k + 1) / np.hanning(2 * k + 1).sum(), "same")
        # harmonics through the throat
        K = int(9000 / _hz(min(m for _, _, m in syllables)))
        blk = 64
        idx = np.arange(0, n, blk)
        kk = np.arange(1, K + 1)
        fb = f0[idx][:, None] * kk[None, :]
        ga = 10 ** (env_db(fb, shift[idx][:, None], st) / 20)
        ga[fb > 0.45 * SR] = 0
        theta = -np.pi * kk * (kk - 1) / K * st["disperse"]
        yh = np.zeros(n)
        for j in range(K):
            yh += np.interp(np.arange(n), idx, ga[:, j]) * np.cos(kk[j] * phase + theta[j])
        yh *= A
        hr = np.sqrt(np.convolve(yh ** 2, np.ones(960) / 960, "same"))      # the harmonics' rms over 20 ms
        # the noise: turbulence through the same throat, partly pulsed with the cycle
        N = ln.n
        fr = np.fft.rfftfreq(N, 1 / SR)
        z = np.fft.irfft(np.fft.rfft(ln.rng(8).standard_normal(N)) * 10 ** (env_db(fr, 0.0, st) / 20), N)
        z = np.pad(z[:n], (0, max(0, n - N)))
        z /= np.std(z) + 1e-12
        z *= 0.5 + 0.5 * ((1 + np.cos(phase)) / 2) ** 2 / 0.375
        y = yh + z * hr * 10 ** (-hnr / 20)
        # the rasp of a held honk: brighter noise in sharp pulses at the cycle (so it rattles on the pitch)
        bx, bd = zip(*st["rasp_tilt"])
        r = np.fft.irfft(np.fft.rfft(ln.rng(9).standard_normal(N)) *
                         10 ** (np.interp(np.log2(np.maximum(fr, 20) / 1000), bx, bd) / 20), N)
        r = np.pad(r[:n], (0, max(0, n - N)))
        r /= np.std(r) + 1e-12
        r *= ((1 + np.cos(phase)) / 2) ** 6 / 0.4015
        rasp_db = st["rasp_hold"] + (st["rasp_break"] - st["rasp_hold"]) * np.clip(brk, 0, 1)
        y = y + r * hr * 10 ** (rasp_db / 20) * hold
        y *= amp
        # the HONK's peak to rms 1, a soft clip over it, a gentle high-pass, the very end faded
        p0 = int((sw + pk + L) * SR)
        ref = y[max(0, p0 - 1200): p0 + 1200]
        y /= np.sqrt(np.mean(ref ** 2)) + 1e-12
        c = 10 ** (st["clip"] / 20)
        y = c * np.tanh(y / c)
        y = sig.sosfilt(sig.butter(2, 100 / (SR / 2), "high", output="sos"), y)
        y[-int(0.01 * SR):] *= np.linspace(1, 0, int(0.01 * SR))
        return y.astype(np.float32)


class Hiss:
    """The goose's hiss: one exhaled hiss from its first written hit to the end of its last, swelling with
    their velocities, each hit a small push of breath. Throat noise high up, with a rasp."""

    def __init__(self, *tracks, lead=0.0, push_db=3.0, seed=5):
        self.tracks, self.lead, self.push_db, self.seed = tracks, lead, push_db, seed

    def __call__(self, sc, a0, t1):
        notes = sorted((n for t in self.tracks if t in sc.tracks for n in sc.tracks[t].notes), key=lambda n: n.start)
        notes = [x for x in notes if x.start < t1 and x.start + 2 > a0]
        if not notes:
            return None
        # one hiss per run of hits no more than a beat apart
        runs = []
        for x in notes:
            if runs and x.start - runs[-1][-1].start < 4 * sc.s16 + 1e-6:
                runs[-1].append(x)
            else:
                runs.append([x])
        rng = np.random.default_rng(self.seed)
        n_out = int((t1 - a0 + 2.0) * SR)
        out = np.zeros(n_out)
        for run in runs:
            s0, s1 = run[0].start - self.lead, run[-1].start + run[-1].dur
            n = int((s1 - s0 + 0.05) * SR)
            t = np.arange(n) / SR + s0
            z = rng.standard_normal(n)
            zf = np.fft.rfft(z)
            fr = np.fft.rfftfreq(n, 1 / SR)
            shape = (_res(fr, 2600, 900) * 0.8 + _res(fr, 4300, 1400) * 0.6 + 0.08) * (fr > 700) * (fr < 11000)
            zf *= shape * np.exp(-((fr - 5000) / 7000) ** 2)
            z = np.fft.irfft(zf, n)
            z /= np.std(z) + 1e-12
            z *= 1 + 0.35 * _lowpassed_noise(rng, n, 20, 60)                 # the throat's rasp
            starts = np.array([x.start for x in run])
            v = np.interp(t, starts, [x.vel for x in run])
            push = np.zeros(n)
            for x in run:
                u = t - x.start
                push = np.maximum(push, np.exp(-np.maximum(u, 0) / 0.05) * (u > -0.004))
            env = v ** 1.5 * 10 ** (self.push_db * push / 20)
            env *= _ramp(t, s0, s0 + 0.05) * (1 - _ramp(t, s1 - 0.02, s1))
            i0 = int(round((s0 - a0) * SR))
            seg = (z * env)[max(0, -i0):]
            i0 = max(0, i0)
            out[i0:i0 + len(seg)] += seg[:n_out - i0]
        return np.repeat(out[:, None], 2, axis=1).astype(np.float32)


class Slap:
    """A webbed foot coming down on a dry path: a low thud and a flat, wet slap, 30 ms. For layering under
    the waddle; `limp` makes every other step (the second of the two pitches) a little late and lighter."""

    def __init__(self, *tracks, limp=0.018, limp_db=-3.0, seed=7):
        self.tracks, self.limp, self.limp_db, self.seed = tracks, limp, limp_db, seed

    def __call__(self, sc, a0, t1):
        notes = sorted((n for t in self.tracks if t in sc.tracks for n in sc.tracks[t].notes), key=lambda n: n.start)
        notes = [x for x in notes if a0 - 0.1 <= x.start < t1]
        if not notes:
            return None
        rng = np.random.default_rng(self.seed)
        n_out = int((t1 - a0 + 1.0) * SR)
        out = np.zeros(n_out)
        low = min(x.midi for x in notes)
        m = int(0.06 * SR)
        tt = np.arange(m) / SR
        for x in notes:
            bad = x.midi != low
            z = rng.standard_normal(m)
            thud = np.sin(2 * np.pi * (140 + 60 * np.exp(-tt / 0.01)) * tt) * np.exp(-tt / 0.012)
            slap = sig.sosfilt(sig.butter(2, [900 / (SR / 2), 4500 / (SR / 2)], "band", output="sos"), z) \
                * np.exp(-tt / 0.006)
            y = (0.8 * thud + 1.2 * slap) * x.vel * (10 ** (self.limp_db / 20) if bad else 1.0)
            i0 = int(round((x.start + (self.limp if bad else 0.0) - a0) * SR))
            if 0 <= i0 < n_out:
                seg = y[:n_out - i0]
                out[i0:i0 + len(seg)] += seg
        return np.repeat(out[:, None], 2, axis=1).astype(np.float32)
