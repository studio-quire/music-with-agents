"""selftest.py: the PC route on music built here, so it can be checked without any game's data.

Builds a tune of two bars and a held close (melody, bass, kick, snare, hat, crash at 120 BPM in 4/4) twice: as a Doom-engine MUS file (a 140 Hz
clock and nothing else, its sixteenths rounded to 17 or 18 ticks as a MIDI-to-MUS converter would) and as an
Organya file (a step clock with the beat written in it). Each goes through pc_score.py into a temporary folder, and the
result is compared with the tune: every pitch and onset back where it was written, every onset on a sixteenth, and
the tempo and meter found. The MUS one exercises the grid search; the Organya one the stated grid.
Run as: python -I selftest.py"""
import os, sys, json, struct, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pc_score

# (onset, pitch, length), all in sixteenths
MELODY = [(0, 60, 2), (2, 62, 2), (4, 64, 1), (5, 65, 1), (6, 67, 2), (8, 69, 4), (12, 67, 2), (14, 64, 2),
          (16, 65, 2), (18, 64, 2), (20, 62, 1), (21, 64, 1), (22, 62, 2), (24, 62, 4), (28, 64, 4), (32, 60, 16)]
BASS = [(0, 48, 4), (4, 43, 4), (8, 45, 4), (12, 40, 4), (16, 41, 4), (20, 43, 4), (24, 43, 8), (32, 36, 16)]
KICK = [0, 16, 32]
CRASH = [0, 32]
SNARE = [4, 12, 20, 28]
HAT = list(range(2, 32, 2))


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def build_mus():
    """MUS at 140 Hz, 120 BPM: a quarter is 70 ticks, a sixteenth 17.5, rounded."""
    tick = lambda s: int(round(s * 17.5))
    ev = []                                       # (tick, order, bytes without the 'last' flag)
    for ch, notes in ((0, MELODY), (1, BASS)):
        ev.append((0, 0, bytes([0x40 | ch, 0, 73 if ch == 0 else 33])))      # instrument: flute, finger bass
        for on, p, ln in notes:
            ev.append((tick(on), 2, bytes([0x10 | ch, 0x80 | p, 100])))
            ev.append((tick(on + ln) - 1, 1, bytes([0x00 | ch, p])))
    for hits, key in ((KICK, 36), (SNARE, 38), (HAT, 42), (CRASH, 49)):
        for on in hits:
            ev.append((tick(on), 2, bytes([0x10 | 15, 0x80 | key, 110])))
            ev.append((tick(on) + 4, 1, bytes([0x00 | 15, key])))
    ev.sort(key=lambda e: (e[0], e[1]))
    body = b""
    for i, (t, _, b) in enumerate(ev):
        if i + 1 < len(ev) and ev[i + 1][0] == t:
            body += b
        else:
            nxt = ev[i + 1][0] if i + 1 < len(ev) else t
            body += bytes([b[0] | 0x80]) + b[1:] + vlq(nxt - t)
    body += bytes([0x60])                         # score end
    instr = [73, 33]
    start = 16 + 2 * len(instr)
    return b"MUS\x1a" + struct.pack("<HHHHHH", len(body), start, 2, 0, len(instr), 0) + \
        struct.pack("<%dH" % len(instr), *instr) + body


def build_org():
    """Organya: 125 ms a step, 4 steps a beat, 4 beats a bar (120 BPM), the loop's end after the last note. Wave
    tracks 0-1, drum tracks 8 (kick), 9 (snare), 10 (hat), 11 (crash). An Organya key is the MIDI pitch - 24."""
    tracks = [[] for _ in range(16)]              # [(step, key, length)]
    inst = [0] * 16
    for on, p, ln in MELODY:
        tracks[0].append((on, p - 24, ln))
    for on, p, ln in BASS:
        tracks[1].append((on, p - 24, ln))
    for ti, ins, hits in ((8, 0, KICK), (9, 2, SNARE), (10, 5, HAT), (11, 7, CRASH)):
        inst[ti] = ins
        tracks[ti] = [(on, 36, 1) for on in hits]
    out = b"Org-02" + struct.pack("<HBBii", 125, 4, 4, 0, 48)
    for i, tr in enumerate(tracks):
        out += struct.pack("<HBBH", 1000, inst[i], 0, len(tr))
    for tr in tracks:
        out += b"".join(struct.pack("<i", s) for s, k, l in tr)
        out += bytes(k for s, k, l in tr) + bytes(l for s, k, l in tr) + bytes([200] * len(tr)) + bytes([6] * len(tr))
    return out


def check(name, out_dir, want_bpm):
    doc = json.load(open(os.path.join(out_dir, "notes.json"), encoding="utf-8"))
    m = json.load(open(os.path.join(out_dir, "measure.json"), encoding="utf-8"))["measure"]
    six = doc["tpb"] / 4.0
    pitched = sorted((n[0] / six, n[4]) for n in doc["notes"] if n[3] != 9)
    drums = sorted((n[0] / six, n[4]) for n in doc["notes"] if n[3] == 9)
    t0 = min(pitched[0][0], drums[0][0])
    got = [(round(t - t0, 3), p) for t, p in pitched]
    want = sorted((float(on), p) for on, p, ln in MELODY + BASS)
    got_d = sorted(round(t - t0, 3) for t, p in drums)
    want_d = sorted(float(x) for x in KICK + SNARE + HAT + CRASH)
    bpm = doc["tempos"][0][1]
    meter = tuple(doc["timesigs"][0][1:]) if doc["timesigs"] else None
    fails = []
    if got != want:
        fails.append("pitched notes differ: %s" % [x for x in got if x not in want][:5])
    if got_d != want_d:
        fails.append("drum onsets differ")
    if m["on16"] != 1.0:
        fails.append("on sixteenths %.3f, not 1" % m["on16"])
    if abs(bpm - want_bpm) > 0.5:
        fails.append("tempo %.2f, not %g" % (bpm, want_bpm))
    if meter != (4, 4):
        fails.append("meter %s, not 4/4" % (meter,))
    if t0 % 16:
        fails.append("first note at sixteenth %g, not on a downbeat" % t0)
    print("%-8s %s  (%d notes, %g BPM, meter %s, %d%% on sixteenths)" % (
        name, "ok" if not fails else "FAILED: " + "; ".join(fails), len(got) + len(got_d), round(bpm, 2),
        "%d/%d" % meter if meter else "?", round(100 * m["on16"])))
    return not fails


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ok = True
    with tempfile.TemporaryDirectory() as tmp:
        for name, data, bpm in (("mus", build_mus(), 120), ("organya", build_org(), 120)):
            path = os.path.join(tmp, name + ".bin")
            with open(path, "wb") as fh:
                fh.write(data)
            out = os.path.join(tmp, name)
            pc_score.score_file(path, out, title="selftest " + name)
            ok &= check(name, out, bpm)
    sys.exit(0 if ok else 1)
