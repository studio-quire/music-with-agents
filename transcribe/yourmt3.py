"""YourMT3+ (Chang et al. 2024; the YPTF.MoE+Multi model, its "noPS" checkpoint) as a function: audio in, notes out
with General MIDI programs and drums.

YOURMT3 (passed in by route.py, or the environment variable) is a local copy of the authors' Hugging Face space
mimbres/YourMT3 holding at least model_helper.py, amt/src/ and the checkpoint named by CKPT_DIR below. That code is
not included here; this file only imports it at run time. Its code finds the checkpoint relative to the working
directory, so loading changes into the folder for a moment. ARGS is the space's app.py setting for this checkpoint, and
transcribe() follows the space's model_helper.transcribe(). The authors' GitHub repository is GPL-3.0 (the space's card
says Apache-2.0); it is treated as GPL-3.0 here.
"""
import os
import sys
import numpy as np

YOURMT3 = os.environ.get("YOURMT3", "")
CKPT_DIR = "mc13_256_g4_all_v7_mt3f_sqr_rms_moe_wf4_n8k2_silu_rope_rp_b36_nops"   # under amt/logs/2024/
CKPT = CKPT_DIR + "@last.ckpt"
ARGS = [CKPT, '-p', '2024', '-tk', 'mc13_full_plus_256', '-dec', 'multi-t5', '-nl', '26', '-enc', 'perceiver-tf',
        '-sqr', '1', '-ff', 'moe', '-wf', '4', '-nmoe', '8', '-kmoe', '2', '-act', 'silu', '-epe', 'rope', '-rp', '1',
        '-ac', 'spec', '-hop', '300', '-atc', '1', '-pr', '16']
_model = None


def configure(path=None):
    global YOURMT3
    if path:
        YOURMT3 = path


def model():
    global _model
    if _model is None:
        if not YOURMT3 or not os.path.exists(os.path.join(YOURMT3, "model_helper.py")):
            raise SystemExit("YourMT3+ not found: pass --yourmt3 <folder with model_helper.py and amt/> "
                             "(a copy of the Hugging Face space mimbres/YourMT3; see README.md)")
        sys.path.insert(0, os.path.join(YOURMT3, "amt", "src"))
        sys.path.insert(0, YOURMT3)
        cwd = os.getcwd()
        os.chdir(YOURMT3)
        try:
            from model_helper import load_model_checkpoint
            _model = load_model_checkpoint(args=ARGS, device="cpu").to("cuda")
        finally:
            os.chdir(cwd)
    return _model


def transcribe(audio, sr):
    """audio: float array (samples,) or (samples, channels). Returns [dict(on, off, pitch, program, drum, vel)]."""
    import torch
    import torchaudio
    m = model()
    from utils.audio import slice_padded_array
    from utils.note2event import mix_notes
    from utils.event2note import merge_zipped_note_events_and_ties_to_notes
    a = np.asarray(audio, np.float32)
    if a.ndim == 2:
        a = a.mean(axis=1)
    x = torch.from_numpy(a.copy()).unsqueeze(0)
    x = torchaudio.functional.resample(x, sr, m.audio_cfg['sample_rate'])
    segs = slice_padded_array(x, m.audio_cfg['input_frames'], m.audio_cfg['input_frames'])
    segs = torch.from_numpy(segs.astype('float32')).to("cuda").unsqueeze(1)
    with torch.no_grad(), torch.autocast("cuda", dtype=torch.float16):
        pred, _ = m.inference_file(bsz=8, audio_segments=segs)
    starts = [m.audio_cfg['input_frames'] * i / m.audio_cfg['sample_rate'] for i in range(segs.shape[0])]
    chans = []
    for ch in range(m.task_manager.num_decoding_channels):
        z, _, _ = m.task_manager.detokenize_list_batches([p[:, ch, :] for p in pred], starts, return_events=True)
        n, _ = merge_zipped_note_events_and_ties_to_notes(z)
        chans.append(n)
    notes = mix_notes(chans)
    return [dict(on=float(n.onset), off=float(n.offset), pitch=int(n.pitch), program=int(n.program),
                 drum=bool(n.is_drum), vel=int(n.velocity)) for n in notes]


def release():
    global _model
    import torch
    _model = None
    torch.cuda.empty_cache()
