"""pc_containers.py: read the game archives PC game music sits in, as data only (nothing in them is run).

  wad(path)                  Doom-engine WAD (Doom, Heretic, Hexen): [(lump name, bytes)] in directory order
  arena_bsa(path)            The Elder Scrolls: Arena's GLOBAL.BSA: [(file name, bytes)]
  pe_resources(path, rtype)  a Windows executable's resources of one named type (Cave Story keeps its songs as "ORG"
                             resources in its .exe): [(name, bytes)]
  items(path, kind=None)     any of these; kind is "wad", "bsa" or "pe:TYPE", else found from the file (an IWAD or
                             PWAD header, an MZ header (read as pe:ORG), or the .bsa extension)
  entries(path, kind=None)   the same as {name: bytes}

Run as: python -I pc_containers.py <file> [--kind wad|bsa|pe:TYPE] [--match REGEX] [--extract NAME --out FILE]"""
import os, struct, sys, re, argparse


def wad(path):
    d = open(path, "rb").read()
    if d[:4] not in (b"IWAD", b"PWAD"):
        raise ValueError("not a WAD")
    n, off = struct.unpack_from("<ii", d, 4)
    out = []
    for i in range(n):
        pos, size, name = struct.unpack_from("<ii8s", d, off + 16 * i)
        out.append((name.rstrip(b"\0").decode("latin-1"), d[pos:pos + size]))
    return out


def arena_bsa(path):
    """A uint16 count, the files' data back to back, then a footer of 18-byte records: 12-byte name, uint16, uint32 size."""
    d = open(path, "rb").read()
    n = struct.unpack_from("<H", d, 0)[0]
    foot = len(d) - 18 * n
    out, pos = [], 2
    for i in range(n):
        name, _, size = struct.unpack_from("<12sHI", d, foot + 18 * i)
        out.append((name.split(b"\0")[0].decode("latin-1"), d[pos:pos + size]))
        pos += size
    if pos != foot:
        raise ValueError("BSA sizes don't add up (%d vs %d)" % (pos, foot))
    return out


def pe_resources(path, rtype):
    """Resources of a named type from a PE file's resource directory (type, then name, then language)."""
    d = open(path, "rb").read()
    pe = struct.unpack_from("<I", d, 0x3C)[0]
    if d[pe:pe + 4] != b"PE\0\0":
        raise ValueError("not a PE file")
    nsec, = struct.unpack_from("<H", d, pe + 6)
    optsz, = struct.unpack_from("<H", d, pe + 20)
    opt = pe + 24
    magic, = struct.unpack_from("<H", d, opt)
    ddir = opt + (96 if magic == 0x10B else 112)
    rsrc_rva, _ = struct.unpack_from("<II", d, ddir + 8 * 2)
    secs = []
    for i in range(nsec):
        s = opt + optsz + 40 * i
        vsize, va, rsize, raw = struct.unpack_from("<IIII", d, s + 8)
        secs.append((va, max(vsize, rsize), raw))

    def at(rva):
        for va, size, raw in secs:
            if va <= rva < va + size:
                return raw + rva - va
        raise ValueError("rva outside sections")

    base = at(rsrc_rva)

    def name_of(entry_name):
        if entry_name & 0x80000000:
            p = base + (entry_name & 0x7FFFFFFF)
            ln, = struct.unpack_from("<H", d, p)
            return d[p + 2:p + 2 + 2 * ln].decode("utf-16-le")
        return entry_name

    def entries(off):
        nn, ni = struct.unpack_from("<HH", d, base + off + 12)
        return [struct.unpack_from("<II", d, base + off + 16 + 8 * i) for i in range(nn + ni)]

    out = []
    for tname, toff in entries(0):
        if name_of(tname) != rtype or not toff & 0x80000000:
            continue
        for rname, roff in entries(toff & 0x7FFFFFFF):
            for _, loff in entries(roff & 0x7FFFFFFF)[:1]:
                drva, dsize = struct.unpack_from("<II", d, base + loff)
                p = at(drva)
                out.append((name_of(rname), d[p:p + dsize]))
    return out


def kind_of(path):
    """The container kind a file looks like, or None for a plain file."""
    with open(path, "rb") as fh:
        head = fh.read(4)
    if head in (b"IWAD", b"PWAD"):
        return "wad"
    if head[:2] == b"MZ":
        return "pe:ORG"
    if path.lower().endswith(".bsa"):
        return "bsa"
    return None


def items(path, kind=None):
    """[(name, bytes)] of a container, in its own order."""
    kind = kind or kind_of(path)
    if kind == "wad":
        return wad(path)
    if kind == "bsa":
        return arena_bsa(path)
    if kind and kind.startswith("pe:"):
        return pe_resources(path, kind[3:])
    raise ValueError("%s: not a container this reads (WAD, Arena BSA, PE resources)" % path)


def entries(path, kind=None):
    """{name: bytes} of a container. A later entry of the same name wins (as in a WAD's lookup order)."""
    return {str(name): data for name, data in items(path, kind)}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="List or extract the entries of a WAD, Arena's BSA, or an .exe's "
                                             "resources of one type.")
    ap.add_argument("file")
    ap.add_argument("--kind", help="wad, bsa or pe:TYPE (default: found from the file; an .exe is read as pe:ORG)")
    ap.add_argument("--match", help="list only names matching this regular expression")
    ap.add_argument("--extract", metavar="NAME", help="write this entry's bytes to --out")
    ap.add_argument("--out", help="where --extract writes")
    a = ap.parse_args()
    if a.extract:
        if not a.out:
            raise SystemExit("--extract needs --out")
        with open(a.out, "wb") as fh:
            fh.write(entries(a.file, a.kind)[a.extract])
        sys.exit(0)
    pat = re.compile(a.match, re.I) if a.match else None
    for name, data in items(a.file, a.kind):
        if pat is None or pat.search(str(name)):
            print(name, len(data), data[:4])
