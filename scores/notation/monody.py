"""monody.py: unmeasured monody as a music21 score, for notation_score.py (through early.py, which hands these
to it in place of its own parse). Two sources: Gregorian chant in GABC (as GregoBase serves it), and troubadour,
trouvere and other vernacular songs in the JSON that MedMel's online viewer loads (the fetching isn't included). Written by Claude Opus 5.5
(2026-11-20).

  python -I monody.py <file.gabc | medmel.json> <out dir>     (one piece through notation_score, for a look)

How free rhythm is written in a format of bars and sixteenths:
  - every sung note is an eighth (2 sixteenths); a note the edition holds longer (GABC's punctum mora, the dot) is a
    quarter. That is the Solesmes reading of chant (an even basic pulse, the dotted note doubled) and the usual
    performing reading of unmeasured song; the sources themselves give no durations beyond the dot.
  - a bar is a phrase: in chant, the stretch up to each of the edition's division marks (quarter, half, full and
    double bars all end a bar); in songs, one line of the poem (MedMel's line breaks) or a break the editor marked.
    Each bar has its own length, written as its meter (13/8 is thirteen notes' worth).
  - marks kept in the bar's note, as ornaments: 'quilisma', 'liquescent' (GABC ~ < >, MedMel's plicas), 'episema'
    (GABC's horizontal episema: a slight lengthening and stress), 'oriscus'. Neume shapes, the vertical episema
    (Solesmes's rhythmic grouping) and the St Gall neumes some GABC carries are dropped.
  - pitch: chant and these songs have no absolute pitch. Notes are spelled from the clef (GABC) or the Guidonian
    letters (MedMel), then the whole piece is moved by octaves so its last note lies between c4 and b4 (mode 1
    ending on d4, mode 8 on g4, as in the usual modern transcriptions on a treble clef). Flats as written: in
    GABC a flat holds to the end of its word or the next division; a clef flat is a key signature.
  - words: each syllable goes to the first note of its neume, so notation_score lists them by bar (--words);
    the edition's rubrics (the asterisk where the choir takes over, 'ij.' for sung twice, verse and response
    signs) are printed as quoted text at their bar.
"""
import os, sys, re, json, html, unicodedata
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MODE_NAMES = {"1": "mode 1 (protus authentic, Dorian)", "2": "mode 2 (protus plagal, Hypodorian)",
              "3": "mode 3 (deuterus authentic, Phrygian)", "4": "mode 4 (deuterus plagal, Hypophrygian)",
              "5": "mode 5 (tritus authentic, Lydian)", "6": "mode 6 (tritus plagal, Hypolydian)",
              "7": "mode 7 (tetrardus authentic, Mixolydian)", "8": "mode 8 (tetrardus plagal, Hypomixolydian)"}
STEPS = [0, 2, 4, 5, 7, 9, 11]          # C D E F G A B
RUBRICS = {"ij": "ij. (sung twice)", "iij": "iij. (sung three times)", "t. p": "T.P. (in Eastertide)",
           "ps": "Ps. (the psalm verse)", "ant": "Ant.", "flex": "flex"}
SP = {"ae": "æ", "'ae": "ǽ", "'æ": "ǽ", "oe": "œ", "'oe": "œ́", "'œ": "œ́", "+": "✠", "V/": "℣", "R/": "℟", "A/": "℟",
      "*": "*", "-": "-"}


class Note:
    __slots__ = ("deg", "alter", "length", "marks")

    def __init__(self, deg, alter=0, length=2, marks=None):
        self.deg, self.alter, self.length, self.marks = deg, alter, length, list(marks or [])


class Syl:
    """One syllable: its text, whether it starts a word, its notes; bar_after: a division follows it (its kind);
    texts: rubrics or signs printed at this point."""
    __slots__ = ("text", "word_start", "notes", "bar_after", "texts")

    def __init__(self, text="", word_start=True):
        self.text, self.word_start, self.notes, self.bar_after, self.texts = text, word_start, [], None, []


# ---------------------------------------------------------------- GABC

def gabc_read(path):
    raw = open(path, "rb").read()
    try:
        t = raw.decode("utf-8")
    except UnicodeDecodeError:
        t = raw.decode("latin-1")
    t = t.replace("\r\n", "\n").replace("\r", "\n")
    head, _, body = t.partition("\n%%\n")
    if not body:
        head, body = "", t
    fields = {}
    for line in head.split("\n"):
        m = re.match(r"([\w-]+):(.*?);?\s*$", line)
        if m:
            fields[m.group(1).strip()] = m.group(2).strip()
    body = re.sub(r"%[^\n]*", "", body)      # comments
    body = re.sub(r"<v>.*?</v>", "", body)   # verbatim TeX (its brackets would read as neumes)
    return fields, body


def clean_text(t):
    """GABC syllable text -> (plain text, rubrics found in it)."""
    rub = []

    def italic(m):
        # rubrics are set in italics ('ij.', 'T. P.', 'Ps.'); so are vowels to elide inside a word ('Díg<i>i</i>tus'),
        # which stay in the text
        x = re.sub(r"<sp>(.*?)</sp>", lambda k: SP.get(k.group(1), k.group(1)), m.group(1))
        x = re.sub(r"<[^>]+>", "", x).strip()
        outside = re.sub(r"<i>.*?</i>|<[^>]+>", "", t).strip()
        key = x.lower().rstrip(".").strip()
        if key in RUBRICS or re.fullmatch(r"(t\.\s*p|ps|ant|℣|℟|\d+)\.?", key) or not outside:
            if x:
                rub.append(RUBRICS.get(key, x))
            return ""
        return m.group(1)
    t = re.sub(r"<i>(.*?)</i>", italic, t)
    t = re.sub(r"<v>.*?</v>", "", t)
    t = re.sub(r"<alt>.*?</alt>", "", t)
    t = re.sub(r"<sp>(.*?)</sp>", lambda m: SP.get(m.group(1), m.group(1)), t)
    t = re.sub(r"<[^>]+>", "", t)
    t = t.replace("{", "").replace("}", "").replace("\\", "")
    return t, rub


def gabc_syllables(body):
    """Split the body into (text, neume string, space_before) triples."""
    out = []
    i, n = 0, len(body)
    while i < n:
        j = body.find("(", i)
        if j < 0:
            break
        text = body[i:j]
        k = body.find(")", j)
        if k < 0:
            break
        out.append((text.strip(), body[j + 1:k], bool(re.match(r"\s", text)) or not out))
        i = k + 1
    return out


CLEF_RE = re.compile(r"^([cf])(b?)([1-5])$")
BAR_RE = re.compile(r"^(::|:\??|;[1-8]?|,[0-9_]?|`|\^)")


def gabc_parse(path):
    fields, body = gabc_read(path)
    syls = []
    clef = ("c", False, 4)
    flats, naturals = set(), set()        # staff positions flattened or made natural, until a word end or division
    for text, neumes, space in gabc_syllables(body):
        txt, rub = clean_text(text)
        word_start = space or bool(re.fullmatch(r"\d+\.?", txt.strip()))       # a stanza number
        if word_start:
            flats.clear()
            naturals.clear()
        s = Syl(txt, word_start)
        s.texts += rub
        g = neumes.split("|")[0]
        g = re.sub(r"\[[^\]]*\]", "", g)                         # [ob:..], [alt:..], [nv:..] attributes
        g = g.replace("{", "").replace("}", "")
        parts = [p for p in re.split(r"@", g)]
        g = "".join(parts)
        # clefs (alone, or several joined) set the clef and nothing else
        cl = [c for c in re.findall(r"[cf]b?[1-5]", g)] if re.fullmatch(r"\s*([cf]b?[1-5]\s*)+", g) else []
        if cl:
            m = CLEF_RE.match(cl[-1])
            clef = (m.group(1), bool(m.group(2)), int(m.group(3)))
            if txt or rub:
                syls.append(s)
            continue
        i, L = 0, len(g)
        last = None
        while i < L:
            c = g[i]
            m = BAR_RE.match(g[i:])
            if m and c in ":;,`^":
                s.bar_after = {":": "full", ";": "half", ",": "quarter", "`": "quarter", "^": "quarter"}[c]
                if m.group(1).startswith("::"):
                    s.bar_after = "double"
                flats.clear()
                naturals.clear()
                i += len(m.group(1))
                continue
            if c in "zZ":                              # line breaks: z, z+, z-, z0, Z, Z+, Z-
                i += 1
                while i < L and g[i] in "+-0":
                    i += 1
                continue
            mc = re.match(r"([cf])(b?)([1-5])", g[i:])
            if mc:                                     # a clef change inside a group: '(z0::c3)'
                clef = (mc.group(1), bool(mc.group(2)), int(mc.group(3)))
                i += len(mc.group(0))
                continue
            low = c.lower()
            if "a" <= low <= "p" and low not in "o":
                nxt = g[i + 1] if i + 1 < L else ""
                if nxt and nxt in "xy#":               # an accidental on this position, not a note
                    if nxt == "x":
                        flats.add(low)
                        naturals.discard(low)
                    else:
                        flats.discard(low)
                        naturals.add(low)
                    i += 2
                    if i < L and g[i] == "?":
                        i += 1
                    continue
                if nxt == "+":                         # custos: shows the next line's first note, not sung
                    i += 2
                    continue
                pos = ord(low) - ord("a")
                deg = clef_degree(clef, pos)
                alter = -1 if low in flats or (clef[1] and deg % 7 == 6 and low not in naturals) else 0
                note = Note(deg, alter)
                s.notes.append(note)
                last = note
                i += 1
                # modifiers
                while i < L:
                    d = g[i]
                    if d in "vV":
                        j = i
                        while j < L and g[j] in "vV":
                            j += 1
                        for _ in range(j - i - 1):     # bivirga, trivirga: repeated notes
                            last = Note(deg, alter)
                            s.notes.append(last)
                        i = j
                    elif d == "s":
                        j = i
                        while j < L and g[j] == "s":
                            j += 1
                        for _ in range(j - i - 1):     # distropha, tristropha
                            last = Note(deg, alter)
                            s.notes.append(last)
                        i = j
                    elif d == "w":
                        last.marks.append("quilisma")
                        i += 1
                    elif d in "oO":
                        last.marks.append("oriscus")
                        i += 1
                        while i < L and g[i] in "<>01":
                            i += 1
                    elif d in "~<>":
                        if "liquescent" not in last.marks:
                            last.marks.append("liquescent")
                        i += 1
                    elif d == ".":
                        last.length = 4
                        i += 1
                        while i < L and g[i] in ".01":
                            i += 1
                    elif d == "_":
                        if "episema" not in last.marks:
                            last.marks.append("episema")
                        i += 1
                        while i < L and g[i] in "0123456789":
                            i += 1
                    elif d == "'":
                        i += 1
                        while i < L and g[i] in "01":
                            i += 1
                    elif d in "qrR=x#y":
                        if d in "x#y":
                            break
                        i += 1
                        while i < L and g[i] in "0123456789":
                            i += 1
                    elif d in "-":
                        break
                    else:
                        break
                continue
            i += 1                                     # separators / ! space, initio debilis -, anything else
        syls.append(s)
    return fields, syls


def clef_degree(clef, pos):
    """Staff position (a=0 ...) -> diatonic degree counted from c in some octave (c=0, d=1 ... c'=7)."""
    kind, _, line = clef
    line_pos = 3 + 2 * (line - 1)              # line 1 is d (pos 3), line 2 f, line 3 h, line 4 j
    base = 0 if kind == "c" else 3              # the clef's note: do (c) or fa (f)
    return pos - line_pos + base + 28           # +28 keeps degrees positive (4 octaves)


# ---------------------------------------------------------------- MedMel

GUIDO = {"*G": -3, "A": -2, "B": -1, "H": -1, "C": 0, "D": 1, "E": 2, "F": 3, "G": 4, "a": 5, "b": 6, "h": 6,
         "c": 7, "d": 8, "e": 9, "f": 10, "g": 11, "+a": 12, "+b": 13, "+h": 13, "+c": 14, "+d": 15, "+e": 16}


def medmel_parse(path):
    d = json.load(open(path, encoding="utf-8"))
    st = d["staves"]
    music = json.loads(st[9]) if isinstance(st[9], str) else st[9]
    texts = json.loads(st[10]) if isinstance(st[10], str) else st[10]
    mus = music[1] if len(music) > 1 and music[1] else music[0].replace("'", "\n")
    text = texts[0] if texts else ""
    text = re.sub(r"\\?u0000|\x00", "", text)                 # a stray escaped NUL in one edition's data
    text = re.sub(r"<[^>]+>", "", html.unescape(text))          # editors' italics, as markup
    stanzas = re.split(r"\n\s*\n", text.strip("\n"))
    first = stanzas[0] if stanzas else ""
    # syllables of the first stanza, line by line (a hyphen or space separates them; '_' joins a synalepha)
    syl_lines = []
    for line in first.split("\n"):
        line = line.strip()
        if not line:
            continue
        words = line.split()
        sl = []
        for w in words:
            pieces = [p for p in w.split("-") if p != ""]
            for k, p in enumerate(pieces):
                sl.append((p.replace("_", " "), k == 0))
        syl_lines.append(sl)
    flat_sig = False
    neume_lines = []
    for line in mus.split("\n"):
        toks = line.replace("'", " ").split()
        nl = []
        for t in toks:
            m = re.match(r"^[CF][1-5](b\})?$|^b\}$", t)
            if m:
                if "b}" in t:
                    flat_sig = True
                continue
            if t.startswith(("C", "F")) and re.match(r"^[CF][1-5]b\}", t):
                flat_sig = True
                t = re.sub(r"^[CF][1-5]b\}", "", t)
                if not t:
                    continue
            nl.append(t)
        if nl:
            neume_lines.append(nl)
    flat_toks = [t for nl in neume_lines for t in nl]
    all_syls = [s for sl in syl_lines for s in sl]
    syls = []
    si = 0
    line_ends = set()
    k = 0
    for sl in syl_lines:
        k += len(sl)
        line_ends.add(k - 1)
    ni = 0
    note_line_ends = set()
    k = 0
    for nl in neume_lines:
        k += len(nl)
        note_line_ends.add(k - 1)
    # bars at the poem's lines when the counts agree, else at the music's lines
    # (a syllable or two apart, as an elision read differently, still bars by the poem's lines: the words then slip
    # by that much near the line ends; further apart, the manuscript's own lines are used)
    use_text_lines = abs(len(all_syls) - len(flat_toks)) <= 2
    ends = line_ends if use_text_lines else note_line_ends
    for idx, tok in enumerate(flat_toks):
        text, ws = all_syls[idx] if idx < len(all_syls) else ("", False)
        s = Syl(text, ws)
        brk = None
        if tok.endswith("//"):
            brk, tok = "double", tok[:-2]
        elif tok.endswith("/"):
            brk, tok = "full", tok[:-1]
        i = 0
        plica = False
        acc = None
        while i < len(tok):
            c = tok[i]
            if c == "(":
                plica = True
                i += 1
                continue
            if c == ")":
                plica = False
                i += 1
                continue
            if c in "_%#":
                acc = {"_": -1, "%": 0, "#": 1}[c]
                i += 1
                continue
            key = None
            if c in "*+" and i + 1 < len(tok):
                key = tok[i:i + 2]
                i += 2
            elif c.isalpha():
                key = c
                i += 1
            else:
                i += 1
                continue
            if key not in GUIDO:
                continue
            deg = GUIDO[key] + 28
            # the letters carry the b: 'b' is b flat and 'h' b natural, with or without the editor's 'b}'
            # signature (which only hides the sign); '_' '%' '#' before a note: flat, natural, sharp
            alter = -1 if key in ("B", "b", "+b") else 0
            if acc is not None:
                alter = acc
            acc = None
            s.notes.append(Note(deg, alter, 2, ["plica"] if plica else []))
        if brk:
            s.bar_after = brk
        elif idx in ends:
            s.bar_after = "line"
        syls.append(s)
    if syls and not syls[-1].bar_after:
        syls[-1].bar_after = "double"
    rest = stanzas[1:]
    meta = {"title": st[1], "id": st[2], "author": st[3], "language": st[4], "ms": st[5], "folio": st[6],
            "editor": ("%s %s" % (st[15], st[16])).strip() if len(st) > 16 else "",
            "stanzas": stanzas, "aligned": use_text_lines, "n_syllables": len(all_syls), "n_neumes": len(flat_toks),
            "annotations": st[11] if len(st) > 11 else ""}
    return meta, syls


# ---------------------------------------------------------------- to music21

def pitch_of(deg, alter, shift_oct):
    o, k = divmod(deg, 7)
    return 12 * (o + shift_oct) + STEPS[k] + alter + 12          # deg 28 is c in octave 4 once shifted


def build(syls, title="", final_lo=60, max_bar=120, liq_mark=True):
    """Syllables -> music21 Score of one part: bars at divisions, each its own n/8 meter."""
    import music21
    from music21 import stream, note, meter, expressions
    notes = [n for s in syls for n in s.notes]
    if not notes:
        raise ValueError("no notes")
    # octave placement: the last note between c4 (60) and b4 (71)
    last = notes[-1]
    shift = 0
    p = pitch_of(last.deg, last.alter, shift)
    while p < final_lo:
        shift += 1
        p = pitch_of(last.deg, last.alter, shift)
    while p > final_lo + 11:
        shift -= 1
        p = pitch_of(last.deg, last.alter, shift)
    # group syllables into bars
    bars, cur = [], []
    for s in syls:
        cur.append(s)
        if s.bar_after:
            bars.append((cur, s.bar_after))
            cur = []
    if cur:
        bars.append((cur, "end"))
    part = stream.Part()
    part.partName = "voice"
    sc = stream.Score()
    num = 0
    pending_texts = []
    words = []                              # full text, word by word
    word = ""
    for bi, (bsyls, kind) in enumerate(bars):
        length = sum(n.length for s in bsyls for n in s.notes)
        texts = pending_texts + [t for s in bsyls if not s.notes for t in s.texts]
        if length == 0:
            pending_texts = texts           # a bar of rubrics only: carry them into the next bar
            for s in bsyls:
                st = s.text.strip()
                if st and not is_sign(st):
                    if s.word_start and word:
                        words.append(word)
                        word = ""
                    word += st
                elif st:
                    pending_texts.append(st)
            continue
        pending_texts = []
        # split a very long phrase into bars of at most max_bar sixteenths at syllable starts
        chunks, ch, chl = [], [], 0
        for s in bsyls:
            sl = sum(n.length for n in s.notes)
            if ch and chl + sl > max_bar and chl > 0:
                chunks.append(ch)
                ch, chl = [], 0
            ch.append(s)
            chl += sl
        chunks.append(ch)
        for ci, ch in enumerate(chunks):
            clen = sum(n.length for s in ch for n in s.notes)
            if clen == 0:
                continue
            num += 1
            m = stream.Measure(number=num)
            eighths = clen // 2 if clen % 2 == 0 else None
            m.timeSignature = meter.TimeSignature("%d/8" % eighths if eighths else "%d/16" % clen)
            off = 0.0
            if ci == 0:
                for t in texts:
                    m.insert(0, expressions.TextExpression(t))
            for si, s in enumerate(ch):
                st = s.text.strip()
                for t in (s.texts if s.notes else []):
                    m.insert(off, expressions.TextExpression(t))
                if st and not is_sign(st):
                    if s.word_start and word:
                        words.append(word)
                        word = ""
                    word += st
                elif st:                    # the asterisk, double asterisk, flex: at the bar (its start)
                    m.insert(0, expressions.TextExpression(st))
                for ni, n in enumerate(s.notes):
                    nn = note.Note(pitch_of(n.deg, n.alter, shift))
                    nn.pitch.spellingIsInferred = False
                    if n.alter == -1:
                        nn.pitch = music21.pitch.Pitch(nn.pitch.midi)
                        if nn.pitch.name.endswith("#"):
                            nn.pitch = nn.pitch.getEnharmonic()
                    nn.quarterLength = n.length / 4.0
                    marks = [x for x in n.marks if liq_mark or x != "liquescent"]
                    if marks:
                        nn.editorial["decos"] = marks
                    if ni == 0 and st and not is_sign(st):
                        cont_next = next_continues(syls_flat_index(s, syls), syls)
                        nn.addLyric(st)
                        ly = nn.lyrics[0]
                        ly.syllabic = ("begin" if cont_next else "single") if s.word_start else \
                            ("middle" if cont_next else "end")
                    m.insert(off, nn)
                    off += n.length / 4.0
            if ci == len(chunks) - 1 and kind == "double":
                m.rightBarline = music21.bar.Barline("light-heavy")
            part.append(m)
    if word:
        words.append(word)
    sc.insert(0, part)
    return sc, " ".join(words)


_flat_cache = {}


def is_sign(st):
    """The edition's signs set as text: * and ** (where the choir, then both sides, take over), the flex."""
    return bool(re.fullmatch(r"[*†+✠\s]+", st))


def syls_flat_index(s, syls):
    key = id(syls)
    if key not in _flat_cache:
        _flat_cache.clear()
        _flat_cache[key] = {id(x): i for i, x in enumerate(syls)}
    return _flat_cache[key][id(s)]


def next_continues(i, syls):
    """Whether the word goes on after syllable i (the next syllable with text doesn't start a word)."""
    for s in syls[i + 1:]:
        if s.text.strip() and not is_sign(s.text.strip()):
            return not s.word_start
    return False


def tidy_caps(syls):
    """Transcribers write the first word in capitals (the initial): 'AN-GE-LI' -> 'An-ge-li'."""
    first = True
    for s in syls:
        if not s.text.strip():
            continue
        if s.word_start and not first:
            break
        if first and s.text[:2].isupper():                 # 'KY', 'CHris', 'AN'
            s.text = s.text[:1] + s.text[1:].lower()
        elif not first and s.text.isupper():
            s.text = s.text.lower()
        first = False
    return syls


def final_info(sc):
    ns = list(sc.recurse().notes)
    fin = ns[-1].pitch.name.lower().replace("-", "-flat") if ns else "?"
    flats = sorted({n.pitch.name for n in ns if n.pitch.accidental is not None and n.pitch.accidental.alter != 0})
    return fin, flats


def gabc_score(path, meta=None):
    fields, syls = gabc_parse(path)
    tidy_caps(syls)
    sc, text = build(syls)
    fin, acc = final_info(sc)
    mode = (fields.get("mode") or "").strip()
    key = "%s; ends on %s" % (MODE_NAMES.get(mode[:1], "mode %s" % mode if mode else "mode not given"), fin)
    if acc:
        key += "; with %s" % ", ".join(a.replace("-", "-flat").lower() for a in acc)
    return sc, {"key": key, "text": text, "fields_gabc": fields}


def medmel_score(path, meta=None):
    mm, syls = medmel_parse(path)
    sc, text = build(syls)
    fin, acc = final_info(sc)
    key = "no mode given; ends on %s" % fin + ("; with %s" % ", ".join(a.replace("-", "-flat").lower() for a in acc)
                                              if acc else "")
    return sc, {"key": key, "text": text, "medmel": mm}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    import argparse
    import early
    ap = argparse.ArgumentParser(description="Chant (GABC) or an unmeasured song (MedMel JSON) as a text score.")
    ap.add_argument("src")
    ap.add_argument("out")
    a = ap.parse_args()
    src, out = a.src, a.out
    r = early.convert_file(src, out, {"title": os.path.basename(src)})
    r.pop("underlay", None)
    print(json.dumps(r, ensure_ascii=False, default=str)[:1500])
