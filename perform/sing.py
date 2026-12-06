"""Singing a part with a DiffSinger voicebank, offline, without OpenUtau.

A voicebank (the folder OpenUtau would install) holds an acoustic model that turns phonemes, their
lengths and a pitch curve into a mel spectrogram, and a vocoder that turns that into sound; some banks
also want curves of voicing and tension, which their variance model predicts from the notes. For
wordless singing no phonemizer is needed: each note is one vowel, and the pitch curve is written here
from the notes, the way a singer moves between them (a glide into each new note, vibrato that grows
after the note has settled, a slow wander of a few cents), with a different seed for every singer so
that several together are a section rather than one voice copied.

    vb = Voicebank("path/to/Hoshino Hanami ~AIdol~ for DiffSinger v1.0")
    y = vb.sing(notes, vowel="a", seed=1)       notes: [(start s, dur s, midi, vel)] -> mono, 48 kHz

A bank that has no vocoder of its own (a `dsvocoder` folder) uses PERFORM_VOCODER (paths.py). Vowels are the
bank's own phoneme names: "a" for Hanami and Ritsu, "ja/a" for Lem (whose phonemes carry a language prefix);
hums are its nasals ("N", "m"; Lem "ja/N", "en/m").

Model inputs as OpenUtau (MIT licence) passes them (OpenUtau.Core/DiffSinger/DiffSingerRenderer.cs and
DiffSingerVariance.cs): tokens and durations in frames, padded with 8 frames of SP at each end; f0 in Hz
per frame; a speaker embedding per frame; `gender` (formant shift); velocity (consonant speed);
voicing and tension as predicted, plus the user's delta (tension +-10 at most).
"""
import glob
import json
import os

import numpy as np
import scipy.signal as sig
import yaml

SR = 48000
HEAD = TAIL = 8


def calibration(vb, midi=60, vowel="a"):
    """A gain that brings a bank to a common level: what it takes for a plain mezzo-forte phrase in the
    middle of its range (`midi`; 69 suited Hanami, 62 Ritsu, 52 Lem) to reach -20 dBFS RMS. Measured once per
    bank, note and vowel, kept in the state folder's bank_levels.json."""
    from paths import state
    path = state("bank_levels.json")
    table = json.load(open(path)) if os.path.exists(path) else {}
    key = f"{os.path.basename(os.path.normpath(vb.root))}|{midi}|{vowel}"
    if key not in table:
        notes = [(0.5 + i * 0.9, 0.85, midi + d, 0.85) for i, d in enumerate((0, 2, 4, 2, 0, -3, -1, 0))]
        y = vb.sing(notes, vowel=vowel, seed=0, vibrato=0.5)
        a = y[np.abs(y) > 1e-4]
        rms = float(np.sqrt(np.mean(a ** 2)))
        table[key] = 0.1 / rms
        json.dump(table, open(path, "w"), indent=1)
    return table[key]


def _session(path, threads=4):
    import onnxruntime as ort
    so = ort.SessionOptions()
    so.intra_op_num_threads = threads
    so.log_severity_level = 3
    return ort.InferenceSession(path, so, providers=["CPUExecutionProvider"])


def _yaml(path):
    return yaml.safe_load(open(path, encoding="utf-8"))


def _phonemes(path):
    if path.endswith(".json"):
        return json.load(open(path, encoding="utf-8"))
    return {p: i for i, p in enumerate(open(path, encoding="utf-8").read().split("\n")) if p}


class Voicebank:
    def __init__(self, root, vocoder=None):
        self.root = root
        cfg = self.cfg = _yaml(os.path.join(root, "dsconfig.yaml"))
        self.sr = cfg.get("sample_rate", 44100)
        self.hop = cfg.get("hop_size", 512)
        self.frame = self.hop / self.sr
        self.tokens = _phonemes(os.path.join(root, cfg["phonemes"]))
        self.langs = json.load(open(os.path.join(root, cfg["languages"]), encoding="utf-8")) \
            if cfg.get("use_lang_id") else {}
        self.acoustic = _session(os.path.join(root, cfg["acoustic"]))
        self.inputs = {i.name: i for i in self.acoustic.get_inputs()}
        self.speakers = {}
        for s in cfg.get("speakers") or []:
            self.speakers[os.path.basename(s)] = np.fromfile(os.path.join(root, s + ".emb"), np.float32)
        own = glob.glob(os.path.join(root, "dsvocoder", "*.yaml"))
        if own:                                   # the bank's own vocoder
            vcfg = _yaml(own[0])
            vocoder = os.path.join(os.path.dirname(own[0]), vcfg["model"])
        else:                                     # a shared one, its vocoder.yaml beside the .onnx
            if vocoder is None:
                from paths import vocoder as default_vocoder
                vocoder = default_vocoder()
            vcfg = _yaml(os.path.join(os.path.dirname(vocoder), "vocoder.yaml"))
        self.vocoder = _session(vocoder)
        # a bank's mels are log10 unless it says otherwise (OpenUtau's default); convert to the vocoder's
        mine, theirs = str(cfg.get("mel_base", "10")), str(vcfg.get("mel_base", "e"))
        self.mel_k = 1.0 if mine == theirs else (2.30259 if theirs == "e" else 0.434294)
        self.depth = cfg.get("max_depth", 1.0)
        self.variance = None
        needs = [k for k in ("voicing", "tension", "energy", "breathiness") if k in self.inputs]
        if needs:
            vdir = os.path.join(root, "dsvariance")
            vcfg = _yaml(os.path.join(vdir, "dsconfig.yaml"))
            self.variance = {
                "ling": _session(os.path.join(vdir, vcfg["linguistic"])),
                "var": _session(os.path.join(vdir, vcfg["variance"])),
                "names": [k for k in ("energy", "breathiness", "voicing", "tension") if vcfg.get(f"predict_{k}")],
                "speakers": {s: np.fromfile(os.path.join(vdir, s + ".emb"), np.float32) for s in vcfg.get("speakers") or []},
            }

    def token(self, ph):
        if ph not in self.tokens:
            raise KeyError(f"{ph!r} is not a phoneme of {os.path.basename(self.root)}")
        return self.tokens[ph]

    def lang(self, ph):
        return self.langs.get(ph.split("/")[0], 0) if "/" in ph else 0

    def speaker(self, mix, table=None):
        """mix: a name, or {name: weight}. Returns one embedding (blends are what OpenUtau does too)."""
        table = self.speakers if table is None else table
        if not table:
            return None
        if mix is None:
            return next(iter(table.values()))
        if isinstance(mix, str):
            return table[mix]
        tot = sum(mix.values())
        return sum(table[k] * w / tot for k, w in mix.items())

    # ------------------------------------------------------------------ pitch

    def f0_curve(self, notes, t0, n, rng, vibrato=1.0, scoop=1.0, wander=4.0):
        """MIDI pitch (float) per frame from t0. notes: one phrase's (start, dur, midi, vel), in order."""
        fr = self.frame
        t = t0 + np.arange(n) * fr
        target = np.full(n, float(notes[0][2]))
        for s, d, m, v in notes:
            target[t >= s] = m
        cents = np.zeros(n)
        prev = prev_end = None
        for s, d, m, v in notes:
            joined = prev is not None and s - prev_end < 0.12
            if joined and m != prev:
                # glide into the new note: starts 25-45 ms before it and takes 70-120 ms (a raised cosine)
                lead, length = rng.uniform(0.025, 0.045), rng.uniform(0.07, 0.12)
                a, b = s - lead, s - lead + length
                w = np.clip((t - a) / (b - a), 0, 1)
                w = 0.5 - 0.5 * np.cos(np.pi * w)
                region = (t >= a) & (t < b)
                cents[region] += ((prev + (m - prev) * w[region]) - target[region]) * 100
            elif not joined and scoop:
                # a fresh onset comes up from slightly under the note
                depth = rng.uniform(20, 40) * scoop
                w = np.clip((t - s) / rng.uniform(0.08, 0.13), 0, 1)
                cents += np.where(t >= s, -depth * (1 - w) ** 2, 0)
            prev, prev_end = m, s + d
        # vibrato: begins once a held note has settled, grows over 0.4 s
        if vibrato:
            rate, phase = rng.uniform(5.0, 5.8), rng.uniform(0, 2 * np.pi)
            depth = rng.uniform(22, 32) * vibrato
            env = np.zeros(n)
            for s, d, m, v in notes:
                if d >= 0.5:
                    on = s + min(0.35, d * 0.3)
                    env = np.maximum(env, np.clip((t - on) / 0.4, 0, 1) * ((t >= s) & (t < s + d)))
            if n > 12:
                env = sig.filtfilt(*sig.butter(1, 3.0 * fr * 2), env)
            cents += depth * env * np.sin(2 * np.pi * rate * t + phase)
        if wander:
            k = max(4, int(n * fr / 0.6))
            cents += np.interp(np.arange(n), np.linspace(0, n - 1, k), rng.normal(0, wander, k))
        return target + cents / 100

    # ------------------------------------------------------------------ singing

    @staticmethod
    def legato(notes, join=0.1, breath=0.05):
        """Close small gaps between notes (a gate of 0.99 means legato); a repeated pitch keeps a short
        break so it is sung again rather than held through."""
        notes = sorted(notes)
        out = []
        for i, (s, d, m, v) in enumerate(notes):
            if i + 1 < len(notes):
                s2, _, m2, _ = notes[i + 1]
                gap = s2 - (s + d)
                if -1e-6 < gap < join:
                    d = s2 - s - (breath if m2 == m else 0.0)
            out.append((s, d, m, v))
        return out

    @staticmethod
    def phrases(notes, gap=0.3):
        out, cur = [], []
        for n in notes:
            if cur and n[0] - (cur[-1][0] + cur[-1][1]) >= gap:
                out.append(cur)
                cur = []
            cur.append(n)
        if cur:
            out.append(cur)
        return out

    def _variance(self, toks, durs, pitch, spk, tension_delta):
        V = self.variance
        n = int(durs.sum())
        feeds = {"tokens": np.array([[self.token(t) for t in toks]], np.int64), "ph_dur": durs[None]}
        if self.langs:
            feeds["languages"] = np.array([[self.lang(t) for t in toks]], np.int64)
        enc = V["ling"].run(None, feeds)[0]
        vin = {i.name for i in V["var"].get_inputs()}
        feeds = {"encoder_out": enc, "ph_dur": durs[None], "pitch": pitch[None].astype(np.float32),
                 "retake": np.ones((1, n, len(V["names"])), bool)}
        for k in V["names"]:
            feeds[k] = np.zeros((1, n), np.float32)
        if "steps" in vin:
            feeds["steps"] = np.array(10, np.int64)
        if "spk_embed" in vin:
            feeds["spk_embed"] = np.repeat(self.speaker(spk, V["speakers"])[None, None], n, axis=1).astype(np.float32)
        outs = dict(zip([o.name for o in V["var"].get_outputs()], V["var"].run(None, feeds)))
        res = {}
        for k in V["names"]:
            x = outs[k + "_pred"][0]
            if k == "tension":
                x = np.clip(x + tension_delta, -10, 10)
            res[k] = x.astype(np.float32)
        return res

    @staticmethod
    def takes(phrase, longest=5.0, overlap=0.8):
        """A note longer than a singer holds (or the model renders cleanly: a 13 s vowel fell apart
        into noise) is sung as overlapping takes, as a choir staggers its breathing.
        Returns [(notes, fade_in s, fade_out s)]."""
        out, cur, fade_in = [], [], 0.0
        for s, d, m, v in phrase:
            if d <= longest:
                cur.append((s, d, m, v))
                continue
            k = int(np.ceil((d - overlap) / (longest - overlap)))
            ln = (d + (k - 1) * overlap) / k
            starts = [s + i * (ln - overlap) for i in range(k)]
            cur.append((s, ln, m, v))
            out.append((cur, fade_in, overlap))
            for st in starts[1:-1]:
                out.append(([(st, ln, m, v)], overlap, overlap))
            cur, fade_in = [(starts[-1], s + d - starts[-1], m, v)], overlap
        if cur:
            out.append((cur, fade_in, 0.0))
        return out

    def sing_phrase(self, notes, vowel, speaker, gender, rng, vibrato, steps, tension, wander):
        fr = self.frame
        t0 = notes[0][0] - HEAD * fr
        end = notes[-1][0] + notes[-1][1]
        bounds, toks = [t0, notes[0][0]], ["SP"]
        for i, (s, d, m, v) in enumerate(notes):
            if s > bounds[-1] + 1e-4:            # a rest inside the phrase
                toks.append("SP")
                bounds.append(s)
            toks.append(vowel if isinstance(vowel, str) else vowel[i % len(vowel)])
            bounds.append(s + d)
        toks.append("SP")
        bounds.append(end + TAIL * fr)
        frames = np.round((np.array(bounds) - t0) / fr).astype(np.int64)
        durs = np.diff(frames)
        keep = durs > 0
        toks = [t for t, k in zip(toks, keep) if k]
        durs = durs[keep].astype(np.int64)
        n = int(durs.sum())
        pitch = self.f0_curve(notes, t0, n, rng, vibrato, wander=wander)
        f0 = (440.0 * 2 ** ((pitch - 69) / 12)).astype(np.float32)
        feeds = {"tokens": np.array([[self.token(t) for t in toks]], np.int64), "durations": durs[None], "f0": f0[None]}
        I = self.inputs
        if "languages" in I:
            feeds["languages"] = np.array([[self.lang(t) for t in toks]], np.int64)
        if "gender" in I:
            g = gender(pitch) if callable(gender) else np.full(n, gender)
            feeds["gender"] = np.asarray(g, np.float32)[None]
        if "velocity" in I:
            feeds["velocity"] = np.ones((1, n), np.float32)
        if "spk_embed" in I:
            feeds["spk_embed"] = np.repeat(self.speaker(speaker)[None, None], n, axis=1).astype(np.float32)
        if self.variance is not None:
            feeds.update({k: v[None] for k, v in self._variance(toks, durs, pitch, speaker, tension).items()})
        if "depth" in I:
            if I["depth"].type == "tensor(int64)":        # older banks: integer depth and a speedup that divides it
                depth = int(self.depth)
                speedup = max(1, depth // steps)
                while depth % speedup:
                    speedup -= 1
                feeds["depth"] = np.array(depth, np.int64)
                feeds["speedup"] = np.array(speedup, np.int64)
            else:
                feeds["depth"] = np.array(float(self.depth), np.float32)
        if "steps" in I:
            feeds["steps"] = np.array(steps, np.int64)
        mel = self.acoustic.run(None, feeds)[0] * self.mel_k
        wav = self.vocoder.run(None, {"mel": mel.astype(np.float32), "f0": f0[None]})[0][0]
        return t0, wav

    def sing(self, notes, vowel="a", speaker=None, gender=0.0, seed=0, vibrato=1.0, steps=20, timing=0.0,
             t_from=0.0, dynamics=None, wander=4.0):
        """A whole part as one mono track at 48 kHz starting at t_from seconds.
        timing: each phrase moved by up to this many seconds (a section's spread).
        dynamics(vel) -> (speaker mix or None, tension delta, gain): how the voice changes with loudness."""
        rng = np.random.default_rng(seed)
        notes = self.legato(notes)
        pieces = []
        work = []
        for ph in self.phrases(notes):
            shift = rng.uniform(-timing, timing) if timing else 0.0
            work += self.takes([(s + shift, d, m, v) for s, d, m, v in ph])
        for ph, fin, fout in work:
            vel = float(np.mean([v for *_, v in ph]))
            spk, ten = speaker, 0.0
            if dynamics:
                mix, ten, _ = dynamics(vel)
                spk = mix if mix is not None else speaker
            t0, w = self.sing_phrase(ph, vowel, spk, gender, rng, vibrato, steps, ten, wander)
            if fin or fout:                       # equal-power joins between takes of one long note
                tt = t0 + np.arange(len(w)) / self.sr
                a, b = ph[0][0], ph[-1][0] + ph[-1][1]
                g = np.ones(len(w))
                if fin:
                    g *= np.sin(0.5 * np.pi * np.clip((tt - a) / fin, 0, 1))
                if fout:
                    g *= np.cos(0.5 * np.pi * np.clip((tt - (b - fout)) / fout, 0, 1))
                w = w * g
            if dynamics:                          # loudness follows each note's velocity, smoothly
                tt = t0 + np.arange(len(w)) / self.sr
                g = np.full(len(w), dynamics(ph[0][3])[2])
                for s, d, m, v in ph:
                    g[tt >= s] = dynamics(v)[2]
                k = int(0.06 * self.sr) | 1
                g = np.convolve(np.pad(g, k // 2, mode="edge"), np.ones(k) / k, "valid")
                w = w * g
            pieces.append((t0, w))
        end = max(t0 + len(w) / self.sr for t0, w in pieces)
        out = np.zeros(int((end - t_from) * SR) + SR, np.float32)
        for t0, w in pieces:
            y = sig.resample_poly(w, SR // 300, self.sr // 300).astype(np.float32) if self.sr != SR else w
            i = int(round((t0 - t_from) * SR))
            if i < 0:
                y, i = y[-i:], 0
            if i < len(out):
                out[i:i + len(y)] += y[:len(out) - i]
        return out
