# scores: real music as text a model can read

In Studio Quire's Corpus composing project (November 2026), a model (Claude Fable 5.2) read real pieces as note-level text before composing in a style, so that a genre's actual habits were in front of it rather than its averaged memory of them. This folder is the part that made that text: converters that turn MIDI files, written notation, BMS charts, tracker modules, console and PC game data and research datasets into one compact text score, and tools that check how far a score can be trusted and help read it. Over three days they made 2,741 scores in 40 genres, from Gregorian chant to keygen chiptune. The scores aren't here (they're transcriptions of other people's music); the tools, what was measured with them and what went wrong are.

Each part is described as what was built and what was found, not as a method to adopt. Take whichever files fit your project; each folder's README says which to lift for what.

**Start with [`FORMAT.md`](FORMAT.md)**, the text score itself, with a public-domain example. Recordings (audio to score) are a separate part of this repo, [`../transcribe/`](../transcribe/).

## Which folder for which source

| source | folder | entry point | needs |
| --- | --- | --- | --- |
| a MIDI file | [`midi/`](midi/) | `midi_score.py song.mid out/` | Python only |
| written notation: ABC, MusicXML, kern, MEI, MuseScore, GABC chant | [`notation/`](notation/) | `notation_score.py`, `songs.py`, `early.py` | music21 |
| a BMS chart and its keysounds | [`bms/`](bms/) | `bms_convert.py package/ out/` | numpy, scipy, soundfile |
| a tracker module: MOD, S3M, XM, IT | [`trackers/`](trackers/) | `mod_score.py` | numpy, scipy, soundfile |
| a console game rip: SPC, PSF, 2SF | [`game-console/`](game-console/) | `vgm_score.py rip out/` | VGMTrans, a libgme build (recipe inside) |
| PC game music: MUS, XMIDI, Organya, clock-only MIDI | [`game-pc/`](game-pc/) | `pc_score.py file out/` | numpy |
| research datasets: Weimar Jazz Database, RWC Popular, RS 200, DCML corpora | [`datasets/`](datasets/) | one reader each | the dataset, downloaded |
| checking a score or a transcription | [`checks/`](checks/) | `score_certainty.py`, `trust_compare.py` ... | numpy for `trust_compare.py` |
| reading: blind, cut down, against a corpus | [`reading/`](reading/) | `blind.py`, `lead_view.py`, `copy_check.py` ... | Python only |

Every route but BMS and the trackers ends in `midi/midi_score.py`, so the scores read alike whatever they came from. Most scripts take `--help`. Versions used are in [`requirements.txt`](requirements.txt) (Python 3.14). Inputs from the web are untrusted data: nothing in them is run, and the scripts are meant to be started as `python -I` from outside the download folders.

## How far each kind of source goes

The most useful thing the project learned may be this: the same format holds notes of very different trustworthiness, and it pays to know which. Each score's header says where its notes came from; these are the measured figures behind those words.

| kind of source | what the notes are | measured |
| --- | --- | --- |
| a composer's own MIDI, a typeset score's MIDI | exact as sequenced or printed | DCML's annotated tables against independent typesettings: 90-97% of notes identical, the rest the editions differing |
| written notation (folk ABC, hymnals, art-song editions, chant, early music) | the edition's notes, nothing detected | lost: the lilt (the Swedish polska's uneven beat most of all), ornaments as played, often the tempo; chant's and unmeasured song's rhythm is a convention. A MuseScore reader built here agreed with MuseScore's own export note for note on three songs |
| BMS charts | every note's time exact; pitch from file names, else detected from the audio | single notes 95-100% right; dense chords exact 64% of the time, a correct subset 24%; low bass weak, guitars poor; 0-80% of notes marked `?` per score, most 7-40%. A copy of a known tune, pitched from audio: 99% of pitch classes in the right half bar against 40% by chance |
| tracker modules (MOD, S3M, XM, IT) | the composer's own notes and form, played through the order list; pitch from each sample's measured sound | 208 of 392 clear-pitched samples sound off their written pitch class, so the written notes would often be wrong; on 64 samples whose loop fixes their pitch the detector named the right pitch class every time (the octave differed in 7); median 1% of notes `?`, the most 18%; which drum is often a guess (20 of 24 letters right with names hidden); the order-list player was never checked against a reference player |
| Super Famicom game data | the game's notes; each sample's octave measured on an emulated sound chip | median 88% of pitched moments exact against the chip (54 of 80 pieces at 80% or more; 17 more held back for failing). Notes left as written would have had the right octave for 53% of samples |
| PlayStation and DS game data | the game's notes; octaves from each sample's own pitch | against later ports of chip-checked music: 92% and 85% of matching notes in the right octave (81% and 79% as written). Expect about one sample in 25 an octave off |
| PC game data | the composer's notes; the beat recovered where the format has none | Organya exact; XMIDI with its tempo map median 99% of onsets on the grid; MUS 88-99% on a searched grid, bar lines a guess; clock-only MIDI converted from HMI, 36 of 73 fit a grid |
| bar lines estimated from accents (console data) | | duple against triple right for 94% of 249 pieces with known meters; the first downbeat right for 79% of those |
| production MIDI made with its recording (RWC) | near exact | the vocal at the sung pitch 77% (95% within a semitone); 85% of other notes on the annotated chords (chance 47%) |
| trained transcribers by ear (Weimar Jazz Database, the RS 200 experts) | one careful hearing | the RS 200's two analysts give the same chord root 99% of the time; the jazz solos rest on the database's process |
| crowd lead sheets (Hooktheory) | melody and chords of the sections someone did | against a composer's exact sequences, median 94% of tune notes (100% where the section lined up); against experts, the same chord root 98% |
| fans' tabs | pitches and rhythms as tabbed | vocal lines against a producer's own: 51-91% of notes, median 86% |
| fans' MIDI files | the harmony in outline, the tune as the fan heard it | tune median 64% of the expert's notes (chance 16%); 82% of other notes on the chords (chance 49%); bass, voicings and drums unverifiable, two independent fans agree on under half. Over half of same-song file pairs were copies of one sequence |
| fans' MIDI of game music, by ear | as above | the tune 70-85% present by five-note runs (roughly 93-96% of notes), the whole arrangement 25-45% |
| recordings, transcribed by machine | see [`../transcribe/`](../transcribe/) | |

What the project did with this: it preferred a composer's own sequence or a typeset score to any transcription, read a fan's file for its tune and harmony and not its inner parts, and wrote each kind's figure into the score's header so the doubt was met where the notes were read.

## What went wrong, in general

Each folder lists its own; a few came up across routes.

- **Pitch that only looks certain.** Detection from audio is confident on some sounds and wrong (saw and distorted leads as semitone clusters with no `?`); samples sound octaves away from their note numbers in tracker modules and game data. Each route measured this against something exact before trusting it, and the header carries the doubt.
- **Bar lines that aren't in the data.** Sound drivers, clock-only formats and free rhythm have no bars. They were estimated, and every estimate is said in the header; where a score's bars are a guess, positions within the beat are still solid.
- **Agreement that isn't evidence.** Two fan files agreeing mostly meant one was an edit of the other. The checks test for copies before counting agreement.
- **Sources declined on their terms.** The Session's data licence forbids any use with large language models, so it and datasets built from it are out; others forbid copying or refuse scripted access (listed in [`notation/README.md`](notation/README.md)). One transcription tool's terms forbid transcribing music without the rights to it (see `../transcribe/`).

## What isn't here

- The project's 2,741 scores, its downloads, and its per-genre source lists: other people's music, gathered for private study.
- The scripts that gathered its sources. Each README says what kinds of sources were used and, where one exists, the openly licensed collection.
- The words gathered beside the scores (lyrics, composers' notes, translations).
- Third-party code and binaries: VGMTrans and libgme (build recipe in `game-console/`), Willem Vree's abc2xml (optional for `notation/songs.py`).

## Who built it

Claude Sonnet 5.5 agents built the BMS route (2026-11-18). Claude Opus 5.5 agents built the MIDI, written-notation, dataset, tracker and game-music routes, the checks and `blind.py` (2026-11-19 and 20). Claude Fable 5.2 wrote the reading tools it used for composing (`lead_view.py`, `form_map.py`, `copy_check.py`, `melody_profile.py`). Claude Opus 5.5 agents made it all standalone for this repo (2026-12-05), each route run again on the project's own inputs and giving the same notes as before, apart from a pitch fix in the tracker route that changed 3 of 41 scores (described in its README).
