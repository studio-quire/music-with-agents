"""Known-answer audio for calibrating ears.py: a library's patches playing one tune, and real calls laid into a mix.

    python ears_sets.py sonatina --sso DIR [--sfizz sfizz_render] --out SETS/sonatina
        one plain tune on 21 of Sonatina Symphonic Orchestra's patches, each with the AudioSet class and the
        CLAP label that are its answer (needs sfizz_render and the SSO 4.0 release)
    python ears_sets.py mixes --calls SETS/real --class goose --bed mix.wav [--bed-to S] --snr DB --out SETS/mixes
        each real recording of that class (from the real set's manifest) laid into a 10 s stretch of the bed at
        SNR dB over it while it sounds, and 6 dB either side; plus the same stretches with nothing laid in. The
        answer is known: the thing is there, or not. That is how to learn whether the listener would find the
        real thing in your mix at your level, before asking whether it finds your built one

Each writes a manifest.json beside its files, which ears_calibrate.py reads. For the mixes, set --snr to how far
your own part stands over the rest while it sounds (render the part alone and the rest alone, and compare).

Claude Opus 5.5, 2026-11-20.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile

import numpy as np
import soundfile as sf

SR = 48000

# A plain tune in D, (MIDI, beats) at 100 BPM, about 10 s: steps, a leap to the octave, repeated notes.
TUNE = [(62, 1), (66, .5), (69, .5), (74, 1), (73, .5), (71, .5), (69, 1), (67, .5), (66, .5), (64, 1), (62, 1),
        (64, .5), (66, .5), (67, .5), (69, .5), (71, 1), (69, .5), (69, .5), (66, 1), (64, .5), (62, .5), (62, 2)]
BEAT = 0.6

# name: (patch under Sonatina, octave shift, the AudioSet class that is the answer or None, its CLAP label)
SONATINA = {
    "violin-vibrato": ("Strings - Notation/Violin Solo 1 Sustain.sfz", 1, "Violin, fiddle", "a violin"),
    "violin-plain": ("Strings - Notation/Violin Solo 2 Sustain Non-Vibrato.sfz", 1, "Violin, fiddle", "a violin"),
    "violin-marcato": ("Strings - Notation/Violin Solo 2 Marcato Non-Vibrato.sfz", 0, "Violin, fiddle", "a violin"),
    "violins": ("Strings - Notation/1st Violins Sustain.sfz", 1, "String section", "a string section"),
    "viola": ("Strings - Notation/Viola Solo Sustain.sfz", 0, None, "a viola"),
    "cello": ("Strings - Notation/Cello Solo Sustain.sfz", -1, "Cello", "a cello"),
    "bass-pizz": ("Strings - Notation/Bass Solo Pizzicato.sfz", -2, "Double bass", "a plucked double bass"),
    "flute": ("Woodwinds - Notation/Flute Solo 1 Sustain.sfz", 1, "Flute", "a flute"),
    "flute-plain": ("Woodwinds - Notation/Flute Solo 2 Sustain Non-Vibrato.sfz", 1, "Flute", "a flute"),
    "clarinet": ("Woodwinds - Notation/Clarinet Solo Sustain.sfz", 0, "Clarinet", "a clarinet"),
    "oboe": ("Woodwinds - Notation/Oboe Solo Sustain.sfz", 0, None, "an oboe"),
    "bassoon": ("Woodwinds - Notation/Bassoon Solo Sustain.sfz", -1, None, "a bassoon"),
    "trumpet": ("Brass - Notation/Trumpet Solo Sustain.sfz", 0, "Trumpet", "a trumpet"),
    "horn": ("Brass - Notation/Horn Solo Sustain.sfz", -1, "French horn", "a french horn"),
    "trombone": ("Brass - Notation/Tenor Trombone Solo Sustain.sfz", -1, "Trombone", "a trombone"),
    "tuba": ("Brass - Notation/Tuba Sustain.sfz", -2, None, "a tuba"),
    "piano": ("Grand Piano/Grand Piano.sfz", 0, "Piano", "a piano"),
    "glockenspiel": ("Percussion/Glockenspiel.sfz", 0, "Glockenspiel", "a glockenspiel"),
    "xylophone": ("Percussion/Xylophone.sfz", 1, "Marimba, xylophone", "a xylophone"),
    "harp": ("Concert Harp/Concert Harp.sfz", 0, "Harp", "a harp"),
    "choir": ("Chorus - Notation/Mixed Chorus.sfz", 0, "Choir", "a choir"),
}


def _render(sfizz, sfz, events, tail=1.5):
    """[(start s, dur s, midi, vel)] through one SFZ by sfizz_render; mono float32 at 48 kHz."""
    import mido
    tpb = 960
    tick = lambda s: int(round(s / 0.5 * tpb))
    msgs = []
    for s, d, m, v in events:
        msgs += [(tick(s), 1, mido.Message("note_on", note=m, velocity=v)),
                 (tick(s + d), 0, mido.Message("note_off", note=m, velocity=0))]
    mf = mido.MidiFile(ticks_per_beat=tpb)
    tr = mido.MidiTrack()
    mf.tracks.append(tr)
    tr.append(mido.MetaMessage("set_tempo", tempo=500000, time=0))
    now = 0
    for t, _, msg in sorted(msgs, key=lambda x: (x[0], x[1])):
        tr.append(msg.copy(time=t - now))
        now = t
    tr.append(mido.MetaMessage("end_of_track", time=tick(tail)))
    with tempfile.TemporaryDirectory() as tmp:
        mid, wav = os.path.join(tmp, "in.mid"), os.path.join(tmp, "out.wav")
        mf.save(mid)
        subprocess.run([sfizz, "--sfz", sfz, "--midi", mid, "--wav", wav, "-s", str(SR), "--use-eot"],
                       check=True, capture_output=True)
        y, sr = sf.read(wav, always_2d=True, dtype="float32")
    return y.mean(axis=1)


def sonatina(sso, sfizz, out):
    os.makedirs(out, exist_ok=True)
    man = []
    for name, (patch, octv, cls, label) in SONATINA.items():
        path = os.path.join(sso, patch)
        if not os.path.exists(path):        # the harp sits at the top level in some releases
            hits = [os.path.join(d, f) for d, _, fs in os.walk(sso) for f in fs if f == os.path.basename(patch)]
            path = hits[0]
        evs, t = [], 0.3
        for m, b in TUNE:
            evs.append((t, b * BEAT * 0.92, m + 12 * octv, 92))
            t += b * BEAT
        y = _render(sfizz, path, evs)
        y = y / (np.abs(y).max() + 1e-9) * 0.5
        f = f"{name}.wav"
        sf.write(os.path.join(out, f), y.astype(np.float32), SR, subtype="PCM_24")
        man.append({"file": f, "class": name, "audioset": cls, "label": label, "patch": patch})
        print(f, f"{len(y) / SR:.1f} s")
    json.dump(man, open(os.path.join(out, "manifest.json"), "w"), indent=1)


def mixes(calls_dir, cls, bed_path, snr_db, out, bed_to=None, seed=1):
    """Real recordings of `cls` (from calls_dir/manifest.json) laid into the bed at snr_db and 6 dB either side."""
    from math import gcd
    from scipy.signal import resample_poly
    man_real = json.load(open(os.path.join(calls_dir, "manifest.json"), encoding="utf-8"))
    calls = [m for m in man_real if m["class"] == cls]
    bed, sr = sf.read(bed_path, always_2d=True, dtype="float32")
    bed = bed.mean(axis=1)
    if sr != SR:
        bed = resample_poly(bed, SR // gcd(sr, SR), sr // gcd(sr, SR)).astype(np.float32)
    end = (bed_to or len(bed) / SR)
    if end < 11.5:
        sys.exit("the bed needs at least 11.5 s")
    os.makedirs(out, exist_ok=True)
    rng = np.random.default_rng(seed)
    man = []
    for k, g in enumerate(calls):
        x, gsr = sf.read(os.path.join(calls_dir, g["file"]), always_2d=True, dtype="float32")
        x = x.mean(axis=1)
        if gsr != SR:
            d = gcd(gsr, SR)
            x = resample_poly(x, SR // d, gsr // d).astype(np.float32)
        x = x[: 4 * SR]
        start = rng.uniform(0.5, end - 10.5)
        seg = bed[int(start * SR): int(start * SR) + 10 * SR].copy()
        at = int(rng.uniform(1.0, 5.0) * SR)
        n = min(len(x), len(seg) - at)
        # the call's level while it sounds (frames within 20 dB of its loudest), against the bed under it
        fr = int(0.05 * SR)
        m = n // fr
        e = (x[:m * fr].reshape(m, fr) ** 2).mean(1)
        on = e > e.max() * 0.01
        e_bed = (seg[at:at + m * fr].reshape(m, fr) ** 2).mean(1)
        for rel in (-6, 0, 6):
            snr = snr_db + rel
            gain = np.sqrt(e_bed[on].mean() / (e[on].mean() + 1e-12) * 10 ** (snr / 10))
            y = seg.copy()
            y[at:at + n] += gain * x[:n]
            y = y / (np.abs(y).max() + 1e-9) * 0.5
            f = f"{cls}{k:02d}_snr{snr:+.0f}.wav"
            sf.write(os.path.join(out, f), y, SR, subtype="PCM_24")
            man.append({"file": f, "class": cls, "snr_db": round(snr, 1), "rel_db": rel, "source": g["file"],
                        "bed_from_s": round(start, 2), "call_at_s": round(at / SR, 2)})
        f = f"bed{k:02d}.wav"
        sf.write(os.path.join(out, f), seg / (np.abs(seg).max() + 1e-9) * 0.5, SR, subtype="PCM_24")
        man.append({"file": f, "class": "none", "bed_from_s": round(start, 2)})
    json.dump(man, open(os.path.join(out, "manifest.json"), "w"), indent=1)
    print(len(man), "files")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("set", choices=["sonatina", "mixes"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--sso", help="sonatina: the 'Sonatina Symphonic Orchestra' folder")
    ap.add_argument("--sfizz", default=os.environ.get("PERFORM_SFIZZ") or shutil.which("sfizz_render") or "sfizz_render")
    ap.add_argument("--calls", help="mixes: the real set's folder (with manifest.json)")
    ap.add_argument("--class", dest="cls", default="goose", help="mixes: which class of real recording to lay in")
    ap.add_argument("--bed", help="mixes: the mix to lay them into (a stretch without the thing in it)")
    ap.add_argument("--bed-to", type=float, help="mixes: use the bed only up to here (s)")
    ap.add_argument("--snr", type=float, help="mixes: dB the calls stand over the bed while they sound")
    a = ap.parse_args()
    if a.set == "sonatina":
        if not a.sso:
            ap.error("--sso is needed")
        sonatina(a.sso, a.sfizz, a.out)
    else:
        if not (a.calls and a.bed and a.snr is not None):
            ap.error("--calls, --bed and --snr are needed")
        mixes(a.calls, a.cls, a.bed, a.snr, a.out, a.bed_to)


if __name__ == "__main__":
    main()
