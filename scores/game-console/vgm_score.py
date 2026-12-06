"""vgm_score.py: a text score from a console game's own sequence data (an SPC, PSF/minipsf or 2SF/mini2sf rip, or
anything else VGMTrans reads).

1. VGMTrans's command shell converts the rip into MIDI plus a SoundFont of the game's instruments (the sound driver's
   own sequence: every note, rhythm and tempo as the game plays it).
2. Every note is moved to the pitch its sample actually sounds. VGMTrans keeps the game's note numbers, and samples
   are often recorded an octave or two from where those say. For an SPC, each sample's offset is measured on the
   emulated sound chip (vgm_calibrate.py, through vgm_render); otherwise, or where the chip reading isn't sure, it
   comes from the sample's own pitch, applied in whole octaves only (vgm_tuning.py); a sample read nowhere near a whole
   number of octaves is left as written and called "octave unsure".
3. Notes on unpitched samples played on fewer than eight keys become a drum line (kick, snare, tom, hat or cymbal
   guessed from the sample's brightness and length). Tracks are named v1, v2, ... in the driver's channel order.
4. The data has no bar lines, so a meter and first downbeat are estimated from the notes (vgm_meter.py), unless given.
5. midi_score.py (../midi) writes the score.

Writes into <out dir>: score.txt, notes.json, song.mid (the pitched MIDI the score is read from), and what it rests on:
vgmtrans.mid and vgmtrans.sf2 (VGMTrans's own output) and audit.json (each sample's decision and the chip reading).
--rescore redoes steps 2-5 from those files without VGMTrans or the emulator (the chip reading is reused).

Needs VGMTrans's shell (--vgmtrans or $VGMTRANS_SHELL) and, for SPC rips, the compiled vgm_render (--render or
$VGM_RENDER; --no-chip skips the chip check). Run as: python -I vgm_score.py <rip> <out dir> [options]"""
import os, sys, json, glob, shutil, struct, subprocess, tempfile, collections, re, zlib, argparse
import numpy as np
import mido
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "midi"))
import sf2lib, vgm_tuning, vgm_tags, vgm_meter, vgm_calibrate, midi_score

UNPITCHED = 0.35          # aperiodicity above which a sample is treated as a drum sound
MELODIC_KEYS = 8          # ... unless it is played on this many different keys
DRUM_NOTE = {"kick": 36, "snare": 38, "tom": 45, "hat": 42, "cymbal": 49}
KIND = "the game's own sequence data, via VGMTrans"
SYSTEMS = {".spc": ("Super Famicom / SNES", "game-snes"), ".psf": ("PlayStation", "game-ps1"),
           ".minipsf": ("PlayStation", "game-ps1"), ".2sf": ("Nintendo DS", "game-ds"),
           ".mini2sf": ("Nintendo DS", "game-ds")}


def shell_path(given=None):
    """VGMTrans's command shell: given, else $VGMTRANS_SHELL; a clear error when neither is there."""
    p = given or os.environ.get("VGMTRANS_SHELL")
    if not p:
        raise SystemExit("VGMTrans's shell isn't given: build vgmtrans-shell (README.md, Building the tools) and pass "
                         "--vgmtrans <path> or set VGMTRANS_SHELL")
    if not os.path.isfile(p):
        raise SystemExit("VGMTrans's shell not found at %s" % p)
    return p


def shell(exe, rip, cmds, cwd):
    env = dict(os.environ, PAGER="cat")
    # bytes, not text: text mode on Windows would send \r\n, and the shell would read "list\r" as an unknown verb
    r = subprocess.run([exe, rip], input=(cmds + "exit\n").encode("utf-8"), capture_output=True, env=env,
                       timeout=300, cwd=cwd)
    return re.sub(r"\x1b\[[0-9;]*m", "", r.stdout.decode("utf-8", "replace"))


def mini2sf_sequence(path):
    """The sequence a mini2sf plays: its program is a 2-byte patch, the song's number in the game's sound archive."""
    b = open(path, "rb").read()
    rsv, prg = struct.unpack_from("<II", b, 4)
    p = zlib.decompress(b[16 + rsv:16 + rsv + prg])
    size = struct.unpack_from("<I", p, 4)[0]
    if size != 2:
        raise RuntimeError("%s: not a one-number patch (%d bytes)" % (path, size))
    return struct.unpack_from("<H", p, 8)[0]


def sdat_sequence_names(rip):
    """{sequence number: name} from the SYMB block of every DS sound archive (SDAT) in the rip's library ROM image, so
    a mini2sf's number can be matched to VGMTrans's collections, which skip numbers it couldn't load. The names are
    the developers' own labels (DUNGEON_1, TOWN_NIGHT, ...)."""
    names = {}
    for k, lib in sorted(vgm_tags.psf_tags(open(rip, "rb").read()).items()):
        if not k.startswith("_lib"):
            continue
        b = open(os.path.join(os.path.dirname(rip), lib), "rb").read()
        rsv, prg = struct.unpack_from("<II", b, 4)
        rom = zlib.decompress(b[16 + rsv:16 + rsv + prg])[8:]
        at = rom.find(b"SDAT")
        while at >= 0:
            try:
                symb = at + struct.unpack_from("<I", rom, at + 0x10)[0]
                if rom[symb:symb + 4] == b"SYMB":
                    rec = symb + struct.unpack_from("<I", rom, symb + 8)[0]
                    n = struct.unpack_from("<I", rom, rec)[0]
                    for i in range(min(n, 4096)):
                        off = struct.unpack_from("<I", rom, rec + 4 + 4 * i)[0]
                        if off:
                            names.setdefault(i, rom[symb + off:rom.index(b"\0", symb + off)].decode("latin-1"))
            except (struct.error, ValueError):
                pass
            at = rom.find(b"SDAT", at + 4)
    return names


def stage(rip, tmp):
    """Copy the rip and any library it names into a plain-ASCII folder (VGMTrans and vgm_render built with MinGW can't
    open paths with other characters). -> the copy's path."""
    src = os.path.join(tmp, "src")
    os.makedirs(src)
    local = os.path.join(src, "rip" + os.path.splitext(rip)[1].lower())
    shutil.copyfile(rip, local)
    head = open(rip, "rb").read()
    if head[:3] == b"PSF":
        for k, v in vgm_tags.psf_tags(head).items():
            if k.startswith("_lib"):
                shutil.copyfile(os.path.join(os.path.dirname(rip), v), os.path.join(src, v))
    return local


def convert(rip, outdir, coll=None, exe=None):
    """VGMTrans: rip -> (mid, sf2 or None, driver, collection name), exported into outdir.
    coll: an index, or the name of the sequence to take (a DS sound archive holds every song of the game). Default: the
    first collection, or for a mini2sf the sequence its patch names."""
    exe = shell_path(exe)
    local = stage(rip, outdir)
    out = shell(exe, local, "vgmfile list\ncollection list\n", outdir)
    drivers = sorted(set(re.findall(r"\(([A-Za-z0-9]+)\)\s*$", out, re.M)))
    colls = [(int(i), n) for i, n in re.findall(r"^\[#(\d+)\] ([^\[\]]+?)\s*$", out, re.M)]
    if coll is None:
        coll = 0
        if rip.lower().endswith(".mini2sf"):
            num = mini2sf_sequence(local)
            coll = sdat_sequence_names(local).get(num, num)
    if isinstance(coll, str):
        hit = [i for i, n in colls if n == coll] or [i for i, n in colls if coll.lower() in n.lower()]
        if not hit:
            raise RuntimeError("no collection named %s in %s (have: %s)" % (coll, rip, ", ".join(n for i, n in colls)))
        idx, name = hit[0], dict(colls)[hit[0]]
    else:
        idx, name = coll, dict(colls).get(coll, "")
    exp = os.path.join(outdir, "export")
    out2 = shell(exe, local, "collection export %d %s\n" % (idx, exp), outdir)
    mids = glob.glob(os.path.join(exp, "*.mid"))
    sf2s = glob.glob(os.path.join(exp, "*.sf2"))
    if not mids:
        raise RuntimeError("VGMTrans made no MIDI from %s:\n%s" % (rip, (out + out2)[-800:]))
    drivers = [d for d in drivers if not d.startswith("0x")]
    drivers = [d for d in drivers if not d.endswith("SampColl") and d not in ("NDS", "PS1")] or drivers
    return mids[0], (sf2s[0] if sf2s else None), ",".join(drivers), name


def drum_kind(sf, idx):
    """A guess at what kind of drum an unpitched sample is, from its spectrum and length."""
    a, sr = sf2lib.sample_audio(sf, idx, seconds=0.5, looped=False)
    s = sf["samples"][idx]
    seg = a[:int(0.08 * sr)]
    if len(seg) < 32:
        return "snare"
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    freqs = np.fft.rfftfreq(len(seg), 1.0 / sr)
    cent = float(np.sum(spec * freqs) / max(1e-9, np.sum(spec)))
    dur = (s["end"] - s["start"]) / sr
    if cent < 500:
        return "kick"
    if cent < 1500:
        return "tom" if dur < 0.6 else "snare"
    if cent < 4500:
        return "snare" if dur < 0.6 else "cymbal"
    return "hat" if dur < 0.5 else "cymbal"


def envelope_kind(sf, z):
    """'sustained' or 'decaying' from the instrument zone's volume envelope (sustain level of 96 dB+ = dies away)."""
    for iz in sf["insts"][z["inst"]]["zones"]:
        if iz.get(sf2lib.SAMPLE_ID) == z["sample"]:
            return "decaying" if iz.get(37, 0) >= 900 else "sustained"
    return "sustained"


def note_samples(mf, sf):
    """Yield (track index, message, sample zone or None) for every sounding note_on, tracking bank and program."""
    for ti, tr in enumerate(mf.tracks):
        bank = collections.defaultdict(lambda: [0, 0])
        prog = collections.defaultdict(int)
        for m in tr:
            if m.type == "control_change" and m.control in (0, 32):
                bank[m.channel][0 if m.control == 0 else 1] = m.value
            elif m.type == "program_change":
                prog[m.channel] = m.program
            elif m.type == "note_on" and m.velocity > 0:
                z = None
                if sf:
                    b = bank[m.channel]
                    for bk in (b[0] * 128 + b[1], b[0], b[1]):
                        z = sf2lib.zone_for(sf, bk, prog[m.channel], m.note, m.velocity)
                        if z:
                            break
                yield ti, m, z


def decide(mid_in, sf2, cal=None):
    """Per sample: ("pitch", offset, how, estimate) or ("drum", kind, how, estimate). how: "emulated" (calibrated on
    the sound chip), "estimated" (the sample's own pitch measured, applied in whole octaves only), "unsure" (no
    reading in whole octaves; left as written). The estimate is kept beside each decision to compare the methods."""
    sf = sf2lib.read(sf2) if sf2 else None
    mf = mido.MidiFile(mid_in, clip=True)
    zones = {}
    keys = collections.defaultdict(set)
    for ti, m, z in note_samples(mf, sf):
        if z:
            zones.setdefault(z["sample"], z)
            keys[z["sample"]].add(m.note)
    dec = {}
    for s, z in zones.items():
        p, ap = vgm_tuning.sample_pitch(sf, s, z["looped"])
        unpitched = ap > UNPITCHED or p is None or z["scale"] == 0
        est = None if unpitched else round(p - z["root"] + z["tune"], 2)
        c = (cal or {}).get("samples", {}).get(str(s))
        melodic = len(keys[s]) >= MELODIC_KEYS   # a drum is struck on a key or two; a part on many keys is a tune
        if cal and s in cal.get("drums", []) and not (c and c["share"] >= 0.3) and not melodic:
            dec[s] = ("drum", drum_kind(sf, s), "emulated", est)
        elif c and c["share"] >= 0.4 and c["frames"] >= 30:
            dec[s] = ("pitch", c["offset"], "emulated", est)
        elif unpitched and not melodic:
            dec[s] = ("drum", drum_kind(sf, s), "estimated", est)
        elif unpitched:
            dec[s] = ("pitch", 0, "unsure", est)
        elif abs(est - 12 * round(est / 12)) < 0.6:
            dec[s] = ("pitch", int(12 * round(est / 12)), "estimated", est)
        else:
            dec[s] = ("pitch", 0, "unsure", est)
    return dec, sf


def rewrite(mid_in, sf, dec, mid_out):
    """Move each note to its sample's sounding pitch; drum samples' notes to a drum track. -> summary per track."""
    mf = mido.MidiFile(mid_in, clip=True)
    per_track = collections.defaultdict(lambda: dict(offsets=collections.Counter(), drums=collections.Counter(),
                                                     env=collections.Counter(), how=collections.Counter(), notes=0))
    drum_events = []
    new_tracks = []
    used = [ti for ti, tr in enumerate(mf.tracks) if any(m.type == "note_on" for m in tr)]
    vname = {ti: "v%d" % (i + 1) for i, ti in enumerate(used)}
    zone_of = {}
    for ti, m, z in note_samples(mf, sf):
        zone_of[id(m)] = z
    for ti, tr in enumerate(mf.tracks):
        active = {}
        t = 0
        out = []
        for m in tr:
            t += m.time
            if m.type == "track_name":
                continue
            if m.type == "note_on" and m.velocity > 0:
                z = zone_of.get(id(m))
                st = per_track[ti]
                st["notes"] += 1
                d = dec.get(z["sample"]) if z else None
                if d is None:
                    st["how"]["no sample"] += 1
                    active[(m.channel, m.note)] = (m.note, False)
                    out.append((t, m))
                    continue
                st["how"][d[2]] += 1
                if d[0] == "drum":
                    st["drums"][d[1]] += 1
                    active[(m.channel, m.note)] = (DRUM_NOTE[d[1]], True)
                    drum_events.append((t, mido.Message("note_on", channel=9, note=DRUM_NOTE[d[1]], velocity=m.velocity)))
                    continue
                st["offsets"][d[1]] += 1
                st["env"][envelope_kind(sf, z)] += 1
                new = min(127, max(0, m.note + d[1]))
                active[(m.channel, m.note)] = (new, False)
                out.append((t, m.copy(note=new)))
                continue
            if m.type in ("note_off", "note_on") and (m.channel, m.note) in active:
                new, drum = active.pop((m.channel, m.note))
                if drum:
                    drum_events.append((t, mido.Message("note_off", channel=9, note=new, velocity=0)))
                else:
                    out.append((t, m.copy(note=new)))
                continue
            out.append((t, m))
        if ti in vname:
            out.insert(0, (0, mido.MetaMessage("track_name", name=vname[ti])))
        new_tracks.append(out)
    if drum_events:
        drum_events.sort(key=lambda e: (e[0], e[1].type == "note_on"))
        new_tracks.append([(0, mido.MetaMessage("track_name", name="drums"))] + drum_events)
    res = mido.MidiFile(ticks_per_beat=mf.ticks_per_beat, type=1)
    for evs in new_tracks:
        trk = mido.MidiTrack()
        last = 0
        for t, m in sorted(evs, key=lambda e: e[0]):
            trk.append(m.copy(time=t - last))
            last = t
        res.tracks.append(trk)
    res.save(mid_out)
    summary = {}
    for ti, st in per_track.items():
        if ti in vname:
            summary[vname[ti]] = dict(notes=st["notes"], offsets=dict(st["offsets"]), drums=dict(st["drums"]),
                                      envelope=st["env"].most_common(1)[0][0] if st["env"] else None, how=dict(st["how"]))
    return summary


def describe(summary, driver, system):
    """The header line saying what the score rests on."""
    moved, drums, kinds, odd = [], [], [], []
    for v, s in summary.items():
        offs = s["offsets"]
        if offs:
            main = max(offs, key=offs.get)
            if main:
                moved.append("%s %+d" % (v, main))
            others = [o for o in offs if o != main]
            if others:
                odd.append("%s also %s" % (v, "/".join("%+d" % o for o in sorted(others))))
        if s["drums"]:
            drums.append(v)
        if s["envelope"]:
            kinds.append("%s %s" % (v, s["envelope"]))
    parts = ["the game's own sequence data (%s%s driver) converted by VGMTrans" % (system + ", " if system else "", driver)]
    hows = collections.Counter()
    for v, st in summary.items():
        hows.update(st.get("how", {}))
    em = hows.get("emulated", 0) / max(1, sum(hows.values()))
    how = ("measured on the emulated sound chip" if em >= 0.95 else
           "measured on the emulated sound chip for %d%% of the notes, the rest from each sample's own pitch in whole "
           "octaves" % round(100 * em) if em > 0 else "from each sample's own pitch, in whole octaves only")
    parts.append("notes moved to the pitch their samples sound (%s): " % how + (", ".join(moved) if moved else "none needed"))
    unsure = sorted(v for v, st in summary.items() if st.get("how", {}).get("unsure"))
    if unsure:
        parts.append("octave unsure for some notes of " + ", ".join(unsure))
    if odd:
        parts.append("some notes on other samples moved differently: " + ", ".join(odd))
    if drums:
        parts.append("drum sounds from %s on the drum line, their kind guessed from the samples' spectra" % ", ".join(drums))
    parts.append("instruments: " + ", ".join(kinds) + " (from the sample envelopes)")
    return "; ".join(parts)


def set_meter(path, fixed=None):
    """Sound drivers keep no bar lines (Sony's SEQ keeps a field, often left as 1/16), so the file's time signatures
    are dropped and one is estimated from the notes (vgm_meter.py), or taken from fixed {num, den, pickup} when
    someone has corrected it by hand. Writes it into the MIDI; -> the meter dict."""
    mf = mido.MidiFile(path, clip=True)
    for tr in mf.tracks:
        keep, carry = [], 0
        for m in tr:
            if m.type == "time_signature":
                carry += m.time
                continue
            keep.append(m.copy(time=m.time + carry))
            carry = 0
        tr[:] = keep
    if fixed:
        meter = dict(fixed, how="set by hand")
    else:
        notes, six, _ = vgm_meter.notes_from_midi(path)
        meter = vgm_meter.estimate(notes, six)
        meter["how"] = "estimated from the notes"
    mf.tracks[0].insert(0, mido.MetaMessage("time_signature", numerator=meter["num"], denominator=meter["den"], time=0))
    mf.save(path)
    return meter


def default_title(rip):
    t = vgm_tags.tags(rip) if os.path.isfile(rip) else {}
    stem = os.path.splitext(os.path.basename(rip))[0]
    title = t.get("title") or stem
    return "%s (%s)" % (title, t["game"]) if t.get("game") else title


def slugify(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-") or "piece"


def score_rip(rip, out_dir, vgmtrans=None, render=None, collection=None, meter_fixed=None, title=None, slug=None,
              label=None, system=None, chip=True, rescore=False):
    """The whole route for one rip. -> dict(midi_score's result, driver, sequence, meter, emulator_agreement, about)."""
    rip = os.path.abspath(rip)
    raw_mid, bank, audit_path, song = (os.path.join(out_dir, n) for n in
                                       ("vgmtrans.mid", "vgmtrans.sf2", "audit.json", "song.mid"))
    ext = os.path.splitext(rip)[1].lower()
    sys_default, label_default = SYSTEMS.get(ext, ("", "game"))
    system = sys_default if system is None else system
    spc = ext == ".spc"
    if not rescore:                                     # missing tools fail here, before anything is written
        vgmtrans = shell_path(vgmtrans)
        if spc and chip:
            render = vgm_calibrate.render_path(render)
    os.makedirs(out_dir, exist_ok=True)
    if rescore:
        old = json.load(open(audit_path, encoding="utf-8"))
        cal, driver, cname = old.get("calibration"), old.get("driver", ""), old.get("sequence", "")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            mid, sf2, driver, cname = convert(rip, tmp, collection, vgmtrans)
            shutil.copyfile(mid, raw_mid)
            if sf2:
                shutil.copyfile(sf2, bank)
            elif os.path.exists(bank):
                os.remove(bank)
        cal = vgm_calibrate.calibrate(rip, raw_mid, bank, render) if (sf2 and spc and chip) else None
    dec, sf = decide(raw_mid, bank if os.path.exists(bank) else None, cal)
    summary = rewrite(raw_mid, sf, dec, song)
    meter = set_meter(song, meter_fixed)
    agreement = None
    if cal:
        hit = sum(c["share"] * c["frames"] for c in cal["samples"].values())
        tot = sum(c["frames"] for c in cal["samples"].values())
        agreement = round(hit / tot, 3) if tot else None
    about = describe(summary, driver, system) + (
        "; bar lines: the data has none, so the meter (%d/%d%s) is %s" % (
            meter["num"], meter["den"], ", %s-sixteenth pickup" % meter["pickup"] if meter.get("pickup") else "",
            "set by hand" if meter["how"] == "set by hand" else "estimated from the notes, and may be wrong"))
    if agreement is not None:
        about += ("; checked against the emulated sound chip, each voice alone: %d%% of its pitched moments sound the "
                  "score's note%s" % (round(100 * agreement), " (low: some parts may be wrong, read with care)"
                                      if agreement < 0.6 else ""))
    with open(audit_path, "w", encoding="utf-8") as fh:
        json.dump(dict(rip=os.path.basename(rip), driver=driver, sequence=cname, summary=summary, calibration=cal,
                       emulator_agreement=agreement, meter=meter,
                       decisions={str(k): list(v) for k, v in dec.items()}), fh, indent=1)
    title = title or default_title(rip)
    meta = dict(title=title, about=about, shift=0,     # a driver's ticks are its own grid: midi_score's shift guess
                slug=slug or slugify(os.path.splitext(os.path.basename(rip))[0]),   # only misleads (triplets)
                genre=label or label_default, kind=KIND)
    if meter.get("pickup"):
        meta["pickup"] = meter["pickup"]
    r = midi_score.main(song, out_dir, meta)
    return dict(r, driver=driver, sequence=cname, meter=meter, emulator_agreement=agreement, about=about)


def parse_meter(s, pickup):
    m = re.fullmatch(r"(\d+)/(\d+)", s or "")
    if not m:
        raise SystemExit("--meter wants N/D, e.g. 3/4")
    return dict(num=int(m.group(1)), den=int(m.group(2)), pickup=pickup)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Score a console game-music rip (SPC, PSF, 2SF, ...) through VGMTrans, "
                                             "with each note moved to the pitch its sample sounds.")
    ap.add_argument("rip", help="the rip file; a minipsf or mini2sf needs its library files beside it")
    ap.add_argument("out_dir", help="folder for score.txt, notes.json, song.mid and the conversion's files")
    ap.add_argument("--vgmtrans", help="path to vgmtrans-shell (default: $VGMTRANS_SHELL)")
    ap.add_argument("--render", help="path to the compiled vgm_render, for the chip check on SPC rips "
                                     "(default: $VGM_RENDER)")
    ap.add_argument("--no-chip", action="store_true", help="skip the chip check on an SPC: octaves from the samples' "
                                                            "own pitch only, as for PlayStation and DS rips")
    ap.add_argument("--collection", help="which of VGMTrans's collections to take: an index or a (part of a) name, "
                                         "e.g. a DS sequence name such as DUNGEON_1 (default: the first, or for a "
                                         "mini2sf the sequence it plays)")
    ap.add_argument("--meter", help="set the meter by hand, e.g. 3/4, instead of estimating it")
    ap.add_argument("--pickup", type=int, default=0, help="with --meter: sixteenths before the first full bar")
    ap.add_argument("--title", help="title for the header (default: the rip's tags, title (game))")
    ap.add_argument("--slug", help="short id for the header (default: from the file name)")
    ap.add_argument("--label", help="genre label for the header (default: game-snes, game-ps1, game-ds by file type)")
    ap.add_argument("--system", help="system named in the header (default: by file type)")
    ap.add_argument("--rescore", action="store_true", help="redo the pitch, drum, meter and score steps from the "
                                                            "files of an earlier run in out_dir")
    a = ap.parse_args()
    coll = a.collection
    if coll is not None and coll.isdigit():
        coll = int(coll)
    r = score_rip(a.rip, a.out_dir, a.vgmtrans, a.render, coll, parse_meter(a.meter, a.pickup) if a.meter else None,
                  a.title, a.slug, a.label, a.system, chip=not a.no_chip, rescore=a.rescore)
    print("%s: %s driver, %d chars, bars %d-%d, meter %d/%d (%s)%s" % (
        a.out_dir, r["driver"], r["chars"], r["bars"][0], r["bars"][1], r["meter"]["num"], r["meter"]["den"],
        r["meter"]["how"], ", chip agreement %.2f" % r["emulator_agreement"] if r["emulator_agreement"] is not None else ""))
