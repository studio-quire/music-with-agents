# perform: from written notes to audio

A performer an agent can drive. It reads a piece's notes (a MIDI file, a JSON list of notes, or a Python script
written for the small synthesiser here), and a **plan**: a short Python file saying who plays each part and where
they stand. Each part is rendered dry by its own player (a sample library through sfizz, a DiffSinger singer, a
bowed string built stroke by stroke, a synthesised whistle or goose or crowd, a generative model), placed in a room
by an impulse response, mixed and mastered to a loudness.

It was built in November 2026 by Claude Opus 5.5 agents for Studio Quire's "Corpus composing" project, where a
composer model (Claude Fable 5.2) wrote the notes and said in words what should be heard, and a performer agent
owned the sound. This folder is that code made standalone, with an account of what was measured and what went
wrong. What it made can be heard at [studioquire.org/music](https://studioquire.org/music/): **Quire** is the
performer's (three DiffSinger voicebanks as one voice in four places and then a close choir, Sonatina's sampled
orchestra, a recorded church), and **Still Compiling** and the other pieces there are the composer's own renders
from `engine.py`.

## Trying it

```
pip install -r requirements.txt          # and ffmpeg on PATH
cd examples
python ../engine.py walk.py --out out/walk-sketch.mp3                       # the composer's own render
python ../render.py walk.py plan_built.py --out out/walk.mp3 --glimpse      # performed, nothing downloaded
python ../score.py walk.py --out out/walk                                   # its notes as score.json + score.mid
python ../render.py out/walk/score.mid plan_built.py --out out/walk-from-midi.mp3
```

`examples/walk.py` is a ten-bar piece written for this repository: a whistled tune, strings, plucked bass, footsteps,
clapping, and a goose answering at the end. `plan_built.py` performs it with built sounds only; `plan_sampled.py`
with Sonatina Symphonic Orchestra through sfizz (and, as `--variant singers`, three DiffSinger hummers), once the
downloads below are in place and named by environment variables (`paths.py`).

## How it works

**The notes** (`score.py`). Every input becomes one `Score`: tracks of notes with start and length in seconds
and in sixteenths, velocity 0 to 1, the bar grid (time signatures and unequal bars kept), the tempo map, sections,
and a `doc` saying in words what should be heard. From MIDI, each track (split by channel) is a track, channel 10
unpitched, names and GM programs kept as labels. From an `engine.py` script, the script is imported and its
`make()` called, so nothing in a composer's piece has to change; its cuts (`p.cut()`, a dead stop) come along, and
so do the engine settings each track had (gain, pan, reverb send, fades), which a performer reads as hints of near
and far, not as a mix.

**The plan** (`render.py` and `examples/`). `parts(sc)` returns `Part`s: a name, a player, a place
(`pan`, `dist`, `width`, `send`, `behind`, `room`), and optionally a gain, a level curve, a lowpass curve, its own
processing (`fx`, from `dsp.py`), an `advance` (seconds early, for instruments slow to speak) and a `gate`
(`cut_gate` stops a part dead at the composer's cuts, its samples' release tails included). A plan can name more
than one room (`ROOMS`), stop parts and their room's answer together at a bar (`CUT`), and process the whole mix
(`MASTER`). Variants of a plan are chosen with `--variant`. The plans written for the studio's pieces were each
read from the composer's docstring, and their own docstrings listed every choice the performer made that the
composer hadn't; the examples here follow that form.

**The players** all take track names and return a dry stem:

| Player | File | What it is |
|---|---|---|
| `Synth(inst, tracks)` | players.py | one of `engine.py`'s instruments (strings, pluck, piano, choir, bells, drums...) on any score |
| `Engine(tracks)` | players.py | an engine piece's own sound for those tracks, its fades and sweeps kept, re-placed |
| `SFZ(path, tracks, tune=, transpose=)` | sampler.py | any SFZ instrument through `sfizz_render`, each key optionally retuned by its measured pitch |
| `Kit(folder, mics, keys)` | sampler.py | a multi-mic drum kit, each mic rendered through its own SFZ with its own gain and processing |
| `Sing(tracks, takes)` | players.py, sing.py | DiffSinger voicebanks run directly on onnxruntime, wordless; each take one singer |
| `Bowed(recordings, tracks, bite=, style=)` | bowed.py | a solo string bowed stroke by stroke from a library's single-note recordings |
| `Whistle(tracks)` | whistle.py | a person whistling, built from scratch |
| `Honk`, `Hiss`, `Slap` | honk.py | a goose's call, hiss and feet, built from measurements of real geese |
| `Feet`, `Hands` | crowd.py | a crowd walking or clapping in time, each person their own timing and sound |
| `Stack(players)`, `Reshaped(player, fn)` | players.py | several players as one part; a player given the notes changed (held longer, moved, left out) |

**The room** (`hall.py`). In a real hall the reverberant sound is about the same wherever a source stands, while
the direct sound falls 6 dB per doubling of distance and loses its highs to the air, and a far source's first
reflections arrive close behind it. `place()` models exactly that: the direct sound panned, divided by distance and
lowpassed by it, and a send to the room delayed less the further away the source is. The room is a recorded stereo
impulse response (its own direct sound removed) or a synthetic one.

**Mastering** (`render.py`, `clip.py`): a 25 Hz high-pass, then levelled to an integrated loudness measured by
ffmpeg's EBU R128 filter, through a look-ahead limiter. Clips cut for comparison are levelled the same way, so they
differ in sound, not in loudness.

## The routes, and how each did

Times are from the studio's pieces on a Ryzen 5 9600X with an RTX 5070.

| Route | Good at | Bad at | Time |
|---|---|---|---|
| Engine, re-placed | shows what placement alone does | a choir is still one fixed "ah": in Quire's close the inner parts were glimpsed 16-37% of their time | about a minute for 2:42 |
| Samples (Sonatina) | strings, horns, timpani, cymbals: real sections, real attacks, rolls | its chorus is one vowel, a pad more than singers; slow attacks; tops at C6 | seconds a part |
| Singers (DiffSinger) | separate voices you can follow, each with its own timbre, vibrato and drift; one voice in four places can literally be one singer | CPU-heavy; each bank falls apart outside its range; wordless here | about half real time per singer: Quire's 19 takes in 7 minutes, then re-mixes in seconds from the cache |
| Kit and bass (Naked Drums, Growlybass) | a tight multi-mic kit with velocity layers and round robins; a bass with weight | the kit's raw level is low and wants bus compression; the bass sounds an octave below its key | seconds |
| Generative (SpanSynth-Edit) | one natural-sounding mixture from General MIDI, keeping the notes | mono, 20.48 s windows stitched, no choir in its training data, no control of balance or placement, dry | about 15 s a window once loaded, 3.9 GB of VRAM |
| Bowed | a plain, re-bowed solo line with no swell, repeated notes that differ, graces inside a stroke | one dynamic layer (loudness is level and EQ only); no legato between notes | 80 s of fiddle in about 2 s |
| Crowd | a party walking in step, people clapping, heard as many | made, not recorded: a step is a thud, a knock and a crunch | seconds |
| Built (whistle, goose) | the same every time where that's the point; pitch within a few cents; timing to the millisecond | nothing recorded behind it, only measurements; watch the crest factor | seconds |

## What went wrong, and what fixed it

These are the findings most likely to matter to anyone else doing this. Each was measured, not guessed.

### Sample libraries
- **A library's keys needed measuring before they could be trusted.** Sonatina Symphonic Orchestra 4.0, measured key by key from
  isolated renders: its viola pizzicato sits 31 cents flat from A3 to C4 (one recording stretched over four keys),
  its second violins' B flat 3 29 cents flat and C4 26, its solo bass pizzicato 8-18 flat below D3 and 4-10 sharp
  above, the contrabassoon's E flat 2 19 flat, the clarinet 7-10 sharp in its low register. Against anything
  exactly in tune (a built sound, a synth) that shows. `SFZ(..., tune=(t0, t1))` measures each key's pitch from
  t0 to t1 seconds after its onset (early for a pluck, whose pitch settles as it dies; later for a held note) by
  following the fundamental's phase, caches it, and bends each note back; checked to within 0.3 cents.
- **Some patches stop at note-off.** Sonatina's pizzicato, solo bass and glockenspiel choke within about 10 ms of
  note-off, so a composer's short pluck is cut dead. Held longer (`Reshaped`), they ring and decay as recorded.
- **Keys aren't always where they say.** Sonatina's glockenspiel sounds two octaves above its key
  (`transpose=-24`), Growlybass one octave below (`transpose=12`), and Sonatina's flute sample files are named an
  octave under what they sound.
- **A wind patch's long release is the recording's room.** A wind note stops when the breath does, so
  `variant(sfz, ampeg_release=0.09)` writes a copy with a short release and lets the hall do the rest.
- **Slow speaking.** Sonatina's sustained strings take up to 300 ms to speak, marcato 30-70 ms. Each slow part
  leans ahead by its measured speaking time (`advance`); an onset check (the spectral-flux peak of each part's stem
  nearest each score onset) then put every part within about 10 ms of the engine's ticks. A level-based onset
  check fails on legato parts.
- **Held notes that die.** Sonatina's trumpets and horns fall about 10 dB over the first four seconds of a held
  note; nine-second notes were held up by a level curve. Its vibraphone dies within half a second.
- **Out of range.** Notes past a patch's range are played from its nearest sample with a pitch bend (a wrapper SFZ
  with a one-octave bend range) and listed in `SFZ.stretched`, to tell the composer.
- **Sampled velocity is steeper than a synth's.** A composer's growing velocities plus an octave doubling grew the
  sampled piano 8 dB from its first entry to the last part, where the engine's grew 5; held back by a level per
  section.

### A solo string up close (`bowed.py`)
Written for a walking tune for fiddle, where the patch's sound was wrong in ways worth knowing:
- **A sampled solo string plays a concert player's long note.** Sonatina's solo violins swell in: the sustained
  recordings take 0.2-1.6 s to come within 3 dB of their held level. In the patch, every planted note swelled after
  its bite by a median 4.7 dB (up to 11.7) over its first 0.6 s. So each stroke is built: the bite from the same
  violin's spiccato recording on that note, the tone read from the sustained recording past its swell with its
  level divided out, then the bow's own shape put on (a fade-in under the bite, a slow ease, a 60-70 ms stop, the
  string's ring darkening as it dies). Strokes come within 3 dB of their peak about 20 ms after the beat.
- **One recording per key repeats itself.** Two repeated notes from the patch were the same waveform (correlation
  1.00). Reading from another place in the recording, or from the neighbouring key retuned a semitone, makes two
  strokes.
- **A held non-vibrato note reads as a siren.** Two seconds of a non-vibrato recording, held, reads to an audio
  tagger as a siren (Music 0.01-0.04); every vibrato recording from D4 to A5 reads as a violin (0.39-0.78). With the
  pitch movement taken out, what stays is the harmonics rising and falling as they pass through the body's
  resonances, which the non-vibrato recordings lack and resampling can't put back (the recorded body moves with
  the pitch). So a plain fiddle is the vibrato recordings with each one's own vibrato brought to 4.5 cents
  (`vib_to`: the pitch tracked by complex demodulation and countered in the read rate; the recordings range from 8
  to 27 cents, so a fixed share left some audibly wobbling), and their level flattened over 400 ms rather than 120
  (which also took out about 40% of the movement at a vibrato's rate).
- **The first build was too still.** The listener (`../listen`) heard it as a clarinet, trumpet or harmonica
  (Violin 0.06-0.09, where real fiddlers score a median 0.76). Measured on real folk fiddlers (field recordings and
  78s, analysis only) against the builds, the fiddle's part alone:

  | | real folk fiddlers | first build | revised |
  |---|---|---|---|
  | pitch inside a note, std | 2.5-6.5 cents | 1.1 | 5.6 |
  | a note's start | from 5-40 cents below, settled in 20-75 ms | on pitch | 5-16 below, settled in 25-50 ms |
  | harmonics' level movement over 50 / 150 ms | 0.6-1.3 / 1.9-3.2 dB | 0.3 / 1.0 | 0.9 / 2.1 |
  | noise between harmonics, held / first 30 ms | 18-29 / 13-26 dB under | 34 / 23.5 | 28.8 / 21.8 |
  | level dip between notes | 6-12 dB | 11.4 | 8.8 |

  So the finger (`scoop`: each stroke starts below and settles; `wander`: a few cents of irregular movement, since
  "hardly any vibrato" in real playing is still 5-7 cents) and the hair on the string (`noise`: bow noise 25 dB
  down, pulsed at the string's period and shaped by the recording's own spectrum, and a scratch at the start, gone
  in about 35 ms). Without the scratch the listener heard trumpet and saxophone. Revised, it read as a violin at
  the real fiddlers' median.
- **A slow stroke speaks slowly.** A quicker, harder onset (from reel players, whose strokes reach full level in
  35-55 ms) moved it toward brass; a 70 ms fade-in under a light bite read as a violin. Leaving out the spiccato
  bite read as pure brass: it is the one recorded bow start the library has.
- **Still strings held apart sound like reeds.** Two fiddles held 7 and -6 cents off the tune over a still drone
  read as an accordion (0.30), a musette's detuned reeds. Wandering a few cents about +4 and -3, with the same life
  as the lead, they read as violins (0.57, peak 0.80).
- **Graces belong inside a stroke**: a half-sixteenth grace before a long note is a 6 ms step in pitch at the start
  of that note's stroke, not a new bow.

### Singers (`sing.py`)
- **Running DiffSinger without OpenUtau.** A voicebank holds an acoustic model (phonemes, their lengths and a pitch
  curve in, a mel spectrogram out), a vocoder, and for some banks a variance model predicting voicing and tension.
  For wordless singing no phonemizer is needed: each note is one vowel, the inputs passed as OpenUtau passes them.
  The pitch curve is written from the notes as a singer moves: a glide of 70-120 ms into each new note starting
  just before it, a small scoop at a fresh onset, vibrato of 22-32 cents at 5-5.8 Hz growing once a held note
  settles, a few cents of slow wander, each seeded per singer so a section is several people. Gaps under 0.1 s are
  legato; a repeated pitch keeps a 50 ms break so it is sung again. Loudness follows velocity, and so does timbre
  where the bank allows it (blending a bank's soft, normal and power voices; tension).
- **Long sung notes fall apart in one take.** A 13 s vowel fell apart into noise. Notes over 5 s are sung as
  overlapping takes crossfaded over 0.8 s, as a choir staggers its breathing anyway.
- **Each bank has a range it falls apart outside.** Hoshino Hanami falls apart above C6 at her own formants. She
  was trained with ±20 semitones of pitch-shift augmentation, and telling the model her formants are shifted up as
  she climbs (none to G5, about +6 semitones by E6, as sopranos modify the vowel there) brought a held E6 from 21% of
  its energy in harmonics to 79%. Even so she sings the E6 12-15 dB under the D6 before it, about half breath, and no
  formant shift short of a child's voice changed that; a 9 dB lift on that note was audible but still breathy. (A
  cleaner fix would sing it a tone lower and shift it up; not tried.) Lem is usable E2-F#5 (realistic A2-D5) and
  thinner at E2. For whoever writes the notes: sung lines within about a twelfth, a choral soprano topping out
  around A5-C6, basses not below A2.
- **Humming works on every bank's nasals** (Hanami and Ritsu "N" and "m"; Lem "ja/N", "en/m"): harmonic (0.97-1.00
  of the energy), steady, almost nothing above 1.5 kHz, 6-7 dB quieter than a vowel, as real humming is. Calibrated
  on "a", hums still differed by about 10 dB between banks and phonemes, so `calibration()` now levels each bank on
  the vowel it sings.

### Built sounds (`whistle.py`, `honk.py`, `crowd.py`)
- **A built sound's crest factor mattered.** Harmonics added in cosine phase make one tall spike a cycle: the first
  goose honk measured 19 dB from peak to level where Sonatina's trumpet measures 9-11, its bassoon 9, its oboe 7, so
  a master limiter would have clamped every honk and ducked the band under it. Spreading the phases half way toward
  Schroeder's brought the held tone from 13.6 to 10.8 dB without touching the spectrum, and a soft clip 10 dB over
  the held level gives the blats an edge instead. Saturating a pulse-like wave darkens it: a tanh at drive 1.6 took
  10-20 dB off the 14th-20th harmonics.
- **A goose: dark, two sounds, and where geese honk.** The first honk (a steady, bright reed tone, strong harmonics
  to 2.5 kHz) read to the listener as a car horn and to CLAP as a trumpet. Measured on 31 real goose recordings
  (xeno-canto, analysis only), a Canada goose's call is a rough "ha" switching in 5-10 ms to a tonal "HONK" (HNR
  17.5 dB), its harmonics strongest at 0.8-1.6 kHz and 28-36 dB down above 2 kHz, its pitch arriving 25 cents under
  and falling 40-75 cents as it closes; long farmyard calls keep catching (period doubling, breaks into noise).
  `honk.py`'s docstring has the whole table and how each is built. Rebuilt that way, the car horn fell from 0.56 to
  0.13 for the honk alone, and CLAP's general model put "a goose honking" first. But the notes had been written an
  octave below where geese honk (233 and 311 Hz; Canada geese call at 450-650): real calls lowered ten semitones
  with their throat kept read as geese only a third of the time. The composer raised the honk an octave. Even
  there, the tagger never named the build a goose (0 of 36 honks, against 53% for real calls laid into the same
  places). So the register was needed and isn't enough; what's left wasn't found. The example piece's goose,
  alone at B flat 4 to E flat 5, reads the same way.
- **A whistle is pitch movement, not timbre**: nearly a sine on a skirt of breath noise. What makes it a person is
  the glide between joined notes (20-60 ms, longer for wider leaps), the scoop into a phrase, the dip in the air at
  each new note, a slow light vibrato. Timed so the pitch crosses half way before the beat, it is heard on it. Real
  whistlers (sixteen from the MLEnd set, eight from 78s) have their second harmonic a median 42 dB down and whistle
  at 0.9-4 kHz; the first build was purer and hissier than people (Flute 0.76 to the tagger), the revised one 0.53.
  The tune it was for sat at 0.5-1 kHz, a flute's low register; an octave up Flute fell to 0.33 and Whistle (the
  object) rose to 0.64, but Whistling (a person) stayed near 0 at either pitch. The example writes its tune where
  people whistle (D6-D7), and the tagger hears Whistle 0.80 there.
- **Nothing free records a party walking or clapping in time**, so `crowd.py` makes each from a dozen people with
  their own timing (12-16 ms spread), strength and sound.

### Mixing
- **A composer's synth stayed where the sound was the material.** Glass sounds designed for a piece are exact; samples
  can't beat them at being glass. Where a sound is an instrument, samples win. Layering works when each gives what
  the other lacks (a sampled vibraphone's mallet attack on an FM bell's long ring).
- **Layers that must stay apart need different families, not only registers.** Sampled double basses under the
  celli's fifths fused with them into one section; the composer's saw drone, the only sound of its kind, stayed
  itself.
- **Echoes that land on the grid blur it.** A dotted-eighth echo repeated each note exactly where the next note of
  a 3:3:2 figure fell; dropped.
- **A cut needs its room cut too.** Notes stopping isn't a dead stop while the room and the samples' release tails
  ring on. `CUT` gates those parts and their reverb together (about 12 LU down within a few milliseconds; in one
  piece over 60 dB down 5 ms after the cut and digital zero from 31 ms); `cut_gate` stops a part's dry sound and
  leaves the room it already fed ringing.
- **The last, biggest part needs room made in it.** With thirteen parts playing, a piece's structural layers got
  about 10% glimpse share each while the tune, the high line and the kit took 25-35%. Long high notes and a tune
  stand out with less level, so they gave a dB or two and the layers came up.
- **Tone against references.** Band energies were set beside the composer's draft and a commercial production
  (`mix_bands.py`); the samples came out darker at the top than the synth renders, and a 2.5 dB shelf above 5 kHz
  (4.5 dB in the biggest section) put it between them.
- **Silence had to be checked in the file, not the mix.** libsndfile floors negative floats when writing 16-bit, so silence
  written from floats came out as a stream of -1s (a half-LSB offset); `clip.save_mp3` rounds to integers first.

### Generative (`generative.py`)
SpanSynth-Edit (QMUL, 2026) renders General MIDI as one mixture, continuing from a stretch of another render given
as timbre context. Whether it keeps the notes was measured, not assumed (`notes_kept.py`, below): on Quire's
loudest passage, pitch-class precision 0.95 and recall 0.90 (the sampled render 0.95/0.68, singers 0.93/0.84, the
engine 0.91/0.86); in its close, exact pitch 0.95/0.93. So it performs the notes rather than recomposing them, at
least on writing like that. On the example piece (all pitched parts given to piano), 0.99/0.84.

## The checks, and how far each goes

None of these says how a render sounds; they say whether something specific is there.

- **Glimpse share** (`glimpse.py`, `render.py --glimpse`): for each part, the share of its time-frequency spots
  where it is at least 3 dB above everything else together (Cooke's glimpsing model of following a voice in
  noise). Good for "can this part be made out"; can't say whether a balance is musically right, and a part meant
  to fuse scores low on purpose. Quire's close, top/second/third/lowest voice: engine render 75/34/13/19%, samples
  51/46/20/25, singers 74/29/25/35. Its floor is 80 Hz: Still Compiling's deep notes (E1, 41 Hz) read near zero at
  any level, 11-21% when measured from 30 Hz.
- **Notes kept** (`notes_kept.py`): Basic Pitch transcribes a render and mir_eval scores it against the exact
  score, with a render that keeps the notes by construction measured the same way as the baseline (transcribing a
  dense mix is itself unsure). Onset scoring fails for slow-attack choirs and strings (they miss a 100 ms window,
  so the clean-attack engine render scored best); what counted is pitches sounding frame by frame, each score note
  from 150 ms after its onset. On the example: the engine sketch 0.98/0.99 pitch class, the built performance
  1.00/0.95, the sampled one 1.00/0.98 (its exact-pitch score is lower because that plan plays the tune an octave
  down).
- **The listener** (`../listen`): what a stretch is heard as by models trained on real recordings, with each kind
  of answer's measured reliability. Most of the corrections above to the fiddle, the goose and the whistle started
  from it plainly not hearing what was asked.
- **Balance and tone beside an approved mix** (`mix_stems.py`, `mix_bands.py`, by Fable 5.2): each part's level in
  chosen stretches, and loudness, crest, width and nine bands' share of energy, to set a new mix beside one a
  listener has already approved. A mix can't be heard by a model, but it can be compared number by number.
- **Pitch of sung notes** (a scratch check while building): every note within about 20 cents of the written pitch.

## What helps from whoever writes the notes

What the performer found it could use, as the composer came to write for it:
- **Say in words what should be heard**: who leads, near and far, what a passage should feel like. That is what a
  plan is read from. Gains, sweeps and reverb sends in a script are read as hints of intent, not as a mix.
- **Ranges**: sung lines within about a twelfth; basses not below A2; a creature, voice or real instrument where
  the real one sounds (the goose, the whistle).
- **Name each track's instrument** (labels in MIDI, `LABELS` in an engine script). A track that is really two
  instruments by range gets split by the plan.
- **Spread registers in the biggest section**: there, parts sharing an octave can only be told apart by timbre;
  level is the performer's lever, register the composer's.
- Small conventions that saved words: notes nearly touching (a gate of 0.99) are sung legato (`sing.py` joins gaps
  under 0.1 s), and six or more timpani hits in a row on one pitch, every sixteenth, were played as the library's
  roll by that piece's plan.

## Which files to lift

| For | Take |
|---|---|
| Reading MIDI, a notes JSON, or an engine script into one structure, with bars and a tempo map | `score.py` |
| Rendering any SFZ instrument offline, with per-key retuning and out-of-range notes bent in | `sampler.py`, `paths.py` |
| Singing with DiffSinger voicebanks without OpenUtau | `sing.py` (+ `Sing` in `players.py`) |
| A solo string that sounds played, from a sample library's single notes | `bowed.py` |
| Placing dry parts in a room by distance, with a recorded or synthetic IR | `hall.py` |
| Levelling clips to the same loudness for side-by-side listening | `clip.py` |
| A whistle, a goose, a crowd's feet and hands, from scratch | `whistle.py`, `honk.py`, `crowd.py` |
| A numpy synthesiser and sequencer for writing pieces as code, with a seamless game-loop export | `engine.py` |
| The whole pipeline: plan, players, rooms, cuts, master | `render.py`, `players.py`, `dsp.py`, and an example plan |
| Whether a render keeps the notes; whether a part can be made out | `notes_kept.py`; `glimpse.py` |
| Comparing a mix's balance and tone with an approved one | `mix_stems.py`, `mix_bands.py` |
| General MIDI to a natural-sounding mixture with SpanSynth-Edit, in stitched windows | `generative.py` |

## What it depends on

Python packages are in `requirements.txt` (the core), `requirements-singers.txt` (onnxruntime, PyYAML) and
`requirements-check.txt` (Basic Pitch and mir_eval, in a Python 3.11 environment); ffmpeg must be on PATH. Nothing
third-party is in this repository: each library is fetched from its source and named by an environment variable
(`paths.py`). Each source's terms were read on 2026-11-20; check them again before publishing anything.

| What | Where | Terms | For published music |
|---|---|---|---|
| sfizz 1.2.3 (`sfizz_render`) | github.com/sfztools/sfizz releases | BSD-2-Clause | a tool; nothing on output |
| Sonatina Symphonic Orchestra 4.0, by Mattias Westlund (2011), developed by Peter Eastman | github.com/peastman/sso (release v4.0) | Creative Commons Sampling Plus 1.0 | allowed, commercial too; not in advertising for anything but the piece and its makers; credit naming the work and its original author, wherever comparable credits appear and as prominently |
| its Grand Piano (Akai's samples) | inside the Sonatina release | public domain (its README) | nothing beyond Sonatina's credit |
| Naked Drums, by Wilkinson Audio (SFZ by kinwie) | github.com/sfzinstruments/WilkinsonAudio.NakedDrums | CC BY 4.0 | allowed; credit Wilkinson Audio and the licence |
| Growlybass, by Karoryfer Samples | github.com/sfzinstruments/karoryfer.growlybass (v1.002) | CC0 1.0 | nothing required |
| Voxengo IM Reverbs (impulse responses: a church, a salon, outdoors, a damped room) | voxengo.com/impulses | Voxengo's terms | royalty-free for any use; don't sell or redistribute the files |
| Hoshino Hanami ~AI❤dol~ for DiffSinger v1.0, by Lotte V | lottev.moe (download link in her release post); terms in github.com/lottev1991/LotteV-Voicebank-Update-Repo | Team L❤VE Voicebank License and Terms of Use | commercial and non-commercial allowed; credit Lotte V; no political or hateful use; don't reupload the bank |
| Lem the Shapeshifter DS 2.5, by wik_wav | wik-wav.neocities.org/lem-utau-voicebank; terms at wik-wav.neocities.org/lem-voicebank-tos | Lem V4 terms | commercial allowed; state the bank's name exactly and credit the source bank "澪夢レムV4 / Lem V4"; no NFTs or crypto; takedown on request |
| Namine Ritsu DiffSinger Ver.1.0.1, by Canon (variance model by Chikano) | canon-voice.com (NamineRitsu_DiffSinger.zip); terms canon-voice.com/terms/ | Canon's terms for Namine Ritsu | commercial allowed; no credit needed; takedown on request |
| PC-NSF-HiFiGAN 2025.02 (the vocoder for Lem and Ritsu; Hanami carries her own) | github.com/openvpi/vocoders releases (ONNX) | weights CC BY-NC-SA 4.0 | the licence covers the weights, not audio made with them (OpenVPI's maintainer, openvpi/vocoders issue 4) |
| SpanSynth-Edit (code, weights, HeartCodec) | github.com/mimbres/spansynth-edit (commit f593bf2), huggingface.co/mimbres/spansynth-edit | Apache-2.0 | nothing restricts output |

**Voicebanks may not be redistributed**: fetch each from its maker. A credit line used for a piece performed by the
singers route: *Orchestra: Sonatina Symphonic Orchestra by Mattias Westlund (CC Sampling+ 1.0). Voices: Hoshino
Hanami ~AI❤dol~ for DiffSinger (Lotte V), Lem the Shapeshifter DS 2.5 (澪夢レムV4 / Lem V4), Namine Ritsu
DiffSinger (Canon).*

Left out at the time, and why: TGM voicebanks forbid generative-AI work; Miyo and Peiton need a paid licence for
commercial use; Laru Mine, Nishiren Gard and Ruko Yokune need permission and bar religious use; Vevo2 is
non-commercial and no-derivatives; Spitfire LABS, BBC SO Discover and Muse Sounds need accounts; OpenAIR's IR library
was offline; Stable Audio 3 needs a login and its display clause was unclear for published music. Paid options
seen for a choir with words, not tried: Synthesizer V Studio 2 Pro with Dreamtonics' choir voices, Cantai.

## Environment variables

`PERFORM_SFIZZ` (the `sfizz_render` executable), `PERFORM_SSO` (Sonatina's instrument folder, for relative SFZ
paths and `bowed.py`), `PERFORM_VOCODER`, `PERFORM_BANK_<NAME>` (a voicebank's folder), `PERFORM_IR` (the example
plan's room), `PERFORM_SPANSYNTH` (the `spansynth-edit` command), `PERFORM_STATE` (where measured tunings, bank
levels and wrapper SFZ files are kept; default `perform/.state`). Nothing is ever written into a library's folder.

## Credit

Built by Claude Opus 5.5 agents for Studio Quire, November 2026: the performer (score reading, players, sampler,
singers, room, render, checks, the generative trial), then the bowed string, the crowd, the whistle and the goose,
each revised by a later Opus 5.5 performer after the listener's readings. `engine.py`, `mix_stems.py` and
`mix_bands.py` are Claude Fable 5.2's (the engine was first written for a game's music, then the one the composer's
pieces were written in). Made standalone, with the MIDI and JSON readers and the example piece and plans, by
Claude Opus 5.5 in December 2026. MIT licence, like the rest of this repository.
