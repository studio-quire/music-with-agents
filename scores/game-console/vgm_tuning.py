"""vgm_tuning.py: does each MIDI note name the pitch that sounds?

A sequence converted from game data (VGMTrans) keeps the game's note numbers; the instrument's sample and its tuning
decide what is heard. A sample recorded an octave away from where its tuning says, or a drum sample played as notes,
makes the note numbers say something other than the sound. For every instrument a track plays, this measures the
sample's own pitch (YIN on the held sample: its attack, then its loop repeated) and compares it with the root key and
tuning the SoundFont gives it: offset = measured pitch - root + tune, the semitones between the written note and the
sounding one. Prints per track and instrument: notes, offset, aperiodicity (how clearly pitched the sample is; drums
and noise read high). sample_pitch() is what vgm_score.py uses for rips no emulator here plays (PlayStation, DS).
Run as: python -I vgm_tuning.py <song.mid> <bank.sf2> [--json out.json]"""
import os, sys, json, math, collections, argparse
import numpy as np
import mido
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sf2lib


def yin(x, sr, fmin=27.5, fmax=4200.0, thresh=0.15):
    """-> (f0 Hz or None, aperiodicity 0..1) for a steady signal."""
    x = x - x.mean()
    n = len(x)
    tmax = min(int(sr / fmin), n // 3)
    tmin = max(2, int(sr / fmax))
    if tmax <= tmin + 2 or not np.any(x):
        return None, 1.0
    w = n - tmax
    # difference function via FFT autocorrelation
    f = np.fft.rfft(x, 2 * n)
    acf = np.fft.irfft(f * np.conj(f))[:tmax + 1]
    cs = np.concatenate([[0.0], np.cumsum(x * x)])
    e0 = cs[w] - cs[0]
    taus = np.arange(tmax + 1)
    et = cs[taus + w] - cs[taus]
    # acf over the window only: approximate with the full-signal acf scaled (signal is steady, so this holds well)
    d = e0 + et - 2 * acf * (w / n)
    d[0] = 0
    cmnd = np.ones_like(d)
    run = np.cumsum(d[1:])
    cmnd[1:] = d[1:] * np.arange(1, tmax + 1) / np.maximum(run, 1e-12)
    tau = None
    for t in range(tmin, tmax):
        if cmnd[t] < thresh:
            while t + 1 < tmax and cmnd[t + 1] < cmnd[t]:
                t += 1
            tau = t
            break
    if tau is None:
        tau = tmin + int(np.argmin(cmnd[tmin:tmax]))
    ap = float(cmnd[tau])
    if 1 <= tau < tmax:
        a, b, c = cmnd[tau - 1], cmnd[tau], cmnd[tau + 1]
        den = a - 2 * b + c
        shift = max(-1.0, min(1.0, 0.5 * (a - c) / den)) if den > 1e-12 else 0.0
    else:
        shift = 0.0
    return sr / (tau + shift), ap


def sample_pitch(sf, idx, looped):
    """-> (MIDI pitch of the sample at its own rate, aperiodicity) measured on its held sound."""
    a, sr = sf2lib.sample_audio(sf, idx, seconds=0.8, looped=looped)
    if len(a) < 64:
        return None, 1.0
    s = sf["samples"][idx]
    ls = s["loop"][0] - s["start"]
    # the steady part: after the loop start when looped, else the middle of the sample
    if looped and 0 <= ls < len(a) - 256:
        seg = a[max(ls, len(a) - int(0.4 * sr)):]
    else:
        seg = a[len(a) // 5: len(a) // 5 + int(0.3 * sr)]
    f0, ap = yin(seg.astype(np.float64), sr)
    if not f0:
        return None, ap
    return 69 + 12 * math.log2(f0 / 440.0), ap


def midi_programs(path):
    """-> Counter of (track, channel, 14-bit bank, bank MSB, bank LSB, program, key, velocity) over every note."""
    mf = mido.MidiFile(path)
    out = collections.Counter()
    for ti, tr in enumerate(mf.tracks):
        bank = collections.defaultdict(lambda: [0, 0])
        prog = collections.defaultdict(int)
        for msg in tr:
            if msg.type == "control_change" and msg.control in (0, 32):
                bank[msg.channel][0 if msg.control == 0 else 1] = msg.value
            elif msg.type == "program_change":
                prog[msg.channel] = msg.program
            elif msg.type == "note_on" and msg.velocity > 0:
                b = bank[msg.channel]
                out[(ti, msg.channel, b[0] * 128 + b[1], b[0], b[1], prog[msg.channel], msg.note, msg.velocity)] += 1
    return out


def audit(mid, sf2):
    sf = sf2lib.read(sf2)
    cache = {}
    rows = collections.defaultdict(lambda: dict(notes=0, offsets=collections.Counter(), ap=[], keys=[], missing=0))
    for (ti, ch, b14, msb, lsb, prog, key, vel), n in midi_programs(mid).items():
        z = None
        for bank in (b14, msb, lsb):
            z = sf2lib.zone_for(sf, bank, prog, key, vel)
            if z:
                break
        r = rows[(ti, ch, prog)]
        r["notes"] += n
        r["keys"] += [key] * n
        if not z:
            r["missing"] += n
            continue
        k = (z["sample"], z["looped"])
        if k not in cache:
            cache[k] = sample_pitch(sf, z["sample"], z["looped"])
        p, ap = cache[k]
        if z["scale"] == 0:
            ap = max(ap, 0.99)                # no key tracking: a fixed-pitch (drum) sound
        r["ap"] += [ap] * n
        if p is not None:
            r["offsets"][round(p - z["root"] + z["tune"], 1)] += n
    res = []
    for (ti, ch, prog), r in sorted(rows.items()):
        offs = r["offsets"]
        tot = sum(offs.values())
        main = None
        if tot:
            # the offset most notes share, to the nearest semitone
            semis = collections.Counter()
            for o, c in offs.items():
                semis[int(round(o))] += c
            main, cnt = semis.most_common(1)[0]
            share = cnt / tot
        res.append(dict(track=ti, channel=ch, program=prog, notes=r["notes"], missing=r["missing"],
                        offset=main, offset_share=round(share, 3) if tot else None,
                        offsets={str(k): v for k, v in sorted(offs.items())},
                        aperiodicity=round(float(np.median(r["ap"])), 3) if r["ap"] else None,
                        key_range=[min(r["keys"]), max(r["keys"])]))
    return res


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Per track and instrument of a converted MIDI: the semitones between "
                                             "the written notes and the pitch each sample sounds.")
    ap.add_argument("mid", help="MIDI from VGMTrans (vgmtrans.mid in a vgm_score.py output folder)")
    ap.add_argument("sf2", help="the SoundFont VGMTrans wrote beside it")
    ap.add_argument("--json", metavar="OUT", help="also write the rows as JSON (vgm_check.py --offsets reads it)")
    a = ap.parse_args()
    res = audit(a.mid, a.sf2)
    for r in res:
        print("track %2d ch %2d prog %3d  %5d notes  offset %s (%s of notes)  aperiodicity %s  keys %s  %s" % (
            r["track"], r["channel"], r["program"], r["notes"], r["offset"], r["offset_share"], r["aperiodicity"],
            r["key_range"], r["offsets"]))
    if a.json:
        json.dump(res, open(a.json, "w"), indent=1)
