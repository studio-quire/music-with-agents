"""songs.py: notation_score.py for songs (art songs, chorales, hymns, folk songs with words), with what songs need on
top. Importing this module replaces notation_score's parse, expand and collect, so a run uses one or the other.

  python -I songs.py <file> <out dir> [--voices soprano,alto,tenor,bass] [--abc2xml path/to/abc2xml.py]
                     [--zip-member NAME] [--meta meta.json] [--words words.json]

What changes from notation_score.py:
  - MuseScore files (.mscx) are read by mscx_read.py, without MuseScore.
  - An ABC file with several voices (hymns in four parts) can go through Willem Vree's abc2xml to MusicXML first,
    which keeps every voice and every verse of words (music21's own ABC reader keeps one voice and drops the words).
    abc2xml is LGPL and not included: download abc2xml.py (wim.vree.org, or the copy in the EasyABC repository,
    github.com/jwdj/EasyABC) and pass its path with --abc2xml. Without it, music21's reader is used.
  - Parts are named: --voices names them in order; otherwise a choir's parts by voice (soprano, alto ...), a part
    with sung words 'voice', a piano's two staves 'piano-upper' and 'piano-lower', anything else by its own name.
  - Verses and repeats. Played-out repeats each carried every verse's words; here the k-th time through a repeated
    passage (or the volta numbered k) keeps verse k's words only. Where a strophe written once has more verses than
    its repeat sign plays (a strophic song printed with all its verses under one strophe), the repeat isn't played
    out: the score is the strophe once, and the header says so.
  - Verse numbers written into the first syllable ('1. A-') are taken off; a part whose only line of words is
    numbered 2 gets it as verse 1. A syllable on the second note of a tie keeps its note (an encoder's slip for a
    repeated note). Texts music21 places before the start (a stray dynamic) are dropped: they made the MIDI file
    unwritable.
  - The same words under several parts (a chorale's four voices) are given once in --words, from the top part that
    has them; a second line of English words under German, French or Italian (a period edition's singing
    translation) is marked as such.
Written by a Claude Opus 5.5 agent (2026-11-20) as run_songs.py; the song lists and words files it wrote are left out.
"""
import os, sys, re, json, collections, tempfile, importlib.util
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import notation_score

_parse = notation_score.parse
_expand = notation_score.expand
_collect = notation_score.collect
OPTIONS = {}            # voices, abc2xml (path), zip_member, x, title_match: set by convert()


def load_abc2xml(path):
    if os.path.isdir(path):
        path = os.path.join(path, "abc2xml.py")
    spec = importlib.util.spec_from_file_location("abc2xml_ext", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def abc_to_xml(src):
    a2x = load_abc2xml(OPTIONS["abc2xml"])
    tune = notation_score.abc_tune(src, OPTIONS.get("x"), OPTIONS.get("title_match"))
    keep = [l for l in tune.splitlines() if not l.startswith(("%%staves", "%%score", "%%abc-include",
                                                               "I:abc-include", "I:score", "I:staves"))]
    tune = "\n".join(keep) + "\n"
    docs = a2x.getXmlDocs(tune, 0, 1)
    out = os.path.join(tempfile.mkdtemp(prefix="songs-"), "tune.xml")
    open(out, "w", encoding="utf-8").write(a2x.fixDoctype(docs[0]))
    return out, tune


VOICE_KIND = re.compile(r"^(soprano|sopran|mezzo-soprano|alto|alt|contralto|tenor|tenore|baritone|bariton|bass|basso)\b",
                        re.I)
ENGLISH = set("the and of to my thy thou is in a i you your with for from but o'er not all be his her our we me".split())
OTHER = set("und der die das ich du nicht mit mein dein ist ein sie es le la les et je tu de du des un une est mon "
            "il che e di non il mio la".split())


def english_share(text):
    w = re.findall(r"[a-zA-Zäöüßéèàç']+", text.lower())
    if not w:
        return 0.0
    e = sum(1 for x in w if x in ENGLISH)
    o = sum(1 for x in w if x in OTHER)
    return e / max(1, e + o)


def has_words(p):
    return any(n.lyrics for n in p.recurse().notes)


def name_parts(s):
    parts = list(s.parts) if s.parts else [s]
    want = OPTIONS.get("voices")
    if want:
        for p, nm in zip(parts, want):
            p.partName = nm
        return
    sung = [p for p in parts if has_words(p)]
    kinds = {id(p): VOICE_KIND.match((p.partName or "").strip()) for p in parts}
    choral = sum(1 for k in kinds.values() if k) > 1
    used = collections.Counter()
    staffs = collections.defaultdict(list)
    for p in parts:
        if type(p).__name__ == "PartStaff" or re.search(r" \d$", p.partName or ""):
            base = re.sub(r" \d$", "", p.partName or "")
            staffs[base].append(p)
    for p in parts:
        raw = (p.partName or "").strip()
        low = raw.lower()
        if choral and kinds[id(p)]:
            k = kinds[id(p)].group(1).lower()
            nm = {"sopran": "soprano", "alt": "alto", "bariton": "baritone", "tenore": "tenor", "basso": "bass"}.get(k, k)
        elif p in sung:
            nm = "voice" if len(sung) == 1 else (re.sub(r"[^\w]+", "-", low).strip("-") or "voice")
        elif re.search(r"piano|klavier|pianoforte|^pf|organ|orgel|harp|guitar|gitarre", low) or (
                p in staffs.get(re.sub(r" \d$", "", raw), []) and len(staffs[re.sub(r" \d$", "", raw)]) == 2 and
                re.fullmatch(r"(musicxml )?part( \d+)?|p\d+|staff( \d+)?|untitled|", low)):
            # a two-staff part with a generic name (Finale's 'MusicXML Part') is the accompaniment
            inst = "piano" if re.search(r"piano|klavier|pf|part|staff|untitled|^p\d|^$", low) else \
                re.sub(r"[^\w]+", "-", low).strip("-")
            group = staffs.get(re.sub(r" \d$", "", raw), [p])
            if len(group) == 2 and p in group:
                nm = inst + ("-upper" if group.index(p) == 0 else "-lower")
            else:
                nm = inst
        else:
            nm = re.sub(r"[^\w]+", "-", low).strip("-") or "part"
        used[nm] += 1
        p.partName = nm if used[nm] == 1 else "%s-%d" % (nm, used[nm])


def free_tied_syllables(s):
    """A syllable written on a note tied from the one before (an encoder's slip for a repeated note) would vanish
    when the tie is merged: untie it so the note keeps its syllable."""
    from music21 import tie, note
    for p in (list(s.parts) if s.parts else [s]):
        last = {}
        for n in p.recurse().notes:
            if not isinstance(n, note.Note):
                continue
            t = n.tie.type if n.tie is not None else None
            prev = last.get(n.pitch.midi)
            if n.lyrics and t in ("stop", "continue") and prev is not None and prev.tie is not None:
                prev.tie = tie.Tie("stop") if prev.tie.type == "continue" else None
                n.tie = tie.Tie("start") if t == "continue" else None
            last[n.pitch.midi] = n


def strip_verse_numbers(s):
    for n in s.recurse().notes:
        for l in n.lyrics:
            if l.text and re.match(r"^\d+\.\s*\S", l.text):
                l.text = re.sub(r"^\d+\.\s*", "", l.text)
    # a part whose only line of words is numbered 2 (some chorale files): it is the first verse
    for p in (list(s.parts) if s.parts else [s]):
        nums = {l.number for n in p.recurse().notes for l in n.lyrics}
        if len(nums) == 1 and nums != {1}:
            for n in p.recurse().notes:
                for l in n.lyrics:
                    l.number = 1


def from_zip(path):
    """A source inside a zip of many (a hymnal's ABC zip): the member named by --zip-member, to a temp file."""
    import zipfile
    member = OPTIONS["zip_member"]
    out = os.path.join(tempfile.mkdtemp(prefix="songs-"), os.path.basename(member))
    data = zipfile.ZipFile(path).read(member)
    if out.endswith(".abc"):                    # older hymnal files are Latin-1: keep them as UTF-8
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            data = data.decode("latin-1").encode("utf-8")
    open(out, "wb").write(data)
    return out


def parse(path, meta):
    info = {}
    if OPTIONS.get("zip_member"):
        path = from_zip(path)
    if path.lower().endswith(".mscx"):
        import mscx_read
        s = mscx_read.score(path)
    elif path.lower().endswith(".abc") and OPTIONS.get("abc2xml"):
        xml, tune = abc_to_xml(path)
        import music21
        s = music21.converter.parse(xml, forceSource=True)
        info["fields"] = notation_score.abc_fields(tune)
        info["key"] = notation_score.abc_key(info["fields"])
    else:
        s, info = _parse(path, meta)
    name_parts(s)
    strip_verse_numbers(s)
    free_tied_syllables(s)
    return s, info


def lyric_numbers(m):
    return {l.number for n in m.recurse().notes for l in n.lyrics}


def expand(s):
    """notation_score.expand, then verse k for the k-th time through; or not played out at all where the strophe has
    more verses than the repeat gives times."""
    import music21
    parts = list(s.parts) if s.parts else [s]
    # every written bar gets an id that survives the expansion (bar numbers don't: split bars share a number, and
    # music21 suffixes the replayed ones)
    has = []
    for p in parts:
        h = {}
        for i, m in enumerate(p.getElementsByClass(music21.stream.Measure)):
            m.editorial["bar_id"] = i
            h[i] = lyric_numbers(m)
        has.append(h)
    vol = {}
    for rb in s.recurse().getElementsByClass("RepeatBracket"):
        try:
            nums = rb.getNumberList()
        except Exception:
            nums = []
        for m in rb.getSpannedElements():
            if "bar_id" in m.editorial:
                vol[m.editorial["bar_id"]] = nums
    e, note = _expand(s)
    if e is s:
        return e, note
    eparts = list(e.parts) if e.parts else [e]
    ids = [m.editorial.get("bar_id") for m in eparts[0].getElementsByClass(music21.stream.Measure)]
    occ = collections.Counter(i for i in ids if i is not None)
    repeated = {i for i, c in occ.items() if c > 1} | set(vol)
    if not repeated:
        return e, note
    passes = max(occ.values())
    most = max([0] + [n for h in has for i in repeated for n in h.get(i, ())])
    if passes >= 2 and most > passes:
        return s, ("strophic: the strophe is written once with %d verses of words under it and a repeat sign that "
                   "plays it %d times; the repeat isn't played out here, so the bars are the strophe once (each "
                   "verse's words go over the same bars)" % (most, passes))
    for pi, p in enumerate(eparts):
        seen = collections.Counter()
        for m in p.getElementsByClass(music21.stream.Measure):
            i = m.editorial.get("bar_id")
            seen[i] += 1
            written = has[pi].get(i, set()) if pi < len(has) else set()
            if i in repeated:
                k = vol[i][0] if len(vol.get(i, [])) == 1 else seen[i]
                # a bar with words for any verse after the first: the k-th time through sings verse k's syllables
                # only; a bar with words for verse 1 alone sings them every time (words shared by all verses are
                # printed once, under verse 1)
                own = bool(written - {1})
            else:
                # sung once: whatever line its words were written on is the one sung
                k, own = None, False
            for n in m.recurse().notes:
                if not n.lyrics:
                    continue
                if own:
                    keep = [l for l in n.lyrics if l.number == k][:1]
                else:
                    keep = [l for l in n.lyrics if l.number == min(l.number for l in n.lyrics)][:1]
                for l in keep:
                    l.number = 1
                n.lyrics = keep
    return e, ((note + "; ") if note else "") + "repeated passages carry the verse sung that time through"


def collect(s, meta):
    """notation_score.collect, without texts music21 places before the start (a dynamic at -28 quarters in one
    song made the MIDI file unwritable), and each part's syllables in time order."""
    c = _collect(s, meta)
    c["texts"] = [t for t in c["texts"] if t[0] >= 0]
    for p in c["parts"]:
        p["lyrics"].sort(key=lambda x: x[0])
    return c


notation_score.parse = parse
notation_score.expand = expand
notation_score.collect = collect


def dedupe_underlay(r):
    """The same words under several parts given once; an English singing translation under foreign words marked."""
    und = r.get("underlay") or {}
    kept, seen = {}, set()
    for key, bars in und.items():
        part, verse = key.split("|")
        words = re.sub(r"\W+", " ", " ".join(" ".join(v) for _, v in sorted(bars.items(), key=lambda kv: int(kv[0])))
                       .replace("- ", "").lower()).strip()
        if (verse, words) in seen:
            continue
        seen.add((verse, words))
        kept[key] = bars

    def joined(bars):
        return " ".join(" ".join(v) for _, v in sorted(bars.items(), key=lambda kv: int(kv[0]))).replace("- ", "")
    english, out = [], {}
    for key, bars in kept.items():
        part, verse = key.split("|")
        first = kept.get(part + "|1")
        if verse != "1" and first and english_share(joined(first)) < 0.4 and english_share(joined(bars)) > 0.6:
            key = "%s, the English singing translation printed in the source edition|%s" % (part, verse)
            english.append(key)
        out[key] = bars
    r["underlay"] = out
    verses = {k.split("|")[1] for k in out if k not in english}
    return len(verses), english


def convert(src, out, meta, voices=None, abc2xml=None, zip_member=None):
    OPTIONS.clear()
    OPTIONS.update(voices=voices, abc2xml=abc2xml, zip_member=zip_member, x=meta.get("x"),
                   title_match=meta.get("title_match"))
    r = notation_score.main(src, out, meta)
    nverses, english = dedupe_underlay(r)
    add = []
    if nverses > 1 and not any(n.startswith("strophic") for n in r["notes"]):
        add.append("# %d verses of words are written under the same notes" % nverses)
    if english:
        add.append("# the source edition also prints an English singing translation under the notes")
    if add:
        p = os.path.join(out, "score.txt")
        lines = open(p, encoding="utf-8").read().split("\n")
        i = max(i for i, l in enumerate(lines) if l.startswith("#")) + 1
        lines[i:i] = add
        open(p, "w", encoding="utf-8").write("\n".join(lines))
    return r


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = notation_score.arg_parser("A song (art song, chorale, hymn, folk song) as a text score.")
    ap.add_argument("--voices", help="names for the parts in order, comma-separated")
    ap.add_argument("--abc2xml", help="path to Willem Vree's abc2xml.py (or its folder), for ABC with several voices")
    ap.add_argument("--zip-member", help="when src is a zip of many sources: the member to read")
    a = ap.parse_args()
    meta = notation_score.meta_from(a)
    r = convert(a.src, a.out, meta, voices=a.voices.split(",") if a.voices else None, abc2xml=a.abc2xml,
                zip_member=a.zip_member)
    notation_score.finish(r, a)
