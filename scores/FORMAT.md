# The text score

Every converter in this folder writes the same plain-text score, `score.txt`, made for a language model to read in context: what notes sound in each bar, in which part, with a header saying where the notes came from and how far they can be trusted. It began as the writer for BMS charts and was then taken over by the MIDI writer, which every other route goes through (written notation, datasets and game data become a MIDI file first; tracker modules use the same helpers directly). So one reading habit covers a Bach chorale, a jazz solo, a tracker module and a game's battle theme.

What it keeps: pitch, onset, length, which part, bar lines and meter, tempo, key signature where the source has one, drums as hit patterns, chord symbols where the source has them, ornaments and tempo or expression words from written scores. What it drops on purpose: velocity and dynamics as numbers, articulation and slurs, timing nuance finer than the grid (onsets are snapped), pitch bends, panning, instrument sound beyond a name. A model reads the shape of the music; how a recording sounds is outside it.

Sizes, measured on scores made while testing: a four-part chorale 4.3 KB, a dance tune 1.6 KB, a chant 1.9 KB, a jazz solo 3.9 KB, a full pop arrangement 24 KB, a four-voice motet of 284 bars 18 KB, a BMS chart of an electronic piece 28 KB.

## A first look

The opening of Bach's chorale *Aus meines Herzens Grunde*, BWV 269 (public domain; the encoding in music21's corpus), through `notation/songs.py`:

```
# Aus meines Herzens Grunde, BWV 269 | bwv269 |  | 100 BPM | 3/4 | bars 0-28 | source: written score (MusicXML)
# bar numbers count from 0 at the file's start (bar 0 is the pickup); positions in sixteenths from the bar's start (0-15 in 4/4, 0-11 in 3/4 or 6/8), notes as pitch/length in sixteenths, pitch c4=middle C; pitches as written; =N same as bar N of this track; =name the same notes as that track in this bar (=name(-12) an octave lower); chords low-to-high with +; BPM counts quarter notes
# tracks: soprano(62) alto(79) tenor(81) bass(80)
# key signature: g major
# tempo: none written; 100 BPM assumed
[0]  (short bar: 4 sixteenths)
soprano: 0 g4/4
alto: 0 d4/4
tenor: 0 b3/4
bass: 0 g2/4
[1]
soprano: 0 g4/8 8 d5/4
alto: 0 d4/4 4 e4/4 8 d4/4
tenor: 0 b3/4 4 c4/2 6 b3/2 8 a3/4
bass: 0 g3/4 4 e3/4 8 f#3/4
[2]
soprano: 0 b4/6 6 a4/2 8 g4/4
alto: 0 d4/8 8 b3/4
tenor: 0 g3/4 4 f#3/4 8 g3/4
bass: 0 g3/4 4 d3/4 8 e3/4
[3]
soprano: 0 g4/6 6 a4/2 8 b4/4
alto: 0 e4/2 2 d4/2 4 e4/2 6 f#4/2 8 g4/4
tenor: 0 c4/2 2 b3/2 4 c4/4 8 d4/4
bass: 0 c3/4 4 b2/2 6 a2/2 8 g2/4
[4]  (soprano: fermata at 0, alto: fermata at 0, tenor: fermata at 0, bass: fermata at 0)
soprano: 0 a4/8 8 b4/4
alto: 0 f#4/8 8 g4/4
tenor: 0 d4/8 8 d4/4
bass: 0 d3/8 8 g2/4
```

`soprano: 0 g4/8 8 d5/4` reads: at sixteenth 0 of the bar, G above middle C held for 8 sixteenths (a half note); at sixteenth 8, the D a fifth above for a quarter. A bar of 3/4 holds positions 0-11.

## The header

Lines starting with `#` before the first bar. Each score explains itself, so one file can be read alone.

- **Line 1**, fields separated by ` | `: title, a short name (slug), a genre word in capitals (may be empty), the main tempo (`142 BPM (changes at 3 bars)`), the main meter (`4/4 (changes)`), the bar range, and `source: KIND (detail)`. The fields keep their positions even when empty, because tools read them by position (`reading/blind.py`, `notation/together.py`). KIND is `MIDI`, `BMS`, `written score`, `tracker module` and so on; the detail says which file or collection.
- **Line 2**, the legend: how bars are numbered, what positions and lengths count, the pitch convention, and what the source makes of the pitches: `pitches exact (from MIDI)`, `pitches as written`, `pitches as the transcribers heard them`, or for BMS `'?' = pitch from audio, low confidence`.
- **`# tracks:`** each pitched track with its note count, then `| drums: N hits (k=kick s=snare ...)` with the drum letters used.
- Then lines that only some sources need. Common ones:
  - `# key signature: e dorian` (written scores, and MIDI files whose key signatures are an editor's); `# meter as written: 3+2+2/8`; `# tempo: none written; 100 BPM assumed`.
  - `# ornaments are listed in the bar's note ...`: the legend for ornaments, present when there are any.
  - `# timing: every event moved +40 ticks ...`: the whole file sat off the grid by a fixed amount and was moved onto it.
  - `# tempo: the file runs at 280 BPM with bars half as long; read here at 140`: a file sequenced at double speed.
  - `# chords: a row per bar of chord symbols ...`: the legend for chord rows (below).
  - An `about` line in free text: who made the source and how far it is trusted, when the converter was given one.
  - BMS only: `# names off by whole octaves from the audio, audio followed: piano+12`, `# merged variants within a track: ...`, `# backing audio not transcribed: pad bars 1-16, ...`, `# events by pitch source: named 4416, detected 120, detected-uncertain 30, ...`.
  - Tracker modules and game data add their own (echoes left out, arpeggios printed as chords, samples sounding off their written pitch, the grid found by search and how well notes sit on it): see `trackers/README.md`, `game-console/README.md`, `game-pc/README.md`.

## Bars

`[n]` starts a bar; nothing in a bar means it isn't printed (a silent bar doesn't appear, so a jump from `[12]` to `[17]` is four bars of rest). Bars count from 1 at the file's start, or from 0 when the first bar is a pickup; BMS charts keep the chart's own measure numbers. After the number, in brackets, whatever the bar needs said:

- `short bar: 4 sixteenths` (a pickup, or a bar the source cuts short), `time 3/4` (a meter change), `bpm 120` (a tempo change that lasts; the bar's time-weighted mean, so one-tick blips are ignored), `key b-flat major`.
- Quoted text from the source at that bar: tempo and expression words, section names, markers (`"Allegretto ma non troppo"`, `"dynamic pp"`).
- Ornaments, unquoted, at their position: `roll at 4`, `trill at 0`, `fermata at 12`, `mordent at 2`, `turn at 6`, `grace g5 at 8` (a grace note leading into the note at 8), `mark * at 8` (a sign written over that note). With several parts, prefixed by the part: `tenor: fermata at 0`.

## Pitched tracks

`name: pos pitch/len pos pitch/len ...`

- **Position** in sixteenths from the bar's start. Triplets and finer values show as decimals: `13.33`, `14.67`. Onsets within a tenth of a sixteenth of the 32nd or triplet grid are put on it (sequencers' small offsets would otherwise fill a score with `9.92`).
- **Pitch** as a name and octave, `c4` = middle C, sharps only (`a#3`, never `bb3`), so every pitch has one spelling. Chords are low to high joined by `+`: `a3+c4+e4/16`. Notes struck together with different lengths are separate tokens at the same position: `0 c3/16 0 e4+g4/4`.
- **Length** in sixteenths after `/`. Lengths are tidied for reading: a note held a little short of (or a little past) the next onset in its track is shown reaching it (sequencers' gate times and legato overlaps); in a single-line track a note never reaches past the next one; other lengths are rounded (to a whole sixteenth from 8 up, a half from 2, a quarter or third below).
- **`?`** after a pitch: low confidence, for pitches detected from audio (BMS keysounds, tracker samples with no tuning found). A `?` is a doubt, not a known error.
- **`=N`**: this track plays exactly what it played in bar N (the latest earlier bar with the same notes). Repetition is the commonest thing in music and costs one token this way.
- **`=name`**, **`=name(-12)`**: this track plays the same rhythm and lengths as track *name* in this bar, in unison or a whole number of octaves away (written only for bars with two or more onsets). Doublings are common in game and band MIDI and would otherwise repeat in full.
- **Track names** are one word (spaces become hyphens), so `=name` stays one token. MIDI tracks take their own name when it says something, else the General MIDI instrument; numbered duplicates get `-2`, `-3`.

## Drums

One line per bar, `drums: ...`, in one of two forms.

The grid form, when every hit sits on a sixteenth: one character per sixteenth, kick, snare and toms sharing the first row (`k`, `s`, `t`, `g` for a ghost snare where the source marks them, `*` for two different hits at once, `.` for none), then a row each for hats, ride, crash and other percussion, written only when used:

```
drums: k...s..gk.k.s... | h: x.x.x.x.x.x.x.x.
drums: k............... | c: x...............
```

The list form, when a hit is off the sixteenth grid or the bar isn't a whole number of sixteenths: `pos role` pairs, `drums: 0 k 2.5 s 4 h`. BMS charts built on chopped breakbeats add `brk: 0 brk3 4 brk7`, the break's slice numbers at their positions.

Drum roles come from General MIDI note numbers (channel 10, and GS/XG drum parts), from keysound names in BMS, or from the sound's brightness and length where nothing names it.

## Chord rows

Sources that carry chord symbols (lead sheets, jazz changes, experts' analyses, written chord symbols) get a row per bar at the symbols' positions: `chords: 0 G 8 D7`, with `(Em)` at the start for a chord carried over from an earlier bar. A named variant says whose they are: `chords (experts): ...`.

## A made-up example with the rest

`midi/example_midi.py` writes a small MIDI file of no one's music that uses most of the notation. `python -I midi_score.py example.mid out --pickup 4 --ghosts 40 --title Example` gives:

```
# Example |  |  | 96 BPM (changes at 1 bars) | 4/4 (changes) | bars 0-6 | source: MIDI (MIDI file)
# bar numbers count from 0 at the file's start (bar 0 is the pickup); positions in sixteenths ... (the legend)
# tracks: lead(22) lead-low(12) bass(18) pad(19) | drums: 58 hits (k=kick s=snare g=ghost snare t=tom h=hat r=ride c=crash p=perc)
[0]  (short bar: 4 sixteenths)
lead: 0 e4/2 2 g4/2
[1]
lead: 0 a4/4 4 c5/2 6 b4/2 8 a4/6 14 g4/2
bass: 0 a2/6 6 a2/2 8 e3/4 12 a2/4
pad: 0 a3+c4+e4/16
drums: k...s..gk.k.s... | h: x.x.x.x.x.x.x.x.
[2]
lead: 0 f4/4 4 g4/4 8 e4/8
bass: 0 f2/6 6 f2/2 8 c3/4 12 f2/4
pad: 0 f3+a3+c4/16
drums: =1
[3]
lead: =1
lead-low: =lead(-12)
bass: =1
pad: =1
drums: =2
[4]
lead: =2
lead-low: =lead(-12)
bass: 0 e2/6 6 e2/2 8 b2/4 12 e2/4
pad: 0 e3+g#3+b3/16
drums: =3
[5]  (time 3/4)
lead: 0 a4/4 4 b4/4 8 c5/4
lead-low: =lead(-12)
bass: 0 d2/12
pad: 0 d3+f3+a3/12
[6]  (time 4/4, bpm 120)
lead: 0 e5/16
lead-low: 0 e4/16
bass: 0 e2/16
pad: 0 e3+g#3+b3+e4/16
drums: k............... | c: x...............
```

`drums: =2` in bar 3 points at bar 2, the latest bar with the same pattern, though bar 1 has it too. In bar 6 `lead-low` is written out because a doubling reference is only used for bars with two or more onsets.

## Beside the score

Converters also write `notes.json` (every note as read, with the bar grid and track names, for tools that want numbers rather than text) and `song.mid` (the MIDI file the score was made from, or the source itself), so a score can be heard or re-read without the original. `reading/scoreread.py` parses `score.txt` back into numbers with `=N` and `=name` resolved; `notation/together.py` puts many short scores in one file with the shared header said once.
