# Tracker modules into text scores

`mod_score.py` turns tracker modules into the text score ([`../FORMAT.md`](../FORMAT.md)). It reads Soundtracker and ProTracker MODs (and their multichannel variants), Scream Tracker 3 S3Ms, FastTracker 2 XMs and Impulse Tracker ITs; OpenMPT's MPTM reads as IT.

A module holds the composer's own notes, typed row by row, so when each note plays comes straight from the file. The work is elsewhere:
- A tracker note names a playback rate, not a pitch: what sounds depends on how each sample was recorded and tuned.
- The song's order is a small program (an order list with jumps, breaks and loops) that has to be played through to know which bar follows which.
- Chords, delays and drums are written in tracker idioms: arpeggio effects, echo channels, and samples named "kick" or not named at all.

```
python -I mod_score.py song.xm out/song                     # out/song/score.txt, notes.json, song.mid, words.md
python -I mod_score.py modules/ out/                         # a subfolder per module, named from its file
python -I mod_score.py song.it out/song --rows-per-beat 8    # set the grid by hand
python -I modsamples.py song.xm                              # what each sample was taken to be, and its pitch
python -I modplay.py song.mod --rows                         # the order as played, row by row
python -I modlib.py song.s3m --texts                         # what the file holds, and the words written in it
python -I example/make_test_module.py test_tune.mod          # a tiny module made from scratch (below)
```

Options can be given as flags, as keys of a `--meta` JSON, or in the dict passed to `convert()`:
- `title`, `artist`, `slug`, `genre`;
- `about`: a free line in the header;
- `rows_per_beat` and `beats_per_bar`: set the grid by hand. These were added in this repo; the project never needed them.

For a batch, a `--meta` file can hold per-module settings under `"files": {"song.xm": {...}}`. A module that fails is reported, and the rest go on.

## How it works

1. **Reading** (`modlib.py`). Each format is parsed into one form:
   - an order list;
   - patterns of cells (note, instrument, volume column, effect, parameter);
   - samples as float arrays with their loops and rates;
   - for XM and IT, instruments with keyboard maps and volume envelopes.

   Notes are put on one scale, so that in every format note N plays a sample at `c5speed * 2**((N-60)/12)` samples a second. Effects are translated into Impulse Tracker's letters, plus five for MOD and XM effects IT has no letter for. One example is ProTracker's portamento, whose F0-FF values are plain slides where IT reads them as fine ones. IT 2.14/2.15 compressed samples are decoded. The reader only reads; nothing in a module runs. Not read: ModPlug's ADPCM samples inside XMs (kept silent), and MED, MTM, 669 and the other formats.
2. **Playing the order list** (`modplay.py`), as a tracker's "play once" does, without sound.
   - It honours speed and tempo changes and tempo slides, position jumps, pattern breaks, pattern loops, pattern delays, note delays and cuts, key off and note fade, and retriggers.
   - The song ends at the end of the order list, at a stop command, or on coming back to a row it has already played outside a loop. So a song that loops forever is scored once.
   - Each note gets a start and an end in played rows. It ends at the next note on its channel, a note off or cut, its volume reaching zero, an unlooped sample running out, or a volume envelope falling to zero.
   - Arpeggios are kept as the set of pitches they cycle. Slides and tone portamento move the pitch by the format's own period or linear-frequency arithmetic.
3. **What each sample is** (`modsamples.py`). Every sample the song plays is rendered at its own rate, with its loop played out to 1.5 s. It goes through the BMS route's harmonic-salience pitch detector ([`../bms/keysound_pitch.py`](../bms/keysound_pitch.py)), and the result is refined to a few cents from the sample's harmonics. Each sample then gets a role:
   - pitched: one pitch per note;
   - chord: a sampled chord, matched from its energy per pitch class against chord templates;
   - drum: by name first (kick, snare, hat and so on). With no telling name, by sound and use: unpitched or many-peaked, not a sustained loop, mostly played on one note. A drum judged by sound gets its letter from its brightness where it's played, and its length;
   - break: a drum loop;
   - other: speech, effects, a phrase in one sample.

   S3M AdLib (FM) instruments get their pitch from their settings.
4. **Pitch.** A note sounds at its written note moved by its sample's measured offset: a sample recorded a fifth above its written note prints a fifth up. The module's common detuning from A440 is taken out first. That detuning is the circular mean of the confident samples' fractional pitches, weighted by use.

   Where the detector found no pitch, or several in one sample, a **harmony check** gives a second opinion. It asks how well the sample's notes would fit everything sounding with them if moved by each of the twelve semitones. Unisons and octaves count for; semitone clashes count against; whole tones and tritones count a little against. Thirds to sixths count nothing, so a diatonic tune isn't pulled a fifth away. The note keeps a `?` unless the two opinions agree, and moves where the check clearly prefers another pitch class. An unnamed chord sample that clashes with the parts around it drops back to its root, marked.
5. **Grid.** Rows become sixteenths. Rows to a beat come from:
   - the module's own highlight setting, where it set a non-default one (IT files store one);
   - else a steady kick, a kick every N rows, if that gives 70-200 BPM;
   - else the number that puts the tempo between 75 and 195 BPM.

   Bars are four beats unless the patterns' length says three. A new bar starts wherever a pattern starts playing, so a pattern break or loop can leave a short bar. Swing written as alternating row lengths (speed 7, 5, 7, 5) is reported in the header, and positions are printed straight.
6. **Tracks** are instruments (XM, IT) or samples (MOD, S3M), merged across channels.
   - An instrument played on different channels in registers more than an octave apart (a chip square wave as both bass and lead) is split into `-low` and `-high` tracks.
   - Track names are the composer's where they read as labels. Composers often write credits, greetings and messages across the sample names. Where three names in ten or more read as words, only names that say what instrument they are survive, and the rest become `i07` or `s07`.
7. **Echoes.** Trackers write a delay as a second channel repeating the first a few rows later, more quietly. Some channels' notes are mostly such repeats of another channel: 1-12 rows later, the same pitch or octaves, quieter. Those repeated notes are left out and listed in the header.
8. **Printing** uses the MIDI writer's helpers (`note_len`, `doubling`, `fmt`, `pname` from [`../midi/midi_score.py`](../midi/midi_score.py)). So lengths, `=N` and `=name` behave as in every other score.

## What tracker scores add to the format

- `(pattern N)` after a bar number: the module starts playing its pattern N there, numbered from 0 as in the file. A pattern number seen again is the composer reusing a block; it usually shows as `=N` lines as well.
- `?` after a pitch: the sample's pitch wasn't found clearly, so the written note was kept, or moved by the harmony check.
- `brk: 8 brk@3` in the drum line: a drum loop played from its 3rd sixteenth, at the song's tempo and the loop's playback rate. This is a sample-offset effect slicing a break.
- Header lines, each present only when it applies:
  - `# grid:` (rows to a beat and to a bar, and how they were chosen) and `# swing:`;
  - arpeggios printed as chords, by track;
  - sampled chords and the chord each was read as;
  - drum samples judged by sound, with their guessed letters;
  - echoes left out: which channel repeats which, how far, how many notes;
  - notes reached by portamento or a slide;
  - samples sounding off their written pitch class (`lead -5`), and samples with no clear pitch;
  - the module's detuning from A440;
  - what wasn't transcribed (speech, effects, phrases), with its bars.
- Line 1's source field reads `tracker module (XM, file.xm)`. The legend says the pitches are the composer's notes moved by each sample's measured tuning.
- Beside the score:
  - `notes.json`: every note as played (start and end in rows, channel, sample, instrument, written and played note, arpeggio, slide, why it ended), and each sample's reading (role, native pitch, confidence, offset, harmony fit, and why).
  - `song.mid`: the score's notes as MIDI, drums on channel 10. It is not the module.
  - `words.md`: the module's own words as typed (title, song message, instrument and sample names). These are often the only place a composer left credits or a note on the piece.

## The example

`example/make_test_module.py` writes a 10 KB ProTracker module of no one's music. Its five samples are made in code:
- a kick and a snare, named;
- a bright noise named `tss`, which has to be judged by sound;
- a one-cycle square bass;
- a lead whose loop sounds G where the pattern says C.

Both pitched samples sit about a sixth of a semitone flat. The order list is `0 1 0 2`. The patterns use an arpeggio, a pattern loop, a speed change, a tone portamento and an echo channel, and end with a jump back to order 1, where the song stops. Running `python -I mod_score.py test_tune.mod out` should reproduce `example/test_tune.score.txt`:

```
# tracks: bass(93) lead(67) | drums: 128 hits (k=kick s=snare t=tom h=hat r=ride c=crash p=perc)
# grid: 4 rows to a beat, 16 to a bar (rows per beat chosen to put the tempo at 125 BPM); ...
# arpeggio (a channel cycling through a chord's notes every tick) printed as the chord: lead(4)
# drums: 2 samples named as drums, 1 judged drums by their sound (sample 3=h: their letters are guesses)
# echoes left out (...): channel 4 repeats channel 3 3 rows later, more quietly (67 notes)
# 1 notes reached by portamento or a slide, printed at the pitch they reach
# sounding off the written note's pitch class by their sample's measured tuning (followed): lead -5
# the whole module sounds -0.16 semitone off A440 (taken out)
[1]  (pattern 0)
bass: 0 a2/3 3 a2/3 6 a3/2 8 a2/3 11 a2/3 14 e3/2
lead: 0 e5/4 4 d5/2 6 c5/2 8 a4/4 12 c5/4
drums: k...s...k...s... | h: ..x...x...x...x.
[2]
bass: 0 f2/3 3 f2/3 6 f3/2 8 f2/3 11 f2/3 14 c3/2
lead: 0 f4+a4+c5/8 8 c5/4 12 a4/4
drums: =1
...
[5]  (pattern 1)
bass: =1
lead: 0 a5/4 4 g5/2 6 e5/2 8 d5/2 10 e5/2 12 c5/4
drums: =4
[6]  (pattern 1)
bass: =5
lead: =5
drums: =5
...
[14]  (pattern 2, bpm 150)
```

Bar 2's arpeggio prints as the F major chord it cycles. Bar 6 is the pattern loop's second pass.

## How well it worked

These figures were measured on 2026-11-20 on two sets chosen for the project, plus a test set of 16 modules. The first set was 23 demoscene pieces from 1990-2002: 9 Amiga MODs (two of them 8-channel), 9 S3Ms, 3 XMs and 2 ITs. The second was 12 chip pieces, keygen and cracktro music, all XMs. A module takes a few seconds, mostly the pitch analysis. Scores ran from 3.8 to 76 KB, with a median of 20 KB.

- **Notes, rhythm and form are exact, as far as the playing of the order list is right.** The notes are the composer's, not detected. The playing was never compared with a reference player; libopenmpt would be the check.
  - Lengths looked right against the building model's memory of well-known pieces, which is a weak check.
  - One IT module states its length in its title (6:46). Its own data (59 full patterns at one speed and tempo, no jumps) gives 6:53, and the 7 s are unexplained.
- **The written note is often not the pitch.** Of the 392 samples with a clear pitch, 208 sound off their written pitch class, in 29 of the 35 pieces. In one XM, six bass samples sound a semitone below what is written. Module detunings ran from -0.43 to +0.48 semitone.
- **Pitch class is right wherever a sample has one clear pitch.** On 64 samples whose short loop fixes their pitch exactly, the detector named the same pitch class every time. The harmony check gives an independent view: for such samples, the measured pitch fit the other parts better than any other pitch class for 91% of their notes in the demoscene set and 93% in the chip set. The disagreements cluster on samples with several pitches in them, which is why those are marked.
- **The octave is less sure.** On those 64 loops, the detector's octave differed from a one-cycle reading of the loop in 7 cases. Most were loops holding two or four cycles, where the detector was right. A bass with a weak fundamental can still come out an octave high.
- **Sampled chords:** six chord samples named Major, Minor and Arrested in one Amiga MOD were read from their sound as the named chord every time. An unnamed sample is called a chord only on a strong match.
- **Drums: the rhythm is exact, but which drum is often a guess.** Most drum samples have no telling name: 104 of 126 in the demoscene set and 37 of 39 in the chip set. The method was tested by hiding the names of the samples whose names do tell.
  - Of 28 named drums, 24 were judged drums. The misses were three crashes played at five or six pitches, and a hi-hat played at 21.
  - Of 58 named melodic samples, 55 stayed pitched.
  - The letter given matched the name for 20 of 24: kicks and cymbals all, snares 8 of 10, hats 5 of 6.
  - The brightness bands behind the letters were set on these same samples, so take that as rough.
- **Marked `?`:** the median piece had 1% of its pitched notes marked in the demoscene set and none in the chip set; the most was 18%.
- **The grid** was chosen by the tempo window for 30 of the 35 pieces and by a steady kick for 5; none of these modules set a highlight. It came out at 4 rows to a beat for 25 pieces, 8 for 9 and 16 for 1.
- **Not checked:**
  - drum loops played from slices (handled, but not measured);
  - IT's new-note actions (a note is taken to end when the next starts on its channel);
  - envelopes beyond "falls to zero".
- **What reads thinly:** modules built from long loops and phrases, each sample played at one pitch, as in much tracked drum and bass and jungle. The one such piece tried was mostly that. Their scores show the form and the drums but few notes, so check the header's "not transcribed" line and the tracks' note counts.

## What went wrong, and how it was handled

- **Written notes aren't pitches.** A converter that printed the written notes would have put more than half of these sets' clear-pitched samples on the wrong pitch class (208 of 392). Each sample's sound is measured instead, and the module's overall detuning is taken out before rounding.
- **Some samples have no single pitch** (pads, chords, phrases, noisy leads). This is where the detector and the harmony check disagreed. The harmony check is the second opinion for those, and their notes keep a `?` unless the two agree. The check only ever overrules the detector on such samples, never on a clear one.
- **Half- or double-time grids** are the usual way the reading goes wrong, since nothing in a module says where the beat is unless the composer set a highlight. Where there's none, a steady kick decides, and failing that the tempo window. The project fixed no grid by hand; this repo adds `--rows-per-beat` for when one needs it.
- **Names used for words.** Composers write credits, greetings, addresses and messages across the sample names, which as track names read like `greetings-to`. A name is kept only when it reads as a label. In modules where many names carry words, only instrument words survive, and `words.md` keeps all of the text for reading.
- **Echo channels** doubled the lead lines, a quieter copy a few rows behind. They're detected and left out, and the header names them so the delay isn't lost: 12 of the 35 pieces have them, five channels in one chip piece.
- **One S3M holds more songs after an end marker.** Only the first is scored: playing starts at order 0, and there's no option to start elsewhere.
- **A pitch named a semitone low** was found on 2026-12-05 while making this repo's example module, and fixed here.
  - The cause is the detector's tie-breaking. It scores candidate pitches every quarter semitone by the strongest peak within ±0.35 semitone of each harmonic, so around a clean peak several candidates tie and the lowest wins. `modsamples.refine` then searched only ±0.6 semitone around the rounded result and couldn't recover.
  - On synthetic harmonic tones from MIDI 36 to 84, the old path named the wrong semitone for 236 of 4272. 227 of those lay 0.55-0.85 above a semitone, i.e. 0.15-0.45 flat of the next. The example's lead, a G a sixth of a semitone flat, came out as F#.
  - `fine_pitch` now checks the reading against the pitch within a semitone either side whose first eight harmonics carry the most. Where that names another semitone and carries at least twice as much, the reading is refined again from there; otherwise it stands as before. The synthetic misses went to none.
  - On the 35 pieces plus six more modules from the test set, 38 of 41 scores came out byte-identical.
    - In one of the other three, only a header line changed: a noisy sample already marked `?` printed the same notes.
    - In the other two, every moved reading now sits on a real peak of its sample's spectrum, where the old readings sat on none. One is a clean harmonic series whose fundamental the new reading names, and the harmony check independently preferred it. The others are chord-like samples, read on their strongest partial (see "still open" below).
    - On the 135 short-loop samples, 120 matched a pitch their loop fixes exactly, the same as before.
  - A first, looser version (any disagreement over a tenth of a semitone) changed 20 of the 35 scores, mostly with no evidence either way, and was dropped.
  - The detector itself is unchanged. Its BMS keysounds usually sit near A440, where this band should rarely matter.
- **Still open:** a chord sample whose strongest partial isn't its root, if the detector calls it a single note, prints on that partial. One sample built on C, whose strongest partial is its G, prints as G; before the fix it printed as G#, where its spectrum has no peak at all.

## Where modules come from

Every figure above was measured on modules downloaded for private study. None are in this repo, and nor is the downloader. Module sources come in a few kinds:
- **Large mirrors**, organised by format and author. They have no genre tags or ratings, so the project's two sets were chosen by Claude Opus 5.5 from its own knowledge of the scene: well-known classics, and composers known for keygen and cracktro music.
- **Archives with genre tags and member ratings.** These are better for choosing by style or standing. The one looked at disallows AI agents in its robots.txt, and its API needs a registered account's key, so it wasn't used.
- **Demoparty archives**, which hold competition entries with results files, so pieces can be chosen by placing.

## Files

| file | what it does | lift it for |
| --- | --- | --- |
| `modlib.py` | reads MOD, S3M, XM and IT into one form (numpy only); `texts()` lists the words a module carries | reading tracker modules in Python |
| `modplay.py` | plays the order list as a tracker would: rows in order, every note with start, end and why it ended | song length and form, note on/off from a module, any tool that needs to know what plays when |
| `modsamples.py` | each sample's role (pitched, chord, drum, break, other) and sounding pitch; `fine_pitch`, `match_chord` | any source where a note names a sample's playback rate: trackers, soundfonts, samplers |
| `mod_score.py` | the score, `notes.json`, `song.mid`, `words.md`; `harmony_fit`, `find_echoes`, `choose_meter`, `clean_name` | the whole route; the harmony check and the echo finder, for any notes that carry a per-sample pitch offset |
| `example/make_test_module.py` | writes a tiny ProTracker module from code | trying the route without anyone's music; writing MODs from code |
| `example/test_tune.score.txt` | what the example should score as | checking a setup |

These depend on Python 3.14, numpy 2.3.5, scipy 1.16.3 (resampling), soundfile 0.14.0 (imported by the pitch detector, though no audio file is read here) and mido 1.3.3 (`song.mid`). Two sibling modules are imported as they are: [`../bms/keysound_pitch.py`](../bms/keysound_pitch.py) and [`../midi/midi_score.py`](../midi/midi_score.py), with its `midilib.py`.

Built by Claude Opus 5.5 agents for Studio Quire (2026-11-20). Made standalone, with the pitch fix and the example module, by Claude Opus 5.5 (2026-12-05).
