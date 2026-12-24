"""scoreread.py: reading the text score back into numbers, for the tools beside it (copy_check.py,
melody_profile.py). A library, no command line.

  bars(path)   {track: {bar: [(pos, [pitches], unsure flags, length)]}} with '=N' and '=name(+-k)' resolved
  as_score(path)  a score.txt path for a score.txt, a folder holding one, or a MIDI file (scored by midi_score.py
               into a temporary folder)
Drum, chord-symbol and bar-note lines are skipped (a pitched track that is itself named 'chords' is kept).
"""
import os, re, sys, tempfile

CHORD_ROW = re.compile(r"chords( \([^)]*\))?$")            # 'chords' or 'chords (experts)', holding symbols, not notes
NOTE = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
PITCH = re.compile(r"([a-g])(#?)(-?\d+)(\??)$")


def midi(name):
    m = PITCH.match(name)
    return 12 * (int(m[3]) + 1) + NOTE[m[1]] + (m[2] == "#") if m else None


def as_score(path):
    if os.path.isdir(path):
        return os.path.join(path, "score.txt")
    if path.lower().endswith((".mid", ".midi")):
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "midi"))
        import midi_score
        out = tempfile.mkdtemp(prefix="score-")
        midi_score.main(path, out, {"slug": os.path.splitext(os.path.basename(path))[0]})
        return os.path.join(out, "score.txt")
    return path


def bars(path):
    out = {}
    bar = None
    for line in open(path, encoding="utf-8"):
        line = line.rstrip("\n")
        m = re.match(r"\[(-?\d+)\]", line)
        if m:
            bar = int(m[1])
            continue
        if bar is None or ": " not in line or line.startswith("#"):
            continue
        name, body = line.split(": ", 1)
        body = body.strip()
        if name == "drums" or (CHORD_ROW.match(name) and not re.match(r"=|\S+ [a-g]#?-?\d", body)):
            continue
        ref = re.fullmatch(r"=(-?\d+)", body)
        dbl = re.fullmatch(r"=(.+?)(?:\(([+-]\d+)\))?", body)
        if ref:
            seq = out.get(name, {}).get(int(ref[1]), [])
        elif dbl:
            shift = int(dbl[2] or 0)
            seq = [(p, [x + shift for x in ps], u, L) for p, ps, u, L in out.get(dbl[1], {}).get(bar, [])]
        else:
            toks, seq = body.split(), []
            for pos, tok in zip(toks[0::2], toks[1::2]):
                pitches, _, length = tok.partition("/")
                ps, us = [], []
                for x in pitches.split("+"):
                    v = midi(x)
                    if v is not None:
                        ps.append(v)
                        us.append(x.endswith("?"))
                if ps:
                    try:
                        seq.append((float(pos), ps, us, float(length) if length else None))
                    except ValueError:
                        pass
        out.setdefault(name, {})[bar] = seq
    return out


def top_line(track_bars, sure_only=False):
    """The highest pitch of each onset, in order."""
    seq = []
    for b in sorted(track_bars):
        for pos, ps, us, L in track_bars[b]:
            keep = [p for p, u in zip(ps, us) if not (sure_only and u)]
            if keep:
                seq.append(max(keep))
    return seq
