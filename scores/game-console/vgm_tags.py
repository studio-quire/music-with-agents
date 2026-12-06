"""vgm_tags.py: the tags a game-music rip carries (title, game, artist, year, ripper, comment), read as data.
SPC: the ID666 text block (and the extended xid6 block when present). PSF family (psf, minipsf, 2sf, mini2sf, gsf,
snsf, ...): the [TAG] section after the program, which also names the library files a mini-rip needs (_lib, _lib2...).
Run as: python -I vgm_tags.py <file> [<file> ...]"""
import os, sys, struct, argparse

XID6 = {0x01: "title", 0x02: "game", 0x03: "artist", 0x04: "dumper", 0x07: "comment", 0x10: "ost_title",
        0x11: "ost_disc", 0x12: "ost_track", 0x13: "publisher", 0x14: "year"}


def _text(b):
    for enc in ("utf-8", "shift_jis", "latin-1"):
        try:
            return b.split(b"\0")[0].decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return ""


def spc_tags(buf):
    t = {}
    if len(buf) < 0x100 or not buf.startswith(b"SNES-SPC700"):
        return t
    if buf[0x23] == 26:                      # ID666 present
        t["title"] = _text(buf[0x2E:0x4E])
        t["game"] = _text(buf[0x4E:0x6E])
        t["dumper"] = _text(buf[0x6E:0x7E])
        t["comment"] = _text(buf[0x7E:0x9E])
        # text and binary layouts differ from here on; the artist sits at 0xB1 (text) or 0xB0 (binary)
        a = buf[0xB1:0xD1] if all(32 <= c < 127 or c == 0 for c in buf[0xA9:0xB1]) else buf[0xB0:0xD0]
        t["artist"] = _text(a)
    if len(buf) > 0x10208 and buf[0x10200:0x10204] == b"xid6":
        size = struct.unpack_from("<I", buf, 0x10204)[0]
        off, end = 0x10208, min(len(buf), 0x10208 + size)
        while off + 4 <= end:
            sid, typ, ln = buf[off], buf[off + 1], struct.unpack_from("<H", buf, off + 2)[0]
            off += 4
            if typ == 0:                      # value held in the header itself
                if sid in XID6:
                    t[XID6[sid]] = ln >> 8 if sid == 0x12 else ln
                continue
            data = buf[off:off + ln]
            off += (ln + 3) & ~3
            if sid in XID6 and typ == 1:
                t[XID6[sid]] = _text(data)
            elif sid in XID6:
                t[XID6[sid]] = struct.unpack_from("<I", data.ljust(4, b"\0"))[0]
    return {k: v for k, v in t.items() if v not in ("", None)}


def psf_tags(buf):
    i = buf.find(b"[TAG]")
    if i < 0:
        return {}
    t = {}
    for line in buf[i + 5:].split(b"\n"):
        if b"=" not in line:
            continue
        k, v = line.split(b"=", 1)
        k = k.strip().decode("latin-1").lower()
        v = _text(v.strip().rstrip(b"\r"))
        t[k] = (t[k] + "\n" + v) if k in t else v
    return t


def tags(path):
    buf = open(path, "rb").read()
    if buf.startswith(b"SNES-SPC700"):
        return spc_tags(buf)
    if buf[:3] == b"PSF":
        return psf_tags(buf)
    return {}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Print the tags of game-music rips (SPC ID666/xid6, PSF-family [TAG]).")
    ap.add_argument("files", nargs="+", help="rip files")
    for p in ap.parse_args().files:
        print(os.path.basename(p), tags(p))
