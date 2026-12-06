"""rock_rs200.py: a fan's full-band MIDI of a rock or pop song as a text score, with the chords of the RS 200 corpus's
trained transcribers as a row per bar, placed through the same alignment the trust check uses, and the track that
carries the tune renamed "tune".

  python -I rock_rs200.py --rs200 DIR <rs200 slug> <file.mid> <out dir> [--author dt|tdc] [--check]

The RS 200 corpus (Trevor de Clercq and David Temperley; rockcorpus.midside.com) holds 200 songs from Rolling Stone's
2004 list, 1954-1993, each with one expert's melody transcription and two experts' harmonic analyses, made by ear.
DIR is the folder of its release files (see ../checks/trust_compare.py). The fan files used were the Lakh MIDI
dataset's clean subset (Colin Raffel; colinraffel.com/projects/lmd), but any MIDI of an RS 200 song works.
--check prints trust_compare's expert check first (how much of the expert's tune the file has, its notes on the
experts' chords, each beside chance), which is how the files were chosen: only those that held up were kept.
(Claude Opus 5.5, 2026-11-20.)"""
import os, sys, json, re, shutil, argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "midi"))
sys.path.insert(0, os.path.join(HERE, "..", "checks"))
import trust_compare as T
import leadsheet

NAMES = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
SUFFIX = {"maj": "", "min": "m", "dim": "dim", "aug": "aug", "dom7": "7", "maj7": "maj7", "min7": "m7", "hdim7": "m7b5",
          "dim7": "dim7", "sus4": "sus4", "sus2": "sus2", "11": "11"}


def expert_chords_on_file(rs_slug, path, author):
    """The analyst's chords as [(beat in the fan file, name)], through the expert check's alignment."""
    ex = T.load_rs200(rs_slug)
    B = T.load_midi(path)
    A = T.expert_version(ex)
    cost, trans, fac, wp = T.align(A, B, weightsA={"melody": 1.0, "chords": 0.6})
    Bs = T.scale_version(B, fac) if fac != 1 else B
    # placed by the melody and the chords' tones together, up to a beat either way (the check itself used the melody
    # and half a beat, which an intro without a tune can't settle)
    notesA = list(ex["melody"]) + [(a, q) for a, b, q in A["parts"][1]["notes"]]
    f = T.bar_map(wp, ex["starts"][:-1], notesA, [(a, q) for p in Bs["parts"] for a, b, q in p["notes"]], trans, reach=1.0)
    cov = T.covered(ex["starts"][:-1], f, Bs)
    out, last = [], None
    for s, e, r, q in ex["chords"][author]:
        if not cov(s):
            continue
        name = NAMES[(r + trans) % 12] + SUFFIX[q]
        import bisect
        i = max(0, bisect.bisect_right(ex["starts"], s) - 1)
        b = round((f(ex["starts"][i]) + (s - ex["starts"][i])) / fac * 4) / 4     # the bar's place, then the chord's own offset
        if out and abs(out[-1][0] - b) < 1e-6:
            out[-1] = (b, name)
        elif name != last:
            out.append((b, name))
        last = name
    return out


def name_tune_track(rs_slug, src, raw):
    """Name the track that carries the tune "tune" in the copy (the check's best-matching part), so the reader can
    find it; returns a note for the header."""
    import mido
    ex = T.load_rs200(rs_slug)
    B = T.load_midi(src)
    A = T.expert_version(ex)
    cost, trans, fac, wp = T.align(A, B, weightsA={"melody": 1.0, "chords": 0.6})
    Bs = T.scale_version(B, fac) if fac != 1 else B
    f = T.bar_map(wp, ex["starts"][:-1], ex["melody"], [(a, q) for p in Bs["parts"] for a, b, q in p["notes"]], trans)
    cov = T.covered(ex["starts"][:-1], f, Bs)
    mel = [(a, q) for a, q in ex["melody"] if cov(a)]
    best = max(Bs["parts"], key=lambda p: T.prf(*(lambda h: (h[0], h[2], h[3]))(T.note_match(mel, T.onsets(p), f, trans)))["f"])
    tr, ch = best["key"]
    mf = mido.MidiFile(src)
    chans = set(m.channel for m in mf.tracks[tr] if hasattr(m, "channel") and m.type in ("note_on", "note_off"))
    if len(chans) != 1:
        return "; the tune is on channel %d of a track that holds several" % (ch + 1)
    old = next((m.name for m in mf.tracks[tr] if m.type == "track_name"), "")
    mf.tracks[tr][:] = [m for m in mf.tracks[tr] if m.type != "track_name"]
    mf.tracks[tr].insert(0, mido.MetaMessage("track_name", name="tune", time=0))
    mf.save(raw)
    return "; the tune's track is renamed tune here (the file calls it %s)" % json.dumps(old or "nothing")


def build_one(rs_slug, src, out, author="dt"):
    import midi_score
    os.makedirs(out, exist_ok=True)
    raw = os.path.join(out, "source.mid")
    shutil.copyfile(src, raw)
    tune_note = name_tune_track(rs_slug, src, raw)
    about = ("a MIDI file checked against the RS 200 corpus's trained transcribers (trust_compare.py expert); the "
             "chords row is the RS 200 analyst's, not the file's")
    meta = dict(title=os.path.splitext(os.path.basename(src))[0], slug=rs_slug, genre="", kind="MIDI file, checked",
                about=about + tune_note, pitch_note="pitches as the file has them")
    r = midi_score.main(raw, out, meta)
    chords = expert_chords_on_file(rs_slug, src, author)
    leadsheet.chord_rows(out, chords, label="chords (experts)")
    return r


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="A MIDI of an RS 200 song as a text score with the experts' chords.")
    ap.add_argument("--rs200", required=True, help="folder of the RS 200 release's files")
    ap.add_argument("rs_slug", help="the song's RS 200 id (as in rs200.txt, e.g. rock_around_the_clock)")
    ap.add_argument("midi")
    ap.add_argument("out")
    ap.add_argument("--author", default="dt", choices=["dt", "tdc"], help="whose harmonic analysis to print")
    ap.add_argument("--check", action="store_true", help="print the expert check first")
    a = ap.parse_args()
    T.RS200 = a.rs200
    if a.check:
        print(json.dumps(T.expert_check(T.load_rs200(a.rs_slug), a.midi), indent=1))
    r = build_one(a.rs_slug, a.midi, a.out, a.author)
    print(a.rs_slug, r["chars"], "chars, bars %d-%d" % r["bars"], r["voices"][:6])
