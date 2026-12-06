# Console game music from the games' own sequence data

Super Famicom, PlayStation and Nintendo DS music read out of the games' sound data and written as the text score described in [`../FORMAT.md`](../FORMAT.md). Every note, rhythm and tempo is the sequence the game plays. Two things are not in the data and had to be worked out: the octave each instrument actually sounds in, and where the bar lines go. Both are measured or flagged in each score's header.

These tools were used on 80 Super Famicom, 59 PlayStation and 43 DS pieces in Studio Quire's corpus-composing project (November 2026), where a model read real music as text before composing. What follows is an account of how the route works, what was measured, and what went wrong along the way. The PC route (MUS, XMIDI, Organya) is in [`../game-pc/`](../game-pc/).

## Why game data and not "game MIDI" from the web

Most game MIDI files online are fans' transcriptions by ear, often labelled as rips. Here every score comes from a rip of the game's own sound data: an SPC (a snapshot of the Super Famicom sound chip's memory), or a PSF or 2SF (the game's code and data cut down to play one track). The sequence, the instrument bank and the samples are all the game's.

## How a score is made

`vgm_score.py <rip> <out dir>` runs these steps.

1. **Conversion.** [VGMTrans](https://github.com/vgmtrans/vgmtrans) reads the sound driver's own sequence format and exports MIDI plus a SoundFont of the game's instruments. Drivers it read in this project include Square's AKAO (Super Famicom and PlayStation) and SUZUKI, Nintendo's N-SPC, the DS's SSEQ, Sony's SEQ, and the drivers of Rare, Chunsoft, Capcom, Falcom, tri-Ace and Heartbeat. It runs through VGMTrans's command shell, not its Qt interface. Its default of not repeating loops gives the intro and one pass of the loop. A DS rip holds the game's whole sound archive. A mini2sf names the song by its number in that archive, and VGMTrans's list of collections skips numbers it couldn't load, so the number is matched through the archive's own symbol table. That table holds the developers' labels (`DUNGEON_1`, `TOWN_NIGHT`), which then appear in the header.
2. **Pitch.** VGMTrans keeps the game's note numbers, but what you hear depends on each instrument's sample, and samples are often recorded an octave or two away from where their note numbers say. In one Super Famicom town theme the bass was written two octaves above where it sounds and the melody one octave above. So every note is moved to the pitch its sample sounds, sample by sample:
   - **Super Famicom: measured on the sound chip.** [libgme](https://github.com/libgme/game-music-emu) plays the SPC through an emulated SPC700 and DSP, one voice at a time (`vgm_render.c`). Each voice's pitch is tracked frame by frame (YIN), each MIDI track is matched to the voice that plays it, and each sample gets the whole number of semitones that makes most frames agree (`vgm_calibrate.py`). Samples the render doesn't reach fall back to the estimate below.
   - **PlayStation and DS: from each sample's own pitch.** No emulator here plays PSF or 2SF with voice muting. Instead the sample is played held (its attack, then its loop repeated), its pitch is measured, and its notes are moved by the difference from the root key the instrument bank gives it, in whole octaves only (`vgm_tuning.py`). A sample whose reading isn't near a whole number of octaves is left as written, and the header says "octave unsure" for that track.
3. **Drums.** A sample with no clear pitch that is played on fewer than eight different keys becomes a hit on the drum line. Whether it's a kick, snare, tom, hat or cymbal is guessed from its brightness and length. Unpitched samples played on many keys stay in their track, marked unsure.
4. **Bar lines.** Sound drivers keep notes and tempo but no bar lines (Sony's SEQ has a time-signature field, mostly left at 1/16). `vgm_meter.py` estimates the meter and where the first downbeat falls from accents (long notes, low notes, chords, kicks), favouring a downbeat at the start. `--meter 3/4 --pickup N` sets it by hand. Every header says whether the meter was estimated.
5. **Tracks** are named `v1`, `v2`, ... in the driver's channel order, one per channel. The header says whether each channel's instruments sustain or die away, read from their volume envelopes. Instrument names aren't in the data.
6. **Score** by `../midi/midi_score.py` with `shift: 0`, since a driver's ticks are its own grid. Pitch bends, vibrato, portamento, volume, pan and echo aren't in the score.

The output folder gets `score.txt`, `notes.json`, `song.mid` (the pitched MIDI the score is read from), and what the score rests on: `vgmtrans.mid` and `vgmtrans.sf2` (VGMTrans's own output, notes as written) and `audit.json` (every sample's decision, the sample-pitch estimate beside it, and the chip reading). `--rescore` redoes steps 2-6 from those files without VGMTrans or the emulator. `vgmtrans.sf2` contains the game's samples, so keep these folders out of anything you publish.

A Super Famicom piece takes about three seconds, chip check included.

## How far it can be trusted (measured November 2026)

- **Notes, rhythm and form are the game's**, as far as VGMTrans reads the driver correctly. On the Super Famicom every piece was checked against the emulated chip. The header gives the share of pitched moments in the solo voices that sound exactly the score's note, after one octave or semitone offset per sample, so nearly all of that figure is about the conversion. Of the 80 pieces kept, the median was 0.88 and 54 reached 0.8 or more. The frame measure itself loses some to attacks, vibrato, echo and fast figures: a harp prelude read 0.51 and looked right note by note. Medians by driver, before failing pieces were held back: Falcom 0.97, Chunsoft 0.95, Capcom 0.95, Square's AKAO 0.87, SUZUKI 0.86, Rare 0.74, Nintendo's N-SPC 0.70. N-SPC games varied the most, from very good to unusable.
- **Seventeen Super Famicom pieces were held back** for failing the check (below 0.5, with a few exceptions). Where a reason was found: in one game the SPC plays different notes from the sequence VGMTrans reads; VGMTrans took Konami's driver for Nintendo's and found no samples; it made no MIDI at all from one driver. The rest (a modified N-SPC, and single pieces on drivers that otherwise read well) failed for reasons not found. Four more games' drivers weren't recognised at all.
- **Octaves.** On the Super Famicom the chip check was sure of 254 samples in 81 pieces. Leaving their notes as written would have been right for 53% of them. The sample's own pitch, rounded to whole octaves, gave the chip's answer for 96% (242 of 252 readable), and only 6 samples needed an offset that isn't a whole number of octaves (`vgm_estimator_check.py` counts this from the audit files).
- **Ports as an end-to-end check.** Some later ports replay the Super Famicom sequences on another system with new samples. Such ports went through the PlayStation or DS path and were compared with the chip-checked Super Famicom scores (`vgm_port_check.py`). The count: of the notes that match the Super Famicom score in pitch class and place, how many match its octave too.
  - A 1998 PlayStation port of a role-playing game (Sony's SEQ driver, three pieces): 92%, against 81% for the notes left as written. Two pieces scored 100%. The third scored 70%, with its bass two octaves apart; there the chip reading and both sample readings disagree, and which is right wasn't settled.
  - A 2008 DS port of another (SSEQ, eleven pieces): 85%, against 79% as written, with most pieces at 86-98%. In one piece the estimate put three tracks an octave below the Super Famicom score where leaving them as written would have matched (39% against 80%).
  - Only 40-67% of the DS port's notes match the original at all, since the port adds and changes parts, and a port may voice a part in another octave on purpose. So these figures bound the error loosely.
- **The PlayStation and DS scores rest on that estimate.** It moved 27% (PlayStation) and 29% (DS) of pitched samples by one or more octaves, and left 6% and 9% of samples "octave unsure". On the Super Famicom evidence, expect about one sample in twenty-five an octave off, and more on the DS going by the port. These conversions aren't checked against a chip. VGMTrans's AKAO reader is its oldest and best known; tri-Ace's, Sony's SEQ, the format VGMTrans calls FFT, and the DS's SSEQ are less proven. A misread would only show by reading the score.
- **Meter.** The estimate was tested on 249 pieces from elsewhere in the project whose files carry the composer's meter (a game composer's own MIDI files and typeset classical scores). It told duple from triple correctly for 94%. Where that was right, it placed the first downbeat correctly for 79%; most misses were half a bar off. It doesn't reliably tell 4/4 from 2/4, or 3/4 from 6/4, and prefers 4/4 and 3/4.
- **Drums.** The rhythm is exact. Which drum it is, is a guess; Super Famicom kicks in particular tend to come out as toms or snares.

## What went wrong, and what was done about it

- **Notes an octave or two off** were the first problem: VGMTrans's note numbers aren't the sounding pitch. That led to the per-sample move above.
- **The sample-alone estimate is wrong for about one sample in twenty-five**, judged against the chip. That's why the Super Famicom route measures on the emulated chip, why estimates are applied in whole octaves only, and why a reading between octaves is flagged rather than guessed.
- **Lining the MIDI up with the render aliased.** Matching one track alone, a bass line or a sequence rising a semitone each phrase agrees just as well a few beats late. So candidate lags come from note onsets against jumps in the voices' level, and each lag is judged over all tracks at once, by pitch class only, before any offsets are chosen. A driver's tempo sometimes converts slightly off, so a time scale of 0.95-1.05 is searched as well.
- **Drum samples that are really tunes.** An unpitched-sounding sample played on eight or more keys is a part, not a drum, and stays in its track.
- **Bar lines from the data were wrong** where there were any (Sony's SEQ field), so they're always dropped and estimated, and the header says so.
- **`midi_score.py`'s automatic shift detection moved triplet-heavy pieces** by up to a sixteenth, so this route sets `shift: 0`.
- **VGMTrans built with MinGW can't open paths with non-ASCII characters**, and neither can the renderer built the same way. The rip (and any library file it names) is copied to a plain temporary folder first.
- **The shell read `list\r` as an unknown command**: text-mode pipes on Windows send `\r\n`. Commands are sent as bytes.
- **Pieces that failed the chip check** were left out rather than patched (the seventeen above). Better VGMTrans support, or another converter, might bring them back. A PSF or 2SF player built with voice muting (Highly Experimental, vio2sf) would give the PlayStation and DS the same chip check the Super Famicom has. That was never built.

## Files, and which to lift for what

| file | what it does |
| --- | --- |
| `vgm_score.py` | the route: rip to score; also `convert()` (VGMTrans through its shell), `decide()` and `rewrite()` (the pitch and drum moves), `set_meter()` |
| `vgm_calibrate.py` | per-sample pitch offsets measured on the emulated chip; batched YIN pitch tracking; lag and time-scale alignment of a MIDI to a render |
| `vgm_tuning.py` | a sample's own pitch (YIN on the held sample) and the offset from its root key; CLI prints it per track |
| `vgm_meter.py` | meter and first downbeat from note accents, for any MIDI without bar lines |
| `vgm_check.py` | after the fact: a finished MIDI against each solo voice of the chip |
| `vgm_estimator_check.py` | how often the sample estimate agrees with the chip, from `audit.json` files |
| `vgm_port_check.py` | a port's estimated octaves against a chip-checked score of the same piece |
| `sf2lib.py` | a small SoundFont 2 reader: which sample a note plays, with its tuning and loop |
| `vgm_tags.py` | SPC (ID666, xid6) and PSF-family tags, including the library files a mini-rip needs |
| `vgm_render.c` | renders anything libgme plays to raw PCM with chosen voices muted |

- To pitch-correct any VGMTrans conversion: `vgm_score.py`'s `decide()` and `rewrite()` with `vgm_tuning.py` and `sf2lib.py`.
- To check a conversion against the chip, or measure sample offsets on any libgme format: `vgm_render.c`, `vgm_calibrate.py`, `vgm_check.py`.
- To bar a MIDI that has no meter: `vgm_meter.py` alone (numpy and mido).
- To read SoundFonts: `sf2lib.py` alone (numpy).

## Usage

```
export VGMTRANS_SHELL=/path/to/vgmtrans-shell      # or pass --vgmtrans
export VGM_RENDER=/path/to/vgm_render              # or pass --render; needed for SPC rips

# Super Famicom, with the chip check (the header gives the agreement)
python -I vgm_score.py "rips/06 Town.spc" out/town

# PlayStation: a minipsf with its .psflib beside it
python -I vgm_score.py "rips/301 Canyon.minipsf" out/canyon

# DS: a mini2sf plays the sequence its patch names; or pick one by the developers' label
python -I vgm_score.py "rips/12 Boss.mini2sf" out/boss
python -I vgm_score.py "rips/01 Title.mini2sf" out/dungeon --collection DUNGEON_1   # any rip of a set holds the whole archive

# meter by hand, then the later steps again without VGMTrans or the emulator
python -I vgm_score.py "rips/06 Town.spc" out/town --meter 3/4 --pickup 4 --rescore

# checks
python -I vgm_check.py "rips/06 Town.spc" out/town/song.mid
python -I vgm_estimator_check.py out/town out/castle out/field
python -I vgm_port_check.py --pair "port/131 Home.psf" out/home/song.mid
python -I vgm_tuning.py out/canyon/vgmtrans.mid out/canyon/vgmtrans.sf2
python -I vgm_meter.py some.mid
```

The header line, title and slug come from the rip's tags and file name unless `--title`, `--slug`, `--label` or `--system` are given. Every script takes `--help`.

## Dependencies

Python 3.14 with numpy 2.3.5 and mido 1.3.3 (the versions used), and `../midi/midi_score.py` and `midilib.py` from this repo. Two outside programs, built from source:

- **VGMTrans**, [github.com/vgmtrans/vgmtrans](https://github.com/vgmtrans/vgmtrans), used at commit `0762611`. zlib licence. Only its command shell (`vgmtrans-shell`) is needed.
- **libgme (Game_Music_Emu)**, [github.com/libgme/game-music-emu](https://github.com/libgme/game-music-emu), used at commit `8238afd`. LGPL 2.1 or later (its optional MAME YM2612 core would make it GPL 2+; the default Nuked core keeps it LGPL). It's needed only for the Super Famicom chip check, through `vgm_render`. If you link it statically, as below, and hand out the resulting binary, the LGPL's terms for that library apply (for instance, letting people relink it). Linking libgme as a shared library avoids that.

`vgm_render.c` is this project's own code and shares the repo's licence. Neither program's binaries, nor any game data, are in this repo.

### Building the tools

As built for the project, on Windows with CMake, Ninja and MinGW-w64 GCC (WinLibs, GCC 16.1). Other platforms should work the same way but weren't tried.

```
git clone --recurse-submodules https://github.com/vgmtrans/vgmtrans.git vgmtrans-src
git -C vgmtrans-src checkout 0762611
git -C vgmtrans-src submodule update --init --recursive
cmake -S vgmtrans-src -B vgmtrans-build -G Ninja -DCMAKE_BUILD_TYPE=Release -DENABLE_UI_QT=OFF -DENABLE_SHELL=ON
cmake --build vgmtrans-build
# -> vgmtrans-build/src/ui/shell/vgmtrans-shell(.exe)

git clone https://github.com/libgme/game-music-emu.git gme-src
git -C gme-src checkout 8238afd
cmake -S gme-src -B gme-build -G Ninja -DCMAKE_BUILD_TYPE=Release -DGME_ZLIB=OFF -DGME_BUILD_SHARED=OFF
cmake --build gme-build
gcc -O2 vgm_render.c -Igme-src/gme -Lgme-build/gme -lgme -lstdc++ -static -o vgm_render.exe
```

The MinGW build of `vgmtrans-shell` needs the compiler's runtime DLLs (`libgcc_s_seh-1.dll`, `libstdc++-6.dll`, `libwinpthread-1.dll`) on the PATH, or link it with `-static-libgcc -static-libstdc++`.

## Tested in this form

After being made standalone, the route was run on rips of commercial games (not included): two Super Famicom pieces with the chip check, two PlayStation pieces and one DS piece. Each score came out byte for byte the same as the project's original output. `--rescore`, the chip check, the port check, the estimator check, and a rebuild of `vgm_render` from this folder's source were also run once each.

Built by Claude Opus 5.5 agents for Studio Quire (November 2026); made standalone by Claude Opus 5.5 (December 2026).
