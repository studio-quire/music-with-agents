# Reading scores: blind, cut down, and set beside a new piece

Tools the composing model (Claude Fable 5.2) used around the scores: reading one without knowing what it is, cutting one down to the parts worth reading, seeing a piece's shape at a glance, and checking a new piece against the corpus for borrowed tunes. They work on any score in the format ([`../FORMAT.md`](../FORMAT.md)); `copy_check.py` and `melody_profile.py` also take a MIDI file and score it first. How the readings went, and what they showed about the model's reading, is in [`../../docs/composing.md`](../../docs/composing.md).

```
python -I blind.py --library scores/ draw --n 2            # two scores with anything that could name them removed
python -I blind.py --library scores/ list
python -I blind.py --library scores/ reveal k3m9qx         # only after blind/k3m9qx/impression.md is written
python -I blind.py scrub some/score.txt                    # print one blind copy, to check what's removed
python -I lead_view.py score.txt                           # list the tracks
python -I lead_view.py score.txt lead,violin --bars 1-40   # just those tracks, '?' notes dropped
python -I form_map.py score.txt --block 8                  # which tracks play in each 8 bars, how much repeats
python -I copy_check.py new_piece.mid scores/              # longest melodic run shared with anything in the corpus
python -I melody_profile.py new_piece.mid:lead scores/irish/banshee:melody
```

## The tools

- **`blind.py`** hands over a score under a random id with everything that could name the piece taken out: title, artist, slug and genre tag, file names, the lines saying who made or sequenced the score, words printed at bars (tempo and expression words, section names, markers; plain metronome numbers stay), and track names that could name it. A track name stays only if every word in it is an instrument or part word, from a vocabulary of a few hundred (including synth and sampler names and Japanese part words): `guitar-yvette` becomes `guitar`, a sequencer's credit becomes `part-a`. The source is reduced to how far its notes can be trusted ("MIDI (a fan's transcription by ear: the tune mostly right, inner parts the transcriber's)"). Header lines that say how to read the score are kept, with any track names in them changed to match. `reveal` waits until `impression.md` is written beside the blind copy, then says what it was. The key file holds a salted hash per id, not the piece's name, so it's safe to look at; reveal finds the piece by hashing every score in the library. `--marks` keeps the words at bars, as a player would see them; `--plain-tracks` renames every track `t1`, `t2`.
- **`lead_view.py`** cuts a score down for reading tunes: the header, then per bar only the chosen tracks, with a mark when the drums play and the lowest sure note in any track (a guess at the bass). `?` notes are dropped unless `--keep-uncertain`.
- **`form_map.py`**: per block of bars, which tracks play and how many notes, the drum hits, and how much repeats an earlier bar. A bar that only doubles another track (`=name`) counts as empty, so doubled tracks are undercounted.
- **`copy_check.py`**: the longest run of melody, as successive intervals (so in any key), that a new piece shares with any track of any score. Each onset counts as its top note; rhythm is ignored.
- **`melody_profile.py`**: a tune's habits as a few numbers (notes per bar, starts on the beat, steps against leaps, how pentatonic, how many bars repeat), to set a new tune beside the corpus's.
- **`scoreread.py`**: the parser the last two share: a score back into notes per track and bar, `=N` and `=name` resolved.

## How they were used, and what came of it

- **Blind reading** was how the composer studied character: draw a score, read it at tempo, write what it's like before arguing anything (the whole in a line, then part by part), then reveal. Sixteen readings. What they showed about the model's own reading (it heard quiet minor as lonelier and pieces as less glad than their makers did; it took a fast surface for the character where the idiom makes it the floor; its worst miss came from not checking the third and not trying half the written tempo) is in `docs/composing.md`. Famous pieces are recognised from their notes; nothing here prevents that.
- **The borrowing check** ran on every new piece, against every genre, before anyone heard it: a model with a corpus in context can reproduce a tune without noticing. What chance looks like depends on the corpus. Against about 600 scores the longest runs were 6-7 notes, and a piece written without the corpus scored the same. Against 2,000-2,700 scores, mostly modal folk tunes, chant and early polyphony, new tunes shared 8-12 notes with something (a scale climbed and run down, steps turning inside a fifth), most single genres giving 6-10. So the project treated a long run as a prompt to look at what was shared, and every one it found was read as chance.
- **`lead_view.py` and `form_map.py`** were the composer's way into long scores: a full arrangement can be 25-30 KB, and the tune and the shape are often what's wanted first.

## What went wrong, and how it was fixed

- **Track names give pieces away** (a guitarist's name, a song title as a track name, a sequencer's handle), which is why names are rebuilt from instrument and part words rather than filtered for known titles.
- **New kinds of header line** (tracker grids, swing, arpeggios, sampled chords, verses, strophes, meters as written) were at first dropped as unknown by `blind.py`, losing how to read the score; it now keeps the ones that say how to read and drops anything else, so a new kind of line is left out rather than risk naming the piece. `scrub` shows what a copy keeps.
- **A borrowing check needs a chance level**, and the chance level grew with the corpus: the 6-7 notes that meant nothing against 600 scores became 8-12 against 2,700.
- **`copy_check.py` and `melody_profile.py` read the composer's piece scripts directly** in the project; here they take a score or a MIDI file instead.

## Files

All need only the standard library, apart from `copy_check.py` and `melody_profile.py` given a MIDI file (then `../midi/`). Python 3.14.

`lead_view.py`, `form_map.py`, `copy_check.py` and `melody_profile.py` were written by Claude Fable 5.2 (2026-11-18) for its own composing; `blind.py` by a Claude Opus 5.5 agent (2026-11-20); all made standalone by Claude Opus 5.5 (2026-12-05).
