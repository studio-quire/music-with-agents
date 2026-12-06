"""measure.py: how far a transcription from audio (route.py's route.json) agrees with ground truth, part by part.

  python measure.py multitrack <truth.json> <route.json> [--roles roles.json]
        every note and drum hit known, with track names (truth/bms_truth.py, truth/synth_truth.py): grid, tune,
        bass, drums, accompaniment onsets, chords, form, who plays
  python measure.py leadsheet <truth.json> <route.json>
        a lead sheet aligned to its recording, beat by beat (truth/leadsheet_truth.py): beats, tune, chords
  python measure.py line <truth.json> <route.json>
        one exact line (a producer's own vocal MIDI) placed on its recording (truth/midi_truth.py): the tune

Notes match when the onsets are within TOL (50 ms, the usual transcription tolerance; a sixteenth at 180 BPM is 83
ms) and the pitch agrees: exactly, as a pitch class (octave errors forgiven), or not at all (rhythm only). Each
figure has a chance level beside it: the same transcription moved one beat later (an eighth for drums, a bar for
chords), where key, register and density still agree but the notes don't.

A multitrack truth says which of its tracks carry the tune and the bass in "roles" (regular expressions over track
names): tune, tune_broad (tracks the tune can move to), bass, skip (named with pitches but really drums or loops).
--roles gives them from a file instead. Prints JSON. Written by Claude Opus 5.5 (2026-11-20) for Studio Quire.
"""
import os
import sys
import json
import re
import bisect
import collections
import numpy as np

TOL = 0.05


def match(ref, est, tol=TOL, mode="exact"):
    """ref, est: [(t, pitch)]. Greedy one-to-one matching by time distance. mode: exact | pc | onset. A ref pitch
    may be a tuple of pitches (a line doubled in octaves): any of them counts."""
    est = sorted(est)
    et = [e[0] for e in est]
    pairs = []
    for i, (t, p) in enumerate(ref):
        a, b = bisect.bisect_left(et, t - tol), bisect.bisect_right(et, t + tol)
        ps = p if isinstance(p, (tuple, list, frozenset)) else (p,)
        for j in range(a, b):
            q = est[j][1]
            ok = mode == "onset" or (mode == "exact" and q in ps) or (mode == "pc" and any((q - x) % 12 == 0 for x in ps))
            if ok:
                pairs.append((abs(et[j] - t), i, j))
    pairs.sort()
    ui, uj, n = set(), set(), 0
    for d, i, j in pairs:
        if i not in ui and j not in uj:
            ui.add(i)
            uj.add(j)
            n += 1
    return n


def prf(ref, est, tol=TOL, mode="exact", shift=None):
    n = match(ref, est, tol, mode)
    r = dict(n_ref=len(ref), n_est=len(est), recall=round(n / len(ref), 3) if ref else None,
             precision=round(n / len(est), 3) if est else None)
    r["f"] = round(2 * r["recall"] * r["precision"] / (r["recall"] + r["precision"]), 3) if r["recall"] and r["precision"] else 0.0
    if shift:
        c = match(ref, [(t + shift, p) for t, p in est], tol, mode)
        r["chance_recall"] = round(c / len(ref), 3) if ref else None
    return r


def skyline(notes, top=True, doubled=False):
    """[(t, pitch)] -> the highest (or lowest) pitch at each onset (onsets within 20 ms are one). doubled: keep, with
    it, the pitches a whole number of octaves from it at that onset (an octave-doubled line), as a tuple."""
    groups = []
    for t, p in sorted(notes):
        if groups and t - groups[-1][0] < 0.02:
            groups[-1][1].append(p)
        else:
            groups.append((t, [p]))
    out = []
    for t, ps in groups:
        q = max(ps) if top else min(ps)
        if doubled:
            out.append((t, tuple(sorted(set(x for x in ps if (x - q) % 12 == 0)))))
        else:
            out.append((t, q))
    return out


# ---------------------------------------------------------------- chords

QUALS = {"": (0, 4, 7), "m": (0, 3, 7), "7": (0, 4, 7, 10), "maj7": (0, 4, 7, 11), "m7": (0, 3, 7, 10),
         "dim": (0, 3, 6), "sus4": (0, 5, 7), "sus2": (0, 2, 7), "aug": (0, 4, 8), "m7b5": (0, 3, 6, 10), "5": (0, 7)}
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
TRIAD = {"": "maj", "7": "maj", "maj7": "maj", "sus4": "maj", "sus2": "maj", "aug": "maj", "5": "maj",
         "m": "min", "m7": "min", "dim": "min", "m7b5": "min"}


def label_chord(w, bass=None):
    """w: 12 pitch-class weights (and the bass pitch class, if known) -> (root, quality) or None. Template matching:
    the share of weight on the chord's tones, less a little per tone, a bonus when the bass is the root."""
    if w.sum() <= 0:
        return None
    w = w / w.sum()
    best = None
    for r in range(12):
        for q, iv in QUALS.items():
            tones = [(r + i) % 12 for i in iv]
            s = w[tones].sum() - 0.06 * len(iv) + (0.12 if bass is not None and bass == r else 0)
            s -= 0.5 * min(w[t] for t in tones[:3]) == 0
            if best is None or s > best[0]:
                best = (s, r, q)
    return best[1], best[2]


def chord_name(c):
    return "N" if c is None else NAMES[c[0]] + c[1]


def chord_agree(ref, est):
    """ref, est: per-frame (root, quality) or None. Share of frames (where ref has a chord) with the same root, and
    with the same root and major/minor."""
    root = mm = tot = 0
    for a, b in zip(ref, est):
        if a is None:
            continue
        tot += 1
        if b is not None and a[0] == b[0]:
            root += 1
            mm += TRIAD[a[1]] == TRIAD[b[1]]
    return dict(frames=tot, root=round(root / tot, 3) if tot else None, majmin=round(mm / tot, 3) if tot else None)


def frames_from_spans(spans, times):
    """spans [(on, off, (root, qual) | None)] -> label at each time."""
    spans = sorted(spans, key=lambda s: s[0])
    on = [s[0] for s in spans]
    out = []
    for t in times:
        i = bisect.bisect_right(on, t) - 1
        out.append(spans[i][2] if i >= 0 and spans[i][1] > t else None)
    return out


def parse_chord(s):
    if s in (None, "N", "N.C."):
        return None
    m = re.match(r"^([A-G])([#b]?)(.*)$", s)
    r = ("C D EF G A B".index(m.group(1)) + (1 if m.group(2) == "#" else -1 if m.group(2) == "b" else 0)) % 12
    q = m.group(3).split("/")[0]
    q = {"maj": "", "min": "m", "M7": "maj7", "min7": "m7", "dom7": "7", "hdim7": "m7b5", "dim7": "dim", "sus": "sus4",
         "7sus4": "sus4", "m6": "m", "6": "", "9": "7", "m9": "m7", "maj9": "maj7", "add9": "", "madd9": "m"}.get(q, q)
    return (r, q if q in QUALS else ("m" if q.startswith("m") and not q.startswith("maj") else ""))


# ---------------------------------------------------------------- grid

def grid_scores(ref_beats, ref_down, est_beats, est_down):
    import mir_eval
    rb, eb = np.array(ref_beats), np.array(est_beats)
    rd, ed = np.array(ref_down), np.array(est_down)
    out = dict(beat_f=round(float(mir_eval.beat.f_measure(rb, eb)), 3),
               downbeat_f=round(float(mir_eval.beat.f_measure(rd, ed)), 3) if len(rd) and len(ed) else 0.0)
    ri = np.median(np.diff(rb)) if len(rb) > 1 else None
    ei = np.median(np.diff(eb)) if len(eb) > 1 else None
    out["tempo_ratio"] = round(float(ri / ei), 3) if ri and ei else None
    return out


# ---------------------------------------------------------------- form

def bar_sim(feats):
    F = np.array(feats, float)
    n = np.linalg.norm(F, axis=1, keepdims=True)
    F = F / np.where(n > 0, n, 1)
    return F @ F.T


def repeat_pairs(S, active, thr):
    n = len(S)
    return set((i, j) for i in range(n) for j in range(i + 1, n) if active[i] and active[j] and S[i, j] >= thr)


# ---------------------------------------------------------------- multitrack truth

def jload(path):
    if os.path.isdir(path):
        path = os.path.join(path, "truth.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def multitrack(truth_path, route_path, roles=None):
    """truth.json: notes [on, off, pitch, track, source], drums [t, role], backing [on, off, file], bars [{sec,
    beats, bpm}], roles {tune, tune_broad, bass, skip}. Sources named, det and guess count as sure."""
    T = jload(truth_path)
    R = jload(route_path)
    folder = truth_path if os.path.isdir(truth_path) else os.path.dirname(os.path.abspath(truth_path))
    key = T.get("id") or os.path.basename(os.path.normpath(folder))
    roles = roles or T.get("roles") or {}
    if not roles.get("tune") and not roles.get("bass"):
        print("note: this truth names no tune or bass tracks (roles), so only grid, drums, chords and form are "
              "measured", file=sys.stderr)
    skip = re.compile(roles.get("skip") or "^$", re.I)
    notes = [n for n in T["notes"] if not skip.search(n[3])]
    sure = lambda n: n[4] in ("named", "det", "guess")
    # the reference grid: every beat of every bar from the chart
    beats, downs = [], []
    first = min([n[0] for n in notes] + [d[0] for d in T["drums"]])
    lastt = max([n[0] for n in notes] + [d[0] for d in T["drums"]])
    for b in T["bars"]:
        nb = int(round(b["beats"]))
        bl = 60.0 / b["bpm"]
        for k in range(nb):
            t = b["sec"] + k * bl * b["beats"] / max(1, nb)
            if first - 0.5 <= t <= lastt + 0.5:
                beats.append(t)
                if k == 0:
                    downs.append(t)
    beat_len = float(np.median(np.diff(beats)))
    out = dict(piece=key, title=T.get("title"), seconds=round(lastt, 1))
    g = R["grid"]
    out["grid"] = grid_scores(beats, downs, g["beats"], g["downbeats"])
    out["grid"]["ref_bpm"] = round(60 / beat_len, 1)
    out["grid"]["est_bpm"] = g.get("bpm")

    def part(rx, top):
        if not rx:
            return None, None
        r = re.compile(rx, re.I)
        sel = [n for n in notes if r.search(n[3])]
        ref = skyline([(n[0], n[2]) for n in sel if sure(n)], top=top, doubled=True)
        return ref, sel

    tune_ref, tune_sel = part(roles.get("tune"), True)
    any_pitched = [(n[0], n[2]) for n in notes]
    if tune_ref:
        est = [(n[0], n[2]) for n in R["melody"]]
        span = (tune_ref[0][0] - 1, tune_ref[-1][0] + 1)
        est_in = [e for e in est if span[0] <= e[0] <= span[1]]
        out["tune"] = dict(exact=prf(tune_ref, est_in, shift=beat_len), pc=prf(tune_ref, est_in, mode="pc", shift=beat_len),
                           onset=prf(tune_ref, est_in, mode="onset", shift=beat_len),
                           real_notes=round(match(any_pitched, est, mode="exact") / max(1, len(est)), 3),
                           real_notes_pc=round(match(any_pitched, est, mode="pc") / max(1, len(est)), 3))
        # the tune as the broader set of tracks that can carry it (piano, keys, plucks too), where the narrow
        # designation by name misses the instrument the tune moves to
        if roles.get("tune_broad"):
            rb_ = re.compile(roles["tune_broad"], re.I)
            broad = skyline([(n[0], n[2]) for n in notes if sure(n) and rb_.search(n[3])], doubled=True)
            out["tune"]["broad_exact"] = prf(broad, est_in)
            out["tune"]["broad_pc"] = prf(broad, est_in, mode="pc")
        # is the melody one real line? in each 2-bar stretch, the share of its notes that the single best-matching
        # track of the truth has (pitch class / exact), whichever track that is
        rbars = [b["sec"] for b in T["bars"]]
        by_track = collections.defaultdict(list)
        for n in notes:
            by_track[n[3]].append((n[0], n[2]))
        hit_pc = hit_x = 0
        for k in range(0, len(rbars) - 1, 2):
            a, b = rbars[k], rbars[min(k + 2, len(rbars) - 1)]
            mine = [e for e in est if a <= e[0] < b]
            if not mine:
                continue
            best_pc = best_x = 0
            for tr, ns in by_track.items():
                sel = [x for x in ns if a - 0.06 <= x[0] < b + 0.06]
                if sel:
                    best_pc = max(best_pc, match(sel, mine, mode="pc"))
                    best_x = max(best_x, match(sel, mine, mode="exact"))
            hit_pc += best_pc
            hit_x += best_x
        out["tune"]["one_line_pc"] = round(hit_pc / max(1, len(est)), 3)
        out["tune"]["one_line_exact"] = round(hit_x / max(1, len(est)), 3)
        # where the melody is marked uncertain: is it wronger there?
        unsure = [(n[0], n[2]) for n in R["melody"] if len(n) > 3 and n[3] < 0.5]
        sure_ = [(n[0], n[2]) for n in R["melody"] if not (len(n) > 3 and n[3] < 0.5)]
        tune_all = [(n[0], n[2]) for n in tune_sel]
        out["tune"]["marked"] = dict(
            sure=len(sure_), sure_right=round(match(tune_all, sure_, mode="pc") / max(1, len(sure_)), 3),
            unsure=len(unsure), unsure_right=round(match(tune_all, unsure, mode="pc") / max(1, len(unsure)), 3))
    bass_ref, bass_sel = part(roles.get("bass"), False)
    if bass_ref:
        est = [(n[0], n[2]) for n in R["bass"]]
        out["bass"] = dict(exact=prf(bass_ref, est, shift=beat_len), pc=prf(bass_ref, est, mode="pc", shift=beat_len),
                           onset=prf(bass_ref, est, mode="onset", shift=beat_len),
                           pc80=prf(bass_ref, est, tol=0.08, mode="pc", shift=beat_len))
        # per beat: the pitch class the truth's bass sounds most against the route's (where both sound)
        def beat_pc(ns, t, t1):
            w = collections.Counter()
            for a, b, p in ns:
                ov = min(b, t1) - max(a, t)
                if ov > 0:
                    w[p % 12] += ov
            return w.most_common(1)[0][0] if w else None
        bt = [(n[0], n[1], n[2]) for n in bass_sel if sure(n)]
        bt = sorted(bt)
        be = sorted((n[0], n[1], n[2]) for n in R["bass"])
        bts, bes = [x[0] for x in bt], [x[0] for x in be]
        same = tot = late = 0
        for k, t in enumerate(beats[:-1]):
            t1 = beats[k + 1]
            r_ = beat_pc(bt[bisect.bisect_left(bts, t - 4):bisect.bisect_left(bts, t1)], t, t1)
            e_ = beat_pc(be[bisect.bisect_left(bes, t - 4):bisect.bisect_left(bes, t1)], t, t1)
            if r_ is None or e_ is None:
                continue
            tot += 1
            same += r_ == e_
            if k + 4 < len(beats) - 1:
                t4, t5 = beats[k + 4], beats[k + 5]
                e4 = beat_pc(be[bisect.bisect_left(bes, t4 - 4):bisect.bisect_left(bes, t5)], t4, t5)
                late += e4 == r_
        out["bass"]["beat_pc"] = round(same / tot, 3) if tot else None
        out["bass"]["beat_pc_chance"] = round(late / tot, 3) if tot else None
        out["bass"]["beats_both"] = tot
    # drums by class, where the package names its drums
    # the accompaniment's rhythm: onsets of every pitched note that is neither tune nor bass, outside backing audio
    tune_rx_ = re.compile(roles.get("tune") or "^$", re.I)
    bass_rx_ = re.compile(roles.get("bass") or "^$", re.I)
    back = [(a, b) for a, b, f in T["backing"]]
    acc = sorted(set(round(n[0], 2) for n in notes if not tune_rx_.search(n[3]) and not bass_rx_.search(n[3])
                     and not any(a - 0.05 <= n[0] <= b + 0.05 for a, b in back)))
    acc_ref = []
    for t in acc:
        if not acc_ref or t - acc_ref[-1][0] > 0.03:
            acc_ref.append((t, 0))
    if len(acc_ref) >= 16 and R.get("accomp"):
        lo, hi = acc_ref[0][0] - 1, acc_ref[-1][0] + 1
        est = [(t, 0) for t in R["accomp"] if lo <= t <= hi and not any(a - 0.05 <= t <= b + 0.05 for a, b in back)]
        out["accomp"] = prf(acc_ref, est, mode="onset", shift=beat_len / 2)
    # only where the truth has every drum: outside the long backing files and away from break slices (both carry
    # drums the chart doesn't list); chance is the route's hits moved an eighth note later
    brk = sorted(t for t, r in T["drums"] if r == "brk")
    spans = [(a, b) for a, b, f in T["backing"]] + [(t - 2 * beat_len, t + 2 * beat_len) for t in brk]

    def clean(t):
        return not any(a - 0.05 <= t <= b + 0.05 for a, b in spans)
    out["drums"] = {}
    clean_share = None
    for cls in "ksh":
        ref = [(t, 0) for t, r in T["drums"] if r == cls and clean(t)]
        if len(ref) >= 16:
            lo, hi = ref[0][0] - 1, ref[-1][0] + 1
            est = [(t, 0) for t, r in R["drums"] if r == cls and clean(t) and lo <= t <= hi]
            out["drums"][cls] = prf(ref, est, mode="onset", shift=beat_len / 2)
    out["drums_clean_seconds"] = round(sum(1 for b in beats if clean(b)) * beat_len, 1)
    # chords: per beat, from the truth's pitched notes other than the tune (bass included, as the root's evidence)
    tune_rx = re.compile(roles.get("tune") or "^$", re.I)
    harm = [n for n in notes if sure(n) and not tune_rx.search(n[3])]
    bass_rx = re.compile(roles.get("bass") or "^$", re.I)
    ref_lab = []
    hb = sorted(harm)
    hon = [n[0] for n in hb]
    for k, t in enumerate(beats):
        t1 = beats[k + 1] if k + 1 < len(beats) else t + beat_len
        w = np.zeros(12)
        low = None
        for n in hb[bisect.bisect_left(hon, t - 8):bisect.bisect_left(hon, t1)]:
            ov = min(n[1], t1) - max(n[0], t)
            if ov > 0:
                w[n[2] % 12] += ov
                if bass_rx.search(n[3]) and (low is None or n[2] < low):
                    low = n[2]
        ref_lab.append(label_chord(w, None if low is None else low % 12) if w.sum() > 0.3 * (t1 - t) else None)
    mids = [t + beat_len / 2 for t in beats]
    est_lab = frames_from_spans([(a, b, parse_chord(c)) for a, b, c in R["chords"]], mids)
    out["chords"] = chord_agree(ref_lab, est_lab)
    # chance: the route's chords one bar later
    est_late = frames_from_spans([(a + 4 * beat_len, b + 4 * beat_len, parse_chord(c)) for a, b, c in R["chords"]], mids)
    out["chords"]["chance_root"] = chord_agree(ref_lab, est_late)["root"]
    # form: which bars repeat which, from the truth's notes and drums against the route's own repeats
    rb = [b["sec"] for b in T["bars"]]
    nbar = len(rb)
    feats = np.zeros((nbar, 16 * 128 + 16 * 3))
    for n in notes:
        if not sure(n):
            continue
        i = bisect.bisect_right(rb, n[0] + 0.02) - 1
        if 0 <= i < nbar:
            pos = int(round((n[0] - rb[i]) / (beat_len / 4))) % 16
            feats[i, pos * 128 + n[2]] += 1
    for t, r in T["drums"]:
        i = bisect.bisect_right(rb, t + 0.02) - 1
        if 0 <= i < nbar and r in "ksh":
            pos = int(round((t - rb[i]) / (beat_len / 4))) % 16
            feats[i, 16 * 128 + pos * 3 + "ksh".index(r)] += 1
    S = bar_sim(feats)
    active = feats.sum(1) > 0
    ref_pairs = repeat_pairs(S, active, 0.9)
    # the route's repeats are between its own bars: map each to the chart bar it starts in
    est_pairs = set()
    eb = R["bars"]
    tobar = lambda t: bisect.bisect_right(rb, t + 0.1) - 1
    for i, j in R.get("repeats", []):
        a, b = tobar(eb[i]), tobar(eb[j])
        if a != b:
            est_pairs.add((min(a, b), max(a, b)))
    hit = len(ref_pairs & est_pairs)
    near_pairs = repeat_pairs(S, active, 0.7)
    out["form"] = dict(ref_pairs=len(ref_pairs), est_pairs=len(est_pairs),
                       recall=round(hit / len(ref_pairs), 3) if ref_pairs else None,
                       precision=round(hit / len(est_pairs), 3) if est_pairs else None,
                       precision_near=round(len(near_pairs & est_pairs) / len(est_pairs), 3) if est_pairs else None)
    # who plays: per 8 bars of the route, instrument families the truth's track names say are playing (8+ notes)
    # against the families the route names
    fam_truth = {"piano": r"piano|epiano|^keys?$|cembalo|harpsi", "strings": r"violin|viola|cello|string",
                 "guitar": r"guitar|gtr", "brass": r"trumpet|brass|horn|trombone", "flute": r"flute",
                 "synth": r"lead|saw|^ld|synth|pluck|arp|serum|massive|wobble|acid|glitch|piko|8bit"}
    fam_est = {"piano": r"piano", "strings": r"violin|viola|cello|strings|contrabass", "guitar": r"guitar",
               "brass": r"trumpet|trombone|tuba|horn|brass", "flute": r"flute|piccolo|recorder",
               "synth": r"synth lead|synth pad"}
    inst = collections.defaultdict(lambda: [0, 0, 0])      # family -> [both, truth only, route only]
    eb = R["bars"]
    for b0, names in R.get("instruments", []):
        if b0 >= len(eb):
            continue
        t0 = eb[b0]
        t1 = eb[b0 + 8] if b0 + 8 < len(eb) else t0 + 1e9
        here = collections.Counter(n[3] for n in notes if t0 <= n[0] < t1)
        for fam in fam_truth:
            tr_has = sum(c for k, c in here.items() if re.search(fam_truth[fam], k, re.I)) >= 8
            es_has = any(re.search(fam_est[fam], x) for x in names)
            if tr_has and es_has:
                inst[fam][0] += 1
            elif tr_has:
                inst[fam][1] += 1
            elif es_has:
                inst[fam][2] += 1
    out["instruments"] = {f: dict(both=v[0], truth_only=v[1], route_only=v[2]) for f, v in inst.items()}
    return out


# ---------------------------------------------------------------- lead sheets and single lines

def leadsheet(truth_path, route_path):
    """truth.json (truth/leadsheet_truth.py): melody [(t, pitch)], chords [(on, off, name)], beats, downbeats, span.
    The tune's octave may be relative (Hooktheory's is relative to the key), so one constant octave shift per
    section is forgiven in "exact"."""
    T = jload(truth_path)
    R = jload(route_path)
    a, b = T["span"]
    beat_len = float(np.median(np.diff(T["beats"])))
    g = R["grid"]
    eb = [t for t in g["beats"] if a - 0.2 <= t <= b + 0.2]
    ed = [t for t in g["downbeats"] if a - 0.2 <= t <= b + 0.2]
    out = dict(piece=T.get("id"), song=T.get("song"), group=T.get("group"),
               grid=grid_scores(T["beats"], T["downbeats"], eb, ed))
    ref = [tuple(x) for x in T["melody"]]
    est = [(n[0], n[2]) for n in R["melody"] if a - 0.1 <= n[0] <= b + 0.1]
    # forgive one constant octave shift, the best one
    best = max(range(-3, 4), key=lambda k: match(ref, [(t, p - 12 * k) for t, p in est]))
    est_o = [(t, p - 12 * best) for t, p in est]
    out["tune"] = dict(exact=prf(ref, est_o, shift=beat_len), pc=prf(ref, est, mode="pc", shift=beat_len),
                       onset=prf(ref, est, mode="onset", shift=beat_len), octave_shift=best)
    times = list(np.arange(a, b, 0.1))
    rl = frames_from_spans([(x, y, parse_chord(c)) for x, y, c in T["chords"]], times)
    el = frames_from_spans([(x, y, parse_chord(c)) for x, y, c in R["chords"]], times)
    out["chords"] = chord_agree(rl, el)
    late = frames_from_spans([(x + 4 * beat_len, y + 4 * beat_len, parse_chord(c)) for x, y, c in R["chords"]], times)
    out["chords"]["chance_root"] = chord_agree(rl, late)["root"]
    return out


def line(truth_path, route_path):
    """truth.json (truth/midi_truth.py): melody [(t, pitch)] at its real octave, bpm, and optionally beats and
    downbeats. "exact" forgives one octave shift over the whole song; "exact_unshifted" doesn't."""
    T = jload(truth_path)
    R = jload(route_path)
    ref = [tuple(x) for x in T["melody"]]
    beat_len = 60.0 / T["bpm"]
    est = [(n[0], n[2]) for n in R["melody"]]
    a, b = ref[0][0] - 1, ref[-1][0] + 1
    est = [e for e in est if a <= e[0] <= b]
    out = dict(piece=T.get("id"), song=T.get("song"), group=T.get("group"))
    best = max(range(-3, 4), key=lambda k: match(ref, [(t, p - 12 * k) for t, p in est]))
    est_o = [(t, p - 12 * best) for t, p in est]
    out["tune"] = dict(exact=prf(ref, est_o, shift=beat_len), pc=prf(ref, est, mode="pc", shift=beat_len),
                       onset=prf(ref, est, mode="onset", shift=beat_len), octave_shift=best,
                       exact_unshifted=prf(ref, est)["recall"])
    # how the agreement holds through the song, in tenths of its length (a recording that differs from the MIDI in
    # places, or drifts from its tempo, shows as a sag)
    if ref:
        a, b = ref[0][0], ref[-1][0] + 1e-6
        parts = []
        for k in range(10):
            lo, hi = a + (b - a) * k / 10, a + (b - a) * (k + 1) / 10
            r_ = [x for x in ref if lo <= x[0] < hi]
            e_ = [x for x in est if lo - 0.1 <= x[0] < hi + 0.1]
            parts.append(round(match(r_, e_, mode="pc") / len(r_), 2) if r_ else None)
        out["tune"]["by_tenth"] = parts
    if "beats" in T:
        out["grid"] = grid_scores(T["beats"], T.get("downbeats", []), R["grid"]["beats"], R["grid"]["downbeats"])
    return out


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("kind", choices=["multitrack", "leadsheet", "line"])
    ap.add_argument("truth", help="truth.json (or the folder holding it)")
    ap.add_argument("route", help="route.json (or the work dir holding it)")
    ap.add_argument("--roles", help="multitrack only: a JSON file {tune, tune_broad, bass, skip}")
    a = ap.parse_args()
    rp = os.path.join(a.route, "route.json") if os.path.isdir(a.route) else a.route
    if a.kind == "multitrack":
        r = multitrack(a.truth, rp, jload(a.roles) if a.roles else None)
    else:
        r = globals()[a.kind](a.truth, rp)
    print(json.dumps(r, indent=1, ensure_ascii=False))
