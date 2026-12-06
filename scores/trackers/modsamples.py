"""modsamples.py: what each sample in a module is, and what pitch it sounds at.

analyse(m, notes) -> {sample index: dict(role, drum, native, conf, kind, chord, why, ...)}
  role   "pitched" (one pitch per note), "chord" (a sampled chord: every note sounds the chord's shape),
         "drum" (k s h c r t p as in the scores), "break" (a drum loop played whole or in slices),
         "other" (speech, effects, a phrase in one sample: not transcribed as notes), "unused".
  native the MIDI pitch (float) the sample sounds at its own rate, i.e. at note 60; note N then sounds native + N - 60.
         For a chord sample, its root.
  conf   how sure the pitch is (the detector's own measure, 0..1); 0 when no pitch was found and the written note is
         kept as it is.
  chord  a chord sample's intervals above its root, e.g. [0, 3, 7].

Pitch: ../bms/keysound_pitch.py's harmonic-salience detector (the one measured on BMS keysounds) on the sample
rendered at its own rate, its loop played out to 1.5 s, refined to a few cents from its harmonics, and corrected
where the detector's integer is clearly a semitone off (fine_pitch). On 64 samples whose short loop fixes the pitch
exactly it named the right pitch class every time. Chords: the sample's chroma
(energy per pitch class, after the detector's spectral whitening) matched against chord templates; on six chord
samples named Major / Minor / Arrested in one Amiga MOD it gave the named chord every time. Drums: from names
first (kick, snare, hat ...); else by sound and use: unpitched or many-peaked, not a sustained loop (a tiny noise
loop counts), and mostly played on one note even when the composer varies it; the kind (k s h c p) is then
guessed from brightness and length.

Run as: python -I modsamples.py <module> to print the table for one module.
"""
import math
import os
import re
import sys
from fractions import Fraction

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "bms"))
import keysound_pitch as kp  # noqa: E402
import modlib  # noqa: E402

SR = 22050
PC = ["c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b"]

DRUM_RE = [
    ("k", r"kick|kik|kck|\bbd\b|\bbd\d|bassdrum|bass ?drum|\bbdrum|909 ?bd|808 ?bd|\bbd[ _.-]|\bbassd"),
    ("s", r"snare|snr|\bsd\b|\bsd\d|\bsd[ _.-]|clap|\brim\b|rimshot|\bsn\b|\bsn\d"),
    ("h", r"hi-?hat|hihat|\bhh\b|\bhh\d|\bhh[ _.-]|\bhat|\bchh|\bohh|\bclosed ?h|\bopen ?h|shake|shkr|tambou?r"),
    ("c", r"crash|cymb|\bcym|china|splash|\bcrsh"),
    ("r", r"\bride"),
    ("t", r"\btom\b|\btoms\b|\btom\d|floor ?tom"),
    ("p", r"perc|conga|bongo|cowbell|clave|wood ?block|triangle|guiro|timbale|agogo|tabla|djembe|cabasa|maraca|"
          r"\bdrum\b|\bdrums\b"),
]
BREAK_RE = r"break|amen|\bloop|\bbeat|\bbrk|drumloop|funky ?drum|apache"
CHORD_RE = r"chord|\bmaj\b|\bmin\b|major|minor|\bm7\b|maj7|\bdim\b|\bsus\d?\b|\bstab|7th|arrest"
OTHER_RE = r"\bvox\b|voice|vocal|speech|\bsay|\bspeak|yeah|\bfx\b|\bsfx|effect|explo|laser|\bsweep|whoosh|\bscream"

TEMPLATES = {"major": [0, 4, 7], "minor": [0, 3, 7], "fifth": [0, 7], "sus4": [0, 5, 7], "sus2": [0, 2, 7],
             "dim": [0, 3, 6], "aug": [0, 4, 8], "maj7": [0, 4, 7, 11], "min7": [0, 3, 7, 10], "dom7": [0, 4, 7, 10],
             "min9": [0, 3, 7, 10, 14], "add9": [0, 4, 7, 14]}


def drum_from_name(name):
    n = name.lower()
    for r, pat in DRUM_RE:
        if re.search(pat, n):
            return r
    return None


def render(s, secs=1.5):
    """The sample at its own rate, its loop played out (ping-pong loops forward and back) to `secs`."""
    a = s.data
    if a is None or len(a) < 2:
        return np.zeros(0, np.float32)
    if not s.loop:
        return a
    head = a[:s.loop_end]
    loop = a[s.loop_start:s.loop_end]
    if s.pingpong and len(loop) > 2:
        loop = np.concatenate([loop, loop[-2:0:-1]])
    want = int(secs * s.c5speed)
    reps = max(0, int(math.ceil((want - len(head)) / max(1, len(loop)))))
    return np.concatenate([head] + [loop] * min(reps, 20000))


def resample(x, rate):
    """x at `rate` -> (x at SR, factor): a frequency read off the result, times factor, is the sample's own."""
    if len(x) < 2:
        return np.zeros(64, np.float32), 1.0
    fr = Fraction(SR / rate).limit_denominator(64)
    from scipy.signal import resample_poly
    y = resample_poly(x.astype(np.float64), fr.numerator, fr.denominator).astype(np.float32)
    return y, (fr.numerator / fr.denominator) * rate / SR


def detect_array(x, sr):
    old = kp.load
    kp.load = lambda path, sr_target=SR: (x, sr)
    try:
        return kp.detect("<sample>")
    finally:
        kp.load = old


def _spectrum(x, sr, secs=1.0, minfft=16384):
    xo, _ = kp.trim_onset(x, sr)
    seg = xo[:int(secs * sr)]
    if len(seg) < 512:
        return None, None
    seg = seg * np.hanning(len(seg))
    nfft = 1 << int(math.ceil(math.log2(max(len(seg) * 4, minfft))))
    return np.fft.rfftfreq(nfft, 1.0 / sr), np.abs(np.fft.rfft(seg, nfft))


def refine(x, sr, midi):
    """An integer pitch made fine from its harmonics' peaks (parabolic interpolation), first 1 s after the onset."""
    f, S = _spectrum(x, sr)
    if f is None:
        return float(midi)
    df = f[1] - f[0]
    f0 = 440.0 * 2 ** ((midi - 69) / 12.0)
    ests, wts = [], []
    for h in range(1, 9):
        fh = f0 * h
        if fh > sr * 0.45:
            break
        lo, hi = int(fh * 2 ** (-0.6 / 12) / df), int(fh * 2 ** (0.6 / 12) / df) + 1
        if hi - lo < 3 or hi >= len(S) - 1:
            continue
        k = lo + int(np.argmax(S[lo:hi]))
        if k <= 0:
            continue
        a, b, c = S[k - 1], S[k], S[k + 1]
        d = 0.5 * (a - c) / (a - 2 * b + c + 1e-12)
        ests.append((k + d) * df / h)
        wts.append(b)
    ests, wts = np.array(ests), np.array(wts)
    ok = ests > 0
    if not ok.any():
        return float(midi)
    ests, wts = ests[ok], wts[ok]
    m = 69 + 12 * math.log2(float(np.exp(np.sum(np.log(ests) * wts) / np.sum(wts))) / 440.0)
    return m if abs(m - midi) < 0.6 else float(midi)


def harmonic_strength(f, A, pitches, sr):
    """For each MIDI pitch, the (compressed) spectrum's magnitude summed at its first eight harmonics."""
    f0 = 440.0 * 2 ** ((np.asarray(pitches, float) - 69) / 12.0)
    tot = np.zeros(len(f0))
    for h in range(1, 9):
        ok = f0 * h < sr * 0.45
        tot[ok] += np.interp(f0[ok] * h, f, A)
    return tot


def fine_pitch(x, sr, main):
    """The detector's integer pitch, made fine by refine(); corrected where it is clearly a semitone off.

    The detector scores candidates every quarter semitone by the strongest peak within +-0.35 semitone of each
    harmonic, so around a clean peak several candidates tie and the lowest wins: a sound 0.5-0.85 above an even MIDI
    number gets the integer below (rounding 66.5 goes to 66), now and then one above. refine() searches only +-0.6
    around that integer, so the true peaks fall outside and it returns a value pulled toward its window's edge,
    still on the wrong semitone. The check: the pitch within a semitone either side whose harmonics carry the most.
    Only where that names another semitone and carries at least twice what refine()'s reading does is refine() run
    again from there; otherwise refine()'s reading stands as it always did (a looser check moved many real samples
    with no evidence either way)."""
    r = refine(x, sr, main)
    f, S = _spectrum(x, sr)
    if f is None:
        return r
    A = np.sqrt(S)
    cands = np.arange(main - 1.0, main + 1.0 + 1e-9, 0.01)
    tot = harmonic_strength(f, A, cands, sr)
    hp = float(cands[int(np.argmax(tot))])
    if int(round(hp)) == int(round(r)) or tot.max() < 2 * harmonic_strength(f, A, [r], sr)[0]:
        return r
    r2 = refine(x, sr, int(round(hp)))
    return r2 if abs(r2 - hp) <= 0.1 else hp


def chroma(x, sr, factor=1.0):
    """Energy per pitch class (whitened spectrum, 60 Hz - 4 kHz), in the sample's own pitch frame."""
    f, S = _spectrum(x, sr)
    if f is None:
        return None
    W = kp.whiten(f, S)
    sel = (f > 60) & (f < 4000)
    midi = 69 + 12 * np.log2(f[sel] * factor / 440)
    near = np.round(midi)
    w = W[sel] ** 2 * (np.abs(midi - near) < 0.3)
    c = np.bincount(near.astype(int) % 12, weights=w, minlength=12)
    return c / (c.max() + 1e-12)


def match_chord(c, family=None):
    """Best chord template for a chroma: (score, name, root pc)."""
    best = (-1, None, 0)
    for name, t in TEMPLATES.items():
        if family and not name.startswith(family):
            continue
        for r in range(12):
            v = np.zeros(12)
            v[[(r + k) % 12 for k in t]] = 1
            sc = float(c @ v / (np.linalg.norm(c) * np.linalg.norm(v) + 1e-12))
            if sc > best[0]:
                best = (sc, name, r)
    return best


def analyse(m, notes):
    used = {}
    for n in notes:
        u = used.setdefault(n["smp"], dict(n=0, played=set(), offsets=0, by_note={}))
        u["n"] += 1
        u["played"].add(n["note"])
        u["by_note"][n["note"]] = u["by_note"].get(n["note"], 0) + 1
        u["offsets"] += n["offset"] > 0
    inames = {}
    if m.instruments:
        for ins in m.instruments:
            for _, s in ins.keymap:
                if s >= 0:
                    inames.setdefault(s, set()).add(ins.name.strip())
    out = {}
    for si, s in enumerate(m.samples):
        u = used.get(si)
        if not u:
            out[si] = dict(role="unused")
            continue
        label = " ".join([s.name.strip()] + sorted(x for x in inames.get(si, ()) if x)).strip()
        lname = label.lower()
        secs = len(s.data) / s.c5speed if s.data is not None else 0.0
        rec = dict(role=None, drum=None, native=None, conf=0.0, kind="", chord=None, chord_name=None, why="",
                   uses=u["n"], pitches=len(u["played"]), label=label, secs=round(secs, 3), loop=s.loop,
                   offsets=u["offsets"])
        out[si] = rec
        if s.adlib is not None:
            mult = s.adlib["carrier_mult"]
            rec.update(role="pitched" if s.adlib["typ"] == 2 else "drum", drum="p", conf=0.5, kind="adlib",
                       native=60 + 12 * math.log2(mult if mult else 0.5), why="AdLib FM instrument (pitch from its settings)")
            continue
        x, factor = resample(render(s), s.c5speed)
        d = detect_array(x, SR)
        rec.update(kind=d.get("kind", ""), conf=float(d.get("conf", 0.0)), unp=bool(d.get("unp", False)),
                   cent=d.get("cent"))
        if d.get("pitches"):
            main = d.get("main", d["pitches"][0])
            rec["native"] = fine_pitch(x, SR, main) + 12 * math.log2(factor)
            rec["detected"] = [p + 12 * math.log2(factor) for p in d["pitches"]]
        npitch = len(u["played"])
        top = max(u["by_note"].values()) / u["n"]          # share of the most used note
        rec["top_share"] = round(top, 2)
        spread = npitch >= 6 and top < 0.35               # used as an instrument plays a tune
        melodic = npitch >= 3 and top < 0.6
        kind = rec["kind"]
        loop_secs = (s.loop_end - s.loop_start) / s.c5speed if s.loop else 0
        name_drum = drum_from_name(label)
        named_chord = re.search(CHORD_RE, lname)
        # drum-like by sound and use: unpitched or many-peaked, not a sustained loop (or a tiny noise loop), and
        # mostly played on one note even when varied
        cent = rec.get("cent") or 0
        bright_noise = kind in ("chord", "phrase", "unpitched") and cent > 3500 and not named_chord \
            and (not s.loop or loop_secs < 0.05)                 # cymbals, hats, noise: often played at many pitches
        drum_like = bright_noise or ((kind == "unpitched" and (not s.loop or loop_secs < 0.05) and secs < 2.0)
                                     or (kind == "chord" and not s.loop and top >= 0.5 and not named_chord
                                         and d.get("tonal", 1) < 0.9)
                                     or (kind == "note" and rec["unp"] and npitch <= 2 and not s.loop and secs < 0.6)
                                     ) and not spread
        if re.search(BREAK_RE, lname) and secs > 0.6 and not (melodic and kind == "note"):
            rec.update(role="break", why="named as a loop or break")
            continue
        if name_drum and not (spread and kind == "note" and rec["conf"] >= 0.5 and not rec["unp"]):
            rec.update(role="drum", drum=name_drum, why="named")
            continue
        if drum_like:
            # brightness where it is played: a drum sampled at 8 kHz and played two octaves up is four times brighter
            usual = max(u["by_note"], key=u["by_note"].get)
            cent = (cent or 2000) * 2 ** ((usual - 60) / 12.0)
            rec["cent_played"] = round(cent)
            # bands checked on the named drums of the two sets (about four in five right; tuned there, so read it as
            # a rough figure): kick < 400 Hz < other percussion < 1200 < snare and clap < 4000 < hat, or cymbal when long
            if cent < 400:
                dr = "k"
            elif cent > 4000 or (kind == "unpitched" and s.loop):
                dr = "c" if secs > 0.8 and not s.loop else "h"
            elif cent > 1200:
                dr = "s"
            else:
                dr = "p"
            rec.update(role="drum", drum=dr, why="sounds like a drum, mostly played on one note: kind guessed from its "
                                                 "brightness and length")
            continue
        if named_chord or (kind == "chord" and rec["conf"] >= 0.5
                           and len({round(p) % 12 for p in rec.get("detected", [])}) >= 2):
            c = chroma(x, SR, factor)
            fam = "major" if re.search(r"\bmaj\b|major", lname) else "minor" if re.search(r"\bmin\b|minor", lname) else None
            if c is not None:
                sc, name, root = match_chord(c, fam)
                single = match_chord(c, "fifth")[0]
                if (named_chord and sc >= 0.8) or (sc >= 0.9 and sc > single + 0.05):
                    main = rec["native"] if rec["native"] is not None else 60.0
                    rn = main - ((round(main) - root) % 12)   # the root at or below the detected main pitch
                    rec.update(role="chord", chord=TEMPLATES[name], chord_name="%s %s" % (PC[root], name), native=rn,
                               conf=min(1.0, sc), named=bool(named_chord),
                               why="a sampled chord: %s, read from its sound%s" % (
                                   "%s %s" % (PC[root], name), " and name" if named_chord else ""))
                    continue
        if kind == "note" and rec["native"] is not None:
            rec.update(role="pitched", why="pitch from its sound")
            continue
        if kind == "chord" and rec["native"] is not None and (melodic or s.loop):
            rec.update(role="pitched", several=True, why="several pitches heard in it, the strongest kept")
            rec["conf"] = min(rec["conf"], 0.6)
            continue
        if kind == "phrase" and rec["native"] is not None and (melodic or s.loop):
            rec.update(role="pitched", why="pitch from the start of its sound (it changes later)")
            rec["conf"] *= 0.8
            continue
        if melodic:
            rec.update(role="pitched", native=60.0, conf=0.0, why="played as a tune, no pitch found")
            continue
        if re.search(OTHER_RE, lname) or secs > 1.2 or kind == "phrase":
            if rec["offsets"] and rec.get("unp"):
                rec.update(role="break", why="a long unpitched sample played from offsets")
            else:
                rec.update(role="other", why="long, a phrase, or named as voice or effect")
            continue
        if rec["native"] is not None:
            rec.update(role="pitched", why="pitch from its sound")
            continue
        cent = rec.get("cent") or 2000
        rec.update(role="drum", drum="k" if cent < 400 else "h" if cent > 5000 else "s" if cent > 1200 else "p",
                   why="short and unpitched: kind guessed from its brightness")
    return out


def cli(argv=None):
    import argparse
    import modplay
    ap = argparse.ArgumentParser(description="What each sample a module plays was taken to be: its role (pitched, "
                                             "chord, drum, break, other), the pitch it sounds at its own rate "
                                             "(native, MIDI number) and why.")
    ap.add_argument("module", help="a MOD, S3M, XM or IT file")
    a = ap.parse_args(argv)
    mm = modlib.read(a.module)
    w = modplay.walk(mm)
    res = analyse(mm, w["notes"])
    for si, r in res.items():
        if r["role"] == "unused":
            continue
        nat = r.get("native")
        print("%3d %-30s %-7s %-2s %-9s conf %.2f native %s uses %4d pitches %2d  %s" % (
            si + 1, r["label"][:30], r["role"], r["drum"] or "", r["kind"], r["conf"],
            "%6.2f" % nat if nat is not None else "     -", r["uses"], r["pitches"], r["why"]))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cli()
