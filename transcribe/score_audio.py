"""score_audio.py: route.py's route.json as a text score (score.txt) and a MIDI file (song.mid).

  python score_audio.py <work dir> <out dir> [--title T] [--slug S] [--genre G] [--source WHERE] [--meta meta.json]

The text format is the one scores/FORMAT.md describes, with what audio adds and lacks said in the header: a chords
row (one symbol where the harmony changes), '?' on notes no second transcriber heard, '(sounds like bar N)' on bars
whose audio matches an earlier bar, an accomp row (where the accompaniment strikes, no pitches), the sections and
key SheetSage2 names, YourMT3+'s rough guess at who plays, and a line saying how far each part was measured to hold.
meta.json may hold title, slug, genre, source, trust (a replacement for the trust line) and about (one more line).
Written by Claude Opus 5.5 (2026-11-20) for Studio Quire.
"""
import os
import sys
import json
import collections
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import route as R

NAMES = ["c", "c#", "d", "d#", "e", "f", "f#", "g", "g#", "a", "a#", "b"]
TRUST = ("# how far to trust each part: measured on recordings whose notes are known (transcribe/README.md); roughly, "
         "grid and tune rhythm good, a sung tune's pitches near exact, a played tune's pitch classes about 3 in 4 with "
         "its octave unreliable, bass right per beat about 4 in 5, chord roots 64-95%, snare weak")


def pname(m):
    return NAMES[m % 12] + str(m // 12 - 1)


def fmt(x):
    if abs(x - round(x)) < 0.06:
        return str(int(round(x)))
    return ("%.2f" % x).rstrip("0").rstrip(".")


def snap(p):
    """A position in sixteenths onto the grid a reader expects: whole sixteenths unless the time sits clearly on a
    triplet or a thirty-second."""
    k = round(p)
    if abs(p - k) <= 0.3:
        return float(k)
    cands = [np.floor(p) + f for f in (0, 1 / 3, 0.5, 2 / 3, 1)]
    return float(min(cands, key=lambda c: abs(c - p)))


def place(grid, t):
    b, pos = R.time_to_pos(grid, t)
    pos = snap(pos)
    L = 4 * grid["meter"]
    if pos >= L - 1e-6:
        b, pos = b + 1, pos - L
    return b, pos


def load_route(work):
    with open(os.path.join(work, "route.json"), encoding="utf-8") as fh:
        route = json.load(fh)
    g = route["grid"]
    return route, dict(beats=g["beats"], bars=g["bars_beat_index"], meter=g["meter"], bpm=g["bpm"])


def first_bar(route, grid):
    """The grid index of the first bar with anything in it (the score's bar 1)."""
    bs = []
    for on, *_ in route["melody"] + route["bass"]:
        bs.append(place(grid, on)[0])
    bs += [place(grid, on)[0] for on, off, c in route["chords"] if c != "N"]
    for t, r in route["drums"]:
        b, pos = R.time_to_pos(grid, t)
        bs.append(b + 1 if round(pos) >= 4 * grid["meter"] else b)
    bs = [b for b in bs if b >= 0]
    return min(bs) if bs else 0


def main(work, out, meta):
    route, grid = load_route(work)
    L = 4 * grid["meter"]
    lines = collections.defaultdict(lambda: collections.defaultdict(list))   # track -> bar -> [(pos, text)]
    counts = collections.Counter()
    unsure = collections.Counter()
    voice = [n[:4] for n in route["melody"] if len(n) > 4 and n[4] == 0]
    lead = [n[:4] for n in route["melody"] if len(n) <= 4 or n[4] != 0]
    for track, notes in (("voice", voice), ("lead", lead), ("bass", route["bass"])):
        for on, off, p, conf in notes:
            b, pos = place(grid, on)
            if b < 0:
                continue
            b2, pos2 = R.time_to_pos(grid, off)
            length = max(0.25, snap((b2 - b) * L + pos2 - pos)) if b2 >= b else 1
            length = min(length, 32)
            q = "?" if conf < 0.5 else ""
            lines[track][b].append((pos, "%s %s%s/%s" % (fmt(pos), pname(int(p)), q, fmt(length))))
            counts[track] += 1
            unsure[track] += bool(q)
    for on, off, name in route["chords"]:
        if name == "N":
            continue
        b, pos = place(grid, on)
        if b < 0:
            continue
        lines["chords"][b].append((pos, "%s %s" % (fmt(pos), name)))
        counts["chords"] += 1
    drums = collections.defaultdict(list)
    for t, r in route["drums"]:
        b, pos = R.time_to_pos(grid, t)
        pos = float(round(pos))             # drums on the sixteenth grid: their onsets carry no finer evidence
        if pos >= L:
            b, pos = b + 1, pos - L
        if b >= 0 and (pos, r) not in drums[b]:
            drums[b].append((pos, r))
    drum_lines = {}
    for b, hl in drums.items():
        rows = collections.OrderedDict((r, ["."] * L) for r in "khrcp")
        for pos, r in hl:
            i = min(int(round(pos)), L - 1)
            if r in "kst":
                cur = rows["k"][i]
                rows["k"][i] = r if cur == "." else ("*" if cur != r else cur)
            else:
                rows[r if r in "hrc" else "p"][i] = "x"
        parts = []
        if any(c != "." for c in rows["k"]):
            parts.append("".join(rows["k"]))
        for r in "hrcp":
            if any(c != "." for c in rows[r]):
                parts.append("%s: %s" % (r, "".join(rows[r])))
        drum_lines[b] = " | ".join(parts)
    acc_lines = {}
    acc = collections.defaultdict(set)
    for t in route.get("accomp", []):
        b, pos = place(grid, t)
        if b >= 0:
            acc[b].add(min(int(round(pos)), L - 1))
    for b, cells in acc.items():
        acc_lines[b] = "".join("x" if i in cells else "." for i in range(L))
    # the form: each bar's earliest look-alike by sound
    like = {}
    for i, j, s in sorted(route.get("repeat_sims", []), key=lambda x: (x[1], x[0])):
        like.setdefault(j, i)
    # sections and who plays, as notes at the bar where they start
    notes_at = collections.defaultdict(list)
    for a, b_, name in route.get("sections", []):
        if name in ("silence",):
            continue
        bb, _ = place(grid, a + 0.05)
        if "section: " + name not in notes_at[max(bb, 0)]:
            notes_at[max(bb, 0)].append("section: " + name)
    for b0, ins in route.get("instruments", []):
        if ins:
            notes_at[b0].append("plays (rough): " + ", ".join(ins[:5]))
    used = sorted(set(b for tr in lines.values() for b in tr) | set(drum_lines))
    first, last = (used[0], used[-1]) if used else (0, 0)
    keys = collections.Counter()
    for a, b_, k in route.get("key") or []:
        keys[k] += b_ - a
    head = []
    head.append("# %s | %s | %s | %s BPM | %d/4 | bars %d-%d | source: audio (%s), transcribed by machine" % (
        meta.get("title", "untitled"), meta.get("slug", "untitled"), meta.get("genre", "unknown").upper(),
        fmt(grid["bpm"]), grid["meter"], 1, last - first + 1, meta.get("source", "")))
    head.append("# bar numbers count from 1 at the first bar with notes; positions in sixteenths from the bar's start, "
                "notes as pitch/length in sixteenths, pitch c4=middle C; '?' = a note only one of the transcribers heard "
                "(low confidence); =N same as bar N of this track; chords: a symbol where the harmony changes; "
                "accomp: x where the accompaniment (all but voice, bass and drums) strikes, no pitches; "
                "(sounds like bar N): the whole bar's audio matches bar N's")
    tl = []
    for tr in ("voice", "lead", "bass"):
        if counts[tr]:
            tl.append("%s(%d, %d%% ?)" % (tr, counts[tr], 100 * unsure[tr] / counts[tr]))
    head.append("# tracks: %s chords(%d changes) | drums: %d hits (k=kick s=snare t=tom h=hat r=ride c=crash p=perc); "
                "voice = the sung tune, lead = the tune where an instrument carries it (SheetSage2 tells them apart)"
                % (" ".join(tl), counts["chords"], sum(len(v) for v in drums.values())))
    head.append("# made by transcribe/route.py: beats, bars, tune, chords, key and sections from SheetSage2 (m-a-p "
                "2026); bass from Basic Pitch on Demucs's bass stem; drums by frequency band on Demucs's drum stem; "
                "accompaniment onsets from Demucs's other stem; who plays from YourMT3+; '?' where no second "
                "transcriber (YourMT3+, Basic Pitch on the stems) heard the note; not transcribed: the inner parts' "
                "pitches, voicings, counter-lines, lyrics")
    head.append(meta.get("trust") or TRUST)
    if route.get("grid_note"):
        head.append("# grid: " + route["grid_note"])
    if keys:
        head.append("# key (SheetSage2): " + ", ".join(k.replace(":", " ") for k, _ in keys.most_common(2)))
    if meta.get("about"):
        head.append("# " + meta["about"])
    body = []
    seen = collections.defaultdict(dict)
    for b in range(first, last + 1):
        num = b - first + 1
        note = list(notes_at.get(b, []))
        if b in like and like[b] >= first:
            note.append("sounds like bar %d" % (like[b] - first + 1))
        rows = []
        for tr in ("chords", "voice", "lead", "bass"):
            toks = lines[tr].get(b)
            if not toks:
                continue
            s = " ".join(t for _, t in sorted(toks))
            prv = seen[tr].get(s)
            seen[tr][s] = num
            rows.append("%s: %s" % (tr, "=%d" % prv if prv else s))
        for tr, src in (("accomp", acc_lines), ("drums", drum_lines)):
            s = src.get(b)
            if s is None:
                continue
            prv = seen[tr].get(s)
            seen[tr][s] = num
            rows.append("%s: %s" % (tr, "=%d" % prv if prv else s))
        if not rows and not note:
            continue
        body.append("[%d]%s" % (num, "  (" + "; ".join(note) + ")" if note else ""))
        body.extend(rows)
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "score.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(head + body) + "\n")
    write_midi(route, grid, first, os.path.join(out, "song.mid"))
    return dict(bars=last - first + 1, first_bar_index=first, **counts)


def write_midi(route, grid, first, path):
    """The transcription as MIDI on the found grid (one beat = one quarter), for listening back and for tools that
    read MIDI: voice, lead, bass, chords as block chords, drums."""
    import pretty_midi
    import measure as M
    pm = pretty_midi.PrettyMIDI(initial_tempo=grid["bpm"], resolution=480)
    pm.time_signature_changes.append(pretty_midi.TimeSignature(grid["meter"], 4, 0))
    spb = 60.0 / grid["bpm"]

    def t(x):
        b, pos = R.time_to_pos(grid, x)
        return max(0.0, ((b - first) * grid["meter"] + pos / 4.0) * spb)

    voice = [n[:4] for n in route["melody"] if len(n) > 4 and n[4] == 0]
    lead = [n[:4] for n in route["melody"] if len(n) <= 4 or n[4] != 0]
    for name, notes, prog in (("voice", voice, 54), ("lead", lead, 73), ("bass", route["bass"], 33)):
        if not notes:
            continue
        ins = pretty_midi.Instrument(program=prog, name=name)
        for on, off, p, c in notes:
            a = t(on)
            ins.notes.append(pretty_midi.Note(100 if c >= 0.5 else 60, int(p), a, max(a + 0.05, t(off))))
        pm.instruments.append(ins)
    ch = pretty_midi.Instrument(program=0, name="chords")
    for on, off, name in route["chords"]:
        c = M.parse_chord(name.split("/")[0]) if name != "N" else None
        if c is None:
            continue
        a, b = t(on), t(off)
        for iv in M.QUALS[c[1]]:
            ch.notes.append(pretty_midi.Note(70, 48 + (c[0] + iv) % 12 + 12, a, max(a + 0.05, b)))
    pm.instruments.append(ch)
    dr = pretty_midi.Instrument(program=0, is_drum=True, name="drums")
    gm = dict(k=36, s=38, h=42, c=49, r=51, t=45, p=39)
    for x, r in route["drums"]:
        a = t(x)
        dr.notes.append(pretty_midi.Note(90, gm.get(r, 39), a, a + 0.1))
    pm.instruments.append(dr)
    pm.write(path)


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("work", help="the work dir route.py assembled (holds route.json)")
    ap.add_argument("out", help="folder for score.txt and song.mid")
    ap.add_argument("--meta", help="a JSON file with title, slug, genre, source, trust, about")
    for k in ("title", "slug", "genre", "source", "about"):
        ap.add_argument("--" + k)
    a = ap.parse_args()
    meta = {}
    if a.meta:
        with open(a.meta, encoding="utf-8") as fh:
            meta = json.load(fh)
    meta.update({k: getattr(a, k) for k in ("title", "slug", "genre", "source", "about") if getattr(a, k)})
    print(main(a.work, a.out, meta))
