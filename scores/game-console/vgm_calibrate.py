"""vgm_calibrate.py: which pitch does each sample really sound at, measured on the game's own sound chip?

VGMTrans keeps the game's note numbers; what is heard depends on each sample, and a sample's own pitch can't always be
read from the sample alone (vgm_tuning.py's estimate, measured against this, is wrong for some). For rips libgme plays
(SPC is the one used), this renders each voice of the chip alone (vgm_render, built from vgm_render.c), tracks its
pitch frame by frame, matches each MIDI track to the voice that plays it, and for every sample finds the whole number
of semitones between the written notes and the sound (the offset that makes most frames agree), or calls it a drum
when its frames have no pitch.

calibrate(rip, raw_mid, sf2, render) -> {"lag": s, "scale": x, "map": {track: voice},
"samples": {sample: {"offset": k, "share": agreement, "frames": n}}, "drums": [sample, ...]}
The renderer's path: --render, or the VGM_RENDER environment variable.
Run as: python -I vgm_calibrate.py <rip.spc> <vgmtrans.mid> <vgmtrans.sf2> [--render path]"""
import os, sys, json, shutil, subprocess, tempfile, collections, argparse
import numpy as np
import mido
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sf2lib

RATE = 32000
HOP = 0.025
WIN = 2048
MAX_SECONDS = 120.0        # a first pass through a piece is enough to read every sample it uses, mostly


def render_path(given=None):
    """The compiled vgm_render: given, else $VGM_RENDER; a clear error when neither is there."""
    p = given or os.environ.get("VGM_RENDER")
    if not p:
        raise SystemExit("vgm_render isn't given: build it from vgm_render.c (README.md, Building the tools) and pass "
                         "--render <path> or set VGM_RENDER")
    if not os.path.isfile(p):
        raise SystemExit("vgm_render not found at %s" % p)
    return p


def render_voices(rip, seconds, render):
    """Each of the rip's voices played alone, as float32 mono at RATE. The rip is copied to a plain-ASCII path first
    (a renderer built with MinGW can't open paths with other characters)."""
    with tempfile.TemporaryDirectory() as tmp:
        src = os.path.join(tmp, "rip" + os.path.splitext(rip)[1].lower())
        shutil.copyfile(rip, src)
        rip = src
        out = subprocess.run([render, rip, os.path.join(tmp, "probe.raw"), "0.01"], capture_output=True, text=True)
        if out.returncode or not out.stdout.startswith("voices"):
            raise RuntimeError("vgm_render couldn't play %s: %s" % (rip, (out.stderr or out.stdout).strip()))
        nv = int(out.stdout.split()[1])
        voices = []
        for v in range(nv):
            path = os.path.join(tmp, "v%d.raw" % v)
            subprocess.run([render, rip, path, str(seconds), str(((1 << nv) - 1) & ~(1 << v))], capture_output=True,
                           check=True)
            voices.append(np.fromfile(path, dtype="<i2").astype(np.float32) / 32768.0)
    return voices


def pitch_track(x, fmin=30.0, fmax=3000.0, thresh=0.12, chunk=1500):
    """Batched YIN: -> MIDI pitch per HOP frame (nan where unpitched or silent). Silent frames are skipped and the
    rest done in chunks, to keep memory and time small."""
    hop = int(HOP * RATE)
    n = max(0, (len(x) - WIN) // hop)
    out = np.full(n, np.nan)
    if n == 0:
        return out
    tmax = int(RATE / fmin)
    tmin = int(RATE / fmax)
    w = WIN - tmax
    taus = np.arange(tmax + 1)
    starts = hop * np.arange(n)
    x = x.astype(np.float32)
    c2 = np.concatenate([[0.0], np.cumsum(x.astype(np.float64) ** 2)])
    loud = np.nonzero(np.sqrt((c2[starts + WIN] - c2[starts]) / WIN) > 0.004)[0]
    for c0 in range(0, len(loud), chunk):
        rows = loud[c0:c0 + chunk]
        fr = x[starts[rows][:, None] + np.arange(WIN)[None, :]].astype(np.float64)
        fr -= fr.mean(axis=1, keepdims=True)
        F = np.fft.rfft(fr, 2 * WIN, axis=1)
        acf = np.fft.irfft(F * np.conj(F), axis=1)[:, :tmax + 1]
        cs = np.concatenate([np.zeros((len(rows), 1)), np.cumsum(fr * fr, axis=1)], axis=1)
        d = cs[:, w][:, None] + (cs[:, taus + w] - cs[:, taus]) - 2 * acf * (w / WIN)
        d[:, 0] = 0
        run = np.cumsum(d[:, 1:], axis=1)
        cm = np.ones_like(d)
        cm[:, 1:] = d[:, 1:] * np.arange(1, tmax + 1)[None, :] / np.maximum(run, 1e-12)
        seg = cm[:, tmin:tmax]
        below = seg < thresh
        first = np.where(below.any(axis=1), below.argmax(axis=1), -1)
        for j in np.nonzero(first >= 0)[0]:
            t = first[j]
            while t + 1 < seg.shape[1] and seg[j, t + 1] < seg[j, t]:
                t += 1
            tau = t + tmin
            a_, b_, c_ = cm[j, tau - 1], cm[j, tau], cm[j, min(tau + 1, tmax)]
            den = a_ - 2 * b_ + c_
            sh = max(-1.0, min(1.0, 0.5 * (a_ - c_) / den)) if den > 1e-12 else 0.0
            out[rows[j]] = 69 + 12 * np.log2(RATE / (tau + sh) / 440.0)
    return out


def midi_notes(path, sf):
    """-> [(start s, end s, track, key, sample)] with the sample each note plays (None if not found)."""
    mf = mido.MidiFile(path, clip=True)
    tpb = mf.ticks_per_beat
    tempos = []
    for tr in mf.tracks:
        t = 0
        for m in tr:
            t += m.time
            if m.type == "set_tempo":
                tempos.append((t, m.tempo))
    tempos.sort()
    marks = [(0, 0.0, 500000)]
    for t, tempo in tempos:
        t0, s0, tp0 = marks[-1]
        marks.append((t, s0 + (t - t0) * tp0 / 1e6 / tpb, tempo))

    def sec(tick):
        i = max(j for j in range(len(marks)) if marks[j][0] <= tick)
        t0, s0, tp0 = marks[i]
        return s0 + (tick - t0) * tp0 / 1e6 / tpb

    notes = []
    for ti, tr in enumerate(mf.tracks):
        bank = collections.defaultdict(lambda: [0, 0])
        prog = collections.defaultdict(int)
        on = {}
        t = 0
        for m in tr:
            t += m.time
            if m.type == "control_change" and m.control in (0, 32):
                bank[m.channel][0 if m.control == 0 else 1] = m.value
            elif m.type == "program_change":
                prog[m.channel] = m.program
            elif m.type == "note_on" and m.velocity > 0:
                b = bank[m.channel]
                z = None
                for bk in (b[0] * 128 + b[1], b[0], b[1]):
                    z = sf2lib.zone_for(sf, bk, prog[m.channel], m.note, m.velocity)
                    if z:
                        break
                on[(m.channel, m.note)] = (t, z["sample"] if z else None)
            elif m.type in ("note_off", "note_on") and (m.channel, m.note) in on:
                t0, s = on.pop((m.channel, m.note))
                notes.append((sec(t0), sec(t), ti, m.note, s))
    return notes


def frames_of(a, b, tm):
    """A note's frames in the render under the time map tm = (lag, scale), skipping its attack."""
    lag, scale = tm
    return int((a * scale + lag) / HOP) + 2, int((b * scale + lag) / HOP)


def calibrate(rip, raw_mid, sf2, render):
    sf = sf2lib.read(sf2)
    notes = midi_notes(raw_mid, sf)
    if not notes:
        return dict(lag=0, scale=1, map={}, samples={}, drums=[])
    length = min(MAX_SECONDS, max(n[1] for n in notes) * 1.06 + 3)
    voices = render_voices(rip, length, render)
    pitches = [pitch_track(v) for v in voices]
    nf = max(len(p) for p in pitches)
    P = np.full((len(pitches), nf), np.nan)
    for v, p in enumerate(pitches):
        P[v, :len(p)] = p
    tracks = sorted(set(n[2] for n in notes))

    def diffs_of(sub, v, tm):
        out = []
        for a, b, ti, key, s in sub:
            fa, fb = frames_of(a, b, tm)
            seg = P[v, max(0, fa):max(0, min(nf, fb))]
            out.append(seg - key)
        return np.concatenate(out) if out else np.zeros(0)

    def best_k(sub, v, tm, octave=False):
        """The offset (sounding pitch - written key, whole semitones) most frames agree on: (k, hits, frames).
        octave=True counts agreement in pitch class only, as the alignment steps do: with any offset allowed, a
        sequence rising by a semitone each phrase fits just as well one phrase late."""
        d = diffs_of(sub, v, tm)
        d = d[~np.isnan(d)]
        if len(d) == 0:
            return None, 0, 0
        if octave:
            d = (d + 6.0) % 12.0 - 6.0
        r = np.round(d)
        ok = np.abs(d - r) < 0.4
        vals, cnt = np.unique(r[ok], return_counts=True)
        if len(vals) == 0:
            return None, 0, len(d)
        if octave:
            hits = int(cnt[vals == 0].sum()) if np.any(vals == 0) else 0
            return 0, hits, len(d)
        i = int(np.argmax(cnt))
        return int(vals[i]), int(cnt[i]), len(d)

    def sample_k(sub, v, tm):
        """Per sample: the frames' offsets in whole semitones -> ({k: hits}, frames)."""
        d = diffs_of(sub, v, tm)
        d = d[~np.isnan(d)]
        r = np.round(d)
        ok = np.abs(d - r) < 0.4
        return collections.Counter(int(x) for x in r[ok]), len(d)

    # the time map. Candidate lags come from the onsets (when notes start in the MIDI against when the voices' level
    # jumps); each is then judged by pitch agreement over all tracks at once, each track against its best voice
    # (one track alone aliases: a bass line or a rising sequence can agree a few beats late). Then the scale (a
    # driver's tempo converted a little off) with the lag refined.
    hop = int(HOP * RATE)
    on_r = np.zeros(nf)
    for x in voices:
        m = len(x) // hop
        lv = np.log(np.sqrt((x[:m * hop].astype(np.float64).reshape(m, hop) ** 2).mean(axis=1)) + 1e-4)
        rise = np.maximum(0, np.diff(lv, prepend=lv[0]))
        on_r[:min(nf, m)] += rise[:nf]
    on_m = np.zeros(nf)
    for n in notes:
        f = int(n[0] / HOP)
        if 0 <= f < nf:
            on_m[f] += 1
    span = int(6.0 / HOP)
    xc = np.array([np.dot(on_m[max(0, -l):nf - max(0, l)], on_r[max(0, l):nf - max(0, -l)]) for l in range(-span, span + 1)])
    peaks = [i for i in range(1, len(xc) - 1) if xc[i] >= xc[i - 1] and xc[i] >= xc[i + 1]]
    cands = sorted(peaks, key=lambda i: -xc[i])[:8]
    longs = [n for n in notes if n[1] - n[0] >= 0.15 and n[4] is not None]
    by_track = {t: [n for n in longs if n[2] == t] for t in tracks}
    early = {t: ([n for n in ns if n[0] < 30][:120] or ns[:120]) for t, ns in by_track.items() if ns}

    def joint(tm, subs, fixed=None):
        tot = 0
        for t, ns in subs.items():
            vs = [fixed[t]] if fixed and t in fixed else range(len(P))
            tot += max(best_k(ns, v, tm, True)[1] for v in vs)
        return tot

    best = (-1, 0.0)
    for i in cands:
        for d in (-2, -1, 0, 1, 2):
            lag = (i - span + d) * HOP
            sc = joint((lag, 1.0), early)
            if sc > best[0]:
                best = (sc, lag)
    lag0 = best[1]
    vmap = {t: max(range(len(P)), key=lambda v: best_k(ns, v, (lag0, 1.0), True)[1]) for t, ns in early.items()}
    later = {t: ns[:: max(1, len(ns) // 100)] for t, ns in by_track.items() if ns}
    best = (joint((lag0, 1.0), later, vmap), lag0, 1.0)
    for scale in np.arange(0.95, 1.0501, 0.0025):
        for lag in np.arange(lag0 - 0.1, lag0 + 0.1001, HOP):
            sc = joint((lag, scale), later, vmap)
            if sc > best[0] * 1.02:
                best = (sc, lag, scale)
    tm = (best[1], best[2])
    # each track to the voice that plays it: most frames agreeing, at the best offset per sample
    score = {}
    for t in tracks:
        bys = collections.defaultdict(list)
        for n in notes:
            if n[2] == t:
                bys[n[4]].append(n)
        for v in range(len(P)):
            score[(t, v)] = sum(best_k(sn, v, tm, True)[1] for sn in bys.values())
    tmap = {}
    for (t, v), sc in sorted(score.items(), key=lambda kv: -kv[1]):
        if t in tmap or v in tmap.values() or sc < 20:
            continue
        tmap[t] = v
    # per sample: the best whole-octave offset, unless another offset is clearly better (a sample tuned off by a
    # semitone or a fifth, which does happen)
    samples, voiced = {}, collections.defaultdict(lambda: [0, 0])
    for smp in sorted(set(n[4] for n in notes if n[4] is not None)):
        per = collections.Counter()
        tot = 0
        for t, v in tmap.items():
            sn = [n for n in notes if n[2] == t and n[4] == smp]
            if not sn:
                continue
            ks, n_ = sample_k(sn, v, tm)
            per.update(ks)
            tot += n_
            d = diffs_of(sn, v, tm)
            voiced[smp][0] += int(np.sum(~np.isnan(d)))
            voiced[smp][1] += len(d)
        if per:
            k_any, hit_any = per.most_common(1)[0]
            octs = [(c, k) for k, c in per.items() if k % 12 == 0]
            hit, k = max(octs) if octs else (0, k_any)
            if hit_any > 1.5 * hit:
                k, hit = k_any, hit_any
            samples[smp] = dict(offset=k, share=round(hit / max(1, tot), 3), frames=tot)
    drums = [smp for smp, (vc, n) in voiced.items() if n >= 8 and vc / n < 0.15]
    return dict(lag=round(float(tm[0]), 3), scale=round(float(tm[1]), 4), map={str(t): v for t, v in tmap.items()},
                samples={str(k): d for k, d in samples.items()}, drums=drums)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Measure each sample's pitch offset on the emulated sound chip.")
    ap.add_argument("rip", help="an SPC (or another rip libgme plays)")
    ap.add_argument("mid", help="the MIDI VGMTrans made from it, before any pitch moves (vgmtrans.mid)")
    ap.add_argument("sf2", help="the SoundFont VGMTrans made from it (vgmtrans.sf2)")
    ap.add_argument("--render", help="path to the compiled vgm_render (default: $VGM_RENDER)")
    a = ap.parse_args()
    print(json.dumps(calibrate(a.rip, a.mid, a.sf2, render_path(a.render)), indent=1))
