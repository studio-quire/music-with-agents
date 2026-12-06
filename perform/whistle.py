"""A person whistling, built from scratch: a player for players.py.

    Whistle("tune")                       style=dict(...) to change any of STYLE

A whistle is nearly a pure tone carried on breath: noise around the tone from the air's turbulence in the lips,
and a little hiss above. What tells a whistler from a flute or a sine is how the pitch moves and how notes are
joined, so that is what this models:

- a phrase is one breath: notes closer than `slur_gap` are joined, the pitch gliding between them (20-60 ms,
  longer for wider leaps, finished just after the written onset so the note is heard on its beat), each new
  note marked by a small dip in the air (deeper for a repeated pitch, which is re-tongued);
- a phrase starts with a scoop from under the note and a puff of breath;
- held notes get a slow, light vibrato once they settle, and everything a few cents of wander;
- upward leaps overshoot a little and settle;
- loudness from the velocity (a whistle's range is narrow), a lean on the beats, and the breath a little
  stronger when it's louder.

The tone was revised from real whistlers (sixteen people whistling alone from the MLEnd Hums and Whistles set,
and eight from 78rpm records; analysis only): their second harmonic is a median 42 dB under the tone (19-57), the
noise right around the tone (within 15% of its pitch) about 15 dB under it, the breath at 4-10 kHz about 42 dB
under, and inside a held note their pitch moves 5-10 cents (std after its trend). The first build had h2 at -25 dB,
the skirt at -21, the hiss at -32 and 2 cents of movement: purer around the tone and hissier above it, and
steadier, than people; now h2 -40, the air's skirt twice as strong, the hiss 10 dB down, a quicker wander. The
first build's values are FIRST. Alone, the listener's tagger (listen/ears.py) heard the first tone as a flute 0.76
and this one 0.53. What is left is mostly the register: those whistlers whistle at about 0.9-4 kHz, most of them
above 1 kHz; the tune it was built for sat at 0.5-1 kHz, where few people whistle and where a near-pure tone is a
flute's low register. An octave up the tagger's Flute fell to 0.33 and its Whistle (the object) rose from 0.23 to
0.64, but its Whistling (a person) stayed near 0 at either pitch, as it does for Sonatina's flute; so something
else of a person whistling is missing too, not found.

Claude Opus 5.5, 2026-11-20.
"""
import numpy as np
import scipy.signal as sig

SR = 48000

STYLE = dict(
    slur_gap=0.06,       # s: notes closer than this are one breath
    vel_db=16.0,         # dB per unit of velocity
    accent=(1.5, 0.0, 0.8, 0.0),   # dB on beats 1-4, onsets on the beat only
    offbeat=-0.5,
    scoop=-0.8,          # semitones under the note at a phrase's start (less on short notes)
    overshoot=0.12,      # semitones over, on an upward leap of four or more
    vib_cents=14.0,      # vibrato peak, reached half a second into a held note
    vib_rate=5.4,
    wander=6.0,          # cents
    wander_hz=14.0,      # the wander's lowpass
    h2=-40.0,            # dB, the second harmonic
    h3=-50.0,
    air=0.12,            # amplitude noise around the tone (its skirt)
    air_phase=0.10,      # phase noise, rad
    hiss=-48.0,          # dB, the breath above the tone
    puff=12.0,           # dB more hiss at a phrase's start, for 20 ms
    lean=0.0,            # s: played this much early (negative); the glides already cross halfway ~7 ms before the beat
    release=0.035,       # s: the air stopping
    ease=-1.0,           # dB/s through a held note
)
FIRST = dict(wander=3.0, wander_hz=5.0, h2=-27.0, h3=-40.0, air=0.06, air_phase=0.05, hiss=-38.0)


def _lp_noise(rng, n, hz, order=2):
    x = rng.standard_normal(n + 2000)
    y = sig.sosfilt(sig.butter(order, hz / (SR / 2), output="sos"), x)[2000:]
    return y / (np.std(y) + 1e-12)


def _ramp(t, a, b):
    return 0.5 - 0.5 * np.cos(np.pi * np.clip((t - a) / max(b - a, 1e-6), 0, 1))


class Whistle:
    """A player: these tracks' notes whistled. `keep(note)` picks which notes."""

    def __init__(self, *tracks, style=None, seed=0, keep=None):
        self.tracks, self.seed, self.keep = tracks, seed, keep
        self.st = dict(STYLE, **(style or {}))

    def phrases(self, sc):
        notes = sorted((n for t in self.tracks if t in sc.tracks for n in sc.tracks[t].notes
                        if self.keep is None or self.keep(n)), key=lambda n: n.start)
        out = []
        for n in notes:
            if out and n.start - (out[-1][-1].start + out[-1][-1].dur) < self.st["slur_gap"]:
                out[-1].append(n)
            else:
                out.append([n])
        return out

    def __call__(self, sc, a0, t1):
        st = self.st
        rng = np.random.default_rng(self.seed)
        n_out = int((t1 - a0 + 1.5) * SR)
        out = np.zeros(n_out)
        any_note = False
        for ph in self.phrases(sc):
            seed = int(rng.integers(1 << 30))           # drawn for every phrase, so a window renders like the whole
            s0 = ph[0].start + st["lean"]
            if s0 >= t1 or ph[-1].start + ph[-1].dur + 0.2 < a0:
                continue
            any_note = True
            y = self.phrase(ph, sc, np.random.default_rng(seed))
            i0 = int(round((s0 - 0.04 - a0) * SR))
            if i0 < 0:
                y, i0 = y[-i0:], 0
            seg = y[:max(0, n_out - i0)]
            out[i0:i0 + len(seg)] += seg
        return np.repeat(out[:, None], 2, axis=1).astype(np.float32) if any_note else None

    def phrase(self, ph, sc, rng):
        st = self.st
        t_start = ph[0].start - 0.04                       # the array starts 40 ms before the first note
        end = ph[-1].start + ph[-1].dur
        n = int((end - t_start + st["release"] + 0.06) * SR)
        t = np.arange(n) / SR + t_start                   # piece time, before the lean
        semis = np.full(n, float(ph[0].midi))
        level = np.zeros(n)
        dips = np.ones(n)
        vib = np.zeros(n)
        first = ph[0]
        # the scoop into the phrase: deeper on a longer note
        sc_depth = st["scoop"] * min(1.0, first.dur / 0.25)
        semis += sc_depth * np.exp(-np.maximum(t - (first.start - 0.012), 0) / 0.025) * (t < first.start + 0.3)
        for i, x in enumerate(ph):
            nxt = ph[i + 1] if i + 1 < len(ph) else None
            beat = sc.in_bar(x.pos16) / 4
            acc = st["accent"][int(round(beat))] if abs(beat - round(beat)) < 1e-6 and round(beat) < 4 else st["offbeat"]
            db = st["vel_db"] * (x.vel - 0.8) + acc
            # this note's level holds from its onset to the next note's (or the phrase's end)
            stop = nxt.start if nxt else x.start + x.dur
            on = (t >= x.start - 0.01) & (t < stop - 0.01 if nxt else t < stop)
            ease = st["ease"] * np.maximum(t - x.start - 0.1, 0)
            level = np.where(on, 10 ** ((db + ease) / 20), level)
            if i > 0:
                prev = ph[i - 1]
                d = x.midi - prev.midi
                g = float(np.clip(0.018 + 0.0035 * abs(d), 0.02, 0.06))
                semis += d * _ramp(t, x.start - 0.75 * g, x.start + 0.25 * g) * (t >= x.start - 0.75 * g)
                if d >= 4:
                    semis += st["overshoot"] * np.exp(-np.maximum(t - x.start - 0.25 * g, 0) / 0.04) * \
                        _ramp(t, x.start - 0.2 * g, x.start + 0.25 * g)
                depth = 0.12 if d == 0 else (0.5 if abs(d) <= 2 else 0.35)       # the air's dip between notes
                w = np.exp(-0.5 * ((t - (x.start - 0.006)) / 0.008) ** 2)
                dips *= 1 - (1 - depth) * w
            if x.dur >= 0.3:
                grow = _ramp(t, x.start + 0.12, x.start + 0.5) * (t < x.start + x.dur)
                vib = np.maximum(vib, grow)
        # the release: the air stops after the last note
        level *= 1 - _ramp(t, end - 0.01, end - 0.01 + st["release"])
        level *= _ramp(t, first.start - 0.03, first.start + 0.004)
        # smooth the level steps (the throat doesn't jump)
        k = int(0.006 * SR)
        level = np.convolve(level, np.ones(k) / k, "same") * dips
        cents = st["vib_cents"] * vib * np.sin(2 * np.pi * st["vib_rate"] * (t - t_start) + rng.uniform(0, 6.3)) \
            + st["wander"] * _lp_noise(rng, n, st["wander_hz"])
        f0 = 440 * 2 ** ((semis + cents / 100 - 69) / 12)
        phase = 2 * np.pi * np.cumsum(f0) / SR + st["air_phase"] * _lp_noise(rng, n, 180)
        loud = np.clip(level, 0, 2)
        tone = np.sin(phase) + 10 ** (st["h2"] / 20) * (0.6 + 0.6 * loud) * np.sin(2 * phase + 0.7) \
            + 10 ** (st["h3"] / 20) * np.sin(3 * phase + 1.9)
        tone *= 1 + st["air"] * _lp_noise(rng, n, 220)
        hiss = sig.sosfilt(sig.butter(2, [1500 / (SR / 2), 9000 / (SR / 2)], "band", output="sos"), rng.standard_normal(n))
        hiss /= np.std(hiss) + 1e-12
        puff = 10 ** (st["puff"] / 20) * np.exp(-np.maximum(t - (first.start - 0.015), 0) / 0.02) * (t > first.start - 0.03)
        hiss *= 10 ** (st["hiss"] / 20) * (0.7 + 0.5 * loud + puff) * np.sqrt(2)
        return ((tone + hiss) * level * np.sqrt(2)).astype(np.float32) * 0.5
