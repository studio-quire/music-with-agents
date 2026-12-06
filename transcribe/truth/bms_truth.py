"""bms_truth.py: a BMS rhythm-game package rendered to a mix, with every note and drum hit in it written down, as
ground truth for transcription from audio.

  python bms_truth.py <package folder> <out dir> [--chart FILE] [--tune RX] [--tune-broad RX] [--bass RX] [--skip RX]
                      [--notes notes.json] [--octave TRACK=SHIFT ...]
  python bms_truth.py <package folder> --tracks          list the chart's tracks, to choose the roles from

Why BMS: a BMS package is a chart plus the producer's own sound slices ("keysounds"), one per note or hit, so
rendering every slice at its chart time gives the mix as a player hears it with every note hit, while the chart
says exactly when each slice sounds. Where the producer named the slices with their pitches (lead_c5.ogg,
v100l8o4c.wav and the like), every note of the mix is known, in real productions no transcription model has seen.

Writes into out dir:
  mix.flac     the whole mix, backing audio included (44.1 kHz stereo, peak -1 dBFS); each keysound cut when the
               same keysound is triggered again, as players do
  truth.json   notes [on, off, pitch, track, source], drums [t, role], backing [on, off, file], unnamed [t, track]
               (sounds with no pitch in their name and not drum-like: left out of the note truth), bars [{sec,
               beats, bpm}], octave_fixes, roles (from the options), title, artist
Two ways to get the pitches:
  --notes notes.json   the chart's notes.json from ../../scores/bms/bms_convert.py, which detects each keysound's
                       pitches from its audio. Track octaves are checked against that detection (naming conventions
                       differ about which octave is 4), and pitch-class-only and unnamed keysounds are pitched from
                       it. This is the truth the figures in ../README.md were measured on; rebuilt this way, the
                       thirteen test packages came back note for note.
  (alone)              pitches from names only, at the octaves named; --octave TRACK=SHIFT moves a track by hand.
                       On the same thirteen packages: 78.5% of the measured truth's notes at the same pitch, 93.7%
                       at the same pitch class (the rest: tracks named whole octaves off, and keysounds whose pitch
                       only the audio gives). Two simple automatic octave checks (pYIN, a harmonic-series fit) were
                       tried here and did worse than none (76.9%), so there isn't one.
Note sources: "named", "det" (detected), "guess" (a pitch class from the name placed at the detected register),
"unsure" (a low-confidence detection, or a pitch class from the name placed near middle C); measure.py counts
named, det and guess as sure. Drum roles (k kick, s snare, h hat, r ride, c crash, t tom, p other, brk a break or
loop) come from track names, or for unnamed short noisy sounds from their brightness and length.

Roles are regular expressions over track names, used by measure.py: --tune (the tracks that carry the tune; the tune
is their highest note at each onset), --tune-broad (tracks the tune can move to), --bass (its lowest note at each
onset), --skip (tracks named with pitches that are really drums or loops). Choosing them is a judgement per package:
run --tracks first and read the names, note counts and registers.

Packages are untrusted downloads: this reads them as data and runs nothing from them. Written by Claude Opus 5.5
(2026-11-20) for Studio Quire, from the BMS reader Sonnet 5.5 agents wrote for the same project.
"""
import os
import re
import sys
import json
import bisect
import collections
import numpy as np
import soundfile as sf

SR = 44100
CHART_EXT = (".bms", ".bme", ".bml", ".pms", ".bmx")
AUDIO_EXT = (".ogg", ".wav", ".flac", ".mp3")
PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
BACKING_SEC = 12.0


# ---------------------------------------------------------------- the chart

def read_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("cp932", errors="replace")


def parse_chart(path):
    """-> dict(header, wav {id: file}, bpmx, stopx, measure_len {m: fraction}, objects [(measure, channel, frac,
    value)], lnobj). #RANDOM blocks: the #IF 1 branch."""
    header, wav, bpmx, stopx, mlen, objs = {}, {}, {}, {}, {}, []
    lnobj = None
    stack, active = [], True
    for line in read_text(path).splitlines():
        line = line.strip()
        if not line.startswith("#"):
            continue
        up = line.upper()
        if up.startswith(("#RANDOM", "#SETRANDOM", "#ENDRANDOM")):
            continue
        if up.startswith("#IF"):
            m = re.match(r"#IF\s+(\d+)", up)
            stack.append(active)
            active = active and (m is not None and m.group(1) == "1")
            continue
        if up.startswith(("#ELSEIF", "#ELSE")):
            if stack:
                active = False
            continue
        if up.startswith("#ENDIF"):
            if stack:
                active = stack.pop()
            continue
        if not active:
            continue
        m = re.match(r"#(\d{3})([0-9A-Za-z]{2}):(.*)$", line)
        if m:
            meas, ch, data = int(m.group(1)), m.group(2).upper(), m.group(3).strip()
            if ch == "02":
                try:
                    mlen[meas] = float(data)
                except ValueError:
                    pass
                continue
            n = len(data) // 2
            for i in range(n):
                v = data[2 * i:2 * i + 2]
                if v != "00":
                    objs.append((meas, ch, i / n, v.upper()))
            continue
        for name, target, conv in (("WAV", wav, str), ("BPM", bpmx, float), ("STOP", stopx, float)):
            m = re.match(r"#%s([0-9A-Za-z]{2})\s+(.*)$" % name, line, re.I)
            if m:
                try:
                    target[m.group(1).upper()] = conv(m.group(2).strip() if conv is str else
                                                      re.match(r"[\d.]+", m.group(2)).group(0))
                except (AttributeError, ValueError):
                    pass
                break
        else:
            m = re.match(r"#LNOBJ\s+([0-9A-Za-z]{2})", line, re.I)
            if m:
                lnobj = m.group(1).upper()
                continue
            m = re.match(r"#(\w+)[ \t]+(.*)$", line)
            if m:
                header.setdefault(m.group(1).upper(), m.group(2).strip())
    return dict(header=header, wav=wav, bpmx=bpmx, stopx=stopx, measure_len=mlen, objects=objs, lnobj=lnobj)


def channel_kind(ch):
    if ch == "01":
        return "bgm"
    if ch == "03":
        return "bpm"
    if ch == "08":
        return "bpmx"
    if ch == "09":
        return "stop"
    if re.match(r"^[1-2][1-9]$", ch):
        return "play"
    if re.match(r"^[5-6][1-9]$", ch):
        return "ln"
    if re.match(r"^[3-4][1-9]$|^[7-8][1-9]$", ch):
        return "invisible"
    return "other"


def timing(ch):
    """-> (start beat of each measure, tempo changes [(beat, bpm)], beat -> seconds, last measure). Quarter beats."""
    mlen = ch["measure_len"]
    last = max([o[0] for o in ch["objects"]] + [0])
    starts, b = {}, 0.0
    for m in range(0, last + 2):
        starts[m] = b
        b += 4.0 * mlen.get(m, 1.0)
    hb = ch["header"].get("BPM", "120")
    base = float(re.match(r"[\d.]+", hb).group(0)) if re.match(r"[\d.]+", hb) else 120.0
    tempos, stops = [(0.0, base)], []
    for meas, c, frac, v in ch["objects"]:
        k = channel_kind(c)
        beat = starts[meas] + frac * 4.0 * mlen.get(meas, 1.0)
        if k == "bpm":
            tempos.append((beat, float(int(v, 16))))
        elif k == "bpmx" and v in ch["bpmx"]:
            tempos.append((beat, ch["bpmx"][v]))
        elif k == "stop" and v in ch["stopx"]:
            stops.append((beat, ch["stopx"][v] / 48.0))
    tempos.sort(key=lambda x: x[0])
    stops.sort(key=lambda x: x[0])
    stopmap = collections.defaultdict(float)
    for sb, d in stops:
        stopmap[sb] += d
    tmap = dict(tempos)
    marks, sec, prev, bpm = [], 0.0, 0.0, tempos[0][1]
    for pt in sorted(set([t[0] for t in tempos] + [s[0] for s in stops])):
        if pt > prev:
            sec += (pt - prev) * 60.0 / bpm
        if pt in tmap and tmap[pt] > 0:
            bpm = tmap[pt]
        sec += stopmap.get(pt, 0.0) * 60.0 / bpm
        marks.append((pt, sec, bpm))
        prev = pt
    keys = [m[0] for m in marks]

    def to_sec(beat):
        i = bisect.bisect_right(keys, beat) - 1
        if i < 0:
            return beat * 60.0 / tempos[0][1]
        pb, s, bp = marks[i]
        return s + (beat - pb) * 60.0 / bp

    def bpm_at(beat):
        cur = tempos[0][1]
        for tb, tv in tempos:
            if tb <= beat + 1e-9:
                cur = tv
        return cur
    return starts, tempos, to_sec, bpm_at, last


def charts(folder):
    for r, _, fs in os.walk(folder):
        for f in fs:
            if f.lower().endswith(CHART_EXT):
                yield os.path.join(r, f)


def best_chart(folder):
    """The chart with the most sound objects among those with the fewest tempo changes: every chart of a song
    carries its whole music, but gimmick charts (dozens of tempo jumps, the notes respaced to match) bend the bars."""
    found = []
    for c in charts(folder):
        try:
            objs = parse_chart(c)["objects"]
        except Exception:
            continue
        found.append((sum(1 for o in objs if o[1] in ("03", "08")), sum(1 for o in objs if o[3] != "00"), c))
    if not found:
        return None
    least = min(t for t, _, _ in found)
    best, bn = None, -1
    for t, n, c in found:
        if t <= least + 2 and n > bn:
            best, bn = c, n
    return best


_dir_cache = {}


def resolve_audio(folder, name):
    """The audio file for a #WAV name: extension fallbacks, any case, Windows backslashes."""
    name = name.replace("\\", "/")
    stem, ext = os.path.splitext(name)
    d = os.path.join(folder, os.path.dirname(name))
    if not os.path.isdir(d):
        return None
    cache = _dir_cache.get(d)
    if cache is None:
        cache = {}
        for fn in os.listdir(d):
            s, e = os.path.splitext(fn)
            cache.setdefault(s.lower(), {})[e.lower()] = fn
        _dir_cache[d] = cache
    ents = cache.get(os.path.basename(stem).lower())
    if not ents:
        return None
    for e in [ext.lower()] + list(AUDIO_EXT):
        if e in ents:
            return os.path.join(d, ents[e])
    return None


# ---------------------------------------------------------------- keysound names

MID2BMS = re.compile(r"v(\d+)l(\d+)(?:[-_](\d+))?o(\d)([a-g])(p?)(?![a-z])", re.I)   # v100l8o4c (Mid2BMS)
PLAIN = re.compile(r"(?:^|[_\- ])([A-G])([#b]?)(-?\d)(?![0-9a-z])")                     # lead_C#5
TRACK_CODE = re.compile(r"^([A-Za-z])-(\d+)-")       # <letter>-<part>-...: digits that are not note names
PCSET = re.compile(r"_\d{3,}_([a-gp]+)$", re.I)      # chord_001_ceg: pitch classes, no octave
DRUM_RE = re.compile(r"(?<![a-z])(kick|snare|hi_?hat|hat|drum|perc|bd|sd|hh|cym|crash|clap|tom|break|amen|fill|rim|"
                     r"ride|bass_?drum)s?(?![a-z])|cymbal|hihat|percuss", re.I)
GM_DRUM = {35: "k", 36: "k", 37: "s", 38: "s", 39: "s", 40: "s", 41: "t", 43: "t", 45: "t", 47: "t", 48: "t", 50: "t",
           42: "h", 44: "h", 46: "h", 49: "c", 52: "c", 55: "c", 57: "c", 51: "r", 53: "r", 59: "r"}


def track_of(stem):
    """A keysound's track (its instrument group) from its name: the name up to its numbering."""
    s = re.sub(r"^[brp]_", "", stem, flags=re.I)
    toks = s.split("_")
    out = []
    for t in toks:
        if re.match(r"^\d+([-\s(].*)?$", t) or re.match(r"^v\d+l\d+", t, re.I):
            break
        out.append(t)
    g = "_".join(out).strip().lower()
    g = re.sub(r"[\s_\-,.]*(?:marker\s*)?#?\s*\d+(?:[-.,]\d+)*[\s,.]*$", "", g).strip(" -_,.")
    if not g and toks and re.match(r"^\d+", toks[0]):
        return "bank" + toks[0].lower()
    return g or "(numbered)"


def decode_name(fn):
    """-> dict(pitch, pcs, length_beats, track) from a keysound's file name."""
    stem = os.path.splitext(os.path.basename(fn.replace("\\", "/")))[0]
    r = dict(pitch=None, pcs=None, length_beats=None, track=track_of(stem))
    m = MID2BMS.search(stem.lower())
    if m:
        vel, den, num, octv, nn, sh = m.groups()
        r.update(pitch=12 * int(octv) + PC[nn] + (1 if sh else 0), length_beats=4.0 * int(num or 1) / int(den))
        return r
    m = TRACK_CODE.match(stem)
    if m:
        r["track"] = "part_%s-%s" % (m.group(1).lower(), m.group(2))
        return r
    m = PLAIN.search(stem)
    if m:
        nn, acc, octv = m.groups()
        r["pitch"] = 12 * (int(octv) + 1) + PC[nn.lower()] + (1 if acc == "#" else -1 if acc == "b" else 0)
        return r
    m = PCSET.search(stem.lower())
    if m:
        pcs = []
        for c in m.group(1):
            if c == "p" and pcs:
                pcs[-1] = (pcs[-1] + 1) % 12
            elif c in PC:
                pcs.append(PC[c])
        r["pcs"] = pcs or None
    return r


def drum_role_by_name(track, pitch):
    g = track.lower()
    if re.search(r"(?<![a-z])(dr )?(amen|break|fill|loop|filter)|break", g):
        return "brk"
    if re.search(r"kick|bass_?drum|(?<![a-z])bd(?![a-z])", g):
        return "k"
    if re.search(r"snare|clap|rim|(?<![a-z])sd(?![a-z])", g):
        return "s"
    if re.search(r"hi_?hat|hat|(?<![a-z])hh(?![a-z])", g):
        return "h"
    if "ride" in g:
        return "r"
    if re.search(r"crash|cym", g):
        return "c"
    if re.search(r"(?<![a-z])tom", g):
        return "t"
    if "drum" in g and pitch is not None:
        return GM_DRUM.get(pitch, "p")
    return "p"


# ---------------------------------------------------------------- the keysounds' audio

_audio = {}


def load(path):
    if path not in _audio:
        try:
            a, sr = sf.read(path, dtype="float32", always_2d=True)
        except Exception:
            _audio[path] = None
            return None
        if a.shape[1] == 1:
            a = np.repeat(a, 2, axis=1)
        a = a[:, :2]
        if sr != SR:
            import librosa
            a = librosa.resample(a.T, orig_sr=sr, target_sr=SR).T.astype(np.float32)
        _audio[path] = a
    return _audio[path]


def sound_features(a):
    """-> (seconds it sounds for, within 30 dB of its peak), spectral centroid (Hz), spectral flatness, of a slice."""
    x = a.mean(1)
    if len(x) < 512 or np.abs(x).max() < 1e-4:
        return 0.0, 0.0, 1.0
    hop = int(0.02 * SR)
    n = len(x) // hop
    env = np.array([np.sqrt(np.mean(x[i * hop:(i + 1) * hop] ** 2) + 1e-12) for i in range(max(1, n))])
    edb = 20 * np.log10(env + 1e-6)
    pk = int(np.argmax(edb))
    above = np.nonzero(edb[pk:] > edb[pk] - 30)[0]
    sec = (pk + (above[-1] if len(above) else 0) + 1) * 0.02
    seg = x[pk * hop: pk * hop + int(0.6 * SR)]
    seg = seg * np.hanning(len(seg)) if len(seg) > 16 else seg
    S = np.abs(np.fft.rfft(seg, n=max(4096, len(seg))))
    f = np.fft.rfftfreq(max(4096, len(seg)), 1 / SR)
    sel = (f > 50) & (f < 12000)
    cent = float((f[sel] * S[sel] ** 2).sum() / ((S[sel] ** 2).sum() + 1e-12))
    band = np.sqrt(S[(f > 50) & (f < 8000)]) + 1e-9
    flat = float(np.exp(np.mean(np.log(band))) / np.mean(band))
    return sec, cent, flat


# ---------------------------------------------------------------- with the score converter's pitch detection

FX_RE = re.compile(r"fx|sfx|noise|riser|sweep|vocal|voice|choir|speech|vox|sample|reverse|rev_|impact|atmos|ambien", re.I)
TONAL_NAME = re.compile(r"bass|sub|lead|pad|string|piano|pluck|bell|harp|organ|synth|violin|guitar|vln|st", re.I)


def unpitched_rule(d):
    """Drum or noise by spectrum alone (fitted on named drums against named pitched keysounds of 12 packages: about
    95% of drums caught, 14% of pitched keysounds wrongly flagged); applied only where no name decides."""
    t, fl, c = d.get("tonal", 1), d.get("flat", 0), d.get("cent", 0)
    if t > 0.90:
        return c > 4073
    if fl > 0.73:
        return True
    return c <= 176 and d.get("sound_sec", 1) < 0.3


def drum_role_by_sound(d):
    cent, sec = d.get("cent", 2000), d.get("sound_sec", d.get("dur", 0.2))
    if cent < 600 and sec < 0.7:
        return "k"
    if cent > 6500:
        return "c" if sec > 0.5 else "h"
    if cent > 2200:
        return "s" if sec < 0.5 else "c"
    return "p"


def unsure_note(d, midi, rel):
    f0 = 440.0 * 2 ** ((midi - 69) / 12.0)
    return d.get("dur", 1) * f0 < 6 or d.get("tonal", 1) < 0.75 or rel < 0.5


def octave_fixes_detected(events, detect):
    """The same vote as octave_fixes, from the converter's detected pitches: a keysound votes for the shift from its
    name to the nearest detected pitch of the same pitch class."""
    votes = collections.defaultdict(dict)
    for ev in events:
        d = detect.get(ev["file"], {})
        if ev["pitch"] is not None and not DRUM_RE.search(ev["group"]) and d.get("kind") in ("note", "chord", "phrase"):
            near = [q for q in d.get("pitches", []) if (q - ev["pitch"]) % 12 == 0]
            votes[ev["group"]][ev["file"]] = (min(near, key=lambda q: abs(q - ev["pitch"])) - ev["pitch"]) if near else None
    fix = {}
    for g, v in votes.items():
        voted = [x for x in v.values() if x is not None]
        if len(v) >= 5 and len(voted) >= 0.6 * len(v):
            top, n = collections.Counter(voted).most_common(1)[0]
            if top != 0 and n >= 0.8 * len(voted):
                fix[g] = top
    return fix


def interpret_detected(ev, d, fixes):
    """One event read with its keysound's detected pitches, as the score converter reads it ->
    ("drum", role) | ("notes", [(pitch, unsure)], source) | ("phrase", [(dt, [(pitch, unsure)])]) | ("backing",)
    | ("drop",)."""
    g = ev["group"]
    if DRUM_RE.search(g):
        return ("drum", drum_role_by_name(g, ev["pitch"]))
    if ev["pitch"] is not None:
        return ("notes", [(ev["pitch"] + fixes.get(g, 0), False)], "named")
    kind = d.get("kind")
    sec = d.get("sound_sec", d.get("dur", 0))
    if g in ("bgm", "backing", "bg") or (ev.get("audio_sec") or 0) >= BACKING_SEC:
        return ("backing",)
    if ev["pcs"]:
        det = (d.get("pitches") or d.get("alt_pitches") or []) if kind in ("note", "chord", "phrase", "unpitched") else []
        out, src = [], "named"
        ref = sorted(det)[len(det) // 2] if det else 60
        for pc in dict.fromkeys(ev["pcs"]):
            cand = [q for q in det if q % 12 == pc]
            if cand:
                out.append((min(cand), False))
            else:                    # the missing pitch class placed near the detected register, flagged
                base = ref - (ref % 12) + pc
                if abs(base + 12 - ref) < abs(base - ref):
                    base += 12
                out.append((base, True))
                src = "guess"
        return ("notes", sorted(out), src)
    tonal_name = TONAL_NAME.search(g) and not re.search(r"bass_?drum", g, re.I)
    unp = kind == "unpitched" or (kind in ("note", "chord", "phrase") and not tonal_name and unpitched_rule(d))
    if unp or kind in (None, "silent", "missing", "error"):
        if unp and not FX_RE.search(g) and (sec < 0.9 or d.get("cent", 0) > 4500):
            return ("drum", drum_role_by_sound(d))
        return ("drop",)
    if kind == "phrase" and d.get("seq"):
        return ("phrase", [(t, [(q, True) for q in ps]) for t, ps in d["seq"]])
    ps = d.get("pitches") or []
    if kind == "note" or len(ps) == 1:
        out = [(ps[0], unsure_note(d, ps[0], 1.0))] if ps else []
    else:
        out = [(q, unsure_note(d, q, 0.5)) for q in ps]
    if not out:
        return ("drop",)
    return ("notes", out, "unsure" if any(u for _, u in out) else "det")


def classify_detected(doc, folder, bpm_at, octaves):
    """notes.json from scores/bms/bms_convert.py (or anything writing its events and detect fields)."""
    events, detect = doc["events"], doc.get("detect", {})
    fixes = octave_fixes_detected(events, detect)
    fixes.update(octaves or {})
    notes, drums, backing, unnamed = [], [], [], []
    for ev in events:
        d = detect.get(ev["file"], {})
        r = interpret_detected(ev, d, fixes)
        t = ev["sec"]
        if r[0] == "backing":
            backing.append((t, t + (ev.get("audio_sec") or 0), ev["file"]))
        elif r[0] == "drum":
            drums.append((t, r[1]))
        elif r[0] == "notes":
            dur = (ev["length_beats"] * 60.0 / bpm_at(ev["beat"]) if ev["length_beats"]
                   else d.get("sound_sec") or ev.get("audio_sec") or 0.25)
            for m, unsure in r[1]:
                notes.append((t, t + min(dur, 8.0), int(m), ev["group"], "unsure" if unsure else r[2]))
        elif r[0] == "phrase":
            for dt, ps in r[1]:
                for m, _ in ps:
                    notes.append((t + dt, t + dt + 0.2, int(m), ev["group"], "unsure"))
    placed = [dict(sec=ev["sec"], file=ev["file"], path=resolve_audio(folder, ev["file"])) for ev in events]
    return placed, notes, drums, backing, unnamed, {k: v for k, v in fixes.items() if v}


# ---------------------------------------------------------------- the package

def events_of(chart):
    folder = os.path.dirname(os.path.abspath(chart))
    ch = parse_chart(chart)
    starts, tempos, to_sec, bpm_at, last = timing(ch)
    dec = {k: decode_name(n) for k, n in ch["wav"].items()}
    for k, n in ch["wav"].items():   # a file named after its own slot (#WAVC4 C4.wav) carries no note name
        if os.path.splitext(os.path.basename(n.replace("\\", "/")))[0].lower() == k.lower():
            dec[k].update(pitch=None, pcs=None)
    ln_open, events = {}, []
    for meas, c, frac, v in sorted(ch["objects"], key=lambda o: (o[0], o[2])):
        kind = channel_kind(c)
        if kind not in ("bgm", "play", "ln", "invisible"):
            continue
        if kind == "play" and v == ch["lnobj"]:
            continue
        if kind == "ln":             # long notes: start and end markers alternate per channel
            if ln_open.get(c):
                ln_open[c] = False
                continue
            ln_open[c] = True
        if v not in ch["wav"]:
            continue
        beat = starts[meas] + frac * 4.0 * ch["measure_len"].get(meas, 1.0)
        events.append(dict(beat=beat, sec=to_sec(beat), file=ch["wav"][v], path=resolve_audio(folder, ch["wav"][v]),
                           **dec[v]))
    events.sort(key=lambda e: e["beat"])
    bars = [dict(sec=round(to_sec(starts[m]), 4), beats=4.0 * ch["measure_len"].get(m, 1.0), bpm=bpm_at(starts[m]))
            for m in range(0, last + 2)]
    return ch, events, bars, bpm_at


def render(events, out):
    """The mix: each keysound at its time, cut (with a 5 ms fade) where the same keysound starts again."""
    placed, end = [], 0.0
    for e in events:
        a = load(e["path"]) if e["path"] else None
        if a is not None:
            placed.append([e["sec"], e["file"], a, None])
            end = max(end, e["sec"] + len(a) / SR)
    placed.sort(key=lambda x: x[0])
    nxt = {}
    for p in reversed(placed):
        p[3] = nxt.get(p[1])
        nxt[p[1]] = p[0]
    mix = np.zeros((int(end * SR) + SR, 2), np.float32)
    fade = int(0.005 * SR)
    for t, fn, a, cut in placed:
        i0 = int(round(t * SR))
        n = len(a) if cut is None else min(len(a), int(round(cut * SR)) - i0 + fade)
        if n <= 0:
            continue
        seg = a[:n].copy()
        if cut is not None and n < len(a) and n > fade:
            seg[-fade:] *= np.linspace(1, 0, fade, dtype=np.float32)[:, None]
        mix[i0:i0 + n] += seg
    mix *= 10 ** (-1 / 20) / (float(np.abs(mix).max()) or 1.0)
    sf.write(os.path.join(out, "mix.flac"), mix, SR)
    return end


def classify_by_names(events, bpm_at, octaves):
    fixes = dict(octaves or {})
    feats = {}
    notes, drums, backing, unnamed = [], [], [], []
    for e in events:
        t = e["sec"]
        a = load(e["path"]) if e["path"] else None
        audio_sec = len(a) / SR if a is not None else 0.0
        if DRUM_RE.search(e["track"]):
            drums.append((t, drum_role_by_name(e["track"], e["pitch"])))
            continue
        if a is not None and e["path"] not in feats:
            feats[e["path"]] = sound_features(a)
        sec, cent, flat = feats.get(e["path"], (0.25, 0, 0))
        if e["length_beats"]:
            dur = e["length_beats"] * 60.0 / bpm_at(e["beat"])
        else:
            dur = sec or audio_sec or 0.25
        if e["pitch"] is not None:
            notes.append((t, t + min(dur, 8.0), int(e["pitch"] + fixes.get(e["track"], 0)), e["track"], "named"))
        elif e["track"] in ("bgm", "backing", "bg") or audio_sec >= BACKING_SEC:
            backing.append((t, t + audio_sec, e["file"]))
        elif e["pcs"]:
            for pc in dict.fromkeys(e["pcs"]):
                notes.append((t, t + min(dur, 8.0), 60 + pc, e["track"], "unsure"))
        elif a is not None and (flat > 0.73 or cent > 4073 or (cent <= 176 and sec < 0.3)) and (sec < 0.9 or cent > 4500):
            # short and noise-like: a drum, by its brightness and length
            drums.append((t, drum_role_by_sound(dict(cent=cent, sound_sec=sec))))
        elif a is not None:
            unnamed.append((t, e["track"]))
    return notes, drums, backing, unnamed, {k: v for k, v in fixes.items() if v}


def main(folder, out, chart=None, roles=None, octaves=None, notes_json=None):
    chart = chart or best_chart(folder)
    if not chart:
        raise SystemExit("no chart (%s) in %s" % (" ".join(CHART_EXT), folder))
    ch, events, bars, bpm_at = events_of(chart)
    os.makedirs(out, exist_ok=True)
    if notes_json:
        with open(notes_json, encoding="utf-8") as fh:
            nd = json.load(fh)
        if nd.get("chart") and os.path.basename(nd["chart"]) != os.path.basename(chart):
            print("warning: notes.json is of %s, the chart here is %s (pass --chart to match)" % (
                nd["chart"], os.path.basename(chart)), file=sys.stderr)
        events, notes, drums, backing, unnamed, fixes = classify_detected(nd, os.path.dirname(os.path.abspath(chart)),
                                                                         bpm_at, octaves)
        how = "pitches from names and the converter's detection"
    else:
        notes, drums, backing, unnamed, fixes = classify_by_names(events, bpm_at, octaves)
        how = "pitches from names, octaves as named" + (" except %s" % octaves if octaves else "")
    end = render(events, out)
    h = ch["header"]
    doc = dict(id=os.path.basename(os.path.normpath(out)), chart=os.path.relpath(chart, folder), how=how,
               title=h.get("TITLE"), artist=h.get("ARTIST"), octave_fixes=fixes, roles=roles or {}, bars=bars,
               notes=sorted(notes), drums=sorted(drums), backing=sorted(backing), unnamed=sorted(unnamed))
    with open(os.path.join(out, "truth.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False)
    print("%.0f s, %d notes (%d named), %d drum hits, %d backing files, %d unnamed sounds, octave fixes %s -> %s" % (
        end, len(notes), sum(1 for n in notes if n[4] == "named"), len(drums), len(backing), len(unnamed), fixes, out))
    return doc


def list_tracks(folder, chart=None):
    chart = chart or best_chart(folder)
    ch, events, bars, _ = events_of(chart)
    by = collections.defaultdict(list)
    for e in events:
        by[e["track"]].append(e)
    print("chart:", os.path.relpath(chart, folder))
    print("%-28s %6s %8s  %s" % ("track", "events", "pitched", "register (named pitches, min / median / max)"))
    for tr, es in sorted(by.items(), key=lambda kv: -len(kv[1])):
        ps = sorted(e["pitch"] for e in es if e["pitch"] is not None)
        drum = " drum" if DRUM_RE.search(tr) else ""
        reg = "%d / %d / %d" % (ps[0], ps[len(ps) // 2], ps[-1]) if ps else ""
        print("%-28s %6d %8d  %s%s" % (tr[:28], len(es), len(ps), reg, drum))


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("package", help="the unpacked BMS package folder")
    ap.add_argument("out", nargs="?", help="folder for mix.flac and truth.json")
    ap.add_argument("--chart", help="this chart file instead of the one chosen")
    ap.add_argument("--tracks", action="store_true", help="list the tracks and stop")
    ap.add_argument("--notes", metavar="notes.json",
                    help="the chart's notes.json from scores/bms/bms_convert.py: use its audio pitch detection "
                         "(octave checks, unnamed and pitch-class-only keysounds), as the measured truth did")
    ap.add_argument("--octave", action="append", default=[], metavar="TRACK=SHIFT",
                    help="move a track's named pitches by SHIFT semitones (repeatable)")
    for r in ("tune", "tune-broad", "bass", "skip"):
        ap.add_argument("--" + r, metavar="RX")
    a = ap.parse_args()
    if a.tracks:
        list_tracks(a.package, a.chart)
    elif not a.out:
        ap.error("give an out dir (or --tracks)")
    else:
        roles = {k: getattr(a, k.replace("-", "_")) for k in ("tune", "tune-broad", "bass", "skip")
                 if getattr(a, k.replace("-", "_"))}
        octs = {t: int(v) for t, v in (x.rsplit("=", 1) for x in a.octave)}
        main(a.package, a.out, a.chart, {k.replace("-", "_"): v for k, v in roles.items()}, octs, a.notes)
