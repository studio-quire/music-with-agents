"""modlib.py: read a tracker module (MOD, S3M, XM, IT/MPTM) into one plain form. Reads only; nothing in the file is
run. read(path) -> Module.

Notes are normalised so that, in every format, note N plays a sample at  c5speed * 2**((N - 60) / 12)  samples per
second (IT's C-5 = 60; S3M's octave 4 C, XM's C-4, ProTracker's C-2 / period 428 all map to 60). Special notes:
OFF (key off / note off), CUT, FADE. A cell is (note, instrument, volcmd, volval, cmd, param) with -1 for empty;
effects are put into one letter scheme, Impulse Tracker's (A speed, B jump, C break (row, plain number), D volume
slide, E/F portamento down/up, G tone portamento, H vibrato, J arpeggio, K/L vibrato or tone portamento with volume
slide, M channel volume, O sample offset, Q retrigger, S special (S6 fine pattern delay, SB loop, SC cut, SD delay,
SE pattern delay), T tempo, V global volume), plus five for MOD/XM effects IT has no letter for:
'c' set volume (MOD/XM Cxx), '!' key off at a tick (XM Kxx), '.' stop the song (ProTracker F00), '>' and '<'
portamento up and down per tick (MOD/XM 1xx, 2xx, whose F0-FF are not fine slides as IT's are).
volcmd: 'v' volume, 'p' pan, 'g' tone portamento (param: speed in the effect column's units), 'd'/'u' volume slide,
'D'/'U' fine volume slide, 'e'/'f' portamento down/up, 'h' vibrato.
"""
import struct
import numpy as np

OFF, CUT, FADE = 255, 254, 253
AMIGA_PAL = 3546895.0


class Sample:
    def __init__(self, **kw):
        self.name = ""
        self.filename = ""
        self.length = 0
        self.loop = False
        self.pingpong = False
        self.loop_start = 0
        self.loop_end = 0
        self.sus_loop = False
        self.c5speed = 8363.0
        self.volume = 64
        self.data = None         # float32 mono, -1..1
        self.adlib = None        # S3M AdLib instrument: dict(carrier_mult=...)
        self.__dict__.update(kw)


class Instrument:
    def __init__(self, **kw):
        self.name = ""
        self.filename = ""
        self.keymap = [(n, -1) for n in range(120)]   # note -> (note played, sample index)
        self.fadeout = 0
        self.nna = 0
        self.env = None          # volume envelope: dict(points=[(tick, 0..64)], sustain=(a,b)|None, loop=(a,b)|None)
        self.__dict__.update(kw)


class Module:
    def __init__(self):
        self.fmt = ""
        self.title = ""
        self.message = ""
        self.tracker = ""
        self.channels = 0
        self.orders = []          # pattern numbers; 254 = skip marker, 255 = end
        self.restart = 0
        self.patterns = []        # each: list of rows; row: list of cells per channel
        self.speed = 6
        self.tempo = 125
        self.highlight = None     # (rows per beat, rows per measure) as stored by IT/MPT
        self.linear = False
        self.samples = []
        self.instruments = []     # empty: notes name samples directly
        self.channel_off = set()  # channels muted or disabled in the file
        self.pattern_names = {}


def _s(b):
    b = b.split(b"\x00")[0]
    return b.decode("cp437", "replace").rstrip()


def _raw_text(b):
    """Name fields kept whole (trailing spaces off, nulls as spaces): authors write words across them."""
    return b.replace(b"\x00", b" ").decode("cp437", "replace").rstrip()


EMPTY = (-1, -1, -1, -1, -1, -1)


def read(path):
    data = open(path, "rb").read()
    if data[:4] == b"IMPM":
        return _read_it(data)
    if data[:17] == b"Extended Module: ":
        return _read_xm(data)
    if len(data) > 0x30 and data[0x2C:0x30] == b"SCRM":
        return _read_s3m(data)
    return _read_mod(data)


# ---------------------------------------------------------------- MOD

MOD_SIGS = {b"M.K.": 4, b"M!K!": 4, b"M&K!": 4, b"N.T.": 4, b"FLT4": 4, b"4CHN": 4, b"FLT8": 8, b"8CHN": 8,
            b"OKTA": 8, b"OCTA": 8, b"CD81": 8, b"6CHN": 6, b"2CHN": 2}


def _period_note(p):
    if p <= 0:
        return -1
    return int(round(60 + 12 * np.log2(428.0 / p)))


def _mod_effect(cmd, prm, fmt):
    """ProTracker / FT2 numbered effect -> (letter, param) in the IT scheme (None to drop)."""
    x, y = prm >> 4, prm & 15
    if cmd == 0:
        return ("J", prm) if prm else None
    if cmd == 1:     # always a plain per-tick slide here, even at F0-FF (IT reads those as fine)
        return (">", prm) if prm or fmt == "xm" else None
    if cmd == 2:
        return ("<", prm) if prm or fmt == "xm" else None
    if cmd == 3:
        return ("G", prm)
    if cmd == 4:
        return ("H", prm)
    if cmd == 5:
        return ("L", prm)
    if cmd == 6:
        return ("K", prm)
    if cmd == 7:
        return ("R", prm)
    if cmd == 8:
        return ("X", prm)
    if cmd == 9:
        return ("O", prm)
    if cmd == 0xA:
        if not prm and fmt == "mod":
            return None
        return ("D", (x << 4) if x else y)       # one direction: up wins, as in ProTracker
    if cmd == 0xB:
        return ("B", prm)
    if cmd == 0xC:
        return ("c", min(prm, 64))
    if cmd == 0xD:
        return ("C", x * 10 + y)
    if cmd == 0xE:
        if x == 1:
            return ("F", 0xF0 | y) if y or fmt == "xm" else None
        if x == 2:
            return ("E", 0xF0 | y) if y or fmt == "xm" else None
        if x == 6:
            return ("S", 0xB0 | y)
        if x == 9:
            return ("Q", y) if y else None
        if x == 0xA:
            return ("D", (y << 4) | 0xF) if y or fmt == "xm" else None
        if x == 0xB:
            return ("D", 0xF0 | y) if y or fmt == "xm" else None
        if x == 0xC:
            return ("S", 0xC0 | y)
        if x == 0xD:
            return ("S", 0xD0 | y)
        if x == 0xE:
            return ("S", 0xE0 | y)
        return None
    if cmd == 0xF:
        if prm == 0:
            return (".", 0) if fmt == "mod" else None
        return ("A", prm) if prm < 0x20 else ("T", prm)
    if fmt == "xm":
        if cmd == 16:
            return ("V", prm)
        if cmd == 17:
            return ("W", prm)
        if cmd == 20:
            return ("!", prm)
        if cmd == 27:
            return ("Q", prm)
        if cmd == 33:
            if x == 1:
                return ("F", 0xE0 | y)
            if x == 2:
                return ("E", 0xE0 | y)
    return None


def _read_mod(d):
    m = Module()
    m.fmt = "mod"
    sig = d[1080:1084]
    nch = MOD_SIGS.get(sig)
    if nch is None and sig[2:] in (b"CH", b"CN") and sig[:2].isdigit():
        nch = int(sig[:2])
    if nch is None and sig[1:] == b"CHN" and sig[:1].isdigit():
        nch = int(sig[:1])
    if nch is None and sig[:3] == b"TDZ" and sig[3:].isdigit():
        nch = int(sig[3:])
    nsmp = 31 if nch else 15
    if nch is None:
        nch = 4
        m.tracker = "Soundtracker (15 samples)"
    else:
        m.tracker = "ProTracker-compatible (%s)" % sig.decode("latin-1")
    m.title = _raw_text(d[0:20])
    m.channels = nch
    off = 20
    for i in range(nsmp):
        h = d[off:off + 30]
        off += 30
        name = _raw_text(h[0:22])
        ln = struct.unpack(">H", h[22:24])[0] * 2
        ft = h[24] & 15
        ft = ft - 16 if ft > 7 else ft
        vol = min(h[25], 64)
        ls = struct.unpack(">H", h[26:28])[0] * (2 if nsmp == 31 else 1)
        ll = struct.unpack(">H", h[28:30])[0] * 2
        loop = ll > 2 and ls + ll <= ln + 2
        m.samples.append(Sample(name=name, length=ln, loop=loop, loop_start=ls, loop_end=min(ls + ll, ln),
                                c5speed=AMIGA_PAL / 428 * 2 ** (ft / 96.0), volume=vol))
    song_len = d[off]
    m.restart = d[off + 1]
    orders = list(d[off + 2:off + 130])
    off += 130 + (4 if nsmp == 31 else 0)
    npat = max(orders) + 1
    m.orders = orders[:max(1, song_len)]
    flt8 = sig == b"FLT8"
    rowbytes = nch * 4
    for p in range(npat):
        rows = []
        base = off + p * 64 * rowbytes
        for r in range(64):
            row = []
            for c in range(nch):
                b = d[base + r * rowbytes + c * 4: base + r * rowbytes + c * 4 + 4]
                if len(b) < 4:
                    row.append(EMPTY)
                    continue
                smp = (b[0] & 0xF0) | (b[2] >> 4)
                per = ((b[0] & 0x0F) << 8) | b[1]
                cmd, prm = b[2] & 0x0F, b[3]
                e = _mod_effect(cmd, prm, "mod")
                row.append((_period_note(per), smp if smp else -1, -1, -1, e[0] if e else -1, e[1] if e else -1))
            rows.append(row)
        m.patterns.append(rows)
    if flt8:   # Startrekker 8-channel: each pattern stored as two 4-channel halves
        pats = []
        for p in range(0, len(m.patterns) - 1, 2):
            pats.append([a + b for a, b in zip(m.patterns[p], m.patterns[p + 1])])
        m.patterns = pats
        m.orders = [o // 2 for o in m.orders]
        m.channels = 8
    off += npat * 64 * rowbytes
    for s in m.samples:
        raw = d[off:off + s.length]
        off += s.length
        s.length = len(raw)
        s.data = np.frombuffer(raw, dtype=np.int8).astype(np.float32) / 128.0
        s.loop_end = min(s.loop_end, s.length)
        if s.loop and s.loop_end - s.loop_start < 2:
            s.loop = False
    return m


# ---------------------------------------------------------------- S3M

def _s3m_cmd(cmd, prm, fromit=False):
    if cmd <= 0 or cmd > 26:
        return -1, -1
    letter = chr(ord("A") + cmd - 1)
    if letter == "C" and not fromit:
        prm = (prm >> 4) * 10 + (prm & 15)
    return letter, prm


def _read_s3m(d):
    m = Module()
    m.fmt = "s3m"
    m.title = _raw_text(d[0:28])
    ordnum, insnum, patnum, flags, cwt, ffi = struct.unpack("<6H", d[0x20:0x2C])
    m.tracker = "Scream Tracker 3 (cwt %04x)" % cwt
    if cwt >> 12 == 3:
        m.tracker = "Impulse Tracker (S3M, cwt %04x)" % cwt
    elif cwt >> 12 == 5:
        m.tracker = "OpenMPT/ModPlug (S3M, cwt %04x)" % cwt
    m.speed = d[0x31] or 6
    m.tempo = d[0x32] if d[0x32] >= 32 else 125
    chset = d[0x40:0x60]
    m.channels = 32
    m.channel_off = {c for c in range(32) if chset[c] == 0xFF or chset[c] & 0x80}
    o = 0x60
    m.orders = list(d[o:o + ordnum])
    o += ordnum
    ins_ptr = struct.unpack("<%dH" % insnum, d[o:o + insnum * 2])
    o += insnum * 2
    pat_ptr = struct.unpack("<%dH" % patnum, d[o:o + patnum * 2])
    signed = ffi == 1
    maxch = 0
    for p in ins_ptr:
        h = d[p * 16:p * 16 + 0x50]
        if len(h) < 0x50:
            m.samples.append(Sample())
            continue
        typ = h[0]
        name = _raw_text(h[0x30:0x4C])
        fname = _s(h[1:13])
        if typ == 1:
            memseg = (h[0x0D] << 16) | struct.unpack("<H", h[0x0E:0x10])[0]
            length, lb, le = struct.unpack("<3I", h[0x10:0x1C])
            vol, pack, fl = h[0x1C], h[0x1E], h[0x1F]
            c2 = struct.unpack("<I", h[0x20:0x24])[0] or 8363
            bits16 = bool(fl & 4)
            stereo = bool(fl & 2)
            start = memseg * 16
            nb = length * (2 if bits16 else 1)
            raw = d[start:start + nb]
            if bits16:
                raw = raw[:len(raw) // 2 * 2]
                a = np.frombuffer(raw, dtype="<u2" if not signed else "<i2").astype(np.float32)
                a = (a - 32768) / 32768.0 if not signed else a / 32768.0
            else:
                a = np.frombuffer(raw, dtype=np.uint8 if not signed else np.int8).astype(np.float32)
                a = (a - 128) / 128.0 if not signed else a / 128.0
            if stereo:   # left block then right block; keep the left
                a = a[:length]
            loop = bool(fl & 1) and le > lb + 1
            m.samples.append(Sample(name=name, filename=fname, length=len(a), loop=loop, loop_start=lb,
                                    loop_end=min(le, len(a)), c5speed=float(c2), volume=min(vol, 64), data=a))
        elif typ >= 2:
            # AdLib: the carrier's frequency multiplier sets how far above the written note it sounds
            mult = h[0x11] & 15
            c2 = struct.unpack("<I", h[0x20:0x24])[0] or 8363
            m.samples.append(Sample(name=name, filename=fname, adlib=dict(carrier_mult=mult, typ=typ), c5speed=float(c2),
                                    volume=min(h[0x1C], 64)))
        else:
            m.samples.append(Sample(name=name, filename=fname))
    for p in pat_ptr:
        rows = [[EMPTY] * m.channels for _ in range(64)]
        if p == 0:
            m.patterns.append(rows)
            continue
        o = p * 16 + 2
        r = 0
        while r < 64 and o < len(d):
            what = d[o]
            o += 1
            if what == 0:
                r += 1
                continue
            ch = what & 31
            note = ins = vc = vv = cmd = prm = -1
            if what & 32:
                n, ins = d[o], d[o + 1]
                o += 2
                if n == 254:
                    note = CUT
                elif n < 0xF0 and (n & 15) < 12:
                    note = (n >> 4) * 12 + (n & 15) + 12
                ins = ins if ins else -1
            if what & 64:
                vc, vv = "v", min(d[o], 64)
                o += 1
            if what & 128:
                cmd, prm = _s3m_cmd(d[o], d[o + 1])
                o += 2
            rows[r][ch] = (note, ins, vc, vv, cmd, prm)
            if ch not in m.channel_off:
                maxch = max(maxch, ch + 1)
        m.patterns.append(rows)
    m.channels = max(1, maxch)
    m.patterns = [[row[:m.channels] for row in pat] for pat in m.patterns]
    return m


# ---------------------------------------------------------------- XM

def _read_xm(d):
    m = Module()
    m.fmt = "xm"
    m.title = _raw_text(d[17:37])
    m.tracker = _s(d[38:58])
    hsize = struct.unpack("<I", d[60:64])[0]
    songlen, restart, nch, npat, nins, flags, speed, bpm = struct.unpack("<8H", d[64:80])
    m.channels = nch
    m.restart = restart
    m.linear = bool(flags & 1)
    m.speed = speed or 6
    m.tempo = bpm or 125
    m.orders = list(d[80:80 + min(songlen, 256)])
    o = 60 + hsize
    for p in range(npat):
        phl = struct.unpack("<I", d[o:o + 4])[0]
        nrows = struct.unpack("<H", d[o + 5:o + 7])[0]
        psize = struct.unpack("<H", d[o + 7:o + 9])[0]
        o += phl
        rows = [[EMPTY] * nch for _ in range(nrows or 64)]
        q, end = o, o + psize
        for r in range(nrows if psize else 0):
            for c in range(nch):
                if q >= end:
                    break
                b = d[q]
                q += 1
                if b & 0x80:
                    note = d[q] if b & 1 else 0
                    q += bool(b & 1)
                    ins = d[q] if b & 2 else 0
                    q += bool(b & 2)
                    vol = d[q] if b & 4 else 0
                    q += bool(b & 4)
                    eff = d[q] if b & 8 else 0
                    q += bool(b & 8)
                    prm = d[q] if b & 16 else 0
                    q += bool(b & 16)
                else:
                    note = b
                    ins, vol, eff, prm = d[q:q + 4]
                    q += 4
                n = -1
                if note == 97:
                    n = OFF
                elif 1 <= note <= 96:
                    n = note + 11
                vc = vv = -1
                if 0x10 <= vol <= 0x50:
                    vc, vv = "v", vol - 0x10
                elif 0x60 <= vol < 0x70:
                    vc, vv = "d", vol & 15
                elif 0x70 <= vol < 0x80:
                    vc, vv = "u", vol & 15
                elif 0x80 <= vol < 0x90:
                    vc, vv = "D", vol & 15
                elif 0x90 <= vol < 0xA0:
                    vc, vv = "U", vol & 15
                elif 0xB0 <= vol < 0xC0:
                    vc, vv = "h", vol & 15
                elif 0xC0 <= vol < 0xD0:
                    vc, vv = "p", (vol & 15) * 4
                elif 0xF0 <= vol:
                    vc, vv = "g", (vol & 15) * 16
                e = _mod_effect(eff, prm, "xm") if (eff or prm) else None
                rows[r][c] = (n, ins if ins else -1, vc, vv, e[0] if e else -1, e[1] if e else -1)
        o = end
        m.patterns.append(rows)
    for i in range(nins):
        ihs = struct.unpack("<I", d[o:o + 4])[0]
        name = _raw_text(d[o + 4:o + 26])
        ns = struct.unpack("<H", d[o + 27:o + 29])[0] if ihs >= 29 else 0
        inst = Instrument(name=name)
        base = len(m.samples)
        if ns:
            shs = struct.unpack("<I", d[o + 29:o + 33])[0]
            km = d[o + 33:o + 129]
            env = struct.unpack("<24H", d[o + 129:o + 177])
            nvp = d[o + 225]
            vsus, vls, vle, vtype = d[o + 227], d[o + 228], d[o + 229], d[o + 233]
            inst.fadeout = struct.unpack("<H", d[o + 239:o + 241])[0]
            if vtype & 1 and 0 < nvp <= 12:
                pts = [(env[2 * k], min(env[2 * k + 1], 64)) for k in range(nvp)]
                inst.env = dict(points=pts, sustain=(vsus, vsus) if vtype & 2 else None,
                                loop=(vls, vle) if vtype & 4 else None)
            inst.keymap = [(n, -1) for n in range(120)]
            for k in range(96):
                inst.keymap[k + 12] = (k + 12, base + km[k])
            o += ihs
            hdrs = []
            for s in range(ns):
                h = d[o:o + shs]
                o += shs
                ln, ls, ll = struct.unpack("<3I", h[0:12])
                vol, ft, typ, pan, rel = h[12], struct.unpack("<b", h[13:14])[0], h[14], h[15], struct.unpack("<b", h[16:17])[0]
                hdrs.append((ln, ls, ll, vol, ft, typ, rel, _raw_text(h[18:40]), h[17]))
            for ln, ls, ll, vol, ft, typ, rel, sname, res in hdrs:
                raw = d[o:o + ln]
                o += ln
                bits16 = bool(typ & 16)
                if res == 0xAD and not bits16:      # ModPlug ADPCM: not decoded, kept silent
                    a = np.zeros(ln * 2, np.float32)
                elif bits16:
                    a = np.cumsum(np.frombuffer(raw[:len(raw) // 2 * 2], dtype="<i2").astype(np.int64)).astype(np.int16)
                    a = a.astype(np.float32) / 32768.0
                    ls, ll = ls // 2, ll // 2
                else:
                    a = np.cumsum(np.frombuffer(raw, dtype=np.int8).astype(np.int64)).astype(np.int8)
                    a = a.astype(np.float32) / 128.0
                loop = (typ & 3) in (1, 2) and ll > 1
                m.samples.append(Sample(name=sname, length=len(a), loop=loop, pingpong=(typ & 3) == 2,
                                        loop_start=ls, loop_end=min(ls + ll, len(a)), volume=min(vol, 64), data=a,
                                        c5speed=8363.0 * 2 ** ((rel + ft / 128.0) / 12.0)))
        else:
            o += ihs
        m.instruments.append(inst)
    return m


# ---------------------------------------------------------------- IT

class _Bits:
    def __init__(self, b):
        self.b = b
        self.pos = 0       # bit position

    def read(self, n):
        v = 0
        for k in range(n):
            byte = self.pos >> 3
            if byte >= len(self.b):
                raise EOFError
            v |= ((self.b[byte] >> (self.pos & 7)) & 1) << k
            self.pos += 1
        return v


def _it_decompress(d, off, length, bits16, it215):
    """Impulse Tracker 2.14/2.15 sample compression (as OpenMPT's ITCompression.cpp, BSD-3-Clause, reads it)."""
    out = np.zeros(length, np.int64)
    defw, fetch, lowb, upb, mask, block = (17, 4, -8, 16, 0xFFFF, 0x4000) if bits16 else (9, 3, -4, 8, 0xFF, 0x8000)
    written = 0
    while written < length and off + 2 <= len(d):
        clen = struct.unpack("<H", d[off:off + 2])[0]
        bits = _Bits(d[off + 2:off + 2 + clen])
        off += 2 + clen
        n = min(length - written, block)
        width = defw
        m1 = m2 = 0
        try:
            while n > 0:
                if width > defw:
                    break
                v = bits.read(width)
                top = 1 << (width - 1)
                if width <= 6:
                    if v == top:
                        nw = bits.read(fetch) + 1
                        width = nw if nw < width else nw + 1
                        continue
                elif width < defw:
                    xv = (mask >> (defw - width)) + lowb
                    if xv < v <= xv + upb:
                        nw = v - xv
                        width = nw if nw < width else nw + 1
                        continue
                else:
                    if v & top:
                        width = (v + 1) & 0xFF
                        continue
                    top = 0
                if top and v & top:
                    v -= top << 1
                m1 += v
                m2 += m1
                out[written] = m2 if it215 else m1
                written += 1
                n -= 1
        except EOFError:
            pass
    if bits16:
        return ((out + 32768) % 65536 - 32768).astype(np.float32) / 32768.0, off
    return ((out + 128) % 256 - 128).astype(np.float32) / 128.0, off


def _it_env(b):
    flags, num, lb, le, sb, se = b[0], b[1], b[2], b[3], b[4], b[5]
    if not flags & 1 or num == 0:
        return None
    pts = []
    for k in range(min(num, 25)):
        y = b[6 + 3 * k]
        t = struct.unpack("<H", b[7 + 3 * k:9 + 3 * k])[0]
        pts.append((t, min(y, 64)))
    return dict(points=pts, loop=(lb, le) if flags & 2 else None, sustain=(sb, se) if flags & 4 else None)


def _read_it(d):
    m = Module()
    m.fmt = "it"
    m.title = _raw_text(d[4:30])
    hl_beat, hl_bar = d[0x1E], d[0x1F]
    ordnum, insnum, smpnum, patnum, cwt, cmwt, flags, special = struct.unpack("<8H", d[0x20:0x30])
    m.tracker = "Impulse Tracker-compatible (cwt %04x)" % cwt
    if cwt >> 12 == 5 or cwt == 0x0888:
        m.tracker = "OpenMPT/ModPlug (IT, cwt %04x)" % cwt
    if hl_beat and hl_bar:
        m.highlight = (hl_beat, hl_bar)
    m.speed = d[0x32] or 6
    m.tempo = d[0x33] if d[0x33] >= 32 else 125
    m.linear = bool(flags & 8)
    use_ins = bool(flags & 4)
    msglen, msgoff = struct.unpack("<HI", d[0x36:0x3C])
    if special & 1 and msglen:
        m.message = d[msgoff:msgoff + msglen].split(b"\x00")[0].decode("cp437", "replace").replace("\r", "\n")
    chpan = d[0x40:0x80]
    m.channel_off = {c for c in range(64) if chpan[c] & 128}
    o = 0xC0
    m.orders = list(d[o:o + ordnum])
    o += ordnum
    ins_off = struct.unpack("<%dI" % insnum, d[o:o + 4 * insnum])
    o += 4 * insnum
    smp_off = struct.unpack("<%dI" % smpnum, d[o:o + 4 * smpnum])
    o += 4 * smpnum
    pat_off = struct.unpack("<%dI" % patnum, d[o:o + 4 * patnum])
    for so in smp_off:
        h = d[so:so + 0x50]
        if len(h) < 0x50 or h[:4] != b"IMPS":
            m.samples.append(Sample())
            continue
        fl, vol = h[0x12], h[0x13]
        name = _raw_text(h[0x14:0x2E])
        cvt = h[0x2E]
        length, lb, le, c5, slb, sle, ptr = struct.unpack("<7I", h[0x30:0x4C])
        s = Sample(name=name, filename=_s(h[4:16]), volume=min(vol, 64), c5speed=float(c5 or 8363),
                   loop=bool(fl & 16) and le > lb, pingpong=bool(fl & 64), loop_start=lb, loop_end=le,
                   sus_loop=bool(fl & 32) and sle > slb)
        if s.sus_loop and not s.loop:
            s.loop, s.loop_start, s.loop_end = True, slb, sle
        if fl & 1 and length:
            bits16 = bool(fl & 2)
            if fl & 8:
                a, _ = _it_decompress(d, ptr, length, bits16, bool(cvt & 4))
            else:
                nb = length * (2 if bits16 else 1)
                raw = d[ptr:ptr + nb]
                if bits16:
                    raw = raw[:len(raw) // 2 * 2]
                    a = np.frombuffer(raw, dtype="<i2" if cvt & 1 else "<u2").astype(np.float32)
                    a = a / 32768.0 if cvt & 1 else (a - 32768) / 32768.0
                else:
                    a = np.frombuffer(raw, dtype=np.int8 if cvt & 1 else np.uint8).astype(np.float32)
                    a = a / 128.0 if cvt & 1 else (a - 128) / 128.0
                if cvt & 4 and not fl & 8:    # delta-stored PCM
                    a = np.cumsum(a)
            s.data = a.astype(np.float32)
            s.length = len(a)
            s.loop_end = min(s.loop_end, s.length)
            if s.loop and s.loop_end - s.loop_start < 2:
                s.loop = False
        m.samples.append(s)
    if use_ins:
        for io in ins_off:
            h = d[io:io + 0x230]
            if h[:4] != b"IMPI":
                m.instruments.append(Instrument())
                continue
            inst = Instrument(name=_raw_text(h[0x20:0x3A]), filename=_s(h[4:16]))
            km = h[0x40:0x130]
            inst.keymap = [(km[2 * k] if km[2 * k] < 120 else k, km[2 * k + 1] - 1) for k in range(120)]
            if cmwt >= 0x200:
                inst.nna = h[0x11]
                inst.fadeout = struct.unpack("<H", h[0x14:0x16])[0]
                inst.env = _it_env(h[0x130:0x130 + 82])
            else:
                inst.fadeout = struct.unpack("<H", h[0x18:0x1A])[0] * 2
                inst.nna = h[0x1A]
            m.instruments.append(inst)
    maxch = 0
    for po in pat_off:
        if po == 0:
            m.patterns.append([[EMPTY] * 64 for _ in range(64)])
            continue
        plen, nrows = struct.unpack("<HH", d[po:po + 4])
        rows = [[EMPTY] * 64 for _ in range(nrows)]
        q, end = po + 8, po + 8 + plen
        lastmask = [0] * 64
        last = [[-1, -1, -1, -1, -1] for _ in range(64)]   # note ins vol cmd prm
        r = 0
        while r < nrows and q < end:
            cv = d[q]
            q += 1
            if cv == 0:
                r += 1
                continue
            ch = (cv - 1) & 63
            if cv & 128:
                lastmask[ch] = d[q]
                q += 1
            mk = lastmask[ch]
            note = ins = vol = cmd = prm = -1
            L = last[ch]
            if mk & 1:
                note = L[0] = d[q]
                q += 1
            if mk & 2:
                ins = L[1] = d[q]
                q += 1
            if mk & 4:
                vol = L[2] = d[q]
                q += 1
            if mk & 8:
                cmd, prm = d[q], d[q + 1]
                L[3], L[4] = cmd, prm
                q += 2
            if mk & 16:
                note = L[0]
            if mk & 32:
                ins = L[1]
            if mk & 64:
                vol = L[2]
            if mk & 128:
                cmd, prm = L[3], L[4]
            n = -1
            if note == 255:
                n = OFF
            elif note == 254:
                n = CUT
            elif 0 <= note < 120:
                n = note
            elif 120 <= note < 254:
                n = FADE
            vc = vv = -1
            if 0 <= vol <= 64:
                vc, vv = "v", vol
            elif 65 <= vol <= 74:
                vc, vv = "U", vol - 65
            elif 75 <= vol <= 84:
                vc, vv = "D", vol - 75
            elif 85 <= vol <= 94:
                vc, vv = "u", vol - 85
            elif 95 <= vol <= 104:
                vc, vv = "d", vol - 95
            elif 105 <= vol <= 114:
                vc, vv = "e", (vol - 105) * 4
            elif 115 <= vol <= 124:
                vc, vv = "f", (vol - 115) * 4
            elif 128 <= vol <= 192:
                vc, vv = "p", vol - 128
            elif 193 <= vol <= 202:
                vc, vv = "g", [0, 1, 4, 8, 16, 32, 64, 96, 128, 255][vol - 193]
            elif 203 <= vol <= 212:
                vc, vv = "h", vol - 203
            c, p = _s3m_cmd(cmd, prm, fromit=True) if cmd > 0 else (-1, -1)
            rows[r][ch] = (n, ins if ins and ins > 0 else -1, vc, vv, c, p)
            if any(x != -1 for x in rows[r][ch]):
                maxch = max(maxch, ch + 1)
        m.patterns.append(rows)
    m.channels = max(1, maxch)
    m.patterns = [[row[:m.channels] for row in pat] for pat in m.patterns]
    return m


def texts(m):
    """The words the module carries, in file order: [(where, text)]."""
    out = [("title", m.title.strip())]
    if m.message.strip():
        out.append(("message", m.message.rstrip()))
    if m.instruments:
        out.append(("instrument names", "\n".join(i.name for i in m.instruments)))
    out.append(("sample names", "\n".join(s.name for s in m.samples)))
    fn = [x.filename for x in (m.instruments or []) + m.samples if x.filename.strip()]
    if fn:
        out.append(("file names", " ".join(fn)))
    return out


def cli(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Read tracker modules and print what each holds (format, tracker, "
                                             "channels, patterns, samples); --texts prints the words they carry.")
    ap.add_argument("modules", nargs="+", help="MOD, S3M, XM or IT files")
    ap.add_argument("--texts", action="store_true", help="also print the title, song message and instrument and "
                                                         "sample names, where composers write credits and greetings")
    a = ap.parse_args(argv)
    for p in a.modules:
        mm = read(p)
        print(p, mm.fmt, repr(mm.title), mm.tracker, "ch", mm.channels, "pats", len(mm.patterns), "orders", len(mm.orders),
              "smp", len(mm.samples), "ins", len(mm.instruments), "speed/tempo", mm.speed, mm.tempo, "hl", mm.highlight,
              "linear", mm.linear)
        if a.texts:
            for where, text in texts(mm):
                print("--", where)
                print(text)


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    cli()
