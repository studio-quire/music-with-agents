"""keysound_pitch.py: estimate the pitch(es) of isolated keysound audio files.

  python -I keysound_pitch.py <audio file> [...]            print the estimate for each file
  python -I keysound_pitch.py --package <raw package folder> <cache.json>   all audio in a folder, cached

detect(path) -> dict(kind, pitches, conf, dur, onsets, why)
  kind: "note" (one pitch), "chord" (several simultaneous), "phrase" (successive notes in one slice),
        "unpitched" (drums, noise, effects), "silent"
  pitches: MIDI numbers (float-free ints), lowest first; conf: 0..1 for the whole estimate.

Method: spectrum of the first ~0.6 s after the onset (Hann, zero-padded), spectral whitening, then iterative
harmonic-salience peeling (pick the best f0, remove its harmonics, repeat) with octave-ambiguity checks.
Only numpy/scipy/soundfile are needed.
"""
import os, sys, json, math
import numpy as np
import soundfile as sf

MIDI_LO, MIDI_HI = 24, 100  # C1 .. E7
STEP = 0.25  # candidate grid in semitones
NH = 14  # harmonics summed
STOP_FRAC = float(os.environ.get('KP_STOP', '0.3'))


def load(path, sr_target=22050):
    x, sr = sf.read(path, dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    if sr != sr_target:
        from scipy.signal import resample_poly
        g = math.gcd(int(sr), sr_target)
        x = resample_poly(x, sr_target // g, int(sr) // g).astype("float32")
        sr = sr_target
    return x, sr


def trim_onset(x, sr):
    """Drop leading silence; return (x from onset, onset index)."""
    if len(x) == 0:
        return x, 0
    env = np.abs(x)
    peak = env.max()
    if peak < 1e-4:
        return x, 0
    idx = np.argmax(env > 0.05 * peak)
    return x[max(0, idx - int(0.005 * sr)):], idx


def rms_env(x, sr, hop=0.01):
    n = max(1, int(hop * sr))
    m = len(x) // n
    if m == 0:
        return np.array([float(np.sqrt(np.mean(x ** 2)))] if len(x) else [0.0])
    return np.sqrt((x[:m * n].reshape(m, n) ** 2).mean(axis=1))


def count_onsets(x, sr):
    """Start times of distinct notes: the energy (20 ms frames) rises >= 7 dB over its minimum in the previous 120 ms."""
    hop = 0.02
    e = rms_env(x, sr, hop)
    if len(e) < 6 or e.max() < 1e-4:
        return [0.0]
    db = 20 * np.log10(e + 1e-6)
    keep = db.max() - 40
    ons = [0.0]
    last = 0
    for i in range(3, len(db)):
        lo = db[max(0, i - 6):i].min()
        if db[i] > keep and db[i] - lo > 7 and i - last >= 5:
            j = i
            while j > last + 1 and db[j - 1] < db[j] - 1:  # back up to the start of the rise
                j -= 1
            ons.append(j * hop)
            last = i
    return ons


def spectrum(x, sr, t0, t1, nfft=None):
    seg = x[int(t0 * sr):int(t1 * sr)]
    if len(seg) < 256:
        return None, None
    seg = seg * np.hanning(len(seg))
    nfft = nfft or int(2 ** math.ceil(math.log2(max(len(seg) * 2, 8192))))
    S = np.abs(np.fft.rfft(seg, nfft))
    f = np.fft.rfftfreq(nfft, 1.0 / sr)
    return f, S


def whiten(f, S):
    """Compress and flatten the spectral envelope so high harmonics count as much as the fundamental."""
    A = np.sqrt(S)  # compress
    # envelope: running mean of A over +-1/2 octave-ish window in linear bins, approximated on a log grid
    lf = np.log2(np.maximum(f, 1.0))
    env = np.zeros_like(A)
    # moving average with width proportional to frequency (log-spaced) using cumulative sums
    cs = np.concatenate([[0.0], np.cumsum(A)])
    lo = np.searchsorted(f, f * 2 ** -0.5, side="left")
    hi = np.searchsorted(f, f * 2 ** 0.5, side="right")
    # fixed minimum width of 60 Hz
    lo = np.minimum(lo, np.searchsorted(f, np.maximum(f - 30, 0), side="left"))
    hi = np.maximum(hi, np.searchsorted(f, f + 30, side="right"))
    env = (cs[hi] - cs[lo]) / np.maximum(hi - lo, 1)
    W = np.maximum(A - 1.0 * env, 0)  # only what stands above the local average
    return W


class Salience:
    def __init__(self, f, W, sr):
        self.f = f
        self.df = f[1] - f[0]
        self.wmax = float(W.max()) + 1e-12
        self.W = np.maximum(W - 0.12 * self.wmax, 0) / self.wmax  # noise-floor subtracted, peak = 1
        self.cands = np.arange(MIDI_LO, MIDI_HI + 1e-9, STEP)
        self.hz = 440.0 * 2 ** ((self.cands - 69) / 12.0)
        self.nyq = sr / 2.0
        # sliding max over +-0.35 semitone is approximated per query by index windows
        self.r = 2 ** (0.35 / 12.0)

    def peak_at(self, hz):
        lo = np.clip((hz / self.r / self.df).astype(int), 0, len(self.W) - 1)
        hi = np.clip((hz * self.r / self.df).astype(int) + 2, 1, len(self.W))
        return np.array([self.W[l:h].max() if h > l else 0.0 for l, h in zip(lo, hi)])

    def scores(self):
        sc = np.zeros(len(self.cands))
        npres = np.zeros(len(self.cands), int)
        lim = min(self.nyq * 0.95, 9000)
        for i, hz in enumerate(self.hz):
            nh = min(NH, int(lim // hz))
            if nh < 3:
                continue
            pk = self.peak_at(hz * np.arange(1, nh + 1))
            w = 1.0 / np.sqrt(np.arange(1, nh + 1))
            first = pk[:6]
            present = (first > 0.12).sum()
            npres[i] = present
            sc[i] = (w * pk).sum() / w.sum() * (present / min(6, nh)) ** 1.5
        return sc, npres

    def remove(self, hz):
        r = 2 ** (0.5 / 12.0)
        for h in np.arange(1, NH + 3) * hz:
            if h > self.nyq:
                break
            self.W[int(h / r / self.df):int(h * r / self.df) + 2] *= 0.05


def pure_tone(sal):
    """Sparse spectra (sines, near-sine plucks, dyads of them): few strong peaks, each a note unless it is an
    integer multiple of a lower peak (then it is that peak's partial). Returns a list of midi floats, or None."""
    from scipy.signal import find_peaks
    W = sal.W
    pk, _ = find_peaks(W, height=0.08)
    if len(pk) == 0:
        return None
    strong = [p for p in pk if W[p] >= 0.25]
    # collapse peaks within 0.8 semitone, keep the stronger
    strong.sort(key=lambda p: -W[p])
    kept = []
    for p in strong:
        if all(abs(12 * math.log2(sal.f[p] / sal.f[q])) > 0.8 for q in kept):
            kept.append(p)
    weak_rest = [W[p] for p in pk if p not in kept and all(abs(12 * math.log2(sal.f[p] / sal.f[q])) > 0.8 for q in kept)]
    if len(kept) > 3 or (weak_rest and max(weak_rest) > 0.2):
        return None
    kept.sort()
    notes = []
    for p in kept:
        fp = sal.f[p]
        if fp < 60 or fp > 5000:
            return None
        if any(abs(12 * math.log2(fp / (sal.f[q] * round(fp / sal.f[q])))) < 0.45 and round(fp / sal.f[q]) >= 2
               for q in notes_p(notes, sal)):
            continue
        a, b, c = W[p - 1], W[p], W[p + 1]
        d = 0.5 * (a - c) / (a - 2 * b + c + 1e-12)
        notes.append(69 + 12 * math.log2((fp + d * sal.df) / 440.0))
    return notes


def notes_p(notes, sal):
    """bin indices of already accepted notes"""
    return [int(round(440.0 * 2 ** ((m - 69) / 12.0) / sal.df)) for m in notes]


def multi_pitch(f, W, sr, max_notes=6):
    sal = Salience(f, W, sr)
    pure = pure_tone(sal)
    if pure:
        return [(m, 1.0) for m in pure], 1.0
    base = None
    found = []  # (midi_float, score) in order of salience
    for k in range(max_notes):
        sc, npres = sal.scores()
        sc = np.where(npres >= 3, sc, 0.0)  # a note needs three of its first six partials
        i = int(np.argmax(sc))
        s = sc[i]
        if base is None:
            if s <= 0.02:
                break
            base = s
        elif s < STOP_FRAC * base:
            break
        # subharmonic check: a note at a low partial of a better-supported lower note is that lower note
        best = (i, s)
        for r in (6, 5, 4, 3, 2):
            j0 = i - int(round(12 * math.log2(r) / STEP))
            if j0 < 1:
                continue
            j = max(range(j0 - 1, min(j0 + 2, len(sc))), key=lambda q: sc[q])
            if sc[j] >= 0.75 * s and npres[j] >= 4:
                best = (j, sc[j])
                break
        i, s = best
        # local refinement of the grid peak (parabolic)
        m = sal.cands[i]
        found.append((m, s))
        sal.remove(sal.hz[i])
    return found, base


def refine_midi(f, W, m):
    return int(round(m))


def unpitched_features(f, S, found, base, sr):
    """flatness-ish: ratio of harmonic salience to overall level."""
    A = np.sqrt(S)
    sel = (f > 50) & (f < 8000)
    a = A[sel]
    flat = float(np.exp(np.mean(np.log(a + 1e-9))) / (np.mean(a) + 1e-9))
    return flat


def tonal_fraction(f, S, found):
    """share of spectral energy (50 Hz - 9 kHz) lying within +-0.5 semitone of the found notes' partials"""
    P = S ** 2
    sel = (f > 50) & (f < 9000)
    mask = np.zeros(len(f), bool)
    r = 2 ** (0.5 / 12)
    for m, _ in found:
        f0 = 440.0 * 2 ** ((m - 69) / 12.0)
        for h in range(1, 40):
            if h * f0 > 9000:
                break
            mask |= (f > h * f0 / r) & (f < h * f0 * r)
    return float(P[sel & mask].sum() / (P[sel].sum() + 1e-12))


def analyse_segment(xo, sr, t0, t1):
    f, S = spectrum(xo, sr, t0, t1)
    if f is None:
        return None
    W = whiten(f, S)
    found, base = multi_pitch(f, W, sr)
    return f, S, found, base


def unpitched_rule(rec):
    """Drum/noise-like by spectrum alone (tree fitted on named drums vs named pitched keysounds of 12 packages:
    ~95% of drums caught, ~14% of pitched keysounds wrongly flagged). Callers apply it where no name decides."""
    t, fl, c = rec.get("tonal", 1), rec.get("flat", 0), rec.get("cent", 0)
    if t > 0.90:
        return c > 4073
    if fl > 0.73:
        return True
    return c <= 176 and rec.get("sound_sec", 1) < 0.3


def detect(path):
    try:
        x, sr = load(path)
    except Exception as e:
        return dict(kind="error", pitches=[], conf=0.0, dur=None, onsets=[], why=str(e))
    dur = len(x) / sr
    if len(x) < 256 or np.abs(x).max() < 1e-4:
        return dict(kind="silent", pitches=[], conf=0.0, dur=round(dur, 3), onsets=[], why="silent")
    xo, _ = trim_onset(x, sr)
    sound_dur = len(xo) / sr
    ons = count_onsets(xo[:int(8 * sr)], sr)
    r0 = analyse_segment(xo, sr, 0.0, min(0.6, sound_dur))
    if r0 is None:
        return dict(kind="unpitched", pitches=[], conf=0.5, dur=round(sound_dur, 3), onsets=ons, why="too short")
    f, S, found, base = r0
    flat = float(np.exp(np.mean(np.log(np.sqrt(S)[(f > 50) & (f < 8000)] + 1e-9))) / (np.mean(np.sqrt(S)[(f > 50) & (f < 8000)]) + 1e-9))
    tonal = tonal_fraction(f, S, found) if found else 0.0
    sel = (f > 50) & (f < 12000)
    cent = float((f[sel] * S[sel] ** 2).sum() / ((S[sel] ** 2).sum() + 1e-12))
    e = rms_env(xo, sr, 0.02)
    edb = 20 * np.log10(e + 1e-6)
    pk_i = int(np.argmax(edb))
    above = np.nonzero(edb[pk_i:] > edb[pk_i] - 30)[0]
    sound_sec = (pk_i + (above[-1] if len(above) else 0) + 1) * 0.02
    rec = dict(sound_sec=round(min(sound_sec, sound_dur), 2), tonal=round(tonal, 3), cent=round(cent), dur=round(sound_dur, 3), onsets=[round(o, 2) for o in ons],
               base=round(float(base or 0), 3), flat=round(flat, 3))
    if not found:
        return dict(kind="unpitched", pitches=[], conf=0.6, why="no harmonic structure", **rec)
    pitches = sorted(set(int(round(m)) for m, s in found))
    rec["main"] = int(round(found[0][0]))
    rec["scores"] = [round(float(s) / (base or 1), 2) for m, s in found]
    conf = min(1.0, float(found[0][1] / (base + 1e-9)))
    kind = "note" if len(pitches) == 1 else "chord"
    if len(ons) >= 2 and sound_dur > 0.3:
        # successive onsets: a phrase if later segments sound different pitches, otherwise just echoes/repeats
        seq = [(0.0, pitches)]
        for k in range(1, len(ons)):
            t0 = ons[k]
            t1 = min(t0 + 0.35, ons[k + 1] if k + 1 < len(ons) else 99, sound_dur)
            if t1 - t0 < 0.08:
                continue
            r = analyse_segment(xo, sr, t0, t1)
            if r and r[2]:
                seq.append((round(t0, 2), sorted(set(int(round(m)) for m, s in r[2]))))
        if any(set(p) != set(seq[0][1]) for _, p in seq[1:]):
            kind = "phrase"
            rec["seq"] = seq
            pitches = sorted(set(q for _, p in seq for q in p))
    out = dict(kind=kind, pitches=pitches, conf=round(conf, 2), why="", **rec)
    out["unp"] = bool(unpitched_rule(rec))
    return out


def detect_package(folder, cache_path):
    cache = {}
    if os.path.exists(cache_path):
        cache = json.load(open(cache_path, encoding="utf-8"))
    n = 0
    for root, _, files in os.walk(folder):
        for fn in sorted(files):
            if not fn.lower().endswith((".ogg", ".wav", ".flac", ".mp3")):
                continue
            p = os.path.join(root, fn)
            key = os.path.relpath(p, folder).replace("\\", "/").lower()
            if key in cache:
                continue
            cache[key] = detect(p)
            n += 1
            if n % 100 == 0:
                json.dump(cache, open(cache_path, "w", encoding="utf-8"))
                print(n, "files", flush=True)
    json.dump(cache, open(cache_path, "w", encoding="utf-8"))
    return cache


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Pitch(es) of isolated one-shot audio files (keysounds, tracker samples).")
    ap.add_argument("files", nargs="*", help="audio files to estimate (wav, ogg, flac, mp3)")
    ap.add_argument("--package", nargs=2, metavar=("FOLDER", "CACHE_JSON"),
                    help="every audio file under FOLDER, results cached in CACHE_JSON")
    a = ap.parse_args()
    if a.package:
        c = detect_package(*a.package)
        print(len(c), "files cached")
    for p in a.files:
        r = detect(p)
        print(os.path.basename(p), json.dumps(r))
