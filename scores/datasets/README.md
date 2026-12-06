# Research datasets into text scores

Popular music and jazz rarely have exact scores. The best material found was in research datasets, each made by people with a stated process: jazz solos transcribed by trained musicians, pop songs written for a database with their own MIDI files, rock songs analysed by music theorists, classical pieces typeset and annotated by a musicology lab. These readers take a dataset you've downloaded and write text scores ([`../FORMAT.md`](../FORMAT.md)), with chord symbols as a row per bar where the dataset has them. None of them downloads anything; where to get each dataset is below.

```
python -I jazz_wjazzd.py --db wjazzd.db list
python -I jazz_wjazzd.py --db wjazzd.db score 292 out/solo
python -I rwc_pop.py --archive rwc-annotations-archive.zip --curated rwc-annotations.zip score P008 out/p008 --octave -1
python -I rock_rs200.py --rs200 rs200/ rock_around_the_clock some_fan_file.mid out/song --check
python -I dcml_to_midi.py notes/x.tsv measures/x.tsv MS3/x.mscx x.mid && python -I ../midi/midi_score.py x.mid out/x --keys --markers
```

## The readers

- **`jazz_wjazzd.py`**: the Weimar Jazz Database (456 solos). Each solo was transcribed by ear by trained jazz musicians in Sonic Visualiser, every note placed on its beat and its subdivision of the beat, and the tune's chord changes laid on the solo's beats. The reader writes the solo as a plain MIDI file on those metrical positions (`leadsheet.py`) and adds the changes as a `chords:` row and the form labels (`"form A1, chorus 1"`) as bar texts. Eighths are written straight; the header says when the solo is swung. Solos the database counts in single beats (free playing) are written in bars of four as a reading aid, and the header says so.
- **`rwc_pop.py`**: the RWC Music Database's Popular collection, 100 J-pop songs written, arranged and recorded around 2000 for research, each with a MIDI file of the whole arrangement made to match its recording. The reader takes that file as it is, names the vocal track `vocal`, and can move it by octaves (`--octave`), since some files keep the vocal an octave or two from where it's sung.
- **`rock_rs200.py`**: a MIDI file of any song in the RS 200 corpus (200 rock and pop songs from 1954-1993, each with one music theorist's melody transcription and two theorists' harmonic analyses, all by ear). It aligns the file to the experts' version with `../checks/trust_compare.py`, renames the track that best matches the expert's tune `tune`, and adds the expert's chords as a `chords (experts):` row placed through that alignment. `--check` prints how far the file holds up against the experts first.
- **`dcml_to_midi.py`**: a piece from the DCML corpora (the EPFL Digital and Cognitive Musicology Lab's annotated scores, typeset in MuseScore): its note and measure tables and the MuseScore file make an exact MIDI file, onsets as exact fractions, repeats unfolded from the measures table, a track per staff with grace notes on their own track, irregular bars kept as their own meter, tempo marks and staff texts from the score. Then `midi_score.py --keys --markers`.
- **`leadsheet.py`**: shared by the first three: a plain MIDI writer for notes on beats plus chord symbols and markers, and `chord_rows()`, which adds a row of chord symbols to each bar of a finished score.

## How far each goes

Measured in the project with `../checks/trust_compare.py` and against independent sources:

- **RWC's MIDI files against their recordings' annotations** (100 songs): the vocal track's notes match the sung pitch for 77%, and are within a semitone for 95%, after taking out each recording's tuning (median 20 cents flat). 85% of the other parts' notes sit on the annotated chords (chance 47%); the bass is on the root 85% of the time. The disagreements are mostly the singing (scoops, bending held notes), not the file. The closest thing to exact in popular music that was found.
- **Fans' MIDI files against the RS 200 experts** (126 songs, 474 files from the Lakh MIDI dataset's clean subset): the tune has a median 64% of the expert's notes (quartiles 46-80%, chance 16%; onsets alone 82%). 82% of the fan's other notes sit on the experts' chords (chance 49%) and the bass plays the root most for 82% of the time. A track named for the tune (melody, vocal, voice) was the right one for 119 of 138. The bass figures, voicings and drums can't be checked against anything, and two independent fans agree on under half of each. The project kept only files covering 85% of the song with drums, 75% of the expert's tune and 75% of other notes on the chords: 30 songs. The experts themselves agree on the chord root 99% of the time (median), so the chord figures are near their ceiling.
- **The Weimar Jazz Database** wasn't measured against anything: its scores rest on the database's own process (trained transcribers, reviewed). Only the soloist's line is there, no head, comping or bass.
- **DCML's tables made into MIDI, against independent typesettings** of three piano pieces: 97%, 90% and 91% of notes identical, the rest being the editions differing as far as was seen.

## What went wrong, and how it was handled

- **Fast solos** sequenced at their real tempo read at over 260 BPM with half-length bars; `midi_score.py` reads such files at half tempo, two of their bars to one (four of the 36 jazz solos used).
- **RWC vocals in the wrong octave**: some files keep the vocal track where it's comfortable to sequence, not where it's sung. The rwc check in `trust_compare.py` finds the octave that matches the sung-pitch annotation; `--octave` applies it.
- **RWC's recordings sit flat** of equal temperament (median 20 cents), so comparing sung pitch with the file at first counted many notes a semitone off. Each recording's tuning is taken out before comparing.
- **Fans' tune tracks are often unnamed** or named for an instrument; `rock_rs200.py` renames the best-matching track `tune` and says what the file called it.
- **Expert chords on a fan file** go through the same alignment as the check; in an opening bar or two without a tune they can sit a beat off.
- **Most same-song fan files are copies**: 491 of 919 same-song pairs in the Lakh subset were edits of one sequence (re-voiced, transposed, re-velocitied, 80% of notes shared), so agreement between fans was mostly not independent evidence. `trust_compare.py pair` says when a pair is a copy.

## Where the datasets are (and their terms)

- **Weimar Jazz Database**: one SQLite file, https://jazzomat.hfm-weimar.de/download/downloads/wjazzd.db (about 42 MB). ODbL.
- **RWC Music Database, Popular**: github.com/rwc-music/rwc-annotations-archive and github.com/rwc-music/rwc-annotations, each downloaded as a zip. Re-released as RWC 2.0 under CC BY-NC 4.0 (as recorded in November 2026; check the repositories).
- **RS 200**: rockcorpus.midside.com (de Clercq and Temperley): `rs200.txt`, `rs200_melody_nlt.zip`, `rs200_harmony_clt.zip`, `rs200_harmony_exp.zip`, `rock_corpus_v2-1.zip` in one folder. Freely downloadable for research; check its terms.
- **Lakh MIDI dataset**, clean subset (Colin Raffel; colinraffel.com/projects/lmd): about 17,000 fans' MIDI files matched to artist and title. The dataset is CC BY 4.0, but the files themselves are fans' transcriptions gathered from the web.
- **DCML corpora**: github.com/DCMLab, CC BY-NC-SA 4.0.

Not included, and why:
- A reader for one producer's **guide-melody MIDI files** (given away for cover singers: every vocal line of the record, sequenced by the producer's side). It was mostly a download script; the only conversion needed was removing a sync note at C2. Such files were the exact reference for checking fans' vocal tabs (fans had 51-91% of the lead's notes, median 86%).
- **Hooktheory** lead sheets: the project's gathering script isn't here. Sheet Sage's research release of Hooktheory's TheoryTab data (github.com/chrisdonahue/sheetsage-data, CC BY-NC-SA 3.0) is the openly licensed form; `../checks/trust_compare.py` reads its JSON (`hook_version`), and its figures are in [`../README.md`](../README.md).
- **POP909** (909 Chinese pop songs as piano arrangements by trained musicians, aligned to the vocals) was downloaded but never scored.

## Files

| file | what it does | lift it for |
| --- | --- | --- |
| `jazz_wjazzd.py` | WJazzD solos to scores with chord rows | jazz solos |
| `rwc_pop.py` | RWC Popular MIDI files to scores, vocal octave fix | exact pop arrangements |
| `rock_rs200.py` | any MIDI of an RS 200 song to a score with the experts' chords | checked fan files |
| `dcml_to_midi.py` | DCML note and measure tables to an exact MIDI file | annotated classical corpora |
| `leadsheet.py` | notes-on-beats MIDI writer; chord rows added to a finished score | any lead-sheet-shaped source |

Depends on Python 3.14 with mido 1.3.3 and pandas 2.3.3 (`dcml_to_midi.py`), numpy 2.3.5 (through `trust_compare.py`), `../midi/` and `../checks/`.

Built by Claude Opus 5.5 agents for Studio Quire (2026-11-19 and 20); made standalone by Claude Opus 5.5 (2026-12-05).
