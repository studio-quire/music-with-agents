"""A tolerant Standard MIDI File reader (mido refuses some real files: one game soundtrack's MIDIs carry an empty
key-signature event). Reads only; nothing is executed from the file.

read(path) -> dict(tpb, fmt, tracks=[{name, channels}], notes=[(on, off, track, ch, pitch, vel)], tempos=[(tick, bpm)],
                   timesigs=[(tick, num, den)], keysigs=[(tick, sf, minor)], programs={(track, ch): [(tick, prog, msb, lsb)]},
                   drum_channels=set(ch), texts=[(tick, kind, text)], end=last tick)
"""

GS_RHYTHM_BLOCK = {0: 9, **{i: i - 1 for i in range(1, 10)}, **{i: i for i in range(10, 16)}}


def _text(b):
    """Meta text: UTF-8 if it is, Shift-JIS (Japanese sequencers) when it has bytes Latin-1 leaves as control
    codes, else Latin-1 (what mido and most Western tools write)."""
    b = b.replace(b"\x00", b"")
    try:
        return b.decode("utf-8")
    except UnicodeDecodeError:
        pass
    if any(0x80 <= c <= 0x9F for c in b):
        try:
            return b.decode("cp932")
        except UnicodeDecodeError:
            pass
    return b.decode("latin-1")


def _vlq(d, i):
    v = 0
    for _ in range(4):
        if i >= len(d):
            return v, i
        c = d[i]
        i += 1
        v = (v << 7) | (c & 0x7F)
        if not c & 0x80:
            break
    return v, i


def read(path):
    data = open(path, "rb").read()
    if data[:4] == b"RIFF":                      # RMID wrapper
        k = data.find(b"MThd")
        data = data[k:]
    if data[:4] != b"MThd":
        raise ValueError("not a MIDI file")
    hl = int.from_bytes(data[4:8], "big")
    fmt, ntr, div = int.from_bytes(data[8:10], "big"), int.from_bytes(data[10:12], "big"), int.from_bytes(data[12:14], "big")
    if div & 0x8000:
        raise ValueError("SMPTE time division not supported")
    out = dict(tpb=div, fmt=fmt, tracks=[], notes=[], tempos=[], timesigs=[], keysigs=[], programs={},
               drum_channels={9}, drum_off=set(), texts=[], end=0)
    i = 8 + hl
    ti = 0
    while i + 8 <= len(data):
        cid, ln = data[i:i + 4], int.from_bytes(data[i + 4:i + 8], "big")
        body = data[i + 8:i + 8 + ln]
        i += 8 + ln
        if cid != b"MTrk":
            continue
        _track(body, ti, out)
        ti += 1
    out["notes"].sort()
    out["tempos"].sort()
    out["timesigs"].sort()
    out["keysigs"].sort()
    out["drum_channels"] -= out.pop("drum_off")
    return out


def _track(d, ti, out):
    t, i, run = 0, 0, None
    name, chans = "", set()
    open_ = {}
    bank = {}
    while i < len(d):
        dt, i = _vlq(d, i)
        t += dt
        if i >= len(d):
            break
        st = d[i]
        if st == 0xFF:
            if i + 1 >= len(d):
                break
            typ = d[i + 1]
            ln, j = _vlq(d, i + 2)
            payload = d[j:j + ln]
            i = j + ln
            if typ == 0x2F:
                break
            if typ == 0x51 and len(payload) == 3:
                us = int.from_bytes(payload, "big")
                if us:
                    out["tempos"].append((t, 60e6 / us))
            elif typ == 0x58 and len(payload) >= 2:
                out["timesigs"].append((t, payload[0], 2 ** payload[1]))
            elif typ == 0x59 and len(payload) == 2:
                sf = payload[0] - 256 if payload[0] > 127 else payload[0]
                out["keysigs"].append((t, sf, payload[1]))
            elif typ == 0x03:
                if not name:
                    name = _text(payload)
            elif typ in (0x01, 0x02, 0x04, 0x05, 0x06):
                out["texts"].append((t, {1: "text", 2: "copyright", 4: "instrument", 5: "lyric", 6: "marker"}[typ], _text(payload)))
            continue
        if st in (0xF0, 0xF7):
            ln, j = _vlq(d, i + 1)
            sx = d[j:j + ln]
            i = j + ln
            # Roland GS "use for rhythm part": F0 41 dev 42 12 40 1x 15 vv sum F7
            if len(sx) >= 8 and sx[0] == 0x41 and sx[2] == 0x42 and sx[3] == 0x12 and sx[4] == 0x40 and (sx[5] & 0xF0) == 0x10 and sx[6] == 0x15:
                ch = GS_RHYTHM_BLOCK.get(sx[5] & 0x0F)
                if ch is not None:
                    if sx[7]:
                        out["drum_channels"].add(ch)
                    else:
                        out["drum_off"].add(ch)
            continue
        if st & 0x80:
            run = st
            i += 1
        elif run is None:
            i += 1
            continue
        kind, ch = run & 0xF0, run & 0x0F
        n = 1 if kind in (0xC0, 0xD0) else 2
        a = d[i:i + n]
        i += n
        if len(a) < n:
            break
        if kind == 0x90 and a[1] > 0:
            open_.setdefault((ch, a[0]), []).append((t, a[1]))
            chans.add(ch)
        elif kind == 0x80 or (kind == 0x90 and a[1] == 0):
            q = open_.get((ch, a[0]))
            if q:
                on, vel = q.pop(0)
                out["notes"].append((on, t, ti, ch, a[0], vel))
        elif kind == 0xB0 and a[0] in (0, 32):
            bank[(ch, a[0])] = a[1]
        elif kind == 0xC0:
            out["programs"].setdefault((ti, ch), []).append((t, a[0], bank.get((ch, 0), 0), bank.get((ch, 32), 0)))
            if bank.get((ch, 0)) in (120, 127):     # GM2 / XG rhythm bank
                out["drum_channels"].add(ch)
    for (ch, p), q in open_.items():
        for on, vel in q:
            out["notes"].append((on, max(t, on + 1), ti, ch, p, vel))
    out["end"] = max(out["end"], t)
    out["tracks"].append(dict(name=name.strip(), channels=sorted(chans)))
