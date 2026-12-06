"""synth_truth.py: a short synthetic mix rendered from notes written here, with every note and hit written down, in
the multitrack truth format measure.py reads. For checking an install and the whole chain (route.py, score_audio.py,
measure.py) on audio that belongs to nobody, with exact answers.

  python synth_truth.py <out dir> [--bars 12] [--bpm 128] [--seed 1]

Writes mix.flac (44.1 kHz stereo) and truth.json: a lead tune (a detuned saw with a little vibrato), a bass (sine
plus a soft saw), sustained chords (a pad), and kick, snare and hats, over a chord loop in A minor, 4/4.

What it can and can't show: it shows that every stage runs and that the measures read the result. Its figures say
little about real recordings. Synthetic mixes are far easier than real ones: an earlier route in the same project
looked good on synthetic renders (pitch classes per half bar 74-90% right) and then lost most tunes on real tracks.
Written by Claude Opus 5.5 (2026-12-05) for Studio Quire.
"""
import os
import sys
import json
import numpy as np
import soundfile as sf

SR = 44100
LOOP = [("Am", 57, (0, 3, 7)), ("F", 53, (0, 4, 7)), ("C", 48, (0, 4, 7)), ("G", 55, (0, 4, 7))]   # name, root, triad
TUNE_A = [[(0, 4, 76), (4, 2, 74), (6, 2, 72), (8, 6, 71), (14, 2, 72)],
          [(0, 3, 69), (3, 3, 72), (6, 2, 77), (8, 4, 76), (12, 4, 72)],
          [(0, 2, 72), (2, 2, 74), (4, 4, 76), (8, 2, 79), (10, 2, 76), (12, 4, 72)],
          [(0, 6, 74), (6, 2, 71), (8, 4, 67), (12, 2, 71), (14, 2, 74)]]
TUNE_B = [[(0, 2, 81), (2, 2, 79), (4, 4, 76), (8, 4, 72), (12, 2, 76), (14, 2, 79)],
          [(0, 4, 81), (4, 4, 77), (8, 2, 72), (10, 2, 74), (12, 4, 77)],
          [(0, 6, 79), (6, 2, 76), (8, 2, 72), (10, 2, 76), (12, 4, 79)],
          [(0, 4, 83), (4, 4, 79), (8, 8, 74)]]


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12)


def env(n, a=0.005, r=0.05):
    e = np.ones(n, np.float32)
    na, nr = min(n, int(a * SR)), min(n, int(r * SR))
    e[:na] = np.linspace(0, 1, na)
    if nr:
        e[-nr:] *= np.linspace(1, 0, nr)
    return e


def saw(f, n, phase=0.0):
    t = np.arange(n) / SR
    out = np.zeros(n, np.float32)
    for k in range(1, int(min(40, 16000 / max(f, 1))) + 1):
        out += np.sin(2 * np.pi * k * f * t + phase * k) / k
    return out * 0.6


def lead_note(m, n):
    t = np.arange(n) / SR
    vib = 1 + 0.004 * np.sin(2 * np.pi * 5.5 * t) * np.clip(t / 0.2, 0, 1)
    f = hz(m) * vib
    ph = 2 * np.pi * np.cumsum(f) / SR
    x = sum(np.sin(k * ph) / k for k in range(1, 24) if k * hz(m) < 16000)
    ph2 = 2 * np.pi * np.cumsum(f * 1.004) / SR
    x = x + sum(np.sin(k * ph2) / k for k in range(1, 24) if k * hz(m) < 16000)
    return (0.25 * x * env(n, 0.01, 0.06)).astype(np.float32)


def bass_note(m, n):
    t = np.arange(n) / SR
    x = np.sin(2 * np.pi * hz(m) * t) + 0.3 * saw(hz(m), n)
    return (0.5 * x * env(n, 0.005, 0.03)).astype(np.float32)


def pad_chord(ms, n):
    x = sum(saw(hz(m), n, phase=i) for i, m in enumerate(ms)) / len(ms)
    return (0.18 * x * env(n, 0.15, 0.3)).astype(np.float32)


def kick(n=int(0.35 * SR)):
    t = np.arange(n) / SR
    f = 50 + 90 * np.exp(-t * 30)
    return (0.9 * np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 9)).astype(np.float32)


def snare(rng, n=int(0.25 * SR)):
    t = np.arange(n) / SR
    noise = rng.standard_normal(n)
    noise = np.diff(noise, prepend=0)                  # brighter
    return (0.35 * noise * np.exp(-t * 18) + 0.3 * np.sin(2 * np.pi * 190 * t) * np.exp(-t * 25)).astype(np.float32)


def hat(rng, n=int(0.06 * SR)):
    x = rng.standard_normal(n)
    for _ in range(3):
        x = np.diff(x, prepend=0)
    return (0.05 * x * np.exp(-np.arange(n) / SR * 60)).astype(np.float32)


def write(out, bars=12, bpm=128.0, seed=1):
    rng = np.random.default_rng(seed)
    beat = 60.0 / bpm
    sixteenth = beat / 4
    total = bars * 4 * beat + 1.5
    mix = np.zeros((int(total * SR), 2), np.float32)
    notes, drums = [], []
    lead_pan, bass_pan, pad_pan = (0.45, 0.55), (0.5, 0.5), (0.6, 0.4)

    def put(x, t, pan):
        i = int(round(t * SR))
        n = min(len(x), len(mix) - i)
        mix[i:i + n, 0] += x[:n] * pan[0] * 2
        mix[i:i + n, 1] += x[:n] * pan[1] * 2

    start = 0.5
    for b in range(bars):
        name, root, triad = LOOP[b % 4]
        t0 = start + b * 4 * beat
        # chords: held through the bar
        chord = [root + 12 + iv for iv in triad]
        put(pad_chord(chord, int(4 * beat * SR)), t0, pad_pan)
        for m in chord:
            notes.append((t0, t0 + 4 * beat, m, "pad", "named"))
        # bass: root on beats 1 and 3, fifth or octave on the offbeats
        for pos, iv in ((0, 0), (6, 12), (8, 0), (14, 7)):
            m = root - 12 + iv
            t, d = t0 + pos * sixteenth, 2 * sixteenth if pos in (6, 14) else 4 * sixteenth
            put(bass_note(m, int(d * SR)), t, bass_pan)
            notes.append((t, t + d, m, "bass", "named"))
        # lead: a written tune, (position, length) in sixteenths and pitch; the middle four bars answer the first
        for pos, d16, m in (TUNE_B if (b // 4) % 3 == 1 else TUNE_A)[b % 4]:
            t, d = t0 + pos * sixteenth, d16 * sixteenth * 0.92
            put(lead_note(m, int(d * SR)), t, lead_pan)
            notes.append((t, t + d, m, "lead", "named"))
        # drums: four on the floor, snare on 2 and 4, hats on the offbeat eighths and some sixteenths
        for q in range(4):
            put(kick(), t0 + q * beat, (0.5, 0.5))
            drums.append((t0 + q * beat, "k"))
            if q in (1, 3):
                put(snare(rng), t0 + q * beat, (0.5, 0.5))
                drums.append((t0 + q * beat, "s"))
            for s16 in ((2,) if b % 2 == 0 else (2, 3)):
                t = t0 + q * beat + s16 * sixteenth
                put(hat(rng), t, (0.4, 0.6))
                drums.append((t, "h"))
    mix *= 10 ** (-1 / 20) / (float(np.abs(mix).max()) or 1.0)
    os.makedirs(out, exist_ok=True)
    sf.write(os.path.join(out, "mix.flac"), mix, SR)
    bar_list = [dict(sec=round(start + b * 4 * beat, 4), beats=4.0, bpm=bpm) for b in range(bars + 1)]
    doc = dict(id="synthetic", title="synthetic test mix", bars=bar_list, notes=sorted(notes), drums=sorted(drums),
               backing=[], unnamed=[], roles=dict(tune="^lead$", bass="^bass$"),
               chords=[(start + b * 4 * beat, start + (b + 1) * 4 * beat, LOOP[b % 4][0]) for b in range(bars)])
    with open(os.path.join(out, "truth.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh)
    print("%.1f s, %d notes, %d drum hits -> %s" % (total, len(notes), len(drums), out))
    return doc


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("out")
    ap.add_argument("--bars", type=int, default=12)
    ap.add_argument("--bpm", type=float, default=128.0)
    ap.add_argument("--seed", type=int, default=1)
    a = ap.parse_args()
    write(a.out, a.bars, a.bpm, a.seed)
