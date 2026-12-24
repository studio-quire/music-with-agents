"""Cutting passages out of renders, levelled alike, for listening side by side; and the writer render.py uses.

    python clip.py render.wav 23 29 out.mp3 --bpm 66 [--lufs -16]      bars, 0-based, in 4/4 at that tempo
    python clip.py render.wav 41.5 60 out.mp3 --seconds [--lufs -16]

Levelling goes through ffmpeg's EBU R128 measurement and the engine's look-ahead limiter, so a set of clips
differ in sound, not in how loud they are.

Claude Opus 5.5, 2026-11-20.
"""
import argparse
import os
import re
import subprocess
import sys

import numpy as np
import soundfile as sf


def lufs(x, sr):
    """Integrated loudness (ffmpeg's ebur128) of an array."""
    tmp = os.path.join(os.environ.get("TEMP", "."), f"clip_lufs_{os.getpid()}.wav")
    sf.write(tmp, x, sr, subtype="FLOAT")
    try:
        r = subprocess.run(["ffmpeg", "-nostats", "-i", tmp, "-af", "ebur128", "-f", "null", "-"],
                           capture_output=True, text=True)
        return float(re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)[-1])
    finally:
        os.remove(tmp)


def cut(x, sr, t0, t1, fade_in=0.4, fade_out=2.5):
    a, b = int(t0 * sr), min(len(x), int(t1 * sr))
    y = x[a:b].copy()
    fi, fo = min(len(y), int(fade_in * sr)), min(len(y), int(fade_out * sr))
    if fi:
        y[:fi] *= np.linspace(0, 1, fi)[:, None] ** 2
    if fo:
        y[-fo:] *= np.linspace(1, 0, fo)[:, None] ** 2
    return y


def limit(x, sr, ceiling=0.89, window=0.012):
    """The engine's look-ahead limiter: gain is the smoothed minimum of what each moment needs."""
    from scipy.ndimage import minimum_filter1d, uniform_filter1d
    w = int(window * sr) | 1
    need = np.minimum(1.0, ceiling / (np.abs(x).max(axis=1) + 1e-9))
    return x * uniform_filter1d(minimum_filter1d(need, w), w)[:, None]


def save_mp3(y, sr, path, level=None, wav=None):
    """Write an mp3; if `level` is given, bring it to that integrated loudness, limited the way the
    engine masters (so clips differ in sound, not in how loud they are). `wav`: also keep a 16-bit WAV."""
    if level is not None:
        g = 1.0
        for _ in range(3):
            z = limit(y * g, sr)
            g *= 10 ** ((level - lufs(z, sr)) / 20)
        y = limit(y * g, sr)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp.wav"
    sf.write(tmp, y, sr, subtype="PCM_24")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp, "-c:a", "libmp3lame", "-q:a", "2", path], check=True)
    os.remove(tmp)
    if wav:
        # rounded here: libsndfile floors negative floats, so silence written as float came out as -1s
        sf.write(wav, np.clip(np.round(y * 32767), -32768, 32767).astype(np.int16), sr, subtype="PCM_16")
    return y


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("wav")
    ap.add_argument("bar0", type=float, help="start: a bar (0-based), or seconds with --seconds")
    ap.add_argument("bar1", type=float, help="end: a bar, or seconds with --seconds")
    ap.add_argument("out")
    ap.add_argument("--bpm", type=float, help="the tempo, for bars in 4/4")
    ap.add_argument("--seconds", action="store_true", help="the start and end are in seconds")
    ap.add_argument("--tail", type=float, default=0.0, help="seconds kept after the end")
    ap.add_argument("--lufs", type=float, default=None, help="level the clip to this integrated loudness")
    a = ap.parse_args()
    if not a.seconds and not a.bpm:
        ap.error("give --bpm for bars, or --seconds")
    x, sr = sf.read(a.wav, always_2d=True)
    bar = 1.0 if a.seconds else 4 * 60 / a.bpm
    y = cut(x, sr, a.bar0 * bar, a.bar1 * bar + a.tail)
    save_mp3(y, sr, a.out, a.lufs)
    print(f"{a.out}: {len(y) / sr:.1f} s, {lufs(y, sr):.1f} LUFS before levelling")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
