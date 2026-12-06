"""A music engine in numpy: synthesised instruments, effects, a small sequencer, mastering and a loop export.

Everything is synthesised here; nothing is sampled. A piece is a Python script that builds Parts (a tempo and a
number of 4/4 bars, positions counted in sixteenths) holding named tracks of notes, each track on one of the
instruments below, and defines `make()` returning the Part to play. See examples/walk.py for a small one.

    python engine.py PIECE.py [--out file.mp3] [--lufs -14.5] [--rt60 2.4]     the composer's own render

perform/score.py reads such a script's notes (and its NAME, TITLE, SECTIONS, GRID, LABELS and docstring) so a
performance can be made of it with other sounds; `export` cuts an intro and a seamless loop for a game.

Claude Fable 5.2, 2026-11-18 (for a game's music; then the engine the Corpus composing pieces were written in, with
four chord types added).
"""
import hashlib
import json
import os
import re
import subprocess
import wave
from fractions import Fraction

import numpy as np
import scipy.signal as sig
from scipy.ndimage import minimum_filter1d, uniform_filter1d

SR = 48000
TAU = 2 * np.pi


# ---------------------------------------------------------------- pitch and harmony

_NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_QUAL = {
    "": [0, 4, 7], "m": [0, 3, 7], "5": [0, 7], "7": [0, 4, 7, 10], "m7": [0, 3, 7, 10],
    "maj7": [0, 4, 7, 11], "sus4": [0, 5, 7], "sus2": [0, 2, 7], "dim": [0, 3, 6],
    "add9": [0, 4, 7, 14], "m9": [0, 3, 7, 10, 14], "aug": [0, 4, 8], "6": [0, 4, 7, 9],
    "maj9": [0, 4, 7, 11, 14], "m11": [0, 3, 7, 10, 17], "69": [0, 4, 7, 9, 14], "sus9": [0, 5, 7, 10, 14],
}


def hz(m):
    return 440.0 * 2.0 ** ((m - 69) / 12.0)


def pitch(name):
    """'c#5' -> 73. Middle C is c4 = 60."""
    m = re.fullmatch(r"([a-g])([#b]*)(-?\d)", name)
    if not m:
        raise ValueError(f"bad pitch {name!r}")
    return 12 * (int(m[3]) + 1) + _NOTE[m[1]] + m[2].count("#") - m[2].count("b")


def chord(sym, tr=0):
    """'F#m7' -> (root pitch class, [pitch classes]), transposed by tr semitones."""
    m = re.fullmatch(r"([A-G])([#b]?)(.*)", sym)
    root = (_NOTE[m[1].lower()] + (m[2] == "#") - (m[2] == "b") + tr) % 12
    return root, [(root + i) % 12 for i in _QUAL[m[3]]]


def voicing(sym, lo, n=4, tr=0):
    """n chord tones going up from the first one at or above midi `lo`."""
    _, pcs = chord(sym, tr)
    out, m = [], lo
    while len(out) < n:
        if m % 12 in pcs:
            out.append(m)
        m += 1
    return out


def root(sym, lo=28, tr=0):
    """The chord's root as the first such note at or above `lo` (28 = E1)."""
    r, _ = chord(sym, tr)
    return lo + (r - lo) % 12


def parse(text):
    """A melodic line -> [(start16, dur16, [midis], accent, gate)].

    Tokens are `pitch.dur` with dur in sixteenths (`c#5.2` an eighth, `a4.4/3` a triplet
    quarter); `r.dur` rests, `-.dur` holds the previous note longer, `[a3,c4,e4].8` is a
    chord. `!` after a token accents it and `'` plays it short. Bars are split by `|` and
    each must add up to 16, which catches most typos.
    """
    out, pos = [], Fraction(0)
    for bi, bar in enumerate(text.split("|")):
        if not bar.strip():
            continue
        start = pos
        for tok in bar.split():
            m = re.fullmatch(r"(\[[^\]]+\]|[a-g][#b]*-?\d|r|-)\.([\d/]+)([!']*)", tok)
            if not m:
                raise ValueError(f"bad token {tok!r} in bar {bi + 1}")
            dur = Fraction(m[2])
            if m[1] == "-":
                s, d, p, a, g = out[-1]
                out[-1] = (s, d + dur, p, a, g)
            elif m[1] != "r":
                ps = [pitch(x) for x in m[1].strip("[]").split(",")]
                out.append((pos, dur, ps, "!" in m[3], 0.5 if "'" in m[3] else 1.0))
            pos += dur
        if pos - start != 16:
            raise ValueError(f"bar {bi + 1} adds up to {float(pos - start)}, not 16: {bar.strip()!r}")
    return out


# ---------------------------------------------------------------- building blocks

def rng_for(*key):
    return np.random.default_rng(int(hashlib.md5(repr(key).encode()).hexdigest()[:8], 16))


def adsr(n, dur, a, d, s, r):
    t = np.arange(n) / SR
    env = np.where(t < a, t / a, s + (1 - s) * np.exp(-(t - a) / d))
    return env * (1 - np.clip((t - dur) / r, 0, 1)) ** 2


def pan(mono, p):
    """Equal-power pan, p from -1 (left) to 1 (right)."""
    a = (p + 1) * np.pi / 4
    return np.stack([mono * np.cos(a), mono * np.sin(a)], axis=1)


_sos = {}


def filt(x, kind, fc, order=2):
    key = (kind, fc if np.isscalar(fc) else tuple(fc), order)
    if key not in _sos:
        _sos[key] = sig.butter(order, np.asarray(fc) / (SR / 2), kind, output="sos")
    return sig.sosfilt(_sos[key], x, axis=0)


def saw(freq, n, phase=0.0):
    """A saw with polyBLEP steps; freq a number or an array of Hz."""
    dt = np.broadcast_to(np.asarray(freq, dtype=np.float64) / SR, (n,))
    ph = (phase + np.cumsum(dt) - dt) % 1.0
    y = 2 * ph - 1
    m = ph < dt
    u = ph[m] / dt[m]
    y[m] -= u + u - u * u - 1
    m = ph > 1 - dt
    u = (ph[m] - 1) / dt[m]
    y[m] -= u * u + u + u + 1
    return y


def supersaw(f, n, detune=0.2, voices=7, key=0, width=0.9):
    """Detuned saws spread across the stereo field; detune is the outer voice in semitones."""
    rng = rng_for("supersaw", key, round(float(np.mean(f)), 3))
    out = np.zeros((n, 2))
    for o in np.linspace(-1, 1, voices) if voices > 1 else [0.0]:
        y = saw(f * 2 ** (o * detune / 12), n, rng.random())
        out += pan(y * (1.0 if abs(o) > 1e-9 else 1.3), o * width * (1 if rng.random() < 0.5 else -1))
    return out / np.sqrt(voices)


def sweep_lowpass(x, fc, block=128):
    """A resonant-free lowpass whose cutoff follows the per-sample array fc."""
    out = np.empty_like(x)
    zi = np.zeros((2, x.shape[1]))
    for i in range(0, len(x), block):
        w = TAU * min(float(fc[i]), 0.45 * SR) / SR
        al = np.sin(w) / (2 * 0.9)
        c = np.cos(w)
        b = np.array([(1 - c) / 2, 1 - c, (1 - c) / 2]) / (1 + al)
        a = np.array([1.0, -2 * c / (1 + al), (1 - al) / (1 + al)])
        out[i:i + block], zi = sig.lfilter(b, a, x[i:i + block], axis=0, zi=zi)
    return out


# ---------------------------------------------------------------- pitched instruments
# Each takes (midi, seconds held, velocity 0..1, options) and returns stereo samples,
# ringing a little past the held time. Peak is around 0.5-1 at full velocity.

def trumpet(midi, dur, vel=1.0, bright=1.0):
    """The lead: a bright brass section of two, built harmonic by harmonic so the tone
    opens with the attack and never aliases."""
    f = hz(midi)
    n = int((dur + 0.10) * SR)
    t = np.arange(n) / SR
    fc = (1450 + 2900 * vel * bright) * (0.6 + 0.4 * np.exp(-t / 0.16)) * np.minimum(1, 0.3 + t / 0.018)
    kmax = max(1, min(40, int(0.45 * SR / f)))
    out = np.zeros((n, 2))
    for v, (cents, p) in enumerate([(-2.5, -0.45), (2.5, 0.45)]):
        vib = 1 + 0.0045 * np.clip((t - 0.18) / 0.3, 0, 1) * np.sin(TAU * (5.3 + 0.4 * v) * t + v)
        fr = f * 2 ** (cents / 1200) * (1 - 0.014 * np.exp(-t / 0.02)) * vib
        ph = TAU * np.cumsum(fr) / SR
        y = np.zeros(n)
        for k in range(1, kmax + 1):
            fk = k * f
            a = k ** -0.7 * (1 + 0.9 * np.exp(-((fk - 1400) / 600) ** 2))
            y += a / np.sqrt(1 + (fk / fc) ** 5) * np.sin(k * ph)
        out += pan(y, p)
    return out * (adsr(n, dur, 0.014, 0.12, 0.8, 0.08) * vel ** 1.2 * 0.2)[:, None]


def piano(midi, dur, vel=1.0):
    """A bright piano: stretched partials in two slightly detuned strings, each partial
    with a fast and a slow decay, and a soft hammer knock."""
    f = hz(midi)
    ring = min(dur, 6.0)
    n = int((ring + 0.3) * SR)
    t = np.arange(n) / SR
    rng = rng_for("piano", midi)
    inh = 1.2e-4 * (f / 261.6) ** 1.3
    t0 = float(np.clip(2.8 * (261.6 / f) ** 0.55, 0.3, 5.0))
    y = np.zeros(n)
    for k in range(1, max(2, min(36, int(0.45 * SR / f))) + 1):
        fk = k * f * np.sqrt(1 + inh * k * k)
        if fk > 0.46 * SR:
            break
        a = k ** -0.9 * np.exp(-k * 0.10 / (0.45 + 0.9 * vel)) * (0.25 + abs(np.sin(np.pi * k / 7.5)))
        tau = t0 * k ** -0.75
        env = 0.7 * np.exp(-t / (tau * 0.22)) + 0.3 * np.exp(-t / tau)
        y += a * env * (np.sin(TAU * fk * t + rng.random() * TAU)
                        + np.sin(TAU * fk * 1.0007 * t + rng.random() * TAU)) * 0.5
    knock = filt(rng.standard_normal(n), "low", min(4 * f, 5000)) * np.exp(-t / 0.006) * 0.5
    y = (y + knock) * np.minimum(1, t / 0.002) * np.exp(-np.clip(t - ring, 0, None) / 0.07)
    y[-64:] *= np.linspace(1, 0, 64)
    return pan(y, float(np.clip((midi - 66) / 60, -0.35, 0.35))) * vel ** 1.3 * 0.42


def bell(midi, dur, vel=1.0):
    """A glassy FM bell for sparkle; rings by itself whatever the held time."""
    f = hz(midi)
    n = int(1.6 * SR)
    t = np.arange(n) / SR
    soft = min(1.0, 1500 / f)  # less modulation up high, where its sidebands would fold over
    y = np.sin(TAU * f * t + 2.4 * soft * np.exp(-t / 0.22) * np.sin(TAU * 3.5 * f * t))
    y += 0.4 * np.sin(TAU * 2 * f * t + 1.2 * soft * np.exp(-t / 0.1) * np.sin(TAU * 7.0 * f * t)) * (f < 1700)
    y *= np.exp(-t / 0.42) * np.minimum(1, t / 0.001)
    y[-256:] *= np.linspace(1, 0, 256)
    return pan(y, float(rng_for("bell", midi).uniform(-0.5, 0.5))) * vel * 0.3


def pluck(midi, dur, vel=1.0, bright=1.0):
    """The trance pluck: a small supersaw whose filter snaps shut after the attack."""
    f = hz(midi)
    n = int((dur + 0.3) * SR)
    t = (np.arange(n) / SR)[:, None]
    raw = supersaw(f, n, 0.14, 3, key="pluck", width=0.6)
    dark = filt(raw, "low", 500 + 300 * bright)
    mid = filt(raw, "low", 2600 * bright)
    top = filt(raw, "low", min(10000 * bright, 20000))
    y = dark + (mid - dark) * np.exp(-t / 0.13) + (top - mid) * np.exp(-t / 0.035)
    amp = np.minimum(1, t / 0.002) * (0.25 + 0.75 * np.exp(-t / 0.16)) * (1 - np.clip((t - dur) / 0.25, 0, 1)) ** 2
    return y * amp * vel * 0.55


def sawlead(midi, dur, vel=1.0, cutoff=6000.0, detune=0.2, attack=0.006, release=0.14):
    """The big supersaw, for chords and for doubling the lead."""
    f = hz(midi)
    n = int((dur + release + 0.01) * SR)
    y = filt(supersaw(f, n, detune, 7, key="lead"), "low", cutoff)
    y = filt(y, "high", 120.0)
    return y * (adsr(n, dur, attack, 0.3, 0.85, release) * vel * 0.4)[:, None]


def strings(midi, dur, vel=1.0, attack=0.09, release=0.3, bright=1.0):
    """An ensemble of saws, soft-edged; short attack and held time make it spiccato."""
    f = hz(midi)
    n = int((dur + release + 0.01) * SR)
    t = np.arange(n) / SR
    vib = 1 + 0.003 * np.clip((t - 0.2) / 0.4, 0, 1) * np.sin(TAU * 5.1 * t)
    y = filt(supersaw(f * vib, n, 0.17, 5, key="strings", width=0.8), "low", min(2000 * bright + 2.5 * f, 9000))
    y = filt(y, "high", 140.0)
    return y * (adsr(n, dur, attack, 0.5, 0.8, release) * vel * 0.45)[:, None]


def choir(midi, dur, vel=1.0):
    """A wordless 'ah': three singers' harmonics shaped by vowel formants."""
    f = hz(midi)
    n = int((dur + 0.45) * SR)
    t = np.arange(n) / SR
    rng = rng_for("choir", midi)
    formants = [(650, 130, 1.0), (1080, 150, 0.55), (2650, 260, 0.2), (3300, 300, 0.1)]
    out = np.zeros((n, 2))
    for v, p in enumerate([-0.7, 0.0, 0.7]):
        fr = f * 2 ** (rng.uniform(-8, 8) / 1200) * (1 + 0.005 * np.sin(TAU * rng.uniform(4.6, 5.8) * t + rng.random() * 6))
        ph = TAU * np.cumsum(fr) / SR
        y = np.zeros(n)
        for k in range(1, min(40, int(0.45 * SR / f)) + 1):
            a = k ** -1.0 * (0.03 + sum(g * np.exp(-((k * f - c) / w) ** 2) for c, w, g in formants))
            y += a * np.sin(k * ph + rng.random() * TAU)
        out += pan(y, p)
    return out * (adsr(n, dur, 0.16, 0.5, 0.9, 0.4) * vel * 0.5)[:, None]


def bass(midi, dur, vel=1.0):
    """Trance bass: a sub sine under two saws whose filter plucks open on each note."""
    f = hz(midi)
    n = int((dur + 0.05) * SR)
    t = np.arange(n) / SR
    raw = saw(f, n, 0.1) + 0.7 * saw(f * 1.006, n, 0.6) + 0.5 * saw(2 * f, n, 0.3)
    dark = filt(raw, "low", 260.0)
    y = dark + (filt(raw, "low", 1700.0) - dark) * (0.25 + 0.75 * np.exp(-t / 0.08))
    y = np.tanh(1.3 * (0.6 * y + 0.6 * np.sin(TAU * f * t)))
    y *= np.minimum(1, t / 0.004) * (1 - np.clip((t - dur) / 0.04, 0, 1))
    return pan(y, 0.0) * vel * 0.75


# Glass, for the first boss: struck, plucked, bowed and blown.

def bellpiano(midi, dur, vel=1.0):
    """A bright bell-piano: an FM tine with a glassy 'ting' on top, in two detuned halves."""
    f = hz(midi)
    ring = min(dur, 4.0)
    n = int((ring + 0.35) * SR)
    t = np.arange(n) / SR
    tau = float(np.clip(1.5 * (523.0 / f) ** 0.5, 0.35, 3.0))
    soft = min(1.0, 1300 / f)
    out = np.zeros((n, 2))
    for cents, p in ((-2.5, -0.5), (2.5, 0.5)):
        w = TAU * f * 2 ** (cents / 1200) * t
        body = np.sin(w + ((1.2 + 1.8 * vel) * soft * np.exp(-t / 0.3) + 0.3 * soft) * np.sin(w))
        ting = np.sin(4 * w + 1.3 * soft * np.exp(-t / 0.05) * np.sin(7 * w)) * np.exp(-t / 0.11) * 0.3 * (4 * f < 0.4 * SR)
        out += pan(body * np.exp(-t / tau) + ting, p)
    env = np.minimum(1, t / 0.0015) * np.exp(-np.clip(t - ring, 0, None) / 0.09)
    env[-64:] *= np.linspace(1, 0, 64)
    return out * (env * vel ** 1.2 * 0.36)[:, None]


def glasspluck(midi, dur, vel=1.0):
    """The arpeggio's voice: a short glass note, bright for an instant."""
    f = hz(midi)
    n = int(0.6 * SR)
    t = np.arange(n) / SR
    soft = min(1.0, 1200 / f)
    out = np.zeros((n, 2))
    for cents, p in ((-4, -0.5), (4, 0.5)):
        w = TAU * f * 2 ** (cents / 1200) * t
        out += pan(np.sin(w + 2.2 * soft * np.exp(-t / 0.045) * np.sin(2 * w)), p)
    env = np.minimum(1, t / 0.001) * np.exp(-t / 0.13)
    env[-256:] *= np.linspace(1, 0, 256)
    return out * (env * vel * 0.4)[:, None]


def glasspad(midi, dur, vel=1.0):
    """A glass harmonica: near-pure tones that shimmer slowly, each a little apart."""
    f = hz(midi)
    n = int((dur + 0.7) * SR)
    t = np.arange(n) / SR
    rng = rng_for("glasspad", midi)
    out = np.zeros((n, 2))
    for p in (-0.8, 0.0, 0.8):
        w = TAU * f * 2 ** (rng.uniform(-7, 7) / 1200) * t + rng.random() * TAU
        y = np.sin(w) + 0.2 * np.sin(2 * w) + 0.1 * np.sin(3 * w + 1) + 0.05 * np.sin(4.2 * w) + 0.03 * np.sin(5.4 * w)
        out += pan(y * (1 + 0.3 * np.sin(TAU * rng.uniform(0.25, 0.8) * t + rng.random() * 6)), p)
    air = filt(rng.standard_normal((n, 2)), "band", [min(2 * f, 9000.0), min(5 * f, 14000.0)]) * 0.04
    return (out + air) * (adsr(n, dur, 0.22, 0.6, 0.9, 0.6) * vel * 0.2)[:, None]


def glasslead(midi, dur, vel=1.0):
    """A blown-glass flute that holds the notes the bells let go of."""
    f = hz(midi)
    n = int((dur + 0.12) * SR)
    t = np.arange(n) / SR
    fr = f * (1 + 0.005 * np.clip((t - 0.15) / 0.25, 0, 1) * np.sin(TAU * 5.6 * t))
    w = TAU * np.cumsum(fr) / SR
    y = np.sin(w) + 0.32 * np.sin(2 * w) + 0.14 * np.sin(3 * w) + 0.05 * np.sin(4 * w)
    breath = filt(rng_for("glasslead", midi).standard_normal(n), "band", [min(f, 6000.0), min(3 * f, 12000.0)])
    y += breath * (0.5 * np.exp(-t / 0.03) + 0.04)
    return pan(y, 0.0) * (adsr(n, dur, 0.022, 0.2, 0.85, 0.1) * vel * 0.3)[:, None]


def chime(midi, dur, vel=1.0, side=0.0):
    """Struck glass, a wind chime's tube: partials that are not quite a harmonic series."""
    f = hz(midi)
    n = int(1.8 * SR)
    t = np.arange(n) / SR
    k = float(np.clip((880.0 / f) ** 0.4, 0.5, 1.5))
    y = np.zeros(n)
    for ratio, a, tau in ((1.0, 1.0, 0.75), (2.76, 0.45, 0.4), (5.4, 0.22, 0.18), (8.93, 0.1, 0.08)):
        if f * ratio < 0.45 * SR:
            y += a * np.sin(TAU * f * ratio * t) * np.exp(-t / (tau * k))
    y *= np.minimum(1, t / 0.0008)
    y[-256:] *= np.linspace(1, 0, 256)
    return pan(y, side) * vel * 0.3


def musicbox(midi, dur, vel=1.0):
    f = hz(midi)
    n = int(1.2 * SR)
    t = np.arange(n) / SR
    y = np.sin(TAU * f * t) * np.exp(-t / 0.4) + 0.15 * np.sin(TAU * 2 * f * t) * np.exp(-t / 0.25)
    if 6.27 * f < 0.45 * SR:
        y += 0.3 * np.sin(TAU * 6.27 * f * t) * np.exp(-t / 0.03)
    y *= np.minimum(1, t / 0.001)
    y[-256:] *= np.linspace(1, 0, 256)
    return pan(y, float(np.clip((midi - 84) / 30, -0.4, 0.4))) * vel * 0.4


def bigbell(midi, dur, vel=1.0):
    """A great glass bell: a hum an octave under the note, long partials that beat slowly."""
    f = hz(midi)
    n = int(6.0 * SR)
    t = np.arange(n) / SR
    rng = rng_for("bigbell", midi)
    out = np.zeros((n, 2))
    for ratio, a, tau in ((0.5, 0.55, 3.2), (1.0, 1.0, 2.6), (2.0, 0.7, 1.9), (3.0, 0.45, 1.3),
                          (4.2, 0.3, 0.8), (5.4, 0.2, 0.5), (6.8, 0.12, 0.35)):
        for side in (0, 1):
            beat = rng.uniform(-0.6, 0.6)
            out[:, side] += a * np.sin(TAU * (f * ratio + beat) * t + rng.random() * TAU) * np.exp(-t / tau)
    out += filt(rng.standard_normal((n, 2)), "band", [300.0, 3000.0]) * np.exp(-t / 0.012)[:, None] * 0.5
    out *= np.minimum(1, t / 0.002)[:, None]
    out[-4096:] *= np.linspace(1, 0, 4096)[:, None]
    return out * vel * 0.3


def gust(midi=0, dur=3.0, vel=1.0):
    """Wind: noise that brightens and fades as it crosses from one side to the other
    (even midi left to right, odd the other way)."""
    n = int(dur * SR)
    u = np.arange(n) / n
    shape = np.sin(np.pi * u) ** 2
    y = sweep_lowpass(rng_for("gust", round(dur, 3), midi).standard_normal((n, 2)), 300 * (6000 / 300) ** shape)
    y = filt(y, "high", 250.0) * shape[:, None]
    a = (u if midi % 2 == 0 else 1 - u) * np.pi / 2
    return y * np.stack([np.cos(a), np.sin(a)], axis=1) * vel * 0.4


# ---------------------------------------------------------------- drums and effects
# Drums ignore pitch unless said; the same hit is the same samples every time.

def kick(midi=0, dur=0, vel=1.0):
    n = int(0.36 * SR)
    t = np.arange(n) / SR
    ph = TAU * np.cumsum(52 + 150 * np.exp(-t / 0.03) + 500 * np.exp(-t / 0.004)) / SR
    y = np.sin(ph) * np.exp(-t / 0.14) * (1 - np.clip((t - 0.26) / 0.1, 0, 1))
    y += filt(rng_for("kick").standard_normal(n), "high", 3000.0) * np.exp(-t / 0.003) * 0.25
    return pan(np.tanh(2.2 * y) / np.tanh(2.2), 0.0) * vel


def snare(midi=0, dur=0, vel=1.0):
    n = int(0.3 * SR)
    t = np.arange(n) / SR
    tone = np.sin(TAU * np.cumsum(190 + 130 * np.exp(-t / 0.012)) / SR) * np.exp(-t / 0.07)
    noise = filt(rng_for("snare").standard_normal(n), "band", [1200.0, 11000.0]) * np.exp(-t / (0.06 + 0.06 * vel))
    y = (0.7 * tone + 0.55 * noise) * np.minimum(1, t / 0.0008)
    y[-128:] *= np.linspace(1, 0, 128)
    return pan(np.tanh(1.5 * y), 0.0) * vel * 0.8


def clap(midi=0, dur=0, vel=1.0):
    n = int(0.3 * SR)
    t = np.arange(n) / SR
    rng = rng_for("clap")
    env = sum(np.where(t >= d, np.exp(-(t - d) / 0.006), 0) for d in (0, 0.011, 0.021)) * 0.6
    env += np.where(t >= 0.03, np.exp(-(t - 0.03) / 0.07), 0)
    y = filt(rng.standard_normal((n, 2)), "band", [900.0, 4200.0]) * env[:, None]
    y[-128:] *= np.linspace(1, 0, 128)[:, None]
    return y * vel * 0.5


def hat(midi=0, dur=0, vel=1.0, decay=0.028):
    """Closed at the default decay, open at about 0.15; midi picks one of a few takes."""
    n = int(min(decay * 7, 0.6) * SR)
    t = np.arange(n) / SR
    rng = rng_for("hat", midi, decay)
    y = filt(rng.standard_normal(n), "band", [5500.0, 15000.0], 2)
    for fm in (4230.0, 5870.0, 7120.0, 9460.0):
        y += 0.3 * np.sin(TAU * fm * t + 1.5 * np.sin(TAU * fm * 1.47 * t) + rng.random())
    y = filt(filt(y, "high", 4500.0), "low", 13000.0, 4) * np.exp(-t / decay) * np.minimum(1, t / 0.0005)
    y[-64:] *= np.linspace(1, 0, 64)
    return pan(y, 0.15) * vel * 0.3


def crash(midi=0, dur=0, vel=1.0, decay=1.1):
    n = int(decay * 4.5 * SR)
    t = np.arange(n) / SR
    rng = rng_for("crash", decay)
    y = filt(rng.standard_normal((n, 2)), "band", [3000.0, 14000.0])
    for _ in range(14):
        y += pan(0.2 * np.sin(TAU * rng.uniform(2800, 11000) * t + rng.random() * 6), rng.uniform(-1, 1))
    y *= (np.exp(-t / decay) * np.minimum(1, t / 0.002))[:, None]
    y[-2048:] *= np.linspace(1, 0, 2048)[:, None]
    return y * vel * 0.3


def swell(midi=0, dur=1.0, vel=1.0):
    """A reversed cymbal that arrives at the end of its held time."""
    n = int(dur * SR)
    c = crash(decay=max(dur / 3.0, 0.2))[:n]
    c = np.pad(c, ((0, n - len(c)), (0, 0)))
    return c[::-1] * vel


def tom(midi=45, dur=0, vel=1.0):
    f = hz(midi)
    n = int(0.4 * SR)
    t = np.arange(n) / SR
    y = np.sin(TAU * np.cumsum(f * (1 + 0.7 * np.exp(-t / 0.03))) / SR) * np.exp(-t / 0.13)
    y += filt(rng_for("tom").standard_normal(n), "low", 1800.0) * np.exp(-t / 0.02) * 0.3
    y[-128:] *= np.linspace(1, 0, 128)
    return pan(np.tanh(1.5 * y), float(np.clip((45 - midi) / 12, -0.6, 0.6))) * vel * 0.8


def timpani(midi=38, dur=0, vel=1.0):
    f = hz(midi)
    n = int(2.2 * SR)
    t = np.arange(n) / SR
    y = np.zeros(n)
    for ratio, a, tau in [(1.0, 1.0, 0.75), (1.5, 0.55, 0.5), (1.99, 0.35, 0.36), (2.44, 0.2, 0.25), (2.89, 0.12, 0.2)]:
        y += a * np.sin(TAU * np.cumsum(f * ratio * (1 + 0.03 * np.exp(-t / 0.04))) / SR) * np.exp(-t / tau)
    y += filt(rng_for("timp").standard_normal(n), "low", 700.0) * np.exp(-t / 0.03) * 0.8
    y[-1024:] *= np.linspace(1, 0, 1024)
    return pan(y, -0.2) * vel * 0.5


def riser(midi=0, dur=4.0, vel=1.0):
    """Noise sweeping upward and growing over its held time, then cut."""
    n = int(dur * SR)
    u = np.arange(n) / n
    y = sweep_lowpass(rng_for("riser", round(dur, 3)).standard_normal((n, 2)), 250 * (14000 / 250) ** u)
    y = filt(y, "high", 200.0) * (u ** 2)[:, None]
    y[-256:] *= np.linspace(1, 0, 256)[:, None]
    return y * vel * 0.3


def impact(midi=0, dur=0, vel=1.0):
    n = int(2.0 * SR)
    t = np.arange(n) / SR
    y = np.sin(TAU * np.cumsum(38 + 70 * np.exp(-t / 0.08)) / SR) * np.exp(-t / 0.5)
    y += filt(rng_for("impact").standard_normal(n), "low", 900.0) * np.exp(-t / 0.12) * 0.6
    y[-1024:] *= np.linspace(1, 0, 1024)
    return pan(np.tanh(1.6 * y), 0.0) * vel * 0.7


def make_reverb(rt60=2.3, seed=7):
    """A hall as decaying noise: highs die sooner than lows, after a few early echoes."""
    n = int(rt60 * 1.25 * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    noise = rng.standard_normal((n, 2))
    low = filt(noise, "low", 600.0)
    high = filt(noise, "high", 4500.0)
    mid = noise - low - high
    ir = sum(b * (10 ** (-3 * t / (rt60 * k)))[:, None] for b, k in ((low, 1.1), (mid, 1.0), (high, 0.42)))
    ir *= np.minimum(1, t / 0.012)[:, None]
    ir = np.concatenate([np.zeros((int(0.016 * SR), 2)), ir])
    for ms, g, side in [(11, 0.5, 0), (17, 0.42, 1), (23, 0.36, 0), (31, 0.3, 1), (41, 0.24, 0), (47, 0.2, 1)]:
        ir[int(ms / 1000 * SR), side] += g * 40
    ir = filt(ir, "high", 220.0)
    return (ir / np.sqrt((ir ** 2).sum() / 2)).astype(np.float32)


def make_ringing(midis, seed=3):
    """What the inside of a bell does to sound: it rings on at the bell's own pitches.
    Convolving with this is a bank of resonators at the given notes and their partials."""
    n = int(3.0 * SR)
    t = np.arange(n) / SR
    rng = np.random.default_rng(seed)
    ir = np.zeros((n, 2))
    for m in midis:
        for ratio, a in ((1.0, 1.0), (2.0, 0.5), (3.0, 0.3)):
            f = hz(m) * ratio
            if f < 8000:
                for side in (0, 1):
                    ir[:, side] += a * np.sin(TAU * (f + rng.uniform(-0.5, 0.5)) * t + rng.random() * TAU) * np.exp(-t / (0.9 * (440 / f) ** 0.3))
    ir *= np.minimum(1, t / 0.01)[:, None]
    return (ir / np.sqrt((ir ** 2).sum() / 2)).astype(np.float32)


def ping_pong(x, delay, feedback=0.42, damp=5000.0):
    """Echoes of the mono sum of x, bouncing left and right every `delay` samples."""
    mono = x.mean(axis=1)
    out = np.zeros_like(x)
    k, g = 1, 1.0
    while g > 0.004 and k * delay < len(x):
        mono = filt(mono, "low", damp, 1)
        out[k * delay:, (k + 1) % 2] += g * mono[:len(x) - k * delay]
        g *= feedback
        k += 1
    return out


# ---------------------------------------------------------------- the sequencer

_cache = {}


def _note(inst, midi, dur, vel, kw):
    key = (inst.__name__, midi, round(dur, 4), round(vel, 2), tuple(sorted(kw.items())))
    if key not in _cache:
        _cache[key] = inst(midi, dur, round(vel, 2), **kw).astype(np.float32)
    return _cache[key]


class Track:
    def __init__(self, inst, gain, pan, rev, dly, duck, ring, kw):
        self.inst, self.gain, self.pan, self.rev, self.dly, self.duck, self.kw = inst, gain, pan, rev, dly, duck, kw
        self.ring = ring
        self.events = []    # (sixteenth, sixteenths held, midi, velocity)
        self.cutoff = None  # [(sixteenth, Hz)] for a swept lowpass
        self.level = None   # [(sixteenth, gain)] for fades


class Part:
    """A stretch of music at one tempo: `bars` of 4/4, positions counted in sixteenths."""

    def __init__(self, bpm, bars, tail=7.0):
        self.bpm, self.bars = bpm, bars
        self.s16 = SR * 60.0 / bpm / 4
        self.n = int(round(bars * 16 * self.s16))
        self.total = self.n + int(tail * SR)
        self.tracks = {}

    def track(self, name, inst, gain=1.0, pan=0.0, rev=0.0, dly=0.0, duck=0.0, ring=0.0, **kw):
        """rev, dly and ring are how much of the track goes to the hall, the echoes and
        (if the render is given one) the ringing bell; duck is how far the kick pushes it down."""
        self.tracks[name] = Track(inst, gain, pan, rev, dly, duck, ring, kw)

    def add(self, name, pos16, dur16, midi, vel=1.0):
        self.tracks[name].events.append((float(pos16), float(dur16), int(midi), float(vel)))

    def line(self, name, bar, text, vel=0.9, tr=0, gate=0.96, double=()):
        """A melodic line (see `parse`) starting at `bar` (0-based). `double` adds copies
        at those intervals, e.g. (12,) for octaves above."""
        for s, d, ps, acc, g in parse(text):
            for p in ps:
                for iv in (0, *double):
                    self.add(name, bar * 16 + s, d * gate * g, p + tr + iv, min(1.0, vel * (1.18 if acc else 1.0)))

    def pat(self, name, bar, pattern, bars=1, midi=0, vel=1.0, dur16=1.0):
        """A 16-step drum pattern, repeated: x loud, o medium, - soft, . nothing."""
        steps = pattern.replace(" ", "")
        assert len(steps) % 16 == 0, pattern
        for b in range(bars):
            for i, ch in enumerate(steps):
                if ch != ".":
                    self.add(name, (bar + b) * 16 + i, dur16, midi, vel * {"x": 1.0, "o": 0.7, "-": 0.45}[ch])

    def cut(self, pos16, names=None):
        """Stop whatever is sounding at pos16 right there (for a breath before a drop)."""
        for name, tr in self.tracks.items():
            if names is None or name in names:
                tr.events = [(s, min(d, pos16 - s) if s < pos16 < s + d else d, m, v) for s, d, m, v in tr.events]

    def sweep(self, name, points):
        self.tracks[name].cutoff = points

    def fade(self, name, points):
        self.tracks[name].level = points

    def _curve(self, points, log=False):
        x = np.arange(self.total) / self.s16
        xs, ys = zip(*points)
        return np.exp(np.interp(x, xs, np.log(ys))) if log else np.interp(x, xs, ys)

    def _ducking(self, source):
        """1 everywhere, dipping to 0 on each kick and climbing back over most of a beat."""
        env = np.ones(self.total)
        if source not in self.tracks:
            return env
        length = int(3.2 * self.s16)
        shape = 1 - (1 - np.arange(length) / length) ** 2.6
        a = int(0.004 * SR)
        for pos16, *_ in self.tracks[source].events:
            i = int(round(pos16 * self.s16))
            env[i:i + length] = np.minimum(env[i:i + length], shape[:max(0, self.total - i)])
            if i >= a:
                env[i - a:i] = np.minimum(env[i - a:i], np.linspace(1, 0, a))
        return env

    def render(self, reverb, delay16=3, duck_from="kick", report=None, ringing=None):
        mix = np.zeros((self.total, 2), np.float32)
        rev = np.zeros((self.total, 2), np.float32)
        ring = np.zeros((self.total, 2), np.float32)
        dly = np.zeros((self.total, 2), np.float32)
        duck = self._ducking(duck_from)
        for name, tr in self.tracks.items():
            if not tr.events:
                continue
            buf = np.zeros((self.total, 2), np.float32)
            for pos16, dur16, midi, vel in tr.events:
                s = _note(tr.inst, midi, dur16 * self.s16 / SR, vel, tr.kw)
                i = int(round(pos16 * self.s16))
                s = s[:self.total - i]
                buf[i:i + len(s)] += s
            if tr.cutoff:
                buf = sweep_lowpass(buf, self._curve(tr.cutoff, log=True)).astype(np.float32)
            g = np.full(self.total, tr.gain)
            if tr.level:
                g *= self._curve(tr.level)
            if tr.duck:
                g *= 1 - tr.duck * (1 - duck)
            a = (tr.pan + 1) * np.pi / 4
            buf *= (g[:, None] * np.array([np.cos(a), np.sin(a)]) * np.sqrt(2)).astype(np.float32)
            if report is not None:
                active = np.abs(buf).max(axis=1) > 1e-4
                report[name] = (float(np.abs(buf).max()), float(np.sqrt((buf[active] ** 2).mean())) if active.any() else 0.0)
            mix += buf
            if tr.rev:
                rev += buf * tr.rev
            if tr.dly:
                dly += buf * tr.dly
            if tr.ring and ringing is not None:
                ring += buf * tr.ring
        echoes = ping_pong(dly, int(round(delay16 * self.s16)))
        mix += echoes
        rev += echoes * 0.35
        for c in range(2):
            mix[:, c] += sig.oaconvolve(rev[:, c], reverb[:, c])[:self.total]
            if ringing is not None:
                mix[:, c] += sig.oaconvolve(ring[:, c], ringing[:, c])[:self.total]
        return mix


def harmony(prog):
    """'D E D,E' -> per bar, [(chord, first sixteenth, sixteenths)]."""
    bars = []
    for cell in prog.split():
        cs = cell.split(",")
        bars.append([(c, i * 16 // len(cs), 16 // len(cs)) for i, c in enumerate(cs)])
    return bars


# These expect tracks named kick, clap, snare, tom, chh and ohh.

def four_floor(p, bar, bars, hats=1.0):
    p.pat("kick", bar, "x...x...x...x...", bars)
    p.pat("clap", bar, "....x.......x...", bars)
    p.pat("ohh", bar, "..x...x...x...x.", bars, vel=hats, dur16=1.5)
    p.pat("chh", bar, "o-.-o-.-o-.-o-.-", bars, vel=hats)


def fill(p, bar, toms=True):
    """A snare run across the last beat of `bar`, with toms falling under it."""
    for i, v in enumerate((0.5, 0.65, 0.8, 1.0)):
        p.add("snare", bar * 16 + 12 + i, 1, 0, v)
    if toms:
        for i, m in ((8, 50), (10, 47), (13, 43), (15, 40)):
            p.add("tom", bar * 16 + i, 1, m, 0.8)


def roll(p, bar, bars=2, stop=16):
    """A snare roll that tightens and grows over `bars`, stopping `stop` sixteenths into the last."""
    total = (bars - 1) * 16 + stop
    pos = 0.0
    while pos < total:
        u = pos / total
        p.add("snare", bar * 16 + pos, 1, 0, 0.3 + 0.7 * u)
        pos += 2 if u < 0.5 else 1 if u < 0.85 else 0.5


# ---------------------------------------------------------------- mastering and export

def limit(x, ceiling=0.89, window=0.012):
    """A look-ahead limiter: gain is the smoothed minimum of what each moment needs."""
    w = int(window * SR) | 1
    need = np.minimum(1.0, ceiling / (np.abs(x).max(axis=1) + 1e-9))
    return x * uniform_filter1d(minimum_filter1d(need, w), w)[:, None]


def master(x, gain):
    x = filt(x.astype(np.float64), "high", 28.0) * gain
    knee = 0.7  # soft-clip only what goes above the knee, then catch the rest
    over = np.abs(x) > knee
    x[over] = np.sign(x[over]) * (knee + (1 - knee) * np.tanh((np.abs(x[over]) - knee) / (1 - knee)))
    return limit(x)


def write_wav(path, x):
    rng = np.random.default_rng(1)
    d = (rng.random(x.shape) - rng.random(x.shape)) / 32768.0
    pcm = np.clip(np.round((x + d) * 32767), -32768, 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


def encode(wav, out, *codec):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", wav, *codec, out], check=True)


def loudness(wav):
    """Integrated loudness in LUFS, measured by ffmpeg."""
    r = subprocess.run(["ffmpeg", "-nostats", "-i", wav, "-af", "ebur128", "-f", "null", "-"],
                       capture_output=True, text=True)
    return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])


def _levels(label, levels):
    print(f"{label}: track levels before mastering")
    for k, (peak, rms) in sorted(levels.items(), key=lambda kv: -kv[1][1]):
        print(f"  {k:12s} peak {20 * np.log10(peak + 1e-9):6.1f} dB   rms {20 * np.log10(rms + 1e-9):6.1f} dB")


def export(name, title, intro, body, final=None, final_gain=1.0, lead_in_bars=4, target_lufs=-14.0,
           reverb=None, ringing=None, delay16=3, extra=None, out_dir="out"):
    """Render a piece as a game's looping music: `name`_intro.ogg, `name`_loop.ogg (and `name`_final.ogg) with a
    `name`.json of their lengths in samples, plus `name`.mp3 to listen to, all in out_dir.

    The body is laid down twice, so the second copy starts with the first one's tail
    still ringing, exactly as it will each time round. The loop file is cut from
    `lead_in_bars` into the body to the same point one body later: by then the intro's
    own tail has gone, so the end of the loop file runs into its start without a seam,
    and the intro file is everything before that point.

    `final`, if given, is a second loop the game can switch to on a bar line (a boss's
    last phase). It is one file that loops on itself: its tail is folded onto its start,
    which on the way in stands for the tail of whatever was cut off.
    """
    reverb = make_reverb() if reverb is None else reverb
    game_dir = out_dir                      # the .ogg loop files and their .json, beside the listening copy
    os.makedirs(out_dir, exist_ok=True)

    levels = {}
    p = intro.render(reverb, delay16)
    q = body.render(reverb, delay16, report=levels)
    _levels(name + " loop", levels)
    i, b = intro.n, body.n
    full = np.zeros((i + 2 * b + body.total - body.n, 2), np.float32)
    full[:len(p)] += p
    full[i:i + len(q)] += q
    full[i + b:i + b + len(q)] += q
    x = int(round(lead_in_bars * 16 * body.s16))
    cut = i + x

    # Two passes: measure the loop's loudness at a trial gain, then master at the gain
    # that lands it on the target.
    trial = os.path.join(out_dir, name + "_trial.wav")
    gain = 0.5
    for _ in range(2):
        m = master(full, gain)
        write_wav(trial, m[cut:cut + b])
        gain *= 10 ** ((target_lufs - loudness(trial)) / 20)
    m = master(full, gain)
    os.remove(trial)
    files = {"intro": m[:cut], "loop": m[cut:cut + b]}
    # What follows the loop's last sample in the render has to be the loop's own start.
    seam = float(np.abs(m[cut + b:cut + b + SR] - m[cut:cut + SR]).max())
    assert seam < 1e-3, f"the loop does not close: {seam}"

    again = int(min(b, 12 * 16 * body.s16))
    listen = m[:cut + b + again]
    if final is not None:
        levels = {}
        fq = final.render(reverb, delay16, report=levels, ringing=ringing)
        _levels(name + " final", levels)
        f = fq[:final.n].copy()
        tail = fq[final.n:]
        f[:len(tail)] += tail
        # mastered at the main loop's gain, three in a row so the limiter sees the wrap
        f = master(np.concatenate([f, f, f]), gain * final_gain)[final.n:2 * final.n]
        files["final"] = f
        listen = np.concatenate([m[:cut + b], f, f[:int(8 * 16 * final.s16)]])

    for part, seg in files.items():
        wav = os.path.join(out_dir, f"{name}_{part}.wav")
        write_wav(wav, seg)
        encode(wav, os.path.join(game_dir, f"{name}_{part}.ogg"), "-c:a", "libvorbis", "-q:a", "6")
    # For listening: the intro, the loop once, then either the loop coming round again
    # or the final loop and its own return, fading.
    listen = listen.copy()
    fade = int(4 * SR)
    listen[-fade:] *= np.linspace(1, 0, fade)[:, None] ** 2
    wav = os.path.join(out_dir, f"{name}_listen.wav")
    write_wav(wav, listen)
    encode(wav, os.path.join(out_dir, f"{name}.mp3"), "-c:a", "libmp3lame", "-q:a", "2")

    info = {
        "title": title, "bpm": body.bpm, "sampleRate": SR, "samplesPerBar": round(16 * body.s16, 3),
        "intro": f"{name}_intro.ogg", "introSamples": cut, "introBars": intro.bars + lead_in_bars,
        "loop": f"{name}_loop.ogg", "loopSamples": b, "loopBars": body.bars,
    }
    if final is not None:
        info.update({"final": f"{name}_final.ogg", "finalSamples": final.n, "finalBars": final.bars})
    info.update(extra or {})
    with open(os.path.join(game_dir, f"{name}.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(info, fh, indent=2)
        fh.write("\n")
    print(f"{name}: intro {cut / SR:.2f} s, loop {b / SR:.2f} s, gain {gain:.2f}, "
          + ", ".join(f"{k} {loudness(os.path.join(out_dir, f'{name}_{k}.wav')):.1f} LUFS" for k in files if k != "intro"))
    return files


def render_piece(path, out=None, lufs=-14.5, rt60=2.4, fade=3.0):
    """A piece script's own render, mastered to `lufs`: what each piece's own __main__ did. Returns the mp3 path."""
    import importlib.util
    import sys
    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
    spec = importlib.util.spec_from_file_location("piece", os.path.abspath(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    name = getattr(mod, "NAME", os.path.splitext(os.path.basename(path))[0])
    out = out or os.path.join("out", name + ".mp3")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    p = mod.make()
    levels = {}
    x = p.render(make_reverb(rt60=rt60), delay16=3, report=levels)
    _levels(name, levels)
    base = os.path.splitext(out)[0]
    trial = base + "_trial.wav"
    gain = 0.5
    for _ in range(2):
        write_wav(trial, master(x, gain))
        gain *= 10 ** ((lufs - loudness(trial)) / 20)
    os.remove(trial)
    m = master(x, gain)
    k = int(fade * SR)
    m[-k:] *= np.linspace(1, 0, k)[:, None] ** 2
    wav = base + ".wav"
    write_wav(wav, m)
    encode(wav, out, "-c:a", "libmp3lame", "-q:a", "2")
    print(f"{name}: {len(m) / SR:.1f} s, gain {gain:.2f}, {loudness(wav):.1f} LUFS -> {out}")
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Render an engine piece script as its composer would hear it "
                                             "(the engine's own sounds, hall and master).")
    ap.add_argument("piece", help="a .py piece defining make()")
    ap.add_argument("--out", help="the mp3 to write (a .wav is kept beside it); default out/<NAME>.mp3")
    ap.add_argument("--lufs", type=float, default=-14.5)
    ap.add_argument("--rt60", type=float, default=2.4, help="the synthetic hall's reverberation time, s")
    a = ap.parse_args()
    render_piece(a.piece, a.out, a.lufs, a.rt60)
