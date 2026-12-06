"""The listening room's data, shared by server.py and room.py.

data/versions/<piece>/<version>/  a snapshot of a piece: meta.json (label, when, source), notes.json (the notes and
                                  the grid, as the app draws them), audio.opus (the render, sample-aligned)
data/marks/<piece>/<id>.json      one mark each, so the app and the CLI never write the same file
data/pictures/                    what `room.py read` draws for a drawing mark (made again on each read)

ROOM_DATA moves the data folder. Positions are in sixteenths from the start of the piece (pos16); seconds are
pos16 * 60 / bpm / 4, one tempo throughout. Heights are in "rows": a MIDI pitch inside the pitched area, and below it
one row band per drum or effect lane (notes.json "rows" has where). Bars shown to people count from 1; the code's
count from 0. Marks made in the app are by LISTENER; any other author is a composer (or anyone) writing with the CLI.
"""
import json
import os
import re
import secrets
import time
from datetime import datetime
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.abspath(os.environ.get("ROOM_DATA") or os.path.join(HERE, "data"))
VERSIONS = os.path.join(DATA, "versions")
MARKS = os.path.join(DATA, "marks")
PICTURES = os.path.join(DATA, "pictures")
LISTENER = "listener"

PIECE_RE = re.compile(r"^[a-z0-9_-]{1,40}$")
VERSION_RE = re.compile(r"^v[0-9]{1,4}$")
ID_RE = re.compile(r"^[a-z0-9]{6,16}$")
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_json(path, data, indent=1):
    """Whole or not at all: a temp file beside it, renamed over."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{secrets.token_hex(3)}.tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=indent)
        f.write("\n")
    # Windows refuses a rename onto a file someone is reading this instant (the other writer, the CLI, a scanner)
    for attempt in range(40):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 39:
                os.remove(tmp)
                raise
            time.sleep(0.025)


def now_iso():
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- versions

def pieces():
    if not os.path.isdir(VERSIONS):
        return []
    return sorted(p for p in os.listdir(VERSIONS) if PIECE_RE.match(p) and versions(p))


def versions(piece):
    """Oldest first: [{version, label, made, title, source}]."""
    d = os.path.join(VERSIONS, piece)
    if not PIECE_RE.match(piece) or not os.path.isdir(d):
        return []
    out = []
    for v in os.listdir(d):
        meta = os.path.join(d, v, "meta.json")
        if VERSION_RE.match(v) and os.path.exists(meta):
            out.append(read_json(meta))
    return sorted(out, key=lambda m: int(m["version"][1:]))


def version_dir(piece, version):
    if not (PIECE_RE.match(piece or "") and VERSION_RE.match(version or "")):
        raise KeyError("no such version")
    d = os.path.join(VERSIONS, piece, version)
    if not os.path.isdir(d):
        raise KeyError("no such version")
    return d


def load_notes(piece, version):
    return read_json(os.path.join(version_dir(piece, version), "notes.json"))


def latest(piece):
    vs = versions(piece)
    return vs[-1]["version"] if vs else None


# ---------------------------------------------------------------- marks

def new_id():
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def mark_path(piece, mid):
    if not (PIECE_RE.match(piece or "") and ID_RE.match(mid or "")):
        raise KeyError("no such mark")
    return os.path.join(MARKS, piece, mid + ".json")


def marks(piece, version=None):
    d = os.path.join(MARKS, piece)
    if not PIECE_RE.match(piece) or not os.path.isdir(d):
        return []
    out = []
    for f in os.listdir(d):
        if f.endswith(".json"):
            try:
                m = read_json(os.path.join(d, f))
            except (OSError, ValueError):
                continue    # half-written by someone else this instant: it will be there next read
            if version is None or m.get("version") == version:
                out.append(m)
    return sorted(out, key=lambda m: m.get("made", ""))


def get_mark(piece, mid):
    p = mark_path(piece, mid)
    if not os.path.exists(p):
        raise KeyError("no such mark")
    return read_json(p)


def save_mark(m):
    write_json(mark_path(m["piece"], m["id"]), m)
    return m


def delete_mark(piece, mid):
    p = mark_path(piece, mid)
    if os.path.exists(p):
        os.remove(p)


KINDS = ("moment", "span", "ink", "link", "piece")


def clean_place(p):
    """A place from outside (the app or the CLI), checked and reduced to the fields that mean something."""
    if not isinstance(p, dict):
        raise ValueError("a place must be an object")
    num = lambda x: float(x) if isinstance(x, (int, float)) and abs(x) < 1e6 else _bad("not a number")
    t = p.get("type")
    if t == "moment":
        out = {"type": "moment", "at": round(num(p["at"]), 3)}
        if p.get("u") is not None:
            out["u"] = round(num(p["u"]), 2)
        if p.get("live"):
            out["live"] = True
        return out
    if t == "span":
        a, b = sorted((num(p["start"]), num(p["end"])))
        if b - a < 0.01:
            raise ValueError("an empty span")
        return {"type": "span", "start": round(a, 3), "end": round(b, 3)}
    if t == "ink":
        strokes = p.get("strokes")
        if not isinstance(strokes, list) or not strokes or len(strokes) > 60:
            raise ValueError("ink needs 1-60 strokes")
        total = 0
        clean = []
        for s in strokes:
            if not isinstance(s, list) or not s:
                raise ValueError("an empty stroke")
            total += len(s)
            clean.append([[round(num(x), 3), round(num(y), 2)] for x, y in s])
        if total > 8000:
            raise ValueError("too much ink in one mark")
        out = {"type": "ink", "strokes": clean}
        v = p.get("view")
        if isinstance(v, dict):
            out["view"] = {"x": round(num(v["x"]), 3), "y": round(num(v["y"]), 3)}
        return out
    raise ValueError("unknown place type")


def _bad(msg):
    raise ValueError(msg)


def make_mark(piece, version, by, kind, text="", place=None, ends=None, tracks=None):
    if kind not in KINDS:
        raise ValueError("unknown kind")
    version_dir(piece, version)
    m = {"id": new_id(), "piece": piece, "version": version, "by": by, "kind": kind,
         "made": now_iso(), "text": str(text or "")[:20000]}
    while os.path.exists(mark_path(piece, m["id"])):
        m["id"] = new_id()
    apply_shape(m, kind, place, ends)
    if tracks:
        m["tracks"] = [str(t)[:40] for t in tracks][:30]
    return m


def apply_shape(m, kind, place=None, ends=None):
    m["kind"] = kind
    m.pop("place", None)
    m.pop("ends", None)
    if kind == "link":
        if not isinstance(ends, list) or len(ends) != 2:
            raise ValueError("a link needs two ends")
        m["ends"] = [clean_place(e) for e in ends]
    elif kind == "piece":
        pass
    else:
        m["place"] = clean_place(place)
        if m["place"]["type"] != kind:
            raise ValueError("kind and place disagree")


# ---------------------------------------------------------------- where things fall

def note_name(midi):
    midi = int(round(midi))
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


def frac_text(f):
    """A fraction of a beat as people write it: 1/2, 2/3, 0.37."""
    fr = Fraction(f).limit_denominator(12)
    if abs(float(fr) - f) < 0.004:
        return f"{fr.numerator}/{fr.denominator}"
    return f"{f:.2f}".lstrip("0")


class Score:
    """A version's grid: bars, beats, sections, seconds."""

    def __init__(self, notes):
        self.n = notes
        self.bpm = notes["bpm"]
        self.bars = notes["bars"]                 # [[start16, len16], ...]
        self.sections = notes["sections"]         # [[start16, name], ...]
        self.beat16 = notes["grid"].get("beat16") or 16 / notes["grid"]["beats"]

    def sec(self, pos):
        return pos * 60 / self.bpm / 4

    def bar_index(self, pos):
        lo, hi = 0, len(self.bars) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if self.bars[mid][0] <= pos + 1e-6:
                lo = mid
            else:
                hi = mid - 1
        return lo

    def where(self, pos, rough=False):
        """33:2+1/2: bar 33 (counting from 1), beat 2, half a beat after it. rough: to the nearest subdivision
        (a quarter of a beat, or a third in 12/8), for the edges of something drawn by hand."""
        sub = self.n["grid"].get("sub", 4)
        if rough:
            step = self.beat16 / sub
            pos = round(pos / step) * step
        i = self.bar_index(pos)
        into = max(0.0, pos - self.bars[i][0])
        beat = int(into // self.beat16 + 1e-6)
        rest = (into - beat * self.beat16) / self.beat16
        if rest > 0.996:
            beat, rest = beat + 1, 0.0
        if beat * self.beat16 >= self.bars[i][1] - 1e-6 and i + 1 < len(self.bars):
            i, beat = i + 1, 0
        s = f"{i + 1}:{beat + 1}"
        if rest > 0.004:
            s += "+" + frac_text(rest)
        return s

    def section(self, pos):
        name = self.sections[0][1] if self.sections else ""
        for start, nm in self.sections:
            if start <= pos + 1e-6:
                name = nm
        return name

    def sections_over(self, a, b):
        names = [self.section(a)]
        for start, nm in self.sections:
            if a < start < b and nm != names[-1]:
                names.append(nm)
        return names

    def on_beat(self, pos):
        i = self.bar_index(pos)
        k = (pos - self.bars[i][0]) / self.beat16
        return abs(k - round(k)) < 1e-3

    def span_text(self, a, b):
        """As the CLI takes them, the last bar or beat included: bars 33-36, beats 33:3 to 35:2;
        an end off the beat grid is given as where it stops: 33:3+1/3 up to 35:2+1/2."""
        ia, ib = self.bar_index(a), self.bar_index(b - 1e-3)
        on_a = abs(self.bars[ia][0] - a) < 1e-3
        end_b = self.bars[ib][0] + self.bars[ib][1]
        if on_a and abs(end_b - b) < 1e-3:
            return f"bar {ia + 1}" if ia == ib else f"bars {ia + 1}-{ib + 1}"
        if self.on_beat(a) and self.on_beat(b):
            return f"beats {self.where(a)} to {self.where(b - self.beat16)}"
        return f"{self.where(a)} up to {self.where(b)}"


def time_text(sec):
    m, s = divmod(sec, 60)
    return f"{int(m)}:{s:04.1f}"


def stamp(iso):
    try:
        return datetime.fromisoformat(iso).strftime("%d %b %H:%M").lstrip("0")
    except (TypeError, ValueError):
        return iso or ""

