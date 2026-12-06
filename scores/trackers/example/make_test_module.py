"""make_test_module.py <out.mod>: write a tiny 4-channel ProTracker module, every sound and note made here, so the
tracker route can be run end to end without anyone's music:

  python -I make_test_module.py test_tune.mod
  python -I ../mod_score.py test_tune.mod test_tune_out

and test_tune_out/score.txt should match test_tune.score.txt beside this script.

What's in it (about 10 KB), chosen so the score has something to show for each step of the reading:
- Five synthesised 8-bit samples: kick and snare (named, so judged by name), a short bright noise named "tss" (no
  telling name, so judged a drum by its sound), a one-cycle square bass, and a lead whose loop sounds G when the
  pattern says C, as real samples often do: the score prints what sounds. Both pitched samples sit about a sixth of
  a semitone flat of A440, as Amiga samples can; the score takes that out and says so. (The lead's tuning is the
  one that showed the detector naming some pitches a semitone low: see ../README.md.)
- Four patterns' worth of order list, 0 1 0 2: pattern 0 comes back, so its bars print as repeats.
- Effects the player has to honour: a pattern loop (E60 / E61, bar played twice), a speed change (F05, tempo up from
  125 to 150 BPM), a position jump back to order 1 (B01, so the song ends there, as a tracker's "play once" does),
  arpeggios (0xy, printed as the chords they cycle), a tone portamento (3xx, printed at the note it reaches) and
  an echo channel (channel 4 repeating the lead three rows later at volume 24 via Cxx, left out of the score).
"""
import argparse
import struct

import numpy as np

PAL = 3546895.0
RATE = PAL / 428.0                      # what a sample plays at on C-2: its own rate, about 8287 Hz
# ProTracker periods at finetune 0, C-1 to B-3; index = written note - 48 (C-2 = 60, as modlib counts)
PERIODS = [856, 808, 762, 720, 678, 640, 604, 570, 538, 508, 480, 453,
           428, 404, 381, 360, 339, 320, 302, 285, 269, 254, 240, 226,
           214, 202, 190, 180, 170, 160, 151, 143, 135, 127, 120, 113]
KICK, SNARE, TSS, BASS, LEAD = 1, 2, 3, 4, 5
BASS_SHIFT, LEAD_SHIFT = -12, +7        # what each sounds against its written note
rng = np.random.default_rng(1)


def samples():
    t = lambda secs: np.arange(int(secs * RATE)) / RATE  # noqa: E731
    tk = t(0.2)
    kick = np.sin(2 * np.pi * np.cumsum(45 + 100 * np.exp(-tk / 0.03)) / RATE) * np.exp(-tk / 0.08)
    ts = t(0.18)
    snare = 0.6 * rng.uniform(-1, 1, len(ts)) * np.exp(-ts / 0.05) + 0.5 * np.sin(2 * np.pi * 180 * ts) * np.exp(-ts / 0.03)
    th = t(0.12)
    tss = np.diff(rng.uniform(-1, 1, len(th) + 1)) * 0.5 * np.exp(-th / 0.03)
    bass = np.where(np.arange(64) < 32, 0.5, -0.5)                   # one cycle: 8287 / 64 = 129.5 Hz, C3 a bit flat
    n = np.arange(2004)
    lead = sum(np.sin(2 * np.pi * 94 * k * n / 2004) / k for k in range(1, 7)) * 0.35   # 94 cycles: 388.7 Hz, G4 flat
    # (name, data, loop start, loop length) in samples; ProTracker counts them in words, so all even
    return [("kick", kick, 0, 0), ("snare", snare, 0, 0), ("tss", tss, 0, 0),
            ("bass", bass, 0, 64), ("lead", lead, 0, 2004)]


def tune():
    """{pattern: {(row, channel): (sample, written note or None, effect, param)}} and the order list."""
    pats = {0: {}, 1: {}, 2: {}}

    def put(p, row, ch, smp=0, note=None, cmd=0, prm=0):
        old = pats[p].get((row, ch), (0, None, 0, 0))
        pats[p][(row, ch)] = (smp or old[0], note if note is not None else old[1], cmd or old[2], prm or old[3])

    def drums(p, bar, kick_on_10=False):
        b = bar * 16
        for r, s in ((0, KICK), (2, TSS), (4, SNARE), (6, TSS), (8, KICK), (10, KICK if kick_on_10 else TSS),
                     (12, SNARE), (14, TSS)):
            put(p, b + r, 0, s, 72 if s == TSS else 60)            # the noise played an octave up, at C-3

    def bass(p, bar, root, glide_to=None):
        b = bar * 16
        if glide_to is None:
            for r, d in ((0, 0), (3, 0), (6, 12), (8, 0), (11, 0), (14, 7)):
                put(p, b + r, 1, BASS, root + d - BASS_SHIFT)
        else:
            put(p, b, 1, BASS, root - BASS_SHIFT)
            put(p, b + 8, 1, BASS, glide_to - BASS_SHIFT, 0x3, 0x10)   # tone portamento up to it
            put(p, b + 12, 1, BASS, root - BASS_SHIFT)

    def lead(p, notes, arps=()):
        """notes: (row, sounding MIDI pitch); arps: (first row, last row, 0xy)."""
        for row, pitch in notes:
            put(p, row, 2, LEAD, pitch - LEAD_SHIFT)
        for a, z, xy in arps:
            for row in range(a, z + 1):
                put(p, row, 2, cmd=0x0, prm=xy)

    # pattern 0: A minor, F, C, G
    drums(0, 0), drums(0, 1), drums(0, 2), drums(0, 3)
    for bar, root in enumerate((45, 41, 48, 43)):
        bass(0, bar, root)
    lead(0, [(0, 76), (4, 74), (6, 72), (8, 69), (12, 72), (16, 65), (24, 72), (28, 69),
             (32, 67), (34, 72), (36, 76), (40, 79), (44, 76), (48, 74), (56, 71), (60, 67)], arps=[(16, 23, 0x47)])
    # pattern 1: its first bar looped once (played twice), then F, G with a glide in the bass, E
    drums(1, 0), drums(1, 1), drums(1, 2), drums(1, 3, kick_on_10=True)
    put(1, 0, 0, cmd=0xE, prm=0x60)
    put(1, 15, 0, cmd=0xE, prm=0x61)
    bass(1, 0, 45), bass(1, 1, 41), bass(1, 2, 43, glide_to=50), bass(1, 3, 40)
    lead(1, [(0, 81), (4, 79), (6, 76), (8, 74), (10, 76), (12, 72), (16, 72), (20, 69), (24, 65), (28, 69),
             (32, 71), (36, 74), (40, 79), (44, 74), (48, 68), (56, 71), (60, 76)], arps=[(48, 55, 0x38)])
    # pattern 2: faster (speed 5), A minor, F, E, then a jump back to order 1, where the song ends
    drums(2, 0), drums(2, 1), drums(2, 2)
    put(2, 0, 1, cmd=0xF, prm=0x05)
    bass(2, 0, 45), bass(2, 1, 41), bass(2, 2, 40)
    lead(2, [(0, 76), (2, 74), (4, 72), (6, 71), (8, 69), (16, 65), (20, 69), (24, 72), (28, 77),
             (32, 76), (40, 68), (44, 71)], arps=[(16, 19, 0x47)])
    put(2, 47, 0, cmd=0xB, prm=0x01)
    # channel 4: the lead again three rows later, quieter (the tracker way of writing an echo)
    played = {0: 64, 1: 64, 2: 48}
    for p in pats:
        for (row, ch), (smp, note, _, _) in list(pats[p].items()):
            if ch == 2 and note is not None and row + 3 < played[p]:
                put(p, row + 3, 3, LEAD, note, 0xC, 0x18)
    return pats, [0, 1, 0, 2]


def write(path):
    smps = samples()
    pats, orders = tune()
    out = bytearray(b"test tune".ljust(20, b"\0"))
    datas = []
    for i in range(31):
        if i < len(smps):
            name, data, ls, ll = smps[i]
            raw = np.clip(np.round(np.asarray(data) * 127), -128, 127).astype(np.int8).tobytes()
            raw += b"\0" * (len(raw) % 2)
            datas.append(raw)
            out += name.encode("ascii").ljust(22, b"\0")
            out += struct.pack(">HBBHH", len(raw) // 2, 0, 64, ls // 2, ll // 2 if ll else 1)
        else:
            out += b"\0" * 22 + struct.pack(">HBBHH", 0, 0, 0, 0, 1)
    out += bytes([len(orders), 127]) + bytes(orders).ljust(128, b"\0") + b"M.K."
    for p in range(len(pats)):
        for row in range(64):
            for ch in range(4):
                smp, note, cmd, prm = pats[p].get((row, ch), (0, None, 0, 0))
                per = PERIODS[note - 48] if note is not None else 0
                out += bytes([(smp & 0xF0) | (per >> 8), per & 0xFF, ((smp & 0x0F) << 4) | cmd, prm])
    for raw in datas:
        out += raw
    with open(path, "wb") as fh:
        fh.write(out)
    return len(out)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Write a tiny ProTracker module made from scratch, for testing the "
                                             "tracker route end to end.")
    ap.add_argument("out", help="the .mod file to write")
    a = ap.parse_args()
    print(a.out, write(a.out), "bytes")
