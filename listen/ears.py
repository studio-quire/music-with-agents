"""Ears: what a recording sounds like to audio models trained on real sound, and how your own descriptions of it
rank, with how far each kind of answer has been measured to hold.

    python ears.py AUDIO [AUDIO ...] [--from S --to S] [--ask TEXT TEXT ...] [--at S S ...] [--win S]
                   [--windows] [--top N] [--clap both|music|general] [--json]

    e.g. python ears.py whistled.wav flute.wav --ask "a person whistling" "a flute"

The models run on the CPU at below-normal priority, 3 threads: about 10 s a run (mostly loading), 1.7 GB of RAM at
peak with all three. Their weights (about 1.9 GB) come from Hugging Face on first use, into its usual cache.
- The tagger, MIT/ast-finetuned-audioset-10-10-0.4593 (AST on AudioSet): 527 fixed classes, among them
  Goose, Honk, Whistling, Humming, Choir, "Violin, fiddle", Flute, Trumpet, "Vehicle horn, car horn",
  Accordion, Folk music, Classical music. It says what a stretch is, as a probability per class: the mean
  over its windows / the peak window. Each ask also gets the tagger classes it names in words ("a goose
  honking": Goose, Honk; "a car horn": Vehicle horn).
- CLAP, an audio-text model, twice: laion/larger_clap_music_and_speech ("music") and laion/larger_clap_general
  ("general"). It scores --ask texts against the audio. A score is z: the cosine similarity measured against
  how the same text fits 400 everyday clips (AudioSet's evaluation set, kept as embeddings in data/; mean 0,
  spread 1 there), which takes out each text's own pull. Beside each ask, "known A/B" is calibration's median z
  on known clips of that thing / of its rivals (only for the asks calibrated, listed in README.md). With exactly
  two asks it prints their difference beside where known clips of each kind fell.
- Several files: the same ask is also set side by side across them. That is the steadier reading (the
  text's pull cancels), and the one to use for a version against a version.
--from/--to cut a stretch (s). Over 10 s it is read in 10 s windows (hop 5 s) and averaged; --windows prints
each. --at T T ... reads a window of --win s (default 2) centred on each time, for short events (a honk, an
entry) whose times the score gives; short windows repeat-pad for CLAP.

HOW FAR TO TRUST IT (measured 2026-11-20 by ears_calibrate.py on 286 real recordings of known class: 31 geese
from xeno-canto, ESC-50's 40 car horns and 52 other animals and sounds, players, whistlers (78s and MLEnd),
20 hummers (MLEnd), choirs and kazoos from the Internet Archive and the Library of Congress; 893 of AudioSet's
held-out evaluation clips; Sonatina's patches playing one tune; and 93 mixes of real geese into a band-and-
whistle passage of one of our pieces. The asks were a composer's words, fixed before any scoring; nothing was
tuned.)
- What is it (the tagger): the right source first, of 26, for 211 of 227 real recordings (93%); CLAP managed
  62-68%, so describe with the tagger. Its own class on real recordings, median and share over 0.2: geese
  0.74 / 90%, whistlers 0.79 / 86%, fiddlers 0.76 / 96% (classical violinists 0.74 / 94%: playing plainly
  doesn't stop a real fiddle reading as a violin), flutes 0.81 / 93%, choirs 0.45 / 87%, trumpets 0.59 / 60%,
  car horns 0.35 / 60%, hummers 0.20 / 50% (humming scores low even when right). On AudioSet's held-out
  clips these classes reach AUC 0.99-1.00 (humming 0.91), and other clips pass 0.2 less than 0.5% of the time.
  So a class at 0.2 or more is nearly always there; one near 0 where the real thing scores 0.5-0.8 is a
  plain "not heard as that". Uncalibrated here: Accordion, Harmonica and other classes it names.
- The contrasts asked, the right description ranked first (real and AudioSet clips):
    goose / trumpet / car horn (/ kazoo)  tagger 118/118; CLAP 96% (music), 98% (general). The tagger has
                                          no kazoo; CLAP named 5/7 and 7/7 real kazoos, but its "a kazoo"
                                          rises for trumpets and horns too (same-ask AUC 0.64 / 0.83)
    a person whistling / a flute          tagger 51/52; CLAP 79-81%, calling a third of real whistlers flutes
    people humming quietly / a choir      tagger 53/56; CLAP general 79%, music 61% (it calls nearly every
                                          hummer a choir)
    folk fiddle played plainly /          tagger 54%, CLAP music 70%, general 48%: all lean "classical",
      classical violin with vibrato       in old recordings and modern ones alike (45 real clips). But the
                                          two asks' difference parts known folk fiddlers from known classical
                                          violinists with AUC 0.95 (music; 0.83 general): read the printed
                                          difference against the known medians, not its sign. What it keys
                                          on (playing, tune, accompaniment) is not known
  For each of the three two-way contrasts the better CLAP's difference parts the two kinds of known clip
  with AUC 0.95 or more, though its plain ranking leans one way.
- A ranking's margin: pooled over the contrasts, a first ask under 0.5 z ahead was right 51-64% of the time
  (a coin), 0.5-1 z 76%, 1-1.5 z 89-94%, over 1.5 z 98%. A model's lean outlasts margins: in the humming
  contrast, music CLAP's 1.5 z margins were still wrong 1 time in 6.
- Inside a mix: real geese laid into a passage of band and whistle, at a built honk's level over the band
  (12 dB) and 6 dB either side: the tagger's Goose/Honk passed 0.2 in 77-81% of them (the passage alone: 0%).
  CLAP never ranked "a goose honking" first there (a 10 s window is mostly band), but its z for it rose from
  +0.35 to +2.8-3.1 (general; music +0.05 to +0.9-1.3). So in a mix, set the same ask across versions, or use
  --at.
- Animal or not: CLAP's "an animal" minus "a musical instrument" (music) parted 63 real animals from 202
  other sounds with AUC 1.00 (animals median +2.25, the rest -1.39, 17% of the rest above 0); alone, not in
  a mix. The tagger's Animal parent class stays low even for animals (median 0.05): read Goose, Honk, Bird.
- Sonatina, as it reads: its vibrato solo violins are violins (0.89), its flute, clarinet, trumpet and harp
  their own classes (0.89-0.95); its non-vibrato solo violin reads as a harmonica (0.84) and its marcato
  as brass (0.43); the oboe as clarinet or trumpet, the bassoon as brass, the tuba as a foghorn (0.51), the
  chorus as a theremin (0.24, choir not among its top classes).
- What it hasn't been shown to tell: anything finer than the contrasts above (vibrato as such, bowing,
  articulation, tone), mood or feeling (not calibrated), and anything about music that isn't a recognisable
  source. Built sounds (../perform/honk.py, whistle.py) are unlike the recordings the models learned from; a
  reading of one says what it resembles to them, which is the question, but not why.
Read it as a second opinion with these numbers attached: worth acting on when it says plainly that a sound
isn't heard as what was asked, and as one listener's resemblance otherwise.

Written by Claude Opus 5.5 (a helper to the performers), 2026-11-20, starting from an earlier audio-describing
script of Studio Quire's (a CLAP model naming instruments, genre and mood).
"""
import argparse
import ctypes
import hashlib
import json
import math
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "data")                 # the backgrounds for z, and calibration's reference numbers
REFERENCE = os.path.join(DATA, "ears_reference.json")
CACHE = os.environ.get("LISTEN_CACHE") or os.path.join(HERE, ".cache")    # text embeddings, kept per model
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TRANSFORMERS_VERBOSITY", "error")

CLAP_MODELS = {"music": "laion/larger_clap_music_and_speech", "general": "laion/larger_clap_general"}
CLAP_KEY = {"music": "clap_music", "general": "clap_general"}
AST_MODEL = "MIT/ast-finetuned-audioset-10-10-0.4593"
CLAP_SR, AST_SR = 48000, 16000
TEMPLATES = ["{}", "the sound of {}", "a recording of {}"]
# Parents too general to say anything in a description ("Music" is printed on its own).
GENERIC = {"Music", "Musical instrument", "Sound effect", "Inside, small room", "Inside, large room or hall",
           "Silence", "Speech"}
# Name parts left out when matching asks to tagger classes ("a goose honking" isn't a car horn).
NOT_A_NAME = {"Vehicle horn, car horn, honking": {"honking"}}
WORDLESS = {"music", "instrument", "sound", "sounds", "a", "an", "the", "of", "and"}


def snapshot(repo):
    from huggingface_hub import snapshot_download
    return snapshot_download(repo, max_workers=1)      # one at a time: on Windows without symlinks, parallel workers raced


def load(path, t0=None, t1=None):
    """Mono float32 at its own rate, cut to [t0, t1) seconds."""
    import soundfile as sf
    info = sf.info(path)
    sr = info.samplerate
    start = int(round((t0 or 0) * sr))
    stop = None if t1 is None else int(round(t1 * sr))
    x, sr = sf.read(path, start=start, stop=stop, dtype="float32", always_2d=True)
    return x.mean(axis=1), sr


def resample(x, sr, to):
    if sr == to:
        return x
    from scipy.signal import resample_poly
    g = math.gcd(sr, to)
    return resample_poly(x, to // g, sr // g).astype(np.float32)


def windows(n, sr, win, hop):
    """(start, stop) sample pairs covering n samples: one window if it fits, else hop-spaced, the last flush
    with the end."""
    w, h = int(win * sr), int(hop * sr)
    if n <= w:
        return [(0, n)]
    starts = list(range(0, n - w + 1, h))
    if starts[-1] + w < n:
        starts.append(n - w)
    return [(s, s + w) for s in starts]


def dbfs(x):
    return 20 * math.log10(math.sqrt(float(np.mean(x.astype(np.float64) ** 2))) + 1e-9) if len(x) else -120.0


def stem(w):
    w = w.lower()
    for suf in ("ing", "es", "s", "e"):
        if len(w) > len(suf) + 2 and w.endswith(suf):
            return w[: -len(suf)]
    return w


class Tagger:
    def __init__(self, threads=3):
        import torch
        from transformers import ASTFeatureExtractor, ASTForAudioClassification
        torch.set_num_threads(threads)
        self.torch = torch
        p = snapshot(AST_MODEL)
        self.fe = ASTFeatureExtractor.from_pretrained(p)
        self.model = ASTForAudioClassification.from_pretrained(p).eval()
        self.labels = [self.model.config.id2label[i] for i in range(len(self.model.config.id2label))]

    def probs(self, chunks):
        """Sigmoid class probabilities, one row per chunk of 16 kHz audio (each padded/cut to 10.24 s)."""
        out = []
        for k in range(0, len(chunks), 4):
            inp = self.fe(list(chunks[k:k + 4]), sampling_rate=AST_SR, return_tensors="pt")
            with self.torch.no_grad():
                out.append(self.torch.sigmoid(self.model(**inp).logits).numpy())
        return np.concatenate(out)

    def classes_named(self, text):
        """Tagger classes whose name (or one part of it, comma-separated) is spelled out by the words of text."""
        words = {stem(w) for w in re.findall(r"[a-z]+", text.lower())}
        hits = {}
        for i, lab in enumerate(self.labels):
            if lab in GENERIC:
                continue
            for part in lab.split(","):
                part = part.strip()
                if part.lower() in NOT_A_NAME.get(lab, ()):
                    continue
                need = frozenset(stem(w) for w in re.findall(r"[a-z]+", part.lower()) if w not in WORDLESS)
                if need and need <= words:
                    hits[i] = need
                    break
        # "a car horn" names "Vehicle horn, car horn" and, inside it, "Car": keep the fuller name only
        return [i for i, n in hits.items() if not any(n < m for m in hits.values())]


class Clap:
    def __init__(self, which="music", threads=3):
        import torch
        torch.set_num_threads(threads)
        self.torch = torch
        self.name = CLAP_MODELS[which]
        self.cache_dir = CACHE
        self._loaded = None

    def _load(self):
        """The weights, loaded when first needed (text already in the cache needs none)."""
        if self._loaded is None:
            from transformers import ClapModel, ClapProcessor
            p = snapshot(self.name)
            self._loaded = (ClapProcessor.from_pretrained(p), ClapModel.from_pretrained(p).eval())
        return self._loaded

    @property
    def proc(self):
        return self._load()[0]

    @property
    def model(self):
        return self._load()[1]

    def audio(self, chunks):
        """Unit embeddings, one per chunk of 48 kHz audio (<= 10 s each; shorter ones repeat-pad)."""
        out = []
        for k in range(0, len(chunks), 4):
            f = self.proc.feature_extractor(list(chunks[k:k + 4]), sampling_rate=CLAP_SR, return_tensors="pt")
            with self.torch.no_grad():
                e = self.model.get_audio_features(input_features=f["input_features"], is_longer=f.get("is_longer")).numpy()
            out.append(e / np.linalg.norm(e, axis=1, keepdims=True))
        return np.concatenate(out)

    def text(self, texts):
        """Unit embeddings, each the mean over TEMPLATES; cached per text."""
        os.makedirs(self.cache_dir, exist_ok=True)
        key = hashlib.sha1(json.dumps([self.name, TEMPLATES]).encode()).hexdigest()[:10]
        path = os.path.join(self.cache_dir, f"text-{key}.json")
        cache = json.load(open(path, encoding="utf-8")) if os.path.exists(path) else {}
        todo = [t for t in dict.fromkeys(texts) if t not in cache]
        for t in todo:
            tok = self.proc.tokenizer([tp.format(t) for tp in TEMPLATES], padding=True, return_tensors="pt")
            with self.torch.no_grad():
                e = self.model.get_text_features(**tok).numpy()
            e = e / np.linalg.norm(e, axis=1, keepdims=True)
            m = e.mean(0)
            cache[t] = (m / np.linalg.norm(m)).tolist()
        if todo:
            json.dump(cache, open(path, "w", encoding="utf-8"))
        return np.array([cache[t] for t in texts], dtype=np.float32)

    def background(self):
        path = os.path.join(DATA, f"background-{self.name.split('/')[-1]}.npy")
        return np.load(path) if os.path.exists(path) else None


def ask_scores(clap, emb, asks):
    """emb: (windows, d) unit audio embeddings. Per ask: raw cosine and z (against the background clips), the
    window mean of each, and z per window. Needs the background (data/, or made by ears_calibrate.py embed)."""
    T = clap.text(asks)
    sims = emb @ T.T                    # (windows, asks)
    b = clap.background() @ T.T
    zw = (sims - b.mean(0)) / (b.std(0) + 1e-6)
    return sims.mean(0), zw.mean(0), zw


def reference():
    """What calibration measured for the asks it was given (data/ears_reference.json), if it's there."""
    if not os.path.exists(REFERENCE):
        return {}
    c = json.load(open(REFERENCE, encoding="utf-8"))
    return {"asks": c.get("asks", {}), "diff": c.get("diff", {})}


def analyse(path, a, tagger, claps):
    x, sr = load(path, a.t0, a.t1)
    base = a.t0 or 0.0
    win = a.win or (2.0 if a.at else 10.0)
    if a.at:
        spans = [(int(max(0.0, t - base - win / 2) * sr), int(min(len(x), (t - base + win / 2) * sr))) for t in a.at]
    else:
        spans = windows(len(x), sr, win, win / 2)
    chunks = [x[s:e] for s, e in spans]
    levels = [dbfs(c) for c in chunks]
    P = tagger.probs([resample(c, sr, AST_SR) for c in chunks])
    mean, peak = P.mean(0), P.max(0)
    order = [i for i in np.argsort(-mean) if tagger.labels[i] not in GENERIC][: a.top]
    out = {"audio": path, "from": base, "to": base + len(x) / sr, "win": win, "dbfs": round(float(np.mean(levels)), 1),
           "windows": [{"from": round(base + s / sr, 2), "to": round(base + e / sr, 2), "dbfs": round(l, 1)}
                       for (s, e), l in zip(spans, levels)],
           "tags": [{"class": tagger.labels[i], "mean": round(float(mean[i]), 3), "peak": round(float(peak[i]), 3)} for i in order],
           "music": round(float(mean[tagger.labels.index("Music")]), 3)}
    if a.ask:
        c48 = [resample(c, sr, CLAP_SR) for c in chunks]
        rows = [{"ask": t, "z": {}, "raw": {}, "z_by_window": {},
                 "tagger": [{"class": tagger.labels[i], "mean": round(float(mean[i]), 3), "peak": round(float(peak[i]), 3)}
                            for i in tagger.classes_named(t)]} for t in a.ask]
        for m, clap in claps.items():
            raw, z, zw = ask_scores(clap, clap.audio(c48), a.ask)
            for i, r in enumerate(rows):
                r["raw"][m], r["z"][m] = round(float(raw[i]), 3), round(float(z[i]), 2)
                r["z_by_window"][m] = [round(float(v), 2) for v in zw[:, i]]
        rows.sort(key=lambda r: -np.mean(list(r["z"].values())))
        out["asks"] = rows
    if a.windows or a.at:
        for k, w in enumerate(out["windows"]):
            o = [i for i in np.argsort(-P[k]) if tagger.labels[i] not in GENERIC][:4]
            w["tags"] = [(tagger.labels[i], round(float(P[k][i]), 3)) for i in o]
            if a.ask:
                w["asks"] = sorted(((r["ask"], float(np.mean([v[k] for v in r["z_by_window"].values()]))) for r in out["asks"]),
                                   key=lambda t: -t[1])
    return out


def _known(ref, m, ask):
    k = ref.get("asks", {}).get(CLAP_KEY[m], {}).get(ask)
    return f"known {k['own'][0]:+.1f}/{k['rivals'][0]:+.1f}" if k else ""


def show(out, a, ref):
    n = len(out["windows"])
    print(f"{os.path.basename(out['audio'])}  {out['from']:.1f}-{out['to']:.1f} s, {n} window{'s' * (n > 1)} of "
          f"{out['win']:g} s, {out['dbfs']:.0f} dBFS")
    print("tagger (AudioSet classes, mean / peak window):  Music %.2f" % out["music"])
    print("   " + ", ".join(f"{t['class']} {t['mean']:.2f}/{t['peak']:.2f}" for t in out["tags"]))
    if a.ask:
        models = list(out["asks"][0]["z"])
        print("asks, CLAP z per model (\"known A/B\": calibration's median z on clips that are that thing / on its rivals),"
              " and the tagger's classes the ask names (mean/peak):")
        for r in out["asks"]:
            tg = "; ".join(f"{t['class']} {t['mean']:.2f}/{t['peak']:.2f}" for t in r["tagger"]) or "no tagger class"
            zs = "   ".join(f"{m} {r['z'][m]:+.2f}" + (f" ({_known(ref, m, r['ask'])})" if _known(ref, m, r["ask"]) else "")
                            for m in models)
            print(f"   {r['ask']:34} {zs}   [{tg}]")
        if len(a.ask) == 2:
            for m in models:
                d = next(r for r in out["asks"] if r["ask"] == a.ask[0])["z"][m] - next(r for r in out["asks"] if r["ask"] == a.ask[1])["z"][m]
                line = f"   {m}: '{a.ask[0]}' minus '{a.ask[1]}' = {d:+.2f} z"
                for key, c in ref.get("diff", {}).items():
                    con, km, field = key.split("/")
                    if km == CLAP_KEY[m] and field == "z" and ref["asks"].get(km, {}).get(a.ask[0], {}).get("contrast") == con \
                            and ref["asks"].get(km, {}).get(a.ask[1], {}).get("contrast") == con:
                        line += (f"; known clips of the first: median {c['a'][0]:+.2f} (half within {c['a'][1]:+.2f} to {c['a'][2]:+.2f}),"
                                 f" of the second: {c['b'][0]:+.2f} ({c['b'][1]:+.2f} to {c['b'][2]:+.2f}); parts them with AUC {c['auc']:.2f}")
                print(line)
    if a.windows or a.at:
        for w in out["windows"]:
            line = f"  {w['from']:6.1f}-{w['to']:6.1f} {w['dbfs']:5.0f} dB  " + ", ".join(f"{c} {p:.2f}" for c, p in w["tags"])
            if a.ask:
                line += "  |  " + ", ".join(f"{t} {v:+.1f}" for t, v in w["asks"])
            print(line)


def compare(outs, a):
    """The same ask across files: each text's own pull cancels, so this is the steadier reading."""
    names = [os.path.splitext(os.path.basename(o["audio"]))[0] for o in outs]
    models = list(outs[0]["asks"][0]["z"])
    w = max(len(t) for t in a.ask)
    print(f"\nthe same ask across files: z ({' / '.join(models)}), and [the tagger's classes it names, mean]:")
    print("   " + " " * w + "  " + "  ".join(f"{n[:22]:>22}" for n in names))
    for t in a.ask:
        cells = []
        for o in outs:
            r = next(r for r in o["asks"] if r["ask"] == t)
            tg = "/".join(f"{x['mean']:.2f}" for x in r["tagger"])
            cells.append("/".join(f"{r['z'][m]:+.1f}" for m in models) + (f" [{tg}]" if tg else ""))
        print(f"   {t:{w}}  " + "  ".join(f"{c:>22}" for c in cells))


def main():
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("audio", nargs="+", help="one or more files; with several, --ask is also compared across them")
    ap.add_argument("--from", dest="t0", type=float)
    ap.add_argument("--to", dest="t1", type=float)
    ap.add_argument("--ask", nargs="+", default=[], help="candidate descriptions to rank")
    ap.add_argument("--at", nargs="+", type=float, default=[], help="centre a window on each of these times (s)")
    ap.add_argument("--win", type=float, help="window length, s (default 10, or 2 with --at)")
    ap.add_argument("--windows", action="store_true", help="print every window, not only the summary")
    ap.add_argument("--top", type=int, default=8, help="tagger classes to name")
    ap.add_argument("--clap", choices=sorted(CLAP_MODELS) + ["both"], default="both")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--threads", type=int, default=3)
    a = ap.parse_args()
    try:
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x4000)
    except Exception:
        pass
    tagger = Tagger(a.threads)
    claps = {}
    if a.ask:
        for m in (sorted(CLAP_MODELS) if a.clap == "both" else [a.clap]):
            claps[m] = Clap(m, a.threads)
            if claps[m].background() is None:
                sys.exit("ears: no background for z in data/; run ears_calibrate.py embed first")
    outs = [analyse(p, a, tagger, claps) for p in a.audio]
    if a.json:
        print(json.dumps(outs if len(outs) > 1 else outs[0], ensure_ascii=False, indent=1))
        return
    ref = reference()
    for k, o in enumerate(outs):
        if k:
            print()
        show(o, a, ref)
    if len(outs) > 1 and a.ask:
        compare(outs, a)


if __name__ == "__main__":
    main()
