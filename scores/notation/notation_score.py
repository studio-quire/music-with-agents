"""notation_score.py: a written score (ABC, MusicXML/mxl, Humdrum kern, MEI, anything music21 reads) in the corpus's
text-score format. Written by a Claude Opus 5.5 agent (2026-11-20).

  python -I notation_score.py <file> <out dir> [--meta meta.json] [--x N] [--bpm 100] [--words words.json]

(early.py and songs.py are the same converter with what early music and songs need added: see their docstrings.)

The path: music21 reads the file; repeats are played out; the notes go into a MIDI file (out dir/song.mid) and
midi_score.py writes score.txt from it as for every MIDI genre. Then, beside the notes, what a written score has and
MIDI doesn't carry is put back into score.txt:
  - the key as written, mode included ('# key signature: e dorian'), from ABC's K: or the score's key;
  - ornaments, as unquoted items in the bar's note: 'roll at 4', 'trill at 0', 'grace g5 at 8' (grace notes
    leading into the note at 8), 'fermata at 12', 'mordent at 2', 'turn at 6'; with several tracks, 'violin: ...'.
    ABC decorations (~ T H M P and !name!) are read by this file's own tokenizer, as music21 drops most of them;
  - chord symbols (ABC "Am", MusicXML harmony) as a 'chords' track, each chord held until the next;
  - tempo words, dynamics and other expression text at their bar (quoted, as midi_score prints markers).
Words sung to the notes (ABC w:, kern **text, MusicXML lyrics) are not put in the score: main() returns them by bar
(--words writes them to a JSON file), so a reader can open the words after reading the notes.

meta (as for midi_score.py, plus): x (ABC: the tune's X: number in a file of many), title_match (ABC: or the title),
version (ABC: keep 'P:Version 2' and later versions; default: the first only), bpm (when the source gives no tempo),
bpm_note (what the header says about that tempo), part_names {music21 part name or index: track name},
single_name (track name for a one-part score, default 'melody'), parts_keep [indices], no_expand (leave repeats).
Losses, stated in each score's header where they apply: slurs, articulation other than the ornaments above, dynamics
as levels (the words stay), editorial accidentals, and anything under a 'free rhythm' marking that the notation
itself doesn't encode. Pickup bars count as bar 0.
"""
import os, sys, re, json, bisect, copy, warnings
warnings.filterwarnings("ignore")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "midi"))
import mido
import midi_score

TPB = 480
DECO_NAMES = {"~": "roll", "T": "trill", "H": "fermata", "M": "mordent", "P": "upper mordent", "L": "accent",
              "u": None, "v": None, ".": None, "O": None, "S": None, "J": "slide", "R": "roll"}
KEEP_BANG = {"trill": "trill", "roll": "roll", "fermata": "fermata", "mordent": "mordent", "lowermordent": "mordent",
             "uppermordent": "upper mordent", "pralltriller": "upper mordent", "turn": "turn", "invertedturn":
             "inverted turn", "slide": "slide", "arpeggio": "arpeggio", "trill(": "trill", "turnx": "turn",
             "invertedfermata": "fermata", "accent": "accent", ">": "accent", "emphasis": "accent", "breath": "breath",
             "shortphrase": "breath", "mediumphrase": "breath", "longphrase": "breath", "cut": "cut", "tap": "tap"}
MODES = {"": "major", "maj": "major", "ion": "major", "m": "minor", "min": "minor", "aeo": "minor", "dor": "dorian",
         "phr": "phrygian", "lyd": "lydian", "mix": "mixolydian", "loc": "locrian"}


# ---------------------------------------------------------------- ABC

def abc_tune(path, x=None, title=None):
    """The text of one tune from an ABC file (with the file's header fields put in front), found by X: number or
    title; the whole file when it holds one tune."""
    text = open(path, encoding="utf-8", errors="replace").read().replace("\r\n", "\n").replace("\r", "\n")
    chunks = re.split(r"\n(?=X:)", "\n" + text)
    head = [l for l in chunks[0].splitlines() if re.match(r"[A-Za-z]:", l) and not l.startswith("X:")]
    tunes = [c.strip("\n") for c in chunks[1:]]
    if x is not None:
        xs = str(x).strip()
        if xs.isdigit():           # 'X:0001' is tune 1
            tunes = [t for t in tunes if re.match(r"X:\s*0*%d\s*$" % int(xs), t.splitlines()[0])]
        else:
            tunes = [t for t in tunes if re.match(r"X:\s*%s\s*$" % re.escape(xs), t.splitlines()[0])]
    if title:
        tunes = [t for t in tunes if any(re.sub(r"\W", "", l[2:]).lower() == re.sub(r"\W", "", title).lower()
                                         for l in t.splitlines() if l.startswith("T:"))]
    if not tunes:
        raise ValueError("no tune X:%s %s in %s" % (x, title or "", path))
    t = tunes[0].splitlines()
    return "\n".join(t[:1] + head + t[1:]) + "\n"


ACC = {"'": "\u0301", "`": "\u0300", '"': "\u0308", "^": "\u0302", "~": "\u0303", "c": "\u0327", "o": "\u030a",
       "v": "\u030c", "u": "\u0306", "=": "\u0304", ".": "\u0307", "H": "\u030b"}
LIG = {"aa": "å", "AA": "Å", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ", "ss": "ß", "o": "ø", "O": "Ø"}


def abc_text(s):
    """ABC's backslash accents (\\'a, \\"o, {\\aa}, \\o) as letters."""
    import unicodedata
    s = re.sub(r"\{\\(aa|AA|ae|AE|oe|OE|ss|o|O)\}", lambda m: LIG[m.group(1)], s)
    s = re.sub(r"\\(aa|AA|ae|AE|oe|OE|ss)(?![a-z])", lambda m: LIG[m.group(1)], s)
    s = re.sub(r"\\([oO])(?![a-zA-Z])", lambda m: LIG[m.group(1)], s)
    s = re.sub(r"\\(['`\"^~covu=.H])\{?([A-Za-z])\}?",
               lambda m: unicodedata.normalize("NFC", m.group(2) + ACC[m.group(1)]), s)
    return s.replace("\\&", "&")


def abc_fields(tune):
    """Header and body information fields: {letter: [values]}, in order, accents decoded (not K:, M:, L:, Q:)."""
    f = {}
    for line in tune.splitlines():
        m = re.match(r"([A-Za-z]):(.*)$", line)
        if m:
            v = m.group(2).strip()
            if m.group(1) not in "KMLQ":
                # wiki links in FolkWiki's fields: [[!schottis]], [[Personer/Some Player]], [[page|shown]]
                v = re.sub(r"\[\[!?(?:[^\]|]*/)?([^\]|]*)(?:\|([^\]]*))?\]\]", lambda mm: mm.group(2) or mm.group(1), v)
                v = abc_text(v)
            f.setdefault(m.group(1), []).append(v)
    return f


def abc_first_version(tune):
    """Cut a tune at its first body 'P:' line that starts another version or variation (Norbeck's 'P:Version 2')."""
    lines = tune.splitlines()
    seen_k = False
    for i, l in enumerate(lines):
        if l.startswith("K:"):
            seen_k = True
            continue
        if seen_k and re.match(r"P:\s*(version|variation|var\.|setting)", l, re.I):
            return "\n".join(lines[:i]) + "\n", True
    return tune, False


def abc_key(fields):
    k = (fields.get("K") or [""])[-1]
    k = re.split(r"\s+(clef|transpose|middle|octave|stafflines)=", k)[0].strip()
    m = re.match(r"([A-Ga-g])([#b]?)\s*([A-Za-z]*)", k)
    if not m or k.lower().startswith(("none", "hp")):
        return k or None
    tonic = m.group(1).lower() + {"#": "-sharp", "b": "-flat", "": ""}[m.group(2)]
    mode = MODES.get(m.group(3)[:3].lower(), m.group(3).lower())
    return "%s %s" % (tonic, mode)


NOTE_RE = re.compile(r"[\^=_]*[A-Ga-g][,']*|[zx]")
CHORD_RE = re.compile(r"\(?[A-G][#b]?(m|min|maj|dim|aug|sus|add|M|o|\+|-)?[0-9]*(sus[24]?|add[0-9]+|b[0-9]+|#[0-9]+)*"
                      r"(/[A-G][#b]?)?\)?$")


def abc_scan(tune):
    """One pass over a tune's body. Returns (marks, clean): for each main note, rest or chord in order,
    [decorations written before it, its syllable from the w: line under it or None, is it a rest]; and the tune with
    every decoration and the w:/W: lines taken out, for music21, which reads some decoration letters as notes
    (J, a slide, became a C). Grace notes, chord symbols and annotations are passed through and not counted."""
    lines = tune.splitlines()
    body_start = next((i + 1 for i, l in enumerate(lines) if l.startswith("K:")), len(lines))
    clean = lines[:body_start]
    marks = []                                  # [decos, syllable, is a rest, voice]
    voice = None
    line_tokens = []                            # per music line: indices into marks, and where its bars start
    wlines = []                                 # (music line index, w: text)
    for l in lines[body_start:]:
        if l.startswith("w:"):
            if line_tokens:
                wlines.append((len(line_tokens) - 1, l[2:]))
            continue
        if l.startswith("W:"):
            continue
        if re.match(r"[A-Za-z+]:", l) or l.startswith("%"):
            if l.startswith("V:"):
                voice = (l[2:].split() or [""])[0]
            clean.append(l)
            continue
        l = l.split("%")[0]
        out, idx, bars = [], [], [0]
        i, pend = 0, []
        n = len(l)
        while i < n:
            c = l[i]
            if c == '"':                        # chord symbol or annotation: passed through
                j = l.find('"', i + 1)
                j = n - 1 if j < 0 else j
                q = l[i + 1:j].lstrip("^_<>@").strip()
                # a short sign over a note ("*" for Norbeck's quarter tones, "o"): kept as a mark on the next note;
                # fingerings (digits) aren't
                if q and len(q) <= 2 and not q.isdigit() and not CHORD_RE.match(l[i + 1:j]):
                    pend.append("mark " + q)
                out.append(l[i:j + 1])
                i = j + 1
                continue
            if c in "!+" and l.find(c, i + 1) > i:
                j = l.find(c, i + 1)
                name = l[i + 1:j].strip().lower()
                if c == "+" and not re.match(r"[a-z(<>.]", name):
                    out.append(c)
                    i += 1
                    continue
                if name in KEEP_BANG:
                    pend.append(KEEP_BANG[name])
                i = j + 1
                continue
            if c == "{":                        # grace notes: music21 reads them
                j = l.find("}", i)
                j = n - 1 if j < 0 else j
                out.append(re.sub(r"[~.HIJKLMNOPQRSTUVWYhijklmnopqrstuvw]", "", l[i:j + 1]))
                i = j + 1
                continue
            if c == "[" and i + 2 < n and re.match(r"[A-Za-z]:", l[i + 1:i + 3]):
                j = l.find("]", i)
                j = n - 1 if j < 0 else j
                if l[i + 1:i + 3] == "V:":
                    voice = (l[i + 3:j].split() or [""])[0]
                out.append(l[i:j + 1])
                i = j + 1
                continue
            if c == "[" and i + 1 < n and l[i + 1].isdigit():
                out.append(l[i:i + 2])
                i += 2
                continue
            if c == "[":                        # chord: one token
                j = l.find("]", i)
                j = n - 1 if j < 0 else j
                inner = l[i + 1:j]
                if NOTE_RE.search(inner):
                    marks.append([pend, None, False, voice])
                    idx.append(len(marks) - 1)
                    pend = []
                out.append("[" + re.sub(r"[~.HIJKLMNOPQRSTUVWYhijklmnopqrstuvw]", "", inner) + "]")
                i = j + 1
                continue
            if c == "|":
                bars.append(len(idx))
                out.append(c)
                i += 1
                continue
            if c in DECO_NAMES and not (c == "." and i + 1 < n and l[i + 1] in "|:"):
                if DECO_NAMES[c]:
                    pend.append(DECO_NAMES[c])
                i += 1
                continue
            if c in "HIJKLMNOPQRSTUVWY" or c in "hijklmnopqrstuvwy":
                i += 1                          # other decoration letters, and the spacer y
                continue
            m = NOTE_RE.match(l, i)
            if m and m.group(0) == "x":         # an invisible rest: music21 leaves it out, so it isn't counted
                out.append("x")
                i = m.end()
                continue
            if m:
                marks.append([pend, None, m.group(0) == "z", voice])
                idx.append(len(marks) - 1)
                pend = []
                out.append(m.group(0))
                i = m.end()
                continue
            if c in "ZX":                       # multi-bar rest: music21 gives one rest per bar written
                m2 = re.match(r"[ZX](\d*)", l[i:])
                for _ in range(int(m2.group(1) or 1)):
                    marks.append([[], None, True, voice])
                    idx.append(len(marks) - 1)
                out.append(m2.group(0))
                i += len(m2.group(0))
                continue
            out.append(c)
            i += 1
        line_tokens.append((idx, bars))
        clean.append("".join(out))
    # w: syllables under each music line, one per note (rests skipped): '*' skips a note, '_' holds the last
    # syllable over the next note, '-' joins syllables of a word, '|' moves to the next bar, '~' joins words
    verse_of = {}
    for li, w in wlines:
        verse = verse_of[li] = verse_of.get(li, 0) + 1
        idx, bars = line_tokens[li]
        notes = [k for k in idx if not marks[k][2]]
        bar_at = [sum(1 for k in idx[:b] if not marks[k][2]) for b in bars]
        pos = 0
        last = None
        for t in re.findall(r"\\-|[^\s\-_*|]+|-|_|\*|\|", w):
            if t == "|":
                nb = [b for b in bar_at if b > pos]
                pos = nb[0] if nb else pos
                continue
            if t == "-":
                if last is not None:
                    mk = marks[last]
                    if verse == 1 and mk[1] and not mk[1].endswith("-"):
                        mk[1] += "-"
                    elif verse > 1 and len(mk) > 4 and verse in mk[4] and not mk[4][verse].endswith("-"):
                        mk[4][verse] += "-"
                continue
            if pos >= len(notes):
                break
            if t in ("_", "*"):
                pos += 1
                continue
            syl = abc_text(t.replace("\\-", "-").replace("~", " "))
            mk = marks[notes[pos]]
            if verse == 1:
                mk[1] = syl
            else:
                while len(mk) < 5:
                    mk.append({})
                mk[4][verse] = syl
            last = notes[pos]
            pos += 1
    return [m for m in marks], "\n".join(clean) + "\n"


# ---------------------------------------------------------------- music21 side

def m21():
    import music21
    return music21


def parse(path, meta):
    """-> (music21 Score, info dict with 'fields', 'key', 'abc', 'more_versions')."""
    music21 = m21()
    info = {}
    ext = os.path.splitext(path)[1].lower()
    if ext == ".abc" or meta.get("format") == "abc":
        tune = abc_tune(path, meta.get("x"), meta.get("title_match"))
        info["abc"] = tune
        if not meta.get("version"):
            tune, more = abc_first_version(tune)
            info["more_versions"] = more
        f = abc_fields(tune)
        info["fields"] = f
        info["key"] = abc_key(f)
        # music21 is given the music with decorations and lyrics taken out (abc_scan), and quoted text that isn't
        # a chord name (fingerings "4", annotations "^SEGUE") taken out too, as it would read those as chords;
        # annotations go to the words
        info["marks"], clean = abc_scan(tune)
        # additive meters ('M:2+2+3/16'): music21 reads 223/16; it gets the sum, the header gets the grouping
        added = []

        def add_meter(m):
            nums = m.group(2).replace("(", "").replace(")", "").split("+")
            added.append("%s/%s" % (m.group(2), m.group(3)))
            return "%s%d/%s" % (m.group(1), sum(int(x) for x in nums if x.strip().isdigit()), m.group(3))
        clean = re.sub(r"((?:^|\[)M:\s*)\(?(\d+(?:\+\d+)+)\)?/(\d+)", add_meter, clean, flags=re.M)
        info["meter_written"] = list(dict.fromkeys(added))
        notes_txt = []

        def chord_or_drop(m):
            q = m.group(1)
            if CHORD_RE.match(q):
                return m.group(0)
            if q[:1] in "^_<>@" and re.search(r"[A-Za-z]{2}", q):
                notes_txt.append(q[1:].strip())
            return ""
        clean = "\n".join(l if re.match(r"[A-Za-z]:", l) else re.sub(r'"([^"]*)"', chord_or_drop, l)
                          for l in clean.splitlines())
        info["annotations"] = notes_txt
        s = music21.converter.parse(clean, format="abc", forceSource=True)
    else:
        s = music21.converter.parse(path, forceSource=True)
    if isinstance(s, music21.stream.Opus):
        s = s.scores[0]
    return s, info


def is_symbol(n):
    return type(n).__name__ in ("ChordSymbol", "NoChord", "RomanNumeral") or n.classSet & {"Harmony"}


def attach_abc_marks(s, marks):
    """Put the tokenizer's decorations and syllables on music21's notes, matched in order. Returns a note on any
    mismatch (then nothing is attached)."""
    if not any(m[0] or m[1] or (len(m) > 4 and m[4]) for m in marks):
        return None                              # nothing to place
    parts = list(s.parts) if s.parts else [s]
    voices = list(dict.fromkeys(m[3] for m in marks))
    groups = [[m for m in marks if m[3] == v] for v in voices] if len(parts) > 1 else [marks]
    if len(groups) != len(parts):
        return "decorations not placed (%d voices read, %d parts)" % (len(groups), len(parts))
    pairs = []
    for part, ms in zip(parts, groups):
        seq = [n for n in part.recurse().notesAndRests if not is_symbol(n) and not n.duration.isGrace]
        if len(seq) != len(ms):
            return "decorations not placed (%d notes read, %d tokens)" % (len(seq), len(ms))
        pairs += list(zip(seq, ms))
    for n, mk in pairs:
        decos, syl = mk[0], mk[1]
        if decos:
            n.editorial["decos"] = list(decos)
        if n.isRest:
            continue
        verses = {1: syl} if syl else {}
        if len(mk) > 4:
            verses.update(mk[4])
        if verses:
            n.lyrics = []
            for v in sorted(verses):
                n.addLyric(verses[v].rstrip("-"), lyricNumber=v)
                n.lyrics[-1].syllabic = "begin" if verses[v].endswith("-") else "single"
    return None


def expand(s):
    """Repeats played out; a pickup bar that music21 replays after a full bar (a repeat back to the start of a tune
    whose last bar is already whole) is dropped, as players don't play it there."""
    music21 = m21()
    try:
        e = s.expandRepeats()
    except Exception as ex:
        return s, "repeats not played out (%s)" % type(ex).__name__
    note = None
    for p in (e.parts if e.parts else [e]):
        ms = list(p.getElementsByClass(music21.stream.Measure))
        if len(ms) < 2:
            continue
        ts = ms[0].getContextByClass(music21.meter.TimeSignature)
        if ts is None:
            continue
        full = ts.barDuration.quarterLength
        first = ms[0]
        if first.duration.quarterLength >= full - 1e-6:
            continue
        drop = []
        for i in range(1, len(ms)):
            if ms[i].number == first.number and ms[i].duration.quarterLength < full - 1e-6:
                prev = ms[i - 1].duration.quarterLength
                if prev >= full - 1e-6:
                    drop.append(ms[i])
        for m in drop:
            p.remove(m, shiftOffsets=True)
        if drop:
            note = "the pickup isn't replayed after a whole bar at a repeat"
    return e, note


def part_label(p, i, n_parts, meta):
    names = meta.get("part_names", {})
    raw = (p.partName or p.id or "") if hasattr(p, "partName") else ""
    if str(i) in names:
        return names[str(i)]
    if raw in names:
        return names[raw]
    if n_parts == 1:
        return meta.get("single_name", "melody")
    raw = str(raw)
    if not raw or re.fullmatch(r"P?\d+|[0-9a-f-]{8,}", raw):
        return "part-%d" % (i + 1)
    return raw.lower()


def quarter_bpm(mm):
    try:
        return float(mm.getQuarterBPM())
    except Exception:
        return None


def collect(s, meta):
    """Notes, grace notes, ornaments, lyrics, texts, tempi, meters and keys, with offsets in quarter notes."""
    music21 = m21()
    parts = list(s.parts) if s.parts else [s]
    keep = meta.get("parts_keep")
    out = dict(parts=[], texts=[], tempos=[], timesigs=[], keys=[], symbols=[], measures=[])
    for i, p in enumerate(parts):
        if keep is not None and i not in keep:
            continue
        name = part_label(p, i, len(parts), meta)
        # parts sharing a name ('voice', 'voice') would all be renamed to their MIDI program by midi_score
        used = [q["name"] for q in out["parts"]]
        if name in used:
            name = "%s-%d" % (name, sum(1 for u in used if u == name or u.startswith(name + "-")) + 1)
        try:
            p = p.stripTies(matchByPitch=True)
        except Exception:
            pass
        notes, ornaments, lyrics = [], [], []
        graces = []
        for n in p.recurse().notesAndRests:
            off = float(n.getOffsetInHierarchy(p))
            if is_symbol(n):
                if i == 0 or not out["symbols"]:
                    try:
                        out["symbols"].append((off, [x.midi for x in n.pitches], n.figure))
                    except Exception:
                        pass
                continue
            if n.duration.isGrace:
                if not n.isRest:
                    graces.extend(x.nameWithOctave.lower().replace("-", "b") for x in n.pitches)
                continue
            if n.isRest:
                graces = []
                continue
            dur = float(n.duration.quarterLength)
            ps = [x.midi for x in n.pitches]
            notes.append((off, dur, ps))
            marks = list(n.editorial.get("decos", [])) if hasattr(n, "editorial") else []
            for ex in n.expressions:
                nm = type(ex).__name__
                lab = {"Trill": "trill", "Fermata": "fermata", "Mordent": "mordent", "InvertedMordent": "upper mordent",
                       "Turn": "turn", "InvertedTurn": "inverted turn", "Schleifer": "slide", "Tremolo": "tremolo",
                       "ArpeggioMark": "arpeggio"}.get(nm)
                if lab and lab not in marks:
                    marks.append(lab)
            for lab in marks:
                ornaments.append((off, lab))
            if graces:
                ornaments.append((off, "grace " + "+".join(graces)))
                graces = []
            for ly in n.lyrics:
                if ly.text:
                    lyrics.append((off, ly.number or 1, ly.text, ly.syllabic))
        out["parts"].append(dict(name=name, notes=notes, ornaments=ornaments, lyrics=lyrics))
    p0 = parts[0]
    last_word = None
    for el in p0.recurse().getElementsByClass(["MetronomeMark"]):
        bpm = quarter_bpm(el)
        off = float(el.getOffsetInHierarchy(p0))
        if bpm:
            out["tempos"].append((off, bpm))
        # a repeat copies the bar that held the mark: its word is printed where it changes, not at every copy
        if el.text and el.textImplicit is False and str(el.text) != last_word:
            out["texts"].append((off, str(el.text)))
            last_word = str(el.text)
    for el in p0.recurse().getElementsByClass(["TempoText"]):
        out["texts"].append((float(el.getOffsetInHierarchy(p0)), str(el.text)))
    for p in parts:
        for el in p.recurse().getElementsByClass(["TextExpression", "Dynamic", "RehearsalMark"]):
            t = el.content if hasattr(el, "content") else getattr(el, "value", "")
            if type(el).__name__ == "Dynamic":
                t = "dynamic " + str(el.value)
            if t and str(t).strip():
                out["texts"].append((float(el.getOffsetInHierarchy(p)), str(t).strip()))
    for el in p0.recurse().getElementsByClass("TimeSignature"):
        # only real changes: music21 restates a meter where a repeat copies the bar that held it
        if not out["timesigs"] or out["timesigs"][-1][1:] != (el.numerator, el.denominator):
            out["timesigs"].append((float(el.getOffsetInHierarchy(p0)), el.numerator, el.denominator))
    for el in p0.recurse().getElementsByClass(["KeySignature"]):
        mode = getattr(el, "mode", None)
        tonic = getattr(el, "tonic", None)
        out["keys"].append((float(el.getOffsetInHierarchy(p0)), el.sharps,
                            "%s %s" % (tonic.name.lower().replace("-", "-flat").replace("#", "-sharp"), mode)
                            if tonic is not None and mode else None))
    for m in p0.getElementsByClass(music21.stream.Measure):
        out["measures"].append((float(m.getOffsetInHierarchy(p0)), float(m.duration.quarterLength)))
    return out


# ---------------------------------------------------------------- MIDI and the score

def ticks(q):
    return max(0, int(round(q * TPB)))


def write_midi(c, path, bpm, meter_at=None):
    """c from collect(); meter_at: extra (offset, num, den) meter events (for irregular bars)."""
    mf = mido.MidiFile(type=1, ticks_per_beat=TPB, charset="utf-8")
    t0 = mido.MidiTrack()
    mf.tracks.append(t0)
    ev = []
    tempos = c["tempos"] or [(0.0, bpm)]
    if tempos[0][0] > 0:
        tempos = [(0.0, bpm)] + tempos
    for off, b in tempos:
        ev.append((ticks(off), 0, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(b))))
    ts = sorted(set(c["timesigs"] + (meter_at or [])))
    if not ts:
        ts = [(0.0, 4, 4)]
    for off, n, d in ts:
        ev.append((ticks(off), 1, mido.MetaMessage("time_signature", numerator=n, denominator=d)))
    for off, txt in c["texts"]:
        ev.append((ticks(off), 2, mido.MetaMessage("marker", text=txt[:120])))
    last = 0
    for t, _, msg in sorted(ev, key=lambda e: (e[0], e[1])):
        msg.time = t - last
        last = t
        t0.append(msg)
    tracks = [(p["name"], p["notes"]) for p in c["parts"]]
    if c["symbols"]:
        sym = sorted(c["symbols"])
        end = max((o + d for p in c["parts"] for o, d, _ in p["notes"]), default=0)
        held = []
        for i, (off, ps, fig) in enumerate(sym):
            nxt = sym[i + 1][0] if i + 1 < len(sym) else end
            if ps and nxt > off:
                lo = [p for p in ps]
                while min(lo) >= 60:
                    lo = [p - 12 for p in lo]
                while min(lo) < 48:
                    lo = [p + 12 for p in lo]
                held.append((off, nxt - off, lo))
        if held:
            tracks.append(("chords", held))
    ch = 0
    for name, notes in tracks:
        tr = mido.MidiTrack()
        mf.tracks.append(tr)
        tr.append(mido.MetaMessage("track_name", name=name, time=0))
        ev = []
        for off, dur, ps in notes:
            for p in ps:
                ev.append((ticks(off + dur), 0, mido.Message("note_off", channel=ch, note=p, velocity=0)))
                ev.append((ticks(off), 1, mido.Message("note_on", channel=ch, note=p, velocity=80)))
        last = 0
        for t, _, msg in sorted(ev, key=lambda e: (e[0], e[1])):
            msg.time = t - last
            last = t
            tr.append(msg)
        ch = (ch + 1) % 16
        if ch == 9:
            ch = 10
    mf.save(path)


def bar_lookup(out_dir):
    d = json.load(open(os.path.join(out_dir, "notes.json"), encoding="utf-8"))
    starts = [b[0] for b in d["bars"]]
    first_no = 0 if d["meta"].get("pickup") else 1

    def at(off):
        t = ticks(off)
        bi = bisect.bisect_right(starts, t) - 1
        return bi + first_no, (t - starts[bi]) / (TPB / 4.0)
    return at, d


def first_off_grid(c, at):
    """(offset, position in sixteenths) of the first whole bar of the source that starts inside a bar of the
    score's grid, or None."""
    tsl = sorted(c["timesigs"]) or [(0.0, 4, 4)]
    for off, ln in c["measures"]:
        cur = [t for t in tsl if t[0] <= off + 1e-6] or tsl[:1]
        if abs(ln - cur[-1][1] * 4.0 / cur[-1][2]) < 1e-6:
            b, pos = at(off)
            if abs(pos) > 0.05:
                return off, pos
    return None


def grid_ok(c, at):
    """Every whole bar of the source starts a bar of the score's grid (else the source's bar lines drift from it)."""
    tsl = sorted(c["timesigs"]) or [(0.0, 4, 4)]
    bad = 0
    for off, ln in c["measures"]:
        cur = [t for t in tsl if t[0] <= off + 1e-6] or tsl[:1]
        whole = cur[-1][1] * 4.0 / cur[-1][2]
        b, pos = at(off)
        if abs(ln - whole) < 1e-6 and abs(pos) > 0.05:
            bad += 1
    return bad


def main(path, out_dir, meta=None):
    meta = dict(meta or {})
    os.makedirs(out_dir, exist_ok=True)
    s, info = parse(path, meta)
    notes_on = []
    if "marks" in info:
        miss = attach_abc_marks(s, info["marks"])
        if miss:
            notes_on.append(miss)
    if not meta.get("no_expand"):
        s, n = expand(s)
        if n:
            notes_on.append(n)
    c = collect(s, meta)
    if not any(p["notes"] for p in c["parts"]):
        raise ValueError("no notes read from %s" % path)
    bpm = meta.get("bpm") or 100.0
    # pickup: a first bar shorter than its meter
    ts0 = c["timesigs"][0] if c["timesigs"] else (0.0, 4, 4)
    full = ts0[1] * 4.0 / ts0[2]
    pickup = None
    if c["measures"] and c["measures"][0][1] < full - 1e-6 and len(c["measures"]) > 1:
        pickup = c["measures"][0][1] * 4
    mid = os.path.join(out_dir, "song.mid")
    m2 = dict(meta)
    m2.update(shift=0, tempo_scale=1, markers=True)
    if not m2.get("title"):
        # the score's own title (ABC T:, the file's metadata), else the file's name; never the intermediate song.mid
        t = ((info.get("fields") or {}).get("T") or [None])[0]
        if not t:
            try:
                t = s.metadata.title if s.metadata is not None else None
            except Exception:
                t = None
        m2["title"] = t or os.path.splitext(os.path.basename(path))[0]
    if not m2.get("kind"):
        ext = os.path.splitext(path)[1].lower()
        m2["kind"] = {".abc": "ABC", ".xml": "MusicXML", ".musicxml": "MusicXML", ".mxl": "MusicXML", ".krn": "Humdrum kern",
                      ".mei": "MEI", ".mscx": "MuseScore", ".gabc": "GABC chant", ".json": "MedMel edition"}.get(ext, ext[1:] or "file")
    if pickup:
        m2["pickup"] = pickup
    for k in ("x", "title_match", "version", "bpm", "bpm_note", "part_names", "single_name", "parts_keep",
              "no_expand", "format", "key_note"):
        m2.pop(k, None)
    write_midi(c, mid, bpm)
    r = midi_score.main(mid, out_dir, m2)
    at, nj = bar_lookup(out_dir)
    drift = grid_ok(c, at)
    if drift:
        # the source's bars don't fit one grid (a bar too short or too long, a pickup played after a whole bar):
        # end the score's bar early just before each whole bar of the source that would start inside one, one
        # at a time from the start, so the rest of the grid stays as it was
        extra = []
        tsl = sorted(c["timesigs"]) or [(0.0, 4, 4)]
        for _ in range(40):
            bad = first_off_grid(c, at)
            if bad is None:
                break
            off, pos = bad
            start = off - pos / 4.0
            cur = [t for t in tsl if t[0] <= off + 1e-6] or tsl[:1]
            q = pos / 4.0                                  # the short bar's length in quarters
            short = (int(round(q * 4)), 16) if abs(q * 2 - round(q * 2)) > 1e-6 else (int(round(q * 2)), 8)
            extra = [e for e in extra if not (start - 1e-6 < e[0] < off + 1e-6)]
            extra += [(start,) + short, (off, cur[-1][1], cur[-1][2])]
            write_midi(c, mid, bpm, extra)
            r = midi_score.main(mid, out_dir, m2)
            at, nj = bar_lookup(out_dir)
        drift2 = grid_ok(c, at)
        notes_on.append("the source's bars don't all fit one grid; the score's bars end early where it needs" +
                        ("" if not drift2 else " (%d still off the grid)" % drift2))
    # ---- put back what MIDI doesn't carry
    text = open(os.path.join(out_dir, "score.txt"), encoding="utf-8").read().split("\n")
    head = [l for l in text if l.startswith("#")]
    body = text[len(head):]
    # the MIDI file was only a step on the way: the source is the written score
    head[0] = head[0].replace("| source: MIDI (", "| source: written score (")
    head = [l.replace("pitches exact (from MIDI)", "pitches as written") for l in head]
    key = meta.get("key_note") or info.get("key")
    if not key and c["keys"]:
        k = c["keys"][0][1]
        key = c["keys"][0][2] or ("%d sharp%s" % (k, "" if k == 1 else "s") if k > 0 else
                                  "%d flat%s" % (-k, "" if k == -1 else "s") if k < 0 else "no sharps or flats")
    extra_head = []
    if key:
        extra_head.append("# key signature: %s" % key)
    if info.get("meter_written"):
        extra_head.append("# meter as written: %s (how the beats group; a bar holds their sum)"
                          % ", ".join(info["meter_written"]))
    if not c["tempos"]:
        extra_head.append("# tempo: %s" % (meta.get("bpm_note") or "none written; %s BPM assumed" % midi_score.fmt(bpm)))
    multi = len(c["parts"]) > 1
    orn = {}
    for p in c["parts"]:
        for off, lab in p["ornaments"]:
            b, pos = at(off)
            orn.setdefault(b, []).append("%s%s at %s" % (p["name"] + ": " if multi else "", lab, midi_score.fmt(pos)))
    if orn:
        extra_head.append("# ornaments are listed in the bar's note, unquoted: 'roll at 4' (positions as for notes); "
                          "grace notes as 'grace g5 at 8', leading into the note at 8; 'mark * at 8' a sign written "
                          "over that note (the sign itself is in the source)")
    if notes_on:
        extra_head.append("# " + "; ".join(notes_on))
    out = head + extra_head
    for line in body:
        m = re.match(r"\[(-?\d+)\](.*)$", line)
        if m and int(m.group(1)) in orn:
            items = orn.pop(int(m.group(1)))
            rest = m.group(2).strip()
            if rest.startswith("(") and rest.endswith(")"):
                inner = rest[1:-1] + ", " + ", ".join(items)
            else:
                inner = ", ".join(items)
            line = "[%s]  (%s)" % (m.group(1), inner)
        out.append(line)
    open(os.path.join(out_dir, "score.txt"), "w", encoding="utf-8").write("\n".join(out))
    # ---- words under the notes, by bar
    underlay = {}
    for p in c["parts"]:
        for off, num, txt, syl in p["lyrics"]:
            b, pos = at(off)
            underlay.setdefault((p["name"], num), {}).setdefault(b, []).append(
                txt + ("-" if syl in ("begin", "middle") else ""))
    r.update(drift=drift, notes=notes_on, underlay={"%s|%s" % k: v for k, v in underlay.items()},
             fields=info.get("fields"), key=key, more_versions=info.get("more_versions"),
             annotations=info.get("annotations") or [],
             parts=[p["name"] for p in c["parts"]], n_notes=sum(len(p["notes"]) for p in c["parts"]),
             ornaments=sum(len(p["ornaments"]) for p in c["parts"]))
    return r


def arg_parser(description):
    import argparse
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("src", help="the written score (ABC, MusicXML/mxl, kern, MEI, anything music21 reads)")
    ap.add_argument("out", help="output folder: score.txt, song.mid, notes.json")
    ap.add_argument("--meta", help="JSON file of options (keys in the docstring; midi_score's too)")
    ap.add_argument("--title")
    ap.add_argument("--x", type=int, help="ABC: the tune's X: number, in a file of many")
    ap.add_argument("--title-match", help="ABC: or the tune's title")
    ap.add_argument("--bpm", type=float, help="tempo to assume when the source gives none (default 100)")
    ap.add_argument("--words", help="write the words sung under the notes, by part, verse and bar, to this JSON file")
    return ap


def meta_from(a):
    meta = json.load(open(a.meta, encoding="utf-8")) if a.meta else {}
    for k in ("title", "x", "title_match", "bpm"):
        if getattr(a, k, None) is not None:
            meta[k] = getattr(a, k)
    meta.setdefault("slug", os.path.splitext(os.path.basename(a.src))[0])
    return meta


def finish(r, a):
    und = r.pop("underlay", None)
    if a.words:
        with open(a.words, "w", encoding="utf-8") as fh:
            json.dump(und or {}, fh, ensure_ascii=False, indent=1)
    print(json.dumps(r, ensure_ascii=False, default=str)[:2000])


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a = arg_parser("A written score as a compact text score.").parse_args()
    finish(main(a.src, a.out, meta_from(a)), a)
