"""example_midi.py <out.mid>: write a small made-up MIDI file that exercises most of the text score's notation, for
trying midi_score.py without anyone's music: a pickup bar, a lead whose second phrase repeats the first, a bass, a
pad playing chords, a part doubling the lead an octave down, a drum kit with ghost snares, a 3/4 bar, a tempo change.

  python -I example_midi.py example.mid && python -I midi_score.py example.mid out --pickup 4 --ghosts 40
"""
import sys
import mido

TPB = 480
S = TPB // 4                      # one sixteenth


def notes_track(name, program, channel, notes):
    """notes: (start in sixteenths, length in sixteenths, pitch or [pitches], velocity)."""
    tr = mido.MidiTrack()
    tr.append(mido.MetaMessage("track_name", name=name, time=0))
    tr.append(mido.Message("program_change", program=program, channel=channel, time=0))
    ev = []
    for start, length, pitch, vel in notes:
        for p in (pitch if isinstance(pitch, list) else [pitch]):
            ev.append((start * S, 1, mido.Message("note_on", note=p, velocity=vel, channel=channel)))
            ev.append(((start + length) * S - 10, 0, mido.Message("note_off", note=p, velocity=0, channel=channel)))
    ev.sort(key=lambda e: (e[0], e[1]))
    t = 0
    for at, _, m in ev:
        tr.append(m.copy(time=at - t))
        t = at
    return tr


def main(path):
    mid = mido.MidiFile(ticks_per_beat=TPB)
    meta = mido.MidiTrack()
    meta.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=0))
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(96), time=0))
    # pickup (4 sixteenths) + bars 1-4 in 4/4, bar 5 in 3/4, bar 6 in 4/4 at a faster tempo
    meta.append(mido.MetaMessage("time_signature", numerator=3, denominator=4, time=(4 + 64) * S))
    meta.append(mido.MetaMessage("time_signature", numerator=4, denominator=4, time=12 * S))
    meta.append(mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(120), time=0))
    mid.tracks.append(meta)

    bar = lambda n: 4 + (n - 1) * 16 if n <= 5 else 4 + 64 + 12 + (n - 6) * 16   # bar n's start, in sixteenths
    phrase = [(0, 4, 69), (4, 2, 72), (6, 2, 71), (8, 6, 69), (14, 2, 67),
              (16, 4, 65), (20, 4, 67), (24, 8, 64)]                                   # two bars of tune
    lead = [(0, 2, 64, 90), (2, 2, 67, 90)]                                             # the pickup
    for b in (1, 3):
        lead += [(bar(b) + s, l, p, 96) for s, l, p in phrase]
    lead += [(bar(5), 4, 69, 96), (bar(5) + 4, 4, 71, 96), (bar(5) + 8, 4, 72, 96), (bar(6), 16, 76, 100)]
    mid.tracks.append(notes_track("lead", 73, 0, lead))
    mid.tracks.append(notes_track("lead low", 73, 1, [(s, l, p - 12, v) for s, l, p, v in lead if s >= bar(3)]))
    bass = []
    for b, root in ((1, 45), (2, 41), (3, 45), (4, 40)):
        bass += [(bar(b), 6, root, 100), (bar(b) + 6, 2, root, 80), (bar(b) + 8, 4, root + 7, 90), (bar(b) + 12, 4, root, 90)]
    bass += [(bar(5), 12, 38, 100), (bar(6), 16, 40, 100)]
    mid.tracks.append(notes_track("bass", 33, 2, bass))
    chords = {1: [57, 60, 64], 2: [53, 57, 60], 3: [57, 60, 64], 4: [52, 56, 59], 5: [50, 53, 57], 6: [52, 56, 59, 64]}
    pad = [(bar(b), 12 if b == 5 else 16, ch, 70) for b, ch in chords.items()]
    mid.tracks.append(notes_track("pad", 89, 3, pad))
    drums = []
    for b in range(1, 5):
        for s in (0, 8, 10):
            drums.append((bar(b) + s, 1, 36, 110))                  # kick
        for s in (4, 12):
            drums.append((bar(b) + s, 1, 38, 110))                  # snare
        drums.append((bar(b) + 7, 1, 38, 30))                       # a ghost snare
        for s in range(0, 16, 2):
            drums.append((bar(b) + s, 1, 42, 80))                   # closed hat
    drums.append((bar(6), 1, 49, 120))                              # crash
    drums.append((bar(6), 1, 36, 120))
    mid.tracks.append(notes_track("drums", 0, 9, drums))
    mid.save(path)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="Write a small made-up MIDI file that uses most of the text score's notation.")
    ap.add_argument("out", nargs="?", default="example.mid")
    main(ap.parse_args().out)
