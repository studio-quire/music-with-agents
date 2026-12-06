"""jazz_wjazzd.py: jazz solos from the Weimar Jazz Database (Jazzomat project, HfM Weimar; ODbL) as text scores, with
the tune's chord changes as a row per bar.

  python -I jazz_wjazzd.py --db wjazzd.db list                  every solo: melid, performer, title, style, tempo, notes
  python -I jazz_wjazzd.py --db wjazzd.db score <melid> <out dir>

The database is one SQLite file (about 42 MB) from https://jazzomat.hfm-weimar.de/download/downloads/wjazzd.db.
Each solo was transcribed by ear by trained jazz musicians (students at the Weimar music school) in Sonic Visualiser,
with every note placed on its beat and its subdivision (tatum) of the beat; the chords are the tune's changes as the
transcribers notated them, laid on the solo's beats. Positions in the score are those metrical positions (eighths are
written straight; the solo's swing is in its header). Writes <out dir>/solo.mid (the solo as a plain MIDI file) and
then midi_score's score.txt, notes.json and song.mid. (Claude Opus 5.5, 2026-11-20.)"""
import os, sys, json, sqlite3, collections, re, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "midi"))
import leadsheet

INSTR = {"ts": "tenor sax", "tp": "trumpet", "as": "alto sax", "tb": "trombone", "ss": "soprano sax", "cl": "clarinet",
         "cor": "cornet", "vib": "vibraphone", "bs": "baritone sax", "p": "piano", "g": "guitar", "bcl": "bass clarinet",
         "ts-c": "tenor sax (C melody)"}
PROG = {"ts": 66, "tp": 56, "as": 65, "tb": 57, "ss": 64, "cl": 71, "cor": 56, "vib": 11, "bs": 67, "p": 0, "g": 26,
        "bcl": 71, "ts-c": 66}


def con(db):
    if not os.path.exists(db):
        sys.exit("no database at %s: download https://jazzomat.hfm-weimar.de/download/downloads/wjazzd.db" % db)
    return sqlite3.connect(db)


def solo(c, melid):
    info = dict(zip([d[0] for d in c.execute("select * from solo_info").description],
                    c.execute("select * from solo_info where melid=?", (melid,)).fetchone()))
    comp = dict(zip(["title", "composer", "form", "template", "tonalitytype", "genre"],
                    c.execute("select title, composer, form, template, tonalitytype, genre from composition_info where compid=?",
                              (info["compid"],)).fetchone()))
    rec = dict(zip(["artist", "recordtitle", "label", "releasedate"],
                   c.execute("select artist, recordtitle, label, releasedate from record_info where recordid=?",
                             (info["recordid"],)).fetchone()))
    trk = dict(zip(["lineup", "recordingdate"], c.execute("select lineup, recordingdate from track_info where trackid=?",
                                                          (info["trackid"],)).fetchone()))
    notes = c.execute("select onset, pitch, duration, bar, beat, tatum, division, num, denom, beatdur from melody "
                      "where melid=? order by onset", (melid,)).fetchall()
    beats = c.execute("select onset, bar, beat, signature, chord, form, chorus_id from beats where melid=? order by onset",
                      (melid,)).fetchall()
    return info, comp, rec, trk, notes, beats


def build_one(c, melid, out):
    slug = "wjazzd-%d" % melid
    info, comp, rec, trk, notes, beats = solo(c, melid)
    bar0 = min([b[1] for b in beats] + [n[3] for n in notes])
    num = collections.Counter(n[7] for n in notes).most_common(1)[0][0] or 4
    # bar starts in beats: bars counted from bar0, each num beats (the database's few odd meters are whole-solo)
    def pos(bar, beat, tatum=1, division=1):
        return (bar - bar0) * num + (beat - 1) + (tatum - 1) / float(division)

    free = num == 1          # free playing, annotated in one-beat bars: written in bars of four as a reading aid
    sec_per_beat = sorted(n[9] for n in notes if n[9])[len(notes) // 2] if notes else 0.5
    mel = []
    for onset, pitch, dur, bar, beat, tatum, division, nm, dn, bd in notes:
        p = pos(bar, beat, tatum, division or 1)
        L = dur / (bd or sec_per_beat)
        L = max(1 / 12.0, round(L * 12) / 12.0)
        mel.append((p, L, int(round(pitch)), 90))
    chords, markers, last = [], [], None
    for onset, bar, beat, sig, ch, form, chorus in beats:
        p = pos(bar, beat)
        if ch and ch != last:
            chords.append((p, ch))
            last = ch
        if form:
            markers.append((p, "form %s%s" % (form, "" if chorus is None or chorus < 1 else ", chorus %d" % chorus)))
    bpm = info["avgtempo"] or 120
    instr = INSTR.get(info["instrument"], info["instrument"])
    os.makedirs(out, exist_ok=True)
    raw = os.path.join(out, "solo.mid")
    den = 8 if num in (6, 9, 12) and info["signature"] in ("6/8",) else 4
    leadsheet.write_midi(raw, {instr: mel}, chords, markers, bpm=bpm, meter=(4 if free else num, den),
                         programs={instr: PROG.get(info["instrument"], 0)})
    import midi_score
    title = "%s, %s%s" % (info["performer"], info["title"], " (%s)" % info["titleaddon"] if info["titleaddon"] else "")
    if info["solopart"] and info["solopart"] > 1:
        title += ", solo part %d" % info["solopart"]
    about = ("Weimar Jazz Database solo %d: %s's %s solo on %s (%s, %s), %s style, %s feel%s; transcribed by ear by "
             "trained jazz musicians, each note on its beat and subdivision; chords are the tune's changes as the "
             "transcribers notated them" % (melid, info["performer"], instr, comp["title"], rec["recordtitle"],
                                            (rec["releasedate"] or trk["recordingdate"] or "date unknown"),
                                            info["style"].lower(), info["rhythmfeel"].lower(),
                                            " (eighths swung in the playing, written straight here)" if "SWING" in (info["rhythmfeel"] or "") else ""))
    if free:
        about += "; played without a metre (the database counts single beats): the bars of four here only help reading"
    r = midi_score.main(raw, out, dict(title=title, slug=slug, genre="jazz", kind="Weimar Jazz Database", about=about,
                                       pitch_note="pitches as the transcribers heard them",
                                       shift=0, markers=True, names={instr: instr}))
    leadsheet.chord_rows(out, chords)
    return r


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Weimar Jazz Database solos as text scores.")
    ap.add_argument("--db", required=True, help="path to wjazzd.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="every solo in the database")
    sc = sub.add_parser("score", help="one solo as a text score")
    sc.add_argument("melid", type=int)
    sc.add_argument("out")
    a = ap.parse_args()
    c = con(a.db)
    if a.cmd == "list":
        for r in c.execute("select s.melid, s.performer, s.title, s.style, round(s.avgtempo), (select count(*) from melody m "
                           "where m.melid=s.melid) from solo_info s order by s.style, s.performer"):
            print(*r, sep=" | ")
    else:
        r = build_one(c, a.melid, a.out)
        print(a.melid, r["chars"], "chars, bars %d-%d" % r["bars"])
