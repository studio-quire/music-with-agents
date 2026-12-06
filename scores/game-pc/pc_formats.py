"""pc_formats.py: PC game music formats read into one plain form, as data (nothing in a file is run).

Each reader returns a dict:
  hz     the format's clock in ticks per second (None when it has a beat clock of its own: then ppq and tempo are set)
  notes  [(on, off, ch, pitch, vel)] in the format's ticks, MIDI channels (9 = drums)
  ctrl   [(tick, status, data1, data2)] program changes, controllers, pitch bends (data2 None for two-byte messages)
  meta   [(tick, type, bytes)] tempo / time signature / text events the file carries
  info   anything worth reporting (instrument lists, loop points, unknown events)

  mus(data)        Doom-engine MUS (Doom, Heretic, Hexen): 140 Hz, no beat clock at all
  xmi(data, seq)   Miles XMIDI (Arena, Ultima, many DOS games): 120 Hz; the file's tempo events are kept as hints
  org(data)        Organya (Cave Story): a beat clock of its own; see org(), and org_grid() for its grid
  smf(path)        a Standard MIDI File read as a clock only (for conversions whose tempo carries no beat)
"""
import struct

MUS_CTRL = {1: 0, 2: 1, 3: 7, 4: 10, 5: 11, 6: 91, 7: 93, 8: 64, 9: 67}
MUS_SYS = {10: 120, 11: 123, 12: 126, 13: 127, 14: 121}


def _vlq(d, i):
    v = 0
    while i < len(d):
        c = d[i]
        i += 1
        v = (v << 7) | (c & 0x7F)
        if not c & 0x80:
            break
    return v, i


def mus(data):
    if data[:4] != b"MUS\x1a":
        raise ValueError("not MUS")
    slen, sstart, pch, sch, ninst = struct.unpack_from("<HHHHH", data, 4)
    instr = list(struct.unpack_from("<%dH" % ninst, data, 16))
    d = data[sstart:sstart + slen]
    i, t = 0, 0
    vol = [100] * 16
    open_ = {}
    notes, ctrl, info = [], [], {"instruments": instr, "unknown": 0}

    def mch(c):
        return 9 if c == 15 else (c if c < 9 else c + 1)

    while i < len(d):
        b = d[i]
        i += 1
        last, typ, c = b & 0x80, (b >> 4) & 7, b & 15
        ch = mch(c)
        if typ == 0:
            n = d[i] & 0x7F
            i += 1
            q = open_.get((ch, n))
            if q:
                on, v = q.pop(0)
                notes.append((on, max(t, on + 1), ch, n, v))
        elif typ == 1:
            n = d[i]
            i += 1
            if n & 0x80:
                vol[c] = d[i] & 0x7F
                i += 1
            n &= 0x7F
            if vol[c] == 0:                    # a zero-volume play is a release in some MUS writers
                q = open_.get((ch, n))
                if q:
                    on, v = q.pop(0)
                    notes.append((on, max(t, on + 1), ch, n, v))
            else:
                open_.setdefault((ch, n), []).append((t, vol[c]))
        elif typ == 2:
            v = d[i] * 64
            i += 1
            ctrl.append((t, 0xE0 | ch, v & 0x7F, (v >> 7) & 0x7F))
        elif typ == 3:
            k = d[i]
            i += 1
            if k in MUS_SYS:
                ctrl.append((t, 0xB0 | ch, MUS_SYS[k], 0))
        elif typ == 4:
            k, v = d[i], d[i + 1] & 0x7F
            i += 2
            if k == 0:
                ctrl.append((t, 0xC0 | ch, v, None))
            elif k in MUS_CTRL:
                ctrl.append((t, 0xB0 | ch, MUS_CTRL[k], v))
        elif typ == 5:
            pass
        elif typ == 6:
            break
        else:
            info["unknown"] += 1
        if last:
            dt, i = _vlq(d, i)
            t += dt
    for (ch, n), q in open_.items():
        for on, v in q:
            notes.append((on, max(t, on + 1), ch, n, v))
    notes.sort()
    return dict(hz=140.0, notes=notes, ctrl=ctrl, meta=[], info=info, end=t)


def _iff(d, start, end):
    i = start
    while i + 8 <= end:
        cid, ln = d[i:i + 4], struct.unpack_from(">I", d, i + 4)[0]
        yield cid, i + 8, ln
        i += 8 + ln + (ln & 1)


def xmi_sequences(data):
    """The EVNT chunks of an XMI file, in order (a file can hold several sequences)."""
    out = []

    def walk(s, e):
        for cid, p, ln in _iff(data, s, e):
            if cid in (b"FORM", b"CAT "):
                walk(p + 4, p + ln)
            elif cid == b"EVNT":
                out.append(data[p:p + ln])
    walk(0, len(data))
    return out


def xmi(data, seq=0):
    seqs = xmi_sequences(data)
    d = seqs[seq]
    i, t = 0, 0
    notes, ctrl, meta = [], [], []
    info = {"sequences": len(seqs), "xmi_ctrl": {}}
    while i < len(d):
        b = d[i]
        if b < 0x80:                           # interval: a run of bytes under 0x80, summed
            while i < len(d) and d[i] < 0x80:
                t += d[i]
                i += 1
            continue
        i += 1
        kind, ch = b & 0xF0, b & 0x0F
        if b == 0xFF:
            typ = d[i]
            ln, j = _vlq(d, i + 1)
            payload = d[j:j + ln]
            i = j + ln
            if typ == 0x2F:
                break
            meta.append((t, typ, payload))
        elif b in (0xF0, 0xF7):
            ln, j = _vlq(d, i)
            i = j + ln
        elif kind == 0x90:
            n, v = d[i], d[i + 1]
            dur, i = _vlq(d, i + 2)
            if v:
                notes.append((t, t + max(1, dur), ch, n, v))
        elif kind in (0x80, 0xA0, 0xE0):
            if kind == 0xE0:
                ctrl.append((t, b, d[i], d[i + 1]))
            i += 2
        elif kind == 0xB0:
            k, v = d[i], d[i + 1]
            i += 2
            if 110 <= k <= 120:                # XMIDI's own controllers (loops, locks, callbacks): kept as info only
                info["xmi_ctrl"].setdefault(k, []).append((t, v))
            else:
                ctrl.append((t, b, k, v))
        elif kind in (0xC0, 0xD0):
            if kind == 0xC0:
                ctrl.append((t, b, d[i], None))
            i += 1
        else:
            i += 1
    notes.sort()
    return dict(hz=120.0, notes=notes, ctrl=ctrl, meta=meta, info=info, end=t)


def smf(path):
    """A Standard MIDI File as a clock-only stream (1000 Hz, real time through its tempo map), for files whose beat
    grid isn't to be trusted (a played-in performance at a nominal tempo). Reads with ../midi/midilib.py."""
    import os, sys, bisect
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "midi"))
    import midilib
    m = midilib.read(path)
    tpb = m["tpb"]
    tempos = m["tempos"] or [(0, 120.0)]
    if tempos[0][0] > 0:
        tempos = [(0, 120.0)] + tempos
    tt, acc = [], []
    ms = 0.0
    for i, (t, bpm) in enumerate(tempos):
        if i:
            pt, pb = tempos[i - 1]
            ms += (t - pt) * 60000.0 / (pb * tpb)
        tt.append(t)
        acc.append(ms)

    def to_ms(t):
        i = max(0, bisect.bisect_right(tt, t) - 1)
        return acc[i] + (t - tt[i]) * 60000.0 / (tempos[i][1] * tpb)
    notes = [(to_ms(on), to_ms(off), ch, p, v) for on, off, tr, ch, p, v in m["notes"]]
    ctrl = []
    for (tr, ch), progs in m["programs"].items():
        for t, prog, msb, lsb in progs:
            ctrl.append((to_ms(t), 0xC0 | ch, prog, None))
    for ch in m["drum_channels"]:
        if ch != 9:
            notes = [(a, b, 9 if c == ch else c, p, v) for a, b, c, p, v in notes]
    return dict(hz=1000.0, notes=sorted(notes), ctrl=sorted(ctrl), meta=[], info=dict(tpb=tpb, tempos=tempos[:5]),
                end=max([n[1] for n in notes] + [0]))


ORG_DRUMS = {0: 36, 1: 36, 10: 36, 2: 38, 3: 38, 4: 45, 11: 45, 5: 42, 6: 46, 7: 49, 8: 75, 9: 75}


def org(data):
    """Organya (Pixel's tracker for Cave Story): a step clock with the beat written in the file. Header: wait (ms a
    step), steps a beat, beats a bar, loop start and end (steps), then 16 tracks (8 wave voices, 8 drum voices): each
    an instrument number, a pizzicato flag and its events (step, key 0-95, length in steps, volume, pan; key 255 = no
    new note). Key 36 is middle C (the wave table's 262 Hz at the fourth of eight octaves), so MIDI pitch = key + 24.
    hz is steps per second; the grid comes with it (see 'grid')."""
    if data[:4] != b"Org-":
        raise ValueError("not Organya")
    wait, line, dot, lstart, lend = struct.unpack_from("<HBBii", data, 6)
    p = 18
    tracks = []
    for i in range(16):
        freq, inst, pi, n = struct.unpack_from("<HBBH", data, p)
        p += 6
        tracks.append(dict(freq=freq, inst=inst, pi=pi, n=n))
    notes, ctrl = [], []
    for i, tr in enumerate(tracks):
        n = tr["n"]
        pos = struct.unpack_from("<%di" % n, data, p); p += 4 * n
        key = data[p:p + n]; p += n
        ln = data[p:p + n]; p += n
        vol = data[p:p + n]; p += n
        p += n                                   # pan
        ch = i if i < 8 else 9
        if i < 8:
            ctrl.append((0, 0xC0 | ch, 80, None))   # square lead as a neutral stand-in sound for song.mid
        v = 200
        for j in range(n):
            if vol[j] != 255:
                v = vol[j]
            if key[j] == 255:
                continue
            L = 1 if (tr["pi"] and i < 8) else max(1, ln[j])
            pitch = key[j] + 24 if i < 8 else ORG_DRUMS.get(tr["inst"], 75)
            notes.append((pos[j], pos[j] + L, ch, pitch, max(1, min(127, v * 127 // 254))))
    # a voice's next note cuts the one before (each track is one voice)
    notes.sort(key=lambda x: (x[2], x[0]))
    cut = []
    for k, nt in enumerate(notes):
        nxt = notes[k + 1] if k + 1 < len(notes) and notes[k + 1][2] == nt[2] and nt[2] != 9 else None
        cut.append((nt[0], min(nt[1], nxt[0]) if nxt else nt[1]) + nt[2:])
    notes = sorted(cut)
    info = dict(wait_ms=wait, beats_per_bar=line, steps_per_beat=dot, loop=(lstart, lend),
                waves={i: (t["inst"], t["pi"]) for i, t in enumerate(tracks[:8]) if t["n"]},
                drums={i - 8: t["inst"] for i, t in enumerate(tracks) if i >= 8 and t["n"]})
    return dict(hz=1000.0 / wait, notes=notes, ctrl=ctrl, meta=[], info=info, end=max([x[1] for x in notes] + [0]))


def org_grid(r):
    """The grid an Organya file states: steps per beat and beats per bar. Steps a beat divisible by 3 are written as
    compound time (a beat of three eighths, 6/8 or 12/8), otherwise simple time with the beat a quarter."""
    dot, line = r["info"]["steps_per_beat"], r["info"]["beats_per_bar"]
    wait = r["info"]["wait_ms"]
    if dot % 3 == 0:
        q_per_step = 1.5 / dot                   # a beat (three eighths) is 1.5 quarters
        sig = (line * 3, 8)
    else:
        q_per_step = 1.0 / dot
        sig = (line, 4)
    bpm = 60000.0 / (wait / q_per_step)
    return dict(kind="organya", beat=lambda t: t * q_per_step, tempos=[(0.0, bpm)], timesigs=[(0.0,) + sig],
                spb=lambda t: 60.0 / bpm)
