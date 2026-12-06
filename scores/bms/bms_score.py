"""bms_score.py <notes.json> <out.txt> [slug]: the compact text score of one BMS chart (format: ../FORMAT.md), from
the notes.json bms_to_notes.py wrote. Normally run through bms_convert.py.

Pitches come from keysound names where they give one, else from the audio detection bms_to_notes stored in
notes.json ("detect"), with '?' on low-confidence notes. Drum roles come from names (kick, snare, hat ...), else from
the sound's brightness and length. Long backing-audio files aren't transcribed; the header says which bars they cover.
Also writes score_stats.json beside the score (counts of events by pitch source).
Built by Claude Sonnet 5.5 agents (2026-11-18), as score_text.py.
"""
import os, sys, json, re, math, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bmslib as B
import keysound_pitch as K

NAMES = ["c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b"]
GRID_TOL = 0.06
MAX_LEN16 = 32
BACKING_SEC = 12.0
FX_RE = re.compile(r"fx|sfx|noise|riser|sweep|vocal|voice|choir|speech|vox|sample|reverse|rev_|impact|atmos|ambien", re.I)


def pname(m):
    return NAMES[m % 12] + str(m // 12 - 1)


def fmt(x):
    if abs(x - round(x)) < GRID_TOL:
        return str(int(round(x)))
    return ("%.2f" % x).rstrip("0").rstrip(".")


# ---------------------------------------------------------------- drum roles
GM = {35: "k", 36: "k", 37: "s", 38: "s", 39: "s", 40: "s", 41: "t", 43: "t", 45: "t", 47: "t", 48: "t", 50: "t",
      42: "h", 44: "h", 46: "h", 49: "c", 52: "c", 55: "c", 57: "c", 51: "r", 53: "r", 59: "r"}


def drum_role_by_name(group, pitch):
    g = group.lower()
    if re.search(r"(?<![a-z])(dr )?(amen|break|fill|loop|filter)|break", g):
        return "brk"
    if re.search(r"kick|bass_?drum|(?<![a-z])bd(?![a-z])", g):
        return "k"
    if re.search(r"snare|clap|rim|(?<![a-z])sd(?![a-z])", g):
        return "s"
    if re.search(r"hi_?hat|hat|(?<![a-z])hh(?![a-z])", g):
        return "h"
    if "ride" in g:
        return "r"
    if re.search(r"crash|cym", g):
        return "c"
    if re.search(r"(?<![a-z])tom", g):
        return "t"
    if "drum" in g and pitch is not None:
        return GM.get(pitch, "p")
    return "p"


def drum_role_by_sound(d):
    cent, sec = d.get("cent", 2000), d.get("sound_sec", d.get("dur", 0.2))
    if cent < 600 and sec < 0.7:
        return "k"
    if cent > 6500:
        return "c" if sec > 0.5 else "h"
    if cent > 2200:
        return "s" if sec < 0.5 else "c"
    return "p"


# ---------------------------------------------------------------- event interpretation
def stem_digits(file):
    m = re.findall(r"(\d+)", os.path.splitext(os.path.basename(file.replace("\\", "/")))[0])
    return m[-1].lstrip("0") or "0" if m else ""


class Hit:
    __slots__ = ("beat", "measure", "pos16", "notes", "len16", "kind", "src", "role", "slice", "track")


def unsure_note(d, midi, rel_score):
    f0 = 440.0 * 2 ** ((midi - 69) / 12.0)
    if d.get("dur", 1) * f0 < 6:          # fewer than six cycles of the note in the slice
        return True
    if d.get("tonal", 1) < 0.75 or rel_score < 0.5:
        return True
    return False


OCTFIX = {}


def interpret(ev, d, stats):
    """-> ('drum', role) | ('notes', [(midi, unsure)], src) | ('phrase', [(t_sec, [(midi, unsure)])]) | ('backing',) | ('drop', why)"""
    name_drum = B.DRUM_RE.search(ev["group"]) is not None
    if name_drum:
        return ("drum", drum_role_by_name(ev["group"], ev["pitch"]))
    if ev["pitch"] is not None:
        return ("notes", [(ev["pitch"] + OCTFIX.get(ev["group"], 0), False)], "named")
    kind = d.get("kind")
    sec = d.get("sound_sec", d.get("dur", 0))
    if ev["group"] in ("bgm", "backing", "bg") or (ev.get("audio_sec") or 0) >= BACKING_SEC:
        return ("backing",)
    if ev["pcs"]:
        det = []
        if kind in ("note", "chord", "phrase", "unpitched"):
            det = d.get("pitches") or d.get("alt_pitches") or []
        notes, src = [], "named"
        ref = sorted(det)[len(det) // 2] if det else 60
        for pc in dict.fromkeys(ev["pcs"]):
            cand = [p for p in det if p % 12 == pc]
            if cand:
                notes.append((min(cand), False))
            else:
                # place the missing pitch class near the detected register, flagged
                base = ref - (ref % 12) + pc
                if abs(base + 12 - ref) < abs(base - ref):
                    base += 12
                notes.append((base, True))
                src = "named+guess"
        return ("notes", sorted(notes), src)
    tonal_name = re.search(r"bass|sub|lead|pad|string|piano|pluck|bell|harp|organ|synth|violin|guitar|vln|st", ev["group"], re.I) and not re.search(r"bass_?drum", ev["group"], re.I)
    unp = kind == "unpitched" or (kind in ("note", "chord", "phrase") and not tonal_name and K.unpitched_rule(d))
    if unp or kind in (None, "silent", "missing", "error"):
        if unp and not FX_RE.search(ev["group"]) and (sec < 0.9 or d.get("cent", 0) > 4500):
            return ("drum", drum_role_by_sound(d))
        return ("drop", "unpitched effect")
    if kind == "phrase" and d.get("seq"):
        seq = []
        for t, ps in d["seq"]:
            seq.append((t, [(p, True) for p in ps]))
        return ("phrase", seq)
    rel = d.get("scores") or [1.0]
    ps = d.get("pitches") or []
    out = []
    if kind == "note" or len(ps) == 1:
        out = [(ps[0], unsure_note(d, ps[0], 1.0))] if ps else []
    else:
        for p in ps:
            out.append((p, unsure_note(d, p, 0.5)))
        if d.get("scores"):  # scores are in order of salience, pitches sorted: recompute relative strengths is not stored
            pass
    if not out:
        return ("drop", "no pitch")
    return ("notes", out, "det_unsure" if any(u for _, u in out) else "det")


# ---------------------------------------------------------------- main
def main(notes_path, out_path, slug=None):
    doc = json.load(open(notes_path, encoding="utf-8"))
    slug = slug or os.path.basename(os.path.dirname(os.path.abspath(notes_path)))
    events, detect = doc["events"], doc.get("detect", {})
    mlen = {int(k): v for k, v in doc["measure_lengths"].items()}
    tempos = sorted((t["beat"], t["bpm"]) for t in doc["bpm_map"])
    stops = doc.get("stops", [])

    def bpm_at(beat):
        b = tempos[0][1]
        for tb, tv in tempos:
            if tb <= beat + 1e-9:
                b = tv
        return b

    # groups whose names are consistently off by whole octaves from what the audio sounds: follow the audio
    votes = collections.defaultdict(dict)
    for ev in events:
        d = detect.get(ev["file"], {})
        if ev["pitch"] is not None and not B.DRUM_RE.search(ev["group"]) and d.get("kind") in ("note", "chord", "phrase"):
            near = [p for p in d.get("pitches", []) if (p - ev["pitch"]) % 12 == 0]
            votes[ev["group"]][ev["file"]] = (min(near, key=lambda p: abs(p - ev["pitch"])) - ev["pitch"]) if near else None
    octfix = {}
    for g, v in votes.items():
        voted = [x for x in v.values() if x is not None]
        if len(v) >= 5 and len(voted) >= 0.6 * len(v):
            top, n = collections.Counter(voted).most_common(1)[0]
            if top != 0 and n >= 0.8 * len(voted):
                octfix[g] = top
    OCTFIX.clear()
    OCTFIX.update(octfix)
    stats = collections.Counter()
    hits = []
    dropped = collections.Counter()
    merged = collections.defaultdict(set)
    backing = collections.defaultdict(lambda: [None, None])
    for ev in events:
        d = detect.get(ev["file"], {})
        r = interpret(ev, d, stats)
        tr = ev["group"]
        m = ev["measure"]
        L = mlen.get(m, 1.0)
        pos16 = ev["pos"] * 16 * L
        bpm = bpm_at(ev["beat"])
        if r[0] == "backing":
            nm = os.path.splitext(os.path.basename(ev["file"].replace("\\", "/")))[0]
            bars = (ev.get("audio_sec") or 0) * bpm / 60.0 / 4.0
            b = backing[nm]
            b[0] = m if b[0] is None else min(b[0], m)
            b[1] = max(b[1] or 0, m + max(1, int(math.ceil(bars))) - 1)
            stats["backing_events"] += 1
            continue
        if r[0] == "drop":
            dropped[r[1]] += 1
            stats["dropped"] += 1
            continue
        if r[0] == "drum":
            h = Hit()
            h.beat, h.measure, h.pos16, h.role, h.kind = ev["beat"], m, pos16, r[1], "drum"
            h.slice = stem_digits(ev["file"]) if r[1] == "brk" else ""
            h.notes = h.len16 = None
            h.track = "drums"
            stats["drum_named" if B.DRUM_RE.search(ev["group"]) else "drum_guessed"] += 1
            hits.append(h)
            continue
        # pitched
        stem = os.path.splitext(os.path.basename(ev["file"].replace("\\", "/")))[0]
        toks = stem.split("_")
        idx = next((i for i, x in enumerate(toks) if x.isdigit()), None)
        if idx:
            merged[tr].add("_".join(toks[:idx + 1] if idx + 1 < len(toks) else toks[:idx]))
        if ev["length_beats"]:
            len16 = ev["length_beats"] * 4
        else:
            sec = d.get("sound_sec") or ev.get("audio_sec")
            len16 = None if not sec else max(1, round(sec * bpm / 60.0 * 4))
        if r[0] == "phrase":
            stats["phrase_events"] += 1
            for t, ps in r[1]:
                h = Hit()
                bt = ev["beat"] + t * bpm / 60.0
                h.beat, h.measure, h.pos16 = bt, m, pos16 + round(t * bpm / 60.0 * 16) / 4.0
                h.beat = ev["beat"] + (h.pos16 - pos16) / 4.0
                h.notes, h.len16, h.kind, h.src, h.role, h.slice, h.track = ps, None, "phrase", "phrase", None, "", tr
                hits.append(h)
            continue
        h = Hit()
        h.beat, h.measure, h.pos16 = ev["beat"], m, pos16
        h.notes, h.len16, h.kind, h.src, h.role, h.slice, h.track = r[1], len16, "note", r[2], None, "", tr
        stats[{"named": "named", "named+guess": "named_partly_guessed", "det": "det_confident",
               "det_unsure": "det_uncertain"}[r[2]]] += 1
        hits.append(h)

    # phrase hits can cross a bar line: renormalise measure/pos16
    starts = {}
    b = 0.0
    last_m = max([e["measure"] for e in events] + [0])
    for mm in range(0, last_m + 2):
        starts[mm] = b
        b += 4.0 * mlen.get(mm, 1.0)
    for h in hits:
        while h.measure + 1 in starts and h.beat >= starts[h.measure + 1] - 1e-6:
            h.measure += 1
        h.pos16 = (h.beat - starts[h.measure]) * 4.0

    # merge small tracks: fewer than 1.5% of pitched hits go to "other" when there are many tracks
    pitched = [h for h in hits if h.kind != "drum"]
    cnt = collections.Counter(h.track for h in pitched)
    total = sum(cnt.values()) or 1
    ntracks = len(cnt)
    small = {t for t, n in cnt.items() if ntracks > 12 and n < 0.015 * total}
    for h in pitched:
        if h.track in small:
            h.track = "other"
    if small:
        merged["other"] = set(small)
    cnt = collections.Counter(h.track for h in pitched)

    # per track, per measure: merge simultaneous hits into chords
    bytrack = collections.defaultdict(lambda: collections.defaultdict(list))
    for h in pitched:
        bytrack[h.track][h.measure].append(h)
    track_lines = collections.defaultdict(dict)  # track -> measure -> string
    for tr, bars in bytrack.items():
        # single-line track? (rarely more than one note at the same moment)
        allh = [h for bl in bars.values() for h in bl]
        pos_groups = collections.defaultdict(list)
        for h in allh:
            pos_groups[(h.measure, round(h.pos16, 1))].append(h)
        multi = sum(1 for g in pos_groups.values() if len(set(n for h in g for n, _ in h.notes)) > 1)
        single_line = multi < 0.1 * max(1, len(pos_groups))
        for m, bl in bars.items():
            groups = collections.defaultdict(list)
            for h in bl:
                groups[round(h.pos16, 1)].append(h)
            items = sorted(groups.items())
            toks = []
            for i, (p, g) in enumerate(items):
                notes = {}
                for h in g:
                    for n, u in h.notes:
                        notes[n] = notes.get(n, True) and u if n in notes else u
                ln = [h.len16 for h in g if h.len16]
                length = max(ln) if ln else None
                if length is not None and single_line and i + 1 < len(items):
                    length = min(length, max(1, items[i + 1][0] - p))
                if length is not None:
                    length = min(length, MAX_LEN16)
                ns = "+".join(pname(n) + ("?" if u else "") for n, u in sorted(notes.items()))
                toks.append("%s %s%s" % (fmt(g[0].pos16 if len(g) == 1 else p), ns, "/" + fmt(length) if length else ""))
            track_lines[tr][m] = " ".join(toks)

    # drums
    drum_bars = collections.defaultdict(list)
    for h in hits:
        if h.kind == "drum":
            drum_bars[h.measure].append(h)
    drum_lines = {}
    for m, bl in drum_bars.items():
        nsteps = max(1, int(round(16 * mlen.get(m, 1.0))))
        fine = any(abs(h.pos16 - round(h.pos16)) > GRID_TOL for h in bl if h.role != "brk")
        if fine:
            toks = []
            seen_t = set()
            for h in sorted(bl, key=lambda h: (h.pos16, h.role)):
                t = "%s %s%s" % (fmt(h.pos16), h.role, h.slice if h.role == "brk" else "")
                if t not in seen_t:
                    seen_t.add(t)
                    toks.append(t)
            drum_lines[m] = " ".join(toks)
            continue
        rows = collections.OrderedDict((r, ["."] * nsteps) for r in "kstphrc")
        brk = []
        for h in bl:
            if h.role == "brk":
                brk.append("%s brk%s" % (fmt(h.pos16), h.slice))
                continue
            i = int(round(h.pos16))
            if i >= nsteps:
                i = nsteps - 1
            ch = h.role if h.role in "kst" else "x"
            row = rows[h.role if h.role in "phrc" else "k"]
            if h.role in "kst":
                # kick, snare and toms share one row
                cur = rows["k"][i]
                rows["k"][i] = h.role if cur == "." else ("*" if cur != h.role else cur)
            else:
                row[i] = "x" if h.role != "p" else "p"
        parts = []
        if any(c != "." for c in rows["k"]):
            parts.append("".join(rows["k"]))
        for r in "hrcp":
            if any(c != "." for c in rows[r]):
                parts.append("%s: %s" % (r, "".join(rows[r])))
        if brk:
            parts.append("brk: " + " ".join(brk))
        drum_lines[m] = " | ".join(parts)

    # --- assemble text
    h0 = doc["header"]
    last_bar = max(list(drum_lines) + [m for tl in track_lines.values() for m in tl] + [0])
    first_bar = min(list(drum_lines) + [m for tl in track_lines.values() for m in tl] + [last_bar])
    order = sorted(track_lines, key=lambda t: -cnt[t])
    tr_desc = " ".join("%s(%d)" % (t, cnt[t]) for t in order)
    nd = sum(len(v) for v in drum_bars.values())
    base_bpm = tempos[0][1]
    bpm_changes = [(b_, v_) for b_, v_ in tempos[1:]]
    lines = []
    lines.append("# %s | %s | %s | %s BPM%s | 4/4%s | bars %d-%d | source: BMS (%s)" % (
        (h0.get("TITLE") or slug), slug, (h0.get("GENRE") or "").upper(), fmt(base_bpm),
        (" (changes at %d points)" % len(bpm_changes)) if bpm_changes else "",
        " (some bars differ)" if any(abs(v - 1.0) > 1e-6 for v in mlen.values()) else "",
        first_bar, last_bar, doc.get("chart", "")))
    lines.append("# bar numbers are the chart's; positions in sixteenths of a 4/4 bar (0-15), notes as pitch/length in sixteenths, "
                 "pitch c4=middle C; '?' = pitch from audio, low confidence; =N same as bar N of this track; chords low-to-high with +")
    lines.append("# tracks: " + tr_desc + (" | drums: %d hits (k=kick s=snare t=tom h=hat r=ride c=crash p=perc brk=break slice)" % nd if nd else ""))
    if octfix:
        lines.append("# names off by whole octaves from the audio, audio followed: " + " ".join("%s%+d" % kv for kv in octfix.items()))
    mg = ["%s{%s}" % (t, ",".join(sorted(v))) for t, v in merged.items() if 1 < len(v) <= 6 and t in cnt and t != "other"]
    if mg:
        lines.append("# merged variants within a track: " + " ".join(mg[:12]))
    if backing:
        lines.append("# backing audio not transcribed: " + ", ".join(
            "%s bars %d-%d" % (n, a, b_) for n, (a, b_) in sorted(backing.items(), key=lambda kv: kv[1][0])))
    srcs = [("named", stats["named"]), ("named+guessed pitch classes", stats["named_partly_guessed"]),
            ("detected", stats["det_confident"]), ("detected-uncertain", stats["det_uncertain"]),
            ("phrase", stats["phrase_events"]), ("drum events", stats["drum_named"] + stats["drum_guessed"]),
            ("dropped", stats["dropped"])]
    lines.append("# events by pitch source: " + ", ".join("%s %d" % kv for kv in srcs) +
                 (" | dropped (no pitch, no drum role): " + ", ".join("%s %d" % kv for kv in dropped.items()) if dropped else ""))

    tempo_by_bar = {}
    for tb, tv in bpm_changes:
        mm = max([k for k, v in starts.items() if v <= tb + 1e-6] + [0])
        tempo_by_bar.setdefault(mm, []).append("bpm %s%s" % (fmt(tv), "" if abs(starts[mm] - tb) < 1e-6 else " from %s" % fmt((tb - starts[mm]) * 4)))
    for sp in stops:
        mm = max([k for k, v in starts.items() if v <= sp["beat"] + 1e-6] + [0])
        tempo_by_bar.setdefault(mm, []).append("stop %s beat at %s" % (fmt(sp["beats"]), fmt((sp["beat"] - starts[mm]) * 4)))

    seen = collections.defaultdict(dict)  # track -> {line string: last bar}
    for m in range(first_bar, last_bar + 1):
        note = []
        if m in mlen and abs(mlen[m] - 1.0) > 1e-6:
            note.append("%s/4 bar" % fmt(4 * mlen[m]))
        note += tempo_by_bar.get(m, [])
        rows = []
        for t in order:
            s = track_lines[t].get(m)
            if s is None:
                continue
            prev = seen[t].get(s)
            seen[t][s] = m
            rows.append("%s: %s" % (t, "=%d" % prev if prev is not None else s))
        s = drum_lines.get(m)
        if s is not None:
            prev = seen["drums"].get(s)
            seen["drums"][s] = m
            rows.append("drums: %s" % ("=%d" % prev if prev is not None else s))
        if not rows and not note:
            continue
        lines.append("[%d]%s" % (m, "  (" + ", ".join(note) + ")" if note else ""))
        lines.extend(rows)
    text = "\n".join(lines) + "\n"
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(text)
    summ = dict(slug=slug, chars=len(text), events=len(events), **{k: v for k, v in stats.items()},
                dropped_reasons=dict(dropped), tracks=dict(cnt))
    json.dump(summ, open(os.path.join(os.path.dirname(os.path.abspath(out_path)), "score_stats.json"), "w", encoding="utf-8"), indent=0)
    print(slug, len(text), "chars", dict(stats))


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Text score of one BMS chart from bms_to_notes.py's notes.json.")
    ap.add_argument("notes_json")
    ap.add_argument("out_txt")
    ap.add_argument("slug", nargs="?")
    a = ap.parse_args()
    main(a.notes_json, a.out_txt, a.slug)
