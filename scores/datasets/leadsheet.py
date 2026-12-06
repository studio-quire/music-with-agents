"""leadsheet.py: shared pieces for sources that come as notes on beats plus chord symbols rather than as a MIDI file
(the Weimar Jazz Database's solos, crowd lead sheets of melody and chords, the RS 200's expert transcriptions). Used
by jazz_wjazzd.py and rock_rs200.py; a library, no command line.

write_midi(path, tracks, chords, markers, bpm, meter)   a plain MIDI file: tracks {name: [(beat, length, pitch, vel)]},
                                                          chords [(beat, symbol)] as text events ("chord Cm7") and
                                                          markers [(beat, text)] as marker events
chord_rows(out_dir, chords)                               after midi_score.py has written out_dir/score.txt, puts a
                                                          "chords:" row in each bar (positions in sixteenths, as the
                                                          notes), adding a bar where only the chord changes
(Claude Opus 5.5, 2026-11-20.)"""
import os, json, bisect, re

TPB = 480


def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def _track(events):
    """events [(tick, bytes)] -> MTrk chunk."""
    events.sort(key=lambda e: (e[0], e[2] if len(e) > 2 else 0))
    body, t = b"", 0
    for e in events:
        body += _vlq(e[0] - t) + e[1]
        t = e[0]
    body += _vlq(0) + b"\xff\x2f\x00"
    return b"MTrk" + len(body).to_bytes(4, "big") + body


def _meta(typ, data):
    return b"\xff" + bytes([typ]) + _vlq(len(data)) + data


def write_midi(path, tracks, chords=(), markers=(), bpm=120.0, meter=(4, 4), tempos=None, meters=None, programs=None):
    """tempos [(beat, bpm)] and meters [(beat, num, den)] override the single values; programs {name: GM program}."""
    head = [(0, _meta(0x03, b"conductor"))]
    for b, v in (tempos or [(0, bpm)]):
        head.append((int(round(b * TPB)), _meta(0x51, int(round(60e6 / v)).to_bytes(3, "big"))))
    for b, n, d in (meters or [(0, meter[0], meter[1])]):
        head.append((int(round(b * TPB)), _meta(0x58, bytes([n, {1: 0, 2: 1, 4: 2, 8: 3, 16: 4}[d], 24, 8]))))
    for b, s in chords:
        head.append((int(round(b * TPB)), _meta(0x01, ("chord " + s).encode("utf-8"))))   # text, so markers stay form labels
    for b, s in markers:
        head.append((int(round(b * TPB)), _meta(0x06, s.encode("utf-8"))))
    chunks = [_track(head)]
    for i, (name, notes) in enumerate(tracks.items()):
        ch = i if i < 9 else i + 1
        ev = [(0, _meta(0x03, name.encode("utf-8")))]
        ev.append((0, bytes([0xC0 | ch, (programs or {}).get(name, 0)])))
        for b, L, p, v in notes:
            on = int(round(b * TPB))
            off = max(on + 1, int(round((b + L) * TPB)))
            ev.append((on, bytes([0x90 | ch, p, v]), 1))
            ev.append((off, bytes([0x80 | ch, p, 0]), 0))
        chunks.append(_track(ev))
    hdr = b"MThd" + (6).to_bytes(4, "big") + (1).to_bytes(2, "big") + len(chunks).to_bytes(2, "big") + TPB.to_bytes(2, "big")
    with open(path, "wb") as fh:
        fh.write(hdr + b"".join(chunks))


def _fmt(x):
    return ("%.2f" % x).rstrip("0").rstrip(".")


def chord_rows(out_dir, chords, label="chords"):
    """chords [(beat, symbol)] in the MIDI's own beats (before midi_score's shift). Rewrites score.txt."""
    doc = json.load(open(os.path.join(out_dir, "notes.json"), encoding="utf-8"))
    tpb, shift = doc["tpb"], doc.get("shift") or 0
    # beats are the MIDI file's own: its ticks per beat from the file itself (midi_score doubles tpb when it reads a
    # file at half tempo, and its bars and shift stay in the file's ticks)
    with open(os.path.join(out_dir, "song.mid"), "rb") as fh:
        hdr = fh.read(14)
    file_tpb = int.from_bytes(hdr[12:14], "big") if hdr[:4] == b"MThd" else tpb
    scale = file_tpb / TPB
    bars = doc["bars"]
    starts = [b[0] for b in bars]
    first_no = 0 if (doc.get("meta") or {}).get("pickup") else 1
    rows = {}
    ticks = []
    for b, s in chords:
        t = b * TPB * scale + shift
        ticks.append((t, s.replace(" ", "")))
        bi = max(0, bisect.bisect_right(starts, t) - 1)
        pos = round((t - starts[bi]) / (tpb / 4.0) * 2) / 2     # to the half sixteenth: a chord marks a beat, not a tick
        rows.setdefault(bi + first_no, []).append("%s %s" % (_fmt(pos), s.replace(" ", "")))
    tt = [t for t, s in ticks]

    def held(n):
        """The chord still sounding at the start of bar n, in brackets, when no change falls on its first beat."""
        bi = n - first_no
        if bi < 0 or bi >= len(starts):
            return None
        k = bisect.bisect_right(tt, starts[bi] + 1e-6) - 1
        if k < 0 or abs(tt[k] - starts[bi]) < 1e-6:
            return None
        return "(%s)" % ticks[k][1]
    lines = open(os.path.join(out_dir, "score.txt"), encoding="utf-8").read().splitlines()
    head, blocks, order, cur = [], {}, [], None
    for ln in lines:
        m = re.match(r"^\[(-?\d+)\]", ln)
        if m:
            cur = int(m.group(1))
            blocks[cur] = [ln]
            order.append(cur)
        elif cur is None:
            head.append(ln)
        else:
            blocks[cur].append(ln)
    for n in rows:
        if n not in blocks:
            blocks[n] = ["[%d]" % n]
    lo = min(order) if order else min(rows)
    hi = max(order) if order else max(rows)
    out = head[:]
    if not any(h.startswith("# %s:" % label) for h in head):
        out.append("# %s: a row per bar of chord symbols at their positions (in sixteenths), as the source gives them; "
                   "(X) at the start is the chord carried over from an earlier bar" % label)
    for n in sorted(blocks):
        if n < lo or n > hi:
            if n not in rows:
                continue
        blk = blocks[n]
        row = ([held(n)] if held(n) else []) + rows.get(n, [])
        if row and not any(ln.startswith(label + ":") for ln in blk):
            blk = [blk[0], "%s: %s" % (label, " ".join(row))] + blk[1:]
        out.extend(blk)
    with open(os.path.join(out_dir, "score.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(out) + "\n")
