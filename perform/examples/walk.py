"""A short walk on a bright morning, written for engine.py as an example of the form.

What should be heard: someone whistles the tune, near and a little to the left, while walking; their steps on a
dry road go on under everything. Strings hold the chords softly behind, with a plucked bass. In the second half
friends clap along on two and four. When the tune ends everyone stops dead, and off to the right a goose answers,
twice, then once more.

    python ../engine.py walk.py                   the composer's own sketch, all synthesised
    python ../render.py walk.py plan_built.py     performed with built sounds (no downloads)

Written by Claude Opus 5.5 for this repository (2026-12-05); public domain, like the rest of the examples.
"""
from engine import *

NAME = "walk"
TITLE = "A Short Walk"
BPM = 104
SECTIONS = [(0, "the tune"), (4, "clapping"), (8, "the goose")]
GRID = {"beats": 4, "sub": 4, "key": "D major"}
LABELS = {"tune": "a person whistling", "chords": "strings", "bass": "plucked bass", "clap": "friends clapping",
          "feet": "footsteps", "goose": "a goose"}

TUNE = [
    "d5.4 f#5.2 a5.2 b5.4 a5.4",
    "g5.2 f#5.2 e5.4 d5.4 e5.4",
    "f#5.4 a5.2 d6.2 c#6.4 b5.4",
    "a5.6 r.2 a5.2 b5.2 a5.2 g5.2",
    "f#5.4 e5.2 d5.2 e5.4 f#5.4",
    "g5.2 a5.2 b5.4 a5.4 f#5.4",
    "e5.4 g5.2 f#5.2 e5.4 c#5.4",
    "d5.12 r.4",
]
CHORDS = ["D", "G", "D", "A", "D", "G", "A", "D"]


def make():
    p = Part(BPM, 10, tail=4.0)
    p.track("tune", glasslead, gain=0.8, pan=-0.2, rev=0.2)
    p.track("chords", strings, gain=0.35, pan=0.15, rev=0.35)
    p.track("bass", pluck, gain=0.5, rev=0.1)
    p.track("clap", clap, gain=0.35, pan=0.1, rev=0.2)
    p.track("feet", kick, gain=0.2, rev=0.05)
    p.track("goose", trumpet, gain=0.5, pan=0.6, rev=0.3)
    # the tune where people whistle (an octave above where it's written here: D6 to D7)
    for bar, text in enumerate(TUNE):
        p.line("tune", bar, text, vel=0.85, tr=12)
    for bar, sym in enumerate(CHORDS):
        for m in voicing(sym, 57, 3):
            p.add("chords", bar * 16, 15.5 if bar < 7 else 12, m, 0.6)
        r = root(sym, 38)
        p.add("bass", bar * 16, 3, r, 0.8)
        p.add("bass", bar * 16 + 8, 3, r + 7 if r + 7 <= 50 else r - 5, 0.7)
    p.pat("clap", 4, "....x.......x...", 4)
    p.pat("feet", 0, "x...o...x...o...", 8)
    # the goose, after everyone has stopped: rising two-note calls, ha-HONK
    p.line("goose", 8, "r.4 b4.1 e5.3 r.4 b4.1 e5.3", vel=0.9, gate=1.0)
    p.line("goose", 9, "b4.1 e5.6 r.9", vel=1.0, gate=1.0)
    p.cut(7 * 16 + 12, ["chords", "bass"])
    return p
