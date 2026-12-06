"""Where the performer finds what it doesn't ship, and where it keeps what it measures.

Each is an environment variable, read when it's needed (so a plan can set one before using a player):

    PERFORM_SFIZZ     the sfizz_render executable (default: sfizz_render on PATH)
    PERFORM_SSO       the "Sonatina Symphonic Orchestra" folder inside the SSO 4.0 release; SFZ paths that
                      aren't absolute are taken from here
    PERFORM_VOCODER   the vocoder's .onnx for DiffSinger banks that don't carry their own
                      (pc_nsf_hifigan_44.1k_hop512_128bin_2025.02.onnx from openvpi/vocoders)
    PERFORM_BANK_<NAME>  a voicebank's folder, so a plan can name a bank ("hanami") instead of a path
    PERFORM_STATE     a folder for measured tables (each key's tuning, each bank's level) and the wrapper SFZ
                      files the sampler writes; default perform/.state

Nothing here is required for the routes that use no outside files (the engine, the built sounds, the hall).
"""
import os
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))


def sfizz():
    p = os.environ.get("PERFORM_SFIZZ") or shutil.which("sfizz_render")
    if not p:
        raise FileNotFoundError("sfizz_render not found: put it on PATH or set PERFORM_SFIZZ "
                                "(github.com/sfztools/sfizz releases, 1.2.3 was used)")
    return p


def sso():
    p = os.environ.get("PERFORM_SSO", "")
    if not p or not os.path.isdir(p):
        raise FileNotFoundError("set PERFORM_SSO to the 'Sonatina Symphonic Orchestra' folder of the SSO 4.0 release "
                                "(github.com/peastman/sso), or give SFZ paths in full")
    return p


def vocoder():
    p = os.environ.get("PERFORM_VOCODER", "")
    if not p or not os.path.exists(p):
        raise FileNotFoundError("this voicebank has no vocoder of its own: set PERFORM_VOCODER to "
                                "pc_nsf_hifigan_44.1k_hop512_128bin_2025.02.onnx (github.com/openvpi/vocoders releases)")
    return p


def bank(name_or_path):
    """A voicebank's folder: the path itself if it is one, else PERFORM_BANK_<NAME>."""
    if os.path.isdir(name_or_path):
        return name_or_path
    p = os.environ.get("PERFORM_BANK_" + name_or_path.upper(), "")
    if not os.path.isdir(p):
        raise FileNotFoundError(f"no voicebank {name_or_path!r}: give its folder, or set PERFORM_BANK_{name_or_path.upper()}")
    return p


def state(*parts):
    """A path under the state folder (made if missing)."""
    root = os.environ.get("PERFORM_STATE") or os.path.join(HERE, ".state")
    p = os.path.join(root, *parts)
    os.makedirs(os.path.dirname(p) if parts else p, exist_ok=True)
    return p
