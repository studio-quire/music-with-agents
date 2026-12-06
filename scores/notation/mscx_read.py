"""mscx_read.py: a MuseScore file (.mscx, formats 2.06, 3.01 and 3.02, as in the OpenScore Lieder corpus) read into a
music21 Score without MuseScore, so notation_score.py can take it like any MusicXML. Written by a Claude Opus 5.5 agent
(2026-11-20) for the song genres.

  python -I mscx_read.py <file.mscx> [out.musicxml]     summary, and optionally the score written as MusicXML
  python -I mscx_read.py <file.mscx> --check <file.mxl>  notes and lyrics against MuseScore's own export

songs.py uses it for .mscx files; score(path) gives a music21 Score for anything else.

What is read: every staff as its own part (a piano's two staves as '<part> 1' and '<part> 2'), notes with ties, tuplets
and grace notes, chords, rests, voices, sung text with verse numbers and syllables, meters, key signatures, tempo marks,
dynamics and staff text, trills, mordents, turns, fermatas and arpeggios; repeat barlines, voltas, D.C./D.S. jumps
and their markers (so music21 can play repeats out). Pitches are MuseScore's own (sounding, ottava lines included).
Not read: slurs, articulation other than the ornaments above, hairpins, pedalling, fingering, layout.
"""
import os, sys, re, fractions, warnings
import xml.etree.ElementTree as ET
warnings.filterwarnings("ignore")

DUR = {"long": 16, "breve": 8, "whole": 4, "half": 2, "quarter": 1, "eighth": 0.5, "16th": 0.25, "32nd": 0.125,
       "64th": 0.0625, "128th": 0.03125, "256th": 0.015625}
ORN = {"ornamentTrill": "Trill", "trill": "Trill", "ornamentMordent": "Mordent", "mordent": "Mordent",
       "ornamentShortTrill": "InvertedMordent", "ornamentMordentInverted": "InvertedMordent", "prall": "InvertedMordent",
       "ornamentTurn": "Turn", "turn": "Turn", "ornamentTurnInverted": "InvertedTurn", "reverseturn": "InvertedTurn",
       "ornamentTrillPrall": "Trill", "ornamentPrallMordent": "InvertedMordent"}
GRACE = ("acciaccatura", "appoggiatura", "grace4", "grace16", "grace32", "grace8after", "grace16after", "grace32after")


def frac(s):
    """'3/8' or element with z/n attributes -> Fraction of a whole note."""
    if s is None:
        return None
    if not isinstance(s, str):
        if s.get("z"):
            return fractions.Fraction(int(s.get("z")), int(s.get("n")))
        s = (s.text or "").strip()
    if not s:
        return None
    a, _, b = s.partition("/")
    return fractions.Fraction(int(a), int(b or 1))


def text_of(el):
    """An element's text with MuseScore's markup removed; a lyrics elision symbol becomes '‿'."""
    if el is None:
        return ""
    out = []

    def walk(e):
        if e.tag == "sym":
            if (e.text or "").startswith("lyricsElision"):
                out.append("‿")
            elif e.text in ("segno", "coda", "codaSquare"):
                pass
        else:
            if e.text:
                out.append(e.text)
            for c in e:
                walk(c)
        if e is not el and e.tail:
            out.append(e.tail)
    walk(el)
    return re.sub(r"\s+", " ", "".join(out)).strip()


class Ev:
    __slots__ = ("pos", "dur", "kind", "pitches", "ties", "lyrics", "orn", "voice", "grace", "tied_from")

    def __init__(self, **kw):
        self.lyrics, self.orn, self.ties, self.pitches = [], [], [], []
        self.grace, self.tied_from = None, []
        for k, v in kw.items():
            setattr(self, k, v)


def read(path):
    """-> dict(parts=[...], measures=[...], meta) in quarter notes. Each part: name, events (Ev), texts [(pos, text)],
    dynamics [(pos, value)]. Each measure: start, length, timesig, keysig, repeats, voltas, jumps, markers."""
    root = ET.parse(path).getroot()
    version = root.get("version", "3")
    sc = root.find("Score")
    div = int(sc.findtext("Division") or 480)
    meta = {"version": version}
    for t in sc.iter("metaTag"):
        if t.text:
            meta[t.get("name")] = t.text
    staff_part = {}
    parts_info = []
    for pi, P in enumerate(sc.findall("Part")):
        ids = [int(s.get("id")) for s in P.findall("Staff")]
        name = P.findtext("trackName") or (P.find("Instrument") is not None and P.find("Instrument").findtext("longName")) or "part %d" % (pi + 1)
        parts_info.append((name.strip(), ids))
        for k, i in enumerate(ids):
            staff_part[i] = (name.strip(), k, len(ids))
    staves = [s for s in sc.findall("Staff") if s.find("Measure") is not None]
    for s in staves:                       # titles from the first staff's frames
        for vb in s.findall("VBox"):
            for t in vb.findall("Text"):
                st = t.findtext("style") or ""
                meta.setdefault("frame " + st, text_of(t.find("text")))
    out_parts, measures = [], None
    for si, S in enumerate(staves):
        sid = int(S.get("id"))
        pname, k, n = staff_part.get(sid, ("staff %d" % sid, 0, 1))
        name = pname if n == 1 else "%s %d" % (pname, k + 1)
        evs, texts, dyns, tempos = [], [], [], []
        ms = []
        cur_ts = (4, 4)
        start = fractions.Fraction(0)
        mlist = [m for m in S if m.tag in ("Measure", "multiMeasureRest")]
        voltas_open = {}
        for mi, M in enumerate(mlist):
            info = dict(start=start, timesig=None, keysig=None, start_repeat=False, end_repeat=None, voltas=[],
                        jumps=[], markers=[])
            if M.find("startRepeat") is not None:
                info["start_repeat"] = True
            if M.find("endRepeat") is not None:
                info["end_repeat"] = int(M.findtext("endRepeat") or 2)
            # the meter is needed before the length: look for a TimeSig at the measure's start
            ts_el = next((e for e in M.iter("TimeSig")), None)
            if ts_el is not None:
                cur_ts = (int(ts_el.findtext("sigN")), int(ts_el.findtext("sigD")))
                info["timesig"] = cur_ts
            nominal = fractions.Fraction(cur_ts[0], cur_ts[1]) * 4
            length = frac(M.get("len")) * 4 if M.get("len") else nominal
            info["length"] = length
            info["nominal"] = nominal
            for j in M.iter("Jump"):
                info["jumps"].append((j.findtext("jumpTo") or "", j.findtext("playUntil") or "",
                                      j.findtext("continueAt") or "", text_of(j.find("text"))))
            for mk in M.iter("Marker"):
                info["markers"].append(mk.findtext("label") or "")
            # 3.x puts the music in <voice> elements; 2.06 straight in the measure with <track> and <tick>
            voices = M.findall("voice")
            seqs = [(vi, list(v)) for vi, v in enumerate(voices)] if voices else [(None, list(M))]
            for vi, seq in seqs:
                pos = start
                tup = []                       # stack of ratios (3.x)
                tup_ids = {}                   # 2.06 tuplet id -> ratio
                pend_grace = []
                pend_orn = []
                for el in seq:
                    tag = el.tag
                    if tag == "tick":          # 2.06: absolute position in ticks
                        pos = fractions.Fraction(int(el.text), div)
                        continue
                    if tag == "location" and voices:
                        f = frac(el.findtext("fractions") or "0") or 0
                        pos += f * 4 + int(el.findtext("measures") or 0) * nominal
                        continue
                    if tag == "Tuplet":
                        r = fractions.Fraction(int(el.findtext("normalNotes")), int(el.findtext("actualNotes")))
                        if el.get("id") is not None:
                            tup_ids[el.get("id")] = r
                        else:
                            tup.append(r)
                        continue
                    if tag == "endTuplet":
                        if tup:
                            tup.pop()
                        continue
                    if tag == "TimeSig" or tag == "KeySig":
                        if tag == "KeySig" and pos == start and info["keysig"] is None:
                            acc = el.findtext("accidental")
                            if acc is None:
                                acc = el.findtext("concertKey")
                            if acc is not None:
                                info["keysig"] = (int(acc), el.findtext("mode"))
                        continue
                    if tag == "Tempo":
                        t = el.findtext("tempo")
                        words = text_of(el.find("text"))
                        words = re.sub(r"^\s*[=\d.\s()]*$", "", words)
                        words = re.sub(r"\(?\s*‿?\s*=\s*c?a?\.?\s*\d+\s*\)?", "", words).strip(" ()")
                        if t:
                            tempos.append((pos, float(t) * 60, words))
                        continue
                    if tag == "Dynamic":
                        st = el.findtext("subtype") or text_of(el.find("text"))
                        if st:
                            dyns.append((pos, st))
                        continue
                    if tag in ("StaffText", "SystemText", "Expression", "RehearsalMark"):
                        t = text_of(el.find("text"))
                        if t:
                            texts.append((pos, t))
                        continue
                    if tag == "Fermata":
                        pend_orn.append("Fermata")
                        continue
                    if tag == "Spanner" and el.get("type") == "Volta" and el.find("Volta") is not None:
                        nums = [int(x) for x in re.findall(r"\d+", el.find("Volta").findtext("endings") or "1")]
                        nxt = el.find("next/location")
                        span = int(nxt.findtext("measures") or 1) if nxt is not None else 1
                        if nxt is not None and frac(nxt.findtext("fractions") or "0"):
                            span += 1
                        info["voltas"].append((nums, max(1, span)))
                        continue
                    if tag == "Volta":         # 2.06
                        nums = [int(x) for x in re.findall(r"\d+", el.findtext("endings") or "1")]
                        voltas_open[el.get("id")] = (mi, nums)
                        continue
                    if tag == "endSpanner" and el.get("id") in voltas_open:
                        m0, nums = voltas_open.pop(el.get("id"))
                        last = mi - 1 if pos == start else mi
                        ms[m0]["voltas"].append((nums, max(1, last - m0 + 1))) if m0 < len(ms) else \
                            info["voltas"].append((nums, max(1, last - m0 + 1)))
                        continue
                    if tag not in ("Chord", "Rest"):
                        continue
                    voice = vi if vi is not None else int(el.findtext("track") or 0) % 4
                    dt = el.findtext("durationType") or "quarter"
                    dur_el = el.find("duration")
                    if dt == "measure":
                        d = (frac(dur_el) * 4) if dur_el is not None else length
                    elif dur_el is not None and tag == "Chord":
                        d = frac(dur_el) * 4                    # two-note tremolo: the sounding length
                    else:
                        d = fractions.Fraction(DUR.get(dt, 1)).limit_denominator(1024)
                        dots = int(el.findtext("dots") or 0)
                        d = d * (2 - fractions.Fraction(1, 2 ** dots))
                    for r in tup:
                        d *= r
                    tid = el.findtext("Tuplet")
                    if tid is not None and tid in tup_ids:
                        d *= tup_ids[tid]
                    is_grace = tag == "Chord" and any(el.find(g) is not None for g in GRACE)
                    if tag == "Rest":
                        if pend_orn:
                            pend_orn = []
                        evs.append(Ev(pos=pos, dur=d, kind="rest", voice=voice))
                        pos += d
                        continue
                    pitches, ties, tied_from = [], [], []
                    for N in el.findall("Note"):
                        p = N.findtext("pitch")
                        if p is None:
                            continue
                        pitches.append(int(p))
                        sp = [s for s in N.findall("Spanner") if s.get("type") == "Tie"]
                        starts = N.find("Tie") is not None or any(s.find("next") is not None for s in sp)
                        ends = N.find("endSpanner") is not None or any(s.find("prev") is not None for s in sp)
                        ties.append(starts)
                        tied_from.append(ends)
                    if not pitches:
                        pos += 0 if is_grace else d
                        continue
                    orn = list(pend_orn)
                    pend_orn = []
                    for a in el.findall("Articulation"):
                        st = a.findtext("subtype") or ""
                        if st in ORN:
                            orn.append(ORN[st])
                        elif "fermata" in st.lower():
                            orn.append("Fermata")
                    if el.find("Arpeggio") is not None:
                        orn.append("ArpeggioMark")
                    if is_grace:
                        after = any(el.find(g) is not None for g in GRACE if g.endswith("after"))
                        if after and evs:
                            pass                        # trailing grace notes: dropped (rare)
                        else:
                            pend_grace.append(pitches)
                        continue
                    lyr = []
                    for L in el.findall("Lyrics"):
                        t = text_of(L.find("text"))
                        if not t:
                            continue
                        no = int(L.findtext("no") or 0) + 1
                        lyr.append((no, t, L.findtext("syllabic") or "single"))
                    evs.append(Ev(pos=pos, dur=d, kind="chord", pitches=pitches, ties=ties, tied_from=tied_from,
                                  lyrics=lyr, orn=orn, voice=voice, grace=pend_grace or None))
                    pend_grace = []
                    pos += d
            ms.append(info)
            start += length
        out_parts.append(dict(name=name, part=pname, staff=k, events=evs, texts=texts, dynamics=dyns, tempos=tempos))
        if measures is None:
            measures = ms
        else:                                  # repeats and voltas may sit on any staff: gather them
            for a, b in zip(measures, ms):
                a["start_repeat"] = a["start_repeat"] or b["start_repeat"]
                a["end_repeat"] = a["end_repeat"] or b["end_repeat"]
                for v in b["voltas"]:
                    if v not in a["voltas"]:
                        a["voltas"].append(v)
                for j in b["jumps"]:
                    if j not in a["jumps"]:
                        a["jumps"].append(j)
                for mk in b["markers"]:
                    if mk not in a["markers"]:
                        a["markers"].append(mk)
                if a["keysig"] is None and b["keysig"] is not None:
                    a["keysig"] = b["keysig"]
    return dict(parts=out_parts, measures=measures or [], meta=meta, parts_info=parts_info)


def to_music21(d):
    """The read file as a music21 Score: one Part per staff, Measures with voices, repeats as music21 objects."""
    from music21 import stream, note, chord, meter, key, tempo, dynamics, expressions, bar, spanner, repeat, tie
    from music21 import duration as m21dur
    sc = stream.Score()
    M = d["measures"]
    nums = []
    n = 0
    for i, m in enumerate(M):
        if i == 0 and m["length"] < m["nominal"] and len(M) > 1:
            nums.append(0)
            continue
        n += 1
        nums.append(n)
    for pi, P in enumerate(d["parts"]):
        part = stream.Part()
        part.partName = P["name"]
        part.id = "P%d" % (pi + 1)
        mobjs = []
        for i, m in enumerate(M):
            mo = stream.Measure(number=nums[i])
            if m["timesig"]:
                mo.timeSignature = meter.TimeSignature("%d/%d" % m["timesig"])
            if m["keysig"]:
                sh, mode = m["keysig"]
                ks = key.KeySignature(sh)
                if mode in ("major", "minor"):
                    ks = ks.asKey(mode)
                mo.keySignature = ks
            if m["start_repeat"]:
                mo.leftBarline = bar.Repeat(direction="start")
            if m["end_repeat"]:
                mo.rightBarline = bar.Repeat(direction="end", times=m["end_repeat"] if m["end_repeat"] > 2 else None)
            if pi == 0:
                for mk in m["markers"]:
                    obj = {"segno": repeat.Segno, "varsegno": repeat.Segno, "fine": repeat.Fine, "coda": repeat.Coda,
                           "codab": repeat.Coda, "varcoda": repeat.Coda}.get(mk.lower())
                    if obj:
                        mo.insert(0, obj())
                for to, until, cont, words in m["jumps"]:
                    cls = {("start", "end"): repeat.DaCapo, ("start", "fine"): repeat.DaCapoAlFine,
                           ("start", "coda"): repeat.DaCapoAlCoda, ("segno", "end"): repeat.DalSegno,
                           ("segno", "fine"): repeat.DalSegnoAlFine, ("segno", "coda"): repeat.DalSegnoAlCoda
                           }.get((to.lower(), until.lower()))
                    if cls:
                        mo.insert(m["length"], cls())
            mobjs.append(mo)
        # events into measures, voice by voice; ties fixed by pitch along each voice
        by_voice = {}
        for e in P["events"]:
            by_voice.setdefault(e.voice, []).append(e)
        starts = [m["start"] for m in M]
        import bisect
        for v, evs in sorted(by_voice.items()):
            evs.sort(key=lambda e: e.pos)
            open_ties = {}
            vobjs = {}
            for e in evs:
                mi = max(0, bisect.bisect_right(starts, e.pos) - 1)
                off = float(e.pos - M[mi]["start"])
                if e.kind == "rest":
                    obj = note.Rest(quarterLength=float(e.dur))
                    obj.style.hideObjectOnPrint = True
                else:
                    ns = []
                    for p, t_start, t_end in zip(e.pitches, e.ties, e.tied_from):
                        nn = note.Note(p)
                        if t_end and p in open_ties:
                            nn.tie = tie.Tie("continue" if t_start else "stop")
                        elif t_start:
                            nn.tie = tie.Tie("start")
                        if t_start:
                            open_ties[p] = True
                        else:
                            open_ties.pop(p, None)
                        ns.append(nn)
                    obj = ns[0] if len(ns) == 1 else chord.Chord(ns)
                    obj.duration = m21dur.Duration(float(e.dur))
                    for no, t, syl in e.lyrics:
                        obj.addLyric(t, lyricNumber=no)
                        obj.lyrics[-1].syllabic = syl if syl in ("begin", "middle", "end", "single") else "single"
                    for o in e.orn:
                        obj.expressions.append(getattr(expressions, o)() if o != "Fermata" else expressions.Fermata())
                vo = vobjs.get(mi)
                if vo is None:
                    vo = vobjs[mi] = stream.Voice(id=str(v + 1))
                if e.kind == "chord" and e.grace:
                    for gp in e.grace:
                        g = (note.Note(gp[0]) if len(gp) == 1 else chord.Chord(gp)).getGrace()
                        vo.insert(off, g)
                vo.insert(off, obj)
            for mi, vo in vobjs.items():
                mobjs[mi].insert(0, vo)
        for pos, bpm, words in P["tempos"]:
            mi = max(0, bisect.bisect_right(starts, pos) - 1)
            mm = tempo.MetronomeMark(number=round(bpm, 2), text=words or None)
            mobjs[mi].insert(float(pos - M[mi]["start"]), mm)
        for pos, val in P["dynamics"]:
            mi = max(0, bisect.bisect_right(starts, pos) - 1)
            try:
                mobjs[mi].insert(float(pos - M[mi]["start"]), dynamics.Dynamic(val))
            except Exception:
                pass
        for pos, t in P["texts"]:
            mi = max(0, bisect.bisect_right(starts, pos) - 1)
            mobjs[mi].insert(float(pos - M[mi]["start"]), expressions.TextExpression(t))
        for i, mo in enumerate(mobjs):
            part.insert(float(M[i]["start"]), mo)
            if mo.duration.quarterLength != float(M[i]["length"]):
                mo.duration = m21dur.Duration(float(M[i]["length"]))
        for i, m in enumerate(M):
            for nums_v, span in m["voltas"]:
                ms_ = mobjs[i:i + span]
                rb = spanner.RepeatBracket(ms_, number=",".join(str(x) for x in nums_v))
                part.insert(0, rb)
        sc.insert(0, part)
    return sc


def score(path):
    return to_music21(read(path))


def check(mscx, mxl):
    """Our reading against MuseScore's own MusicXML export of the same file: notes (onset, pitch, length) per staff,
    and sung syllables, both before repeats are played out."""
    import music21
    a = score(mscx)
    b = music21.converter.parse(mxl)
    res = []
    pa, pb = list(a.parts), list(b.parts)
    for i, (x, y) in enumerate(zip(pa, pb)):
        def notes(p):
            p = p.stripTies(matchByPitch=True)
            out = set()
            for n in p.recurse().notes:
                if n.duration.isGrace or type(n).__name__ in ("ChordSymbol", "NoChord"):
                    continue
                o = round(float(n.getOffsetInHierarchy(p)), 3)
                for q in n.pitches:
                    out.add((o, q.midi, round(float(n.duration.quarterLength), 3)))
            return out

        def lyr(p):
            return [l.text for n in p.recurse().notes for l in n.lyrics]
        na, nb = notes(x), notes(y)
        la, lb = lyr(x), lyr(y)
        res.append(dict(part=x.partName, ours=len(na), theirs=len(nb), both=len(na & nb),
                        only_ours=sorted(na - nb)[:5], only_theirs=sorted(nb - na)[:5],
                        lyrics_same=la == lb, lyrics=(len(la), len(lb)),
                        lyr_diff=[(u, v) for u, v in zip(la, lb) if u != v][:5]))
    return dict(parts=(len(pa), len(pb)), detail=res)


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Read a MuseScore .mscx file without MuseScore.")
    ap.add_argument("mscx")
    ap.add_argument("out", nargs="?", help="write the score as MusicXML here")
    ap.add_argument("--check", metavar="MXL", help="compare notes and lyrics with MuseScore's own export of the file")
    a = ap.parse_args()
    if a.check:
        import json
        print(json.dumps(check(a.mscx, a.check), ensure_ascii=False, default=str, indent=1))
        sys.exit()
    d = read(a.mscx)
    print(d["meta"].get("version"), [(p["name"], len(p["events"])) for p in d["parts"]], len(d["measures"]), "measures")
    if a.out:
        score(a.mscx).write("musicxml", a.out)
