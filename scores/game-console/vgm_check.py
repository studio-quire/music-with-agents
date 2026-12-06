"""vgm_check.py: does a MIDI converted from game data say the pitches the game plays?

Renders each of the rip's voices alone through the sound-chip emulation (vgm_render, libgme: SPC and the other
formats it plays), tracks the pitch of each solo voice frame by frame, and compares it with the notes of the MIDI
track that matches that voice best. For each voice: the matched track, the share of clearly pitched frames whose pitch
is a note the track is sounding then (exact, within a third of a semitone) and the share right only as a pitch class
(an octave off), at the time lag that fits best; then the frame-weighted totals.

Give it vgm_score.py's song.mid to check a finished score, or VGMTrans's own vgmtrans.mid with --offsets (vgm_tuning.py
--json output) to see what moving each track by its sample estimate would do. vgm_calibrate.py does the same matching
to set each sample's octave; this is the after-the-fact view of a finished MIDI.
Run as: python -I vgm_check.py <rip.spc> <song.mid> [--seconds 40] [--offsets audit.json] [--render path]"""
import os, sys, json, math, argparse
import numpy as np
import mido
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vgm_tuning import yin
import vgm_calibrate

RATE = vgm_calibrate.RATE
HOP = 0.02


def track_pitch(x):
    """-> array of (MIDI pitch or nan) per HOP frame."""
    hop = int(HOP * RATE)
    win = 2048
    out = []
    for i in range(0, max(0, len(x) - win), hop):
        seg = x[i:i + win]
        if np.sqrt(np.mean(seg * seg)) < 0.004:
            out.append(np.nan)
            continue
        f0, ap = yin(seg, RATE, fmin=30, fmax=3000, thresh=0.12)
        out.append(69 + 12 * math.log2(f0 / 440.0) if f0 and ap < 0.2 else np.nan)
    return np.array(out)


def midi_frames(mid, nframes, offsets):
    """-> {track: [set of sounding MIDI pitches per frame]} with each track's offset applied."""
    mf = mido.MidiFile(mid)
    tempo_map = []
    for tr in mf.tracks:
        t = 0
        for m in tr:
            t += m.time
            if m.type == "set_tempo":
                tempo_map.append((t, m.tempo))
    tempo_map.sort()
    tpb = mf.ticks_per_beat

    def sec(tick):
        s, last_t, last_tempo = 0.0, 0, 500000
        for t, tempo in tempo_map:
            if t >= tick:
                break
            s += (t - last_t) * last_tempo / 1e6 / tpb
            last_t, last_tempo = t, tempo
        return s + (tick - last_t) * last_tempo / 1e6 / tpb

    res = {}
    for ti, tr in enumerate(mf.tracks):
        on = {}
        notes = []
        t = 0
        for m in tr:
            t += m.time
            if m.type == "note_on" and m.velocity > 0:
                on[(m.channel, m.note)] = t
            elif m.type in ("note_off", "note_on") and (m.channel, m.note) in on:
                notes.append((on.pop((m.channel, m.note)), t, m.note))
        if not notes:
            continue
        off = offsets.get(ti, 0)
        frames = [set() for _ in range(nframes)]
        for a, b, p in notes:
            fa, fb = int(sec(a) / HOP), int(sec(b) / HOP)
            for f in range(max(0, fa), min(nframes, fb + 1)):
                frames[f].add(p + off)
        res[ti] = frames
    return res


def score(pitch, frames, lag):
    exact = pc = n = 0
    for i, p in enumerate(pitch):
        j = i - lag
        if np.isnan(p) or not (0 <= j < len(frames)) or not frames[j]:
            continue
        n += 1
        if any(abs(p - q) < 0.34 for q in frames[j]):
            exact += 1
        elif any(abs(((p - q) + 6) % 12 - 6) < 0.34 for q in frames[j]):
            pc += 1
    return n, exact, pc


def check(rip, mid, render, seconds=40, offsets=None):
    offsets = offsets or {}
    voices = [v.astype(np.float64) for v in vgm_calibrate.render_voices(rip, seconds, render)]
    pitches = [track_pitch(v) for v in voices]
    nframes = max(len(p) for p in pitches)
    tracks = midi_frames(mid, nframes, offsets)
    rows = []
    for v, pitch in enumerate(pitches):
        voiced = int(np.sum(~np.isnan(pitch)))
        if voiced < 25:
            rows.append(dict(voice=v, voiced=voiced))
            continue
        best = None
        for ti, fr in tracks.items():
            for lag in range(-10, 101, 2):          # the rip may start a little before or after the sequence
                n, ex, pc = score(pitch, fr, lag)
                if n >= 20 and (best is None or ex + 0.5 * pc > best[0]):
                    best = (ex + 0.5 * pc, ti, lag, n, ex, pc)
        if best is None:
            rows.append(dict(voice=v, voiced=voiced))
            continue
        _, ti, lag, n, ex, pc = best
        # refine the lag in single frames around the best
        for l2 in range(lag - 2, lag + 3):
            n2, ex2, pc2 = score(pitch, tracks[ti], l2)
            if n2 >= 20 and ex2 + 0.5 * pc2 > ex + 0.5 * pc:
                lag, n, ex, pc = l2, n2, ex2, pc2
        rows.append(dict(voice=v, voiced=voiced, track=ti, lag_s=round(lag * HOP, 2), frames=n,
                         exact=round(ex / n, 3), octave_off=round(pc / n, 3), offset=offsets.get(ti, 0)))
    return rows


def totals(rows):
    """Frame-weighted exact and octave-off shares over the voices compared, and the worst voice's exact share."""
    got = [r for r in rows if "exact" in r]
    n = sum(r["frames"] for r in got)
    return dict(voices=len(got),
                exact=round(sum(r["exact"] * r["frames"] for r in got) / n, 3) if n else None,
                octave_off=round(sum(r["octave_off"] * r["frames"] for r in got) / n, 3) if n else None,
                worst=min((r["exact"] for r in got), default=None))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Check a MIDI converted from a rip against each voice of the emulated "
                                             "sound chip played alone.")
    ap.add_argument("rip", help="the rip (SPC, or another format libgme plays)")
    ap.add_argument("mid", help="the MIDI to check (vgm_score.py's song.mid, or vgmtrans.mid with --offsets)")
    ap.add_argument("--seconds", type=float, default=40, help="how much of the piece to render (default 40)")
    ap.add_argument("--offsets", help="vgm_tuning.py --json output: move each track by its measured offset first")
    ap.add_argument("--render", help="path to the compiled vgm_render (default: $VGM_RENDER)")
    a = ap.parse_args()
    offs = {}
    if a.offsets:
        for r in json.load(open(a.offsets)):
            if r.get("offset") is not None:
                offs[r["track"]] = r["offset"]
    rows = check(a.rip, a.mid, vgm_calibrate.render_path(a.render), a.seconds, offs)
    for r in rows:
        print(r)
    print("total:", totals(rows))
