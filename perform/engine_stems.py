"""An engine.py piece rendered one stem per track, each with its own share of the hall.

Their sum is the engine's mix before mastering. Used to measure the render the composer made, and for parts the
performer leaves to the engine (players.Engine).

    stems(path, t0, t1) -> {track: float32 stereo array of [t0, t1)}

Claude Opus 5.5, 2026-11-20.
"""
import importlib.util
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def _piece(path):
    sys.path.insert(0, HERE)
    sys.path.insert(0, os.path.dirname(os.path.abspath(path)))
    spec = importlib.util.spec_from_file_location("engine_piece", os.path.abspath(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def stems(path, t0=0.0, t1=None, reverb=None, names=None, dry=False, rt60=2.3):
    """dry=True: no hall, echoes or pan, for placing the track somewhere else (fades and sweeps kept).
    The engine's kick-ducking is worked out from the whole piece first, so each stem keeps it."""
    mod = _piece(path)
    import engine
    p = mod.make()
    if dry:
        for tr in p.tracks.values():
            tr.rev, tr.dly, tr.pan = 0.0, 0.0, 0.0
    reverb = engine.make_reverb(rt60=rt60) if reverb is None else reverb
    sr = engine.SR
    a = int(t0 * sr)
    b = p.total if t1 is None else min(p.total, int(t1 * sr))
    every = p.tracks
    duck = p._ducking("kick")             # from the whole piece, before tracks are taken one at a time
    p._ducking = lambda source: duck
    out = {}
    try:
        for name, tr in every.items():
            if not tr.events or (names and name not in names):
                continue
            p.tracks = {name: tr}
            out[name] = p.render(reverb, delay16=3)[a:b].astype(np.float32)
    finally:
        p.tracks = every
    return out
