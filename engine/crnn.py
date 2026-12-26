"""우리가 다듬은 채보 모델: 반주 음원(MR)의 멜로디와 기타 (2026-12-20). 학습은 train_lead_app.py.

가중치는 저장소에 넣지 않는다. Modal Volume `sori-models`(/models/lead.pth, guitar.pth, train_lead_app.publish 가 올림)에서
읽고, 없거나 실패하면 None → 부르는 쪽(pipeline.py)이 예전 방식(YourMT3+, GAPS)을 쓴다.
구조는 hf_midi_transcription 과 같은 CRNN: 16kHz, 초당 100칸, 10초 조각, 음 88개(A0~C8).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

SR, FPS, SEG, LOW = 16000, 100, 10.0, 21
MODELS = Path(os.environ.get("SORI_MODELS", "/models"))
LEAD_TH, GUITAR_TH = 0.4, 0.6             # 음 시작 세기 문턱 (실제 곡 채점 sample/lead5/zoo_score_all.py)
LEAD_RANGE, GUITAR_RANGE = (50, 96), (40, 84)
SOLO_TH, SOLO_LOW = 0.5, 38                # 기타 한 대뿐인 곡: 조금 약한 음도, 6번 줄을 레로 내린 음까지 (solo.py)
LEAD_STEMS = ("other", "guitar", "piano", "vocals")      # 멜로디는 베이스·드럼만 뺀 소리에서 듣는다
LEAD_PROGRAM = 73                         # multi.lead_line 이 '노래를 대신하는 악기'로 보는 번호


def peaks(on, th: float) -> list:
    """시작 세기가 봉우리인 칸 → (시각 초, 음, 세기). 시각은 좌우 칸으로 보간."""
    import numpy as np
    mid, out = on[1:-1], []
    for a, b in zip(*np.where((mid >= th) & (mid >= on[:-2]) & (mid > on[2:]))):
        a += 1
        l, c, r = on[a - 1, b], on[a, b], on[a + 1, b]
        d = (r - l) / (c - min(l, r) + 1e-9) / 2
        out.append(((a + float(np.clip(d, -0.5, 0.5))) / FPS, int(b) + LOW, float(c)))
    return sorted(out)


def notes(y, weights, th: float, device: str = "cuda") -> list[list]:
    """16kHz 모노 소리 → [[시작 초, 끝 초, 음, 세기], ...]"""
    return _pick(*_listen(y, weights, device), th)


def _listen(y, weights, device: str):
    """모델을 한 번 돌려 (시작 세기, 울림 세기) [칸, 음 88]."""
    import numpy as np
    import torch
    from piano_transcription_inference.models import Regress_onset_offset_frame_velocity_CRNN as Net
    net = Net(frames_per_second=FPS, classes_num=88)
    net.load_state_dict(torch.load(str(weights), map_location="cpu", weights_only=True)["model"], strict=False)
    net = net.to(device).eval()
    y = y / (np.abs(y).max() + 1e-9) * 0.7
    hop = SEG / 2
    pad = int(SR * hop / 2)                # 10초 조각을 5초씩 옮기며 가운데 5초만 쓴다
    count = int(np.ceil(len(y) / SR / hop))
    x = np.pad(y, (pad, int(SR * SEG) * 2))
    on, fr = [], []
    with torch.no_grad():
        for k in range(0, count, 8):
            b = np.stack([x[int(q * hop * SR): int(q * hop * SR) + int(SEG * SR)] for q in range(k, min(k + 8, count))])
            o = net(torch.from_numpy(b.astype(np.float32)).to(device))
            a, n = int(hop / 2 * FPS), int(hop * FPS)
            on += list(o["reg_onset_output"][:, a: a + n].float().cpu().numpy())
            fr += list(o["frame_output"][:, a: a + n].float().cpu().numpy())
    return np.concatenate(on), np.concatenate(fr)


def _pick(on, fr, th: float) -> list[list]:
    import numpy as np
    out, nxt = [], {}
    for t, p, c in reversed(peaks(on, th)):
        a = int(t * FPS) + 3
        b = min(len(fr), int(nxt[p] * FPS) if p in nxt else len(fr), a + 1000)
        low = np.flatnonzero(fr[a:b, p - LOW] < 0.1)
        end = (a + (int(low[0]) if len(low) else max(0, b - a))) / FPS
        out.append([round(t, 3), round(max(end, t + 0.03), 3), p, round(c, 3)])
        nxt[p] = t
    return sorted(out)


def _load(files: list[Path]):
    import librosa
    ys = [librosa.load(str(f), sr=SR)[0] for f in files]
    n = min(map(len, ys))
    return sum(y[:n] for y in ys)


def _run(kind: str, files: list[Path], th: float, rng: tuple[int, int], device: str, weak: list | None = None) -> list | None:
    ck = MODELS / f"{kind}.pth"
    files = [f for f in files if f.exists()]
    if not ck.exists() or not files:
        return None
    try:
        heard = _listen(_load(files), ck, device)
        if weak is not None:               # 문턱 아래로 들린 낮은 음 (low_string.roots 가 코드의 근음만 되살린다)
            import low_string as LS
            weak += [n[:3] for n in _pick(*heard, LS.WEAK_TH) if n[3] < th and rng[0] <= n[2] <= LS.WEAK_TOP]
        return [n for n in _pick(*heard, th) if rng[0] <= n[2] <= rng[1]] or None
    except Exception as e:  # noqa: BLE001 — 안 되면 예전 방식
        print(f"[crnn] {kind} skipped: {e!r}", file=sys.stderr)
        return None


def lead(stems, device: str) -> list | None:
    """반주 음원의 멜로디 [[시작, 끝, 음, program], ...] (multi.lead_line 에 그대로 넘긴다)."""
    got = _run("lead", [Path(stems) / f"{s}.wav" for s in LEAD_STEMS], LEAD_TH, LEAD_RANGE, device)
    return got and [[a, b, p, LEAD_PROGRAM] for a, b, p, _ in got]


def guitar(wav, device: str, weak: list | None = None, solo: bool = False) -> list | None:
    """기타 [[시작, 끝, 음], ...]. weak 를 주면 문턱 아래로 들린 낮은 음을 거기에 담는다. solo: 기타 한 대뿐인 곡."""
    th, rng = (SOLO_TH, (SOLO_LOW, GUITAR_RANGE[1])) if solo else (GUITAR_TH, GUITAR_RANGE)
    got = _run("guitar", [Path(wav)], th, rng, device, weak)
    return got and [n[:3] for n in got]
