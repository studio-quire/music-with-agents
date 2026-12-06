"""mod_score.py: tracker modules (MOD, S3M, XM, IT) as compact text scores (the format in ../FORMAT.md).

  python -I mod_score.py <module> <out dir> [options]            one module, files straight into <out dir>
  python -I mod_score.py <module or folder> [...] <out dir>       several: a subfolder per module, named from its file

Writes score.txt, notes.json (every note as played and what each sample was taken to be, for other tools), song.mid
(the score's notes as MIDI, drums on channel 10) and words.md (the words the module carries: title, song message,
instrument and sample names). convert(path, out_dir, meta) does one module from Python.

meta (a dict, or --meta file.json; the flags set the same keys):
  title, artist  printed in the header (default: the module's own title field)
  slug, genre    the header's second and third fields (slug defaults to one made from the file name)
  about          one line of context printed in the header
  rows_per_beat  set the grid by hand where the automatic choice reads the piece at half or double time
  beats_per_bar  bars of this many beats instead of the 4 (or 3) chosen from the pattern length
  files          {"<file name>": {any of the keys above}}: per-module settings for a batch run

How a module becomes a score:
- modplay.py plays the order list as a tracker would (jumps, breaks, pattern loops and delays, speed and tempo), so
  bars come in the order heard; each new playing of a pattern starts a new bar, and the score marks it "(pattern N)".
- Rows become sixteenths: rows per beat from the module's own highlight setting where it has a non-default one, else
  from a steady kick (one every N rows, if that gives 70-200 BPM), else the number that puts the tempo between 75 and
  195 BPM (4 when it can). Bars are four beats unless the patterns' length says three.
- A note's pitch is the written note moved by its sample's tuning: modsamples.py measures what each sample sounds at
  its own rate, so a sample recorded a fifth off its written note is printed where it sounds. The module's overall
  detuning from A440 is taken out first. Samples with no pitch found keep their written note, marked '?'.
- Arpeggio (one channel cycling through a chord each tick) is printed as the chord it cycles; a sampled chord as its
  chord on each note; tone portamento and slides that settle are printed at the pitch they reach.
- Drums are one line as in the other scores; a drum loop played from slices is "brk@n": the loop played from its
  n-th sixteenth (at the song's tempo and the loop's playback rate).
- Instruments (XM, IT) or samples (MOD, S3M) are the tracks, merged across channels. Their names are the composer's
  where the name looks like a label; names used for text (greetings, credits) become i07 / s07.
"""
import collections
import json
import math
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "midi"))
import modlib  # noqa: E402
import modplay  # noqa: E402
import modsamples  # noqa: E402
from midi_score import note_len, doubling, fmt, pname, GRID_TOL  # noqa: E402

GM_OF = {"k": 36, "s": 38, "h": 42, "c": 49, "r": 51, "t": 45, "p": 56, "g": 37}
# interval class -> weight in the harmony check: doublings count for, semitone clashes against; thirds, fourths,
# fifths and sixths count nothing, as moving a part by a fifth keeps most of a diatonic tune's notes in the key
CONS = np.array([1.0, -1.0, -0.2, 0.0, 0.0, 0.0, -0.4, 0.0, 0.0, 0.0, -0.2, -1.0])
LABEL_WORDS = re.compile(r"\b(by|of|the|and|thanx|thanks|greet|greets|greetings|hi|to|from|for|composed|music|made|"
                         r"written|track|song|tune|remix|copyright|\(c\)|www|http|mail|e-mail|enjoy|contact|call|"
                         r"finished|version|use|played|feel|free|this|was|is|are|you|me|my|we|our|done|in|on|at|"
                         r"19\d\d|20\d\d)\b", re.I)


# ---------------------------------------------------------------- pieces of the reading

def global_tuning(S):
    """The module's common detuning (semitones, -0.5..0.5), the uses-weighted circular mean of the confident
    samples' fractional pitches."""
    v = 0j
    for r in S.values():
        if r.get("role") in ("pitched", "chord") and r.get("native") is not None and r["conf"] >= 0.5:
            fr = r["native"] - round(r["native"])
            v += r["uses"] * complex(math.cos(2 * math.pi * fr), math.sin(2 * math.pi * fr))
    return math.atan2(v.imag, v.real) / (2 * math.pi) if abs(v) > 0 else 0.0


def sounding(n, S, shift):
    """Sorted MIDI pitches a note sounds (arpeggio and chord samples spread out)."""
    r = S[n["smp"]]
    base = n["note"] + shift[n["smp"]] + int(round(n["bend"]))
    ch = r["chord"] if r["role"] == "chord" else [0]
    return sorted({base + a + c for a in n["arp"] for c in ch if 0 <= base + a + c < 128})


def harmony_fit(notes, S, shift, nrows):
    """For each pitched sample: consonance of its notes with everything else sounding, if moved by k semitones
    (k = 0..11). Returns {sample: dict(best, margin, score0, weight)}. A best of 0 means the measured tuning fits
    the harmony around it better than any other pitch class would."""
    smps = sorted({n["smp"] for n in notes if S[n["smp"]]["role"] in ("pitched", "chord")})
    if len(smps) < 2:
        return {}
    idx = {s: i for i, s in enumerate(smps)}
    P = np.zeros((len(smps), nrows + 1, 12), np.float32)
    for n in notes:
        if n["smp"] not in idx:
            continue
        pcs = {p % 12 for p in sounding(n, S, shift)}
        a, b = n["g0"], min(n["g1"], nrows)
        r = int(a)
        while r < b and r <= nrows:
            ov = min(b, r + 1) - max(a, r)
            if ov > 0:
                for pc in pcs:
                    P[idx[n["smp"]], r, pc] += ov
            r += 1
    total = P.sum(axis=0)
    # Z[r, q] = sum over pc' of Y[r, pc'] * CONS[(q - pc') % 12], computed per sample as total minus own
    W = np.array([[CONS[(q - p) % 12] for q in range(12)] for p in range(12)], np.float32)   # W[p, q]
    out = {}
    for s, i in idx.items():
        X = P[i]
        Y = total - X
        if X.sum() < 4 or Y.sum() < 4:
            continue
        Z = Y @ W
        sc = np.array([float(np.sum(X * np.roll(Z, -k, axis=1))) for k in range(12)])
        norm = float(np.sum(X.sum(axis=1) * Y.sum(axis=1))) + 1e-9
        sc /= norm
        best = int(np.argmax(sc))
        out[s] = dict(best=best, margin=float(sc[best] - sc[0]), score0=float(sc[0]),
                      second=float(np.sort(sc)[-2]), weight=float(X.sum()))
    return out


def find_echoes(notes, S, shift):
    """Tracker echo: a channel repeating another channel's notes a fixed number of rows later (1-12), same pitch
    class, more quietly. Returns (set of note indices that are echoes, [descriptions]). Only a channel whose notes
    are mostly such repeats counts, and only the repeating notes are dropped."""
    bych = collections.defaultdict(list)
    for i, n in enumerate(notes):
        if S[n["smp"]].get("role") in ("pitched", "chord") and abs(n["g0"] - round(n["g0"])) < 1e-6:
            bych[n["ch"]].append(i)
    def code(i, d=0, t=0):
        return (int(round(notes[i]["g0"])) - d) * 512 + notes[i]["note"] + shift[notes[i]["smp"]] - t + 128

    codes = {ch: np.array([code(i) for i in ix], np.int64) for ch, ix in bych.items()}
    vols = {ch: dict(zip(codes[ch].tolist(), [notes[i]["vol"] for i in ix])) for ch, ix in bych.items()}
    drop, desc = set(), []
    for b, ixb in bych.items():
        if len(ixb) < 16:
            continue
        best = None
        for a in bych:
            if a == b or len(bych[a]) < 8:
                continue
            for d in range(1, 13):
                for t in (0, 12, -12, 24, -24):
                    shifted = codes[b] - (d * 512 + t)
                    hit = np.isin(shifted, codes[a])
                    k = int(hit.sum())
                    if k >= 0.6 * len(ixb) and (best is None or k > best[4]):
                        best = (a, d, t, hit, k)
        if best:
            a, d, t, hit, _ = best
            hits = [i for i, h in zip(ixb, hit) if h]
            va = [vols[a][c] for c in (codes[b][hit] - (d * 512 + t)).tolist()]
            vb = [notes[i]["vol"] for i in hits]
            if sum(vb) < sum(va):
                drop.update(hits)
                desc.append("channel %d repeats channel %d %d rows later%s, more quietly (%d notes)" % (
                    b + 1, a + 1, d, {0: "", 12: " an octave up", -12: " an octave down", 24: " two octaves up",
                                      -24: " two octaves down"}[t], len(hits)))
    return drop, desc


def choose_meter(m, rows, kicks=(), rpb=None, beats=None):
    """(rows per beat, rows per bar, why). The module's own highlight where it set one; else a steady kick (one
    every N rows, N giving 70-200 BPM) sets the beat; else the rows per beat putting the tempo in 75-195 BPM. Only
    beat lengths whose four-beat (or three-beat) bar fits the usual pattern length are considered. rpb and beats,
    where given, are a person's call and stand."""
    secs = sorted(r["ticks"] * 2.5 / r["tempo"] for r in rows) or [0.12]
    row_sec = secs[len(secs) // 2]
    hl = m.highlight and m.highlight != (4, 16) and m.highlight[0] > 0 and m.highlight[1] % m.highlight[0] == 0
    if rpb:
        why = "rows per beat set by hand"
    elif hl and not beats:
        return m.highlight[0], m.highlight[1], "the module's own beat and bar highlight"
    elif hl:
        rpb, why = m.highlight[0], "the module's own beat highlight"
    else:
        plen = collections.Counter(len(m.patterns[p]) for p in m.orders if p < len(m.patterns)).most_common(1)
        plen = plen[0][0] if plen else 64
        prefs = [c for c in (4, 8, 2, 6, 3, 12, 16, 1) if plen % (4 * c) == 0 or plen % (3 * c) == 0 or 4 * c > plen]
        iv = collections.Counter(int(round(b - a)) for a, b in zip(kicks, kicks[1:]) if b - a >= 1)
        if iv:
            k, n = iv.most_common(1)[0]
            if n >= 0.5 * sum(iv.values()) and k in prefs and 70 <= 60.0 / (k * row_sec) <= 200:
                rpb, why = k, "a kick every %d rows taken as the beat" % k
        if rpb is None:
            for c in prefs:
                if 75 <= 60.0 / (c * row_sec) < 195:
                    rpb = c
                    break
            if rpb is None:
                rpb = min(prefs, key=lambda c: abs(math.log(60.0 / (c * row_sec) / 130.0)))
            why = "rows per beat chosen to put the tempo at %s BPM" % fmt(round(60.0 / (rpb * row_sec)))
    if beats:
        return rpb, beats * rpb, why + "; %d beats to a bar set by hand" % beats
    lens = collections.Counter()
    cur, n = None, 0
    for r in rows:
        if r["inst"] != cur:
            if n:
                lens[n] += 1
            cur, n = r["inst"], 0
        n += 1
    if n:
        lens[n] += 1
    common = lens.most_common(1)[0][0] if lens else 64
    beats = 4
    if common % (4 * rpb) and common % (3 * rpb) == 0:
        beats = 3
    return rpb, beats * rpb, why


def make_bars(rows, bar_rows):
    """[(first played row, rows in bar, starts a pattern playing)] with a new bar at each pattern playing."""
    bars = []
    i = 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j]["inst"] == rows[i]["inst"]:
            j += 1
        k = i
        while k < j:
            bars.append((k, min(bar_rows, j - k), k == i))
            k += bar_rows
        i = j
    return bars


INSTR_WORDS = re.compile(r"bass|lead|piano|string|strng|pad\b|choir|flute|guitar|gtr|organ|brass|synth|saw|square|"
                         r"sine|pluck|bell|arp|chord|stab|violin|cello|horn|trumpet|clav|marimba|vibra|oboe|clarinet|"
                         r"rhodes|harp|sax|voice|vox|kick|snare|hat|drum|perc|tom\b|cymb|crash|ride|clap|lead|key", re.I)


def clean_name(name, strict=False):
    """A track name from an instrument or sample name, or None if the name reads as text rather than a label.
    strict: only names that say what instrument they are (for modules whose names are mostly text)."""
    t = name.strip().strip("-_.:=*#~ ")
    if not t or len(re.findall(r"[A-Za-z]", t)) < 2:
        return None
    if strict and not INSTR_WORDS.search(t):
        return None
    if re.search(r"[A-Za-z]{2,}[.+&][A-Za-z]{2,}", t) and not INSTR_WORDS.search(t):
        return None                               # scene handles and greetings: "handle.grp", "ann+lee"
    words = t.split()
    if len(words) > 3 or len(t) > 22 or LABEL_WORDS.search(t) and len(words) > 1 or re.search(r"[@/\\]|\(c\)|:$", t):
        return None
    s = re.sub(r"[^\w#+.-]+", "-", t.lower()).strip("-.")
    s = re.sub(r"-{2,}", "-", s)
    return s or None


def names_are_text(m):
    """True when the module's instrument / sample names are mostly used for words (credits, greetings, a message)."""
    names = [x.name for x in (m.instruments or m.samples) if x.name.strip()]
    if not names:
        return False
    texty = sum(1 for n in names if clean_name(n) is None or LABEL_WORDS.search(n) or len(n.split()) >= 3)
    return texty >= 0.3 * len(names)


# ---------------------------------------------------------------- the score

def convert(path, out_dir, meta=None):
    meta = meta or {}
    os.makedirs(out_dir, exist_ok=True)
    m = modlib.read(path)
    w = modplay.walk(m)
    rows, notes = w["rows"], w["notes"]
    S = modsamples.analyse(m, notes)
    tune = global_tuning(S)
    shift = {}
    for si, r in S.items():
        if r.get("role") in ("pitched", "chord") and r.get("native") is not None:
            shift[si] = int(round(r["native"] - tune)) - 60
        else:
            shift[si] = 0
    fit = harmony_fit(notes, S, shift, len(rows))
    unsure = set()
    moved = {}
    # The detector's pitch stands where it found one clear pitch. Where it found none, or several in one sample, the
    # harmony check is the second opinion: the note keeps a '?' unless the two agree, and is moved to the pitch class
    # that fits the other parts where that one fits clearly better. An unnamed chord sample whose reading clashes
    # with the parts around it is printed as its root alone, marked.
    for si, r in S.items():
        if r.get("role") not in ("pitched", "chord"):
            continue
        f = fit.get(si)
        disagree = f is not None and f["best"] != 0 and f["margin"] > 0.1
        if r["role"] == "chord" and not r.get("named") and disagree:
            r.update(role="pitched", chord=None, several=True, why=r["why"] + "; clashed with the other parts, root kept")
        if r["conf"] < 0.5 or (r.get("several") and not (f and f["best"] == 0)):
            unsure.add(si)
            if f and f["best"] and f["margin"] > (0.05 if r["conf"] < 0.5 else 0.1):
                k = f["best"] if f["best"] <= 6 else f["best"] - 12
                moved[si] = k
                shift[si] += k
    kicks = sorted(n["g0"] for n in notes if S[n["smp"]].get("role") == "drum" and S[n["smp"]]["drum"] == "k"
                   and abs(n["g0"] - round(n["g0"])) < 1e-6)
    rpb, bar_rows, meter_why = choose_meter(m, rows, kicks, meta.get("rows_per_beat"), meta.get("beats_per_bar"))
    six = 4.0 / rpb                                    # sixteenths per row
    bars = make_bars(rows, bar_rows)
    starts = [b[0] for b in bars]
    full16 = bar_rows * six

    def where(g):
        bi = max(0, min(len(bars) - 1, int(np.searchsorted(starts, g + 1e-9, side="right")) - 1))
        return bi, (g - bars[bi][0]) * six

    echo_drop, echo_desc = find_echoes(notes, S, shift)

    # ---- tracks: one per instrument (XM, IT) or sample (MOD, S3M), merged across channels, except that an instrument
    # played on several channels in registers more than an octave apart (a chip square wave as bass and as lead) is
    # split into -low / -high tracks
    strict = names_are_text(m)
    keyname = {}
    by_key_ch = collections.defaultdict(lambda: collections.defaultdict(list))
    for i, n in enumerate(notes):
        r = S[n["smp"]]
        if r["role"] not in ("pitched", "chord") or i in echo_drop:
            continue
        key = ("i", n["ins"]) if m.instruments else ("s", n["smp"])
        ps = sounding(n, S, shift)
        if ps:
            by_key_ch[key][n["ch"]].append(ps[0])
        if key not in keyname:
            if key[0] == "i":
                nm = m.instruments[key[1] - 1].name if 1 <= key[1] <= len(m.instruments) else ""
                nm2 = m.samples[n["smp"]].name
                base = clean_name(nm, strict) or clean_name(nm2, strict) or "i%02d" % key[1]
            else:
                base = clean_name(m.samples[key[1]].name, strict) or "s%02d" % (key[1] + 1)
            keyname[key] = base
    seen = collections.Counter()
    for key in sorted(keyname, key=lambda k: k[1]):
        b = keyname[key]
        seen[b] += 1
        if seen[b] > 1:
            keyname[key] = "%s-%d" % (b, seen[b])
    part_of = {}                                    # (key, channel) -> track name
    for key, chs in by_key_ch.items():
        meds = sorted((float(np.median(v)), ch, len(v)) for ch, v in chs.items())
        groups = [[meds[0]]]
        for x in meds[1:]:
            if x[0] - groups[-1][-1][0] > 12:
                groups.append([x])
            else:
                groups[-1].append(x)
        total = sum(x[2] for x in meds)
        while len(groups) > 1:                    # a register group with few notes joins its neighbour
            small = min(range(len(groups)), key=lambda i: sum(x[2] for x in groups[i]))
            if sum(x[2] for x in groups[small]) >= max(16, 0.15 * total):
                break
            other = small - 1 if small > 0 else small + 1
            groups[min(small, other)] = groups[min(small, other)] + groups[max(small, other)]
            del groups[max(small, other)]
        sfx = {1: [""], 2: ["-low", "-high"], 3: ["-low", "-mid", "-high"]}.get(len(groups),
                                                                               ["-%d" % (i + 1) for i in range(len(groups))])
        for g, s in zip(groups, sfx):
            for _, ch, _ in g:
                part_of[(key, ch)] = keyname[key] + s
    track_of_smp = {}
    pitched = collections.defaultdict(list)       # track -> [(g0, g1, pitches, unsure)]
    drum_hits = collections.defaultdict(list)     # bar -> [(pos16, letter)]
    brk_hits = collections.defaultdict(list)
    other = collections.defaultdict(list)         # sample -> [bar]
    counts = collections.Counter()
    arp_counts = collections.Counter()
    glide_count = 0
    nd = 0
    n_unsure = 0
    for i, n in enumerate(notes):
        if i in echo_drop:
            continue
        r = S[n["smp"]]
        bi, pos = where(n["g0"])
        if r["role"] in ("pitched", "chord"):
            key = ("i", n["ins"]) if m.instruments else ("s", n["smp"])
            ps = sounding(n, S, shift)
            if not ps:
                continue
            tn = part_of.get((key, n["ch"]), keyname[key])
            track_of_smp.setdefault(n["smp"], collections.Counter())[keyname[key]] += 1
            pitched[tn].append((n["g0"], n["g1"], tuple(ps), n["smp"] in unsure))
            counts[tn] += 1
            n_unsure += n["smp"] in unsure
            if len(n["arp"]) > 1:
                arp_counts[tn] += 1
            glide_count += n["glide"]
        elif r["role"] == "drum":
            drum_hits[bi].append((pos, r["drum"]))
            nd += 1
        elif r["role"] == "break":
            rate = m.samples[n["smp"]].c5speed * 2 ** ((n["note"] - 60) / 12.0)
            i = min(int(n["g0"]), len(rows) - 1)
            sixteenth_sec = rows[i]["ticks"] * 2.5 / rows[i]["tempo"] / six
            sl = n["offset"] / rate / sixteenth_sec
            brk_hits[bi].append((pos, "brk@%s" % fmt(round(sl * 2) / 2)))
        elif r["role"] == "other":
            other[n["smp"]].append(bi)

    # per track, bar -> tokens
    lines = collections.defaultdict(dict)
    order = sorted(pitched, key=lambda t: -counts[t])
    for tn in order:
        evs = sorted(pitched[tn])
        onsets = sorted({e[0] for e in evs})
        nxt = {o: (onsets[i + 1] if i + 1 < len(onsets) else None) for i, o in enumerate(onsets)}
        at = collections.Counter(e[0] for e in evs)
        single = sum(1 for e in evs if len(e[2]) > 1 or at[e[0]] > 1) < 0.1 * max(1, len(evs))
        groups = collections.defaultdict(list)
        for g0, g1, ps, uns in evs:
            L = (g1 - g0) * six
            gap = None if nxt[g0] is None else (nxt[g0] - g0) * six
            groups[g0].append((ps, note_len(L, gap, single), uns))
        perbar = collections.defaultdict(list)
        for g0 in sorted(groups):
            bi, pos = where(g0)
            bylen = collections.defaultdict(set)
            uns_any = False
            for ps, L, uns in groups[g0]:
                bylen[fmt(L)].update(ps)
                uns_any |= uns
            for ls, ps in sorted(bylen.items(), key=lambda kv: min(kv[1])):
                perbar[bi].append((fmt(round(pos * 4) / 4 if abs(pos - round(pos * 4) / 4) < 0.02 else pos),
                                   tuple(sorted(ps)), ls, uns_any))
        for bi, toks in perbar.items():
            lines[tn][bi] = tuple(toks)

    # drums: one line per bar as the other scores have it
    drum_lines = {}
    for bi in sorted(set(drum_hits) | set(brk_hits)):
        hl = drum_hits.get(bi, [])
        nsteps = int(round(bars[bi][1] * six))
        parts = []
        if hl:
            if any(abs(p - round(p)) > GRID_TOL for p, _ in hl) or abs(bars[bi][1] * six - nsteps) > GRID_TOL:
                parts.append(" ".join("%s %s" % (fmt(round(p, 2)), r) for p, r in sorted(set((round(p, 2), r) for p, r in hl))))
            else:
                rws = collections.OrderedDict((r, ["."] * nsteps) for r in "khrcp")
                for p, r in hl:
                    i = min(int(round(p)), nsteps - 1)
                    if r in "kst":
                        cur = rws["k"][i]
                        rws["k"][i] = r if cur == "." else ("*" if cur != r else cur)
                    else:
                        rws[r][i] = "x" if r != "p" else "p"
                if any(c != "." for c in rws["k"]):
                    parts.append("".join(rws["k"]))
                for r in "hrcp":
                    if any(c != "." for c in rws[r]):
                        parts.append("%s: %s" % (r, "".join(rws[r])))
        if brk_hits.get(bi):
            parts.append("brk: " + " ".join("%s %s" % (fmt(round(p, 2)), t) for p, t in sorted(brk_hits[bi])))
        drum_lines[bi] = " | ".join(parts)

    # tempo per bar, and swing
    def bar_bpm(bi):
        a, n, _ = bars[bi]
        sec = sum(rows[k]["ticks"] * 2.5 / rows[k]["tempo"] for k in range(a, a + n))
        return 60.0 * n / (rpb * sec) if sec else 0
    # the header gives the commonest bar tempo; a bar notes "bpm N" where the tempo moves from the last one stated
    base_bpm = collections.Counter(round(bar_bpm(i)) for i in range(len(bars))).most_common(1)[0][0] if bars else 0
    tempo_note = {}
    last = base_bpm or 120
    for bi in range(len(bars)):
        b = bar_bpm(bi)
        if b and abs(b - last) / last >= 0.015:
            tempo_note[bi] = "bpm %s" % fmt(round(b))
            last = b
    swing = collections.Counter()
    for a, n, _ in bars:
        tk = [rows[k]["ticks"] for k in range(a, a + n)]
        if len(tk) >= 4 and len(set(tk[0::2])) == 1 and len(set(tk[1::2])) == 1 and tk[0] != tk[1]:
            swing["%d:%d" % (tk[0], tk[1])] += 1
    pat_note = {bi: "pattern %d" % rows[b[0]]["pattern"] for bi, b in enumerate(bars) if b[2]}

    # ---- assemble
    used = sorted(set(bi for tl in lines.values() for bi in tl) | set(drum_lines))
    first, lastb = (used[0], used[-1]) if used else (0, 0)
    beats = bar_rows // rpb
    meter = "%d/4" % beats
    title = meta.get("title") or m.title.strip() or os.path.splitext(os.path.basename(path))[0]
    head = ["# %s | %s | %s | %s BPM%s | %s | bars %d-%d | source: tracker module (%s, %s)" % (
        title + (" by %s" % meta["artist"] if meta.get("artist") else ""), meta.get("slug", ""),
        meta.get("genre", "").upper(), fmt(base_bpm), " (changes at %d bars)" % len(tempo_note) if tempo_note else "",
        meter, first + 1, lastb + 1, m.fmt.upper(), os.path.basename(path))]
    head.append("# bar numbers count from 1 at the song's start, in the order the module plays (repeats played out); "
                "positions in sixteenths from the bar's start, notes as pitch/length in sixteenths, pitch c4=middle C; "
                "pitches are the composer's own notes moved by each sample's measured tuning ('?' = no tuning found, "
                "written note kept); =N same as bar N of this track; =name the same notes as that track in this bar; "
                "chords low-to-high with +; BPM counts quarter notes")
    head.append("# tracks: " + " ".join("%s(%d)" % (t, counts[t]) for t in order) +
                (" | drums: %d hits (k=kick s=snare t=tom h=hat r=ride c=crash p=perc%s)" % (
                    nd, " brk@n=drum loop played from its n-th sixteenth" if brk_hits else "") if nd or brk_hits else ""))
    head.append("# grid: %d rows to a beat, %d to a bar (%s); '(pattern N)' marks where the module starts playing its "
                "pattern N, so a pattern number seen again is the composer repeating a block" % (rpb, bar_rows, meter_why))
    if swing:
        sw, nb = swing.most_common(1)[0]
        a, b = map(int, sw.split(":"))
        head.append("# swing: in %d of %d bars rows alternate %d and %d ticks long, so off-beat sixteenths come late "
                    "(%d%%:%d%%), though printed straight" % (nb, len(bars), a, b, round(100 * a / (a + b)), round(100 * b / (a + b))))
    notes_h = []
    if arp_counts:
        notes_h.append("arpeggio (a channel cycling through a chord's notes every tick) printed as the chord: " +
                       " ".join("%s(%d)" % (t, arp_counts[t]) for t in order if arp_counts[t]))
    def tname_of(si):
        c = track_of_smp.get(si)
        if c:
            t = c.most_common(1)[0][0]
            return t if not m.instruments or len([1 for x in track_of_smp.values() if t in x]) == 1 \
                else "%s (sample %d)" % (t, si + 1)
        return clean_name(S[si].get("label", ""), strict) or "sample %d" % (si + 1)

    chords = [(tname_of(si), r["chord_name"]) for si, r in S.items() if r.get("role") == "chord"]
    if chords:
        notes_h.append("sampled chords, each note printed as the chord it sounds (voicing guessed, close above the root): " +
                       "; ".join("%s = %s" % (a, b) for a, b in chords))
    used_drums = {n["smp"] for n in notes if S[n["smp"]].get("role") == "drum"}
    guessed = sorted(si for si in used_drums if S[si]["why"] != "named")
    if guessed:
        notes_h.append("drums: %d samples named as drums, %d judged drums by their sound (%s: their letters are guesses)" % (
            len(used_drums) - len(guessed), len(guessed),
            ", ".join("%s=%s" % ("sample %d" % (si + 1), S[si]["drum"]) for si in guessed)))
    if echo_desc:
        notes_h.append("echoes left out (a channel repeating another's notes a little later and more quietly, the "
                       "tracker way of writing a delay effect): " + "; ".join(echo_desc))
    if glide_count:
        notes_h.append("%d notes reached by portamento or a slide, printed at the pitch they reach" % glide_count)
    off_tuned = []
    for si, r in S.items():
        if r.get("role") in ("pitched", "chord") and r.get("native") is not None and si not in unsure and si in track_of_smp:
            k = shift[si] % 12
            if k:
                off_tuned.append("%s %+d" % (tname_of(si), k if k <= 6 else k - 12))
    if off_tuned:
        notes_h.append("sounding off the written note's pitch class by their sample's measured tuning (followed): " +
                       ", ".join(off_tuned))
    shown_unsure = [si for si in sorted(unsure) if si in track_of_smp]
    if shown_unsure:
        notes_h.append("no clear pitch found, written note kept and marked '?'%s: " % (
            " (moved to fit the harmony where it clearly fit better)" if moved else "") +
            ", ".join(tname_of(si) + (" %+d" % moved[si] if si in moved else "") for si in shown_unsure))
    if abs(tune) >= 0.1:
        notes_h.append("the whole module sounds %+.2f semitone off A440 (taken out)" % tune)
    if other:
        notes_h.append("not transcribed (speech, effects, phrases in one sample): " + "; ".join(
            "%s bars %d-%d" % (tname_of(si), min(b) + 1, max(b) + 1)
            for si, b in sorted(other.items(), key=lambda kv: min(kv[1]))))
    for t in notes_h:
        head.append("# " + t)
    if meta.get("about"):
        head.append("# " + meta["about"])

    out = head[:]
    seen = collections.defaultdict(dict)
    vlist = order
    for bi in range(first, lastb + 1):
        a, n, _ = bars[bi]
        note = []
        if pat_note.get(bi):
            note.append(pat_note[bi])
        if n * six != full16 or (n != bar_rows):
            note.append("short bar: %s sixteenths" % fmt(n * six))
        if bi in tempo_note:
            note.append(tempo_note[bi])
        rws, done = [], []
        for v in vlist:
            toks = lines[v].get(bi)
            if toks is None:
                continue
            prv = seen[v].get(toks)
            seen[v][toks] = bi + 1
            if prv is not None:
                rws.append("%s: =%d" % (v, prv))
            else:
                ref = doubling(toks, [(u, lines[u][bi]) for u in done]) if len(toks) > 1 and not toks[0][3] else None
                rws.append("%s: %s" % (v, ref or " ".join(
                    "%s %s/%s" % (pos, "+".join(pname(p) + ("?" if uns else "") for p in ps), ls)
                    for pos, ps, ls, uns in toks)))
            done.append(v)
        s_ = drum_lines.get(bi)
        if s_ is not None:
            prv = seen["drums"].get(s_)
            seen["drums"][s_] = bi + 1
            rws.append("drums: %s" % ("=%d" % prv if prv is not None else s_))
        if not rws and not note:
            continue
        out.append("[%d]%s" % (bi + 1, "  (" + ", ".join(note) + ")" if note else ""))
        out.extend(rws)
    text = "\n".join(out) + "\n"
    with open(os.path.join(out_dir, "score.txt"), "w", encoding="utf-8") as fh:
        fh.write(text)

    # ---- notes.json and song.mid
    smp_doc = {str(si): {k: (v if not isinstance(v, float) else round(v, 3)) for k, v in r.items()
                         if k not in ("detected",)} for si, r in S.items() if r.get("role") != "unused"}
    for si, r in smp_doc.items():
        r["shift"] = shift[int(si)]
        r["unsure"] = int(si) in unsure
        if int(si) in fit:
            r["harmony_fit"] = {k: round(v, 3) if isinstance(v, float) else v for k, v in fit[int(si)].items()}
    doc = dict(source="tracker module", file=os.path.basename(path), format=m.fmt, tracker=m.tracker, meta=meta,
               rows_per_beat=rpb, bar_rows=bar_rows, tuning=round(tune, 3), stats=w["stats"], seconds=w["seconds"],
               orders=m.orders, bars=[dict(first_row=a, rows=n, pattern=rows[a]["pattern"]) for a, n, _ in bars],
               samples=smp_doc,
               notes=[dict(g0=round(n["g0"], 3), g1=round(n["g1"], 3), ch=n["ch"], smp=n["smp"], ins=n["ins"],
                           written=n["written"], note=n["note"], arp=list(n["arp"]), bend=n["bend"], glide=n["glide"],
                           retrig=n["retrig"], offset=n["offset"], end=n["end"]) for n in notes])
    with open(os.path.join(out_dir, "notes.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    write_midi(os.path.join(out_dir, "song.mid"), pitched, order, notes, S, rows, bars, rpb, bar_rows)
    n_pitched = sum(counts.values())
    return dict(chars=len(text), bars=(first + 1, lastb + 1), tracks=len(order), notes=n_pitched, drums=nd,
                unsure_notes=round(n_unsure / max(1, n_pitched), 3), seconds=w["seconds"], end=w["stats"]["end"],
                rpb=rpb, bar_rows=bar_rows, tune=round(tune, 2), unsure=len(unsure), fit=fit, shift=shift, S=S)


def write_midi(path, pitched, order, notes, S, rows, bars, rpb, bar_rows):
    import mido
    tpb = 96
    mid = mido.MidiFile(ticks_per_beat=tpb)
    conductor = mido.MidiTrack()
    mid.tracks.append(conductor)

    def tick(g):
        return int(round(g / rpb * tpb))
    evs = [(0, mido.MetaMessage("time_signature", numerator=bar_rows // rpb, denominator=4, time=0))]
    last = None
    for a, n, _ in bars:
        sec = sum(rows[k]["ticks"] * 2.5 / rows[k]["tempo"] for k in range(a, a + n))
        bpm = 60.0 * n / (rpb * sec) if sec else 120
        if last is None or abs(bpm - last) > 0.01:
            evs.append((tick(a), mido.MetaMessage("set_tempo", tempo=int(60e6 / bpm), time=0)))
            last = bpm
    t0 = 0
    for t, msg in sorted(evs, key=lambda e: e[0]):
        msg.time = t - t0
        t0 = t
        conductor.append(msg)
    for i, tn in enumerate(order):
        ch = i % 15
        ch = ch + 1 if ch >= 9 else ch
        tr = mido.MidiTrack()
        tr.append(mido.MetaMessage("track_name", name=tn, time=0))
        ev = []
        for g0, g1, ps, _ in pitched[tn]:
            for p in ps:
                ev.append((tick(g0), 1, p))
                ev.append((max(tick(g1), tick(g0) + 1), 0, p))
        t0 = 0
        for t, on, p in sorted(ev, key=lambda e: (e[0], e[1])):
            tr.append(mido.Message("note_on" if on else "note_off", channel=ch, note=p, velocity=90 if on else 0,
                                   time=t - t0))
            t0 = t
        mid.tracks.append(tr)
    dr = mido.MidiTrack()
    dr.append(mido.MetaMessage("track_name", name="drums", time=0))
    ev = []
    for n in notes:
        r = S[n["smp"]]
        if r["role"] == "drum":
            ev.append((tick(n["g0"]), 1, GM_OF[r["drum"]]))
            ev.append((tick(n["g0"]) + 12, 0, GM_OF[r["drum"]]))
    t0 = 0
    for t, on, p in sorted(ev, key=lambda e: (e[0], e[1])):
        dr.append(mido.Message("note_on" if on else "note_off", channel=9, note=p, velocity=100 if on else 0, time=t - t0))
        t0 = t
    mid.tracks.append(dr)
    mid.save(path)


# ---------------------------------------------------------------- the words a module carries

def _lines(names):
    """Name fields as text: trailing blank ones dropped, runs of blanks kept to one."""
    out = []
    for s in names:
        s = s.rstrip()
        if not s.strip() and (not out or not out[-1].strip()):
            continue
        out.append(s)
    while out and not out[-1].strip():
        out.pop()
    return out


def words_md(m, path, meta=None):
    """words.md: what the module file says about itself, kept apart from the score. Trackers have no field for words
    but the song message and the instrument and sample names, so composers write credits, greetings and notes across
    those. Nothing in it is a reading of the music."""
    meta = meta or {}
    own = m.title.strip()
    title = meta.get("title") or own or os.path.splitext(os.path.basename(path))[0]
    lines = ["# %s%s" % (title, ": %s" % meta["artist"] if meta.get("artist") else ""), "",
             "The words in `%s`, as left in the file. Title and credit above are from the converter's settings where "
             "given, otherwise the module's title field." % os.path.basename(path), ""]
    if own and own != title:
        lines += ["The module's own title field: \"%s\"." % own, ""]
    lines += ["%s %s module, made in %s (as the file names its tracker)." % (
        "A" if m.fmt == "mod" else "An", m.fmt.upper(), m.tracker)]
    msg = m.message.strip("\n")
    ins = _lines(i.name for i in m.instruments)
    smp = _lines(s.name for s in m.samples)
    if msg.strip() or any(x.strip() for x in ins + smp):
        lines += ["", "## The composer's words", "",
                  "Some names are only labels for the sounds; others carry credits, greetings or a note on the piece."]
        if msg.strip():
            lines += ["", "Song message:", "", "```text", msg.rstrip(), "```"]
        if any(x.strip() for x in ins):
            lines += ["", "Instrument names, in order:", "", "```text"] + ins + ["```"]
        if any(x.strip() for x in smp) and smp != ins:
            lines += ["", "Sample names, in order:", "", "```text"] + smp + ["```"]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- command line

MODULE_EXT = (".mod", ".s3m", ".xm", ".it", ".mptm")
META_KEYS = ("title", "artist", "slug", "genre", "about", "rows_per_beat", "beats_per_bar")


def slug_of(path):
    stem = os.path.splitext(os.path.basename(path))[0]
    return re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-") or "module"


def find_modules(srcs):
    """Files given, plus the modules in folders given (by extension, or Amiga-style 'mod.name')."""
    files = []
    for s in srcs:
        if os.path.isdir(s):
            for f in sorted(os.listdir(s)):
                p = os.path.join(s, f)
                if os.path.isfile(p) and (f.lower().endswith(MODULE_EXT) or f.lower().startswith("mod.")):
                    files.append(p)
        else:
            files.append(s)
    return files


def convert_one(path, out_dir, meta, words=True):
    """convert() plus words.md; returns the short summary printed per module."""
    res = convert(path, out_dir, meta)
    if words:
        with open(os.path.join(out_dir, "words.md"), "w", encoding="utf-8") as fh:
            fh.write(words_md(modlib.read(path), path, meta))
    return dict(file=os.path.basename(path), out=out_dir, bars=res["bars"][1], seconds=res["seconds"],
                tracks=res["tracks"], notes=res["notes"], drums=res["drums"], unsure=res["unsure_notes"],
                rows_per_beat=res["rpb"], tuning=res["tune"], end=res["end"])


def cli(argv=None):
    import argparse
    ap = argparse.ArgumentParser(
        description="Tracker modules (MOD, S3M, XM, IT) as compact text scores: score.txt, notes.json, song.mid "
                    "and words.md for each.",
        epilog="One module file: its files go straight into OUT. Several files or a folder: one subfolder of OUT "
               "per module, named from its file name. A module that fails is reported and the rest go on.")
    ap.add_argument("src", nargs="+", help="module files and/or folders of modules")
    ap.add_argument("out", help="output folder")
    ap.add_argument("--meta", help="JSON file of settings: any of %s, plus \"files\": {\"<file name>\": {...}} for "
                                   "per-module settings" % ", ".join(META_KEYS))
    ap.add_argument("--title", help="title for the header (default: the module's title field)")
    ap.add_argument("--artist", help="composer, printed after the title")
    ap.add_argument("--slug", help="the header's second field (default: made from the file name)")
    ap.add_argument("--genre", help="a word for the header's third field")
    ap.add_argument("--about", help="one line of context printed in the header")
    ap.add_argument("--rows-per-beat", type=int, help="set the grid by hand (e.g. where the score reads at half or "
                                                      "double time)")
    ap.add_argument("--beats-per-bar", type=int, help="bars of this many beats")
    ap.add_argument("--no-words", action="store_true", help="don't write words.md")
    a = ap.parse_args(argv)
    meta = json.load(open(a.meta, encoding="utf-8")) if a.meta else {}
    per_file = meta.pop("files", {})
    for k in META_KEYS:
        if getattr(a, k) is not None:
            meta[k] = getattr(a, k)
    files = find_modules(a.src)
    if not files:
        ap.error("no modules found in %s" % ", ".join(a.src))
    single = len(files) == 1 and not os.path.isdir(a.src[0])
    used = set()
    for f in files:
        m = dict(meta, **per_file.get(os.path.basename(f), {}))
        m.setdefault("slug", slug_of(f))
        if single:
            out = a.out
        else:
            name, k = m["slug"], 2
            while name in used:
                name, k = "%s-%d" % (m["slug"], k), k + 1
            used.add(name)
            out = os.path.join(a.out, name)
        try:
            print(json.dumps(convert_one(f, out, m, words=not a.no_words), ensure_ascii=False), flush=True)
        except Exception as ex:                       # a module this reader can't follow: say so and go on
            print(json.dumps(dict(file=os.path.basename(f), failed="%s: %s" % (type(ex).__name__, ex))), flush=True)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    cli()
