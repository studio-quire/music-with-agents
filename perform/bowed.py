"""A bowed string played stroke by stroke from its recorded notes, as a fiddler bows a tune.

Sampled patches play each note as it was recorded: Sonatina's solo violin swells in over 0.3-1.5 s and
then holds, which is a concert player's long note, not a dance player's planted one. Here every note is
a bow stroke made from the recordings the way a player makes it:

- the bite where the bow catches the string: the start of a short (spiccato) recording of the same
  violin on the same note, its own transient and noise;
- the tone, read from the sustained recording past its swell, with its level flattened (a smoothed
  envelope divided out) so the recording's crescendo is gone and the bow's own shape can be put on;
- the bow's shape: a fade-in under the bite, a level that eases a little through a long note, and a
  release (a quick fall as the bow stops, then the string's short ring, darkening as it dies);
- pitch where the note is, from each recording's measured tuning: no vibrato beyond what a recording
  has (Solo Violin 2's non-vibrato ones drift by 4-8 cents), or with part of a recording's own vibrato
  taken out (`devib`, or `vib_to` for one size whatever the recording: its pitch tracked and the read
  rate countered), a small intonation offset per stroke, and graces as a finger flick inside the stroke
  (a step in pitch, not a new bow);
- the finger (`scoop`, `wander`): each stroke starting a little below and settling, and a few cents of
  irregular movement through the note, as real fiddlers' notes were measured to have;
- the hair on the string (`noise`): bow noise under the tone while the bow moves, pulsed at the string's
  period, with the recording's own spectral envelope, and a scratch where the stroke starts;
- repeated notes taken from different places in the recording, and from a neighbouring key retuned,
  so that two planted D's in a row are two strokes and not one copied.

    Bowed(VIOLIN_2, "fiddle", bite=VIOLIN_2_SPICCATO, style=dict(...), seed=1)   a player (players.py)

The finger and the bow noise draw from their own generator per stroke (seed, stroke, string), so a window
renders like the whole and a style without them renders exactly as before they existed.

The recordings are Sonatina Symphonic Orchestra 4.0's (its Samples folder under PERFORM_SSO); another library's
fit the same specs: a folder, a file-name pattern with the note in it, and an octave shift.

Claude Opus 5.5, 2026-11-20, for a walking tune for fiddle (the finger, the bow noise and `vib_to` added by a
second Opus 5.5 performer the same evening, after the listener heard the first build as a clarinet).
"""
import os
import re

import numpy as np
import scipy.signal as sig
import soundfile as sf

import paths

SR = 48000
_NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}

# (folder under Samples, file pattern with the note name in it, octave shift from file name to key)
VIOLIN_2 = ("Violin 2", r"^violin_arco_non_vib_([A-Ga-g]#?)(\d)\.wav$", 1)
VIOLIN_2_VIB = ("Violin 2", r"^violin_arco_vib_([A-Ga-g]#?)(\d)\.wav$", 1)
VIOLIN_2_SPICCATO = ("Violin 2", r"^violin_spiccato_([A-Ga-g]#?)(\d)\.wav$", 1)
VIOLIN_1 = ("violin", r"^violin-([a-g]#?)(\d)\.wav$", 0)
VIOLIN_1_SPICCATO = ("violin", r"^violin-spiccato-([A-Ga-g]#?)(\d)\.flac$", 0)
VIOLA = ("Viola", r"^viola-sus-([a-g]#?)(\d)\.flac$", 0)


def _midi(name, octave):
    n, o = name
    return 12 * (int(o) + 1 + octave) + _NOTE[n[0].lower()] + ("#" in n)


def _smooth(x, n):
    n = max(1, int(n))
    return np.convolve(np.pad(x, n // 2, mode="edge"), np.ones(n) / n, "valid")[:len(x)]


class Recording:
    """One recorded note at 48 kHz with what a stroke needs to know about it."""
    HOP = 480                                              # 10 ms

    def __init__(self, path, key, short):
        y, sr = sf.read(path, always_2d=True, dtype="float32")
        if sr != SR:
            y = sig.resample_poly(y, SR // 100 * 1, sr // 100, axis=0).astype(np.float32)
        if y.shape[1] == 1:
            y = np.repeat(y, 2, axis=1)
        self.y, self.key, self.short = y[:, :2], key, short
        m = self.y.mean(axis=1)
        h = self.HOP
        env = np.sqrt(np.add.reduceat(m ** 2, np.arange(0, len(m), h)) / h) + 1e-9
        db = 20 * np.log10(env)
        pk = db.max()
        self.onset = max(0, int(np.argmax(db > pk - 40)) * h - int(0.004 * SR))
        if short:
            ipk = int(np.argmax(db))
            self.peak = float(np.sqrt(np.mean(m[max(0, ipk * h - 720):ipk * h + 720] ** 2)))
            self.tune = self._tune(m, self.onset + int(0.03 * SR), self.onset + int(0.15 * SR))
            return
        # the plateau: from where the swell is within 4 dB of the held level, to where it starts to end
        on = self.onset // h
        late = db[on + 50:max(on + 60, len(db) - 60)]
        level = np.median(late) if len(late) else pk
        above = np.where(db[on:] > level - 4)[0]
        self.plateau = (on + (above[0] if len(above) else 30)) * h
        ends = np.where(db > level - 12)[0]
        self.end = int(ends[-1]) * h
        self.level = 10 ** (level / 20)
        self._env = env
        self._flat = {}
        self.tune = self._tune(m, self.plateau, min(self.end, self.plateau + 2 * SR))
        self._m = m
        self._wobble = None
        self._noise_fir = None

    def flat_over(self, s):
        """The flattening gain, per hop: the held level over the envelope smoothed over s seconds. Over 120 ms it
        also takes out about 40% of the level movement at a vibrato's rate (5-6 Hz); over 400 ms only the swell."""
        k = int(round(s / (self.HOP / SR)))
        if k not in self._flat:
            self._flat[k] = np.clip(self.level / _smooth(self._env, k), 0.25, 4.0).astype(np.float32)
        return self._flat[k]

    @property
    def noise_fir(self):
        """A filter giving white noise this recording's spectral envelope (its held tone's spectrum smoothed over
        a third of an octave, so the harmonics' peaks are gone), above 700 Hz; unit gain in rms."""
        if self._noise_fir is None:
            seg = self._m[self.plateau:min(self.end, self.plateau + 2 * SR)]
            f, p = sig.welch(seg, SR, nperseg=4096)
            lf = np.log2(np.maximum(f, 20))
            sm = np.array([p[np.abs(lf - v) < 1 / 6].mean() for v in lf])
            sm *= 1 / (1 + (700 / np.maximum(f, 1)) ** 4)
            h = sig.firwin2(1023, f / (SR / 2), np.sqrt(sm / sm.max()))
            self._noise_fir = (h / np.sqrt(np.sum(h ** 2))).astype(np.float32)
        return self._noise_fir

    @property
    def wobble_std(self):
        """Cents (std) of the recording's own pitch movement through its held part."""
        return float(np.std(self.wobble[self.plateau // self.HOP:self.end // self.HOP]))

    @property
    def wobble(self):
        """The recording's own pitch movement (vibrato, drift) in cents about its tuning, per hop."""
        if self._wobble is None:
            f0 = 440 * 2 ** ((self.key - 69 + self.tune / 100) / 12)
            t = np.arange(len(self._m)) / SR
            z = self._m * np.exp(-2j * np.pi * f0 * t)
            sos = sig.butter(4, min(0.3 * f0, 40) / (SR / 2), output="sos")
            z = sig.sosfiltfilt(sos, z.real) + 1j * sig.sosfiltfilt(sos, z.imag)
            dev = np.diff(np.unwrap(np.angle(z)), append=0.0) * SR / (2 * np.pi)
            c = 1200 * np.log2(np.maximum(f0 + dev, f0 / 2) / f0)
            c = np.clip(c[::self.HOP], -100, 100)
            c[:self.plateau // self.HOP] = c[self.plateau // self.HOP]
            c[self.end // self.HOP:] = 0.0
            self._wobble = c.astype(np.float32)
        return self._wobble

    def _tune(self, m, a, b):
        """Cents the recording sits above its key, from the fundamental's phase (complex demodulation)."""
        f0 = 440 * 2 ** ((self.key - 69) / 12)
        x = m[a:b]
        if len(x) < SR // 50:
            return 0.0
        t = np.arange(len(x)) / SR
        z = x * np.exp(-2j * np.pi * f0 * t)
        sos = sig.butter(4, min(0.3 * f0, 40) / (SR / 2), output="sos")
        z = sig.sosfiltfilt(sos, z.real) + 1j * sig.sosfiltfilt(sos, z.imag)
        dev = np.diff(np.unwrap(np.angle(z))) * SR / (2 * np.pi)
        dev = dev[len(dev) // 10: -len(dev) // 10 or None]
        c = 1200 * np.log2((f0 + np.median(dev)) / f0)
        return float(np.clip(c, -60, 60))


class Samples:
    """An instrument's recordings, one per key or every few keys."""
    _cache = {}

    def __init__(self, spec, short=False):
        folder, pattern, octave = spec
        root = folder if os.path.isabs(folder) else os.path.join(paths.sso(), "Samples", folder)
        self.dir, self.short = root, short
        self.files = {}
        for f in os.listdir(self.dir):
            m = re.match(pattern, f)
            if m:
                self.files[_midi(m.groups(), octave)] = os.path.join(self.dir, f)
        if not self.files:
            raise FileNotFoundError(f"no recordings match {pattern} in {self.dir}")
        self.keys = np.array(sorted(self.files))

    def near(self, midi, alt=0):
        """The key to play `midi` from: the nearest recorded one, or for alt=+-1 the next one up or down."""
        i = int(np.argmin(np.abs(self.keys - midi)))
        return int(self.keys[int(np.clip(i + alt, 0, len(self.keys) - 1))])

    def get(self, key):
        path = self.files[key]
        if path not in Samples._cache:
            Samples._cache[path] = Recording(path, key, self.short)
        return Samples._cache[path]


def _read(y, pos):
    """y (n, 2) read at fractional positions (cubic Hermite); zero outside."""
    n = len(y)
    i = np.floor(pos).astype(np.int64)
    f = (pos - i).astype(np.float32)[:, None]
    def at(k):
        k = np.clip(k, 0, n - 1)
        return y[k]
    p0, p1, p2, p3 = at(i - 1), at(i), at(i + 1), at(i + 2)
    c1 = 0.5 * (p2 - p0)
    c2 = p0 - 2.5 * p1 + 2 * p2 - 0.5 * p3
    c3 = 0.5 * (p3 - p0) + 1.5 * (p1 - p2)
    out = ((c3 * f + c2) * f + c1) * f + p1
    out[(i < 0) | (i >= n - 1)] = 0
    return out


DEFAULT = dict(
    jitter=0.006,        # s, timing spread of each stroke
    lean=0.0,            # s, played this much early (negative) or late
    bite=2.0,            # dB, the bite's peak over the held tone on a planted stroke
    bite_short=-2.0,     # dB, on a short stroke (under 0.2 s) after a longer one: lighter
    attack=0.07,         # s, the tone fades in under the bite by then
    ease=-1.2,           # dB per second the level eases through a held note (floor -3 dB)
    release=0.06,        # s, the bow stopping: the tone falls 12 dB in this time
    ring=0.45,           # s, then the string's ring falls a further 48 dB in this time
    tune=3.0,            # cents, spread of each stroke's intonation
    vel_db=14.0,         # dB of level per unit of velocity
    accent=(1.0, 0.0, 0.5, 0.0),   # dB on beats 1-4 of a bar, onsets on the beat only
    offbeat=-1.0,        # dB on a note that starts off the beat (the short one of a dotted pair)
    vary=True,           # repeated pitches from other places in the recording, and from neighbouring keys
    flat=True,           # flatten the recording's own swell (True: over 120 ms; or the smoothing in seconds)
    grace=0.5,           # a note this many sixteenths long or less, joined to the next, is a grace
    detune=0.0,          # cents, the whole player
    devib=0.0,           # share of a recording's own pitch wobble (vibrato) taken out, 0..1
    vib_to=None,         # cents (std): instead of a share, bring each recording's own wobble to this size (Solo
                         # Violin 2's vibrato recordings range from 8 to 27 cents)
    scoop=None,          # (mean, spread, s): a planted stroke starts this many cents off its note, settling with
                         # this time constant (real fiddlers: from 5-40 cents below, settled in 20-75 ms)
    wander=0.0,          # cents (std) of the finger's irregular movement through a note, mostly 0.7-7 Hz
    noise=None,          # (dB, dB): bow noise under the held tone while the bow moves, and the scratch at the
                         # stroke's start over that
    scratch=(0.0008, 0.035),   # s: the scratch's rise and fall
)


class Bowed:
    """A player for players.py: these tracks' notes bowed one stroke each.
    sustain, bite: sample specs (see VIOLIN_2); bite=None makes strokes from the tone alone."""

    def __init__(self, sustain, *tracks, bite=None, keep=None, style=None, seed=0):
        self.sustain = Samples(sustain)
        self.bite = Samples(bite, short=True) if bite else None
        self.tracks, self.keep, self.seed = tracks, keep, seed
        self.st = dict(DEFAULT, **(style or {}))

    # ------------------------------------------------------------------ the strokes in a window

    def strokes(self, sc):
        """Group the notes into strokes: [(start s, dur s, [(t from stroke start, midi)], [chord midis], vel, pos16)].
        Notes starting together are one stroke on two strings; a grace joins the stroke of the note after it."""
        notes = sorted((n for t in self.tracks if t in sc.tracks for n in sc.tracks[t].notes
                        if self.keep is None or self.keep(n)), key=lambda n: (n.start, n.midi))
        groups = []
        for n in notes:
            if groups and abs(groups[-1][0].start - n.start) < 1e-4:
                groups[-1].append(n)
            else:
                groups.append([n])
        out, i = [], 0
        while i < len(groups):
            g = groups[i]
            nxt = groups[i + 1] if i + 1 < len(groups) else None
            if (len(g) == 1 and g[0].dur16 <= self.st["grace"] + 1e-6 and nxt is not None
                    and abs(nxt[0].start - (g[0].start + g[0].dur)) < 0.02):
                # a grace: the stroke starts on it and steps to the main note
                main = nxt
                path = [(0.0, g[0].midi), (main[0].start - g[0].start, main[0].midi)]
                out.append(dict(start=g[0].start, dur=main[0].start + main[0].dur - g[0].start, path=path,
                                chord=[n.midi for n in main], vel=main[0].vel, pos16=main[0].pos16,
                                grace_vel=g[0].vel, main_at=main[0].start - g[0].start))
                i += 2
                continue
            out.append(dict(start=g[0].start, dur=max(n.dur for n in g), path=[(0.0, g[0].midi)],
                            chord=[n.midi for n in g], vel=g[0].vel, pos16=g[0].pos16))
            i += 1
        return out

    def __call__(self, sc, a0, t1):
        st = self.st
        rng = np.random.default_rng(self.seed)
        strokes = self.strokes(sc)
        tail = st["release"] + st["ring"] + 0.1
        n_out = int((t1 - a0 + tail + 1.0) * SR)
        out = np.zeros((n_out, 2), np.float32)
        recent = []                                          # (midi, alt) of the last strokes, for variety
        any_note = False
        prev_dur = None
        for k, s in enumerate(strokes):
            # every stroke draws its randomness, in or out of the window, so a window renders like the whole
            jit = rng.normal(0, st["jitter"])
            tune = rng.normal(0, st["tune"])
            r_off, r_alt, r_bite = rng.uniform(0, 1), rng.uniform(0, 1), rng.uniform(-0.8, 0.8)
            dur_prev, prev_dur = prev_dur, s["dur"]
            t_on = s["start"] + st["lean"] + jit
            if t_on >= t1 or t_on + s["dur"] + tail < a0:
                recent.append((s["chord"][0], 0))
                continue
            any_note = True
            beat = sc.in_bar(s["pos16"]) / 4
            acc = st["accent"][int(beat)] if abs(beat - round(beat)) < 1e-6 and round(beat) < 4 else st["offbeat"]
            level_db = st["vel_db"] * (s["vel"] - 0.8) + acc
            short = s["dur"] < 0.2
            bite_db = (st["bite_short"] if short and dur_prev and dur_prev > s["dur"] else st["bite"]) + r_bite
            for j, m in enumerate(s["chord"]):
                path = [(t, mm + (m - s["chord"][0])) for t, mm in s["path"]]
                rep = sum(1 for pm, _ in recent[-3:] if pm == m)
                alt = 0
                if st["vary"] and rep:
                    alt = (1 if r_alt < 0.5 else -1) if rep == 1 else (-1 if r_alt < 0.5 else 1)
                life = np.random.default_rng([self.seed, k, j])
                y = self.stroke(path, s["dur"], tune + j * 1.5, level_db, bite_db, alt, r_off, s, j, life)
                i0 = int(round((t_on - a0) * SR))
                if i0 < 0:
                    y, i0 = y[-i0:], 0
                if i0 < n_out:
                    seg = y[:n_out - i0]
                    out[i0:i0 + len(seg)] += seg
            recent.append((s["chord"][0], 0))
        return out if any_note else None

    # ------------------------------------------------------------------ one stroke on one string

    def finger(self, t, dur, s, life):
        """Cents the finger puts on the written pitch through one stroke: the approach from below at a planted
        start, and the irregular movement of a hand that isn't holding still."""
        st = self.st
        c = np.zeros(len(t))
        if st["scoop"] and "main_at" not in s:
            m, sd, tau = st["scoop"]
            c0 = float(np.clip(life.normal(m, sd), m - 2.5 * sd, 4.0))
            c += c0 * np.exp(-t / (tau * life.uniform(0.6, 1.5)))
        if st["wander"]:
            nc = int(t[-1] * 100) + 2
            w = sig.sosfilt(sig.butter(2, [0.7, 7.0], "band", fs=100, output="sos"), life.standard_normal(nc + 300))[300:]
            w *= st["wander"] * (0.6 + 0.4 * min(1.0, dur / 0.6)) / (w.std() + 1e-9)
            c += np.interp(t, np.arange(nc) / 100, w)
        return c

    def bow_noise(self, rec, t, semis, dur, env, bite_db, life):
        """The hair on the string: noise with the recording's spectral envelope, pulsed at the string's period
        (it comes from the slip, once a cycle, so it belongs to the tone rather than sounding beside it), under
        the tone while the bow moves; and the scratch where the stroke starts, before the string has settled."""
        db, scratch_db = self.st["noise"]
        n = len(t)
        z = sig.fftconvolve(life.standard_normal(n + 1022), rec.noise_fir, mode="valid")[:n]
        phase = 2 * np.pi * np.cumsum(440 * 2 ** ((semis - 69) / 12)) / SR
        z *= (1 + 0.8 * np.cos(phase)) / np.sqrt(1.32)
        moving = env * np.clip(1 - (t - dur) / self.st["release"], 0, 1)
        # the scratch: irregular (the string slips more than once a cycle until it settles), sharp where the hair
        # catches, gone in a few tens of milliseconds
        m = min(n, int(0.2 * SR))
        zs = sig.fftconvolve(life.standard_normal(m + 1022), rec.noise_fir, mode="valid")[:m]
        ts = t[:m]
        rise, fall = self.st["scratch"]
        sc = 10 ** ((scratch_db + bite_db - self.st["bite"]) / 20) * (1 - np.exp(-ts / rise)) * np.exp(-ts / fall)
        out = z * 10 ** (db / 20) * moving
        out[:m] += zs * 10 ** (db / 20) * sc
        return out.astype(np.float32)

    def stroke(self, path, dur, cents, level_db, bite_db, alt, r_off, s, string, life=None):
        st = self.st
        life = life if life is not None else np.random.default_rng(0)
        main = path[-1][1]
        key = self.sustain.near(main, alt)
        rec = self.sustain.get(key)
        tail = st["release"] + st["ring"]
        n = int((dur + tail) * SR)
        t = np.arange(n) / SR
        # pitch: the path in semitones, each step a 6 ms raised cosine; then relative to the recording
        semis = np.full(n, float(path[0][1]))
        for (ta, ma), (tb, mb) in zip(path, path[1:]):
            w = np.clip((t - tb + 0.003) / 0.006, 0, 1)
            semis += (mb - ma) * (0.5 - 0.5 * np.cos(np.pi * w))
        semis += self.finger(t, dur, s, life) / 100
        rate = 2 ** ((semis - key + (cents + st["detune"] - rec.tune) / 100) / 12)
        # where in the recording to read from: past its swell, a different place for each stroke
        need = float(np.sum(rate)) + SR * 0.05
        lo = rec.plateau if st["flat"] else rec.onset
        hi = rec.end - need
        start = lo + r_off * min(0.35 * SR, max(0.0, hi - lo)) if hi > lo else max(rec.onset, rec.end - need)
        pos = start + np.concatenate([[0.0], np.cumsum(rate[:-1])])
        devib = st["devib"]
        if st["vib_to"] is not None:                         # each recording's own vibrato brought to one size
            devib = float(np.clip(1 - st["vib_to"] / (rec.wobble_std + 1e-6), 0, 1))
        if devib:                                            # take out part of the recording's own vibrato
            w = np.interp(pos / Recording.HOP, np.arange(len(rec.wobble)), rec.wobble)
            rate = rate * 2 ** (-devib * w / 1200)
            pos = start + np.concatenate([[0.0], np.cumsum(rate[:-1])])
        y = _read(rec.y, pos)
        if st["flat"]:
            fl = rec.flat_over(0.12 if st["flat"] is True else st["flat"])
            y *= np.interp(pos / Recording.HOP, np.arange(len(fl)), fl)[:, None] / rec.level
        else:
            y /= rec.level
        # the bow: the tone fades in under the bite, eases through the note, stops and rings
        env = np.ones(n, np.float32)
        a = st["attack"] if self.bite is not None else st["attack"] * 0.8
        env *= np.where(t < a, 0.5 - 0.5 * np.cos(np.pi * np.clip(t / a, 0, 1)), 1.0)
        ease = np.maximum(st["ease"] * np.maximum(t - 0.15, 0), -3.0)
        env *= 10 ** (ease / 20)
        e = t - dur
        rel = np.where(e < 0, 1.0, np.where(e < st["release"], 10 ** (-12 * e / st["release"] / 20),
                                           10 ** ((-12 - 48 * (e - st["release"]) / st["ring"]) / 20)))
        env *= rel
        if "main_at" in s:                                   # the note after a grace leans a little
            ta = s["main_at"]
            env *= 1 + 0.18 * np.exp(-np.maximum(t - ta, 0) / 0.12) * (t >= ta)
            env *= np.where(t < ta, 0.75, 1.0)
        # once the bow stops the string rings on darker: its upper partials die first
        k = int(dur * SR)
        if k < n:
            r = y[k:]
            dark = sig.sosfilt(sig.butter(1, 1400 / (SR / 2), output="sos"), r, axis=0)
            w = (1 - np.exp(-(t[k:] - dur) / 0.06))[:, None]
            m = slice(0, int(0.05 * SR))
            g = np.clip(np.sqrt(np.mean(r[m] ** 2) / (np.mean(dark[m] ** 2) + 1e-12)), 1.0, 1.6)
            y[k:] = r * (1 - w) + dark * w * g
        y *= env[:, None]
        if st["noise"]:
            y += self.bow_noise(rec, t, semis, dur, env, bite_db, life)[:, None]
        # the bite: a short recording of the same note, its start under the tone's fade-in
        if self.bite is not None:
            bkey = self.bite.near(path[0][1], alt)
            b = self.bite.get(bkey)
            nb = min(n, int(0.4 * SR))
            brate = 2 ** ((semis[:nb] - bkey + (cents + st["detune"] - b.tune) / 100) / 12)
            bpos = b.onset + np.concatenate([[0.0], np.cumsum(brate[:-1])])
            by = _read(b.y, bpos) / b.peak * 10 ** (bite_db / 20) * 0.75
            tb = t[:nb]
            bw = np.where(tb < 0.12, 1.0, np.exp(-(tb - 0.12) / 0.06)).astype(np.float32)
            bw *= np.where(t[:nb] - dur > 0, rel[:nb], 1.0)
            if "main_at" in s:
                by *= 10 ** (-3 / 20)
            y[:nb] += by * bw[:, None]
        return (y * 10 ** (level_db / 20)).astype(np.float32)
