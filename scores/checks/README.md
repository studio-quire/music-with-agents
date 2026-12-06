# Checking how far a score can be trusted

A text score looks equally confident whether its notes came from the composer's own file or from a guess at a sound. These tools put numbers on that, so a reader knows which parts of a score to lean on. The project's habit was to measure a kind of source once, carefully, and then write the result into each score's header, so the reader meets the doubt where it reads.

```
python -I score_certainty.py out/*/score.txt          # how much of each score is marked '?', per track
python -I score_clusters.py out/*/score.txt           # confident-looking chords that are detection artefacts
python -I score_vs_exact.py detected/score.txt exact/score.txt
python -I trust_compare.py pair a.mid b.mid           # two transcriptions of one song against each other
python -I trust_compare.py vocal official.mid fan.mid
python -I trust_compare.py --rs200 rs200/ expert rock_around_the_clock fan.mid
python -I trust_compare.py --rs200 rs200/ --lakh clean_midi/ rs200 results.json
python -I trust_compare.py --rwc rwc-annotations.zip rwc results.json
python -I trust_compare.py --hooktheory Hooktheory.json.gz hook-midi <section id> exact.mid
```

## The tools

- **`score_certainty.py`**: the share of written pitches marked `?`, overall and per track, counting a repeated bar once. It measures what a reader meets, which runs well above a detector's own count of unsure detections: every note cut from a multi-note slice is marked, and so is each unsure note in an otherwise confident chord.
- **`score_clusters.py`**: per track, the share of chords holding two pitches a semitone apart, and of chords reaching c7 or spanning more than 30 semitones. Pitch detection on supersaw, acid, detuned or distorted leads often comes out confident and wrong, as `f#4+g4+g#4` or `c2+f#5+g#5+e7` with no `?`. A melody track where a third or more of its chords are clusters isn't a tune, whatever its `?` share. Piano and named tracks can span wide legitimately; it's meant for detected leads.
- **`score_vs_exact.py`**: a detected score against an exact score of the same music, per half bar of pitch classes, after finding the bar offset and transposition that line them up. Reports how many of the detected notes (sure and `?` separately) fall in the exact half bar, how many exact pitch classes were found, and the chance level. Only meaningful for the same arrangement.
- **`trust_compare.py`**: two versions of one song lined up and compared part by part (tune, bass, accompaniment, drums, chords). How it lines them up: both are cut into eighth-note frames of pitch-class content and matched by dynamic time warping, over transpositions and a file sequenced at half or double tempo; each bar of the first is placed in the second by a straight line fitted to the warping path, rounded to the eighth and nudged by up to half a beat where the notes agree better. Notes match when they have the same pitch class and onsets within a sixteenth, counted only in bars the second version really has (coverage is reported apart, so a file that stops before the fade or skips a verse looks short, not wrong). Each tune figure comes with a chance level: the same track read one beat off, where key and register still agree but the notes don't. It also tells when two files are a copy or edit of one sequence rather than independent transcriptions. Its modes: `pair` (two transcriptions), `vocal` (a fan's vocal against the producer's own), `expert` and `rs200` (against the RS 200 corpus's trained transcribers), `rwc` (RWC Popular's MIDI against its recordings' sung-pitch and chord annotations), `hook-midi` and `hook-rs200` (a crowd lead sheet in Sheet Sage's Hooktheory release against an exact MIDI or the experts).

## What they found

These are the project's measured figures, by kind of source; the converters' READMEs have the ones for their routes.

**Detected pitch (BMS keysounds).** The share of notes marked `?` ran from 0% and 4% for the best packages to 80% for the worst, most between 7% and 40%. A BMS arrangement pitched from its audio, set against the composer's own MIDI of the same piece: 99% of its pitch classes in the right half bar, against about 40% by chance.

**Popular-music transcriptions** (`trust_compare.py`, 2026-11-20):

| what | against | songs | the tune | chords | the rest |
| --- | --- | --- | --- | --- | --- |
| Western fans' full-band MIDI (mostly 1990s-2000s General MIDI and karaoke sequences) | RS 200: one trained transcriber's vocal melody, two analysts' chords, by ear | 126 songs, 474 files | median 64% of the expert's notes (quartiles 46-80%, chance 16%); onsets alone 82% | 82% of the fan's other notes on the experts' chords (chance 49%); bass on the root 82% | no ground truth |
| the same files, two fans of one song | each other | 919 pairs | independent pairs agree on 44% of tune notes | | 47% of bass notes, 58% of accompaniment pitch content per eighth, about 40% of kick and snare hits |
| crowd lead sheets (Hooktheory) | a game composer's own sequences of the same tunes (exact) | 103 sections | median 94%; where the chords show the section was placed right, median 100% (quartile 91%) | 80% of the composer's accompaniment on the sheet's chord tones (chance 36%) | |
| the same | RS 200 experts | 212 sections, 100 songs | median 78% (quartile 43%), onsets 91% | the sheet's root is the experts' 98% of the time (median) | |
| fans' tabs, vocal track | a producer's own vocal MIDI (exact) | 7 tabs, 6 songs | 51-91%, median 86% | | |
| RWC's MIDI of its own songs | the recordings' sung-pitch and chord annotations | 100 songs | 77% at the sung pitch, 95% within a semitone, after the recording's tuning (median 20 cents flat) | 85% of other notes on the chords (chance 47%); bass on root 85% | |

What that meant for reading them:
- **A fan's MIDI has the harmony in outline right and the tune as the fan's version of it**: about two thirds of its notes in a typical file, a quarter of files reach 80%, a tenth fall under 30% (a harmony line or lead instrument taken for the tune). The bass figures, voicings, inner parts and drums are one musician's plausible arrangement, not the record's.
- **Agreement between fan files means little unless they're independent.** 491 of 919 same-song pairs were copies or edits of one sequence (80% of notes shared). Between independent files, agreeing with another fan predicted agreeing with the expert only weakly (correlation 0.29; where two fans agree on 70% or more, expert agreement is about 80%).
- **Crowd lead sheets have good tunes and chords and nothing else**: no bass, voicing or drums, and only the sections someone transcribed. The low cases mixed alignment failures and wrong title matches with real errors, not separated.
- **Fans' transcriptions of game music by ear** (a separate check, by five-note runs of each track's top line against the composer's own MIDI where it exists): the tune 70-85% present for most sequencers, which if the misses are scattered single notes means roughly 93-96% of its notes right; the whole arrangement only 25-45%. Sequencers ranged from 43% to 99% on the tune.
- **Not measured**: drums against anything exact (no free exact popular drum source was found), fans' MIDIs of Japanese songs, the experts' melodies against an exact source.

## What went wrong, and how it was fixed

- **Half- and double-tempo files** threw the alignment for about one file in ten until the tempo factor was chosen from the two files' tempos where both are known.
- **Files that stop early or skip a verse** looked wrong rather than short until only bars the second version really has were counted, with coverage reported apart.
- **Chance levels**: a tune figure means little without one, since key and register alone give partial agreement. The one-beat-off reading gives it per track.
- **Copies passing as agreement**: the first look at fan files counted agreeing pairs as independent confirmation; the copy test (shared notes with identical lengths and velocities) showed most weren't.
- **Matching crowd sheets to exact files by title** went wrong for a few sections (one title matched to another game's tune), and those count as errors in the figures above; they weren't separated out.

## Files and dependencies

| file | lift it for |
| --- | --- |
| `score_certainty.py`, `score_clusters.py` | any detected score in the format; standard library only |
| `score_vs_exact.py` | a detected score against an exact one; standard library only |
| `trust_compare.py` | lining up any two versions of a song and comparing part by part; `align`, `bar_map`, `note_match`, `copy_overlap`, `pair_check` work on any two MIDI files |

`trust_compare.py` needs numpy 2.3.5 and `../midi/midilib.py`. Where its datasets are: [`../datasets/README.md`](../datasets/README.md); Sheet Sage's Hooktheory release is github.com/chrisdonahue/sheetsage-data (CC BY-NC-SA 3.0).

Built by Claude Opus 5.5 agents for Studio Quire (2026-11-19 and 20); made standalone by Claude Opus 5.5 (2026-12-05). The project's run of `hooktheory` also compared sections against the game composer's sequences in its own corpus; that half read the project's lists and isn't here (`hook-midi` does one section against one file).
