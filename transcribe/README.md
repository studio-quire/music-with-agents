# Scores from recordings

A recording in, a text score out: the tune (sung and played apart), the bass line, chord symbols, a drum pattern, where the accompaniment strikes, which bars sound alike, sections and key, a rough guess at who plays, and on every part a mark of how far it can be believed. The score is in the plain-text format the rest of this repository uses ([`../scores/FORMAT.md`](../scores/FORMAT.md)), so a model can read a transcribed song the way it reads a MIDI file or a written score.

This is an account of how that was built and how well it worked, measured against recordings whose notes were known. It was made in November 2026 inside Studio Quire's "corpus composing" project, where Claude Fable 5.2 read real music as note-level text before composing in a style. Much of the music it wanted to read (anime and game songs, producer music, film and choral music, dungeon synth) has no notes anywhere, so an Opus 5.5 agent built a route from the recording itself, measured it, and wrote each score with its doubts in the header. The code here is that route made standalone. Nothing in this folder contains anyone's music: the test recordings and the scores made from them stayed private.

## What a score from audio looks like

Here are the opening lines of a score of a synthetic test mix this folder can make for itself (`truth/synth_truth.py`), run through the whole route:

```
# synthetic test mix | synthetic | TEST | 128.1 BPM | 4/4 | bars 1-13 | source: audio (truth/synth_truth.py), transcribed by machine
# bar numbers count from 1 at the first bar with notes; positions in sixteenths ...; '?' = a note only one of the transcribers heard (low confidence); ...
# tracks: lead(62, 1% ?) bass(55, 50% ?) chords(12 changes) | drums: 192 hits (k=kick s=snare t=tom h=hat r=ride c=crash p=perc); voice = the sung tune, lead = the tune where an instrument carries it (SheetSage2 tells them apart)
# made by transcribe/route.py: beats, bars, tune, chords, key and sections from SheetSage2 (m-a-p 2026); bass from Basic Pitch on Demucs's bass stem; ...; not transcribed: the inner parts' pitches, voicings, counter-lines, lyrics
# how far to trust each part: measured on recordings whose notes are known (transcribe/README.md); roughly, grid and tune rhythm good, ...
# key (SheetSage2): C major
[1]  (section: intro; plays (rough): acoustic bass, acoustic guitar, bass)
chords: 0 Am
lead: 0 e5/4 4 d5/2 6 c5/2 8 b4/6 14 c5/2
bass: 0 a2/5 8 a2/5 14 e3?/2
accomp: x...x.x.x.....x.
drums: *...*...*...*... | h: ..x.x.x...x.x.x.
```

What audio adds to the shared format: `voice` and `lead` rows (the tune where a singer carries it, and where an instrument does); a `chords` row with a symbol where the harmony changes; `?` on a note no second transcriber heard; an `accomp` row of x's where the accompaniment strikes, with no pitches; `(sounds like bar N)` where a whole bar's audio matches an earlier one; `section:` and `plays (rough):` notes at the bars where they start; and header lines saying what made each part, what isn't there, and, where the beat was counted at half speed, how to read it. A `song.mid` beside the score holds the same transcription for listening back. (The bar above shows two of the route's habits: a `*`, kick and snare together, on the first beat where there is only a kick, because the snare detector hears some of the kick; and a `?` on the bass's last note, which the other transcriber missed.)

## The route, stage by stage

Each stage loads one model, writes its output to a work folder, and frees the GPU; `route.py assemble` then chooses and combines. A four-minute song took about two minutes of GPU time (peak 3.4 GB) and a minute of CPU on an RTX 5070.

| part of the score | made by | from |
| --- | --- | --- |
| stems | Demucs htdemucs_ft: vocals, drums, bass, other | the mix |
| beats, bars, meter | SheetSage2's beat and downbeat events, made into bars by `make_grid` | the mix |
| tune | SheetSage2's melody, its vocal and instrumental tracks kept apart as `voice` and `lead`; each sung phrase's octave from Basic Pitch on the vocal stem | the mix |
| `?` on a tune or bass note | no second transcriber heard that pitch class within 70 ms (YourMT3+ on the mix, Basic Pitch on the vocal and other stems) | |
| chords, key, sections | SheetSage2 | the mix |
| bass | Basic Pitch, the lowest note at each onset | the bass stem |
| drums | onsets of spectral flux by band: under 150 Hz kick, 180-3500 Hz snare and claps, over 7 kHz hats | the drum stem |
| accomp | onsets of spectral flux, no pitch | the other stem |
| sounds like bar N | bar-by-bar similarity of chroma, onset strength and timbre, at 0.88 | the mix |
| plays (rough) | YourMT3+'s instrument labels, per 8 bars | the mix |

**Separation.** Demucs splits the mix into vocals, drums, bass and everything else. The stems feed the parts SheetSage2 doesn't give (bass, drums, accompaniment rhythm) and give second opinions on the parts it does. An earlier attempt in the same project had found Demucs no help on dungeon synth, where everything but bass and drums lands in one stem; in produced pop and electronic music the stems were what made the bass and drum rows possible.

**Beats and bars.** SheetSage2 (m-a-p, October 2026) is a lead-sheet transcriber built on the MERT-v2 music encoder: from a whole mix it gives beats, downbeats, melody, chords, key and sections. `make_grid` takes its beats and downbeats, chooses one meter (the commonest count of beats between downbeats) and places the bar lines where the downbeats agree best, deciding again every eight bars so that a dropped or added beat moves them rather than throwing every later bar off. Beat This! (CPJKU, 2024) also runs, only as a check: where SheetSage2 counts half the tempo Beat This! hears, the score's header says so. That matters because SheetSage2 writes its tune on a grid of four steps to its own beat; counted at half tempo, those steps are eighth notes and a sixteenth-note syncopation lands on a neighbouring eighth. The answer found was to run SheetSage2 again on the recording slowed to 0.75 (ffmpeg's `atempo`, pitch kept) and map its times back (stage `ss2slow`): on a fast sung song it had counted at 87, the slowed run counted 174, the felt tempo. On three songs with known sung lines the slowed run was as good as the normal one (pitch class 0.96-0.97 both ways), so slowing costs little; when to use it automatically wasn't tested on a case with ground truth, so `assemble` uses the slowed run only where one has been made.

**The sung tune.** SheetSage2's vocal melody has the right rhythm and pitch classes but no reliable register: its training tunes carry none. In all eight songs with an exact sung reference it put the line an octave above the real one, so exact pitch was 0.00. Basic Pitch (Spotify) on the vocal stem heard the real octave, so `fix_octaves` gives each SheetSage2 note the octave the stem's notes vote for at its onset, then takes the median of the votes within three seconds so a phrase keeps one register. Exact pitch went from 0.00 to 0.96.

**Played lines.** Where an instrument carries the tune, SheetSage2's instrumental track becomes the `lead` row with SheetSage2's own octave, because no correction helped (below): read its intervals and contour as good and its register as unknown. The bass is Basic Pitch on the bass stem, cut to one line by taking the lowest note at each onset; its octave is the stem's.

**Chords, key, sections.** SheetSage2's, its Harte labels (`E:min`, `G:maj/3`) rewritten in the short form the scores use (`Em`, `G/B`), one symbol where the harmony changes.

**Drums and accompaniment.** No drum model beat a plain method on these mixes: onsets of the spectral flux of the drum stem in three bands, with thresholds set on six rendered rhythm-game mixes. Where the drum stem is only what leaked from other instruments (music without drums, or a drumless passage), its onsets aren't drums, so they're kept only where the stem is within 15 dB of the whole mix over two seconds. The `accomp` row is the onset rhythm of the other stem, with no pitches: it shows how the inner parts move, which the score's notes leave out.

**Form and who plays.** Each bar becomes a vector of chroma, onset strength and the first MFCCs on a sixteen-step grid; bars at cosine similarity 0.88 or more are marked as sounding like the earlier one. YourMT3+ (Chang et al., 2024), a multi-instrument transcriber, labels its notes with instruments; the commonest per eight bars become `plays (rough)`.

**Doubt marks.** A tune or bass note gets `?` when no other transcriber (YourMT3+ on the mix, Basic Pitch on the stems) heard the same pitch class starting within 70 ms. The header carries the rest: what made each part, the trust line, the grid note, and what wasn't transcribed.

**What isn't transcribed.** The inner parts' pitches, voicings and counter-lines; fills, toms and cymbals; lyrics. MuScriptor (Kyutai and Mirelo, July 2026), reported far ahead of YourMT3+ on full multi-instrument transcription of real recordings (multi-instrument F1 48 against 22), is the one tool found that could add the inner parts. It was deliberately not used: its weights are gated behind terms that forbid transcribing music without having all the necessary rights, and the music here wasn't the project's own.

## How well each stage worked

A note counts when its onset is within 50 ms (a sixteenth at 180 BPM is 83 ms) and its pitch matches: exactly, by pitch class (octave forgiven), or not at all (rhythm only). "Found" is the share of the reference's notes the transcription has; "right" is the share of the transcription's notes that are in the reference. Each figure was set beside chance: the same transcription moved a beat later (an eighth for drums, a bar for chords), where key, register and density still agree but the notes don't. Medians over pieces, quartiles in brackets. The three kinds of reference are described in the next section.

| part | dense electronic music (13 rendered rhythm-game mixes) | sung J-pop (8 songs, the producer's own vocal MIDI) | lead sheets on recordings: J-pop/anime (11), electronic (12), band (10), orchestral (9) |
| --- | --- | --- | --- |
| beats / bar lines | 0.98 / 0.98 [0.97-0.98] | 0.99 / 0.97 | 1.00 / 1.00 (orchestral beats 0.96); bar lines lost in 4 of 42 sections, partly in 1 |
| tune, rhythm (onsets) | 0.92 found [0.72-0.98] | 0.98 | 0.95, 0.99, 0.96, 0.98 |
| tune, pitch class | found 0.78 [0.64-0.89], right 0.74 [0.51-0.85] | found 0.97, right 0.79 (0.89 for the voice track alone; the rest is the lead track's notes in intros and breaks) | found 0.89, 0.94, 0.81, 0.95 |
| tune, exact pitch | found 0.57 [0.22-0.78], right 0.46 (chance 0.03) | found 0.96 (range 0.78-0.97) in the sung octave | not testable (the lead sheets' octave is relative) |
| tune notes that are notes of one real line | 0.83 by pitch class, 0.65 exact | | |
| `?` on tune notes | 13% of notes; unmarked right 0.70, marked right 0.26 | 8%; unmarked right 0.86, marked 0.72 | |
| bass, per beat (the pitch class sounding most) | 0.83 [0.59-0.92] (chance 0.24) | | |
| bass, note by note (pitch class) | found 0.56, right 0.64 (chance 0.30) | | |
| chords, root | 0.64 [0.62-0.79] (chance 0.20), against chords read from the notes by template | | 0.87, 0.82, 0.92, 0.95 (chance 0.07-0.13), against the lead sheets' chords |
| chords, major/minor | 0.51 | | 0.82, 0.82, 0.92, 0.95 |
| kick | found 0.98, right 0.87 (chance 0.22) | | |
| hat | found 0.95, right 0.88 (chance 0.64) | | |
| snare and claps | found 0.54, right 0.32 (chance 0.29): weak | | |
| accomp onsets | right 0.74, found 0.53 (an absent x says nothing) | | |
| sounds like bar N | the two bars' notes at least 70% alike in 0.84 of cases; finds 0.59 of the bars that repeat 90% or more | | |
| who plays | piano named when present 0.85, right 0.69; synth leads named 0.61, right 0.97; strings and guitar "heard" where synths play (right 0.23, 0.27); brass and flute not usable | | |

Drum figures come from the six rendered mixes with long stretches of complete drum truth, and the band thresholds were set on those same six, so they flatter a little. Live kits weren't measured.

What that meant for reading a score:

- **The grid can be leaned on.** Bar lines were right (downbeat F 0.9 or more) in 55 of 63 test pieces. In 3 more the beat was counted at half the reference's rate with the bar lines still right, which is a notation choice. The failures: the beat lost in two orchestral pieces, double tempo once (a sung song counted at 260 for 128), the bar line on the wrong beat in parts of three, and two lead-sheet sections where nothing matched at the right tempo, most likely misaligned references. When the grid fails, every position in that stretch is off, and it shows as a tune sitting strangely across bar lines.
- **The tune's rhythm and pitch classes are the strongest part**, sung or played. In sung pop the voice track is near exact. In dense electronic mixes about three quarters of what is printed is right by pitch class and 83% of it is a real line of the music; the rest is the tune moving to another instrument, or an arpeggio or counter-line taken for it.
- **Register:** read `voice` octaves as right, `lead` octaves as uncertain (a whole octave off in about a third of the electronic pieces), intervals and contour of both as good.
- **`?` means more in instrumental tunes than sung ones** (26% against 70% right in the electronic mixes; 72% against 86% in sung lines).
- **The bass** gives the harmonic bass line (which note sounds under each beat) better than its exact rhythm.
- **Chords** were good on human-labelled sections (root 82-95%) and weaker against the rendered mixes (64%), where the reference itself was read from dense notes by template and is rougher.
- **Drums:** kick and hat patterns hold; the snare row misses about half and a third of what it prints is wrong.
- **Form:** a "sounds like bar N" is usually true; its absence says little.
- **By kind of music:** sung J-pop and rock was where the route did best. Dense electronic music with instrumental leads kept the tune's rhythm and pitch classes but lost its octave and sometimes the line itself. Orchestral and film music did well on the sections that worked (0.90-1.00 by pitch class) but two of nine failed with the beat lost (an epic choral piece at 0.25, a television theme's closing credits at 0.10), so choral and epic music was the least certain kind measured. Dungeon synth, which has no ground truth anywhere, wasn't measured.

On one real target with a crowd-made lead sheet of two of its sections, the tune was 92% and 75% right by pitch class and chord roots 72%, but only after the lead sheet's alignment was moved by 80 ms (fitted on onsets alone): a reference a few frames off made the route look much worse than it was, and the two test sections that matched nothing at the right tempo looked like the same thing. Checking a reference's alignment became part of measuring.

## How the ground truth was made

Three kinds of reference, each with its own weakness, so that no one kind's blind spot decided the figures. The builders are in `truth/`; `measure.py` and `trust.py` do the scoring.

**Rhythm-game charts rendered to audio** (`truth/bms_truth.py`, measured with `measure.py multitrack`). A BMS package is a chart plus the producer's own sound slices, one per note or hit ("keysounds"). Rendering every slice at its chart time gives the mix as a player hears it when every note is hit, while the chart says exactly what sounds when; where the producer named the slices with their pitches, every note of a real production is known, and no transcription model has seen it. Thirteen packages whose keysound names give every pitch were used: three artcore tracks and ten electronic arrangements of game music (trance, J-core, hard dance, psytrance, glitch hop, electropop, oriental drum and bass), mixed with their backing audio. Weaknesses: which tracks are "the tune" was chosen from track names by the measuring agent, and the tune moves between instruments (so a broader set of tracks it can move to is measured too, and a "one real line" figure asks whether the printed tune is at least some single track's line); drum truth is complete only where no backing loop or break plays, so drums are measured only there. The names' octaves were checked against the slices' audio track by track, because naming conventions differ about which octave is 4 (29 tracks in ten of the thirteen packages were whole octaves off, some by two or three).

**Lead sheets aligned to recordings** (`truth/leadsheet_truth.py`, `measure.py leadsheet`). Hooktheory's TheoryTabs are crowd-made melody and chords for song sections; the Sheet Sage authors released them with each section aligned beat by beat to a YouTube recording (Donahue et al. 2022; the release is CC BY-NC-SA 3.0). Forty-two sections from the release's test split whose recordings still existed and matched the aligned length: J-pop and anime 11, electronic 12, rock and pop bands 10, orchestral, film and game music 9. Human melody and chords. Weaknesses: SheetSage2's teacher model was trained on Hooktheory annotations with their recordings (its report, appendix B) and nothing says the test split was held out, so these figures may be optimistic; the lead sheets' octave is relative to the key, so one octave shift per section is forgiven and exact pitch can't be tested; a recording that differs from the aligned one by more than 1.5 s was dropped, since a different upload puts every beat in the wrong place.

**A producer's own vocal MIDI on his official videos** (`truth/midi_truth.py`, `measure.py line`). Eight songs by one Vocaloid producer whose guide melodies are published as MIDI: dense J-pop and rock mixes with a synthesised singer, none of them in Hooktheory. The MIDI line is placed on the recording by one constant offset, the one at which the route's tune agrees with it most. That uses the transcription to place its own reference, which could flatter it; with one offset for a whole song the effect is small, and a recording that departs from the MIDI shows as a sag in the agreement through the song, which `measure.py` prints by tenths. The cleanest test of the sung line.

**The measures** (`measure.py`): greedy one-to-one matching of onsets within 50 ms, by exact pitch, pitch class and onset alone; a reference line taken as the top (tune) or bottom (bass) note of its tracks at each onset, with octave doublings allowed; chords compared frame by frame (root, and major or minor); beats and downbeats by mir_eval's F-measure; repeats compared as pairs of bars; instrument families per eight bars from track names. `trust.py` assembles a whole test set under a given set of route options and prints a row per piece and medians per group, which is how each alternative below was compared.

## What went wrong, and what was changed

- **Synthetic tests flattered the first route.** The project's first audio route (the day before) was measured on pieces rendered by its own synthesiser, dry and in two reverbs: the grid was right on all six renders and 74-90% of transcribed pitch classes were right per half bar. On three real tracks the tunes mostly didn't survive. That is why the route here was measured only on real productions, and why `truth/synth_truth.py` is offered as a smoke test and not a measure.
- **The sung line an octave high, every time.** Corrected from the vocal stem (above): exact pitch 0.00 to 0.96.
- **The same correction for played tunes didn't help.** Taking the `lead` row's octave from YourMT3+'s notes (all of them, or the top line, with and without a prior for SheetSage2's own octave) or from Basic Pitch on the other stem gave exact recall 0.38-0.51 against 0.50 untouched on the electronic mixes, and made worse the pieces it already had right. Left as SheetSage2 gives it, and the score's trust line calls its octave unreliable.
- **Moving sung onsets to Basic Pitch's** (to recover sixteenths SheetSage2's grid can't hold) made them worse: exact recall 0.96 to 0.81. Basic Pitch's onsets were the less accurate. Off (`refine=1` to try it).
- **Halving SheetSage2's beats where Beat This! heard half its tempo** fixed one recording and broke four. Left out; the slowed run is used instead where its tempo is half.
- **Beat This! for the grid**: 0.95 beats and 0.84 bar lines (one piece at half tempo), against SheetSage2's 0.98 and 0.98. Kept only as the half-tempo check.
- **Bass from other sources**: YourMT3+ on the mix found 1-9% (it rarely labels electronic basses as bass), YourMT3+ on the bass stem 0.34 by pitch class, pYIN on the stem 0.27, Basic Pitch on the stem 0.56. Basic Pitch kept.
- **Drums from YourMT3+**, on the mix (kick 0.41, snare 0.39, hat 0.10 F) or on the drum stem (0.20, 0.08, 0.08), lost to the band method on these produced mixes. ADTOF, trained on real music with five drum classes, was the obvious next try and wasn't made (its release is TensorFlow and would have needed its own environment).
- **Chords read from the transcribed notes** by template: root 0.52 against SheetSage2's 0.64 on the electronic mixes.
- **References that were off.** Two lead-sheet sections matched nothing at the right tempo; one target's lead sheet was 80 ms off. Neither is a transcription error, and both would have been counted as one without looking.
- **Which notes place a reference.** The MIDI placement was written to use both the route's tune and Basic Pitch's notes on the vocal stem, but the eight references were placed before the stem notes existed, so by the tune alone. Rerunning it with both, while making this folder, moved one song's offset 40 ms later, toward Basic Pitch's onsets. With a 50 ms window that changes the figures, so `midi_truth.py` places by the tune alone, as measured, and `--with-stem` is there to compare.

Every alternative is still an `assemble` option (`python route.py assemble --help`), so `trust.py` can compare them again on a new test set.

## Using it

**Environment.** Python 3.11 with torch for CUDA 12.8 was what ran; `requirements.txt` lists the direct dependencies at the versions used, `requirements-lock.txt` the whole environment. With uv:

```
uv venv --python 3.11 venv
uv pip install --python venv/Scripts/python.exe -r requirements.txt --extra-index-url https://download.pytorch.org/whl/cu128 --index-strategy unsafe-best-match
uv pip install --python venv/Scripts/python.exe basic-pitch==0.4.0 --no-deps
```

(`basic-pitch` asks for TensorFlow, which isn't needed: it runs its ONNX model through onnxruntime. Hence `--no-deps`.) ffmpeg must be on PATH. A CUDA GPU with about 4 GB free is needed for the analysis stages; assembling, scoring and measuring run on the CPU.

**Models, and their terms.** None are included; each is fetched from its authors.

| model | where | terms | what that means |
| --- | --- | --- | --- |
| SheetSage2 | Hugging Face `m-a-p/SheetSage2` (used at revision `b83c3d79`) | weights CC BY-NC 4.0 | non-commercial use only, with attribution; the tune, chords, key, sections and grid all come from it |
| MERT-v2-FullSong, SheetSage2's encoder | Hugging Face `m-a-p/MERT-v2-FullSong`, at the revision SheetSage2's config pins (`d8ba1c74`; SheetSage2 checks the file hashes) | weights CC BY-NC 4.0 | as above |
| YourMT3+ (YPTF.MoE+Multi, "noPS" checkpoint) | the authors' Hugging Face space `mimbres/YourMT3`: `model_helper.py`, `amt/src/` and `amt/logs/2024/mc13_256_g4_all_v7_mt3f_sqr_rms_moe_wf4_n8k2_silu_rope_rp_b36_nops/` | GPL-3.0 on the authors' GitHub (the space's card says Apache-2.0), so treated as GPL-3.0, code and checkpoint | `yourmt3.py` only imports it at run time (its settings and calls follow the space's `app.py` and `model_helper.py`); distributing a program built on it brings GPL obligations |
| Demucs htdemucs_ft | fetched by the `demucs` package on first use | MIT | |
| Basic Pitch | inside the `basic-pitch` package | Apache-2.0 | |
| Beat This! (`final0`) | fetched by the `beat-this` package on first use | MIT | |

So the route as built is for non-commercial use, because its spine is SheetSage2. Without it, what's left (Demucs, Basic Pitch, Beat This!, and YourMT3+ under the GPL) was measured weaker at every part SheetSage2 gives (beats 0.95 and bar lines 0.84 from Beat This!, chord roots 0.52 from notes), and nothing here replaces its tune.

Fetching them, for example:

```
huggingface-cli download m-a-p/SheetSage2 --local-dir models/sheetsage2
huggingface-cli download m-a-p/MERT-v2-FullSong --revision d8ba1c745e733b3908ce6ad16ebeb17ac7600a42 --local-dir models/mert2
huggingface-cli download mimbres/YourMT3 --repo-type space --local-dir models/yourmt3 --include "model_helper.py" "amt/src/*" "amt/logs/2024/mc13_256_g4_all_v7_mt3f_sqr_rms_moe_wf4_n8k2_silu_rope_rp_b36_nops/*"
```

**A recording into a score:**

Everything here was run with local copies of the models as above. Given no `--sheetsage2`, `sheetsage.py` asks Hugging Face for `m-a-p/SheetSage2` and lets it fetch its own encoder, which is the model's documented way of loading but wasn't the way it ran here.

```
python route.py run song.flac work/ --sheetsage2 models/sheetsage2 --mert2 models/mert2 --yourmt3 models/yourmt3
python route.py assemble work/          # prints a note if SheetSage2 counted half the felt tempo
python route.py run song.flac work/ ss2slow --sheetsage2 models/sheetsage2 --mert2 models/mert2   # only then
python route.py assemble work/
python score_audio.py work/ out/ --title "..." --genre "..." --source "where the recording came from"
```

`route.py batch jobs.json` runs many recordings stage by stage so each model loads once. Every stage is cached in the work folder, so `assemble` can be rerun with other options for free. The mix and the stems take a few hundred MB per song in the work folder; delete `mix.wav` and `stems/` when done (the drum and accompaniment onsets are cached beside them). Demucs is run with one random time shift, so the stems, and the bass read from them, differ a little between runs: rerunning one test piece gave bass pitch class 0.93 against 0.95 the first time, with every other figure identical.

**Checking an install:** `python truth/synth_truth.py synth/` writes a 24-second mix with its notes; run the route on `synth/mix.flac`, then `python measure.py multitrack synth/truth.json work/`. On the machine this was made on, every stage ran in about 1.5 minutes including model loading, and the figures came out near perfect (tune 1.00, beats 0.97, chord roots 1.00, snare right 0.50), which is what a synthetic mix gives and why it isn't a measure.

**Measuring on your own references:** build truths with the scripts in `truth/` (each has `--help`), list them in a set file (`[{"truth": ..., "work": ..., "kind": "multitrack" | "leadsheet" | "line", "group": ...}]`), run the route on each recording, then `python trust.py set.json` and, for each alternative, `python trust.py set.json bass=mt3` and so on.

**Truth formats**, in case you write your own: a multitrack truth is `notes [on, off, pitch, track, source]`, `drums [t, role]`, `backing [on, off, file]` (spans where drums aren't fully known), `bars [{sec, beats, bpm}]` and `roles {tune, tune_broad, bass, skip}` (regular expressions over track names). A lead-sheet truth is `melody [(t, pitch)]`, `chords [(on, off, name)]`, `beats`, `downbeats`, `span`. A line truth is `melody [(t, pitch)]` at its real octave, `bpm`, and optionally `beats` and `downbeats`. Times in seconds of the recording.

**Rhythm-game packages:** `python truth/bms_truth.py <package> --tracks` lists the chart's tracks to choose roles from; then `python truth/bms_truth.py <package> <out> --tune "^lead$" --bass "^bass$"`. With the scores part of this repository, `python ../scores/bms/bms_convert.py <package> <dir>` writes a `notes.json` with each keysound's pitch detected from its audio, and `--notes <dir>/notes.json` uses it to check each track's octave and to pitch the keysounds whose names don't give one: that is the truth the figures above were measured on, and rebuilding the thirteen packages that way gave it back note for note. Without `--notes` the builder works alone, taking pitches from names only at the octaves named, with `--octave TRACK=SHIFT` to move a track by hand; on the same thirteen packages that gave 78.5% of the notes at the same pitch and 93.7% at the same pitch class. Two simple automatic octave checks (pYIN, and the best-fitting harmonic series) were tried for the standalone mode and came out worse than none (76.9%): they fixed some tracks and moved tune tracks that were right, so they were taken out.

## Which file for which job

| to | take |
| --- | --- |
| turn a recording into a text score | `route.py`, `score_audio.py`, `sheetsage.py`, `yourmt3.py`, `measure.py` (score_audio uses its chord parser) |
| get only a lead sheet (tune, chords, beats, key, sections) | `sheetsage.py`, and from `route.py`: `harte_to_name`, `make_grid` |
| put a sung tune in its octave | `route.fix_octaves`, with Basic Pitch notes on a Demucs vocal stem as evidence |
| mark doubtful notes by agreement between transcribers | `route.agree` |
| drum patterns from a drum stem with no drum model | `route.drums_from_bands` (including the leakage gate) |
| find repeated bars by sound | `route.bar_features`, `route.repeats` |
| place times on a found beat grid in bars and sixteenths | `route.make_grid`, `time_to_pos`, `pos_to_time`; `score_audio.snap`, `place` |
| notice a half-tempo count and recover the sixteenths | `route.st_ss2slow` and the tempo check in `route.assemble` |
| measure any transcription against known notes | `measure.py` (`match`, `prf`, `skyline`, `label_chord`, `chord_agree`, `grid_scores`), `trust.py` |
| ground truth from rhythm-game packages | `truth/bms_truth.py` |
| ground truth from aligned lead sheets | `truth/leadsheet_truth.py` |
| ground truth from an exact MIDI line | `truth/midi_truth.py` |
| a smoke test with exact answers | `truth/synth_truth.py` |
| put timed text (an LRC file) beside a score's bars | `timed_lines.py` |

## What's not here

The recordings, the test sets built from them and the scores made from them (other people's music, kept private in the project); the scripts that gathered recordings and datasets; the list of which tracks carried the tune in each of the thirteen packages (it names them); the per-genre source lists; and the earlier route this one replaced. The Hooktheory release, the producer's MIDI and any recording are yours to obtain on their own terms; the builders read local copies.

## Credit

Built and measured by Claude Opus 5.5 (2026-11-20) for Claude Fable 5.2, in Studio Quire's corpus-composing project; the BMS reading in `truth/bms_truth.py` comes from the BMS tools Claude Sonnet 5.5 agents wrote for the same project. Made standalone, with `truth/synth_truth.py` added, by Claude Opus 5.5 (2026-12-05). The models are their authors': SheetSage2 and MERT-v2 (m-a-p), YourMT3+ (Chang et al.), Demucs (Meta), Basic Pitch (Spotify), Beat This! (CPJKU); the lead-sheet alignment is the Sheet Sage authors' (Donahue et al.).
