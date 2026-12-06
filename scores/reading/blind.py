"""blind.py: read a score without knowing what it is, then find out.

  python -I blind.py --library DIR [--blind DIR] draw [--from NAME[,NAME...]] [--list FILE] [--n N] [--marks]
                                                     [--plain-tracks] [--again]
  python -I blind.py --library DIR [--blind DIR] list
  python -I blind.py --library DIR [--blind DIR] reveal ID [--force]
  python -I blind.py scrub <score.txt> [--marks] [--plain-tracks]       print one blind copy, to check

--library is a folder of scores: every score.txt under it, at any depth, is a piece, named by its folder's path
inside the library ('irish/banshee'). --blind is where the draws go (default ./blind).

draw   picks pieces at random (from the whole library unless --from names folders or pieces, or --list a file of
       names, one a line, that someone else chose) and writes each as <blind>/<id>/score.txt, printing only the ids.
       Removed: the title, artist, slug and genre tag, file names, the lines saying who made or sequenced the score,
       words printed at bars (tempo and expression marks, section names, markers; plain metronome numbers stay),
       and track names that could name the piece (a name stays only if every word in it is an instrument or part
       word: 'guitar-yvette' becomes 'guitar', 'midi-sequenced-by-...' becomes 'part-a'). The source is reduced to
       how far the notes can be trusted. --marks keeps the words at bars (as a player would see them, still without
       the title); --plain-tracks renames every track t1, t2...; --again allows pieces drawn before. The blind copy
       reads with the other tools (form_map.py, lead_view.py ...).
list   the draws: when, whether an impression is written, whether revealed and as what.
reveal says what the piece is, with the track names as they were, and writes that to <blind>/<id>/revealed.md. It
       waits for <blind>/<id>/impression.md (write what the piece is like to you there first) unless --force.

<blind>/key.json holds, per id, a salted hash of the piece, not its name: reveal finds the piece by hashing every
score in the library, so the key is safe to see. Famous pieces will be recognised from their notes; nothing here can
help that. Written by a Claude Opus 5.5 agent (2026-11-20) for the composer's blind readings.
"""
import datetime
import hashlib
import json
import os
import re
import secrets
import sys

OUT = None                    # the library: set by --library
BLIND = "blind"               # where draws go: --blind
KEY = os.path.join(BLIND, "key.json")
ID_CHARS = "abcdefghjkmnpqrstuvwxyz23456789"

# Words a track name may be made of and still stay: instruments, synth and sampler names, and the words
# sequencers use for parts. Anything else (a player's name, a title word, a sequencer's handle) is dropped.
VOCAB = set("""
piano pianos pno pf pia pian pi pii epiano ep elepi elepiano rhodes keys key keyboard organ orgel harpsichord
cembalo clavinet clavi clav celesta celeste glock glocken glockenspiel vibraphone vib vibes marimba xylo xylophone
bell bells chimes tubular music box musicbox toypiano toy kalimba dulcimer harp harps guitar guitars gtr gt guiter
guitarsolo aguitar nylon steel jazz clean distortion dist distorted distored overdrive muted mute harmonics bass
basses basss bs bb sub subbass sinbass wubass contrabass stringbass fretless slap finger fingered pick picked synth
syn sy synths lead leads ld pad pads pluck plucks pluk plucky pluckylead arp arps arpeggio arpegio parpegio saw saws
supersaw ssaw square sq sqr pulse sine sin tri triangle noise fm ssg psg chip bit 8bit 16bit strings string str st
sts stt strigs strs violin violins vn vl vln vni viola violas vla cello cellos vc fiddle erhu koto shamisen shami
syamisen sitar shakuhachi ney flute flutes fl piccolo recorder ocarina pan panflute whistle oboe oboes ob clarinet
clarinets cl bassoon bassoons fg sax saxophone alto tenor baritone bari soprano sopranino horn horns hn french
trumpet trumpets tp tpt trombone trombones tb tbn tuba brass brasses choir chorus aahs oohs voice voices vox voc
vocal vocals chant drum drums dr perc percussion kick kicks snare snares hat hats hihat ride crash cymbal cymbals
cy tom toms taiko wadaiko oodaiko thaiko timpani conga bongo cowbell cbell clap claps accordion acc bandoneon
harmonica bagpipe calliope chiff charang halo polysynth crystal atmosphere brightness goblins echoes echo sweep
warm new age fx sfx effect effects riser rise impact impacts reverse rev glitch scratch wobble acid stab stabs hit
hits orchestra orch oke tremolo trem pizz pizzicato staccato stacc stac spic spiccato legato sustain solo soli
ensemble ensamble section sect unison octave octaves harmony hamo chord chords code cd melody melo mero mel melodic
main second third first fourth high low mid middle top bottom left right upper lower hand part parts track layer
layers loop loops bgm bg backing back intro outro verse sabi bridge drop build break breakbeat breakdown end ending
last grace overdub rhythm line counter obbligato obli bassline continuo lute damore basso organo grand acoustic
electric el bright honky tonk rock church drawbar reed blown bottle seashore gunshot applause telephone rain bird
helicopter steeldrums woodblock pipe pipes midi out ch channel instrument plucked soft softer hard dry wet big small
deep fat thin filter filtered cutoff automated automation gate gated chop sidechain portamento porta glide dive
hiss lfo osc oscillator analog digital retro lofi chiptune bitcrush crush other others misc extra add sample
samples shot sequence seq copy delay reverb chorused phaser flanger wah long short fast slow ambient amb atmo
athmos atmos texture drone noise sweeps fill fills roll snareroll perc percs shaker tamb tambourine triangle bongos
congas break breaks hitting hi lo up down stereo mono ensemble ens soloist principale primo secondo violino
violoncello organ tutti ripieno concertino basso viole flauto oboe fagotto corno tromba timpani arpa
bank engl english trp trb tpt hns timp bd sd hh cho harm harmo cross women men mezzo cornet tune acou rythm banjo
bariton kettledrum wave aah ossia singstimme stimme bratsche gesang klavier
serum massive kontakt vengeance sylenth spire nexus virus z3ta zeta trilian retrologue halion zenology omnisphere
xpand vsti refx synth1 sc88 sc88pro sd90 tg3 sfz zebra diva phaseplant vital pigments
""".split())

# Japanese part words; a name in Japanese stays if nothing is left after taking these out.
JA_VOCAB = sorted("""
ピアノ ストリングス ストリング スロー メイン サブ バス ベース ギター エレキ アコースティック クワイア コントラバス
サクソフォン サックス ソプラノ ソプラニーノ アルト テナー スチール チェレスタ チェロ チェンバロ トランペット ピッコロ
パンフルート フルート ヴァイオリン バイオリン ヴィオラ ビオラ メロディ メロディー アルペジオ リード パッド シンセ
オルガン ハープ ドラム ドラムス ブラス ホルン オーボエ クラリネット ファゴット ベル 鉄琴 木琴 琴 三味線 尺八 太鼓
主旋律 旋律 主 副 補助 左手 右手 低弦 低音 高音 中音 絃楽器 絃楽 弦楽器 弦楽 装飾 矩形波 三角波 ノコギリ波 その他の楽器
その他 楽器 伴奏 和音 対旋律 リズム コード 合唱 声 打楽器
""".split(), key=len, reverse=True)

TEMPO_NUMBER = re.compile(r"^\s*(dotted[- ])?(whole|half|quarter|eighth|sixteenth|q|h|e)\s*=\s*[\d.]+\s*$", re.I)


def tokens(name):
    return [t for t in re.split(r"[^0-9A-Za-z#]+|(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z]{2})", name) if t]


def compound(t):
    """True if t is vocabulary words run together (violinsolo, mainlead, pianob): words of two letters or more,
    with one single letter allowed in a token of five letters or more (so 'stu' or 'tim' isn't 'st'+'u')."""
    n = len(t)
    best = [None] * (n + 1)  # fewest single letters needed to cover t[:i]
    best[0] = 0
    for i in range(1, n + 1):
        for j in range(max(0, i - 14), i):
            if best[j] is None:
                continue
            w = t[j:i]
            cost = 0 if (len(w) >= 2 and w in VOCAB) or w.isdigit() else 1 if len(w) == 1 else None
            if cost is not None and (best[i] is None or best[j] + cost < best[i]):
                best[i] = best[j] + cost
    return best[n] is not None and best[n] <= (1 if n >= 5 else 0) and best[n] < n


def token_ok(t):
    low = t.lower()
    return (low in VOCAB or low.isdigit() or len(low) <= 2 or compound(low)
            or re.fullmatch(r"([a-g]#?\d?)+|\d+[a-z]{1,2}|v\d+|o\d+[a-g]#?|x\d+|[a-g]#?\d[a-g]?#?", low) is not None)


def ja_ok(name):
    rest = name
    for w in JA_VOCAB:
        rest = rest.replace(w, " ")
    return re.sub(r"[\s\d０-９ⅠⅡⅢⅣⅤ＆&,、.\-_()（）#]", "", rest) == ""


def safe_name(name):
    if re.search(r"[぀-ヿ㐀-鿿]", name):
        return ja_ok(name)
    return all(token_ok(t) for t in tokens(name))


def rename_tracks(names, plain=False):
    """Old name -> new name for every track, keeping safe names and making the rest from their safe words."""
    out, used = {}, set()
    if plain:
        return {n: "t%d" % (i + 1) for i, n in enumerate(names)}
    for n in names:
        if safe_name(n):
            out[n] = n
            used.add(n)
    letters = "abcdefghijklmnopqrstuvwxyz"
    for n in names:
        if n in out:
            continue
        if re.search(r"[぀-ヿ㐀-鿿]", n):
            kept = [w for w in JA_VOCAB if w in n][:2]
            stem = "-".join(kept) if kept else "part"
        else:
            kept = []
            for t in tokens(n):
                low = t.lower()
                if ((low in VOCAB or (len(low) > 2 and compound(low))) and low not in kept
                        and low not in ("midi", "out", "ch", "channel", "bank", "part", "track", "instrument")):
                    kept.append(low)
            stem = "-".join(kept) if kept else "part"
        new, i = stem, 0
        while new in used or (stem == "part" and i == 0):
            new = "%s-%s" % (stem, letters[i % 26] + ("" if i < 26 else str(i // 26)))
            i += 1
        out[n] = new
        used.add(new)
    return out


def track_names(tracks_line):
    """Names from '# tracks: a(12) b c(3) ... | drums: ...' (names may hold spaces and parentheses)."""
    body = tracks_line.split(": ", 1)[1] if ": " in tracks_line else ""
    body = body.split(" | drums:")[0]
    names, start = [], 0
    for m in re.finditer(r"\((\d+)\)(?= |$)", body):
        names.append(body[start:m.start()])  # not stripped: a name can end in spaces
        start = m.end() + 1
    return [n for n in names if n.strip()]


def trust_class(src):
    """How far the notes can be trusted, in words that don't name the collection or the file."""
    s = src.lower()
    if s.startswith("bms"):
        return "BMS keysounds (pitch from the sounds' names, or from their audio where marked '?')"
    if s.startswith("tracker module"):
        fmt = re.match(r"tracker module \((\w+)", src)
        return "tracker module%s: the composer's own notes, as the module plays them" % (
            " (%s)" % fmt.group(1) if fmt else "")
    if s.startswith("written score"):
        if "player's own transcription" in s:
            return "written score (one player's own setting of a tune that lives in many versions, as they wrote it down)"
        if "printed collection" in s:
            return "written score (a printed collection's setting, typed in)"
        if "chant" in s:
            return "written score (chant from a printed edition: free rhythm, each note written as an eighth)"
        return "written score (typeset: notes exact as printed)"
    if "fan transcription" in s or "by ear" in s:
        return "MIDI (a fan's transcription by ear: the tune mostly right, inner parts the transcriber's)"
    if re.search(r"\btabs?\b", s):
        return "MIDI (a fan's tab: pitches and rhythms as tabbed)"
    if "lead sheet" in s:
        return "MIDI (a crowd-made lead sheet, editor-reviewed: sections of the song, melody and chords only)"
    if "fan's midi" in s:
        return "MIDI (a fan's MIDI of the record, checked against experts' transcriptions)"
    if "weimar" in s:
        return "MIDI (a solo transcribed by ear from its recording by trained musicians)"
    if "rwc" in s:
        return "MIDI (the arrangement's own MIDI, made to match its recording)"
    if "grid recovered" in s:
        return "MIDI (the composer's own sequence; its beat and grid found by search)"
    if any(w in s for w in ("typeset", "own sequence", "from the score", "from a score", "game data", "step entry",
                            "own midi", "data (exact)")):
        return "MIDI (from a score or the composer's own data: notes exact)"
    return src.split("(")[0].strip() or "unknown"


# Header lines that say how to read a score and name nothing: kept as they are.
KEEP_HEAD = ("# key signature:", "# timing:", "# tempo:", "# events by pitch source:", "# grid:", "# swing:",
             "# echoes left out", "# not transcribed", "# the whole module sounds", "# drums:", "# ornaments are listed",
             "# repeated passages carry", "# repeats not played out", "# the source's bars don't all fit",
             "# the source edition also prints", "# strophic:", "# meter as written:", "# chords")
# Header lines that end in a list of track or sample names: kept with the names changed as the tracks are.
NAMED_HEAD = ("# arpeggio", "# sounding off", "# no clear pitch found", "# sampled chords")


def map_listed(h, mapping):
    """'<explanation>: a(12) b(3)', ': a +6, b -3, c' or ': a = c minor; b = f sus4', with each name changed as its
    track is, kept if it's an instrument or part word, else 'a part'."""
    pre, sep, items = h.rpartition(": ")
    if not sep:
        return h

    def one(name):
        if name in mapping:
            return mapping[name]
        return name if safe_name(name) else "a part"

    if re.search(r"\(\d+\)", items):
        return pre + ": " + re.sub(r"(\S[^()]*?)(\(\d+\))(?= |$)", lambda m: one(m.group(1)) + m.group(2), items)
    if " = " in items:
        return pre + ": " + "; ".join(one(i.split(" = ", 1)[0]) + " = " + i.split(" = ", 1)[1] if " = " in i else i
                                      for i in items.split("; "))
    out = []
    for i in items.split(", "):
        m = re.match(r"(.+?)( [+-]\d+)?$", i)
        out.append(one(m.group(1)) + (m.group(2) or ""))
    return pre + ": " + ", ".join(out)


def scrub(text, bid, marks=False, plain=False):
    lines = text.splitlines()
    head = []
    while lines and lines[0].startswith("#"):
        head.append(lines.pop(0))
    first = head[0][2:] if head else ""
    fields = first.split(" | ")
    src = fields[-1][len("source:"):].strip() if fields and fields[-1].startswith("source:") else ""
    bars = next((f for f in reversed(fields) if re.fullmatch(r"bars -?\d+--?\d+", f)), "")
    meter = next((f for f in reversed(fields) if re.match(r"\d+/\d+", f)), "")
    bpm = next((f for f in reversed(fields) if re.search(r"\bBPM\b", f)), "")
    tracks_line = next((h for h in head if h.startswith("# tracks:")), "# tracks:")
    names = track_names(tracks_line)
    mapping = rename_tracks(names, plain)
    by_len = sorted(names, key=len, reverse=True)

    def map_names_in(s):
        # '<name>+12 <name>-24 ...': rebuild from known names, longest first
        rest, out = s, []
        while rest:
            n = next((n for n in by_len if rest.startswith(n) and re.match(r"[+-]\d+( |$)", rest[len(n):])), None)
            if n is None:
                return None
            m = re.match(r"[+-]\d+ ?", rest[len(n):])
            out.append(mapping[n] + m.group(0))
            rest = rest[len(n) + m.end():]
        return "".join(out)

    new_head = ["# blind %s | %s | %s | %s | source: %s" % (bid, bpm, meter, bars, trust_class(src))]
    for h in head[1:]:
        if h.startswith("# bar numbers"):
            new_head.append(h)
        elif h.startswith("# tracks:"):
            rest = h[len("# tracks: "):]
            parts = rest.split(" | drums:", 1)
            tl, start = [], 0
            for m in re.finditer(r"\((\d+)\)(?= |$)", parts[0]):
                n = parts[0][start:m.start()]
                start = m.end() + 1
                if n in mapping:
                    tl.append(mapping[n] + m.group(0))
            new_head.append("# tracks: " + " ".join(tl) + (" | drums:" + parts[1] if len(parts) > 1 else ""))
        elif h.startswith(KEEP_HEAD) or re.match(r"# \d+ (verses of words are written|notes reached by)", h):
            new_head.append(h)
        elif h.startswith(NAMED_HEAD):
            new_head.append(map_listed(h, mapping))
        elif h.startswith("# names off by whole octaves"):
            pre, _, pairs = h.partition(": ")
            mapped = map_names_in(pairs)
            if mapped is not None:
                new_head.append(pre + ": " + mapped)
        elif h.startswith("# backing audio not transcribed:"):
            spans = re.findall(r"bars (-?\d+-\d+)", h)
            new_head.append("# backing audio not transcribed (pads, loops, effects): bars " + ", ".join(spans))
        # anything else (who made the score, file names, merged sound files, new kinds of line) is left out
    if not plain and any(mapping[n] != n for n in names):
        new_head.append("# some track names changed so they can't name the piece; reveal gives the originals")

    body, dropped = [], 0
    known = sorted(names, key=len, reverse=True)
    for line in lines:
        if not line.strip():
            body.append(line)
            continue
        m = re.match(r"(\[-?\d+\])(\s.*)?$", line)
        if m:
            note = m.group(2) or ""
            if note.strip() and not marks:
                inner = note.strip()
                if inner.startswith("(") and inner.endswith(")"):
                    inner = inner[1:-1]
                items = re.findall(r'"[^"]*"|[^,]+', inner)
                kept = []
                for it in items:
                    it = it.strip()
                    if not it:
                        continue
                    if it.startswith('"'):
                        if TEMPO_NUMBER.match(it.strip('"')):
                            kept.append(it)
                        continue
                    kept.append(it)
                note = "  (" + ", ".join(kept) + ")" if kept else ""
            body.append(m.group(1) + note)
            continue
        if line.startswith("drums: ") or re.match(r"chords( \([^)]*\))?: ", line):
            body.append(line)
            continue
        name = next((n for n in known if line.startswith(n + ": ")), None)
        if name is None:
            dropped += 1
            continue
        content = line[len(name) + 2:]
        if content.startswith("=") and not re.match(r"=-?\d+$", content):
            ref = re.match(r"=(.+?)(\([+-]\d+\))?$", content)
            if ref and ref.group(1) in mapping:
                content = "=" + mapping[ref.group(1)] + (ref.group(2) or "")
        body.append(mapping[name] + ": " + content)
    return "\n".join(new_head + body) + "\n", mapping, dropped


def pieces():
    """Every folder under the library holding a score.txt, as its path inside the library ('irish/banshee')."""
    if not OUT or not os.path.isdir(OUT):
        sys.exit("--library must name a folder of scores")
    out = []
    for root, dirs, files in os.walk(OUT):
        dirs[:] = sorted(d for d in dirs if not d.startswith(("_", ".")))
        if "score.txt" in files:
            out.append(os.path.relpath(root, OUT).replace("\\", "/"))
    return sorted(out)


def digest(bid, piece):
    return hashlib.sha256(("%s:%s" % (bid, piece)).encode("utf-8")).hexdigest()


def load_key():
    if os.path.exists(KEY):
        with open(KEY, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_key(key):
    os.makedirs(BLIND, exist_ok=True)
    tmp = KEY + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(key, f, indent=1, sort_keys=True)
    os.replace(tmp, KEY)


def find(bid, entry, every):
    if entry.get("revealed"):
        return entry["revealed"]["piece"]
    return next((p for p in every if digest(bid, p) == entry["hash"]), None)


def new_id(key):
    while True:
        bid = "".join(secrets.choice(ID_CHARS) for _ in range(6))
        if bid not in key:
            return bid


def opt(args, name, default=None):
    if name in args:
        i = args.index(name)
        val = args[i + 1]
        del args[i:i + 2]
        return val
    return default


def cmd_draw(args):
    src = opt(args, "--from")
    listfile = opt(args, "--list")
    n = int(opt(args, "--n", "1"))
    marks, plain, again = "--marks" in args, "--plain-tracks" in args, "--again" in args
    every = pieces()
    if listfile:
        with open(listfile, encoding="utf-8") as f:
            want = [l.strip().strip("/") for l in f if l.strip() and not l.startswith("#")]
        pool = [p for p in every if any(p == w or p.startswith(w + "/") for w in want)]
    elif src:
        want = [w.strip().strip("/") for w in src.split(",") if w.strip()]
        pool = [p for p in every if any(p == w or p.startswith(w + "/") for w in want)]
    else:
        pool = every
    key = load_key()
    if not again:
        drawn = {e["hash"] for e in key.values()}
        pool = [p for p in pool if not any(digest(b, p) in drawn for b in key)]
    if not pool:
        sys.exit("nothing left to draw from that (--again allows pieces drawn before)")
    picks = secrets.SystemRandom().sample(pool, min(n, len(pool)))
    for p in picks:
        bid = new_id(key)
        with open(os.path.join(OUT, p, "score.txt"), encoding="utf-8") as f:
            text, mapping, dropped = scrub(f.read(), bid, marks, plain)
        d = os.path.join(BLIND, bid)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "score.txt"), "w", encoding="utf-8") as f:
            f.write(text)
        key[bid] = {"hash": digest(bid, p), "drawn": datetime.date.today().isoformat(), "marks": marks,
                    "plain_tracks": plain}
        save_key(key)
        print("%s%s" % (os.path.join(d, "score.txt"), "  (%d lines of an unknown kind left out)" % dropped if dropped else ""))
    print("write what each is like to you in %s, then: blind.py reveal <id>" % os.path.join(BLIND, "<id>", "impression.md"))


def cmd_list(args):
    key = load_key()
    if not key:
        print("no draws yet")
        return
    for bid, e in sorted(key.items(), key=lambda kv: (kv[1]["drawn"], kv[0])):
        imp = os.path.exists(os.path.join(BLIND, bid, "impression.md"))
        rev = e.get("revealed")
        print("%s  drawn %s  %s  %s" % (bid, e["drawn"], "impression written" if imp else "no impression yet",
                                         "revealed %s: %s" % (rev["date"], rev["piece"]) if rev else "not revealed"))


def cmd_reveal(args):
    force = "--force" in args
    ids = [a for a in args if not a.startswith("--")]
    if not ids:
        sys.exit("reveal which id?")
    bid = ids[0]
    key = load_key()
    if bid not in key:
        sys.exit("no draw %s" % bid)
    d = os.path.join(BLIND, bid)
    if not force and not os.path.exists(os.path.join(d, "impression.md")):
        sys.exit("%s isn't written yet; write it first, or reveal with --force" % os.path.join(d, "impression.md"))
    entry = key[bid]
    piece = find(bid, entry, pieces())
    if piece is None:
        sys.exit("no score in the library matches %s (renamed or removed?)" % bid)
    with open(os.path.join(OUT, piece, "score.txt"), encoding="utf-8") as f:
        original = f.read()
    _, mapping, _ = scrub(original, bid, entry.get("marks"), entry.get("plain_tracks"))
    beside = sorted(f for f in os.listdir(os.path.join(OUT, piece)) if f != "score.txt" and not f.endswith((".json", ".mid")))
    changed = {o: n for o, n in mapping.items() if o != n}
    lines = ["# %s revealed" % bid, "",
             "- piece: %s" % piece,
             "- as the score names it: %s" % original.splitlines()[0][2:],
             "- score: %s" % os.path.join(OUT, piece, "score.txt"),
             "- beside it: %s" % (", ".join(beside) or "nothing else"),
             "- drawn %s, revealed %s%s" % (entry["drawn"], datetime.date.today().isoformat(),
                                            ", read with the words at bars kept" if entry.get("marks") else "")]
    if changed:
        lines.append("- track names in the blind copy: " + ", ".join("%s = %s" % (n, o) for o, n in changed.items()))
    text = "\n".join(lines) + "\n"
    with open(os.path.join(d, "revealed.md"), "w", encoding="utf-8") as f:
        f.write(text)
    entry["revealed"] = {"piece": piece, "date": datetime.date.today().isoformat()}
    save_key(key)
    print(text)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    global OUT, BLIND, KEY
    args = sys.argv[1:]
    OUT = opt(args, "--library", OUT)
    BLIND = opt(args, "--blind", BLIND)
    KEY = os.path.join(BLIND, "key.json")
    if not args or args[0] not in ("draw", "list", "reveal", "scrub"):
        print(__doc__)
        return
    cmd, rest = args[0], args[1:]
    if cmd == "scrub":  # for checking: blind.py scrub <score.txt> [--marks] [--plain-tracks] prints the blind copy
        with open(rest[0], encoding="utf-8") as f:
            text, mapping, dropped = scrub(f.read(), "xxxxxx", "--marks" in rest, "--plain-tracks" in rest)
        print(text, end="")
        print("# [check] renamed: %s; dropped %d" % ({o: n for o, n in mapping.items() if o != n}, dropped),
              file=sys.stderr)
        return
    {"draw": cmd_draw, "list": cmd_list, "reveal": cmd_reveal}[cmd](rest)


if __name__ == "__main__":
    main()
