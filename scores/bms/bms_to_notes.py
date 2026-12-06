"""bms_to_notes.py <chart file> <out folder>: write notes.json and song.mid for one BMS chart (bms_convert.py runs
this, then bms_score.py). Run as: python -I bms_to_notes.py <chart> <out>
Events come from every sound object (BGM channel 01, playable 11-29, long-note starts 51-69, invisible 31-49/71-89).
Pitch is decoded from keysound names only (Mid2BMS style v..l..o..; plain C4 style); letter-only suffixes
(pitch classes without octave) are kept as `pcs`; numbered keysounds have no pitch (null)."""
import os, sys, json, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bmslib as B
import keysound_pitch as K

TPB = 480


def main(chart, out):
    os.makedirs(out, exist_ok=True)
    folder = os.path.dirname(os.path.abspath(chart))
    ch = B.parse_chart(chart)
    starts, tempos, stops, last = B.build_timing(ch)
    f = B.make_beat_to_sec(tempos, stops)
    wav = ch["wav"]
    dec = {k: B.decode_name(n) for k, n in wav.items()}
    for k, n in wav.items():  # a file named after its own slot (#WAVC4 C4.wav) carries no note name
        if os.path.splitext(os.path.basename(n.replace("\\", "/")))[0].lower() == k.lower():
            dec[k].update(scheme=None, pitch=None, pcs=None)
    dur = {}

    def dur_of(k):
        if k not in dur:
            dur[k] = B.audio_duration(B.resolve_audio(folder, wav[k])) if k in wav else None
        return dur[k]

    ln_open = {}
    events = []
    for meas, c, frac, v in sorted(ch["objects"], key=lambda o: (o[0], o[2])):
        kind = B.classify_channel(c)
        if kind not in ("bgm", "play", "ln", "invisible"):
            continue
        if kind == "play" and v == ch["lnobj"]:
            continue
        if kind == "ln":  # alternating start / end markers per channel
            if ln_open.get(c):
                ln_open[c] = False
                continue
            ln_open[c] = True
        if v not in wav:
            continue
        mlen = ch["measure_len"].get(meas, 1.0)
        beat = starts[meas] + frac * 4.0 * mlen
        d = dec[v]
        events.append(dict(
            beat=round(beat, 5), measure=meas, pos=round(frac, 5), sec=round(f(beat), 4),
            channel=c, kind=kind, file=wav[v], group=d["group"], scheme=d["scheme"],
            pitch=d["pitch"], pcs=d["pcs"], length_beats=d["length_beats"], velocity=d["velocity"],
            audio_sec=None if dur_of(v) is None else round(dur_of(v), 3)))
    events.sort(key=lambda e: (e["beat"], e["measure"]))
    # pitch from audio for every distinct keysound that sounds in the chart (cached beside the output)
    cache_path = os.path.join(out, "pitch_cache.json")
    cache = json.load(open(cache_path, encoding="utf-8")) if os.path.exists(cache_path) else {}
    detect = {}
    for fn in sorted(set(e["file"] for e in events)):
        key = os.path.basename(fn.replace("\\", "/")).lower()
        if key not in cache:
            p = B.resolve_audio(folder, fn)
            cache[key] = K.detect(p) if p else dict(kind="missing", pitches=[])
        detect[fn] = cache[key]
    json.dump(cache, open(cache_path, "w", encoding="utf-8"))
    h = ch["header"]
    doc = dict(
        header={k: h.get(k) for k in ("TITLE", "SUBTITLE", "ARTIST", "GENRE", "BPM")},
        bpm_map=[dict(beat=b, bpm=v) for b, v in tempos],
        stops=[dict(beat=b, beats=d) for b, d in stops],
        measure_lengths={str(m): v for m, v in sorted(ch["measure_len"].items())},
        beats_per_measure_default=4,
        chart=os.path.basename(chart), events=events, detect=detect)
    with open(os.path.join(out, "notes.json"), "w", encoding="utf-8") as fh:
        json.dump(doc, fh, ensure_ascii=False, indent=0)

    import mido
    mid = mido.MidiFile(ticks_per_beat=TPB)
    tm = mido.MidiTrack()
    mid.tracks.append(tm)
    tm.append(mido.MetaMessage("track_name", name=str(h.get("TITLE", ""))[:60].encode("ascii", "replace").decode(), time=0))
    prev = 0
    for b, bpm in tempos:
        if bpm <= 0:
            continue
        t = int(round(b * TPB))
        # gimmick slowdowns can go below what a MIDI tempo can hold (~3.6 BPM)
        tm.append(mido.MetaMessage("set_tempo", tempo=min(int(60e6 / bpm), 0xFFFFFF), time=t - prev))
        prev = t
    groups = collections.OrderedDict()
    for e in events:
        d = detect.get(e["file"], {})
        if e["pitch"] is not None:
            groups.setdefault(e["group"], []).append(e)
        elif d.get("kind") in ("note", "chord") and d.get("pitches") and not B.DRUM_RE.search(e["group"]):
            for q in d["pitches"][:3]:
                groups.setdefault(e["group"], []).append(dict(e, pitch=q))
    chn = 0
    for g, evs in groups.items():
        drum = bool(B.DRUM_RE.search(g))
        if drum:
            channel = 9
        else:
            channel = chn % 15
            if channel >= 9:
                channel += 1
            chn += 1
        tr = mido.MidiTrack()
        mid.tracks.append(tr)
        tr.append(mido.MetaMessage("track_name", name=g.encode("ascii", "replace").decode(), time=0))
        msgs = []
        for e in evs:
            p = max(0, min(127, e["pitch"]))
            on = int(round(e["beat"] * TPB))
            ln = e["length_beats"] if e["length_beats"] else 0.25
            off = on + max(1, int(round(ln * TPB)))
            vel = max(1, min(127, e["velocity"] or 90))
            msgs.append((on, 1, mido.Message("note_on", note=p, velocity=vel, channel=channel)))
            msgs.append((off, 0, mido.Message("note_off", note=p, velocity=0, channel=channel)))
        msgs.sort(key=lambda x: (x[0], x[1]))
        t0 = 0
        for t, _, m in msgs:
            tr.append(m.copy(time=t - t0))
            t0 = t
    mid.save(os.path.join(out, "song.mid"))
    n_p = sum(1 for e in events if e["pitch"] is not None)
    print(f"{chart}: {len(events)} events, {n_p} pitched ({100.0*n_p/max(1,len(events)):.0f}%), "
          f"{sum(1 for e in events if e['pcs'])} pitch-class-only, {len(groups)} MIDI tracks -> {out}")


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="notes.json and song.mid for one BMS chart (pitch detection cached in the out folder).")
    ap.add_argument("chart")
    ap.add_argument("out")
    a = ap.parse_args()
    main(a.chart, a.out)
