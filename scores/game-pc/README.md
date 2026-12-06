# PC game music from the games' own data

DOS and Windows game music read straight out of the games' files and written as the text score described in [`../FORMAT.md`](../FORMAT.md). The formats are Doom-engine MUS, Miles XMIDI and Organya, plus MIDI files that carry only a clock. They come from inside WADs, The Elder Scrolls: Arena's BSA archive, or a Windows executable's resources. Every pitch is the composer's. What has to be recovered is the beat: several of these formats keep only a clock, so the notes are put on a beat grid, and how well each piece sits on it is measured and stated in its header.

These tools were used on 106 pieces from five games (freeware, shareware and a demo) in Studio Quire's corpus-composing project (November 2026), where a model read real music as text before composing. This is an account of how they work, what was measured, and what went wrong. The console route (Super Famicom, PlayStation, DS through VGMTrans) is in [`../game-console/`](../game-console/).

## How a score is made

`pc_score.py <file> <out dir> [--entry NAME]` runs these steps.

1. **Read the data** (`pc_containers.py`, `pc_formats.py`). A container is opened as data, never run: a WAD lump, a file in Arena's `GLOBAL.BSA`, or a named resource in an `.exe` (Organya songs sit in their game's executable as `ORG` resources). The music is read into notes on the format's own clock:
   - **MUS**: the Doom engine's compact MIDI, on a 140 Hz clock with no tempo and no meter at all.
   - **XMIDI**: Miles Sound System's format, on a 120 Hz clock. Miles' converter kept the original sequence's tempo and time-signature events, so the beats can be rebuilt.
   - **Organya**: Daisuke Amaya's tracker format for Cave Story. A step clock with the beat and bar written in the file. Pitch is Organya's key + 24 (key 36 plays at 262 Hz, middle C). Drums are mapped from Organya's drum numbers to kick, snare, tom, hat and cymbal.
   - **Clock-only MIDI**: a standard MIDI file whose tempo carries no beat. In the project these were an open re-implementation's conversions of a game's HMI music: 192 ticks a beat at a nominal 37.37 BPM, really a ~119.6 Hz clock. There is no HMI reader here; HMI files went through that conversion.
2. **Find the grid** (`pc_grid.py`), in one of three ways:
   - **Stated** (Organya): the file's steps a beat and beats a bar. Beats of three or six steps are written in compound time (6/8, 12/8).
   - **From the tempo map** (XMIDI): beats follow from the file's own tempo events. The converter rounded every event to its clock, so each tempo change is put back on its nearest sixteenth, and the start is nudged by up to three ticks to put the most onsets on the grid.
   - **By search** (MUS, clock-only MIDI): the beat length and phase that put the most onsets on a sixteenth grid. The beat found may be a half or a third of the one to write, so its relatives between 75 and 185 BPM are compared, and near ties go to the one closest to 120. Where a stretch then fits badly, it's searched again by itself and gets its own tempo. Which beat is "one", and whether a bar has three or four beats, is guessed from accents: low notes, kicks and crashes, long notes. `--beat`, `--meter` and `--downbeat` override the guesses.
3. **Measure** how well it sits (`pc_grid.measure`). Each onset is checked against the nearest sixteenth, else sixteenth triplet, else 32nd or 64th, with one tick of the file's clock as tolerance (7-8 ms). The header gives those shares, the share that's off, and the share a random onset would land on a sixteenth by chance (8-30%). A sequenced piece sits within the clock's rounding; a passage played in by hand scatters by tens of milliseconds and counts as off.
4. **Score.** The notes are written as a MIDI file at 480 ticks a beat and scored by `../midi/midi_score.py` with `shift: 0`. Where the file marks a loop (XMIDI's loop controller, Organya's loop end), the piece is cut at the loop's end, so you get the intro and one pass of the loop; `--whole` keeps the rest.

The output folder gets `score.txt`, `notes.json`, `song.mid` (the gridded MIDI) and `measure.json` (the grid and the measurement). A piece takes about a second.

A MIDI file whose beat is sound needs none of this: score it with `../midi/midi_score.py` directly. Any `.mid` given to `pc_score.py` is treated as clock-only and its grid searched.

## How far it can be trusted (measured November 2026)

- **Organya: exact.** The composer entered every note on his own grid in his own tracker, and the file is what he entered: 100% on the grid by construction (37 pieces), beat and bar as he set them. Pitch has one catch: a few of Organya's 100 single-cycle waveforms hold two or more cycles and sound an octave or more above the written note, so a track's register can read low. Tracks are named by waveform number (`wave92`), which says nothing about the instrument.
- **XMIDI with its tempo map: the composer's sequence, close to exact.** Median 99% of a piece's onsets sat within a tick of the grid; 25 of 27 pieces had 87% or more. The rest is the composer's own hand: two pieces with a middle section played in without the grid (34% and 26% off), and harp glissandi and the like in three more (11-12%). A score shows such notes at their real place, in fractions of a sixteenth.
- **MUS: the notes exact, the bar lines a guess.** The MIDI-to-MUS conversion kept notes, volumes and controllers but dropped tempo and meter. The search landed on sequencer round numbers (120, 130 or 140 BPM for 15 of 20 pieces), with 88-99% of onsets on the grid (median 97%, against 11-17% by chance). The ones off are grace notes, strums and rolls. Positions within the beat are solid; bar numbers and meter are provisional. One piece got a section of its own (opening at 120 BPM, then 144), another ended with a stretch read at half tempo, and two had a short section re-phased.
- **Clock-only MIDI (HMI by way of a conversion): pitches exact, half the pieces gridded.** An earlier survey had called these files unquantised performances. Measured, it's a mix: 36 of 73 fit a recovered grid with at most 10% of onsets off, most of them 95% or better. The other 37 don't fit, for two reasons that weren't told apart. Some are played in: one piece's onset intervals spread over 80 distinct values, where a sequenced one used 33, with 14 of them covering 97% of its intervals. Others are sequenced but with tempo changes or triplet feels the search misses: one piece also exists in an earlier game's XMIDI, where its tempo map puts it on the grid throughout, yet the search leaves 16% of its onsets off.
- **A cross-check of two readers.** Eight pieces appear in two games: in one as XMIDI, read here, and in the other as HMI, converted independently by the open re-implementation. Paired note by note, they agreed on every note and pitch, with onsets within 2-7 ms (median) after one constant tempo scale of up to 1%. That supports both this XMIDI reader and that conversion.

## What went wrong, and what was done about it

- **A clock-only file looks like MIDI but has no beat.** Read at its nominal tempo (MUS's 140 Hz as 120 BPM at 70 ticks a beat, or the HMI conversions' 37.37 BPM), every note lands on a fractional position. The grid search and the measurement exist because of this, and the measurement says per piece whether a beat could be recovered.
- **Rounded tempo changes drifted.** A long run of tempo changes (a written-in rubato), each rounded to the clock, walked off the grid until each change was put back on its sixteenth.
- **One tempo didn't fit some pieces**, so badly fitting stretches get their own search. Two readings at one beat level can both be right (64th-note runs at 120 BPM, or triplets at 160); the search keeps the piece's main tempo.
- **Some MUS writers release a note by playing it at zero volume.** The reader treats that as a release.
- **`midi_score.py`'s automatic shift detection moved triplet-heavy pieces** by up to a sixteenth, so this route sets `shift: 0`: the MIDI it writes is already on its grid.
- **Game data holds duplicates and alternate versions.** One archive had a piece stored under another piece's name (the original survived only in its FM-card version), two other entries were copies of each other, and a sequel reused pieces from its predecessor. Separate FM-synth versions (for AdLib cards) are different arrangements. Compare entries before treating them as distinct pieces, and prefer the General MIDI version.
- **The HMI half that didn't fit** is left as it is. A search that handles tempo changes and triplet feels might grid more of it, and would need to tell those pieces from the played-in ones.

## Files, and which to lift for what

| file | what it does |
| --- | --- |
| `pc_score.py` | the route: a file or container entry to a score; format sniffing, loop cut, header text |
| `pc_formats.py` | readers for MUS, XMIDI, Organya and clock-only MIDI into one plain form (notes, controls, meta events, clock rate); Organya's stated grid |
| `pc_grid.py` | the grid from a tempo map, the grid by search, the on-grid measurement, and a small MIDI writer |
| `pc_containers.py` | WAD, Arena's BSA, and PE (.exe) resources: list, look up, extract |
| `selftest.py` | builds a small MUS and Organya file in code and checks the route gives them back exactly |

- To read MUS, XMIDI or Organya into notes: `pc_formats.py` alone (standard library only).
- To put any clock-only note stream on a beat grid and say how well it fits: `pc_grid.py` (numpy). It takes the plain form `pc_formats.py` returns, so another format only needs a reader that produces it.
- To get music out of WADs, Arena's BSA or an `.exe`: `pc_containers.py` alone.

## Usage

```
# what's in a container
python -I pc_containers.py GAME.WAD --match "^MUS_|^D_"
python -I pc_containers.py Game.exe                    # an .exe is read for ORG resources by default
python -I pc_containers.py GLOBAL.BSA --match "XMI$"

# a MUS lump (grid by search), an XMIDI file in Arena's BSA (grid from its tempo map), an Organya resource (stated grid)
python -I pc_score.py GAME.WAD out/level1 --entry MUS_E1M1
python -I pc_score.py GLOBAL.BSA out/menu --entry SONG.XMI
python -I pc_score.py Game.exe out/theme --entry THEME

# loose files: the format is found from the first bytes
python -I pc_score.py theme.org out/theme
python -I pc_score.py converted.mid out/field            # clock-only MIDI: grid by search

# when the guesses are wrong: three beats a bar, beat 2 is "one", one tempo throughout
python -I pc_score.py GAME.WAD out/level1 --entry MUS_E1M1 --meter 3 --downbeat 1 --no-segments

# no game data needed
python -I selftest.py
```

`--title`, `--slug`, `--label` and `--about` (a sentence put before the generated description, e.g. the composer and game) set the header. Every script takes `--help`.

## Dependencies

Python 3.14 with numpy 2.3.5 (the version used), and `../midi/midi_score.py` and `midilib.py` from this repo. `pc_formats.py` and `pc_containers.py` need only the standard library (apart from `smf()`, which reads through `midilib.py`). No outside programs, and no game data in this repo.

## Tested in this form

After being made standalone, the route was run on game files (not included): one MUS track, a second MUS track that gets several tempo sections, an Organya song, an XMIDI piece and a clock-only MIDI conversion. Each score's notes came out exactly as in the project's original output; only the header's description lines differ, since they're now generated rather than written per piece. `selftest.py` passes.

Built by Claude Opus 5.5 agents for Studio Quire (November 2026); made standalone by Claude Opus 5.5 (December 2026).
