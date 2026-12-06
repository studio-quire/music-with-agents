"""route.py: a recording into what a text score carries (grid, tune, bass, chords, drums, form, who plays).

  python route.py run <audio> <work dir> [stage ...] [model options]
      analyse; each stage caches its output in the work dir and is skipped when that output exists
      (default stages: prep beats ss2 sep mt3 bp)
  python route.py batch <jobs.json> [stage ...] [model options]
      the same over [[audio, work dir], ...], stage by stage, so each model loads once
  python route.py assemble <work dir> [key=value ...]
      choose and combine the stages' outputs into <work dir>/route.json (DEFAULTS below; the other values are the
      alternatives that were measured and set aside, kept so the comparison can be run again)

Then score_audio.py turns route.json into score.txt and song.mid.

Stages (each loads one model and frees it after):
  prep      the audio as 44.1 kHz stereo (mix.wav), by ffmpeg
  beats     Beat This! (CPJKU, 2024): beats and downbeats (beats.json); used to notice half-tempo counting
  ss2       SheetSage2 (m-a-p, 2026): vocal and instrumental melody, chords, key, sections, beats (ss2/)
  ss2slow   SheetSage2 on the mix slowed to 0.75, times mapped back (ss2_slow/): for songs it counts at half tempo
  sep       Demucs htdemucs_ft (Meta): vocals, drums, bass and other stems (stems/)
  mt3       YourMT3+ (2024) on the mix: notes with instruments, and drums (mt3.json)
  mt3stems  YourMT3+ on the bass and drum stems (mt3_bass.json, mt3_drums.json); measured worse, kept to compare
  bp        Basic Pitch (Spotify) on the vocal, other and bass stems (bp_<stem>.json)

Model options (or environment variables of the same names in capitals):
  --sheetsage2 DIR|REPO  SheetSage2 (default the Hugging Face repo m-a-p/SheetSage2)
  --mert2 DIR            its parent MERT-v2-FullSong at the pinned revision (default: SheetSage2 fetches it)
  --yourmt3 DIR          a copy of the Hugging Face space mimbres/YourMT3 (needed by the mt3 stages)
Needs a CUDA GPU (about 3.4 GB at peak) and ffmpeg on PATH. Written by Claude Opus 5.5 (2026-11-20) for Studio Quire.
"""
import os
import sys
import json
import subprocess
import bisect
import collections
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SR = 44100
STAGES = ["prep", "beats", "ss2", "sep", "mt3", "bp"]
ALL_STAGES = STAGES + ["ss2slow", "mt3stems"]


def jdump(obj, path):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(obj, fh)


def jload(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def read(path):
    import soundfile as sf
    a, sr = sf.read(path, dtype="float32", always_2d=True)
    return a, sr


# ---------------------------------------------------------------- stages

def st_prep(audio, work):
    out = os.path.join(work, "mix.wav")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", audio, "-ar", str(SR), "-ac", "2", "-c:a", "pcm_f32le", out],
                   check=True)


def st_beats(work):
    from beat_this.inference import Audio2Beats
    a, sr = read(os.path.join(work, "mix.wav"))
    b, d = Audio2Beats(checkpoint_path="final0", device="cuda", dbn=False)(a.mean(1), sr)
    jdump(dict(beats=[float(x) for x in b], downbeats=[float(x) for x in d]), os.path.join(work, "beats.json"))


def st_ss2(work):
    import sheetsage
    a, sr = read(os.path.join(work, "mix.wav"))
    sheetsage.transcribe(a, sr, os.path.join(work, "ss2"))


SS2_SUB = "ss2"
SLOW = 0.75


def st_ss2slow(work):
    """SheetSage2 again on the mix slowed to 0.75 (ffmpeg atempo, pitch kept), its times mapped back, into ss2_slow/.
    SheetSage2 counts some fast songs at half their felt tempo (a fast sung J-pop song: 87 for 174), and then its
    sixteenth grid is eighth notes; slowed, it counts the felt tempo. On three sung J-pop songs the slowed run's sung
    line was as good as the normal one (pitch class found 0.96-0.97 both ways)."""
    import sheetsage
    slow = os.path.join(work, "mix_slow.wav")
    if not os.path.exists(slow):
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", os.path.join(work, "mix.wav"), "-filter:a",
                        "atempo=%g" % SLOW, "-c:a", "pcm_f32le", slow], check=True)
    raw = os.path.join(work, "ss2_slow_raw")
    if not os.path.exists(os.path.join(raw, "chord.lab")):
        a, sr = read(slow)
        sheetsage.transcribe(a, sr, raw)
    out = os.path.join(work, "ss2_slow")
    os.makedirs(out, exist_ok=True)
    for name in ("melody_full.lab", "chord.lab", "beat.lab", "structure.lab", "key.lab"):
        rows = lab(os.path.join(raw, name))
        with open(os.path.join(out, name), "w", encoding="utf-8") as fh:
            for r in rows:
                if name == "beat.lab":
                    r = ["%.4f" % (float(r[0]) * SLOW)] + r[1:]
                else:
                    r = ["%.4f" % (float(r[0]) * SLOW), "%.4f" % (float(r[1]) * SLOW)] + r[2:]
                fh.write("\t".join(r) + "\n")


def st_sep(work):
    import torch
    from demucs.pretrained import get_model
    from demucs.apply import apply_model
    import soundfile as sf
    a, sr = read(os.path.join(work, "mix.wav"))
    if "demucs" not in _cache:
        _cache["demucs"] = get_model("htdemucs_ft").cuda().eval()
    m = _cache["demucs"]
    wav = torch.from_numpy(a.T.copy())
    ref = wav.mean(0)
    mu, sd = ref.mean(), ref.std() + 1e-8
    with torch.no_grad():
        out = apply_model(m, ((wav - mu) / sd)[None].cuda(), shifts=1, split=True, overlap=0.25)[0]
    out = (out * sd + mu).cpu().numpy()
    d = os.path.join(work, "stems")
    os.makedirs(d, exist_ok=True)
    for name, s in zip(m.sources, out):
        sf.write(os.path.join(d, name + ".flac"), s.T, sr)


def st_mt3(work):
    import yourmt3
    a, sr = read(os.path.join(work, "mix.wav"))
    jdump(yourmt3.transcribe(a, sr), os.path.join(work, "mt3.json"))


def st_mt3stems(work):
    import yourmt3
    for stem in ("bass", "drums"):
        a, sr = read(os.path.join(work, "stems", stem + ".flac"))
        jdump(yourmt3.transcribe(a, sr), os.path.join(work, "mt3_%s.json" % stem))


def st_bp(work):
    from basic_pitch.inference import predict
    from basic_pitch import ICASSP_2022_MODEL_PATH
    for stem in ("vocals", "other", "bass"):
        p = os.path.join(work, "stems", stem + ".flac")
        _, _, ev = predict(p, ICASSP_2022_MODEL_PATH, onset_threshold=0.5, frame_threshold=0.3,
                           minimum_note_length=80, minimum_frequency=30 if stem == "bass" else 60)
        jdump([dict(on=float(s), off=float(e), pitch=int(p_), amp=float(a)) for s, e, p_, a, *_ in ev],
              os.path.join(work, "bp_%s.json" % stem))


_cache = {}


def release():
    import torch
    for mod in ("sheetsage", "yourmt3"):
        if mod in sys.modules:
            sys.modules[mod].release()
    _cache.clear()
    torch.cuda.empty_cache()


DONE_FILE = {"prep": "mix.wav", "beats": "beats.json", "ss2": "ss2/chord.lab", "sep": "stems/other.flac",
             "mt3": "mt3.json", "mt3stems": "mt3_drums.json", "bp": "bp_bass.json", "ss2slow": "ss2_slow/chord.lab"}


def batch(jobs, stages, redo=False):
    """jobs: [(audio or None, work dir)]. Stage by stage over all jobs, so each model loads once."""
    import time
    for s in stages:
        if s not in DONE_FILE:
            raise SystemExit("unknown stage %r (stages: %s)" % (s, " ".join(ALL_STAGES)))
    for s in stages:
        for audio, work in jobs:
            os.makedirs(work, exist_ok=True)
            if not redo and os.path.exists(os.path.join(work, DONE_FILE[s])):
                continue
            t0 = time.time()
            if s == "prep":
                st_prep(audio, work)
            else:
                globals()["st_" + s](work)
            print(s, os.path.basename(os.path.normpath(work)), "%.0f s" % (time.time() - t0), flush=True)
        release()


# ---------------------------------------------------------------- reading the stages back

def lab(path):
    rows = []
    with open(path, encoding="utf-8") as fh:
        for ln in fh:
            f = ln.rstrip("\n").split("\t")
            if f and f[0]:
                rows.append(f)
    return rows


def ss2_melody(work, track=None):
    rows = lab(os.path.join(work, SS2_SUB, "melody_full.lab"))
    return [(float(a), float(b), int(p), int(t)) for a, b, p, t in rows if track is None or int(t) == track]


def ss2_chords(work):
    return [(float(a), float(b), harte_to_name(c)) for a, b, c in lab(os.path.join(work, SS2_SUB, "chord.lab"))]


def harte_to_name(c):
    """SheetSage2's Harte labels (E:min, G:maj/3, F#:7) in the short form the scores use (Em, G/B, F#7)."""
    if c in ("N", "X"):
        return "N"
    root, _, rest = c.partition(":")
    qual, _, bass = (rest or "maj").partition("/")
    q = {"maj": "", "min": "m", "7": "7", "maj7": "maj7", "min7": "m7", "dim": "dim", "aug": "aug", "sus4": "sus4",
         "sus2": "sus2", "hdim7": "m7b5", "dim7": "dim7", "maj6": "6", "min6": "m6", "9": "9", "maj9": "maj9",
         "min9": "m9", "minmaj7": "mM7", "11": "11", "13": "13", "5": "5", "1": "1"}.get(qual, qual)
    name = root + q
    if bass:
        iv = {"3": 4 if not q.startswith("m") or q.startswith("maj") else 3, "b3": 3, "5": 7, "b7": 10, "7": 11,
              "2": 2, "4": 5, "6": 9, "b6": 8, "#4": 6, "b5": 6, "9": 2, "b2": 1}.get(bass)
        if iv is not None:
            pcs = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
            r = (("C D EF G A B".index(root[0]) + (1 if root[1:] == "#" else -1 if root[1:] == "b" else 0)) % 12)
            name += "/" + pcs[(r + iv) % 12]
    return name


def ss2_beats(work):
    rows = lab(os.path.join(work, SS2_SUB, "beat.lab"))
    beats = [float(r[0]) for r in rows]
    downs = [float(r[0]) for r in rows if len(r) > 1 and r[1] == "1"]
    return beats, downs


def ss2_sections(work):
    return [(float(a), float(b), s) for a, b, s in lab(os.path.join(work, SS2_SUB, "structure.lab"))]


def ss2_key(work):
    return [(float(a), float(b), k) for a, b, k in lab(os.path.join(work, SS2_SUB, "key.lab"))]


GM_DRUM = {35: "k", 36: "k", 37: "s", 38: "s", 39: "s", 40: "s", 41: "t", 43: "t", 45: "t", 47: "t", 48: "t", 50: "t",
           42: "h", 44: "h", 46: "h", 49: "c", 52: "c", 55: "c", 57: "c", 51: "r", 53: "r", 59: "r"}


def notes_file(path):
    return jload(path) if os.path.exists(path) else []


# ---------------------------------------------------------------- the grid

def make_grid(beats, downs):
    """Bars from beats and downbeats: one meter (the commonest count of beats between downbeats), bar lines placed
    on the beats where the detected downbeats agree best, re-decided every 8 bars so a dropped or added beat moves
    them. Returns dict(beats, bars (start beat indices), meter, bpm)."""
    beats = list(beats)
    idx = [bisect.bisect_left(beats, d - 0.07) for d in downs]
    idx = [i for i, d in zip(idx, downs) if i < len(beats) and abs(beats[i] - d) < 0.07]
    gaps = collections.Counter(b - a for a, b in zip(idx, idx[1:]) if 2 <= b - a <= 7)
    meter = gaps.most_common(1)[0][0] if gaps else 4
    dset = set(idx)
    bars = []
    k = idx[0] % meter if idx else 0
    # walk in windows of 8 bars, choosing the phase the downbeats in the window favour
    while k < len(beats):
        win = range(k, min(len(beats), k + 8 * meter))
        votes = collections.Counter((j - k) % meter for j in win if j in dset)
        if votes:
            best = votes.most_common(1)[0][0]
            if best != 0 and votes[best] >= 2 * votes.get(0, 0) and votes[best] >= 3:
                k += best              # the bar lines move: a short bar here
        bars.append(k)
        k += meter
    ib = np.diff(beats)
    if len(ib):
        lo, hi = np.percentile(ib, [10, 90])
        mid = ib[(ib >= lo) & (ib <= hi)]
        bpm = 60.0 / float(mid.mean() if len(mid) else np.median(ib))
    else:
        bpm = 120.0
    return dict(beats=beats, bars=bars, meter=meter, bpm=round(bpm, 1))


def time_to_pos(grid, t):
    """(bar number from 0, position in sixteenths inside the bar) for a time."""
    beats, bars = grid["beats"], grid["bars"]
    i = bisect.bisect_right(beats, t) - 1
    if i < 0:
        bl = beats[1] - beats[0]
        x = (t - beats[0]) / bl
    elif i >= len(beats) - 1:
        bl = beats[-1] - beats[-2]
        x = len(beats) - 1 + (t - beats[-1]) / bl
    else:
        x = i + (t - beats[i]) / (beats[i + 1] - beats[i])
    b = bisect.bisect_right(bars, x + 1e-6) - 1
    if b < 0:
        return -1, (x - (bars[0] - grid["meter"])) * 4
    return b, (x - bars[b]) * 4


def pos_to_time(grid, bar, pos16):
    beats = grid["beats"]
    if bar < len(grid["bars"]):
        x = grid["bars"][bar] + pos16 / 4.0
    else:
        x = grid["bars"][-1] + (bar - len(grid["bars"]) + 1) * grid["meter"] + pos16 / 4
    i = int(np.floor(x))
    if i < 0:
        return beats[0] + x * (beats[1] - beats[0])
    if i >= len(beats) - 1:
        return beats[-1] + (x - len(beats) + 1) * (beats[-1] - beats[-2])
    return beats[i] + (x - i) * (beats[i + 1] - beats[i])


def bar_times(grid):
    return [pos_to_time(grid, b, 0) for b in range(len(grid["bars"]))]


# ---------------------------------------------------------------- parts

def agree(notes, others, tol=0.07):
    """Confidence of each note [(on, off, pitch)]: 1 when another transcription has the same pitch class starting
    within tol, else 0.3 (printed as '?')."""
    ot = sorted((o[0], o[2]) for o in others)
    ts = [o[0] for o in ot]
    out = []
    for n in notes:
        a, b = bisect.bisect_left(ts, n[0] - tol), bisect.bisect_right(ts, n[0] + tol)
        ok = any((ot[j][1] - n[2]) % 12 == 0 for j in range(a, b))
        out.append(list(n[:3]) + [1.0 if ok else 0.3])
    return out


def fix_octaves(mel, evidence, window=3.0, tol=0.07):
    """SheetSage2's melody has the right pitch classes but often the wrong octave (its training tunes carry no
    reliable register). For each note, the octave other transcribers (with their own octaves) hear at its onset:
    notes of that pitch class starting within tol, or sounding through it at half weight; then each note takes the
    median of the octaves voted around it (within window seconds), so a phrase keeps one register."""
    ev = sorted(evidence)
    ts = [e[0] for e in ev]
    votes = []
    for on, off, p in mel:
        score = collections.Counter()
        a = bisect.bisect_left(ts, on - 4.0)
        b = bisect.bisect_right(ts, on + tol)
        for e in ev[a:b]:
            if (e[2] - p) % 12:
                continue
            k = (e[2] - p) // 12
            if abs(k) > 3:
                continue
            if abs(e[0] - on) <= tol:
                score[k] += 1.0
            elif e[0] < on and e[1] > on + 0.03:
                score[k] += 0.5
        votes.append(score.most_common(1)[0][0] if score else None)
    out = []
    for i, (on, off, p) in enumerate(mel):
        near = [votes[j] for j in range(max(0, i - 40), min(len(mel), i + 40))
                if votes[j] is not None and abs(mel[j][0] - on) <= window]
        k = int(np.median(near)) if near else 0
        out.append((on, off, p + 12 * k))
    return out


def refine_onsets(mel, stem_notes, step):
    """Each note moved to the onset of a note of the same pitch class on its stem (Basic Pitch) within 0.6 of a grid
    step, if there is one: meant to recover sixteenths SheetSage2's grid can't hold when it counts half tempo.
    step: SheetSage2's grid step in seconds. Measured worse (Basic Pitch's onsets are the less accurate); off."""
    st = sorted((n[0], n[2]) for n in stem_notes)
    ts = [x[0] for x in st]
    out = []
    for on, off, p in mel:
        a, b = bisect.bisect_left(ts, on - 0.6 * step), bisect.bisect_right(ts, on + 0.6 * step)
        c = [st[j][0] for j in range(a, b) if (st[j][1] - p) % 12 == 0]
        new = min(c, key=lambda t: abs(t - on)) if c else on
        out.append((new, max(off, new + 0.05), p))
    return out


def lowest_line(notes, max_pitch=55):
    """[(on, off, pitch)] -> one line: the lowest note at each onset, each cut where the next begins."""
    low = sorted((n for n in notes if n[2] <= max_pitch), key=lambda n: (n[0], n[2]))
    out = []
    for n in low:
        if out and n[0] - out[-1][0] < 0.03:
            continue
        if out and out[-1][1] > n[0]:
            out[-1] = (out[-1][0], n[0], out[-1][2])
        out.append(tuple(n[:3]))
    return out


def drums_from_mt3(notes):
    return sorted((n["on"], GM_DRUM[n["pitch"]]) for n in notes if n["drum"] and n["pitch"] in GM_DRUM)


def bass_from_f0(work):
    """The bass line from the Demucs bass stem as one voice: pYIN's f0 (30-400 Hz), cut into notes where the pitch
    moves by a semitone and stays, or where the stem has an onset; notes under 60 ms dropped. Measured worse."""
    import librosa
    cache = os.path.join(work, "bass_f0.json")
    if os.path.exists(cache):
        return [tuple(x) for x in jload(cache)]
    a, sr = read(os.path.join(work, "stems", "bass.flac"))
    y = librosa.resample(a.mean(1), orig_sr=sr, target_sr=11025)
    sr2, hop = 11025, 128
    f0, voiced, prob = librosa.pyin(y, fmin=30, fmax=400, sr=sr2, frame_length=2048, hop_length=hop)
    env = librosa.onset.onset_strength(y=y, sr=sr2, hop_length=hop)
    ons = set(librosa.util.peak_pick(env / (env.max() + 1e-9), pre_max=3, post_max=3, pre_avg=10, post_avg=10,
                                     delta=0.07, wait=4))
    midi = np.where(voiced, librosa.hz_to_midi(np.nan_to_num(f0, nan=1.0)), np.nan)
    notes, cur = [], None
    for i, m in enumerate(midi):
        t = i * hop / sr2
        if np.isnan(m):
            if cur:
                notes.append(cur)
                cur = None
            continue
        p = int(round(m))
        if cur is None:
            cur = [t, t, p, [m]]
        elif i in ons or abs(m - np.median(cur[3][-5:])) > 0.7:
            notes.append(cur)
            cur = [t, t, p, [m]]
        else:
            cur[1] = t
            cur[3].append(m)
    if cur:
        notes.append(cur)
    out = []
    for on, off, p, ms in notes:
        if off - on >= 0.06:
            out.append((round(on, 4), round(off + hop / sr2, 4), int(round(float(np.median(ms))))))
    jdump(out, cache)
    return out


def accomp_onsets(work):
    """When the accompaniment (Demucs's 'other' stem: everything but voice, bass and drums) strikes: onsets of its
    spectral flux, without pitch. Shows the rhythm the inner parts play, which the notes of the score leave out."""
    import librosa
    cache = os.path.join(work, "accomp_onsets.json")
    if os.path.exists(cache):
        return jload(cache)
    a, sr = read(os.path.join(work, "stems", "other.flac"))
    y = librosa.resample(a.mean(1), orig_sr=sr, target_sr=22050)
    hop = 256
    env = librosa.onset.onset_strength(y=y, sr=22050, hop_length=hop, max_size=3)
    env = env / (np.percentile(env, 99) + 1e-9)
    pk = librosa.util.peak_pick(env, pre_max=3, post_max=3, pre_avg=20, post_avg=20, delta=0.12, wait=5)
    loud = librosa.feature.rms(y=y, hop_length=hop)[0]
    floor = 0.05 * np.percentile(loud, 95)
    out = [round(float(i * hop / 22050), 4) for i in pk if loud[min(i + 2, len(loud) - 1)] > floor]
    jdump(out, cache)
    return out


def drums_from_bands(work):
    """Kick, snare and hat from the Demucs drum stem by frequency band: onsets of the spectral flux below 150 Hz
    (kick), in 180-3500 Hz (snare, claps), above 7 kHz (hats); thresholds set on six rendered rhythm-game mixes.
    Electronic and produced drums are the same samples hit after hit, which this suits; live kits blur it."""
    import librosa
    cache = os.path.join(work, "drums_bands.json")
    if os.path.exists(cache):
        return [tuple(x) for x in jload(cache)]
    a, sr = read(os.path.join(work, "stems", "drums.flac"))
    y = a.mean(1)
    hop = 256
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop)) ** 0.5
    f = librosa.fft_frequencies(sr=sr, n_fft=2048)

    def flux(lo, hi):
        band = S[(f >= lo) & (f < hi)]
        d = np.maximum(0, np.diff(band, axis=1, prepend=band[:, :1])).sum(0)
        return d / (np.percentile(d, 99) + 1e-9)

    def peaks(env, delta, wait):
        return librosa.util.peak_pick(env, pre_max=3, post_max=3, pre_avg=20, post_avg=20, delta=delta, wait=wait)

    tt = lambda i: float(i * hop / sr)
    k_env, s_env, h_env = flux(20, 150), flux(180, 3500), flux(7000, 16000)
    kicks = peaks(k_env, 0.4, 10)
    snares = peaks(s_env, 0.3, 10)
    hats = peaks(h_env, 0.15, 4)
    # where the drum stem is only what leaked from other instruments (music without drums, or a drumless
    # passage), its onsets aren't drums: kept only where the stem is within 15 dB of the whole mix, over 2 s
    mp = os.path.join(work, "mix.wav")
    if os.path.exists(mp):
        m, _ = read(mp)
        win = 2 * sr

        def rms(x):
            n = len(x) // win + 1
            return np.array([np.sqrt(np.mean(x[i * win:(i + 1) * win] ** 2) + 1e-12) for i in range(n)])
        rd, rm = rms(y), rms(m.mean(1))
        n = min(len(rd), len(rm))
        ok = 20 * np.log10(rd[:n] / rm[:n]) > -15
        keep = lambda i: ok[min(len(ok) - 1, int(i * hop / win))]
        kicks, snares, hats = [i for i in kicks if keep(i)], [i for i in snares if keep(i)], [i for i in hats if keep(i)]
    out = sorted([(tt(i) - 0.02, "k") for i in kicks] + [(tt(i), "s") for i in snares] + [(tt(i), "h") for i in hats])
    jdump(out, cache)
    return out


def chords_from_notes(notes, grid):
    """Template chords per beat from transcribed notes [(on, off, pitch)], the lowest note counting as the bass.
    Measured worse than SheetSage2's own chords; kept to compare."""
    import measure as M
    beats = grid["beats"]
    hb = sorted(notes)
    hon = [n[0] for n in hb]
    out = []
    for k in range(len(beats) - 1):
        t, t1 = beats[k], beats[k + 1]
        w = np.zeros(12)
        low = None
        for n in hb[bisect.bisect_left(hon, t - 8):bisect.bisect_left(hon, t1)]:
            ov = min(n[1], t1) - max(n[0], t)
            if ov > 0:
                w[n[2] % 12] += ov
                low = n[2] if low is None or n[2] < low else low
        c = M.label_chord(w, None if low is None else low % 12) if w.sum() > 0.2 * (t1 - t) else None
        out.append((t, t1, M.chord_name(c)))
    merged = []
    for a, b, c in out:
        if merged and merged[-1][2] == c and abs(merged[-1][1] - a) < 1e-6:
            merged[-1] = (merged[-1][0], b, c)
        else:
            merged.append((a, b, c))
    return merged


# ---------------------------------------------------------------- form

def bar_features(work, grid):
    """Per bar, a vector from the audio: chroma, onset strength and timbre (MFCC 1-5) of the mix on a 16-step grid.
    Used to say which bars sound the same."""
    import librosa
    a, sr = read(os.path.join(work, "mix.wav"))
    y = librosa.resample(a.mean(1), orig_sr=sr, target_sr=22050)
    hop = 512
    C = librosa.feature.chroma_cqt(y=y, sr=22050, hop_length=hop)
    O = librosa.onset.onset_strength(y=y, sr=22050, hop_length=hop)
    M_ = librosa.feature.mfcc(y=y, sr=22050, hop_length=hop, n_mfcc=13)
    fr = lambda t: min(C.shape[1] - 1, max(0, int(t * 22050 / hop)))
    bt = bar_times(grid)
    feats = []
    for b in range(len(bt)):
        steps = []
        for s in range(4 * grid["meter"]):
            t0, t1 = pos_to_time(grid, b, s), pos_to_time(grid, b, s + 1)
            i0, i1 = fr(t0), max(fr(t0) + 1, fr(t1))
            steps.append(np.concatenate([C[:, i0:i1].mean(1), [O[i0:i1].mean() / (O.max() + 1e-9) * 3],
                                         M_[1:6, i0:i1].mean(1) / 50]))
        feats.append(np.concatenate(steps))
    return np.array(feats)


def repeats(F, thr=0.93):
    F = F - F.mean(0)
    n = np.linalg.norm(F, axis=1, keepdims=True)
    G = F / np.where(n > 0, n, 1)
    S = G @ G.T
    loud = n[:, 0] > 0.2 * np.median(n)
    pairs = [(i, j, round(float(S[i, j]), 3)) for i in range(len(S)) for j in range(i + 1, len(S))
             if loud[i] and loud[j] and S[i, j] >= thr]
    return pairs, S


# ---------------------------------------------------------------- assemble

DEFAULTS = dict(grid="ss2", melody="ss2", octaves="voice", bass="bpstem", drums="bands", chords="ss2", form_thr=0.88)
OPTIONS = """assemble options (key=value), the default first:
  grid=ss2|beatthis          whose beats and downbeats make the bars
  level=1|0                  1: notice SheetSage2 counting half Beat This!'s tempo and say so (or use ss2slow)
  ss2=slow                   use the slowed SheetSage2 run (stage ss2slow) whatever the tempo check says
  melody=ss2|ss2v|ss2i       both SheetSage2 melody tracks, or only the vocal (v) or instrumental (i) one
  octaves=voice|0|1|stems    voice: the sung tune's octave from Basic Pitch on the vocal stem; 1: every note's from
                             all transcribers; stems: also the played tune's from the other stem; 0: SheetSage2's own
  refine=0|1                 move sung onsets to Basic Pitch's (measured worse)
  bass=bpstem|mt3stem|mt3|f0 Basic Pitch on the bass stem; YourMT3+ on the stem; YourMT3+ on the mix; pYIN on the stem
  drums=bands|mt3|mt3stem    band onsets on the drum stem; YourMT3+ on the mix; YourMT3+ on the stem
  chords=ss2|notes           SheetSage2's chords, or templates over the transcribed notes
  form_thr=0.88              bar similarity at which a bar is said to sound like an earlier one"""


def assemble(work, **opt):
    global SS2_SUB
    o = dict(DEFAULTS, **opt)
    if "form_thr" in o:
        o["form_thr"] = float(o["form_thr"])
    SS2_SUB = "ss2"
    grid_note = None
    level = None
    bjp = os.path.join(work, "beats.json")
    if o["grid"] == "ss2" and os.path.exists(bjp) and str(o.get("level", "1")) == "1":
        # SheetSage2 counting half of Beat This!'s tempo: 2 of the 63 measured recordings (Beat This! matched the
        # reference's level in one, SheetSage2 in the other) and a fast sung song (87 against 176), where
        # SheetSage2's sixteenths would be eighths. The slowed run is used only where one has been made.
        bt = jload(bjp)["beats"]
        sb, _ = ss2_beats(work)
        if len(bt) > 8 and len(sb) > 8:
            level = (60 / np.median(np.diff(bt))) / (60 / np.median(np.diff(sb)))
    half = bool(level and 1.8 < level < 2.2)
    if o.get("ss2") == "slow" or (half and os.path.exists(os.path.join(work, "ss2_slow", "chord.lab"))):
        SS2_SUB = "ss2_slow"
        grid_note = ("SheetSage2 counted this at half the tempo Beat This! hears; its run on the recording slowed to %g "
                     "is used, which counts the felt tempo" % SLOW if half else
                     "SheetSage2's run on the recording slowed to %g is used (chosen by hand)" % SLOW)
    if o["grid"] == "ss2":
        b, d = ss2_beats(work)
        # the other way round (SheetSage2 at twice Beat This!'s tempo) is left alone: halving its beats fixed one
        # recording of the 63 measured and broke four
        if level and 1.8 < level < 2.2 and SS2_SUB == "ss2":
            grid_note = ("SheetSage2 counted this at half the tempo Beat This! hears (no slowed run made): read each "
                         "beat as two")
    else:
        bj = jload(bjp)
        b, d = bj["beats"], bj["downbeats"]
    grid = make_grid(b, d)
    mt = notes_file(os.path.join(work, "mt3.json"))
    mt_pitched = [(n["on"], n["off"], n["pitch"]) for n in mt if not n["drum"]]
    bp = {s: [(n["on"], n["off"], n["pitch"]) for n in notes_file(os.path.join(work, "bp_%s.json" % s))]
          for s in ("vocals", "other", "bass")}
    # melody
    tr = {"ss2": None, "ss2v": 0, "ss2i": 1}.get(o["melody"], "bad")
    if tr == "bad":
        raise ValueError("melody=%s" % o["melody"])
    mel4 = ss2_melody(work, tr)
    mel = [(a, b_, p) for a, b_, p, t in mel4]
    others = mt_pitched + bp["vocals"] + bp["other"]
    if str(o.get("octaves", "1")) == "1":
        mel = fix_octaves(mel, others)
    elif str(o.get("octaves")) in ("stems", "voice"):
        # each melody track's octave from Basic Pitch on its own stem: the sung tune from the vocal stem (measured:
        # puts a producer's sung lines in their sung octave, 0.96 exact), the played tune from the other stem
        # ("stems" only: no better on the rhythm-game mixes)
        v = fix_octaves([m for m, x in zip(mel, mel4) if x[3] == 0], bp["vocals"])
        i = [m for m, x in zip(mel, mel4) if x[3] != 0]
        if o["octaves"] == "stems":
            i = fix_octaves(i, bp["other"])
        it_v, it_i = iter(v), iter(i)
        mel = [next(it_v) if x[3] == 0 else next(it_i) for x in mel4]
    if str(o.get("refine", "0")) == "1":
        sb, _ = ss2_beats(work)
        step = float(np.median(np.diff(sb))) / 4 if len(sb) > 1 else 0.1
        v = refine_onsets([m for m, x in zip(mel, mel4) if x[3] == 0], bp["vocals"], step)
        it_v = iter(v)
        mel = [next(it_v) if x[3] == 0 else m for m, x in zip(mel, mel4)]
    # each note: on, off, pitch, confidence, and SheetSage2's track (0 sung, 1 played)
    melody = [n + [m[3]] for n, m in zip(agree(mel, others), mel4)]
    # bass
    if o["bass"] == "mt3stem":
        bn = [(n["on"], n["off"], n["pitch"]) for n in notes_file(os.path.join(work, "mt3_bass.json")) if not n["drum"]]
        bass = agree(lowest_line(bn, 60), bp["bass"] + [n for n in mt_pitched if n[2] < 60])
    elif o["bass"] == "bpstem":
        bass = agree(lowest_line(bp["bass"], 60), [n for n in mt_pitched if n[2] < 60])
    elif o["bass"] == "f0":
        bass = agree(bass_from_f0(work), bp["bass"] + [n for n in mt_pitched if n[2] < 60])
    elif o["bass"] == "mt3":
        bn = [(n["on"], n["off"], n["pitch"]) for n in mt if not n["drum"] and 32 <= n["program"] <= 39]
        bass = agree(lowest_line(bn, 60), bp["bass"])
    else:
        raise ValueError("bass=%s" % o["bass"])
    # drums
    if o["drums"] == "mt3":
        drums = drums_from_mt3(mt)
    elif o["drums"] == "mt3stem":
        drums = drums_from_mt3(notes_file(os.path.join(work, "mt3_drums.json")))
    elif o["drums"] == "bands":
        drums = drums_from_bands(work) if os.path.exists(os.path.join(work, "stems", "drums.flac")) else []
    else:
        raise ValueError("drums=%s" % o["drums"])
    # chords
    if o["chords"] == "ss2":
        chords = ss2_chords(work)
    elif o["chords"] == "notes":
        chords = chords_from_notes(list(mt_pitched) + [tuple(n[:3]) for n in bass], grid)
    else:
        raise ValueError("chords=%s" % o["chords"])
    # form
    fp = os.path.join(work, "barfeat_%s%s.npy" % (o["grid"], "_slow" if SS2_SUB != "ss2" else ""))
    if os.path.exists(fp):
        F = np.load(fp)
    else:
        F = bar_features(work, grid)
        np.save(fp, F)
    pairs, _ = repeats(F, o["form_thr"])
    route = dict(options=o, grid_note=grid_note, ss2_run=SS2_SUB,
                 grid=dict(beats=grid["beats"], downbeats=bar_times(grid), bars_beat_index=grid["bars"],
                           meter=grid["meter"], bpm=grid["bpm"]),
                 bars=bar_times(grid), melody=melody, bass=bass, drums=drums, chords=chords,
                 accomp=accomp_onsets(work) if os.path.exists(os.path.join(work, "stems", "other.flac")) else [],
                 repeats=[(i, j) for i, j, s in pairs], repeat_sims=pairs,
                 sections=ss2_sections(work) if os.path.exists(os.path.join(work, SS2_SUB, "structure.lab")) else [],
                 key=ss2_key(work) if os.path.exists(os.path.join(work, SS2_SUB, "key.lab")) else [],
                 instruments=instruments(mt, grid))
    jdump(route, os.path.join(work, "route.json"))
    return route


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
# YourMT3+'s own instrument classes, which it reports as these programs
MT3_NAMES = {0: "piano", 8: "chromatic percussion", 16: "organ", 24: "acoustic guitar", 25: "clean guitar", 26: "guitar",
             29: "distorted guitar", 32: "acoustic bass", 33: "bass", 40: "violin", 41: "viola", 42: "cello",
             43: "contrabass", 48: "strings", 52: "choir", 56: "trumpet", 57: "trombone", 58: "tuba", 60: "horn",
             61: "brass", 64: "soprano sax", 65: "alto sax", 66: "tenor sax", 67: "baritone sax", 68: "oboe",
             69: "english horn", 70: "bassoon", 71: "clarinet", 72: "piccolo", 73: "flute", 74: "recorder",
             80: "synth lead", 88: "synth pad", 100: "singing voice", 101: "singing voice (chorus)"}


def gm_name(p):
    if p in MT3_NAMES:
        return MT3_NAMES[p]
    return GM[p] if 0 <= p < len(GM) else "program %d" % p


def instruments(mt, grid, min_share=0.08):
    """Per 8 bars, the instruments YourMT3+ hears most (share of its notes there)."""
    bt = bar_times(grid)
    out = []
    for b0 in range(0, len(bt), 8):
        t0 = bt[b0]
        t1 = bt[b0 + 8] if b0 + 8 < len(bt) else 1e9
        c = collections.Counter()
        for n in mt:
            if t0 <= n["on"] < t1 and not n["drum"]:
                c[gm_name(n["program"])] += 1
        tot = sum(c.values())
        out.append((b0, [k for k, v in c.most_common() if tot and v / tot >= min_share]))
    return out


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, epilog=OPTIONS,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    models = argparse.ArgumentParser(add_help=False)
    models.add_argument("--sheetsage2", help="SheetSage2: local folder or Hugging Face repo id")
    models.add_argument("--mert2", help="MERT-v2-FullSong: local folder at SheetSage2's pinned revision")
    models.add_argument("--yourmt3", help="folder holding a copy of the mimbres/YourMT3 space")
    models.add_argument("--redo", action="store_true", help="run stages even when their output exists")
    r = sub.add_parser("run", parents=[models], help="analyse one recording")
    r.add_argument("audio")
    r.add_argument("work")
    r.add_argument("stages", nargs="*", help="stages (default: %s; also ss2slow, mt3stems)" % " ".join(STAGES))
    b = sub.add_parser("batch", parents=[models], help="analyse many: jobs.json is [[audio, work dir], ...]")
    b.add_argument("jobs")
    b.add_argument("stages", nargs="*")
    a = sub.add_parser("assemble", help="combine the stages into route.json", epilog=OPTIONS,
                       formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("work")
    a.add_argument("options", nargs="*", help="key=value, see below")
    args = ap.parse_args(argv)
    if args.cmd in ("run", "batch"):
        import sheetsage
        import yourmt3
        sheetsage.configure(args.sheetsage2, args.mert2)
        yourmt3.configure(args.yourmt3 or os.environ.get("YOURMT3"))
        jobs = [(args.audio, args.work)] if args.cmd == "run" else [tuple(j) for j in jload(args.jobs)]
        batch(jobs, args.stages or STAGES, redo=args.redo)
    else:
        kw = dict(x.split("=", 1) for x in args.options)
        r = assemble(args.work, **kw)
        print("melody %d bass %d drums %d chords %d repeats %d meter %d bpm %s%s" % (
            len(r["melody"]), len(r["bass"]), len(r["drums"]), len(r["chords"]), len(r["repeats"]),
            r["grid"]["meter"], r["grid"]["bpm"], ("\n" + r["grid_note"]) if r["grid_note"] else ""))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    main(sys.argv[1:])
