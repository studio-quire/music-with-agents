"""midi_score.py: a MIDI file as a compact text score a model can read (format: ../FORMAT.md), every pitch exact.

  python -I midi_score.py <file.mid | folder> <out dir> [--meta meta.json] [--title ...] [--pickup N] ...

Writes <out dir>/score.txt, notes.json (what was read, for other tools) and song.mid (the source file as it was).
Given a folder, each .mid/.midi in it goes to <out dir>/<file stem>/. Options (flags, or keys of a meta JSON / the
dict other converters pass to main()): title, slug, genre, about, kind (the header's 'source: MIDI (...)' words), and
  pickup   length of a bar 0 before bar 1, in sixteenths (for files whose first bar is a partial one)
  shift    ticks to add to every event (default: found from the onsets when the whole file sits off the grid)
  keys     true when the file's key signatures are the editor's (typeset sources), so they're printed
  names    {"track or channel name": "new name"} renames; "drop": [names] leaves voices out
  names_re [[regex, replacement], ...] applied to the lowercased names after that
  markers  true prints the file's marker texts (tempo words, expression marks from a typeset score) at their bar
  parts    "pmd": tracks are PMD parts (PC-98 game data) and are named fm-A, ssg-G, ...
  tempo_scale  2 reads a file at half its tempo, two of its bars to one (found by itself when the file runs at 260+ BPM)
  ghosts   a velocity: snare hits below it print as g (ghost notes), for sources that mark them
  pitch_note  what the header says about the pitches (default 'pitches exact (from MIDI)'; a transcription by ear
              would say so)
Beyond the BMS scores: '=name' / '=name(-12)' for a bar that doubles another track; onsets within a tenth of a
sixteenth of the grid are put on it; lengths tidied as note_len says; meter, tempo and key changes noted at the bar.
Reading is midilib.py's (tolerant of files mido refuses). Written by Claude Opus 5.5 agents (2026-11-19/20).
"""
import os, sys, json, re, shutil, bisect, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import midilib

NAMES = ["c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b"]
GRID_TOL = 0.06
GM_DRUM = {35: "k", 36: "k", 37: "s", 38: "s", 39: "s", 40: "s", 41: "t", 43: "t", 45: "t", 47: "t", 48: "t", 50: "t",
           42: "h", 44: "h", 46: "h", 49: "c", 52: "c", 55: "c", 57: "c", 51: "r", 53: "r", 59: "r"}
GM = ("piano,bright piano,electric grand,honky-tonk,e.piano,e.piano 2,harpsichord,clavinet,celesta,glockenspiel,"
      "music box,vibraphone,marimba,xylophone,tubular bells,dulcimer,drawbar organ,perc organ,rock organ,church organ,"
      "reed organ,accordion,harmonica,bandoneon,nylon guitar,steel guitar,jazz guitar,clean guitar,muted guitar,"
      "overdrive guitar,distortion guitar,guitar harmonics,acoustic bass,finger bass,pick bass,fretless bass,"
      "slap bass,slap bass 2,synth bass,synth bass 2,violin,viola,cello,contrabass,tremolo strings,pizzicato strings,"
      "harp,timpani,strings,slow strings,synth strings,synth strings 2,choir aahs,voice oohs,synth voice,"
      "orchestra hit,trumpet,trombone,tuba,muted trumpet,french horn,brass,synth brass,synth brass 2,soprano sax,"
      "alto sax,tenor sax,baritone sax,oboe,english horn,bassoon,clarinet,piccolo,flute,recorder,pan flute,"
      "blown bottle,shakuhachi,whistle,ocarina,square lead,saw lead,calliope lead,chiff lead,charang lead,voice lead,"
      "fifths lead,bass lead,new age pad,warm pad,polysynth pad,choir pad,bowed pad,metallic pad,halo pad,sweep pad,"
      "rain fx,soundtrack fx,crystal fx,atmosphere fx,brightness fx,goblins fx,echoes fx,sci-fi fx,sitar,banjo,"
      "shamisen,koto,kalimba,bagpipe,fiddle,shanai,tinkle bell,agogo,steel drums,woodblock,taiko,melodic tom,"
      "synth drum,reverse cymbal,fret noise,breath noise,seashore,bird tweet,telephone,helicopter,applause,gunshot").split(",")

GENERIC = re.compile(r"^(untitled|track ?\d*|ch(annel)? ?\d*|part ?\d*|new track|\d+|[^\w]*)$", re.I)
KEY_MAJ = {-7: "c-flat", -6: "g-flat", -5: "d-flat", -4: "a-flat", -3: "e-flat", -2: "b-flat", -1: "f", 0: "c", 1: "g",
           2: "d", 3: "a", 4: "e", 5: "b", 6: "f-sharp", 7: "c-sharp"}
KEY_MIN = {-7: "a-flat", -6: "e-flat", -5: "b-flat", -4: "f", -3: "c", -2: "g", -1: "d", 0: "a", 1: "e", 2: "b",
           3: "f-sharp", 4: "c-sharp", 5: "g-sharp", 6: "d-sharp", 7: "a-sharp"}


def pname(m):
    return NAMES[m % 12] + str(m // 12 - 1)


def fmt(x):
    if abs(x - round(x)) < GRID_TOL:
        return str(int(round(x)))
    return ("%.2f" % x).rstrip("0").rstrip(".")


def keyname(sf, mi):
    return "%s %s" % ((KEY_MIN if mi else KEY_MAJ).get(sf, "?"), "minor" if mi else "major")


def doubling(toks, others):
    """'=name' or '=name(-12)' when this bar's notes are another track's, same rhythm and lengths, a whole number of
    octaves apart (unison doublings and octave doublings are common in game MIDI and would otherwise repeat in full)."""
    for u, ot in others:
        if len(ot) != len(toks) or any(a[0] != b[0] or a[2] != b[2] or len(a[1]) != len(b[1]) for a, b in zip(toks, ot)):
            continue
        d = toks[0][1][0] - ot[0][1][0]
        if d % 12 == 0 and abs(d) <= 24 and all(tuple(p - d for p in a[1]) == b[1] for a, b in zip(toks, ot)):
            return "=%s" % u if d == 0 else "=%s(%+d)" % (u, d)
    return None


def note_len(L, gap, single):
    """A sounding length (sixteenths) as a reader wants it: a note held a little short of, or a little past, the next
    onset in its track is shown reaching it (sequencers' gate times and legato overlaps); one in a single-line track never
    reaches past it; other lengths are rounded to a sixteenth (a half above 2, a quarter or third below)."""
    if gap is not None:
        if 0.75 * gap <= L <= (10 ** 9 if single else 1.5) * gap:
            return gap
    if L >= 8:
        return float(round(L))
    if L >= 2:
        return round(L * 2) / 2
    return min((round(L * 4) / 4, round(L * 3) / 3), key=lambda x: (abs(x - L), x)) or 0.25


def find_shift(notes, tpb):
    """Ticks to add so that a file whose every note sits a fixed amount off the grid lands on it (0 if on grid)."""
    six = tpb / 4.0
    tol = max(1, tpb // 96)
    ons = [n[0] for n in notes]
    if not ons:
        return 0

    def on_grid(s, step):
        return sum(1 for o in ons if min((o + s) % step, step - (o + s) % step) <= tol)

    if on_grid(0, six) >= 0.5 * len(ons):
        return 0
    res = collections.Counter(int(o % six) for o in ons)
    r0, _ = max(((r, sum(res.get(x, 0) for x in range(r - tol, r + tol + 1))) for r in res), key=lambda kv: kv[1])
    if on_grid(-r0, six) < 0.5 * len(ons):
        return 0
    cands = [-r0, int(round(six)) - r0]
    return max(cands, key=lambda s: (on_grid(s, tpb), -abs(s)))


def build_bars(timesigs, tpb, end, pickup16=None):
    """-> list of (start_tick, num, den, length_ticks)."""
    ts = {}
    for t, n, d in timesigs:
        ts[t] = (n, d)
    if 0 not in ts:
        ts[0] = min(ts.items())[1] if ts and min(ts) <= tpb // 8 else (4, 4)
        for t in [t for t in ts if 0 < t <= tpb // 8]:
            del ts[t]
    changes = sorted(ts.items())
    bars = []
    t, ci = 0, 0
    num, den = changes[0][1]
    if pickup16:
        L = int(round(pickup16 * tpb / 4))
        bars.append((0, num, den, L))
        t = L
    while t <= end:
        while ci + 1 < len(changes) and changes[ci + 1][0] <= t:
            ci += 1
            num, den = changes[ci][1]
        L = int(round(num * tpb * 4 / den))
        nxt = changes[ci + 1][0] if ci + 1 < len(changes) else None
        if nxt is not None and t < nxt < t + L:
            L = nxt - t              # a meter change inside a bar ends that bar early
        bars.append((t, num, den, L))
        t += L
    return bars


def voice_names(m, meta):
    """Name each (track, channel) voice: the track's own name if it says something, else the instrument."""
    ren = meta.get("names", {})
    counts = collections.Counter((n[2], n[3]) for n in m["notes"])
    per_track = collections.Counter(tr for tr, ch in counts)
    names = {}
    pmd = meta.get("parts") == "pmd"

    def clean(s):
        s = re.sub(r"\s+", " ", s.strip().replace("　", " "))
        s = re.sub(r"^([A-Za-z_]+):[A-Za-z]*$", r"\1", s)      # LilyPond's "violinI:" and "up:tempoChanges"
        return s.replace(": ", " ")

    # a name several tracks share (often the song's title) says nothing about the part
    shared = collections.Counter(clean(m["tracks"][tr]["name"]) for tr in set(tr for tr, ch in counts))
    for tr, ch in sorted(counts):
        tname = clean(m["tracks"][tr]["name"])
        progs = m["programs"].get((tr, ch), [])
        prog = GM[progs[0][1]] if progs else "piano"
        if ch in m["drum_channels"]:
            base = "drums"
        elif pmd:
            p = tname.split("/")[0]
            base = ("fm " if p in "ABCDEF" else "ssg " if p in "GHI" else "adpcm " if p == "J" else "part ") + p
        elif tname and not GENERIC.match(tname) and per_track[tr] == 1 and len(tname) <= 40 and shared[tname] == 1:
            base = tname.lower() if tname.isascii() else tname
        else:
            base = prog
        base = ren.get(base, ren.get(tname, base))
        for pat, rep in meta.get("names_re", []):
            base = re.sub(pat, rep, base)
        # one word per name, so "=name" references stay single tokens for the tools that read scores
        names[(tr, ch)] = re.sub(r"[\s:=+/]+", "-", base.strip()).strip("-") or "part"
    # unique names, in file order
    seen = collections.Counter(v for k, v in names.items() if v != "drums")
    num = collections.Counter()
    for k in sorted(names):
        v = names[k]
        if v != "drums" and seen[v] > 1:
            num[v] += 1
            names[k] = v if num[v] == 1 else "%s-%d" % (v, num[v])
    return names


def main(mid_path, out_dir, meta=None):
    meta = meta or {}
    os.makedirs(out_dir, exist_ok=True)
    m = midilib.read(mid_path)
    tpb = m["tpb"]
    six = tpb / 4.0
    shift = meta.get("shift")
    if shift is None:
        shift = find_shift(m["notes"], tpb)
    notes = [(on + shift, off + shift, tr, ch, p, v) for on, off, tr, ch, p, v in m["notes"]]
    lo = min([n[0] for n in notes] + [0])
    if lo < 0:                                   # never let a shift push notes before the start
        notes = [(n[0] - lo, n[1] - lo) + n[2:] for n in notes]
        shift -= lo
    tempos = [(max(0, t + shift) if t else 0, b) for t, b in m["tempos"]] or [(0, 120.0)]
    timesigs = [(max(0, t + shift) if t else 0, n, d) for t, n, d in m["timesigs"]]
    keysigs = [(max(0, t + shift) if t else 0, sf, mi) for t, sf, mi in m["keysigs"]]
    # a file sequenced at double tempo (its quarter is the music's eighth) is read at half tempo, two of its bars to one
    tt0 = [t for t, b in tempos]
    note_bpm = sorted(tempos[max(0, bisect.bisect_right(tt0, n[0]) - 1)][1] for n in notes) or [120]
    scale = meta.get("tempo_scale") or (2 if note_bpm[len(note_bpm) // 2] >= 260 else 1)
    if scale != 1:
        tpb = int(tpb * scale)
        six = tpb / 4.0
        tempos = [(t, b / scale) for t, b in tempos]
    # onsets and ends within a tenth of a sixteenth of the grid (32nds and sixteenth triplets) are put on it:
    # sequencers' small offsets (flams, early doublings) would otherwise fill the score with 9.92s
    def snap(t):
        g = min((round(t / step) * step for step in (six / 2, six / 3)), key=lambda g: abs(g - t))
        return int(round(g)) if abs(g - t) <= six / 10 else t

    notes = [(snap(n[0]), max(snap(n[1]), snap(n[0]) + 1)) + n[2:] for n in notes]
    end = max([n[1] for n in notes] + [1])
    bars = build_bars(timesigs, tpb, end, meta.get("pickup"))
    starts = [b[0] for b in bars]
    first_no = 0 if meta.get("pickup") else 1

    def bar_of(t):
        return bisect.bisect_right(starts, t) - 1

    drop = set(meta.get("drop", []))
    names = voice_names(m, meta)
    order = [k for k in sorted(names) if names[k] not in drop]
    names = {k: names[k] for k in order}
    drums = {k for k in order if names[k] == "drums"}
    pitched = [k for k in order if k not in drums]

    # ---- pitched voices: per bar, onset groups, notes grouped by printed length
    by_voice = collections.defaultdict(list)
    for n in notes:
        k = (n[2], n[3])
        if k in names:
            by_voice[k].append(n)
    lines = collections.defaultdict(dict)
    counts = collections.Counter()
    for k in pitched:
        vn = sorted(by_voice[k])
        onsets = sorted(set(n[0] for n in vn))
        nxt = {o: (onsets[i + 1] if i + 1 < len(onsets) else None) for i, o in enumerate(onsets)}
        at = collections.defaultdict(set)
        for n in vn:
            at[n[0]].add(n[4])
        single = sum(1 for s in at.values() if len(s) > 1) < 0.1 * max(1, len(at))
        groups = collections.defaultdict(list)
        for on, off, tr, ch, p, v in vn:
            groups[on].append((p, note_len((off - on) / six, None if nxt[on] is None else (nxt[on] - on) / six, single)))
            counts[names[k]] += 1
        perbar = collections.defaultdict(list)
        for on in sorted(groups):
            bi = bar_of(on)
            pos = (on - starts[bi]) / six
            bylen = collections.defaultdict(list)
            for p, L in groups[on]:
                bylen[fmt(L)].append(p)
            for ls, ps in sorted(bylen.items(), key=lambda kv: min(kv[1])):
                perbar[bi].append((fmt(pos), tuple(sorted(set(ps))), ls))
        for bi, toks in perbar.items():
            lines[names[k]][bi] = tuple(toks)

    # ---- drums, one line as in the BMS scores
    drum_hits = collections.defaultdict(list)
    nd = 0
    ghost = meta.get("ghosts")
    for k in drums:
        for on, off, tr, ch, p, v in by_voice[k]:
            bi = bar_of(on)
            r = GM_DRUM.get(p, "p")
            if ghost and r == "s" and v < ghost:
                r = "g"
            drum_hits[bi].append(((on - starts[bi]) / six, r))
            nd += 1
    drum_lines = {}
    for bi, hl in drum_hits.items():
        nsteps = int(round(bars[bi][3] / six))
        if nsteps < 1 or any(abs(pos - round(pos)) > GRID_TOL for pos, _ in hl) or abs(bars[bi][3] / six - nsteps) > GRID_TOL:
            toks = []
            for pos, r in sorted(set((round(pos, 2), r) for pos, r in hl)):
                toks.append("%s %s" % (fmt(pos), r))
            drum_lines[bi] = " ".join(toks)
            continue
        rows = collections.OrderedDict((r, ["."] * nsteps) for r in "khrcp")
        for pos, r in hl:
            i = min(int(round(pos)), nsteps - 1)
            if r in "kstg":
                cur = rows["k"][i]
                rows["k"][i] = r if cur == "." else ("*" if cur != r else cur)
            else:
                rows[r][i] = "x" if r != "p" else "p"
        parts = []
        if any(c != "." for c in rows["k"]):
            parts.append("".join(rows["k"]))
        for r in "hrcp":
            if any(c != "." for c in rows[r]):
                parts.append("%s: %s" % (r, "".join(rows[r])))
        drum_lines[bi] = " | ".join(parts)

    # ---- tempo per bar: changes that last, at the bar where they happen
    def bpm_at(t):
        i = bisect.bisect_right([x[0] for x in tempos], t) - 1
        return tempos[max(0, i)][1]

    tempo_note = {}
    tt = [x[0] for x in tempos]
    many = len(tempos) > max(8, len(bars) / 2)
    last = None
    for bi, (s, num, den, L) in enumerate(bars):
        # time-weighted mean over the bar, so one-tick blips don't count
        pts = [s] + [t for t in tt if s < t < s + L] + [s + L]
        mean = sum(bpm_at(a) * (b - a) for a, b in zip(pts, pts[1:])) / max(1, L)
        if last is None:
            last = mean
            continue
        if abs(mean - last) / last >= (0.04 if many else 0.015):
            tempo_note[bi] = "bpm %s" % fmt(round(mean))
            last = mean
    base_bpm = round(bpm_at(starts[min(len(bars) - 1, bar_of(min(n[0] for n in notes)) if notes else 0)]))

    # ---- assemble
    used = sorted(set(bi for tl in lines.values() for bi in tl) | set(drum_lines))
    first, lastb = (used[0], used[-1]) if used else (0, 0)
    meter_count = collections.Counter("%d/%d" % b[1:3] for b in bars[first:lastb + 1])
    meter0 = meter_count.most_common(1)[0][0]
    meters = set(meter_count)
    vlist = [names[k] for k in pitched if counts[names[k]]]
    head = []
    head.append("# %s | %s | %s | %s BPM%s | %s%s | bars %d-%d | source: MIDI (%s)" % (
        meta.get("title") or os.path.splitext(os.path.basename(mid_path))[0], meta.get("slug", ""),
        meta.get("genre", "").upper(), fmt(base_bpm), " (changes at %d bars)" % len(tempo_note) if tempo_note else "",
        meter0, " (changes)" if len(meters) > 1 else "", first + first_no, lastb + first_no, meta.get("kind", "MIDI file")))
    head.append("# bar numbers count from %d at the file's start%s; positions in sixteenths from the bar's start (0-15 in 4/4, "
                "0-11 in 3/4 or 6/8), notes as pitch/length in sixteenths, pitch c4=middle C; %s; "
                "=N same as bar N of this track; =name the same notes as that track in this bar (=name(-12) an octave "
                "lower); chords low-to-high with +; BPM counts quarter notes"
                % (first_no, " (bar 0 is the pickup)" if first_no == 0 else "",
                   meta.get("pitch_note", "pitches exact (from MIDI)")))
    head.append("# tracks: " + " ".join("%s(%d)" % (v, counts[v]) for v in vlist) +
                (" | drums: %d hits (k=kick s=snare %st=tom h=hat r=ride c=crash p=perc)" % (nd, "g=ghost snare " if ghost else "")
                 if nd else ""))
    if meta.get("about"):
        head.append("# " + meta["about"])
    if shift:
        head.append("# timing: every event moved %+d ticks (%.3g of a beat) to sit on the grid, as the whole file was offset"
                    % (shift, shift / m["tpb"]))
    if scale != 1:
        head.append("# tempo: the file runs at %s BPM with bars half as long; read here at %s, each bar two of the file's"
                    % (fmt(base_bpm * scale), fmt(base_bpm)))
    if meta.get("keys") and keysigs:
        head.append("# key signature: " + keyname(*keysigs[0][1:]))
    marker_note = collections.defaultdict(list)
    if meta.get("markers"):
        for t, kind, txt in m["texts"]:
            if kind != "marker":
                continue
            txt = re.sub(r"metNote(Quarter|8th|Half|16th)Up", lambda mm: {"8th": "eighth"}.get(mm.group(1), mm.group(1).lower()), txt)
            txt = re.sub(r"\s+", " ", txt.replace('"', "'")).strip(" _")
            if not re.search(r"[A-Za-z]{2}", txt) or txt.lower() == "hidden text":
                continue
            if len(txt) > 70:
                txt = txt[:67].rstrip() + "..."
            bi = bar_of(max(0, t + shift))
            if '"%s"' % txt not in marker_note[bi]:
                marker_note[bi].append('"%s"' % txt)
    key_note = {}
    if meta.get("keys"):
        prev = keysigs[0][1:] if keysigs else None
        for t, sf, mi in keysigs[1:]:
            if (sf, mi) != prev:
                key_note.setdefault(bar_of(t), []).append("key " + keyname(sf, mi))
                prev = (sf, mi)
    out = head[:]
    seen = collections.defaultdict(dict)
    prev_meter = meter0
    for bi in range(first, lastb + 1):
        s, num, den, L = bars[bi]
        note = []
        mtr = "%d/%d" % (num, den)
        full = int(round(num * tpb * 4 / den))
        if mtr != prev_meter:
            note.append("time " + mtr)
            prev_meter = mtr
        if L != full:
            note.append("short bar: %s sixteenths" % fmt(L / six))
        if bi in tempo_note:
            note.append(tempo_note[bi])
        note += key_note.get(bi, [])
        note += marker_note.get(bi, [])
        rows, done = [], []
        for v in vlist:
            toks = lines[v].get(bi)
            if toks is None:
                continue
            prv = seen[v].get(toks)
            seen[v][toks] = bi + first_no
            if prv is not None:
                rows.append("%s: =%d" % (v, prv))
            else:
                ref = doubling(toks, [(u, lines[u][bi]) for u in done]) if len(toks) > 1 else None
                rows.append("%s: %s" % (v, ref or " ".join("%s %s/%s" % (pos, "+".join(map(pname, ps)), ls)
                                                         for pos, ps, ls in toks)))
            done.append(v)
        s_ = drum_lines.get(bi)
        if s_ is not None:
            prv = seen["drums"].get(s_)
            seen["drums"][s_] = bi + first_no
            rows.append("drums: %s" % ("=%d" % prv if prv is not None else s_))
        if not rows and not note:
            continue
        out.append("[%d]%s" % (bi + first_no, "  (" + ", ".join(note) + ")" if note else ""))
        out.extend(rows)
    text = "\n".join(out) + "\n"
    with open(os.path.join(out_dir, "score.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)
    if os.path.abspath(mid_path) != os.path.abspath(os.path.join(out_dir, "song.mid")):
        shutil.copyfile(mid_path, os.path.join(out_dir, "song.mid"))
    doc = dict(source="midi", file=os.path.basename(mid_path), tpb=tpb, shift=shift, meta=meta,
               tempos=tempos, timesigs=timesigs, keysigs=keysigs, bars=[list(b) for b in bars],
               voices=[dict(track=k[0], channel=k[1], name=names[k], drums=k in drums) for k in order],
               notes=[list(n) for n in notes if (n[2], n[3]) in names])
    with open(os.path.join(out_dir, "notes.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    return dict(chars=len(text), bars=(first + first_no, lastb + first_no), voices=vlist, drums=nd, shift=shift,
                tempo_changes=len(tempo_note), meters=sorted(meters))


def cli(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="A MIDI file (or a folder of them) as a compact text score.")
    ap.add_argument("src", help="a .mid file, or a folder of them")
    ap.add_argument("out", help="output folder (one subfolder per file when src is a folder)")
    ap.add_argument("--meta", help="JSON file of options (keys as in the module docstring)")
    ap.add_argument("--title")
    ap.add_argument("--genre", help="a word for the header's third field")
    ap.add_argument("--about", help="one line of context printed in the header")
    ap.add_argument("--pickup", type=float, help="length of a pickup bar 0, in sixteenths")
    ap.add_argument("--keys", action="store_true", help="print the file's key signatures (trust them as the editor's)")
    ap.add_argument("--markers", action="store_true", help="print the file's marker texts at their bar")
    ap.add_argument("--tempo-scale", type=float, help="2 reads the file at half its tempo, two bars to one")
    ap.add_argument("--ghosts", type=int, help="snare hits below this velocity print as g (ghost notes)")
    ap.add_argument("--drop", action="append", default=[], help="a voice name to leave out (repeatable)")
    a = ap.parse_args(argv)
    meta = json.load(open(a.meta, encoding="utf-8")) if a.meta else {}
    for k in ("title", "genre", "about", "pickup", "tempo_scale", "ghosts"):
        if getattr(a, k) is not None:
            meta[k] = getattr(a, k)
    for k in ("keys", "markers"):
        if getattr(a, k):
            meta[k] = True
    if a.drop:
        meta["drop"] = list(meta.get("drop", [])) + a.drop
    if os.path.isdir(a.src):
        files = sorted(f for f in os.listdir(a.src) if f.lower().endswith((".mid", ".midi")))
        for f in files:
            stem = os.path.splitext(f)[0]
            try:
                r = main(os.path.join(a.src, f), os.path.join(a.out, stem), dict(meta, slug=meta.get("slug", stem)))
                print(stem, r)
            except Exception as ex:                       # one bad file shouldn't stop a folder
                print(stem, "FAILED", type(ex).__name__, ex)
    else:
        print(main(a.src, a.out, meta))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cli()
