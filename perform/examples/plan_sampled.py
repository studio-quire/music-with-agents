"""How walk.py is performed with sample libraries (and, as a variant, singers): an example of the form for the
routes that need downloads.

    PERFORM_SFIZZ=.../sfizz_render  PERFORM_SSO=".../Sonatina Symphonic Orchestra"  [PERFORM_IR=room.wav]
    python ../render.py walk.py plan_sampled.py --out out/walk-sampled.mp3
    python ../render.py walk.py plan_sampled.py --variant flute     the tune on Sonatina's own flute patch
    python ../render.py walk.py plan_sampled.py --variant singers   with three people humming the chords
                                                                     (PERFORM_BANK_HANAMI, _RITSU, _LEM, PERFORM_VOCODER)

Choices, each one a thing the libraries taught (perform/README.md):
- the tune is a fiddle bowed stroke by stroke (bowed.py) from Sonatina's Solo Violin 2 vibrato recordings, each
  recording's vibrato brought down to 4.5 cents, the finger's approach and wander, bow noise and a scratch: the
  settings the listener came to hear as a violin. The tune is written where people whistle, which is high for a
  fiddle, so it is played an octave down (players.Reshaped);
- the chords on Sonatina's violas, each key retuned to equal temperament by its measured pitch (tune=);
- the bass on the solo bass pizzicato, retuned, and held past its written length (Reshaped), since Sonatina's
  pizzicato stops dead at note-off;
- feet, claps and the goose built (crowd.py, honk.py), as in plan_built.py;
- the room: an impulse response from PERFORM_IR if given (Voxengo's free "Chateau de Logne, Outside" suits it),
  otherwise a synthetic one;
- with --variant singers, three hummers (DiffSinger) take the chords instead, low, middle and top voice each its
  own singer, on a closed hum.

Claude Opus 5.5, 2026-12-05.
"""
import dataclasses
import os

import dsp
import hall as hall_mod
from bowed import VIOLIN_2_SPICCATO, VIOLIN_2_VIB, Bowed
from crowd import Feet, Hands
from honk import Honk
from players import Part, Reshaped, Sing, cut_gate
from sampler import SFZ

VARIANT = os.environ.get("PERFORM_VARIANT", "fiddle")
PREROLL = 4.0
TAIL = 4.0
WET = 0.25

# a plain dance fiddler: bowed.py's defaults, plus what real fiddlers' notes were measured to have
FIDDLE = dict(bite=0.5, ease=-1.0, release=0.07, ring=0.5, jitter=0.006, lean=-0.028, offbeat=-1.5, vel_db=10.0,
              vib_to=4.5, flat=0.4, scoop=(-16, 10, 0.05), wander=4.0, noise=(-25, 18))


def hall():
    ir = os.environ.get("PERFORM_IR")
    return hall_mod.load_ir(ir) if ir else hall_mod.synthetic_ir(rt60=0.9)


def octave_down(track, note):
    return dataclasses.replace(note, midi=note.midi - 12) if track == "tune" else note


def ring_on(track, note):
    """A pluck rings as recorded: held to at least 0.9 s (the score's own length is a sixteenth or two)."""
    return dataclasses.replace(note, dur=max(note.dur, 0.9)) if track == "bass" else note


def hummers():
    """The chord's three voices by register (each bank levelled on its own hum, then by measurement here)."""
    voices = [("low", lambda n: n.midi <= 59, dict(bank="lem", speaker="Civet", vowel="ja/N", seed=1,
                                                    calibrate=dict(midi=52)), -0.3, 0.55),
              ("middle", lambda n: 60 <= n.midi <= 63, dict(bank="ritsu", vowel="N", seed=2), 0.05, 0.8),
              ("top", lambda n: n.midi >= 64, dict(bank="hanami", vowel="m", seed=3, gender=-0.1), 0.35, 1.1)]
    return [Part(f"hum {name}", Sing("chords", [take], vibrato=0.15, timing=0.03, wander=8.0, keep=keep),
                 dict(pan=pan, dist=1.4, send=0.8), gain=gain, fx=dsp.highpass(90), gate=cut_gate(["chords"]))
            for name, keep, take, pan, gain in voices]


def parts(sc):
    if VARIANT == "flute":
        tune = SFZ("Woodwinds - Notation/Flute Solo 2 Sustain Non-Vibrato.sfz", "tune", tune=(0.15, 0.5))
        tune_gain = 3.0
    else:
        tune = Reshaped(Bowed(VIOLIN_2_VIB, "tune", bite=VIOLIN_2_SPICCATO, style=FIDDLE, seed=11), octave_down)
        tune_gain = 0.16
    out = [
        Part("tune", tune, dict(pan=-0.2, dist=1.2, width=0.3), gain=tune_gain,
             fx=dsp.chain(dsp.highpass(160), dsp.shelf(300, -2.0, "low"))),
        Part("bass", Reshaped(SFZ("Strings - Notation/Bass Solo Pizzicato.sfz", "bass", vel=lambda v: 30 + 90 * v,
                                  tune=(0.04, 0.4)), ring_on),
             dict(pan=0.1, dist=1.8, width=0.2), gain=8.0, fx=dsp.highpass(38), gate=cut_gate(["bass"])),
        Part("feet", Feet("feet", people=1, seed=3, spread=0.0), dict(pan=-0.15, dist=1.0, send=0.5), gain=3.5),
        Part("clap", Hands("clap", people=5, seed=4, spread=0.6), dict(pan=0.1, dist=1.8, width=0.8), gain=3.4),
        Part("goose", Honk("goose", seed=2), dict(pan=0.6, dist=3.0), gain=0.75),
    ]
    if VARIANT == "singers":
        out += hummers()
    else:
        out.append(Part("violas", SFZ("Strings - Notation/Violas Sustain.sfz", "chords", vel=lambda v: 30 + 80 * v,
                                      tune=(0.3, 0.8)),
                        dict(pan=0.2, dist=2.4, width=0.6), gain=6.0, advance=0.06, gate=cut_gate(["chords"])))
    return out
