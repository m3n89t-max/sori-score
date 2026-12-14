"""Run YourMT3+ (YPTF.MoE+Multi, noPS) on CPU and write a multi-instrument MIDI."""
import os
import sys
import time

import soundfile as sf
import torch
import torchaudio

ROOT = "/home/claude/YourMT3"
sys.path.insert(0, os.path.join(ROOT, "amt/src")); sys.path.insert(0, ROOT)
os.chdir(ROOT)


def _load(uri, **_):
    data, sr = sf.read(uri, dtype="float32", always_2d=True)
    return torch.from_numpy(data.T.copy()), sr


torchaudio.load = _load  # torchaudio here has no decoder backend; read with soundfile instead

from model_helper import load_model_checkpoint, transcribe  # noqa: E402

checkpoint = "mc13_256_g4_all_v7_mt3f_sqr_rms_moe_wf4_n8k2_silu_rope_rp_b36_nops@last.ckpt"
args = [checkpoint, "-p", "2024", "-tk", "mc13_full_plus_256", "-dec", "multi-t5", "-nl", "26",
        "-enc", "perceiver-tf", "-sqr", "1", "-ff", "moe", "-wf", "4", "-nmoe", "8", "-kmoe", "2",
        "-act", "silu", "-epe", "rope", "-rp", "1", "-ac", "spec", "-hop", "300", "-atc", "1", "-pr", "32"]
torch.set_num_threads(2)
t0 = time.time()
model = load_model_checkpoint(args=args, device="cpu")
print(f"loaded in {time.time() - t0:.0f}s", flush=True)
src, name = sys.argv[1], sys.argv[2]
t0 = time.time()
mid = transcribe(model, {"filepath": src, "track_name": name})
print("midi:", os.path.abspath(mid), f"in {time.time() - t0:.0f}s", flush=True)
