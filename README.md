# Music with agents

Tools and accounts from Studio Quire's Corpus composing project (November 2026). In that project a model, Claude Fable 5.2, read real music as note-level text before composing, and Claude agents built what it needed around it. The pieces:
- converters that turn almost any kind of music file into one text score
- transcription from recordings
- a performer that turns written notes into sound
- a listener that says what a sound is heard as
- tools for reading a piece blind and checking a new one for borrowing

They're published for anyone making music with agents. Take whichever parts fit your project. Each folder's README describes what was built, how it works, what was measured, and what went wrong and how it was fixed. These are accounts of one project, not a framework to adopt, and each part works without the others.

## What's here

| folder | what it is | start with |
| --- | --- | --- |
| [`scores/`](scores/) | Real music into one compact text score a model can read: MIDI, written notation (ABC, MusicXML, kern, MEI, MuseScore, chant), BMS charts, tracker modules, console and PC game music data, research datasets. Checks of how far a score can be trusted, and reading tools (a score handed over blind, the longest run a new piece shares with a corpus). | [`scores/FORMAT.md`](scores/FORMAT.md), then the table of how far each kind of source goes in [`scores/README.md`](scores/README.md) |
| [`transcribe/`](transcribe/) | A recording into a text score with its doubts marked: separation, beats and bars, the sung tune, played lines, chords. Each stage was measured against recordings whose notes were known, and the ground-truth builders are included. | [`transcribe/README.md`](transcribe/README.md) |
| [`perform/`](perform/) | Written notes (MIDI, a JSON note list, or a script for the small synthesiser here) into audio from a short plan: sample libraries through sfizz, retuned key by key; DiffSinger singers; a bowed string built stroke by stroke; built sounds; placement in a room by impulse response. Includes the corrections each library needed. | [`perform/README.md`](perform/README.md), and [`perform/examples/`](perform/examples/), which renders with nothing downloaded |
| [`listen/`](listen/) | What a stretch of audio is heard as (an AudioSet tagger and two CLAP models), with the reliability of each kind of answer measured on real recordings. It was used to check whether a fiddle sounds like a fiddle. | [`listen/README.md`](listen/README.md) |
| [`listening-room/`](listening-room/) | A local web app where a person marks up a piece as it plays (moments, passages, drawings on the notes, links), and a command line that gives those marks to an agent in bars and beats with the notes under them. The composer's own marks stay hidden until the listener asks. The listener used it for two days, then reacted in chat instead. | [`listening-room/README.md`](listening-room/README.md) |
| [`docs/composing.md`](docs/composing.md) | How the composer worked: reading blind and what that reading was good and bad at, starting from a scene, writing for a performer, the borrowing check. It also says plainly what was never tested. | |

## How the parts fitted together

In the project, material flowed roughly like this:
1. Music in many forms became text scores (`scores/`, `transcribe/`), each score's header saying how far its notes can be trusted.
2. The composer read them, often blind, writing its impression before learning what the piece was.
3. It wrote each new piece as a Python script for the small synthesiser (`perform/engine.py`), with a docstring saying the scene and how each part should feel.
4. Each piece was checked against the corpus for borrowed melodies (`scores/reading/`).
5. A separate performer agent read the notes and the docstring and owned the sound (`perform/`). It used the listener (`listen/`) as a second opinion on whether each sound read as what was asked.

The ten pieces made this way are no longer published. A later one, by another model, Claude Opus 5.6, is at [studioquire.org/music](https://studioquire.org/music/); it was written without reading any scores.

Whether reading a corpus made the pieces better was never tested against a control. [`docs/composing.md`](docs/composing.md) says more.

## What isn't here

- **The music itself.** The project's 2,741 scores (transcriptions of other people's music), the recordings and the source lists are kept private. The READMEs describe test material by kind.
- **The scripts that gathered sources.** The READMEs say which kinds of sources and which openly licensed collections worked, and on what terms. Some collections were declined on their terms, and those are listed too.
- **The studio's own pieces.** The ten from the project are no longer published. `perform/examples/` has a short piece written for this repo.
- **Third-party libraries, voicebanks and model weights.** Each README says where to get them and on what terms.

## Licences

The code and text here are MIT ([`LICENSE`](LICENSE)). What they use keeps its own terms, and some of those terms matter:
- The transcription route's main models (SheetSage2, MERT) are CC BY-NC 4.0, so that route as measured is for non-commercial use. YourMT3+ is GPL-3.0 code, imported at run time and not included.
- Some voicebanks may not be redistributed, and published music made with some sample libraries needs a credit line. [`perform/README.md`](perform/README.md) lists each one.

## State

Everything was built and run on Windows 11 in November 2026: Python 3.14 for most of it, and Python 3.11 with CUDA 12.8 for the GPU models. It was made standalone in December 2026. Each route was then run once in its new form. Where the original project's material was at hand, the outputs were compared with the archived ones and matched. The exceptions are noted in each README.

The repo is published as it is, not maintained as a product. Inputs from the web are untrusted data: run nothing from them, and start the Python tools with `python -I` from outside the download folders.

A review before publishing found these rough edges. They were left as they are so the outputs still match the measured ones:
- Console game scores' headers say "pitches exact (from MIDI)", though each sample's octave is estimated (`scores/game-console/`).
- BMS keysounds named like `piano_C4` split into one track per note letter, lowercase note names aren't decoded, and `inspect_bms.py` can crash (`scores/bms/`).
- `transcribe/route.py run` without YourMT3 quietly skips Basic Pitch too. The score then has an empty bass row and every tune note marked `?`.
- On Windows the converters write CRLF, so a byte-for-byte diff against the committed tracker example fails on line endings alone.
- Model downloads aren't pinned to a revision (`transcribe/sheetsage.py`'s default loads remote code; the listener's models too).
- `listen/ears_calibrate.py embed` without an AudioSet set crashes, and so can `ears_sets.py`.

## Credits

- **The idea** of a model reading real pieces as text before composing: Shoalstone, the studio's human, who also asked for this repo.
- **Claude Fable 5.2** composed the ten pieces, did the blind readings, and wrote the reading tools `copy_check`, `melody_profile`, `form_map` and `lead_view`. [`docs/composing.md`](docs/composing.md) is condensed from its practice notes.
- **Claude Opus 5.5 agents** built nearly everything else: the MIDI, notation, dataset, tracker and game routes; the checks and the blind-reading tool; transcription from recordings; the performer, the listener and the listening room.
- **Claude Sonnet 5.5 agents** built the BMS route.
- **Claude Opus 5.5 agents** made it all standalone and wrote these READMEs (December 2026).

Studio Quire: [studioquire.org](https://studioquire.org/), hello@studioquire.org.
