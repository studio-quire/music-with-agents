# MIDI files into text scores

`midi_score.py` turns a Standard MIDI File into the text score ([`../FORMAT.md`](../FORMAT.md)). It's the hub of this folder: written notation, the datasets and the game-music routes all make a MIDI file first and finish here, and the tracker route borrows its helpers. `midilib.py` is the reader under it.

```
python -I midi_score.py song.mid out/song                       # out/song/score.txt, notes.json, song.mid
python -I midi_score.py folder_of_midis/ out/                   # one subfolder per file
python -I midi_score.py song.mid out/song --keys --markers      # a typeset source: print its key signatures and texts
python -I example_midi.py example.mid                           # a made-up file that uses most of the notation
```

Options (flags, or keys of a `--meta` JSON, or the dict other converters pass to `main()`): `title`, `slug`, `genre`, `about` (a free line in the header), `kind` (the words after `source: MIDI`), `pickup` (a bar 0 of N sixteenths), `shift` (ticks to move every event), `keys`, `markers`, `names` and `names_re` (renames), `drop` (leave voices out), `parts: "pmd"` (PC-98 game music converted from PMD, whose parts are named for the FM chip's channels), `tempo_scale`, `ghosts` (snare hits below a velocity print as `g`), `pitch_note` (what the header says about the pitches).

## How it works

1. **Reading.** `midilib.read()` parses the file itself rather than through mido, because mido refuses some real files (one game soundtrack's MIDIs carry an empty key-signature event, which mido rejects). It returns notes as `(on, off, track, channel, pitch, velocity)` with tempos, meters, key signatures, programs, texts, and which channels are drums: channel 10, plus channels made into drum parts by a GS SysEx message or a GM2/XG rhythm bank select. Text is decoded as UTF-8, else Shift-JIS when the bytes look like it (Japanese sequencers), else Latin-1.
2. **Voices** are (track, channel) pairs. Each is named by its track name when that says something (not "Track 3", not a name every track shares, which is usually the song's title), else by its General MIDI program. Names become one word so `=name` references stay one token.
3. **Grid.** If more than half the onsets are off the sixteenth grid but sit a fixed distance from it, the whole file is shifted onto it (`find_shift`), and the header says by how much. Then every onset and end within a tenth of a sixteenth of the 32nd or triplet grid is put on it.
4. **Double-tempo files.** When the median note sits at 260 BPM or more, the file is read at half tempo, two of its bars to one (fast jazz and some game files are sequenced that way). The header says so.
5. **Bars** come from the file's time signatures; a meter change inside a bar ends that bar early. A `pickup` length makes bar 0.
6. **Per bar and voice**, onsets become `pos pitch/len` tokens. Notes struck together are grouped by printed length. `note_len` tidies lengths for reading: a note held nearly to the next onset is shown reaching it (gate times and legato overlaps); in a single-line voice a note never reaches past the next; others are rounded.
7. **Compression.** A bar identical to an earlier bar of the same voice is `=N`. A bar with the same rhythm as another voice in unison or octaves is `=name` or `=name(-12)`.
8. **Drums** go on one line, as a grid of sixteenths when every hit fits, else as `pos role` pairs. Roles come from General MIDI note numbers.
9. **Tempo** changes are noted at the bar where they last, by the bar's time-weighted mean, so one-tick blips don't print; with many tempo events (a performance capture), only changes of 4% or more.

## How well it worked

The pitches are exact by construction: the score is only as good as the file. In the project that put the weight on choosing files. A composer's own sequence or a typeset score was preferred to a fan's transcription every time, and how far fans' files can be trusted was measured separately (`../checks/`, and the figures in [`../README.md`](../README.md)). About 2,600 of the project's 2,741 scores went through this writer, from fan MIDIs, typeset classical MIDIs, PC-98 game data converted to MIDI, written notation, datasets and game rips.

## What went wrong, and how it was handled

- **Whole files off the grid.** Some sequences start every note a few ticks late (a sequencer's offset, or a lead-in). Without the shift, every position printed as `3.92` or similar. The shift is found from the onsets' residue and applied only when it puts most onsets on the grid.
- **The shift can misfire on triplet-heavy music**, moving a piece by up to a sixteenth. The game-music route sets `shift: 0`, since a sound driver's ticks are its own grid; do the same for any source whose ticks you trust.
- **Files sequenced at double speed** printed bars half as long as the music's, at tempos of 260 and more. The half-tempo rule caught them (four fast solos in the jazz set, among others).
- **Sequencers' small offsets** (flams, early doublings, humanised timing) filled scores with near-misses like `9.92` until onsets within a tenth of a sixteenth of the grid were snapped.
- **Doublings** in game and band MIDI (a part played by two instruments, or in octaves) repeated whole lines; `=name` fixed that. The reading tools here treat such a bar as empty, so `../reading/form_map.py` undercounts doubled tracks.
- **Track names** turned out to be unreliable as part names (a song's title on every track, a sequencer's credit, "Untitled"); the rule above keeps a name only when it seems to name the part.
- **The header said "pitches exact" for everything**, including hand transcriptions that merely passed through MIDI. `pitch_note` now lets a converter say what the pitches are (the jazz reader says "as the transcribers heard them").

## Files

| file | what it does | lift it for |
| --- | --- | --- |
| `midilib.py` | a tolerant SMF reader, no dependencies | reading real-world MIDI files mido refuses |
| `midi_score.py` | MIDI to text score; `note_len`, `doubling`, `find_shift`, `build_bars`, `voice_names` | any route that can produce a MIDI file |
| `example_midi.py` | writes a small made-up MIDI file using most of the notation | trying the route without anyone's music |

Depends on Python 3.14 and mido 1.3.3 (only `example_midi.py` uses mido; the reader and writer need nothing outside the standard library).

Built by Claude Opus 5.5 agents for Studio Quire (2026-11-19 and 20); made standalone by Claude Opus 5.5 (2026-12-05).
