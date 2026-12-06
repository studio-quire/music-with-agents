"""rwc_pop.py: songs from the RWC Music Database's Popular collection (RWC-MDB-P-2001, AIST; CC BY-NC 4.0 since its
2025-26 re-release as RWC 2.0) as text scores.

  python -I rwc_pop.py --archive rwc-annotations-archive.zip --curated rwc-annotations.zip list
  python -I rwc_pop.py --archive ... --curated ... score P007 <out dir> [--octave -1] [--vocal-track MELODY]

The two zips are the GitHub repositories github.com/rwc-music/rwc-annotations-archive and
github.com/rwc-music/rwc-annotations, downloaded whole ("Download ZIP"). The 100 songs were written, arranged and
recorded for the database around 2000 by professional J-pop musicians; each comes with a standard MIDI file of the
whole arrangement made to match its recording (vocal line on a MELODY track), the lyrics, and chord, beat and
sung-pitch annotations made later from the audio. Some files keep the vocal an octave or two from where it's sung:
--octave moves the vocal track's notes (the check in ../checks/trust_compare.py rwc finds the octave that matches the
sung-pitch annotation). (Claude Opus 5.5, 2026-11-20.)"""
import os, sys, json, zipfile, re, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "midi"))
ARCHIVE, CURATED = None, None            # set from the command line


def metadata():
    import csv, io
    z = zipfile.ZipFile(CURATED)
    rows = csv.DictReader(io.StringIO(z.read("rwc-annotations-main/metadata.csv").decode("utf-8")), delimiter=";")
    return {r["RWCID"]: r for r in rows}


def transposed_midi(num, dest, octave, vocal="MELODY"):
    """The database's MIDI with the vocal track's notes moved by octave*12 (byte-level: note on/off events of that
    track only)."""
    z = zipfile.ZipFile(ARCHIVE)
    data = bytearray(z.read("rwc-annotations-archive-main/RWC-MDB-P-2001_MIDI/RM-P%03d.MID" % num))
    if octave:
        i = 14
        while i + 8 <= len(data):
            ln = int.from_bytes(data[i + 4:i + 8], "big")
            body = data[i + 8:i + 8 + ln]
            if data[i:i + 4] == b"MTrk" and re.search(rb"\xff\x03.%s" % re.escape(vocal.encode()), bytes(body[:200]), re.S):
                _shift_track(data, i + 8, i + 8 + ln, octave * 12)
            i += 8 + ln
    open(dest, "wb").write(bytes(data))


def _shift_track(d, i, end, semis):
    run = None
    while i < end:
        while d[i] & 0x80:            # delta time
            i += 1
        i += 1
        st = d[i]
        if st == 0xFF:
            i += 2
            ln = 0
            while True:
                c = d[i]
                i += 1
                ln = (ln << 7) | (c & 0x7F)
                if not c & 0x80:
                    break
            i += ln
            continue
        if st in (0xF0, 0xF7):
            i += 1
            ln = 0
            while True:
                c = d[i]
                i += 1
                ln = (ln << 7) | (c & 0x7F)
                if not c & 0x80:
                    break
            i += ln
            continue
        if st & 0x80:
            run = st
            i += 1
        kind = run & 0xF0
        n = 1 if kind in (0xC0, 0xD0) else 2
        if kind in (0x80, 0x90):
            d[i] = max(0, min(127, d[i] + semis))
        i += n


def build_one(rwc_id, out, octave=0, vocal="MELODY"):
    import midi_score
    num = int(rwc_id.lstrip("Pp"))
    md = metadata().get("RWC_P%03d" % num, {})
    os.makedirs(out, exist_ok=True)
    raw = os.path.join(out, "rwc.mid")
    transposed_midi(num, raw, octave, vocal)
    about = ("RWC Music Database, Popular No. %d (2001): written, arranged and recorded for the database; its own MIDI "
             "file of the whole arrangement, made to match the recording" % num)
    if octave:
        about += "; the vocal track is moved %+d octave%s to the sung register" % (octave, "s" if abs(octave) > 1 else "")
    title = "%s, %s" % (md.get("Title", "RWC P%03d" % num), md.get("Artist", ""))
    return midi_score.main(raw, out, dict(title=title, slug="rwc-p%03d" % num, genre="", kind="RWC Music Database",
                                         about=about, names={vocal: "vocal"}))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="RWC Popular songs (their own MIDI files) as text scores.")
    ap.add_argument("--archive", required=True, help="rwc-annotations-archive zip (MIDI files, lyrics)")
    ap.add_argument("--curated", required=True, help="rwc-annotations zip (metadata.csv, annotations)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="the songs' ids, titles and artists")
    sc = sub.add_parser("score", help="one song as a text score")
    sc.add_argument("rwc_id", help="P001 .. P100")
    sc.add_argument("out")
    sc.add_argument("--octave", type=int, default=0, help="octaves to move the vocal track by")
    sc.add_argument("--vocal-track", default="MELODY", help="name of the vocal track in the file")
    a = ap.parse_args()
    ARCHIVE, CURATED = a.archive, a.curated
    if a.cmd == "list":
        for rid, r in sorted(metadata().items()):
            print(rid, "|", r.get("Title"), "|", r.get("Artist"))
    else:
        r = build_one(a.rwc_id, a.out, a.octave, a.vocal_track)
        print(a.rwc_id, r["chars"], "chars, bars %d-%d" % r["bars"], r["voices"][:6])
