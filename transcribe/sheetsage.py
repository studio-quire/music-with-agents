"""SheetSage2 (m-a-p, 2026) as a function: a whole mix in, its lead sheet out as timed events (vocal and
instrumental melody, chords, beats, key, sections).

Where the model comes from (route.py passes these in; environment variables work too):
  SHEETSAGE2  a local copy of the Hugging Face repo m-a-p/SheetSage2, or that repo id itself
  MERT2       a local copy of its parent m-a-p/MERT-v2-FullSong at the revision SheetSage2's config pins, or unset to
              let SheetSage2 fetch it into the Hugging Face cache
SheetSage2 checks its parent's files against hashes in its own config, so a wrong revision fails loudly.
Both sets of weights are CC BY-NC 4.0: non-commercial use only. The code here calls them; it contains none of them.
"""
import os

SHEETSAGE2 = os.environ.get("SHEETSAGE2", "m-a-p/SheetSage2")
MERT2 = os.environ.get("MERT2") or None
_model = None


def configure(sheetsage2=None, mert2=None):
    global SHEETSAGE2, MERT2
    if sheetsage2:
        SHEETSAGE2 = sheetsage2
    if mert2:
        MERT2 = mert2


def model():
    global _model
    if _model is None:
        from transformers import AutoModel
        kw = dict(trust_remote_code=True)
        if os.path.isdir(SHEETSAGE2):
            kw["local_files_only"] = True
        if MERT2:
            kw["base_model_path"] = MERT2
        _model = AutoModel.from_pretrained(SHEETSAGE2, **kw).eval().to("cuda")
    return _model


def transcribe(audio, sr, out_dir):
    """audio: (samples,) or (samples, channels) float. Writes SheetSage2's files (melody_full.lab, chord.lab,
    beat.lab, structure.lab, key.lab and more) to out_dir and returns its result."""
    import numpy as np
    import torch
    a = np.asarray(audio, np.float32)
    a = a.T if a.ndim == 2 else a[None]
    m = model()
    os.makedirs(out_dir, exist_ok=True)
    return m.transcribe(torch.from_numpy(np.ascontiguousarray(a)), sampling_rate=sr, output_dir=out_dir)


def release():
    global _model
    import torch
    _model = None
    torch.cuda.empty_cache()
