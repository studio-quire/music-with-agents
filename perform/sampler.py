"""Sampled instruments: an SFZ instrument played by sfizz_render (sfizz's own offline renderer), one
instrument per run, from a MIDI file written here.

    SFZ("Strings - Notation/Celli Sustain.sfz", "ground", "hum")     a player for players.py (a path under
                                                                     PERFORM_SSO, or a full path to any SFZ)

Notes outside the instrument's sampled range would be silent in sfizz. They are played by the nearest
sampled key with a pitch bend up or down (a wrapper SFZ sets a one-octave bend range), and listed in
`stretched` so the performer can tell the composer. Each key's recording can be retuned to equal
temperament by its measured pitch (`tune=`), since libraries are not always in tune with themselves.

The wrapper SFZ files are written under the state folder (paths.state), with `default_path` pointing back at
the library, so nothing is written into the library itself.

Claude Opus 5.5, 2026-11-20.
"""
import hashlib
import os
import re
import subprocess
import tempfile

import mido
import numpy as np
import soundfile as sf

import paths

SR = 48000
_NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}


def _key(v):
    v = v.strip().lower()
    if v.lstrip("-").isdigit():
        return int(v)
    m = re.fullmatch(r"([a-g])(#|b)?(-?\d)", v)
    return 12 * (int(m[3]) + 1) + _NOTE[m[1]] + (m[2] == "#") - (m[2] == "b")


def _text(path, root=None, defines=None):
    """The SFZ with its #includes inlined (include paths are relative to the top file's folder) and its
    #define'd $variables substituted (the Grand Piano names its include folder as $DIR)."""
    root = root or os.path.dirname(path)
    defines = {} if defines is None else defines
    out = []
    for line in open(path, encoding="utf-8", errors="replace"):
        d = re.match(r"\s*#define\s+(\$\w+)\s+(\S+)", line)
        if d:
            defines[d[1]] = d[2]
            continue
        for k in sorted(defines, key=len, reverse=True):
            line = line.replace(k, defines[k])
        m = re.match(r'\s*#include\s+"([^"]+)"', line)
        out.append(_text(os.path.join(root, m[1]), root, defines) if m else line)
    return "".join(out)


def key_range(path):
    t = re.sub(r"//.*", "", _text(path))
    keys = [_key(v) for v in re.findall(r"\b(?:lokey|hikey|key)=(\S+)", t)]
    return min(keys), max(keys)


def resolve(sfz):
    """A path under PERFORM_SSO, or a full path."""
    return sfz if os.path.isabs(sfz) else os.path.join(paths.sso(), sfz)


def _elsewhere(path, text, before=""):
    """`text` (an SFZ's, includes inlined) made to work from another folder: every <control> header gets a
    default_path back to the original's folder (or its own default_path made absolute). `before` (more SFZ, such
    as a <global> bend range) goes ahead of the original's text."""
    d = os.path.dirname(os.path.abspath(path)).replace(os.sep, "/")
    if re.search(r"\bdefault_path=", text):
        return before + re.sub(r"\bdefault_path=(\S+)", lambda m: "default_path=" + os.path.normpath(
            os.path.join(d, m[1])).replace(os.sep, "/") + "/", text)
    text = re.sub(r"<control>", lambda m: f"<control>\ndefault_path={d}/\n", text)
    return f"<control>\ndefault_path={d}/\n" + before + text


def _write_state(path, tag, text):
    """Write a derived SFZ under the state folder, named for its source and what changed; returns its path."""
    h = hashlib.sha1(os.path.abspath(path).encode()).hexdigest()[:8]
    out = paths.state("sfz", f"{os.path.splitext(os.path.basename(path))[0]}-{tag}-{h}.sfz")
    if not os.path.exists(out) or open(out, encoding="utf-8").read() != text:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
    return out


def _wrapper(path, bend=1200):
    """The instrument with a one-octave pitch bend range (for notes past its range, and tuning corrections)."""
    text = (f"// written by sampler.py from {os.path.basename(path)}: the instrument with a one-octave pitch bend\n"
            + _elsewhere(path, _text(path), f"<global>\nbend_up={bend}\nbend_down=-{bend}\n"))
    return _write_state(path, f"bend{bend}", text)


def variant(sfz, **opcodes):
    """A copy of an SFZ instrument (a path under PERFORM_SSO, or absolute) with some opcodes set to other values
    wherever they appear, e.g. variant(path, ampeg_release=0.08) for a wind note that stops when the breath
    does. Written under the state folder, pointing back at the original's samples; returns its path."""
    path = resolve(sfz)
    tag = "_".join(f"{k}{v}" for k, v in sorted(opcodes.items())).replace(".", "p")
    text = _text(path)
    for k, v in opcodes.items():
        text = re.sub(rf"\b{k}=\S+", f"{k}={v}", text)
    return _write_state(path, "v_" + tag, _elsewhere(path, text))


def _midi(events, path, bend_semis=0, end_pad=4.0):
    """events: [(start s, dur s, midi, vel 0..127)], timed in seconds (120 BPM, 960 ticks a beat)."""
    tpb, sec = 960, 0.5
    tick = lambda s: int(round(s / sec * tpb))
    msgs = []
    if bend_semis:
        msgs.append((0, 0, mido.Message("pitchwheel", pitch=int(round(np.clip(bend_semis / 12 * 8191, -8192, 8191))))))
    for s, d, m, v in events:
        msgs.append((tick(s), 2, mido.Message("note_on", note=m, velocity=v)))
        msgs.append((tick(s + d), 1, mido.Message("note_off", note=m, velocity=0)))
    msgs.sort(key=lambda x: (x[0], x[1]))
    mf = mido.MidiFile(ticks_per_beat=tpb)
    tr = mido.MidiTrack()
    mf.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    now = 0
    for t, _, msg in msgs:
        tr.append(msg.copy(time=t - now))
        now = t
    last = max(s + d for s, d, *_ in events) if events else 0
    tr.append(mido.MetaMessage("end_of_track", time=max(0, tick(last + end_pad) - now)))
    mf.save(path)


def render(sfz, events, tail=4.0, bend=True):
    """Render [(start s, dur s, midi, vel 0..127)] through an SFZ; stereo float32 at 48 kHz from t=0.
    An event may carry a fifth value, cents to bend that note by (its recording's tuning corrected): notes
    are rendered in passes, one per bend. Returns (audio, [notes that had to be bent into range]).
    bend=False plays the keys as given (for a drum kit, whose keys are pieces rather than a range, and a
    mic that hears only some of them)."""
    passes = {}
    stretched = []
    if bend:
        lo, hi = key_range(sfz)
        for s, d, m, v, *c in events:
            k = 0 if lo <= m <= hi else (m - hi if m > hi else m - lo)
            if k:
                stretched.append((s, m))
            passes.setdefault((k, round(c[0]) if c else 0), []).append((s, d, m - k, v))
    else:
        passes[(0, 0)] = [e[:4] for e in events]
    wrapped = _wrapper(sfz) if bend else sfz
    out = None
    with tempfile.TemporaryDirectory(prefix="perform_sfz_") as tmp:
        for (k, cents), evs in passes.items():
            if abs(k) > 12:
                raise ValueError(f"{os.path.basename(sfz)}: notes {abs(k)} semitones outside its range")
            mid, wav = os.path.join(tmp, "in.mid"), os.path.join(tmp, "out.wav")
            _midi(evs, mid, k + cents / 100, tail)
            r = subprocess.run([paths.sfizz(), "--sfz", wrapped, "--midi", mid, "--wav", wav, "-s", str(SR), "--use-eot",
                                "-p", "256"], capture_output=True, text=True,
                               creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
                               | getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if r.returncode or not os.path.exists(wav):
                raise RuntimeError(f"sfizz_render failed on {sfz}: {r.stderr[-800:]}")
            y, sr = sf.read(wav, always_2d=True, dtype="float32")
            assert sr == SR, sr
            if out is None:
                out = y
            else:
                n = max(len(out), len(y))
                out = np.pad(out, ((0, n - len(out)), (0, 0))) + np.pad(y, ((0, n - len(y)), (0, 0)))
            os.remove(wav)
    return out, stretched


def tuning(sfz, keys, window=(0.03, 0.3), vel=90):
    """Cents each key of an SFZ instrument sounds above equal temperament (A440): the key rendered alone and
    its fundamental's phase followed (complex demodulation) through `window` seconds after the onset (early
    for a pluck, whose pitch settles as it dies; later for a held note). Cached in the state folder's tuning.json,
    keyed by the SFZ's path under PERFORM_SSO (or its full path)."""
    import json
    import scipy.signal as sig
    cache_path = paths.state("tuning.json")
    cache = json.load(open(cache_path, encoding="utf-8")) if os.path.exists(cache_path) else {}
    try:
        rel = os.path.relpath(sfz, paths.sso())
        rel = os.path.abspath(sfz) if rel.startswith("..") else rel
    except (FileNotFoundError, ValueError):
        rel = os.path.abspath(sfz)
    rel = rel.replace("\\", "/")
    out, dirty = {}, False
    for key in sorted(set(keys)):
        tag = f"{rel}|{key}|{window[0]:g}-{window[1]:g}|{vel}"
        if tag not in cache:
            y, _ = render(sfz, [(0.05, window[1] + 0.2, key, vel)], tail=0.5)
            m = y.mean(axis=1)
            e = np.abs(m)
            on = int(np.argmax(e > e.max() * 0.05))
            seg = m[on + int(window[0] * SR):on + int(window[1] * SR)]
            f0 = 440 * 2 ** ((key - 69) / 12)
            t = np.arange(len(seg)) / SR
            z = seg * np.exp(-2j * np.pi * f0 * t)
            sos = sig.butter(4, min(0.3 * f0, 40) / (SR / 2), output="sos")
            z = sig.sosfiltfilt(sos, z.real) + 1j * sig.sosfiltfilt(sos, z.imag)
            dev = np.diff(np.unwrap(np.angle(z))) * SR / (2 * np.pi)
            dev = dev[len(dev) // 10: -len(dev) // 10 or None]
            cache[tag] = float(np.clip(1200 * np.log2((f0 + np.median(dev)) / f0), -80, 80)) if len(dev) else 0.0
            dirty = True
        out[key] = cache[tag]
    if dirty:
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, indent=1, sort_keys=True)
    return out


class SFZ:
    """A player: these tracks' notes through one SFZ instrument (a path under PERFORM_SSO, or absolute).
    `vel` maps the composer's 0..1 velocity to MIDI; `keep(note)` picks which notes it plays. `tune`: a
    measuring window (s after onset, see `tuning`) to correct each key's recording to equal temperament."""
    stretched = {}

    def __init__(self, sfz, *tracks, vel=lambda v: 24 + 103 * v, keep=None, transpose=0, tune=None):
        self.sfz = resolve(sfz)
        self.tracks, self.vel, self.keep, self.transpose = tracks, vel, keep, transpose
        self.tune = tune

    def __call__(self, sc, a0, t1):
        evs = []
        for t in self.tracks:
            if t not in sc.tracks:
                continue
            for n in sc.tracks[t].notes:
                if n.start >= t1 or n.start + n.dur < a0 - 8 or (self.keep and not self.keep(n)):
                    continue
                if n.start < a0:                  # already sounding: start it at the window's edge
                    s, d = 0.0, n.start + n.dur - a0
                else:
                    s, d = n.start - a0, n.dur
                if d > 0.02:
                    evs.append((s, d, n.midi + self.transpose, int(np.clip(round(self.vel(n.vel)), 1, 127))))
        if not evs:
            return None
        if self.tune:
            c = tuning(self.sfz, [e[2] for e in evs], window=self.tune)
            evs = [e + (-c[e[2]],) for e in evs]
        y, stretched = render(self.sfz, evs)
        if stretched:
            SFZ.stretched.setdefault(os.path.basename(self.sfz), set()).update(m for _, m in stretched)
        return y


class Kit:
    """A multi-mic drum kit: these tracks' hits played on its keys, each mic rendered through its own SFZ
    (one sfizz run a mic) and summed with its gain and processing.

        Kit(folder, {"Kick In": (1.0, None), "Overheads": (0.5, dsp.highpass(200))}, {"kick": 36, "snare": 38})

    `keys[track]` is a key or a function of the note giving one; `vel` maps 0..1 to MIDI."""

    def __init__(self, folder, mics, keys, vel=lambda v: 24 + 103 * v, length=0.1):
        self.folder, self.mics, self.keys, self.vel, self.length = folder, mics, keys, vel, length

    def __call__(self, sc, a0, t1):
        evs = []
        for t, key in self.keys.items():
            if t not in sc.tracks:
                continue
            for n in sc.tracks[t].notes:
                if a0 <= n.start < t1:
                    k = key(n) if callable(key) else key
                    evs.append((n.start - a0, self.length, k, int(np.clip(round(self.vel(n.vel)), 1, 127))))
        if not evs:
            return None
        out = None
        for mic, (gain, fx) in self.mics.items():
            y, _ = render(os.path.join(self.folder, mic + ".sfz"), evs, bend=False)
            y = y * gain
            if fx:
                y = fx(y)
            out = y if out is None else np.pad(out, ((0, max(0, len(y) - len(out))), (0, 0))) +                 np.pad(y, ((0, max(0, len(out) - len(y))), (0, 0)))
        return out
