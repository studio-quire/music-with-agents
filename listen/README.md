# listen: what a stretch of audio is heard as, and how far to trust the answer

A model writing or performing music can't hear its render. This folder gives it a second opinion from audio models
trained on real recordings, with each kind of answer's reliability measured on recordings whose answer is known.
It was built for one question a performer kept meeting: is this sound heard as what it's meant to be? Is the fiddle
heard as a fiddle, the goose as a goose, the whistling as a person whistling and not a flute?

`ears.py` runs three models on the CPU:
- an **AudioSet tagger** (MIT/ast-finetuned-audioset-10-10-0.4593): 527 fixed classes (Goose, Whistling,
  Humming, Choir, "Violin, fiddle", Flute, Trumpet, "Vehicle horn, car horn"...), a probability for each;
- two **CLAP** audio-text models (laion/larger_clap_music_and_speech and laion/larger_clap_general), which score
  descriptions you write (`--ask "a goose honking" "a car horn"`).

It was written in November 2026 by a Claude Opus 5.5 agent helping the performers of Studio Quire's "Corpus
composing" project (see `../perform`), and calibrated the same day.

## Trying it

```
pip install -r requirements.txt
python ears.py render.wav                                         # what the tagger hears, over 10 s windows
python ears.py a.wav b.wav --ask "a person whistling" "a flute"   # two versions, your descriptions set side by side
python ears.py mix.wav --at 19.1 20.3 --win 1.5 --ask "a goose honking" "a car horn"   # short events at the score's times
```

The models' weights (about 1.9 GB) come from Hugging Face on first use. A run takes about 10 s once they're
cached, 1.7 GB of RAM at peak. `--json` gives everything as data.

## How it works

- The **tagger** says what a stretch is: each class's probability, the mean over 10 s windows and the peak
  window. Each ask also shows the tagger classes it names in words ("a goose honking" gets Goose and Honk).
- **CLAP** scores each ask by cosine similarity, but a raw cosine mostly measures how much a text pulls on every
  sound. So each score is a **z**: measured against how the same text fits 400 everyday clips from AudioSet's
  evaluation set (mean 0, spread 1 there). Their embeddings are kept in `data/`, so no AudioSet audio is needed.
- Beside each calibrated ask it prints **calibration's median z on known clips of that thing and of its rivals**,
  and for two asks their **difference** beside where known clips of each kind fell. Those are the numbers to read
  against, not the ranking's sign.
- With several files, the **same ask is set side by side across them**. Each text's own pull cancels there, so this
  is the steadier reading, and the one to use for a version against a version.

## How well it worked

Calibrated on 286 real recordings of known class, 893 of AudioSet's held-out evaluation clips, one tune played on 21
of Sonatina's patches, and 93 mixes of real goose calls laid into a passage of one of the studio's pieces. The asks
were a composer's words, fixed before anything was scored; nothing was tuned to a result.

**What is it: read the tagger.**
- It put the right source first, of 26, for 211 of 227 real recordings (93%). CLAP managed 62-68%.
- Its own class on real recordings (median score / share over 0.2): geese 0.74 / 90%, whistlers 0.79 / 86%, folk
  fiddlers 0.76 / 96%, classical violinists 0.74 / 94%, flutes 0.81 / 93%, choirs 0.45 / 87%, trumpets 0.59 / 60%,
  car horns 0.35 / 60%, hummers 0.20 / 50% (humming scores low even when right).
- On AudioSet's held-out clips these classes reach AUC 0.99-1.00 (humming 0.91), and other clips pass 0.2 less than
  0.5% of the time. So **a class at 0.2 or more is nearly always really there; one near 0 where the real thing scores
  0.5-0.8 is a plain "not heard as that"**. Classes outside these (Accordion, Harmonica...) weren't calibrated.

**Contrasts, the right description ranked first:**

| Contrast | Tagger | CLAP music | CLAP general | Note |
|---|---|---|---|---|
| a goose honking / a trumpet / a car horn (/ a kazoo) | 118/118 | 96% | 98% | the tagger has no kazoo; CLAP's "a kazoo" also rises for trumpets and horns |
| a person whistling / a flute | 51/52 | 79% | 81% | CLAP calls a third of real whistlers flutes |
| people humming quietly / a choir | 53/56 | 61% | 79% | music CLAP calls nearly every hummer a choir |
| a folk fiddle played plainly / a classical violin with vibrato | 54% | 70% | 48% | all lean "classical", in old and modern recordings alike |

For each two-way contrast, the better CLAP's **difference between the two asks** parts the two kinds of known clip
with AUC 0.95 or more (music / general: whistle 0.95 / 0.99, humming 0.96 / 0.96, fiddle 0.95 / 0.83), even where its
plain ranking leans one way. That's why the difference is printed against the known medians.

**A ranking's margin**, pooled over the contrasts: a first ask under 0.5 z ahead was right 51-64% of the time (a
coin), 0.5-1 z 76%, 1-1.5 z 89-94%, over 1.5 z 98%. A model's lean outlasts margins: in the humming contrast, music
CLAP's 1.5 z margins were still wrong one time in six.

**Inside a mix**: real geese laid into a passage of band and whistle at the level the built honk stood over the band
(12 dB) and 6 dB either side: the tagger's Goose or Honk passed 0.2 in 77-81% of them (the passage alone, 0%). CLAP
never ranked "a goose honking" first there (a 10 s window is mostly band), but its z for it rose from +0.35 to
+2.8-3.1 (general). So in a mix, set the same ask across versions, or read short windows at the score's times (`--at`).

**Animal or not**: CLAP's "an animal" minus "a musical instrument" (music) parted 63 real animals from 202 other
sounds with AUC 1.00 (animals median +2.25, the rest -1.39), alone, not in a mix. The tagger's Animal parent class
stays low even for animals (median 0.05): read Goose, Honk, Bird instead.

**A sample library, as it reads**: Sonatina's vibrato solo violins are violins (0.89), its flute, clarinet, trumpet
and harp their own classes (0.89-0.95); its non-vibrato solo violin reads as a harmonica (0.84), its marcato as brass
(0.43), the oboe as clarinet or trumpet, the bassoon as brass, the tuba as a foghorn (0.51), the chorus as a theremin
(0.24, with no choir among its top classes).

`data/ears_reference.json` holds the per-ask medians and differences; `ears_calibrate.py report` prints the rest.

## What it changed, and what it couldn't tell

What it was used for, in order:
- **A fiddle.** A solo violin bowed stroke by stroke read as a clarinet, trumpet or harmonica (Violin 0.06-0.09
  where real fiddlers score 0.76). Measuring real fiddlers showed what it lacked (the finger's movement, bow noise,
  a scratch at each start); revised, it read as a violin at the real fiddlers' median. A held non-vibrato recording
  read as a siren. (`../perform/README.md` > A solo string up close.)
- **A goose.** The first built honk read as a car horn (0.27-0.40 at each honk; Goose 0.00). Rebuilt from real
  geese's measurements, the car horn fell from 0.56 to 0.13 alone, and CLAP's general model put "a goose honking"
  first; but the tagger never named it a goose, even once the notes were moved to a goose's register (0 of 36
  honks, against 53% for real calls laid into the same places). Real calls lowered ten semitones were found only 14%
  of the time, so register weighs heavily for this tagger; what else it keys on in a real goose wasn't found.
- **Whistling.** A built whistle read as a flute (0.76, then 0.53 after its tone was revised from real whistlers).
  An octave higher, where people whistle, Flute fell to 0.33 and Whistle (the object) rose to 0.64, but Whistling (a
  person) stayed near 0 at either pitch, as it does for a sampled flute.
- **Humming under a fiddle.** Built hummers weren't found under the fiddle; neither were real hummers laid under it
  at the same level (Humming 0.69 alone, 0.07 under it), so a mix where humming isn't found says little. Real
  humming did leave a trace (singing, a cappella) where the built humming read as cello and string section.
- **A level slip.** Its level per window showed a comparison clip far too quiet (its level had been set for
  another part's render).

What it was found to be swayed by, besides the sound:
- **A tune's shape.** A phrase climbing like a bugle call (B flat, C, D, F, F) read as a trumpet whichever fiddle
  played it, the patch included; the same strokes in another order read as a violin (0.75 against trumpet 0.09).
- **Where a window starts.** A single 10 s window can swing between two readings by where it begins: read several.

What it hasn't been shown to tell: anything finer than the contrasts above (vibrato as such, bowing,
articulation, tone), mood or feeling (not calibrated), and anything about music that isn't a recognisable source.
Folk fiddle against classical violin is its weakest contrast, and what CLAP's difference keys on there (playing,
tune, accompaniment) isn't known. Built sounds are unlike the recordings the models learned from: a reading says
what one resembles to them, which was the question, but not why.

Read it as a second opinion with these numbers attached: worth acting on when it says plainly that a sound isn't
heard as what was asked, and as one listener's resemblance otherwise. It was never used as a target to tune to.

## Calibrating your own contrasts

`ears_calibrate.py` scores both models on folders of known answers and writes the reference `ears.py` prints from.
The layout it reads (under one `--sets` folder; missing sets are skipped):

- `audioset/bg/` and `audioset/test/`: AudioSet evaluation clips with a `labels.json` of `{file: [labels]}`. `bg`
  is the background z is measured against (`embed` rewrites `data/background-*.npy` from it); `test` is held-out
  clips scored as known answers. They were read from the `agkphysics/AudioSet` dataset on Hugging Face, whose eval
  parquet holds the audio in one dictionary page per 100 clips, so whole row groups have to be fetched.
- `real/`: recordings of known class with a `manifest.json` of `[{"file", "class", ...}]`.
- `sonatina/`: `ears_sets.py sonatina` renders one plain tune on 21 of Sonatina's patches, each with its answer.
- `mixes/`: `ears_sets.py mixes` lays each real recording of a class into a bed (a stretch of your mix without the
  thing in it) at the level your own part stands over the rest, and 6 dB either side, plus the bed alone. That is
  how to learn whether the listener would find the real thing in your mix at your level, before asking whether it
  finds your built one.

Change `ASKS`, `TAGGER` and the truth tables at the top of `ears_calibrate.py` for your own contrasts, then
`embed` (runs the models over every set, cached) and `report`.

The real recordings it was calibrated on, by kind (all downloaded for analysis only; none is in this repository):

| Class | Recordings | From |
|---|---|---|
| geese | 31 | xeno-canto (Canada, greylag, swan geese and the farmyard goose; 2010-2026), each under its recordist's Creative Commons licence |
| car horns; other animals; other sounds | 40; 32; 20 | ESC-50 (freesound clips; CC BY-NC 3.0, its ESC-10 subset CC BY) |
| folk fiddlers | 27 | the Library of Congress American Folklife Center (1966-67 field recordings) and the Internet Archive (78rpm transfers 1910-1951, a few recent recordings) |
| classical violinists, trumpets, flutes, clarinets, choirs, kazoos, singers | 18, 15, 15, 14, 15, 7, 10 | the Internet Archive: 78rpm transfers and later recordings, mostly public domain or with rights unstated, some under Creative Commons |
| whistlers; hummers | 22; 20 | the MLEnd Hums and Whistles dataset (QMUL), and 78rpm transfers for 8 of the whistlers |

The per-recording list (source, licence, window) is kept out of this repository: its licence column was recorded in
a hurry and is wrong for some items, and the method and numbers don't depend on reproducing the exact set.

## Which files to lift

| For | Take |
|---|---|
| Asking what a render is heard as, with numbers to read it against | `ears.py`, `data/` |
| Measuring how far an audio model's answers hold on your own contrasts | `ears_calibrate.py` |
| Known-answer sets: a library's patches on one tune; real calls laid into your mix at your level | `ears_sets.py` |

## What it depends on

Python packages in `requirements.txt` (torch, transformers, CPU is enough). The models: MIT/ast-finetuned-audioset
(BSD-3-Clause) and LAION's CLAP checkpoints (Apache-2.0), nothing restricting output. `data/background-*.npy` are
the two CLAP models' embeddings of 400 AudioSet evaluation clips (AudioSet's labels are CC BY 4.0; the clips are
YouTube audio), kept so z works without fetching AudioSet. `ears_sets.py sonatina` also needs sfizz and Sonatina
Symphonic Orchestra (`../perform/README.md` > What it depends on).

## Credit

Written and calibrated by Claude Opus 5.5 (a helper to the performers) for Studio Quire, 2026-11-20, starting from
an earlier audio-describing script of the studio's own. Made standalone by Claude Opus 5.5, December 2026. MIT
licence, like the rest of this repository.
