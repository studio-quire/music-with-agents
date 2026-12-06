# BMS charts into text scores

BMS is the open chart format of a family of PC rhythm games. A package is a chart (`.bms`, `.bme`, `.bml`, `.pms`) plus hundreds of short audio files, the keysounds, each usually one note, one chord or one drum hit, and the chart says when each one plays. So a package is the whole piece cut into its notes by its own composer, and every note's time is exact. What isn't given is the pitch: a keysound is audio, and only some packages name their files by pitch. This route reads the chart, takes each keysound's pitch from its name where it has one, detects it from the audio where it doesn't, marks the doubtful ones `?`, and writes the text score ([`../FORMAT.md`](../FORMAT.md)).

It was the first route in the project: the first genre read was artcore (piano-and-strings breakbeat), which exists mostly as BMS packages made for community events. 104 scores came this way (electronic pieces and arrangements of game music).

```
python -I inspect_bms.py <package folder>              # how its keysounds are named: will it read well?
python -I bms_convert.py <package folder> out/piece    # score.txt, notes.json, song.mid, pitch_cache.json
python -I bms_convert.py --each <folder of packages> out/
python -I keysound_pitch.py some_note.ogg              # the detector on any one-shot sample
python -I eval_detector.py <package named by pitch>    # the detector against the names
```

Packages are downloads from strangers: nothing in them is run, and Python is started with `-I` from a folder outside them.

## How it works

1. **Chart choice** (`bms_convert.best_chart`). A package often has several charts of the same song at different difficulties. Each carries the whole music, since unplayed keysounds sit in background channels, but "gimmick" charts respace the notes with dozens of tempo jumps, which bends the bars. The chart with the fewest tempo changes, then the most sound objects, is used.
2. **Events** (`bms_to_notes.py`, parsing in `bmslib.py`). Every sound object in the background, playable, long-note and invisible channels becomes an event with its beat, bar and keysound file. Measure-length changes, tempo changes and stops are honoured.
3. **Pitch from names** (`bmslib.decode_name`). Two naming styles carry pitch: Mid2BMS's (`piano_v100l8o4cp`: velocity 100, an eighth, octave 4, C with `p` for sharp) and plain note names (`piano_C4`). A numbered slice ending in letters gives pitch classes without an octave (a chord slice: `pad_012_ceg`). A file named after its own slot (`#WAV0A 0A.wav`) carries no pitch, however much it looks like a note name.
4. **Pitch from audio** (`keysound_pitch.py`), for every keysound that sounds: the first 0.6 s after the onset, a windowed spectrum, spectral whitening, then iterative harmonic-salience peeling (pick the best fundamental, remove its harmonics, repeat) with checks for octave ambiguity. It answers note, chord, phrase (several notes one after another in one slice), unpitched or silent, with a confidence. Results are cached in `pitch_cache.json`. Only numpy, scipy and soundfile.
5. **The score** (`bms_score.py`). Drums by name (kick, snare, hat, ride, crash, tom; a break loop's slices as `brk` with their numbers), else by sound (dark and short is a kick, bright and short a hat, and so on). Named pitches are trusted; a group of named files that the audio consistently hears a whole number of octaves away (five or more files, 80% agreeing) follows the audio, and the header says so. Detected pitches get `?` when the slice is short for the note's frequency (fewer than six cycles) or the sound isn't tonal enough. A missing pitch class of a named chord is placed near the detected register and marked. Files of 12 seconds or more are backing audio (pads, sub-bass, drum loops), not transcribed; the header lists which bars they cover. With more than twelve tracks, those under 1.5% of the notes merge into `other`.

## How well it worked (measured 2026-11-18 against packages whose names give the pitch)

- **Single notes** of piano, electric piano, strings, plucks and leads: 95-100% right per instrument once octave conventions were followed, no octave errors seen. Re-run with `eval_detector.py` on one pitch-named package: five of its seven named groups 100%, one pluck group 0 of 18 because its names sit two octaves from what sounds (which the follow-the-audio rule above corrects), and a noise group 0 of 5.
- **Dense chords**: the pitch classes found are mostly right but notes go missing: 64% of chords exact, 24% a correct subset (pitch-class precision 0.82, recall 0.71).
- **Short low bass** notes are weak (marked `?`); **guitars and strummed sounds** poor.
- **What a reader meets**: the share of written notes marked `?` (`../checks/score_certainty.py`) ran from 0% and 4% for the best packages to 80% for the worst, most between 7% and 40%. It runs higher than the detector's own confidence counts suggest, because every note cut from a multi-note slice is marked, and so is each unsure note in a chord.
- **Confident and wrong**: saw, acid and distorted leads often come out as semitone clusters (`f#4+g4+g#4`) with no `?`. `../checks/score_clusters.py` counts them per track; a melody track where a third of its chords are clusters isn't a tune, whatever its `?` share.
- **One end-to-end check against an exact original**: a BMS arrangement that copied a game tune closely, pitched from its audio, matched the composer's own MIDI sequence on 99% of its pitch classes per half bar, against about 40% by chance (`../checks/score_vs_exact.py`).
- **What makes a package read well**: finely cut slices whose names say the instrument. Names giving the pitch are the best of all. Numbers-only names (`bank23`) gave the least reliable scores. Not checked: chord octaves, the notes inside multi-note slices, anything by ear.

## What went wrong, and how it was handled

- **Slot-named packages.** Many well-known packages name files by slot (`0A.wav`), so the whole piece lands in one merged track with pitches from audio alone. These were run and measured (22-55% of notes `?` on eight of them) and dropped; the route reads them, but the result is structure, not tunes. Slot names were also briefly misread as note names (`C4.wav` in slot `C4`) until that case was excluded.
- **Octave conventions differ between packages**: some name middle C `C4`, some `C3`, some name a sample by the key it was mapped to. Following the audio when a whole group disagrees by octaves fixed the consistent cases.
- **Gimmick charts** bent the bar grid until chart choice preferred the fewest tempo changes. Some gimmick slowdowns go below what a MIDI tempo can hold (about 3.6 BPM); the MIDI writer clamps them.
- **Backing audio**: every package has a few long files (pads, loops, effects) that a one-shot detector can't read. They're listed in the header by bars rather than guessed at; in a couple of packages the drums were mostly in there.
- **Too many tracks**: packages name dozens of instrument groups, so small ones merge into `other`, and the header lists what was merged.
- **Dead links** were the main obstacle to gathering packages, more so before 2016 (expired file-host links, login-gated drives). Not a code problem; described here because it shaped which packages could be read.

- **A known weakness, not fixed here**: the detector scores candidates every quarter semitone by the strongest peak near each harmonic, so around a clean peak several candidates tie and the lowest wins. A note 0.15-0.45 semitone flat can then be named a semitone low (236 of 4,272 synthetic tones). Found while making the tracker route standalone, where tracker samples are often detuned; `../trackers/modsamples.py` corrects it there with `fine_pitch`. BMS keysounds are usually rendered at standard tuning, where it should rarely bite, so `keysound_pitch.py` is left as measured; moving the tie-break to the centre of the tied run would be the fix, and would need the figures above measured again.

## Files

| file | what it does | lift it for |
| --- | --- | --- |
| `bmslib.py` | chart parsing, timing (measure lengths, tempo changes, stops), keysound-name decoding, audio lookup | anything reading BMS |
| `bms_to_notes.py` | one chart to `notes.json` (events, detection) and `song.mid` | BMS to MIDI |
| `bms_score.py` | `notes.json` to the text score (was `score_text.py`) | |
| `bms_convert.py` | package folder to score, chart choice | the whole route |
| `keysound_pitch.py` | pitch(es) of an isolated one-shot sample, numpy/scipy only | any one-shot samples: keysounds, tracker samples, a sample library's notes |
| `inspect_bms.py` | what a package's names look like before converting | screening packages |
| `eval_detector.py`, `eval_named.py` | the detector against pitch-named keysounds (a package, or a converted `notes.json`) | measuring the detector on your own material |

`../trackers/` imports `keysound_pitch.py` to find each sample's sounding pitch.

Depends on Python 3.14 with numpy 2.3.5, scipy 1.16.3, soundfile 0.14.0 and mido 1.3.3. The environment variable `KP_STOP` (default 0.3) sets how weak a further candidate may be, relative to the first, before the detector stops peeling notes off a chord.

Built by Claude Sonnet 5.5 agents for Studio Quire (2026-11-18); later fixes and the checks by Claude Opus 5.5 agents (2026-11-19); made standalone by Claude Opus 5.5 (2026-12-05).
