"""BMS parsing and keysound-name decoding, shared by inspect_bms.py and bms_to_notes.py."""
import os, re, sys, collections

AUDIO_EXT = (".ogg", ".wav", ".flac", ".mp3")
PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def read_text(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp932"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("cp932", errors="replace")


def b36(s):
    return int(s, 36)


def parse_chart(path):
    """Returns dict: header, wav{xx:name}, bpmx{xx:float}, stopx{xx:float}, measure_len{m:float},
    objects[(measure, channel, frac, value_str)], lnobj."""
    text = read_text(path)
    header, wav, bpmx, stopx = {}, {}, {}, {}
    mlen = {}
    objs = []
    lnobj = None
    stack = []  # active flags for nested #IF
    active = True
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("#"):
            continue
        up = line.upper()
        if up.startswith("#RANDOM") or up.startswith("#SETRANDOM"):
            continue
        if up.startswith("#IF"):
            m = re.match(r"#IF\s+(\d+)", up)
            stack.append(active)
            active = active and (m is not None and m.group(1) == "1")
            continue
        if up.startswith("#ELSEIF") or up.startswith("#ELSE"):
            if stack:
                active = False
            continue
        if up.startswith("#ENDIF"):
            if stack:
                active = stack.pop()
            continue
        if up.startswith("#ENDRANDOM"):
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
            if n == 0:
                continue
            for i in range(n):
                v = data[2 * i:2 * i + 2]
                if v != "00":
                    objs.append((meas, ch, i / n, v.upper()))
            continue
        m = re.match(r"#WAV([0-9A-Za-z]{2})\s+(.*)$", line, re.I)
        if m:
            wav[m.group(1).upper()] = m.group(2).strip()
            continue
        m = re.match(r"#BPM([0-9A-Za-z]{2})\s+([\d.]+)", line, re.I)
        if m:
            bpmx[m.group(1).upper()] = float(m.group(2))
            continue
        m = re.match(r"#STOP([0-9A-Za-z]{2})\s+([\d.]+)", line, re.I)
        if m:
            stopx[m.group(1).upper()] = float(m.group(2))
            continue
        m = re.match(r"#LNOBJ\s+([0-9A-Za-z]{2})", line, re.I)
        if m:
            lnobj = m.group(1).upper()
            continue
        m = re.match(r"#(\w+)[ \t]+(.*)$", line)
        if m:
            header.setdefault(m.group(1).upper(), m.group(2).strip())
    return dict(header=header, wav=wav, bpmx=bpmx, stopx=stopx, measure_len=mlen, objects=objs, lnobj=lnobj)


def classify_channel(ch):
    """bgm / play / ln / invisible / bpm / bpmx / stop / other"""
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


def build_timing(ch):
    """Returns (measure_start_beat(m), tempo_events, stop_events, last_measure). Beats are quarter notes."""
    mlen = ch["measure_len"]
    last = max([o[0] for o in ch["objects"]] + [0])
    starts = {}
    b = 0.0
    for m in range(0, last + 2):
        starts[m] = b
        b += 4.0 * mlen.get(m, 1.0)
    base = float(ch["header"].get("BPM", "120").split()[0]) if re.match(r"[\d.]+", ch["header"].get("BPM", "120")) else 120.0
    tempos = [(0.0, base)]
    stops = []
    for meas, c, frac, v in ch["objects"]:
        k = classify_channel(c)
        beat = starts[meas] + frac * 4.0 * mlen.get(meas, 1.0)
        if k == "bpm":
            tempos.append((beat, float(int(v, 16))))
        elif k == "bpmx" and v in ch["bpmx"]:
            tempos.append((beat, ch["bpmx"][v]))
        elif k == "stop" and v in ch["stopx"]:
            stops.append((beat, ch["stopx"][v] / 48.0))
    tempos.sort(key=lambda x: x[0])
    stops.sort(key=lambda x: x[0])
    return starts, tempos, stops, last


def make_beat_to_sec(tempos, stops):
    pts = sorted(set([t[0] for t in tempos] + [s[0] for s in stops]))
    seg = []  # (beat, sec_at_start_of_beat_before_stop, bpm)
    sec = 0.0
    prev = 0.0
    bpm = tempos[0][1]
    ti = 0
    stopmap = collections.defaultdict(float)
    for b, d in stops:
        stopmap[b] += d
    tmap = {}
    for b, v in tempos:
        tmap[b] = v
    marks = []  # (beat, sec_before_stop, sec_after_stop, bpm_after)
    for b in pts:
        if b > prev:
            sec += (b - prev) * 60.0 / bpm
        sec_before = sec
        if b in tmap and tmap[b] > 0:
            bpm = tmap[b]
        sec += stopmap.get(b, 0.0) * 60.0 / bpm
        marks.append((b, sec_before, sec, bpm))
        prev = b
    import bisect
    keys = [m[0] for m in marks]

    def f(beat, after_stop=True):
        i = bisect.bisect_right(keys, beat) - 1
        if i < 0:
            return beat * 60.0 / tempos[0][1]
        b, sb, sa, bp = marks[i]
        return (sa if True else sb) + (beat - b) * 60.0 / bp
    return f


def resolve_audio(folder, name):
    """Find the audio file for a #WAV name (extension fallbacks, case-insensitive, Windows backslashes)."""
    name = name.replace("\\", "/")
    stem, ext = os.path.splitext(name)
    d = os.path.join(folder, os.path.dirname(name))
    base = os.path.basename(stem).lower()
    if not os.path.isdir(d):
        return None
    cache = _dir_cache.get(d)
    if cache is None:
        cache = {}
        for fn in os.listdir(d):
            s, e = os.path.splitext(fn)
            cache.setdefault(s.lower(), {})[e.lower()] = fn
        _dir_cache[d] = cache
    ents = cache.get(base)
    if not ents:
        return None
    for e in [ext.lower()] + list(AUDIO_EXT):
        if e in ents:
            return os.path.join(d, ents[e])
    return None


_dir_cache = {}


def audio_duration(path):
    if path is None:
        return None
    try:
        import soundfile as sf
        i = sf.info(path)
        return i.frames / float(i.samplerate)
    except Exception:
        pass
    import subprocess
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                             capture_output=True, text=True, timeout=30).stdout.strip()
        return float(out)
    except Exception:
        return None


# ---- keysound name decoding -------------------------------------------------

MID2BMS = re.compile(r"v(\d+)l(\d+)(?:[-_](\d+))?o(\d)([a-g])(p?)(?![a-z])", re.I)
PLAIN = re.compile(r"(?:^|[_\- ])([A-G])([#b]?)(-?\d)(?![0-9a-z])")
TRACK_CODE = re.compile(r"^([A-Za-z])-(\d+)-")  # one package's codes: <section letter>-<part>-<octave><note>[#][L] or -<n>; not note names
PCSET = re.compile(r"_\d{3,}_([a-gp]+)$", re.I)


def decode_name(fn):
    """fn: file name as in #WAV. Returns dict(scheme, pitch, pcs, length_beats, velocity, group)."""
    stem = os.path.splitext(os.path.basename(fn.replace("\\", "/")))[0]
    low = stem.lower()
    r = dict(scheme=None, pitch=None, pcs=None, length_beats=None, velocity=None, group=group_of(stem))
    m = MID2BMS.search(low)
    if m:
        vel, den, num, octv, nn, sh = m.groups()
        r.update(scheme="mid2bms", pitch=12 * int(octv) + PC[nn] + (1 if sh else 0),
                 velocity=int(vel), length_beats=4.0 * int(num or 1) / int(den))
        return r
    m = TRACK_CODE.match(stem)
    if m:  # track codes: the digits and letters are not a plain note+octave; the pitch is left to audio detection
        r.update(scheme="track_code", group="part_%s-%s" % (m.group(1).lower(), m.group(2)))
        return r
    m = PLAIN.search(stem)
    if m:
        nn, acc, octv = m.groups()
        p = 12 * (int(octv) + 1) + PC[nn.lower()] + (1 if acc == "#" else -1 if acc == "b" else 0)
        r.update(scheme="plain_name_octave", pitch=p)
        return r
    m = PCSET.search(low)
    if m:
        tail = m.group(1)
        pcs = []
        for ch in tail:
            if ch == "p" and pcs:
                pcs[-1] = (pcs[-1] + 1) % 12
            elif ch in PC:
                pcs.append(PC[ch])
        if pcs:
            r.update(scheme="pitch_class_letters", pcs=pcs)
    return r


def group_of(stem):
    s = re.sub(r"^[brp]_", "", stem, flags=re.I)
    toks = re.split(r"_", s)
    out = []
    for t in toks:
        if re.match(r"^\d+([-\s(].*)?$", t) or re.match(r"^v\d+l\d+", t, re.I):
            break
        out.append(t)
    g = "_".join(out).strip().lower()
    g = re.sub(r"[\s_\-,.]*(?:marker\s*)?#?\s*\d+(?:[-.,]\d+)*[\s,.]*$", "", g).strip(" -_,.")
    if not g and toks and re.match(r"^\d+", toks[0]):
        return "bank" + toks[0].lower()  # numbered banks (10_023 is slice 23 of bank 10)
    return g if g else "(numbered)"


DRUM_RE = re.compile(r"(?<![a-z])(kick|snare|hi_?hat|hat|drum|perc|bd|sd|hh|cym|crash|clap|tom|break|amen|fill|rim|ride|bass_?drum)s?(?![a-z])|cymbal|hihat|percuss", re.I)


def note_name(p):
    return NOTE_NAMES[p % 12] + str(p // 12 - 1)
