"""What plays a part: each player takes the score's notes for some tracks and returns a dry stem.

A Part is one thing placed in the hall (a singer, a section); it can gather several of the score's
tracks. A player is any callable (score, a0, t1) -> stereo or mono float32 array at 48 kHz starting at a0
seconds (or None if it has nothing to play there); the ones here, and SFZ, Kit (sampler.py), Bowed
(bowed.py), Whistle (whistle.py), Honk (honk.py), Feet and Hands (crowd.py), all take track names.

Claude Opus 5.5, 2026-11-20.
"""
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SR = 48000


class Part:
    """One thing placed in the hall. `level` [(s, gain)] and `cutoff` [(s, Hz)] shape it over the piece;
    `fx` (a function of the stereo stem, e.g. a `dsp.chain`) is its own processing, applied last.
    `advance` (seconds) plays it that much early, as a player with a slow-speaking instrument leans ahead
    of the beat so the note is heard on it (sampled strings and brass take 20-100 ms to sound)."""

    def __init__(self, name, player, place, gain=1.0, level=None, cutoff=None, fx=None, advance=0.0, gate=None):
        self.name, self.player, self.place, self.gain = name, player, dict(place), gain
        self.level, self.cutoff, self.fx, self.advance = level, cutoff, fx, advance
        self.gate = gate      # a function (sc, a0, n) -> n gains, applied last (e.g. cut_gate)

    def render(self, sc, a0, t1, cache=None):
        """cache: a folder where this part's dry render for this window is kept between runs (for
        balancing; clear it when a player's settings change)."""
        path = None
        if cache:
            os.makedirs(cache, exist_ok=True)
            path = os.path.join(cache, f"{self.name}-{a0:.3f}-{t1:.3f}.npy".replace(" ", "_"))
        if path and os.path.exists(path):
            y = np.load(path)
            y = None if y.size == 0 else y
        else:
            y = self.player(sc, a0, t1)
            if path:
                np.save(path, np.zeros(0, np.float32) if y is None else np.asarray(y, np.float32))
        if y is None:
            return None
        y = np.asarray(y, np.float32) * self.gain
        if self.advance:
            k = int(self.advance * SR)
            y = np.concatenate([y[k:], np.zeros((k,) + y.shape[1:], np.float32)])
        t = a0 + np.arange(len(y)) / SR
        if self.cutoff:
            import scipy.signal as sig
            xs, hz = zip(*self.cutoff)
            fc = np.exp(np.interp(t, xs, np.log(hz)))
            # a one-pole lowpass whose corner follows the curve, block by block
            out = np.empty_like(y)
            state = np.zeros((1, y.shape[1]) if y.ndim == 2 else 1)
            blk = 512
            for i in range(0, len(y), blk):
                a = np.exp(-2 * np.pi * min(fc[i], 20000) / SR)
                seg, zi = sig.lfilter([1 - a], [1, -a], y[i:i + blk], axis=0, zi=state * np.ones_like(y[i:i + 1]))
                out[i:i + blk], state = seg, zi
            y = out
        if self.level:
            xs, g = zip(*self.level)
            env = np.interp(t, xs, g).astype(np.float32)
            y = y * (env[:, None] if y.ndim == 2 else env)
        if self.fx:
            y = self.fx(y)
        if self.gate:
            g = self.gate(sc, a0, len(y))
            y = y * (g[:, None] if y.ndim == 2 else g)
        return y


def cut_gate(tracks, fade=0.004, reopen=0.08):
    """A Part's `gate` for the script's own cuts (score.py reads them): at each cut that names one of these
    tracks (or names none, so everything), the dry sound stops dead (down in `fade` seconds), whatever the
    samples' releases and the strings' ring would have done, and stays silent until `reopen` seconds before
    these tracks' next note. Applied after `advance`, so a cut lands where it's written. The room isn't gated:
    what it was already answering rings on, as a real room would."""
    tracks = set(tracks)

    def gate(sc, a0, n):
        g = np.ones(n, np.float32)
        onsets = sorted(x.start for t in tracks if t in sc.tracks for x in sc.tracks[t].notes)
        f = max(1, int(fade * SR))
        for c in sc.cuts:
            if c.tracks is not None and not tracks & set(c.tracks):
                continue
            nxt = next((o for o in onsets if o > c.t - 1e-6), None)
            i = int(round((c.t - a0) * SR))
            j = n if nxt is None else int(round((nxt - reopen - a0) * SR))
            if j <= max(0, i) or i >= n:      # nothing to silence (a note of its own starts at the cut)
                continue
            ramp = np.linspace(1, 0, f, dtype=np.float32)
            for k in range(f):
                if 0 <= i + k < n:
                    g[i + k] = min(g[i + k], ramp[k])
            g[max(0, i + f):max(0, min(n, j))] = 0
        return g
    return gate


class Sing:
    """A sung part: each take is one singer, a dict: "bank" (a voicebank's folder, or a name set as
    PERFORM_BANK_<NAME>), and optionally "speaker" (a subbank or {subbank: weight}), "gender" (formant shift,
    a number or a function of the pitch curve), "seed", "vowel", "vibrato", "gain", "dynamics", and
    "calibrate" (dict(midi=..., vowel=...): the phrase that sets the bank's level; default middle C on the
    take's vowel). Several takes are a section. dynamics(vel) -> (subbank mix or None, tension delta, gain)."""

    def __init__(self, tracks, takes, vowel="a", vibrato=1.0, timing=0.0, dynamics=None, keep=None, wander=4.0):
        self.tracks = tracks if isinstance(tracks, (list, tuple)) else (tracks,)
        self.takes, self.vowel, self.vibrato, self.timing = takes, vowel, vibrato, timing
        self.dynamics, self.keep, self.wander = dynamics, keep, wander

    def __call__(self, sc, a0, t1):
        from sing import Voicebank, calibration
        from paths import bank as bank_path
        notes = [(n.start, n.dur, n.midi, n.vel) for t in self.tracks if t in sc.tracks for n in sc.tracks[t].notes
                 if n.start < t1 and n.start + n.dur > a0 - 0.2 and (self.keep is None or self.keep(n))]
        if not notes:
            return None
        out = None
        for i, tk in enumerate(self.takes):
            bank = bank_path(tk["bank"])
            if bank not in Sing._banks:
                Sing._banks[bank] = Voicebank(bank)
            vb = Sing._banks[bank]
            vowel = tk.get("vowel", self.vowel)
            cal = dict(vowel=vowel if isinstance(vowel, str) else vowel[0], **tk.get("calibrate", {}))
            dyn = tk.get("dynamics", self.dynamics)
            y = vb.sing(notes, vowel=vowel, speaker=tk.get("speaker"), gender=tk.get("gender", 0.0),
                        seed=tk.get("seed", i), vibrato=tk.get("vibrato", self.vibrato), timing=self.timing,
                        t_from=a0, dynamics=dyn, wander=self.wander) * tk.get("gain", 1.0) * calibration(vb, **cal)
            out = y if out is None else _add(out, y)
        return out / np.sqrt(len(self.takes))

    _banks = {}


def _add(a, b):
    n = max(len(a), len(b))
    return np.pad(a, [(0, n - len(a))] + [(0, 0)] * (a.ndim - 1)) + np.pad(b, [(0, n - len(b))] + [(0, 0)] * (b.ndim - 1))


class Reshaped:
    """Another player given the notes changed: `fn(track, note)` returns the note as it should be played
    (moved, held longer, louder; `dataclasses.replace(note, ...)`), or None to leave it out. For what a
    performer does to written notes that a player has no control for: a pizzicato left to ring past its
    written length (the patches stop at note-off), a limp, a breath taken late."""

    def __init__(self, player, fn):
        self.player, self.fn = player, fn

    def __call__(self, sc, a0, t1):
        import dataclasses
        tracks = {}
        for name, tr in sc.tracks.items():
            got = [m for m in (self.fn(name, n) for n in tr.notes) if m is not None]
            tracks[name] = dataclasses.replace(tr, notes=sorted(got, key=lambda n: (n.start, n.midi)))
        return self.player(dataclasses.replace(sc, tracks=tracks), a0, t1)


class Stack:
    """Several players summed into one part (e.g. a section split between two instruments by range)."""

    def __init__(self, *players):
        self.players = players

    def __call__(self, sc, a0, t1):
        out = None
        for p in self.players:
            y = p(sc, a0, t1)
            if y is None:
                continue
            y = np.asarray(y, np.float32)
            if y.ndim == 1:
                y = np.repeat(y[:, None], 2, axis=1)
            out = y if out is None else _add(out, y)
        return out


class Engine:
    """The composer's own engine sound for these tracks, dry (its fades and filter sweeps kept): only for a
    score read from an engine.py piece, whose script is run again for it. For any score, Synth."""
    _cache = {}

    def __init__(self, *tracks):
        self.tracks = tracks

    def __call__(self, sc, a0, t1):
        import engine_stems
        if not sc.source.endswith(".py"):
            raise ValueError("Engine plays the tracks of an engine.py piece; for a MIDI or JSON score use Synth")
        key = (sc.source, a0, t1, self.tracks)
        if key not in Engine._cache:
            Engine._cache[key] = engine_stems.stems(sc.source, a0, t1, dry=True, names=self.tracks)
        st = Engine._cache[key]
        got = [st[t] for t in self.tracks if t in st]
        if not got:
            return None
        n = max(len(x) for x in got)
        out = np.zeros((n, 2), np.float32)
        for x in got:
            out[:len(x)] += x
        return out


class Synth:
    """These tracks' notes on one of engine.py's synthesised instruments, dry, for any score:
    Synth("strings", "chords", attack=0.2). Unpitched instruments (kick, snare, hat, clap...) take the hits.
    `vel(v)` maps the score's velocity; `keep(note)` picks notes."""

    def __init__(self, inst, *tracks, vel=None, keep=None, **kw):
        self.inst, self.tracks, self.vel, self.keep, self.kw = inst, tracks, vel, keep, kw

    def __call__(self, sc, a0, t1):
        import engine
        fn = getattr(engine, self.inst)
        got = [n for t in self.tracks if t in sc.tracks for n in sc.tracks[t].notes
               if n.start < t1 and n.start + n.dur > a0 - 6 and (self.keep is None or self.keep(n))]
        if not got:
            return None
        out = np.zeros((int((t1 - a0 + 8) * SR), 2), np.float32)
        for n in got:
            y = engine._note(fn, n.midi, n.dur, self.vel(n.vel) if self.vel else n.vel, self.kw)
            i = int(round((n.start - a0) * SR))
            if i < 0:
                y, i = y[-i:], 0
            if i < len(out):
                out[i:i + len(y)] += y[:len(out) - i]
        return out


def notes(sc, tracks, a0, t1):
    """The notes of these tracks that matter to the window: sounding in it, or ringing into it."""
    out = []
    for t in tracks:
        if t in sc.tracks:
            out += [(t, n) for n in sc.tracks[t].notes if n.start < t1 and n.start + n.dur > a0 - 0.5]
    return out
