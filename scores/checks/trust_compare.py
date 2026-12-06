"""trust_compare.py: how far a transcription of a song can be trusted, part by part, measured against a better
source of the same song. What it found is in ../README.md (fans' and crowds' transcriptions).

  pair <a.mid> <b.mid>             two transcriptions of the same song against each other (independent ears agreeing
                                   is the best sign of accuracy where no exact source exists); also says when one
                                   file is a copy or edit of the other rather than an independent transcription.
  vocal <official.mid> <fan.mid> [track regex]   a fan's vocal track against the producer's own vocal MIDI.
  expert --rs200 DIR <rs200 slug> <file.mid>     a MIDI against trained transcribers: the RS 200 rock corpus (de Clercq
                                   and Temperley), one expert's vocal melody and two experts' chords, each made by ear.
  rs200 --rs200 DIR --lakh DIR <out.json> [slug ...]   every RS 200 song that has fan MIDIs in the Lakh MIDI
                                   dataset's clean subset: the expert check for each file, the pair check for each
                                   pair of its first eight files.
  rwc --rwc ZIP <out.json>         RWC Popular's MIDI files against their recordings' sung-pitch and chord annotations
                                   (ZIP: the rwc-annotations repository's zip).
  hook-midi --hooktheory FILE <section id> <file.mid>   one crowd lead-sheet section (Hooktheory's JSON as released
                                   with Sheet Sage) against an exact MIDI of the piece.
  hook-rs200 --hooktheory FILE --rs200 DIR <out.json>   every such section of an RS 200 song against the experts.

Where the datasets come from: ../datasets/README.md > Where the datasets are. DIR for --rs200 holds the RS 200 release's files as
downloaded (rs200.txt, rs200_melody_nlt.zip, rs200_harmony_clt.zip, rs200_harmony_exp.zip, rock_corpus_v2-1.zip);
--lakh is the extracted clean_midi folder (artist folders of .mid files).

How it lines two versions up: both are cut into eighth-note frames of pitch-class content and matched by dynamic time
warping (over transpositions, and a file sequenced at half or double tempo, chosen from the two tempos where both are
known), then each bar of the first is placed in the second by a straight-line fit to the warping path, rounded to the
eighth and nudged by up to half a beat where the notes agree better. Notes then match when they have the same pitch
class and onsets within a sixteenth (0.25 beat), counted only in bars the second version really has (coverage apart).

Parts: drums are channel 10; the melody is a track named for it (melody, vocal, voice, lead...) and otherwise the best
match (said so); the bass a track named or programmed as one, else the lowest; the accompaniment is everything else.
Run as: python -I trust_compare.py ... (Claude Opus 5.5, 2026-11-20.)"""
import os, sys, re, json, zipfile, collections, itertools
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "midi"))
import midilib

# where the datasets are: set from the command line, or by a caller (rock_rs200.py sets RS200)
RS200 = None            # folder of the RS 200 release's files
LAKH = None             # the Lakh MIDI dataset's extracted clean_midi folder
RWC_ZIP = None          # the rwc-annotations repository's zip
HOOKTHEORY = None       # Hooktheory.json.gz
STEP = 0.5          # frame length in beats
TOL = 0.26          # onset tolerance in beats (a sixteenth, plus rounding)
MELODY_NAME = re.compile(r"melod|^mel\b|vocal|voice|vox|voc\b|sing|lead ?v|^lead$|^lead |tune|theme|main", re.I)
BASS_NAME = re.compile(r"bass|\bbas\b|baixo|bajo", re.I)
NOT_MELODY = re.compile(r"guitar|gtr|piano|organ|string|pad|bass|drum|perc|harmony|backing|bk|chorus|choir|ooh|aah", re.I)
DRUM_CLASS = {35: "k", 36: "k", 37: "s", 38: "s", 39: "s", 40: "s", 42: "h", 44: "h", 46: "h"}


# ---------------------------------------------------------------- loading

def load_midi(path):
    m = midilib.read(path)
    tpb = float(m["tpb"])
    progs = {}
    for k, lst in m["programs"].items():
        progs.setdefault(k, lst[0][1])
    chprog = {}
    for (tr, ch), p in progs.items():
        chprog.setdefault(ch, p)
    parts = collections.defaultdict(list)
    drums = []
    fine = []
    for on, off, tr, ch, p, v in m["notes"]:
        if ch in m["drum_channels"]:
            if p in DRUM_CLASS:
                drums.append((on / tpb, DRUM_CLASS[p]))
        else:
            parts[(tr, ch)].append((on / tpb, max(off, on + 1) / tpb, p))
            fine.append((on / tpb, (off - on) / tpb, p, v))
    out = []
    for k, ns in parts.items():
        name = m["tracks"][k[0]]["name"] if k[0] < len(m["tracks"]) else ""
        prog = progs.get(k, chprog.get(k[1], 0))
        ns.sort()
        out.append(dict(key=k, name=name, prog=prog, notes=ns))
    # the tempo most notes are played at (quarter notes per minute)
    tt = [t for t, b in m["tempos"]] or [0]
    import bisect
    per = sorted((m["tempos"][max(0, bisect.bisect_right(tt, n[0]) - 1)][1] if m["tempos"] else 120.0) for n in m["notes"])
    bpm = per[len(per) // 2] if per else 120.0
    return dict(path=path, parts=out, drums=sorted(drums), bpm=bpm, fine=fine)


def scale_version(v, f):
    """The same version with every beat position multiplied by f (a file at double tempo read at half: f=0.5)."""
    return dict(path=v["path"], parts=[dict(p, notes=[(a * f, b * f, q) for a, b, q in p["notes"]]) for p in v["parts"]],
                drums=[(a * f, c) for a, c in v["drums"]], bpm=v.get("bpm") and v["bpm"] * f, fine=v.get("fine"))


def content_span(v):
    xs = [n[0] for p in v["parts"] for n in p["notes"]]
    return (max(xs) - min(xs)) if xs else 0


def tempo_factors(A, B, subseq):
    """Which scalings of B to try: from the two tempos where both are known (B's quarter may be A's eighth or half
    note), else from the lengths of a whole-piece pair, else all three."""
    if A.get("bpm") and B.get("bpm"):
        r = A["bpm"] / B["bpm"]
        near = [f for f in (0.5, 1, 2) if abs(np.log2(r / f)) < 0.32]
        if near:
            return tuple(near)
    if not subseq:
        la, lb = content_span(A), content_span(B)
        if la and lb:
            r = la / lb
            near = [f for f in (0.5, 1, 2) if abs(np.log2(r / f)) < 0.4]
            if near:
                return tuple(near)
    return (1, 0.5, 2)


def roles(v):
    """(melody part or None if no track is named for it, bass part or None, accompaniment parts)."""
    parts = [p for p in v["parts"] if len(p["notes"]) >= 8]
    med = {id(p): np.median([n[2] for n in p["notes"]]) for p in parts}
    named = [p for p in parts if MELODY_NAME.search(p["name"]) and not NOT_MELODY.search(p["name"])]
    melody = max(named, key=lambda p: len(p["notes"])) if named else None
    bass = [p for p in parts if p is not melody and (BASS_NAME.search(p["name"]) or 32 <= p["prog"] <= 39)]
    if not bass:
        low = [p for p in parts if p is not melody and med[id(p)] < 50]
        bass = [min(low, key=lambda p: med[id(p)])] if low else []
    bass = max(bass, key=lambda p: len(p["notes"])) if bass else None
    acc = [p for p in parts if p is not melody and p is not bass]
    return melody, bass, acc


def melody_candidates(v):
    """Parts that could carry a tune: mostly one note at a time and not in the bass."""
    out = []
    for p in v["parts"]:
        ns = p["notes"]
        if len(ns) < 30:
            continue
        on = collections.Counter(round(n[0], 3) for n in ns)
        if sum(1 for c in on.values() if c == 1) / len(on) < 0.7 or np.median([n[2] for n in ns]) < 52:
            continue
        out.append(p)
    return out


# RS 200: one expert's melody (timed note list), both experts' chords (timed chord list), meters (expanded harmony)

QUAL = {"maj": (0, 4, 7), "min": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8), "dom7": (0, 4, 7, 10),
        "maj7": (0, 4, 7, 11), "min7": (0, 3, 7, 10), "hdim7": (0, 3, 6, 10), "dim7": (0, 3, 6, 9), "sus4": (0, 5, 7),
        "sus2": (0, 2, 7), "11": (0, 2, 5, 10)}


def chord_quality(sym):
    m = re.match(r"^([#b]?)(VII|VI|V|IV|III|II|I|vii|vi|v|iv|iii|ii|i)(.*)$", sym.split("/")[0])
    if not m:
        return "maj"
    rn, rest = m.group(2), m.group(3)
    up = rn.isupper()
    if "x7" in rest:
        return "dim7"
    if "h7" in rest:
        return "hdim7"
    if "d7" in rest or (rn == "V" and rest.startswith("7")):
        return "dom7"
    if rest.startswith("11"):
        return "11"
    if "s4" in rest:
        return "sus4"
    if "s2" in rest:
        return "sus2"
    if "o" in rest:
        return "dim"
    if rest.startswith("a"):
        return "aug"
    if rest.startswith("7") or rest.startswith("65") or rest.startswith("43") or rest.startswith("42"):
        return "maj7" if up else "min7"
    return "maj" if up else "min"


def _zread(zpath, suffix):
    z = zipfile.ZipFile(zpath)
    for n in z.namelist():
        if n.endswith(suffix) and not n.startswith("__MACOSX"):
            return z.read(n).decode("latin-1")
    return None


def measure_starts(slug, author):
    """Beat (quarter-note) position of each measure from the expanded analysis's meters."""
    t = _zread(os.path.join(RS200, "rs200_harmony_exp.zip"), "/%s_%s.txt" % (slug, author))
    starts, pos, cur, pending = [], 0.0, 4.0, None
    for tok in t.split():
        mm = re.match(r"^\[(\d+)/(\d+)\]$", tok)
        if mm:
            cur = int(mm.group(1)) * 4.0 / int(mm.group(2))
            continue
        if tok == "[0]":
            cur = 4.0
            continue
        if tok == "|":
            starts.append(pos)
            pos += cur
    starts.append(pos)
    return starts, cur


def _beat(starts, last_len, mpos):
    mi = int(mpos + 1e-6)
    frac = mpos - mi
    if mi < len(starts) - 1:
        s, L = starts[mi], starts[mi + 1] - starts[mi]
    else:
        s, L = starts[-1] + (mi - len(starts) + 1) * last_len, last_len
    b = frac * L
    g = min((round(b * 4) / 4, round(b * 3) / 3), key=lambda x: abs(x - b))
    return s + (g if abs(g - b) < 0.06 else b)


def load_rs200(slug):
    """dict(melody=[(beat, pitch)], author, chords={author: [(start, end, root pc, quality)]}, starts)."""
    mz = os.path.join(RS200, "rs200_melody_nlt.zip")
    names = [n for n in zipfile.ZipFile(mz).namelist() if re.search(r"/%s_(dt|tdc)\.nlt$" % re.escape(slug), n)]
    if not names:
        return None
    author = re.search(r"_(dt|tdc)\.nlt$", names[0]).group(1)
    starts, last = measure_starts(slug, author)
    mel = []
    for line in _zread(mz, "/%s_%s.nlt" % (slug, author)).splitlines():
        f = line.split()
        if len(f) >= 3 and re.match(r"^-?[\d.]+$", f[1]) and re.match(r"^\d+$", f[2]):
            mel.append((_beat(starts, last, float(f[1])), int(f[2])))
    chords = {}
    for a in ("dt", "tdc"):
        t = _zread(os.path.join(RS200, "rs200_harmony_clt.zip"), "/%s_%s.clt" % (slug, a))
        if not t:
            continue
        rows = []
        for line in t.splitlines():
            f = line.split()
            if len(f) >= 7:
                rows.append((_beat(starts, last, float(f[1])), int(f[6]) % 12, chord_quality(f[2])))
        end = max(rows[-1][0] + 4, (mel[-1][0] + 2) if mel else 0)
        chords[a] = [(b, rows[i + 1][0] if i + 1 < len(rows) else end, r, q) for i, (b, r, q) in enumerate(rows)]
    # the recording's tempo from the experts' bar-line timings: quarters per minute, median over the bars
    bpm = None
    t = _zread(os.path.join(RS200, "rock_corpus_v2-1.zip"), "/%s.tim" % slug)
    if t:
        tm = [(float(f[0]), int(float(f[1]))) for f in (ln.split() for ln in t.splitlines()) if len(f) >= 2]
        r = []
        for (t0, m0), (t1, m1) in zip(tm, tm[1:]):
            if m1 == m0 + 1 and t1 > t0 and m0 + 1 < len(starts):
                r.append(60.0 * (starts[m0 + 1] - starts[m0]) / (t1 - t0))
        bpm = sorted(r)[len(r) // 2] if r else None
    return dict(slug=slug, author=author, melody=mel, chords=chords, starts=starts, bpm=bpm)


def expert_version(ex):
    """The expert transcription as a version (melody part, and a chord part from the melody author's chords), for
    alignment."""
    mel = ex["melody"]
    notes = [(b, (mel[i + 1][0] if i + 1 < len(mel) else b + 1), p) for i, (b, p) in enumerate(mel)]
    notes = [(a, min(e, a + 2), p) for a, e, p in notes]
    ch = []
    for s, e, r, q in ex["chords"].get(ex["author"], []):
        for iv in QUAL[q]:
            ch.append((s, e, 48 + (r + iv) % 12))
    return dict(path="rs200:" + ex["slug"], parts=[dict(key=(0, 0), name="melody", prog=0, notes=notes),
                                                  dict(key=(1, 0), name="chords", prog=0, notes=ch)], drums=[],
                bpm=ex.get("bpm"))


# ---------------------------------------------------------------- alignment

def chroma(v, weights=None):
    end = max([n[1] for p in v["parts"] for n in p["notes"]] + [1])
    F = np.zeros((int(end / STEP) + 2, 12))
    for p in v["parts"]:
        w = (weights or {}).get(p["name"], 1.0)
        for a, b, q in p["notes"]:
            i0, i1 = int(a / STEP), int(min(b, a + 4) / STEP)
            for i in range(i0, i1 + 1):
                ov = min(b, (i + 1) * STEP) - max(a, i * STEP)
                if ov > 0:
                    F[i, q % 12] += w * ov
    n = np.linalg.norm(F, axis=1, keepdims=True)
    return F / np.where(n > 0, n, 1), (n[:, 0] > 0)


PEN = 0.3          # extra cost of a step that advances only one version (so tempo mismatches cost something)


def dtw(C, subseq=False):
    """DTW with steps (1,1), (1,0), (0,1), the last two costing PEN more; each row in one vector pass (a running
    minimum handles the steps along the row). subseq: A (rows) is a stretch of B, starting and ending anywhere in it.
    Returns cost per frame of the longer version (of A for subseq), and the path."""
    N, M = C.shape
    D = np.full((N, M), np.inf)
    D[0] = C[0] if subseq else np.cumsum(C[0] + PEN) - PEN
    for i in range(1, N):
        prev = D[i - 1]
        t = C[i] + np.minimum(prev + PEN, np.concatenate(([np.inf], prev[:-1])))
        S = np.cumsum(C[i] + PEN)
        D[i] = S + np.minimum.accumulate(t - S)
    i, j = N - 1, (int(np.argmin(D[-1])) if subseq else M - 1)
    end_cost = D[i, j]
    path = [(i, j)]
    while i > 0 or (j > 0 and not subseq):
        cands = []
        if i > 0 and j > 0:
            cands.append((D[i - 1, j - 1], i - 1, j - 1))
        if i > 0:
            cands.append((D[i - 1, j] + PEN, i - 1, j))
        if j > 0:
            cands.append((D[i, j - 1] + PEN, i, j - 1))
        _, i, j = min(cands)
        path.append((i, j))
    return end_cost / (N if subseq else max(N, M)), path[::-1]


def cost_matrix(FA, nzA, FB, nzB):
    C = 1 - FA @ FB.T
    C[~nzA, :] = 1
    C[:, ~nzB] = 1
    C[np.ix_(~nzA, ~nzB)] = 0.3
    return C


def align(A, B, factors=None, weightsA=None, subseq=False, transpositions=2):
    """Best (cost, transposition of B, tempo factor of B, path) aligning version A to version B (subseq: A is a
    stretch somewhere in B, as a Hooktheory section is of a whole song)."""
    FA, nzA = chroma(A, weightsA)
    best = None
    for f in (factors or tempo_factors(A, B, subseq)):
        Bf = scale_version(B, f) if f != 1 else B
        FB, nzB = chroma(Bf)
        if not subseq and (len(FB) > 4 * len(FA) or len(FA) > 4 * len(FB)):
            continue
        if subseq and len(FB) < len(FA) / 2:
            continue
        ha, hb = FA.sum(0), FB.sum(0)
        corr = [float(np.dot(ha, np.roll(hb, -t))) for t in range(12)]
        for t in sorted(range(12), key=lambda t: -corr[t])[:transpositions]:
            c, path = dtw(cost_matrix(FA, nzA, np.roll(FB, -t, axis=1), nzB), subseq=subseq)
            if best is None or c < best[0]:
                best = (c, t, f, path)
    return best


def bar_map(path, bars_a, notesA, notesB, trans, reach=STEP):
    """For each bar start of A (beats), its place in B: a line fitted to the warping path near it, rounded to the
    eighth, then nudged by up to an eighth to where A's notes and B's notes agree best. Returns a function A beat -> B
    beat (piecewise linear between bar starts)."""
    P = np.array(path, dtype=float) * STEP
    onB = collections.defaultdict(set)
    for a, q in notesB:
        onB[round(a * 4)].add((q - trans) % 12)
    anchors = []
    for s in bars_a:
        sel = (P[:, 0] >= s - 4) & (P[:, 0] <= s + 4)
        if sel.sum() < 3:
            sel = np.argsort(np.abs(P[:, 0] - s))[:6]
            pa, pb = P[sel, 0], P[sel, 1]
        else:
            pa, pb = P[sel, 0], P[sel, 1]
        if np.ptp(pa) > 0:
            k, c = np.polyfit(pa, pb, 1)
            est = k * s + c
        else:
            est = float(np.median(pb))
        anchors.append(round(est / STEP) * STEP)
    # nudge each anchor by the notes of its bar
    bars_a = list(bars_a)
    for i, s in enumerate(bars_a):
        e = bars_a[i + 1] if i + 1 < len(bars_a) else s + 4
        mine = [(a, q) for a, q in notesA if s <= a < e]
        if not mine:
            continue
        nb = anchors[i + 1] if i + 1 < len(anchors) else anchors[i] + (e - s)
        best = None
        for d in sorted(np.arange(-reach, reach + 1e-9, STEP), key=abs):
            a0 = anchors[i] + d
            k = (nb - a0) / (e - s) if nb > a0 else 1.0
            hit = sum(1 for a, q in mine if any(q % 12 in onB.get(round((a0 + (a - s) * k) * 4) + o, ()) for o in (-1, 0, 1)))
            if best is None or hit > best[0]:
                best = (hit, d)
        anchors[i] += best[1]
    xa = np.array(bars_a + [bars_a[-1] + 4])
    xb = np.array(anchors + [anchors[-1] + 4])
    for i in range(1, len(xb)):                 # keep it monotone
        if xb[i] < xb[i - 1]:
            xb[i] = xb[i - 1]
    return lambda x: float(np.interp(x, xa, xb, right=xb[-1] + (x - xa[-1])))


def covered(bars, f, B, lo=0.6, hi=1.6):
    """The bars of A that B really has: mapped to a stretch of about the bar's own length (a warping path that crushes
    or stretches a bar there means B lacks it, e.g. a file that stops before the recording's long fade) with some of
    B's notes in it. Returns a predicate on A's beat positions."""
    xs = [n[0] for p in B["parts"] for n in p["notes"]]
    xs.sort()
    import bisect
    ok = []
    for i, s in enumerate(bars):
        e = bars[i + 1] if i + 1 < len(bars) else s + 4
        a, b = f(s), f(e)
        has = bisect.bisect_left(xs, b) > bisect.bisect_left(xs, a)
        ok.append(has and lo <= (b - a) / max(e - s, 1e-9) <= hi)

    def pred(x):
        i = bisect.bisect_right(bars, x) - 1
        return 0 <= i < len(ok) and ok[i]
    return pred


def bars_of(v, length=4.0):
    end = max([n[0] for p in v["parts"] for n in p["notes"]] + [d[0] for d in v["drums"]] + [0])
    return [i * length for i in range(int(end / length) + 2)]


# ---------------------------------------------------------------- measures

def note_match(ref, test, f, trans, tol=TOL):
    """ref [(beat, pitch)] mapped through f against test [(beat, pitch)] (test already transposed by -trans):
    (hits by pitch class, hits by onset only, ref count, test notes inside the ref's mapped span)."""
    tb = collections.defaultdict(list)
    for a, q in test:
        tb[int(a)].append((a, (q - trans) % 12))
    hit = hit_on = 0
    used = set()
    for a, q in ref:
        y = f(a)
        cand = [(abs(b - y), b, tq) for k in (int(y) - 1, int(y), int(y) + 1) for b, tq in tb.get(k, []) if abs(b - y) <= tol]
        if cand:
            hit_on += 1
        good = [c for c in cand if c[2] == q % 12 and (c[1], c[2]) not in used]
        if good:
            hit += 1
            used.add(min(good)[1:])
    if ref:
        lo, hi = f(ref[0][0]) - 1, f(ref[-1][0]) + 1
        span = sum(1 for a, q in test if lo <= a <= hi)
    else:
        span = 0
    return hit, hit_on, len(ref), span


def prf(hit, nref, ntest):
    r = hit / nref if nref else 0.0
    p = hit / ntest if ntest else 0.0
    return dict(recall=round(r, 3), precision=round(p, 3), f=round(2 * p * r / (p + r), 3) if p + r else 0.0)


def onsets(part):
    return [(a, q) for a, b, q in part["notes"]]


def copy_overlap(A, B, trans=0, fac=1):
    """Is B a copy or edit of A rather than an independent transcription? Notes are matched at one constant offset
    (same pitch class, onsets on the same sixteenth); returns (share of the smaller file's notes matched, share of
    matched notes whose exact length and velocity also agree, that share's chance level from matching lengths and
    velocities at random among the matched notes). Two people sequencing by ear rarely give the same notes the same
    exact lengths and velocities; an edit keeps most of them. B is read unscaled (fine) and transposed by -trans."""
    fa = sorted(A.get("fine") or [])
    fb = sorted(B.get("fine") or [])
    if not fa or not fb:
        return 0.0, None, None
    na = [(round(a * 4), q % 12) for a, L, q, v in fa]
    nb = [(round(a * fac * 4), (q - trans) % 12) for a, L, q, v in fb]
    byq = collections.defaultdict(list)
    for t, q in nb:
        byq[q].append(t)
    diffs = collections.Counter()
    for t, q in na[:3000]:
        for u in byq.get(q, [])[:400]:
            diffs[u - t] += 1
    best = (0, 0)
    for d, _ in diffs.most_common(5):
        sb = set(nb)
        best = max(best, (sum(1 for t, q in na if (t + d, q) in sb), d))
    hit, d = best
    ib = {}
    for (t, q), (a, L, p, v) in zip(nb, fb):
        ib.setdefault((t, q), (L * fac, v))
    pairs = [((L, v), ib[(t + d, q)]) for (t, q), (a, L, p, v) in zip(na, fa) if (t + d, q) in ib]
    if not pairs:
        return round(hit / min(len(na), len(nb)), 3), None, None
    same = lambda x, y: abs(x[0] - y[0]) < 1 / 96.0 and x[1] == y[1]
    agree = sum(same(x, y) for x, y in pairs) / len(pairs)
    import random
    rnd = random.Random(0)
    ys = [y for x, y in pairs]
    rnd.shuffle(ys)
    chance = sum(same(x, y) for (x, _), y in zip(pairs, ys)) / len(pairs)
    return round(hit / min(len(na), len(nb)), 3), round(agree, 3), round(chance, 3)


def is_copy(c):
    """From copy_overlap's three numbers: most notes shared outright (an edit may re-voice, re-velocity or transpose,
    but keeps the notes; independent ears don't agree on 80% of a whole arrangement), or lengths and velocities
    agreeing far above chance."""
    overlap, agree, chance = c
    if overlap >= 0.8:
        return True
    if agree is None or chance >= 0.6:
        return False
    return overlap >= 0.3 and (agree - chance) / (1 - chance) >= 0.5


def chord_measures(chords, f, B, trans, mel_part, bass_part):
    """Against one expert's chords: the share of chord time where the fan's bass sounds the expert's root most, the
    share of the fan's other notes (not melody, bass or drums) on the chord's tones, and that share's chance level."""
    acc = [n for p in B["parts"] if p is not mel_part and p is not bass_part for n in p["notes"]]
    bassn = bass_part["notes"] if bass_part else []
    song = np.zeros(12)
    for a, b, q in acc:
        song[(q - trans) % 12] += b - a
    song = song / song.sum() if song.sum() else song

    def hist(ns, lo, hi):
        h = np.zeros(12)
        for a, b, q in ns:
            ov = min(b, hi) - max(a, lo)
            if ov > 0:
                h[(q - trans) % 12] += ov
        return h

    root_ok = root_tot = tone = tone_tot = chance = 0.0
    for s, e, r, q in chords:
        lo, hi = f(s), f(e)
        if hi <= lo:
            continue
        w = e - s
        tones = set((r + iv) % 12 for iv in QUAL[q])
        hb = hist(bassn, lo, hi)
        if hb.sum() > 0:
            root_tot += w
            root_ok += w * (int(np.argmax(hb)) == r)
        ha = hist(acc, lo, hi)
        if ha.sum() > 0:
            tone_tot += w
            tone += w * sum(ha[t] for t in tones) / ha.sum()
            chance += w * sum(song[t] for t in tones)
    return dict(bass_root=round(root_ok / root_tot, 3) if root_tot else None,
                chord_tones=round(tone / tone_tot, 3) if tone_tot else None,
                chord_tones_chance=round(chance / tone_tot, 3) if tone_tot else None)


def experts_agree(ex):
    """Share of time the two experts give the same root (they share bar lines)."""
    if len(ex["chords"]) < 2:
        return None
    a, b = ex["chords"]["dt"], ex["chords"]["tdc"]
    end = min(a[-1][1], b[-1][1])
    same = tot = 0.0
    t = 0.0
    while t < end:
        ra = next((r for s, e, r, q in a if s <= t < e), None)
        rb = next((r for s, e, r, q in b if s <= t < e), None)
        if ra is not None and rb is not None:
            tot += 1
            same += ra == rb
        t += 0.5
    return round(same / tot, 3) if tot else None


def expert_check(ex, path):
    B = load_midi(path)
    if not B["parts"]:
        return dict(file=path, error="no pitched notes")
    A = expert_version(ex)
    cost, trans, fac, wp = align(A, B, weightsA={"melody": 1.0, "chords": 0.6})
    if fac != 1:
        B = scale_version(B, fac)
    mel_all = [(a, q) for a, q in ex["melody"]]
    f = bar_map(wp, ex["starts"][:-1], mel_all, [(a, q) for p in B["parts"] for a, b, q in p["notes"]], trans)
    cov = covered(ex["starts"][:-1], f, B)
    mel = [(a, q) for a, q in mel_all if cov(a)]          # only where the file has the song: coverage is apart
    named, bass, acc = roles(B)
    res = dict(file=path, align_cost=round(cost, 3), transposed=trans, tempo_factor=fac,
               parts=len(B["parts"]), drums=len(B["drums"]), coverage=round(len(mel) / max(1, len(mel_all)), 3))
    best = None
    for p in B["parts"]:
        hit, hit_on, nref, span = note_match(mel, onsets(p), f, trans)
        r = prf(hit, nref, span)
        # chance: the same track read one beat off, where the key and register still agree but the notes don't
        hit_c, _, _, _ = note_match(mel, onsets(p), lambda x: f(x) + 1.0, trans)
        r.update(rhythm=round(hit_on / nref, 3) if nref else 0, chance=round(hit_c / nref, 3) if nref else 0,
                 name=p["name"], prog=p["prog"], notes=len(p["notes"]))
        if best is None or r["f"] > best["f"]:
            best = r
        if p is named:
            res["melody_named"] = r
    res["melody_best"] = best
    res["melody_named_is_best"] = bool(named) and best["name"] == named["name"]
    for a in ex["chords"]:
        mel_part = named or next((p for p in B["parts"] if p["name"] == best["name"]), None)
        res["chords_" + a] = chord_measures([c for c in ex["chords"][a] if cov(c[0])], f, B, trans, mel_part, bass)
    res["bass_track"] = bass["name"] if bass else None
    return res


def pair_check(pa, pb):
    A, B = load_midi(pa), load_midi(pb)
    if not A["parts"] or not B["parts"]:
        return dict(a=pa, b=pb, error="no pitched notes")
    res = dict(a=pa, b=pb)
    cost, trans, fac, wp = align(A, B)
    if fac != 1:
        B = scale_version(B, fac)
    c = copy_overlap(A, B, trans, fac)
    res["copy"] = dict(overlap=c[0], same_length_velocity=c[1], chance=c[2], is_copy=is_copy(c))
    allA = [(a, q) for p in A["parts"] for a, b, q in p["notes"]]
    allB = [(a, q) for p in B["parts"] for a, b, q in p["notes"]]
    f = bar_map(wp, bars_of(A), allA, allB, trans)
    cov = covered(bars_of(A), f, B)
    res.update(align_cost=round(cost, 3), transposed=trans, tempo_factor=fac,
               coverage=round(sum(1 for a, q in allA if cov(a)) / max(1, len(allA)), 3))
    ma, ba, acca = roles(A)
    mb, bb, accb = roles(B)

    def both_ways(pa_, pb_):
        h1, _, n1, s1 = note_match([x for x in onsets(pa_) if cov(x[0])], onsets(pb_), f, trans)
        return dict(prf(h1, n1, s1), a=pa_["name"], b=pb_["name"])

    if ma and mb:
        res["melody"] = both_ways(ma, mb)
        res["melody_how"] = "named in both"
    else:
        ca, cb = melody_candidates(A), melody_candidates(B)
        best = None
        for x, y in itertools.product(ca[:6], cb[:6]):
            r = both_ways(x, y)
            if best is None or r["f"] > best["f"]:
                best = r
        if best:
            res["melody"] = best
            res["melody_how"] = "best-matching pair (no track named for it in %s)" % ("either" if not ma and not mb else "one")
    if ba and bb:
        res["bass"] = both_ways(ba, bb)
    # accompaniment: pitch-class sets per eighth, Jaccard
    def pcsets(parts, mapf, tr):
        d = collections.defaultdict(set)
        for p in parts:
            for a, b, q in p["notes"]:
                x = a
                while x < b:
                    d[round(mapf(x) / STEP)].add((q - tr) % 12)
                    x += STEP
        return d
    sa = pcsets([dict(pp, notes=[n for n in pp["notes"] if cov(n[0])]) for pp in acca], f, 0)
    sb = pcsets(accb, lambda x: x, trans)
    keys = [k for k in sa if sa[k] or sb.get(k)]
    if keys:
        jac = [len(sa[k] & sb.get(k, set())) / len(sa[k] | sb.get(k, set())) for k in keys]
        res["accompaniment_jaccard"] = round(float(np.mean(jac)), 3)
    # drums
    if A["drums"] and B["drums"]:
        dr = {}
        for cls in "ksh":
            da = [(a, 0) for a, c in A["drums"] if c == cls and cov(a)]
            db = [(a, 0) for a, c in B["drums"] if c == cls]
            if da and db:
                h, _, n, s = note_match(da, db, f, 0, tol=0.13)
                dr[cls] = prf(h, n, s)["f"]
        res["drums_f"] = dr
    return res


# ---------------------------------------------------------------- Hooktheory (crowd-made melody and chords)

def hooktheory():
    import gzip
    return json.load(gzip.open(HOOKTHEORY, "rt", encoding="utf-8"))


def hook_version(seg):
    """A Hooktheory section as a version: melody (pitch 60 + 12 * octave + pitch class) and chords (root position
    tones from c3 up), with its chord list [(start, end, root pc, tones)] and its bar starts."""
    an = seg["annotations"]
    mel = [(n["onset"], n["offset"], 60 + 12 * n["octave"] + n["pitch_class"]) for n in an.get("melody") or []]
    chords, ch = [], []
    for h in an.get("harmony") or []:
        tones = [0]
        for iv in h["root_position_intervals"]:
            tones.append(tones[-1] + iv)
        r = h["root_pitch_class"]
        chords.append((h["onset"], h["offset"], r, tuple((r + t) % 12 for t in tones)))
        for t in tones:
            ch.append((h["onset"], h["offset"], 48 + r + t))
    bpb = an["meters"][0]["beats_per_bar"] if an.get("meters") else 4
    unit = an["meters"][0]["beat_unit"] if an.get("meters") else 4
    q = 4.0 / unit                       # Hooktheory counts beats in the meter's unit; ours are quarters
    mel = [(a * q, b * q, p) for a, b, p in mel]
    ch = [(a * q, b * q, p) for a, b, p in ch]
    chords = [(a * q, b * q, r, t) for a, b, r, t in chords]
    nb = an.get("num_beats") or int(max([b for a, b, p in mel + ch] + [4]) / q)
    bpm = None
    al = (seg.get("alignment") or {}).get("refined") or (seg.get("alignment") or {}).get("user")
    if al and len(al["beats"]) >= 2 and al["times"][-1] > al["times"][0]:
        bpm = 60.0 * (al["beats"][-1] - al["beats"][0]) / (al["times"][-1] - al["times"][0]) * q
    v = dict(path="hooktheory:" + seg["hooktheory"]["id"], drums=[], bpm=bpm,
             parts=[dict(key=(0, 0), name="melody", prog=0, notes=mel), dict(key=(1, 0), name="chords", prog=0, notes=ch)])
    return v, chords, [i * bpb * q for i in range(int(nb / bpb) + 1)]


def hook_vs_midi(seg, path):
    """A Hooktheory section against an exact MIDI of the whole piece: its melody against the MIDI's best-matching
    track, its chords against the MIDI's bass and other notes."""
    A, chords, bars = hook_version(seg)
    B = load_midi(path)
    cost, trans, fac, wp = align(A, B, weightsA={"melody": 1.0, "chords": 0.6}, subseq=True, transpositions=3)
    if fac != 1:
        B = scale_version(B, fac)
    mel = [(a, p) for a, b, p in A["parts"][0]["notes"]]
    f = bar_map(wp, bars[:-1] or [0], mel, [(a, q) for p in B["parts"] for a, b, q in p["notes"]], trans)
    best = None
    for p in B["parts"]:
        hit, hit_on, nref, span = note_match(mel, onsets(p), f, trans)
        hit_c, _, _, _ = note_match(mel, onsets(p), lambda x: f(x) + 1.0, trans)
        r = prf(hit, nref, span)
        r.update(rhythm=round(hit_on / nref, 3) if nref else 0, chance=round(hit_c / nref, 3) if nref else 0, name=p["name"])
        if best is None or r["f"] > best["f"]:
            best = r
    named, bass, acc = roles(B)
    mel_part = next((p for p in B["parts"] if best and p["name"] == best["name"]), None)

    def cm():         # as chord_measures, with the chord's tones as Hooktheory gives them
        accn = [n for p in B["parts"] if p is not mel_part and p is not bass for n in p["notes"]]
        song = np.zeros(12)
        for a, b, q in accn:
            song[(q - trans) % 12] += b - a
        song = song / song.sum() if song.sum() else song
        ro = rt = to = tt = ch = 0.0
        for s, e, r, tones in chords:
            lo, hi = f(s), f(e)
            if hi <= lo:
                continue
            w = e - s
            hb, ha = np.zeros(12), np.zeros(12)
            for a, b, q in (bass["notes"] if bass else []):
                ov = min(b, hi) - max(a, lo)
                if ov > 0:
                    hb[(q - trans) % 12] += ov
            for a, b, q in accn:
                ov = min(b, hi) - max(a, lo)
                if ov > 0:
                    ha[(q - trans) % 12] += ov
            if hb.sum():
                rt += w
                ro += w * (int(np.argmax(hb)) == r)
            if ha.sum():
                tt += w
                to += w * sum(ha[t] for t in set(tones)) / ha.sum()
                ch += w * sum(song[t] for t in set(tones))
        return dict(bass_root=round(float(ro / rt), 3) if rt else None, chord_tones=round(float(to / tt), 3) if tt else None,
                    chord_tones_chance=round(float(ch / tt), 3) if tt else None)

    return dict(id=seg["hooktheory"]["id"], song=seg["hooktheory"]["song"], file=path,
                align_cost=round(cost, 3), transposed=trans, tempo_factor=fac, notes=len(mel), chords=len(chords),
                melody_best=best, chords_vs_midi=cm(), bass_track=bass["name"] if bass else None)


def hook_vs_rs200(seg, ex):
    """A Hooktheory section against the RS 200 experts: its melody against the expert melody, its chord roots
    against each expert's."""
    A, chords, bars = hook_version(seg)
    B = expert_version(ex)
    cost, trans, fac, wp = align(A, B, weightsA={"melody": 1.0, "chords": 0.6}, subseq=True, transpositions=3)
    if fac != 1:
        B = scale_version(B, fac)
    mel = [(a, p) for a, b, p in A["parts"][0]["notes"]]
    f = bar_map(wp, bars[:-1] or [0], mel, [(a, q) for a, b, q in B["parts"][0]["notes"]], trans)
    hit, hit_on, nref, span = note_match(mel, onsets(B["parts"][0]), f, trans)
    hit_c, _, _, _ = note_match(mel, onsets(B["parts"][0]), lambda x: f(x) + 1.0, trans)
    res = dict(id=seg["hooktheory"]["id"], song=seg["hooktheory"]["song"], rs200=ex["slug"], align_cost=round(cost, 3),
               transposed=trans, tempo_factor=fac, melody=dict(prf(hit, nref, span), rhythm=round(hit_on / max(1, nref), 3),
                                                              chance=round(hit_c / max(1, nref), 3)))
    for a, ech in ex["chords"].items():
        ok = tot = 0.0
        for s, e, r, tones in chords:
            mid = f((s + e) / 2) / fac
            er = next((rr for ss, ee, rr, qq in ech if ss <= mid < ee), None)
            if er is None:
                continue
            tot += e - s
            ok += (e - s) * ((r + trans) % 12 == er)
        res["root_vs_" + a] = round(ok / tot, 3) if tot else None
    return res


def run_hooktheory_rs200(out_path):
    """Hooktheory sections of RS 200 songs against the experts."""
    import unicodedata

    def norm(s):
        s = unicodedata.normalize("NFKD", s).lower()
        return re.sub(r"[^a-z0-9]", "", re.sub(r"\(.*?\)", "", s).replace("&", "and"))

    d = hooktheory()
    res = dict(rs200=[])
    rs = {}
    for line in open(os.path.join(RS200, "rs200.txt"), encoding="latin-1"):
        p = line.rstrip("\n").split("\t")
        if len(p) >= 5 and p[1].strip().isdigit():
            a = norm(p[3])
            rs[(a[3:] if a.startswith("the") else a, norm(p[2]))] = p[0]
    for k, seg in d.items():
        h = seg["hooktheory"]
        if "MELODY" not in seg["tags"]:
            continue
        a = norm(h["artist"].replace("-", " "))
        a = a[3:] if a.startswith("the") else a
        slug = rs.get((a, norm(h["song"].split("---")[0].replace("-", " "))))
        if not slug:
            continue
        ex = load_rs200(slug)
        if not ex:
            continue
        try:
            r = hook_vs_rs200(seg, ex)
            res["rs200"].append(r)
            print("rs200", slug, r["melody"]["recall"], r.get("root_vs_dt"), r.get("root_vs_tdc"), flush=True)
        except Exception as e:
            print("rs200 error", slug, repr(e))
    json.dump(res, open(out_path, "w", encoding="utf-8"), indent=1)


# ---------------------------------------------------------------- a fan's vocal line against the producer's own

VOCAL_NAME = re.compile(r"vocal|voice|vox|melo|miku|gumi|lead$|^lead\b|sing|歌|ボーカル", re.I)


def vocal_check(official, fan, fan_tracks=None):
    """A fan transcription's vocal track(s) against the producer's own vocal MIDI (e.g. guide-melody files given away for cover singers):
    for the official lead line, the share of its notes the fan's best-matching vocal track has (pitch class, onset
    within a sixteenth), only where the fan's file covers the song. fan_tracks: a regex for the fan's vocal tracks."""
    A = load_midi(official)
    A["parts"] = [dict(p, notes=[n for n in p["notes"] if n[2] > 40]) for p in A["parts"]]   # the C2 sync note
    lead = max((p for p in A["parts"] if re.search(r"lead|main", p["name"], re.I) and not re.search(r"harm|oc|lo|hi|sub|fx|_x", p["name"], re.I)),
               key=lambda p: len(p["notes"]), default=None) or max(A["parts"], key=lambda p: len(p["notes"]))
    B = load_midi(fan)
    rx = re.compile(fan_tracks, re.I) if fan_tracks else VOCAL_NAME
    voc = [p for p in B["parts"] if rx.search(p["name"])]
    if not voc:
        return dict(official=official, fan=fan, error="no vocal track in %s" % [p["name"] for p in B["parts"]])
    Bv = dict(B, parts=voc, drums=[])
    Av = dict(A, parts=[lead], drums=[])
    cost, trans, fac, wp = align(Av, Bv)
    if fac != 1:
        Bv = scale_version(Bv, fac)
    bars = bars_of(Av)
    allA = onsets(lead)
    f = bar_map(wp, bars, allA, [(a, q) for p in Bv["parts"] for a, b, q in p["notes"]], trans)
    cov = covered(bars, f, Bv)
    ref = [x for x in allA if cov(x[0])]
    best = None
    for p in Bv["parts"]:
        hit, hit_on, nref, span = note_match(ref, onsets(p), f, trans)
        hit_c, _, _, _ = note_match(ref, onsets(p), lambda x: f(x) + 1.0, trans)
        r = prf(hit, nref, span)
        r.update(rhythm=round(hit_on / max(1, nref), 3), chance=round(hit_c / max(1, nref), 3), name=p["name"])
        if best is None or r["f"] > best["f"]:
            best = r
    return dict(official=os.path.basename(official), fan=fan, official_track=lead["name"],
                align_cost=round(cost, 3), transposed=trans, tempo_factor=fac,
                coverage=round(len(ref) / max(1, len(allA)), 3), vocal=best)


# ---------------------------------------------------------------- RWC Popular: its MIDI files against the recordings

CHORD_Q = {"maj": (0, 4, 7), "min": (0, 3, 7), "dim": (0, 3, 6), "aug": (0, 4, 8), "maj7": (0, 4, 7, 11),
           "min7": (0, 3, 7, 10), "7": (0, 4, 7, 10), "dim7": (0, 3, 6, 9), "hdim7": (0, 3, 6, 10), "maj6": (0, 4, 7, 9),
           "min6": (0, 3, 7, 9), "sus4": (0, 5, 7), "sus2": (0, 2, 7), "9": (0, 4, 7, 10, 2), "maj9": (0, 4, 7, 11, 2),
           "min9": (0, 3, 7, 10, 2), "minmaj7": (0, 3, 7, 11)}
NOTE_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def harte(label):
    """'Ab:min7/b3' -> (root pc, tones) or None for N/X."""
    m = re.match(r"^([A-G])([b#]*)(?::([^/(]*))?(?:\(([^)]*)\))?(?:/(.*))?$", label.strip())
    if not m:
        return None
    r = (NOTE_PC[m.group(1)] + m.group(2).count("#") - m.group(2).count("b")) % 12
    q = m.group(3) or "maj"
    tones = set((r + i) % 12 for i in CHORD_Q.get(q, CHORD_Q["min" if q.startswith("min") else "maj"]))
    return r, tones


def tick_seconds(m):
    """A function tick -> seconds from a midilib read's tempo map."""
    tpb = m["tpb"]
    tm = sorted(m["tempos"]) or [(0, 120.0)]
    if tm[0][0] != 0:
        tm = [(0, 120.0)] + tm
    marks, s = [], 0.0
    for i, (t, b) in enumerate(tm):
        marks.append((t, s, b))
        if i + 1 < len(tm):
            s += (tm[i + 1][0] - t) / tpb * 60.0 / b
    ts = [x[0] for x in marks]
    import bisect

    def f(t):
        k = bisect.bisect_right(ts, t) - 1
        t0, s0, b = marks[max(0, k)]
        return s0 + (t - t0) / tpb * 60.0 / b
    return f


def rwc_check(piece, z):
    """One RWC-P piece: its aligned MIDI's vocal track against the annotated sung pitch (f0), its other notes against
    the annotated chords."""
    base = "rwc-annotations-main/01_annotations_preprocessed/"
    import io, csv, tempfile
    voc = {r["RWCID"]: r for r in csv.DictReader(io.StringIO(z.read(base + "MIDI_aligned/metadata_mapping_vocals.csv").decode("utf-8")), delimiter=";")}
    tmp = os.path.join(tempfile.gettempdir(), "rwc_%s.mid" % piece)
    open(tmp, "wb").write(z.read(base + "MIDI_aligned/RWC-P/%s.mid" % piece))
    m = midilib.read(tmp)
    sec = tick_seconds(m)
    names = [t["name"] for t in m["tracks"]]
    vname = (voc.get(piece) or {}).get("MIDITrackName", "MELODY")
    vtr = [i for i, n in enumerate(names) if n == vname]
    if not vtr:
        return dict(piece=piece, error="no vocal track %s" % vname)
    vtr = vtr[0]
    f0 = []
    for ln in z.read(base + "melody/RWC-P/%s.csv" % piece).decode("utf-8").splitlines()[1:]:
        t, f = ln.split(";")
        f0.append(float(f))
    f0 = np.array(f0)
    devs = []
    octs = collections.Counter()
    for on, off, tr, ch, p, v in m["notes"]:
        if tr != vtr or ch in m["drum_channels"]:
            continue
        a, b = sec(on), sec(off)
        i0, i1 = int((a + 0.25 * (b - a)) * 100), int((a + 0.75 * (b - a)) * 100) + 1
        seg = f0[i0:i1]
        seg = seg[seg > 0]
        if len(seg) < 3:
            continue
        sung = 69 + 12 * np.log2(np.median(seg) / 440.0)
        d = (sung - p + 6) % 12 - 6
        devs.append(d)
        octs[int(round((sung - p) / 12.0))] += 1
    # the recording's own tuning (its A may not be 440): the median deviation is taken out before rounding
    tune = float(np.median(devs)) if devs else 0.0
    dd = [abs(x - tune) for x in devs]
    tot = len(dd)
    ok = sum(x < 0.5 for x in dd)
    near = sum(x < 1.5 for x in dd)
    chords = []
    for ln in z.read(base + "chords/RWC-P/%s.csv" % piece).decode("utf-8").splitlines()[1:]:
        s, e, lab = ln.split(";")
        h = harte(lab)
        if h:
            chords.append((float(s), float(e), h[0], h[1]))
    acc = [(sec(on), sec(off), p) for on, off, tr, ch, p, v in m["notes"] if tr != vtr and ch not in m["drum_channels"]]
    bass_tr = [i for i, n in enumerate(names) if "BASS" in n.upper()]
    bassn = [(sec(on), sec(off), p) for on, off, tr, ch, p, v in m["notes"] if tr in bass_tr and ch not in m["drum_channels"]]
    song = np.zeros(12)
    for a, b, p in acc:
        song[p % 12] += b - a
    song /= max(song.sum(), 1e-9)
    tone = ch_ = tw = ro = rw = 0.0
    import bisect
    accs = sorted(acc)
    starts = [x[0] for x in accs]
    for s, e, r, tones in chords:
        h = np.zeros(12)
        k = bisect.bisect_left(starts, s - 30)
        for a, b, p in accs[k:bisect.bisect_right(starts, e)]:
            ov = min(b, e) - max(a, s)
            if ov > 0:
                h[p % 12] += ov
        if h.sum() > 0:
            tw += e - s
            tone += (e - s) * sum(h[t] for t in tones) / h.sum()
            ch_ += (e - s) * sum(song[t] for t in tones)
        hb = np.zeros(12)
        for a, b, p in bassn:
            ov = min(b, e) - max(a, s)
            if ov > 0:
                hb[p % 12] += ov
        if hb.sum() > 0:
            rw += e - s
            ro += (e - s) * (int(np.argmax(hb)) == r)
    os.remove(tmp)
    return dict(piece=piece, vocal_notes=tot, tuning_cents=round(tune * 100), vocal_pitch=round(ok / tot, 3) if tot else None,
                vocal_within_semitone=round(near / tot, 3) if tot else None, octave_offsets=dict(octs),
                chord_tones=round(float(tone / tw), 3) if tw else None, chord_tones_chance=round(float(ch_ / tw), 3) if tw else None,
                bass_root=round(float(ro / rw), 3) if rw else None)


def run_rwc(out_path):
    z = zipfile.ZipFile(RWC_ZIP)
    res = []
    for i in range(1, 101):
        piece = "RWC_P%03d" % i
        try:
            r = rwc_check(piece, z)
        except KeyError as e:
            r = dict(piece=piece, error=repr(e))
        res.append(r)
        print(r, flush=True)
    json.dump(res, open(out_path, "w", encoding="utf-8"), indent=1)


# ---------------------------------------------------------------- RS 200 over the Lakh files

def rs200_lakh():
    import unicodedata

    def norm(s):
        s = unicodedata.normalize("NFKD", s).lower()
        s = re.sub(r"\(.*?\)", "", s)
        return re.sub(r"[^a-z0-9]", "", s.replace("&", "and"))

    base = LAKH
    lak = {}
    for a in os.listdir(base):
        if not os.path.isdir(os.path.join(base, a)):
            continue
        for fn in os.listdir(os.path.join(base, a)):
            t = re.sub(r"(\.\d+)?\.mid$", "", fn)
            lak.setdefault((norm(a), norm(t)), []).append(os.path.join(base, a, fn))
    out = {}
    for line in open(os.path.join(RS200, "rs200.txt"), encoding="latin-1"):
        p = line.rstrip("\n").split("\t")
        if len(p) < 5 or not p[1].strip().isdigit():
            continue
        slug, title, artist = p[0], p[2], p[3]
        a = norm(artist)
        a2 = a[3:] if a.startswith("the") else a
        t = norm(title)
        files = [fn for k, fs in lak.items() if k[0] in (a, a2, "the" + a2)
                 and (k[1] == t or (len(k[1]) > 4 and (k[1].startswith(t) or t.startswith(k[1])))) for fn in fs]
        if files:
            out[slug] = dict(title=title, artist=artist, year=p[4], files=sorted(files))
    return out


def run_rs200(out_path, only=None):
    songs = rs200_lakh()
    results = {}
    if os.path.exists(out_path):
        results = json.load(open(out_path, encoding="utf-8"))
    for slug, s in songs.items():
        if only and slug not in only:
            continue
        if slug in results:
            continue
        ex = load_rs200(slug)
        if not ex:
            continue
        import hashlib
        seen, files, dupes = {}, [], []
        for fn in s["files"]:
            h = hashlib.md5(open(fn, "rb").read()).hexdigest()
            if h in seen:
                dupes.append([fn, seen[h]])
            else:
                seen[h] = fn
                files.append(fn)
        s = dict(s, files=list(files), identical=dupes)
        r = dict(s, experts_root_agree=experts_agree(ex), expert=[], pairs=[])
        for fn in files:
            try:
                r["expert"].append(expert_check(ex, fn))
            except Exception as e:
                r["expert"].append(dict(file=fn, error=repr(e)))
        for x, y in itertools.combinations(files[:8], 2):
            try:
                r["pairs"].append(pair_check(x, y))
            except Exception as e:
                r["pairs"].append(dict(a=x, b=y, error=repr(e)))
        results[slug] = r
        print(slug, len(s["files"]), "files;", " ".join("%.2f" % e["melody_best"]["recall"] for e in r["expert"] if "melody_best" in e), flush=True)
        json.dump(results, open(out_path, "w", encoding="utf-8"), indent=1)
    return results


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="How far a transcription can be trusted, part by part.")
    ap.add_argument("--rs200", help="folder of the RS 200 release's files")
    ap.add_argument("--lakh", help="the Lakh MIDI dataset's extracted clean_midi folder")
    ap.add_argument("--rwc", help="the rwc-annotations repository's zip")
    ap.add_argument("--hooktheory", help="Hooktheory.json.gz")
    ap.add_argument("cmd", choices=["pair", "vocal", "expert", "rs200", "rwc", "hook-midi", "hook-rs200"])
    ap.add_argument("args", nargs="*")
    a = ap.parse_args()
    RS200, LAKH, RWC_ZIP, HOOKTHEORY = a.rs200, a.lakh, a.rwc, a.hooktheory
    need = {"expert": ["rs200"], "rs200": ["rs200", "lakh"], "rwc": ["rwc"], "hook-midi": ["hooktheory"],
            "hook-rs200": ["hooktheory", "rs200"]}.get(a.cmd, [])
    for k in need:
        if not getattr(a, k):
            ap.error("%s needs --%s" % (a.cmd, k))
    x = a.args
    if a.cmd == "expert":
        print(json.dumps(expert_check(load_rs200(x[0]), x[1]), indent=1))
    elif a.cmd == "pair":
        print(json.dumps(pair_check(x[0], x[1]), indent=1))
    elif a.cmd == "rs200":
        run_rs200(x[0], set(x[1:]) or None)
    elif a.cmd == "rwc":
        run_rwc(x[0])
    elif a.cmd == "hook-midi":
        print(json.dumps(hook_vs_midi(hooktheory()[x[0]], x[1]), indent=1, ensure_ascii=False))
    elif a.cmd == "hook-rs200":
        run_hooktheory_rs200(x[0])
    elif a.cmd == "vocal":
        print(json.dumps(vocal_check(x[0], x[1], x[2] if len(x) > 2 else None), indent=1, ensure_ascii=False))
