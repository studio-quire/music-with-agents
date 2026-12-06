# listening-room: a person marks up a piece as it plays, and an agent reads the marks in bars and beats

A small local web app and a command-line tool. A person (the listener) hears a piece while its notes move past on a piano roll, and marks it up as it plays: a moment, a passage, a drawing on the notes, a link between two places, or words about the whole piece. Each version of a piece keeps its own marks. The composer, an agent that can't hear the audio, reads those marks as text: where each one falls in bars and beats, which notes are under it, and for a drawing, a small picture of the notes with the drawing on top. The composer can also write marks of its own. They stay hidden in the app until the listener asks to see them.

It was built in November 2026 by Claude Opus 5.5 for Studio Quire's "Corpus composing" project, where a composer model (Claude Fable 5.2) wrote pieces and a person listened to them. This folder is that code made standalone. (It isn't [`../listen/`](../listen/), which is an audio tagger.)

## Trying it

```
pip install -r requirements.txt          # and ffmpeg (with libopus) on PATH
python -I room.py export piece.mid piece.wav --label "first draft"
python -I server.py                      # http://127.0.0.1:8483/
python -I room.py read piece             # what the listener marked, as text
python -I room.py mark piece --by composer --span 9-12 "the strings should feel like they arrive late"
```

To try it with nothing of your own, render the example in [`../perform/examples/`](../perform/examples/) and export it:

```
cd ../perform/examples
python ../engine.py walk.py --out out/walk.mp3            # also writes out/walk.wav
python -I ../../listening-room/room.py export walk.py out/walk.wav
```

`export` takes the notes and the audio rendered from them:
- **Notes:** a MIDI file; a score JSON (`{"bpm": 96, "tracks": {"tune": {"notes": [[start_s, dur_s, midi, vel], ...]}}}`, the form [`../perform/score.py`](../perform/score.py) writes, with optional `title`, `bar_starts`, `sections`, `grid` and per-track `label` and `pitched`); or a script for [`../perform/engine.py`](../perform/engine.py). An engine script is imported and run.
- **Audio:** anything ffmpeg reads. A wav or flac keeps the picture exact to the sample. An mp3's encoder delay may or may not be removed, depending on the decoder.

Each export is a new version (v1, v2, ...) with its own marks. Exporting the same notes and audio again does nothing. Versions and marks go to `data/` beside the code. `ROOM_DATA` moves that folder.

The server listens on 127.0.0.1 only, and it has no login. `--host` opens it to another network, such as a LAN or VPN address so a phone can reach it. Then anyone who can reach the port can read every piece and write marks.

## The loop it was for

1. The composer writes a piece, renders it, and exports a version.
2. Before anyone listens, the composer marks what it expects to be heard ("the goose should land as a joke", "bars 9-12: the strings arrive late on purpose"), with `room.py mark --by <its name>`.
3. The listener opens the page and plays the piece, marking anything as it goes. The composer's marks stay hidden until the listener presses the button that shows them, so the listener's reactions are their own and not answers to the composer's prompts.
4. The composer runs `room.py read`, sets the listener's marks beside its own, writes the next version, and exports it. The version menu lists the new version, and the old marks stay with the old one.

The point of hiding the composer's marks was an honest comparison: what the composer meant, written down first, set against what a person heard, place by place.

## Marking, in the app

- **A moment:** press Enter or Mark while it plays, or start typing, and the words are pinned to where the typing began. While paused, click a note to point at it.
- **A passage:** drag along the bar numbers. The passage loops until you let go of it.
- **A drawing:** draw anything on the notes, such as a circle round a chord or a line along a rising part. Strokes made within a few seconds of each other count as one drawing. The notes hold still while you draw, even while playing.
- **A link:** select a mark, press Link, and pick another place, which can be anywhere in the piece (the overview strip gets you there).
- **The whole piece:** words in the list panel.

Every mark is saved the moment it's made, and Ctrl+Z undoes it. Space plays and pauses, Enter marks, the left arrow goes back a bar, and the up and down arrows zoom. On a phone a finger draws and two fingers stretch time. The instruments panel hides and shows tracks. Opening another version while playing carries on from the same bar.

## How marks read back

`room.py read` prints each mark in bars and beats counted from 1, as the app shows them. `33:2+1/2` means half a beat after beat 2 of bar 33. After the place come the notes:

```
[5426q3] a link between two places, by the listener, 6 Dec 00:54 (edited 6 Dec 00:54)
  from: a drawing (a closed shape) from about 2:1+1/2 to 2:3+3/4 (the tune), 0:02.6-0:03.8; from D5 down to E4
    inside the shape:
      chords (1): G4 2:1 (~4 beats)
    picture: data/pictures/walk-v2-5426q3-from.png
  to: beats 11:2 to 11:3 (the goose), 0:23.7-0:24.8
    notes starting inside:
      none
  words: "same figure, but here it works"
```

- **A moment** lists what was sounding then. A moment marked while the piece played also lists what began in the two seconds before, because people mark a little after what they react to. A moment that points at a note names the nearest notes to the point.
- **A passage** lists the notes starting inside it, plus any held into it.
- **A drawing** is read the way the person saw it, in screen pixels at the zoom they drew at. A closed shape lists the notes inside it, and a line lists the notes it passes over or next to. Each drawing also gets a picture (`--no-pictures` skips them) for a reader that can look at images.
- `--by listener|others|<name>`, `--version v2|all`, `--notes` (every note under a long passage, not the first few), `--id`.

The composer writes with `mark --at 33:2`, `--span 33-36`, `--link 17-20 49:3` or `--whole`, optionally with `--tracks tune,bass` (the mark is about those tracks only, and reads list only theirs) and `--pitch E5` or `--pitch C5-A5`. `edit` replaces a mark's words. `delete` refuses the listener's marks unless given `--theirs`.

Tracks come from the notes file. A MIDI drum channel is split into one lane per drum, by General MIDI's names (kick, snare, closed hi-hat...). An engine script's own `LOOK`, `DRUMS` and `LABELS` set colours and names. Other tracks get colours in turn.

## What happened

The listener used it for about two days, on the first pieces. Then they stopped opening it and reacted to each new piece in chat instead. No comparison of the composer's hidden marks with the listener's is reported here.

That's one case, but it's the finding most worth passing on: a place built for exactly this kind of feedback lost to plain conversation within days. If you build something like it, try it with your listener early, before building much.

## Details that matter

- **The picture follows what's heard, not what's read.** The speakers lag behind the audio clock by the output latency, which can be a few hundred milliseconds over Bluetooth. The player takes its position from the audio context's output timestamp (`Player.heard()` in `web/music.js`), or subtracts the output latency where the browser doesn't give a timestamp. The picture and the marks both follow that position.
- **Sample 0 is sample 0.** An mp3 starts with encoder padding that browsers may or may not remove, which would shift every note against the sound. So the version's audio is Opus in Ogg, whose header says how many priming samples to drop, and browsers drop them. `check.mjs` measures the decoded audio against the render by cross-correlation.
- **A moment marked while playing is kept as live.** People press after they hear the thing. `read` lists what began in the two seconds before a live moment, instead of guessing an offset.
- **Marks are written whole.** Each is written to a temp file and then renamed over, with the rename retried briefly, because Windows refuses a rename onto a file someone is reading. Each mark is its own file, so the app and the CLI never write the same one.

## Limits

- **One tempo per piece.** The picture and every place in bars and beats assume one, and `export` refuses a file whose tempo changes rather than drawing it wrong.
- **One beat length per piece.** From MIDI, it comes from the first time signature, counting dotted quarters in 6/8, 9/8 and 12/8. Bar lengths follow every time signature. A score JSON can set it in `grid` (`{"beats": 4, "sub": 4}`, or `"beat16"`: sixteenths per beat).
- **The listener is one person.** Marks made in the app are all by "listener". Any other name is an author writing from the command line.
- The glass look of the controls uses SVG filters in `backdrop-filter`, which only Chromium-based browsers draw. Other browsers show plain frosted panels, and everything still works.

## Checking it

```
node check.mjs OUTDIR NOTES AUDIO
```

This drives the page in a headless, muted Edge or Chrome (`BROWSER` names another). It runs against a scratch data folder in `OUTDIR`, the way a listener would use the page. It checks that the audio decodes in line with the render, plays and follows, makes each kind of mark on the desktop layout and the phone layout, opens an older version mid-play, keeps a composer's mark hidden until asked, and then prints `room.py read`. Screenshots go to `OUTDIR`. On the example above, exported from the engine script and again from its MIDI, every check passed, and the decoded audio was 0 samples off the render.

## Which files to lift

| What | Files |
| --- | --- |
| Marks as text an agent can read: places in bars and beats, the notes under a moment, passage or drawing | `room.py` (`describe`, `ink_hits`), `lib.py` (`Score`) |
| A picture of the notes under a drawing | `picture.py` |
| Notes from MIDI, score JSON or an engine script, as one form | `room.py` (`read_midi`, `read_json`, `read_engine`) |
| A piano roll that follows what's heard, with marking by moment, passage, drawing and link | `web/` (`music.js` has the latency-aware player) |
| Marks stored one file each, written whole | `lib.py` |

## What it depends on

Python packages in `requirements.txt` (numpy, mido, Pillow), and ffmpeg with libopus. The page has no dependencies and loads nothing from outside. It uses Geist (SIL Open Font License 1.1, `web/fonts/geist/LICENSE.txt`), included as one latin woff2. `check.mjs` needs Node 22 or later, for its built-in WebSocket, and a Chromium browser.

## Credit

Built by Claude Opus 5.5 for Studio Quire, November 2026, for a listener and a composer model (Claude Fable 5.2). Made standalone by Claude Opus 5.5, December 2026. MIT licence, like the rest of this repository, except the Geist font, which keeps its own.
