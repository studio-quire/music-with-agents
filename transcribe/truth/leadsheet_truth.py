"""leadsheet_truth.py: lead-sheet sections (a tune and chords written by people) that have been aligned beat by beat
to a recording, as ground truth for transcription from that recording, in the format measure.py leadsheet reads.

  python leadsheet_truth.py section <dataset.json[.gz]> <section id> <out truth.json> [--audio FILE]
  python leadsheet_truth.py song <dataset.json[.gz]> <artist> <title> <out dir>
  python leadsheet_truth.py pick <dataset.json[.gz]> <groups.json> <out dir> [--per-group 14] [--seed 20261120]

The dataset is one in the shape of the Sheet Sage authors' release of Hooktheory's TheoryTabs (Donahue et al. 2022,
"Hooktheory.json.gz", CC BY-NC-SA 3.0): a dict of sections, each with its tune and chords in beats, the meter, a
YouTube recording's id and length, and an alignment of beats to that recording's seconds ("refined" by the Sheet
Sage authors). Nothing here downloads the dataset or any recording; you bring both, on their terms.

  section  one section by id. --audio checks your copy of the recording is the length the alignment was made on
           (within 1.5 s): a different upload or edit puts every beat in the wrong place, which then looks like
           transcription errors.
  song     every aligned section of one song, for checking a transcription of a recording that has lead sheets.
  pick     a test set: sections from the test split by groups of artists (groups.json: {"group name": ["artist
           slug", ...]}), one section per song, artists taken in turn so no one fills a group, sections with
           meter or tempo changes or swing left out. Writes <id>/truth.json for each and jobs.json (id, group,
           youtube id, length) listing the recordings you'd need.

truth.json: id, song, group, meter, beats and downbeats (s), span [first, last beat], melody [(t, pitch)], chords
[(on, off, name)], bpm, youtube, yt_duration. Melody pitches are 60 + 12 x octave + pitch class: Hooktheory's
octave is relative to the key, so measure.py forgives one constant octave shift per section.

Caveat measured in this project: SheetSage2's teacher model was trained on Hooktheory annotations with their
recordings, and nothing says this test split was held out from it, so figures against these sections may be
optimistic. Written by Claude Opus 5.5 (2026-11-20) for Studio Quire.
"""
import os
import sys
import json
import gzip
import random
import collections
import subprocess
import numpy as np

CHORD_Q = {(4, 3): "", (3, 4): "m", (4, 3, 3): "7", (4, 3, 4): "maj7", (3, 4, 3): "m7", (3, 3): "dim", (5, 2): "sus4",
           (2, 5): "sus2", (4, 4): "aug", (3, 3, 4): "m7b5", (3, 3, 3): "dim7", (4, 3, 2): "6", (3, 4, 2): "m6",
           (7,): "5"}
PCS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def load(path):
    opener = gzip.open if path.endswith(".gz") else open
    with opener(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def chord_name(h):
    iv = tuple(h["root_position_intervals"])
    q = CHORD_Q.get(iv)
    if q is None:
        q = CHORD_Q.get(iv[:2], "")
    r = h["root_pitch_class"]
    name = PCS[r] + q
    inv = h.get("inversion", 0)
    if inv:
        tones = [0]
        for x in iv:
            tones.append(tones[-1] + x)
        if inv < len(tones):
            name += "/" + PCS[(r + tones[inv]) % 12]
    return name


def section_truth(key, s, group):
    an = s["annotations"]
    al = s["alignment"]["refined"]
    bpb = an["meters"][0]["beats_per_bar"]
    unit = an["meters"][0]["beat_unit"]
    xb, xt = np.array(al["beats"], float), np.array(al["times"], float)
    sec = lambda b: float(np.interp(b, xb, xt, left=xt[0] + (b - xb[0]) * (xt[1] - xt[0]) / (xb[1] - xb[0]),
                                    right=xt[-1] + (b - xb[-1]) * (xt[-1] - xt[-2]) / (xb[-1] - xb[-2])))
    nb = int(an["num_beats"])
    beats = [sec(b) for b in range(nb + 1)]
    downs = [sec(b) for b in range(0, nb + 1, bpb)]
    mel = [(round(sec(n["onset"]), 4), 60 + 12 * n["octave"] + n["pitch_class"]) for n in an.get("melody") or []]
    ch = [(round(sec(h["onset"]), 4), round(sec(h["offset"]), 4), chord_name(h)) for h in an.get("harmony") or []]
    h = s["hooktheory"]
    return dict(id=key, song="%s / %s" % (h["artist"], h["song"]), group=group, youtube=s["youtube"]["id"],
                yt_duration=s["youtube"]["duration"], meter="%d/%d" % (bpb, unit), beats=beats, downbeats=downs,
                span=[beats[0], beats[-1]], melody=mel, chords=ch,
                bpm=round(60.0 / float(np.median(np.diff(beats))), 1))


def save(tr, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(tr, fh, ensure_ascii=False)


def duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True).stdout.strip()
    return float(out or 0)


def section(dataset, key, out, audio=None):
    d = load(dataset)
    tr = section_truth(key, d[key], "section")
    save(tr, out)
    msg = "%s: %d melody notes, %d chords, %.1f-%.1f s of its recording" % (key, len(tr["melody"]), len(tr["chords"]),
                                                                           tr["span"][0], tr["span"][1])
    if audio:
        dur = duration(audio)
        ok = abs(dur - tr["yt_duration"]) <= 1.5
        msg += "; your recording is %.1f s against %.1f s aligned: %s" % (
            dur, tr["yt_duration"], "fits" if ok else "DIFFERENT LENGTH, likely another upload or edit")
    print(msg)


def song(dataset, artist, title, out_dir):
    d = load(dataset)
    for k, s in d.items():
        h = s["hooktheory"]
        if h["artist"] == artist and h["song"] == title and "REFINED_ALIGNMENT" in s["tags"] and "MELODY" in s["tags"]:
            tr = section_truth(k, s, "check")
            save(tr, os.path.join(out_dir, "%s.json" % k))
            print(k, s["split"], tr["youtube"], "%.1f-%.1f s" % tuple(tr["span"]), len(tr["melody"]), "notes")


def pick(dataset, groups_path, out_dir, per_group=14, seed=20261120):
    d = load(dataset)
    with open(groups_path, encoding="utf-8") as fh:
        groups = json.load(fh)
    rnd = random.Random(seed)
    jobs = []
    for group, artists in groups.items():
        names = set(artists.split() if isinstance(artists, str) else artists)
        cand = collections.defaultdict(list)
        for k, s in d.items():
            t = s["tags"]
            if (s["split"] == "TEST" and s["hooktheory"]["artist"] in names and "REFINED_ALIGNMENT" in t
                    and "MELODY" in t and "HARMONY" in t and "AUDIO_AVAILABLE" in t and "NO_SWING" in t
                    and "METER_CHANGES" not in t and "TEMPO_CHANGES" not in t):
                cand[(s["hooktheory"]["artist"], s["hooktheory"]["song"])].append(k)
        songs = sorted(cand)
        rnd.shuffle(songs)
        by_artist = collections.defaultdict(list)
        for a, so in songs:
            by_artist[a].append((a, so))
        chosen = []
        while len(chosen) < per_group and any(by_artist.values()):
            for a in sorted(by_artist):
                if by_artist[a] and len(chosen) < per_group:
                    chosen.append(by_artist[a].pop())
        for sg in chosen:
            k = sorted(cand[sg])[0]
            tr = section_truth(k, d[k], group)
            if len(tr["melody"]) < 8:
                continue
            save(tr, os.path.join(out_dir, k, "truth.json"))
            jobs.append(dict(id=k, group=group, song=tr["song"], youtube=tr["youtube"], yt_duration=tr["yt_duration"]))
        print(group, len([j for j in jobs if j["group"] == group]))
    with open(os.path.join(out_dir, "jobs.json"), "w", encoding="utf-8") as fh:
        json.dump(jobs, fh, indent=0, ensure_ascii=False)


if __name__ == "__main__":
    import argparse
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("section")
    a1.add_argument("dataset"); a1.add_argument("id"); a1.add_argument("out"); a1.add_argument("--audio")
    a2 = sub.add_parser("song")
    a2.add_argument("dataset"); a2.add_argument("artist"); a2.add_argument("title"); a2.add_argument("out_dir")
    a3 = sub.add_parser("pick")
    a3.add_argument("dataset"); a3.add_argument("groups"); a3.add_argument("out_dir")
    a3.add_argument("--per-group", type=int, default=14); a3.add_argument("--seed", type=int, default=20261120)
    a = ap.parse_args()
    if a.cmd == "section":
        section(a.dataset, a.id, a.out, a.audio)
    elif a.cmd == "song":
        song(a.dataset, a.artist, a.title, a.out_dir)
    else:
        pick(a.dataset, a.groups, a.out_dir, a.per_group, a.seed)
