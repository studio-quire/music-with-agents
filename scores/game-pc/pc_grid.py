"""pc_grid.py: put PC game music read by pc_formats.py on a beat grid, measure how well it sits there, and write a
Standard MIDI File at 480 ticks a beat for midi_score.py.

Two ways to the grid (a third, Organya's, is stated in the file: pc_formats.org_grid):
  from_tempo_map(r, origin)  the file keeps its sequencer's tempo events (Arena's XMI): beats follow from them, each
                             tempo change put back on its sixteenth and the start nudged by up to 3 ticks
  fit(r)                     the file has only a clock (MUS at 140 Hz, Daggerfall's HMI conversions at ~119.6 Hz): the
                             beat length and phase are searched for, stretches that fit badly get their own tempo, and
                             the beat phase, meter (3 or 4) and downbeat are guessed from accents. The pitches and the
                             onsets' order and spacing are the file's; which beat is "one" and whether the bar is 3 or 4
                             beats are guesses (override with beat / meter / downbeat)

Either way the onsets are measured against the grid found (measure()): the share within one clock tick of a
sixteenth, else of a sixteenth triplet, else of a 32nd or 64th, else off, beside the share a random onset would land
on a sixteenth. A sequenced piece sits within the clock's rounding; a passage played in by hand scatters by tens of
ms and shows as "off". pc_score.py puts the numbers in each score's header.
"""
import struct, math, collections
import numpy as np

PPQ = 480


# ---------------------------------------------------------------- the measurement

def _dist(b, k):
    """distance in beats from each position to the nearest point of a grid of k per beat"""
    return np.abs(b * k - np.round(b * k)) / k


def measure(beats, sec_per_beat, tol_ms):
    """beats: onset positions in beats (unique), sec_per_beat a number or one per onset; tol_ms the clock's rounding
    allowance. -> shares of onsets on sixteenths, else on sixteenth triplets, else on 32nds or 64ths, else off; the
    share a random onset would land on a sixteenth by chance; the median and 90th-percentile distance (ms) to the
    nearest of those grids."""
    b = np.asarray(beats, dtype=float)
    if not len(b):
        return {}
    spb = np.asarray(sec_per_beat, dtype=float) * 1000 if np.ndim(sec_per_beat) else sec_per_beat * 1000.0
    d16, d12, d8, d16th = _dist(b, 4) * spb, _dist(b, 12) * spb, _dist(b, 8) * spb, _dist(b, 16) * spb
    on16 = d16 <= tol_ms
    trip = ~on16 & (d12 <= tol_ms)
    on32 = ~on16 & ~trip & (np.minimum(d8, d16th) <= tol_ms)
    near = np.minimum(np.minimum(d16, d12), np.minimum(d8, d16th))
    chance = float(np.mean(np.minimum(1.0, 4 * 2 * tol_ms / spb)))
    return dict(onsets=int(len(b)), on16=round(float(on16.mean()), 3), on_triplet=round(float(trip.mean()), 3),
                on32=round(float(on32.mean()), 3), off=round(float(1 - on16.mean() - trip.mean() - on32.mean()), 3),
                chance16=round(chance, 3), tol_ms=round(tol_ms, 1),
                median_ms=round(float(np.median(near)), 1), p90_ms=round(float(np.percentile(near, 90)), 1))


# ---------------------------------------------------------------- grid from a tempo map (XMI)

def _tempo_events(r):
    return sorted((t, 60e6 / int.from_bytes(p, "big")) for t, ty, p in r["meta"]
                  if ty == 0x51 and len(p) == 3 and int.from_bytes(p, "big"))


def _timesigs(r):
    return sorted((t, p[0], 2 ** p[1]) for t, ty, p in r["meta"] if ty == 0x58 and len(p) >= 2)


def from_tempo_map(r, origin=None):
    """Beats from the file's own tempo events, counted from origin (default: the second time signature, i.e. after the
    one-eighth lead-in bar Miles' converter leaves at the start, or tick 0). Returns a grid dict for retick()."""
    hz = r["hz"]
    tempos = _tempo_events(r) or [(0, 120.0)]
    ts = _timesigs(r)
    if origin is None:
        origin = ts[1][0] if len(ts) > 1 and ts[0][1:] in ((1, 8), (1, 4)) else 0
    tt = [t for t, _ in tempos]

    def bpm(t):
        i = max(0, np.searchsorted(tt, t, side="right") - 1)
        return tempos[i][1]
    # beats at each tempo change, counted from origin. The converter rounded every event to its clock, so each change's
    # position is put back on the nearest sixteenth (where a sequencer's tempo events sit), which stops a long run of
    # changes (a written-in rubato) from drifting off the grid.
    pts = sorted(set([origin] + [t for t in tt if t > origin]))
    cum = {origin: 0.0}
    for a, b_ in zip(pts, pts[1:]):
        x = cum[a] + (b_ - a) * bpm(a) / (60.0 * hz)
        cum[b_] = round(x * 4) / 4 if abs(x * 4 - round(x * 4)) < 0.25 else x

    def raw_beat(t):
        if t <= origin:
            return (t - origin) * bpm(origin) / (60.0 * hz)
        i = np.searchsorted(pts, t, side="right") - 1
        a = pts[i]
        return cum[a] + (t - a) * bpm(a) / (60.0 * hz)
    # the start itself is rounded too: try the origin a few ticks either way, keeping the one that puts most onsets on
    # the sixteenth-triplet grid (which holds the sixteenths)
    ons = sorted(set(n[0] for n in r["notes"]))
    best = (-1, 0.0)
    for dt in np.arange(-3, 3.01, 0.25):
        b = np.array([raw_beat(o + dt) for o in ons])
        d = _dist(b, 12) * np.array([60000.0 / bpm(o) for o in ons])
        s = np.mean(d <= 1000.0 / hz)
        if s > best[0] + 1e-9 or (abs(s - best[0]) < 1e-9 and abs(dt) < abs(best[1])):
            best = (s, float(dt))
    delta = best[1]

    def beat(t):
        return raw_beat(t + delta)
    tmap = [(0.0, bpm(origin))] + [(cum[t], bpm(t)) for t in pts[1:]]
    sigs = [(round(beat(t) * 4) / 4, n, d) for t, n, d in ts if t >= origin] or [(0.0, 4, 4)]
    if sigs[0][0] > 0:
        sigs.insert(0, (0.0, 4, 4))
    return dict(kind="tempo map", beat=beat, tempos=tmap, timesigs=sigs, origin=origin, delta=delta,
                spb=lambda t: 60.0 / bpm(t))


# ---------------------------------------------------------------- grid by search (MUS, played-in MIDI)

def _score(ons, B, tol, fine=False):
    """(chance-corrected share, share, phase) of onsets within tol ticks of a sixteenth grid of beat length B."""
    s = B / 4.0
    if fine:
        phases = np.arange(0, s, 0.1)
    else:
        ang = 2 * np.pi * (ons % s) / s
        phases = [(math.atan2(np.sin(ang).sum(), np.cos(ang).sum()) % (2 * np.pi)) * s / (2 * np.pi)]
    best = (-1, 0)
    for ph in phases:
        rr = (ons - ph) % s
        hit = np.mean(np.minimum(rr, s - rr) <= tol)
        if hit > best[0]:
            best = (hit, ph)
    chance = min(1.0, 2 * tol / s)
    return (best[0] - chance) / (1 - chance + 1e-9), best[0], best[1]


def _beat_search(ons, hz, tol, bpm_range):
    """The beat (40-260 BPM) whose sixteenths the onsets fit best; it may be a half or a third of the one to write, so
    the one returned is its relative in bpm_range whose sixteenths fit best, near ties going to ~120 BPM."""
    lo, hi = 60.0 * hz / 260, 60.0 * hz / 40
    Bs = np.arange(lo, hi, 0.02 * max(1.0, hz / 140.0))
    sc = np.array([_score(ons, B, tol)[0] for B in Bs])
    top = np.argsort(-sc)[:40]
    fine = max(((_score(ons, Bs[i], tol, True)[0], Bs[i]) for i in top))[1]
    fine = float(max(np.linspace(fine * 0.997, fine * 1.003, 61), key=lambda B: _score(ons, B, tol, True)[0]))
    cands = [fine * k for k in (1, 2, 3, 4, 1.5, 2 / 3., 0.5, 1 / 3., 0.25)
             if bpm_range[0] <= 60.0 * hz / (fine * k) <= bpm_range[1]]
    beat = fine
    if cands:
        ks = [(_score(ons, B, tol, True)[0], B) for B in cands]
        top_k = max(k for k, B in ks)
        beat = min((B for k, B in ks if k >= top_k - 0.02), key=lambda B: abs(math.log(60.0 * hz / B / 120)))
    return float(max(np.linspace(beat * 0.998, beat * 1.002, 41), key=lambda B: _score(ons, B, tol, True)[0]))


def _on_any(ons, B, ph, tol):
    """per onset: within tol ticks of a sixteenth triplet, 64th or 32nd triplet of the grid (B, ph) (which hold the
    sixteenths and 32nds)"""
    q = (ons - ph) / B
    return np.minimum(np.minimum(_dist(q, 12), _dist(q, 16)), _dist(q, 24)) * B <= tol


def _accents(notes, beat_of):
    """weight on each whole beat: low notes, kicks and crashes, long notes"""
    w = collections.Counter()
    for on, off, ch, p, v in notes:
        q = beat_of(on)
        if abs(q - round(q)) > 0.08:
            continue
        wt = 3.0 if ch == 9 and p in (35, 36, 49, 57, 52, 55) else 0.5 if ch == 9 else 2.0 if p < 48 else 1.0
        if beat_of(off) - q >= 1.5:
            wt += 1.0
        w[int(round(q))] += wt
    return w


def _beat_phase(notes, B, ph, lo=-1e18, hi=1e18):
    """The sixteenth grid's phase fixes the beat only up to a sixteenth: take the one of the four whose beats carry the
    most weight (every onset, more for low notes, kicks, crashes and long notes)."""
    best = None
    for j in range(4):
        p = ph + j * B / 4.0
        w = _accents([n for n in notes if lo <= n[0] < hi], lambda t: (t - p) / B)
        n_on = sum(1 for n in notes if lo <= n[0] < hi and abs((n[0] - p) / B - round((n[0] - p) / B)) <= 0.08)
        score = sum(w.values()) + n_on
        if best is None or score > best[0]:
            best = (score, p)
    return best[1]


def _downbeat(w, m):
    tot = max(1e-9, sum(w.values()))
    return max(((sum(v for bi, v in w.items() if (bi - d) % m == 0) / tot * m, d) for d in range(m)))


def fit(r, beat=None, tol=None, meter=None, downbeat=None, bpm_range=(75, 185), segments=True):
    """Search the beat length (in clock ticks) and phase that put the most onsets on a sixteenth grid. Where a stretch
    of the piece then sits badly (a section at another tempo), that stretch is searched again by itself and gets its
    own tempo, its bars realigned to its own accents. beat / meter (beats a bar) / downbeat (0..meter-1) override."""
    hz = r["hz"]
    ons = np.asarray(sorted(set(n[0] for n in r["notes"])), dtype=float)
    tol = tol if tol is not None else 0.75 * max(1.0, hz / 140.0)     # a clock rounds by half a tick
    B0 = beat or _beat_search(ons, hz, tol, bpm_range)
    k0, _, ph0 = _score(ons, B0, tol, True)
    ph0 = _beat_phase(r["notes"], B0, ph0)
    segs = [(-1e18, B0, ph0)]                      # (start tick, beat length, phase)
    if segments and beat is None and len(ons) >= 96:
        near = _on_any(ons, B0, ph0, tol)
        W = 32
        bad = [near[i:i + W].mean() < 0.8 for i in range(0, len(ons), W)]
        runs, i = [], 0
        while i < len(bad):
            if bad[i]:
                j = i
                while j < len(bad) and bad[j]:
                    j += 1
                if j - i >= 3:
                    runs.append((i * W, min(len(ons), j * W)))
                i = j
            else:
                i += 1
        for a, b in runs:
            sub = ons[a:b]
            Bs = _beat_search(sub, hz, tol, bpm_range)
            _, _, phs = _score(sub, Bs, tol, True)
            if _on_any(sub, Bs, phs, tol).mean() - _on_any(sub, B0, ph0, tol).mean() >= 0.15:
                phs = _beat_phase(r["notes"], Bs, phs, ons[a], ons[b] if b < len(ons) else 1e18)
                segs.append((ons[a], Bs, phs))
                if b < len(ons):
                    segs.append((ons[b], B0, ph0))
    segs.sort()
    # beat count: the first segment from its own downbeat; each later one continues the count at its first onset,
    # keeping that onset's place within the beat on the new grid
    if meter is None:
        best = max((_downbeat(_accents(r["notes"], lambda t: (t - ph0) / B0), m) + (m,) for m in (4, 3)),
                   key=lambda x: x[0] + (0.03 if x[2] == 4 else 0))
        meter, d0 = best[2], best[1]
    else:
        d0 = _downbeat(_accents(r["notes"], lambda t: (t - ph0) / B0), meter)[1]
    if downbeat is not None:
        d0 = downbeat
    first = (ons[0] - ph0) / B0
    o_beat = d0 + meter * math.floor((first - d0) / meter + 1e-6)
    pieces = [(segs[0][0], o_beat, B0, ph0)]      # (start tick, beat count at phase point, B, phase point)
    for s, B, ph in segs[1:]:
        prev = pieces[-1]
        here = (s - prev[3]) / prev[2] - (prev[1] or 0)   # previous grid's count at s
        frac = ((s - ph) / B) % 1.0
        n = round(here - frac)
        pieces.append((s, None, B, s - (n + frac) * B))  # phase point chosen so that count 0 sits there
    starts = [p[0] for p in pieces]

    def beat_of(t):
        i = max(0, int(np.searchsorted(starts, t, side="right")) - 1)
        s, ob, B, ph = pieces[i]
        return (t - ph) / B - (ob or 0)

    def spb(t):
        i = max(0, int(np.searchsorted(starts, t, side="right")) - 1)
        return pieces[i][2] / hz
    tempos, sigs = [(0.0, 60.0 * hz / B0)], [(0.0, meter, 4)]
    for s, _, B, ph in pieces[1:]:
        b0 = beat_of(s)
        tempos.append((b0, 60.0 * hz / B))
        end = starts[starts.index(s) + 1] if starts.index(s) + 1 < len(starts) else 1e18
        seg_notes = [n for n in r["notes"] if s <= n[0] < end]
        if len(seg_notes) >= 64:
            d = _downbeat(_accents(seg_notes, beat_of), meter)[1]
            last_sig = sigs[-1][0]
            first_db = math.ceil(b0 - 1e-6)
            while (first_db - d) % meter:
                first_db += 1
            if (first_db - last_sig) % meter:
                sigs.append((float(first_db), meter, 4))
    k = _score(ons, B0, tol, True)[0]
    return dict(kind="fit", beat=beat_of, tempos=tempos, timesigs=sigs, origin=ph0 + o_beat * B0, beat_ticks=B0,
                bpm=60.0 * hz / B0, kappa=round(k, 4), spb=spb, segments=len(pieces))


# ---------------------------------------------------------------- write

def _vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7F))
        n >>= 7
    return bytes(reversed(out))


def retick(r, g, path, title=None, cut=None, names=None):
    """Write r's notes and controls on grid g as an SMF type 1 at PPQ ticks a beat, one track a channel (named from
    names {channel: name} where given); returns the measurement."""
    beat = g["beat"]
    notes = [n for n in r["notes"] if cut is None or n[0] < cut]
    ev = collections.defaultdict(list)          # channel -> [(tick, order, bytes)]
    lowest = min([beat(n[0]) for n in notes] + [0.0])
    sh = -math.floor(lowest) if lowest < 0 else 0     # never before 0 (whole beats, so the grid holds)

    def tk(t):
        return max(0, int(round((beat(t) + sh) * PPQ)))
    for t, st, a, b in r["ctrl"]:
        if cut is not None and t >= cut:
            continue
        ev[st & 15].append((tk(t), 0, bytes([st, a]) if b is None else bytes([st, a, b])))
    for on, off, ch, p, v in notes:
        a, b = tk(on), tk(off)
        ev[ch].append((a, 2, bytes([0x90 | ch, p, max(1, v)])))
        ev[ch].append((max(b, a + 1), 1, bytes([0x80 | ch, p, 0])))
    meta = []
    if title:
        meta.append((0, 0, b"\xff\x03" + _vlq(len(title.encode("latin-1", "replace"))) + title.encode("latin-1", "replace")))
    for bt, bpm in g["tempos"]:
        us = int(round(60e6 / bpm))
        meta.append((int(round((bt + sh) * PPQ)), 1, b"\xff\x51\x03" + us.to_bytes(3, "big")))
    for i, (bt, n, d) in enumerate(g["timesigs"]):
        at = 0 if i == 0 else int(round((bt + sh) * PPQ))
        meta.append((at, 1, b"\xff\x58\x04" + bytes([n, int(math.log2(d)), 24, 8])))
    for c, nm in (names or {}).items():
        if c in ev:
            b = nm.encode("latin-1", "replace")
            ev[c].append((0, -1, b"\xff\x03" + _vlq(len(b)) + b))
    tracks = [meta] + [ev[c] for c in sorted(ev)]
    chunks = []
    for evs in tracks:
        evs.sort(key=lambda e: (e[0], e[1]))
        body, last = b"", 0
        for t, _, data in evs:
            body += _vlq(t - last) + data
            last = t
        body += b"\x00\xff\x2f\x00"
        chunks.append(b"MTrk" + struct.pack(">I", len(body)) + body)
    with open(path, "wb") as fh:
        fh.write(b"MThd" + struct.pack(">IHHH", 6, 1, len(chunks), PPQ) + b"".join(chunks))
    onsets = sorted(set(n[0] for n in notes))
    return measure([beat(o) for o in onsets], np.array([g["spb"](o) for o in onsets]),
                   max(6.0, min(1000.0 / r["hz"], 8.4)))
