"""How walk.py is performed with nothing downloaded: every sound built here or synthesised by engine.py.

    python ../render.py walk.py plan_built.py --out out/walk-built.mp3 [--glimpse]
    python ../render.py walk.py plan_built.py --variant engine        the composer's own sounds, re-placed

Read from the piece's docstring:
- the whistler near and a little left (whistle.py); one walker's steps under everything (crowd.Feet, one person);
  five friends clapping in the second half (crowd.Hands), spread a little behind;
- the strings and the plucked bass are engine.py's own instruments (Synth), further back, the strings softened
  (a slower attack) since they hold behind the tune;
- the goose off to the right and further away (honk.py);
- outdoors-ish: a short synthetic room, little of it;
- the composer's cut at the end of the tune stops the strings' and bass's tails dead (players.cut_gate); the
  room rings on, as a real one would.

The levels were set by measuring each part's stem (render.py --stems, then mix_stems.py), aiming the whistle
about 4 dB over the strings while both sound, the feet and claps under the tune, and the goose as loud as the
whistle was.

Claude Opus 5.5, 2026-12-05.
"""
import os

import hall as hall_mod
from crowd import Feet, Hands
from honk import Honk
from players import Engine, Part, Synth, cut_gate
from whistle import Whistle

VARIANT = os.environ.get("PERFORM_VARIANT", "built")
PREROLL = 3.0
TAIL = 3.0
WET = 0.18


def hall():
    return hall_mod.synthetic_ir(rt60=0.9)


def parts(sc):
    if VARIANT == "engine":
        return [
            Part("tune", Engine("tune"), dict(pan=-0.2, dist=1.0)),
            Part("strings", Engine("chords"), dict(pan=0.2, dist=2.5, width=0.6)),
            Part("bass", Engine("bass"), dict(pan=0.05, dist=2.0)),
            Part("clap", Engine("clap"), dict(pan=0.1, dist=1.8, width=0.8)),
            Part("feet", Engine("feet"), dict(pan=-0.1, dist=1.0)),
            Part("goose", Engine("goose"), dict(pan=0.6, dist=3.0)),
        ]
    if VARIANT != "built":
        raise ValueError(VARIANT)
    return [
        Part("whistler", Whistle("tune", seed=1), dict(pan=-0.2, dist=1.0, send=0.8), gain=0.25),
        Part("strings", Synth("strings", "chords", attack=0.25, release=0.6, bright=0.7),
             dict(pan=0.2, dist=2.5, width=0.6), gain=1.25, gate=cut_gate(["chords"])),
        Part("bass", Synth("pluck", "bass", bright=0.6), dict(pan=0.05, dist=2.0), gain=1.6, gate=cut_gate(["bass"])),
        Part("feet", Feet("feet", people=1, seed=3, spread=0.0), dict(pan=-0.15, dist=1.0, send=0.5), gain=3.5),
        Part("clap", Hands("clap", people=5, seed=4, spread=0.6), dict(pan=0.1, dist=1.8, width=0.8), gain=3.4),
        Part("goose", Honk("goose", seed=2), dict(pan=0.6, dist=3.0), gain=0.75),
    ]
