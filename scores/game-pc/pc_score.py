"""pc_score.py: a text score from a PC game's own music data: MUS, XMIDI, Organya, or a MIDI file whose tempo carries
no beat, taken as a file or out of a WAD, Arena's BSA or an .exe's resources.

1. The music is read as data (pc_formats.py; containers by pc_containers.py) into notes on the format's own clock.
2. It is put on a beat grid (pc_grid.py), by the format's way:
     organya    the file states its beat and bar (Organya)
     tempo-map  the file keeps its sequencer's tempo events (XMIDI)
     search     the file has only a clock (MUS, clock-only MIDI): tempo and phase found by search, badly fitting
                stretches given their own tempo, meter (3 or 4) and downbeat guessed from accents
3. How well the onsets sit on that grid is measured (within one clock tick of a sixteenth, a sixteenth triplet, a
   32nd or 64th, or off, beside the share a random onset would land on a sixteenth) and said in the header.
4. The gridded MIDI (480 ticks a beat) goes to midi_score.py (../midi) with shift 0.

Writes into <out dir>: score.txt, notes.json, song.mid (the gridded MIDI), measure.json (the grid and measurement).
Run as: python -I pc_score.py <file> <out dir> [--entry NAME] [options]"""
import os, sys, json, re, argparse
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "midi"))
import pc_containers, pc_formats, pc_grid, midi_score

GRID = {"mus": "search", "xmi": "tempo-map", "org": "organya", "smf": "search"}
SOURCE = {
    "mus": "MUS, the Doom engine's compact MIDI on a 140 Hz clock with no tempo or meter",
    "xmi": "XMIDI on Miles' 120 Hz clock, its tempo and time-signature events kept",
    "org": "Organya, every note on the grid its composer entered it on",
    "smf": "a MIDI file read as a clock only (%s Hz, its nominal tempo carrying no beat)",
}
NOTES = {"org": " Pitch is Organya's key + 24 (key 36 = middle C); a few of its 100 waveforms hold more than one cycle "
                "and sound an octave or more above the written note. Tracks are named by their Organya waveform number."}
KIND = {"mus": "MUS game data, grid recovered", "xmi": "XMIDI game data, re-ticked", "org": "Organya data (exact)",
        "smf": "clock-only MIDI, grid recovered"}


def sniff(data, name=""):
    """The format of a music file from its first bytes."""
    if data[:4] == b"MUS\x1a":
        return "mus"
    if data[:4] == b"Org-":
        return "org"
    if data[:4] == b"MThd":
        return "smf"
    if data[:4] in (b"FORM", b"CAT ") and b"XMID" in data[:64]:
        return "xmi"
    raise ValueError("%s: not MUS, XMIDI, Organya or MIDI (starts %r)" % (name or "input", data[:8]))


def read(fmt, data, path=None, seq=0):
    """The music as pc_formats' plain form. A MIDI file is put back on its own tick clock: its first tempo makes a
    clock rate (Daggerfall Unity's conversions of Daggerfall's HMI files: 192 a beat at a nominal 37.37 BPM, ~119.6 Hz)."""
    if fmt == "xmi":
        return pc_formats.xmi(data, seq)
    if fmt == "mus":
        return pc_formats.mus(data)
    if fmt == "org":
        return pc_formats.org(data)
    if fmt == "smf":
        r = pc_formats.smf(path)
        hz = r["info"]["tpb"] * r["info"]["tempos"][0][1] / 60.0
        k = hz / 1000.0
        return dict(r, hz=hz, notes=[(a * k, b * k, c, q, v) for a, b, c, q, v in r["notes"]],
                    ctrl=[(c[0] * k,) + tuple(c[1:]) for c in r["ctrl"]])
    raise ValueError(fmt)


def pct(x):
    return "%d%%" % round(100 * x)


def describe(grid, g, m):
    tol = m["tol_ms"]
    how = {"tempo-map": "the beat from the file's own tempo events (kept by Miles' MIDI-to-XMIDI converter)",
           "search": "no beat in the file, so its tempo and grid were found by search: %s BPM%s, the meter and downbeat "
                     "guessed from accents (low notes, kicks, long notes)" % (
                         "/".join("%g" % round(b, 1) for b in sorted(set(round(t[1], 1) for t in g["tempos"]))),
                         " in %d sections" % g["segments"] if g.get("segments", 1) > 1 else ""),
           "organya": "the beat and bar as the composer set them in the file"}[grid]
    return "Grid: %s. Onsets within %s ms of it: %s on sixteenths, %s on sixteenth triplets, %s on 32nds or 64ths, " \
           "%s off (a sixteenth by chance: %s)." % (how, ("%.1f" % tol).rstrip("0").rstrip("."), pct(m["on16"]),
                                                     pct(m["on_triplet"]), pct(m["on32"]), pct(max(0, m["off"])),
                                                     pct(m["chance16"]))


def score_file(path, out_dir, entry=None, container=None, fmt=None, seq=0, grid=None, whole=False, beat=None,
               meter=None, downbeat=None, segments=True, title=None, slug=None, label="game-pc", about=None):
    """The whole route for one piece. -> dict(midi_score's result, measure, grid, format, about)."""
    if entry is not None:
        data = pc_containers.entries(path, container)[entry]
        where = "%s in %s" % (entry, os.path.basename(path))
    else:
        data = open(path, "rb").read()
        where = os.path.basename(path)
    fmt = fmt or sniff(data, where)
    if fmt == "smf" and entry is not None:
        raise ValueError("a MIDI file inside a container: extract it first (pc_containers.py --extract)")
    r = read(fmt, data, path, seq)
    grid = grid or GRID[fmt]
    cut = None
    if not whole:                               # stop at the loop's end where the file marks one: intro, loop once
        if fmt == "xmi" and r["info"]["xmi_ctrl"].get(117):
            cut = r["info"]["xmi_ctrl"][117][-1][0] + 1
        elif fmt == "org":
            cut = r["info"]["loop"][1]
    names = None
    if grid == "tempo-map":
        g = pc_grid.from_tempo_map(r)
    elif grid == "organya":
        g = pc_formats.org_grid(r)
        names = {i: "wave%d%s" % (w, "-pizz" if pi else "") for i, (w, pi) in r["info"]["waves"].items()}
    else:
        g = pc_grid.fit(r, beat=beat, meter=meter, downbeat=downbeat, segments=segments)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(entry or os.path.basename(path))[0]
    title = title or stem
    song = os.path.join(out_dir, "song.mid")
    m = pc_grid.retick(r, g, song, title, cut=cut, names=names)
    src = SOURCE[fmt] % ("%.4g" % r["hz"]) if fmt == "smf" else SOURCE[fmt]
    text = "%s: %s, read by pc_formats.py%s.%s" % (where, src, ", cut at the file's loop end" if cut is not None else "",
                                                   NOTES.get(fmt, ""))
    text = ((about.rstrip(". ") + ". ") if about else "") + text + " " + describe(grid, g, m)
    with open(os.path.join(out_dir, "measure.json"), "w", encoding="utf-8") as fh:
        json.dump(dict(source=where, format=fmt, grid=grid, tempos=g["tempos"], timesigs=g["timesigs"],
                       measure=m), fh, indent=1)
    meta = dict(title=title, about=text, shift=0,  # already on its grid: midi_score's own shift guess moved
                slug=slug or re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-"),   # triplet-heavy pieces
                genre=label, kind=KIND[fmt])
    res = midi_score.main(song, out_dir, meta)
    return dict(res, measure=m, grid=grid, format=fmt, about=text)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Score PC game music (MUS, XMIDI, Organya, clock-only MIDI), from a file "
                                             "or out of a WAD, Arena's BSA or an .exe, on a recovered beat grid.")
    ap.add_argument("file", help="a music file, or a container with --entry")
    ap.add_argument("out_dir", help="folder for score.txt, notes.json, song.mid and measure.json")
    ap.add_argument("--entry", help="the entry to take from a container: a WAD lump (MUS_E1M1), a BSA file name "
                                    "(SHEET.XMI) or an .exe resource name (pc_containers.py lists them)")
    ap.add_argument("--container", help="wad, bsa or pe:TYPE (default: found from the file; an .exe is read as pe:ORG)")
    ap.add_argument("--format", choices=sorted(GRID), help="the music's format (default: found from its first bytes)")
    ap.add_argument("--seq", type=int, default=0, help="which sequence of an XMIDI file holding several (default 0)")
    ap.add_argument("--grid", choices=["search", "tempo-map", "organya"],
                    help="how to find the beat (default: organya for Organya, tempo-map for XMIDI, else search)")
    ap.add_argument("--whole", action="store_true", help="keep what comes after the loop end the file marks")
    ap.add_argument("--beat", type=float, help="search grid: the beat length in clock ticks, instead of searching")
    ap.add_argument("--meter", type=int, choices=[3, 4], help="search grid: beats a bar, instead of guessing")
    ap.add_argument("--downbeat", type=int, help="search grid: which beat (0..meter-1) is one, instead of guessing")
    ap.add_argument("--no-segments", action="store_true", help="search grid: one tempo for the whole piece")
    ap.add_argument("--title", help="title for the header (default: the entry or file name)")
    ap.add_argument("--slug", help="short id for the header (default: from the entry or file name)")
    ap.add_argument("--label", default="game-pc", help="genre label for the header (default game-pc)")
    ap.add_argument("--about", help="a sentence to put before the generated description (composer, game, version)")
    a = ap.parse_args()
    r = score_file(a.file, a.out_dir, a.entry, a.container, a.format, a.seq, a.grid, a.whole, a.beat, a.meter,
                   a.downbeat, not a.no_segments, a.title, a.slug, a.label, a.about)
    mm = r["measure"]
    print("%s: %s, %s grid, %d onsets: 16th %.2f triplet %.2f 32nd/64th %.2f off %.2f (chance %.2f); %d chars, bars %d-%d"
          % (a.out_dir, r["format"], r["grid"], mm["onsets"], mm["on16"], mm["on_triplet"], mm["on32"], mm["off"],
             mm["chance16"], r["chars"], r["bars"][0], r["bars"][1]))
