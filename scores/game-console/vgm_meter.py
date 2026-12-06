"""vgm_meter.py: the meter of a piece whose data doesn't say it.

Game sound drivers (and so VGMTrans's MIDI) keep notes and tempo but no bar lines, so a piece in 3/4 would otherwise
be barred in 4/4. This reads the bar from the notes: every onset gets an accent (longer notes, lower notes, chords and
kicks count more), and for each candidate bar (2, 3, 4 or 6 quarter beats; 6/8 and 12/8 when the beat divides in
three) and each place the first downbeat could fall, it measures how much more accent falls on the downbeats, and on
the half-bars, than elsewhere. A downbeat at the very start is favoured (sequences start on a bar line far more often
than not).

estimate(notes, six) -> dict(num, den, pickup (sixteenths before the first full bar), confidence, scores).
notes: [(onset tick, end tick, pitch, is_drum)], six: ticks per sixteenth.
Run as: python -I vgm_meter.py <file.mid> [...]  (prints the estimate, and the file's own meter beside it if it has one)"""
import os, sys, collections, argparse
import numpy as np

PRIOR = 1.5
# bar length in sixteenths -> (num, den, positions of secondary accents within the bar)
CANDIDATES = {
    8: (2, 4, [4]),
    12: (3, 4, [4, 8]),
    16: (4, 4, [8]),
    24: (6, 4, [12]),
}


def accents(notes, six):
    """Accent per sixteenth step from the note onsets."""
    if not notes:
        return np.zeros(1)
    end = max(int(round(n[0] / six)) for n in notes) + 1
    acc = np.zeros(end + 1)
    by_on = collections.defaultdict(list)
    for on, off, p, drum in notes:
        if abs(on / six - round(on / six)) > 0.1:
            continue                       # off the sixteenth grid (triplets, grace notes): no vote
        by_on[int(round(on / six))].append((off - on, p, drum))
    pitched = [n[2] for n in notes if not n[3]]
    lo = np.percentile(pitched, 20) if pitched else 48
    for t, ns in by_on.items():
        a = 0.0
        for dur, p, drum in ns:
            if drum:
                a += 2.0 if p in (35, 36) else 0.7 if p in (38, 40) else 0.2
                continue
            a += min(4.0, max(0.25, dur / six / 4.0)) * (1.6 if p <= lo else 1.0)
        a *= 1.0 + 0.15 * (len(ns) - 1)
        acc[t] = a
    return acc


def estimate(notes, six, prior=PRIOR):
    """prior: how much a downbeat at the start (no pickup) is favoured over the best other phase."""
    acc = accents(notes, six)
    n = len(acc)
    mean = acc.mean() if n else 0.0
    scores = {}
    for L, (num, den, sec) in CANDIDATES.items():
        if n < 2 * L:
            continue
        best = None
        for ph in range(L):
            down = acc[ph::L]
            mids = np.concatenate([acc[ph + s::L] for s in sec]) if sec else np.zeros(1)
            others = np.ones(n, bool)
            others[ph::L] = False
            for s in sec:
                others[ph + s::L] = False
            sc = (down.mean() - acc[others].mean()) / (mean + 1e-9) + 0.35 * (mids.mean() - acc[others].mean()) / (mean + 1e-9)
            if ph == 0:
                sc0 = sc
            if best is None or sc > best[0]:
                best = (sc, ph)
        if best[1] != 0 and best[0] < prior * sc0:
            best = (sc0, 0)
        scores[L] = best
    if not scores:
        return dict(num=4, den=4, pickup=0, confidence=0.0, scores={})
    # 16 and 8 describe the same metre at different bar lengths; 24 and 12 likewise: prefer the shorter only when
    # its downbeats stand out clearly more than the longer one's
    best_L = max(scores, key=lambda L: scores[L][0])
    if best_L == 8 and 16 in scores and scores[16][0] > 0.7 * scores[8][0]:
        best_L = 16
    if best_L == 24 and 12 in scores and scores[12][0] > 0.7 * scores[24][0]:
        best_L = 12
    duple = max((scores[L][0] for L in (8, 16) if L in scores), default=0)
    triple = max((scores[L][0] for L in (12, 24) if L in scores), default=0)
    conf = abs(duple - triple) / (max(duple, triple) + 1e-9)
    num, den, _ = CANDIDATES[best_L]
    ph = scores[best_L][1]
    if best_L in (12, 24):
        # 6/8 rather than 3/4: onsets on the third sixteenth-pair inside beats (positions 2 mod 4) are rare when the
        # pulse is in dotted quarters; compare onsets at 6 and 18 of a 24 cycle (dotted-quarter beats) with 4, 8
        hits = collections.Counter()
        for on, off, p, drum in notes:
            q = on / six
            if abs(q - round(q)) < 0.1:
                hits[(int(round(q)) - ph) % 12] += 1
        dotted = hits[6]
        straight = hits[4] + hits[8]
        if dotted > 1.3 * straight / 2:
            num, den = (6, 8) if best_L == 12 else (12, 8)
    return dict(num=num, den=den, pickup=ph, confidence=round(float(conf), 3),
                scores={str(L): round(float(v[0]), 3) for L, v in scores.items()})


def notes_from_midi(path):
    """-> (notes as estimate() takes them, ticks per sixteenth, the file's time signatures [(tick, num, den)])."""
    import mido
    mf = mido.MidiFile(path, clip=True)
    out = []
    sigs = []
    for tr in mf.tracks:
        t = 0
        on = {}
        for m in tr:
            t += m.time
            if m.type == "time_signature":
                sigs.append((t, m.numerator, m.denominator))
            elif m.type == "note_on" and m.velocity > 0:
                on[(m.channel, m.note)] = t
            elif m.type in ("note_off", "note_on") and (m.channel, m.note) in on:
                out.append((on.pop((m.channel, m.note)), t, m.note, m.channel == 9))
    return out, mf.ticks_per_beat / 4.0, sorted(sigs)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Estimate the meter and first downbeat of MIDI files from their notes.")
    ap.add_argument("files", nargs="+", help="MIDI files")
    for p in ap.parse_args().files:
        notes, six, sigs = notes_from_midi(p)
        e = estimate(notes, six)
        print(os.path.basename(p), "->", "%d/%d" % (e["num"], e["den"]), "pickup", e["pickup"], "conf", e["confidence"],
              e["scores"], "| file:", sigs[:3])
