"""early.py: notation_score.py for early music (chant, medieval song, Renaissance polyphony), with what its own
reader doesn't handle added. Importing this module replaces notation_score.parse, so a run uses one or the other.

  python -I early.py <file> <out dir> [--reduce 0.5] [--meta meta.json] [--words words.json]

What it adds to notation_score:
  *.gabc          Gregorian chant, read by monody.py (free rhythm: each sung note an eighth, a bar per phrase)
  *.json          an unmeasured song in MedMel's JSON, read by monody.py
  --reduce 0.5    note values halved and each meter's lower number doubled (2/1 -> 2/2): Renaissance editions that
                  keep the original note values read better on a sixteenth grid at half
  kern voice names  a kern file's *I" records (Superius, Altus, Tenor, Bassus), which music21 doesn't carry over,
                  matched to music21's parts by note counts
  modal signatures  the key signature as written ('one flat (b-flat)') rather than a major/minor key, since this
                  music is modal
  a MusicXML export music21 refuses over an empty <beat-unit> in a metronome mark is read with those marks taken
                  out (in memory; the file is left as it is)
Several verses stacked under the notes in a kern file get mixed up by music21, so for those the words by bar
(--words) are unreliable.
Written by Claude Opus 5.5 (2026-11-20); the fetching it did (GregoBase, MedMel, PDMX) is left out of this copy.
"""
import os, sys, re, json, zipfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import notation_score
import monody

_orig_parse = notation_score.parse
LAST = {}


def reduce_values(s, factor):
    """Durations and offsets times factor; each meter's lower number divided by it (2/1 -> 2/2 at 0.5)."""
    import music21
    s2 = s.augmentOrDiminish(factor)
    for ts in list(s2.recurse().getElementsByClass(music21.meter.TimeSignature)):
        den = int(round(ts.denominator / factor))
        if den in (1, 2, 4, 8, 16, 32):
            new = music21.meter.TimeSignature("%d/%d" % (ts.numerator, den))
            ts.activeSite.replace(ts, new)
    return s2


def kern_verses(path):
    """How many verses a kern file stacks under its voices (text spines per kern spine, at most)."""
    for l in open(path, encoding="utf-8", errors="replace"):
        if l.startswith("**"):
            kinds = l.rstrip("\r\n").split("\t")
            n, best = 0, 0
            for k in kinds:
                if k == "**kern":
                    best, n = max(best, n), 0
                elif k == "**text":
                    n += 1
            return max(best, n)
    return 0


def kern_names(path, s):
    """Voice names from a kern file's *I" records, which music21 doesn't carry over. Spines are matched to
    music21's parts by their note counts, in whichever order fits."""
    lines = open(path, encoding="utf-8", errors="replace").read().splitlines()
    kinds = next((l.split("\t") for l in lines if l.startswith("**")), None)
    if not kinds:
        return
    kern = [i for i, k in enumerate(kinds) if k == "**kern"]
    names = {i: None for i in kern}
    counts = {i: 0 for i in kern}
    for l in lines:
        if l.startswith(("!", "=")):
            continue
        f = l.split("\t")
        if len(f) != len(kinds):
            continue
        for i in kern:
            if f[i].startswith('*I"') and names[i] is None:
                names[i] = f[i][3:].strip()
            elif not f[i].startswith("*") and f[i] != "." and re.search(r"[a-gA-G]", f[i]) and "r" not in f[i]:
                counts[i] += len(f[i].split(" "))
    parts = list(s.parts)
    if len(parts) != len(kern) or any(names[i] is None for i in kern):
        return
    pc = [len([n for n in p.recurse().notes]) for p in parts]
    fwd = sum(abs(pc[j] - counts[i]) for j, i in enumerate(kern))
    rev = sum(abs(pc[j] - counts[i]) for j, i in enumerate(reversed(kern)))
    order = kern if fwd <= rev else list(reversed(kern))
    for p, i in zip(parts, order):
        p.partName = names[i].lower().replace(" ", "-")


def signature_words(s):
    """The key signature as written, without a major/minor reading (this music is modal): 'one flat (b-flat)'."""
    import music21
    ks = next(iter(s.recurse().getElementsByClass(music21.key.KeySignature)), None)
    if ks is None or ks.sharps == 0:
        return "no sharps or flats in the signature (the mode or key is read from the notes)"
    names = [p.name.lower().replace("-", "-flat").replace("#", "-sharp") for p in ks.alteredPitches]
    n = abs(ks.sharps)
    return "%d %s in the signature (%s; the mode or key is read from the notes)" % (
        n, ("flat" if ks.sharps < 0 else "sharp") + ("s" if n > 1 else ""), ", ".join(names))


def parse_repaired(path):
    """A MuseScore export music21 refuses over an empty <beat-unit> in a metronome mark: read it with the empty
    metronome marks taken out (in memory; the file is left as it is)."""
    import music21
    if path.endswith(".mxl"):
        z = zipfile.ZipFile(path)
        name = next(n for n in z.namelist() if n.endswith((".xml", ".musicxml")) and not n.startswith("META"))
        text = z.read(name).decode("utf-8")
    else:
        text = open(path, encoding="utf-8").read()
    text = re.sub(r"<direction[^>]*>\s*<direction-type>\s*<metronome[^>]*>\s*<beat-unit>\s*</beat-unit>.*?"
                  r"</direction>", "", text, flags=re.S)
    s = music21.converter.parseData(text, format="musicxml")
    return s.scores[0] if isinstance(s, music21.stream.Opus) else s


def parse(path, meta):
    p = path.replace("\\", "/").lower()
    if p.endswith(".gabc"):
        s, info = monody.gabc_score(path, meta)
        meta.setdefault("bpm", 75.0)
        meta.setdefault("bpm_note", "none: chant is in free rhythm; each sung note is written as an eighth (the "
                                    "dotted note a quarter), at 75 to the quarter, so a plain note lasts 0.4 s")
    elif p.endswith(".json"):
        s, info = monody.medmel_score(path, meta)
        meta.setdefault("bpm", 80.0)
        meta.setdefault("bpm_note", "none: the song is written without note values; each note is an eighth, at "
                                    "80 to the quarter")
    else:
        try:
            s, info = _orig_parse(path, meta)
        except Exception as ex:
            if "unknown MusicXML type: None" not in str(ex):
                raise
            s, info = parse_repaired(path), {}
        if p.endswith(".krn") and not meta.get("part_names"):
            kern_names(path, s)
        if not info.get("key"):
            info["key"] = signature_words(s)
    if meta.get("reduce"):
        s = reduce_values(s, float(meta["reduce"]))
    LAST.clear()
    LAST.update(info)
    return s, info


notation_score.parse = parse


def convert_file(src, out, meta):
    """One file through notation_score with the early-music reading. Returns notation_score.main's dict, with
    'text' (the sung text monody.py gathered, for chant and MedMel songs)."""
    r = notation_score.main(src, out, dict(meta))
    if src.lower().endswith(".krn") and kern_verses(src) > 1:
        r["underlay"] = {}          # stacked verses: music21 mixes them, so the words by bar would be wrong
    r["text"] = LAST.get("text")
    return r


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = notation_score.arg_parser("Early music (chant, medieval song, Renaissance polyphony) as a text score.")
    ap.add_argument("--reduce", type=float, help="multiply note values by this (0.5 halves them; 2/1 becomes 2/2)")
    a = ap.parse_args()
    meta = notation_score.meta_from(a)
    if a.reduce:
        meta["reduce"] = a.reduce
    r = convert_file(a.src, a.out, meta)
    r.pop("text", None)
    notation_score.finish(r, a)
