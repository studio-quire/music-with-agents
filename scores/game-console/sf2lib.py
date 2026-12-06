"""sf2lib.py: a small SoundFont 2 reader, enough to say which sample a MIDI note plays and how it is tuned.
read(path) -> {"presets": {(bank, program): [zone, ...]}, "samples": [sample, ...], "data": int16 array, ...}
where a preset zone is {"keys": (lo, hi), "vels": (lo, hi), "inst": index, "gens": {...}} and an instrument zone the
same with "sample". zone_for(sf, bank, program, key, vel) -> the instrument zone and sample a note plays, with the
tuning that applies (root key, coarse and fine tune, scale tuning, loop mode) gathered from preset and instrument."""
import struct
import numpy as np

KEY_RANGE, VEL_RANGE, INSTRUMENT, COARSE, FINE, SAMPLE_ID, SAMPLE_MODES, SCALE_TUNING, ROOT_KEY = 43, 44, 41, 51, 52, 53, 54, 56, 58


def _chunks(buf, off, end):
    while off + 8 <= end:
        cid = buf[off:off + 4].decode("latin-1")
        size = struct.unpack_from("<I", buf, off + 4)[0]
        yield cid, off + 8, size
        off += 8 + size + (size & 1)


def read(path):
    buf = open(path, "rb").read()
    if buf[:4] != b"RIFF" or buf[8:12] != b"sfbk":
        raise ValueError("not a SoundFont: %s" % path)
    parts = {}
    smpl = None
    for cid, off, size in _chunks(buf, 12, len(buf)):
        if cid != "LIST":
            continue
        kind = buf[off:off + 4].decode("latin-1")
        for sid, soff, ssize in _chunks(buf, off + 4, off + size):
            if kind == "sdta" and sid == "smpl":
                smpl = np.frombuffer(buf, dtype="<i2", count=ssize // 2, offset=soff)
            elif kind == "pdta":
                parts[sid] = (soff, ssize)

    def recs(name, fmt):
        off, size = parts[name]
        n = struct.calcsize(fmt)
        return [struct.unpack_from(fmt, buf, off + i * n) for i in range(size // n)]

    phdr = recs("phdr", "<20sHHHIII")
    pbag = recs("pbag", "<HH")
    pgen = recs("pgen", "<HH")
    inst = recs("inst", "<20sH")
    ibag = recs("ibag", "<HH")
    igen = recs("igen", "<HH")
    shdr = recs("shdr", "<20sIIIIIBbHH")

    def gens(lst, a, b):
        g = {}
        for oper, amt in lst[a:b]:
            if oper in (KEY_RANGE, VEL_RANGE):
                g[oper] = (amt & 0xFF, amt >> 8)
            elif oper in (INSTRUMENT, SAMPLE_ID, SAMPLE_MODES, ROOT_KEY, SCALE_TUNING):
                g[oper] = amt
            else:
                g[oper] = amt - 65536 if amt >= 32768 else amt
        return g

    def zones(bags, glist, a, b, link):
        out, glob = [], {}
        for i in range(a, b):
            g = gens(glist, bags[i][0], bags[i + 1][0])
            if link not in g:
                if i == a:
                    glob = g          # a global zone: defaults for the others
                continue
            z = dict(glob)
            z.update(g)
            out.append(z)
        return out

    insts = []
    for i in range(len(inst) - 1):
        insts.append(dict(name=inst[i][0].split(b"\0")[0].decode("latin-1"),
                          zones=zones(ibag, igen, inst[i][1], inst[i + 1][1], SAMPLE_ID)))
    presets = {}
    names = {}
    for i in range(len(phdr) - 1):
        nm, prog, bank, bag = phdr[i][:4]
        presets[(bank, prog)] = zones(pbag, pgen, bag, phdr[i + 1][3], INSTRUMENT)
        names[(bank, prog)] = nm.split(b"\0")[0].decode("latin-1")
    samples = []
    for s in shdr[:-1]:
        samples.append(dict(name=s[0].split(b"\0")[0].decode("latin-1"), start=s[1], end=s[2], loop=(s[3], s[4]),
                            rate=s[5], root=s[6], correction=s[7], type=s[9]))
    return dict(presets=presets, preset_names=names, insts=insts, samples=samples, data=smpl)


def _in(r, x):
    return r is None or r[0] <= x <= r[1]


def zone_for(sf, bank, program, key, vel=100):
    """-> dict(sample index, root, tune in semitones, scale (cents per key), looped) for one note, or None."""
    pz = sf["presets"].get((bank, program))
    if pz is None:
        return None
    for z in pz:
        if not (_in(z.get(KEY_RANGE), key) and _in(z.get(VEL_RANGE), vel)):
            continue
        for iz in sf["insts"][z[INSTRUMENT]]["zones"]:
            if not (_in(iz.get(KEY_RANGE), key) and _in(iz.get(VEL_RANGE), vel)):
                continue
            s = sf["samples"][iz[SAMPLE_ID]]
            root = iz.get(ROOT_KEY, s["root"])
            if root == 255 or root > 127:
                root = s["root"]
            tune = (z.get(COARSE, 0) + iz.get(COARSE, 0) + (z.get(FINE, 0) + iz.get(FINE, 0) + s["correction"]) / 100.0)
            return dict(sample=iz[SAMPLE_ID], inst=z[INSTRUMENT], root=root, tune=tune,
                        scale=iz.get(SCALE_TUNING, 100), looped=iz.get(SAMPLE_MODES, 0) in (1, 3))
    return None


def sample_audio(sf, idx, seconds=0.6, looped=True):
    """The sample as it plays held: its attack, then the loop repeated, as float32 at its own rate."""
    s = sf["samples"][idx]
    d = sf["data"][s["start"]:s["end"]].astype(np.float32) / 32768.0
    ls, le = s["loop"][0] - s["start"], s["loop"][1] - s["start"]
    want = int(seconds * s["rate"])
    if looped and 0 <= ls < le <= len(d) and le - ls >= 2:
        loop = d[ls:le]
        reps = max(0, (want - le) // len(loop) + 1)
        d = np.concatenate([d[:le]] + [loop] * reps)
    return d, s["rate"]
