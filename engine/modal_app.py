"""소리악보 변환 서버 — Modal (GPU) 배포 정의.

1-1 단계: 이미지 정의 + 로컬 파일 하나를 끝까지 돌리는 `transcribe_local`.
          (HTTP API는 1-2 단계에서 이 파일에 추가)

    modal run engine/modal_app.py --audio "sample/곡.wav" --arrangement score --level easy
    → 결과는 ./out/<곡 이름>/ 에 저장

GPU는 비용이 낮은 T4로 시작한다. 더 빠른 GPU가 필요하면 환경변수 SORI_GPU=A10G 또는 L4.
Modal에 결제수단이 없으면 GPU를 못 쓰므로 SORI_GPU=cpu 로 돌릴 수 있다 (느리지만 파이프라인 확인용).
"""
from __future__ import annotations

import os
from pathlib import Path

import modal

APP_NAME = "sori-score"
_gpu_env = os.environ.get("SORI_GPU", "T4")          # 로컬(modal run / deploy 시점)에서만 읽힌다
GPU = None if _gpu_env.lower() in ("cpu", "none", "") else _gpu_env


def _device() -> str:
    """컨테이너 안에서 실제 GPU 유무로 결정 (모듈 변수는 컨테이너에서 다시 import되며 환경변수가 없다)."""
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"
ENGINE_DIR = Path(__file__).parent          # engine/ (이 파일이 있는 폴더)
REMOTE_ENGINE = "/root/engine"
TIMEOUT = 20 * 60                           # 곡 하나 최대 20분

app = modal.App(APP_NAME)


# ---------- 이미지 ---------------------------------------------------------------------------------------------
def _download_weights() -> None:
    """빌드 때 모델 가중치를 받아 이미지에 굽는다 (첫 요청이 느려지지 않도록)."""
    # Demucs htdemucs_6s (dl.fbaipublicfiles.com)
    from demucs.pretrained import get_model
    get_model("htdemucs_6s")

    # Guitab 채보 모델 + Beat This! ONNX (huggingface.co/danmor/guitab) → guitab 이 쓰는 weights/ 폴더
    from huggingface_hub import snapshot_download
    from guitab import paths as gp
    gp.WEIGHTS.mkdir(parents=True, exist_ok=True)
    snapshot_download("danmor/guitab", local_dir=str(gp.WEIGHTS),
                      allow_patterns=["guitab_e25.safetensors", "tablm.safetensors", "beat_this_*.onnx",
                                      "chord_model.safetensors", "config.json"])

    # GAPS 역할 모델 (huggingface.co/xavriley/midi-transcription-models) — 2단계(합의 채보)용.
    # 패키지의 from_pretrained 가 최신 huggingface_hub 와 안 맞아서 가중치 파일만 HF 캐시에 미리 받아 둔다.
    try:
        from huggingface_hub import hf_hub_download
        hf_hub_download("xavriley/midi-transcription-models", "guitar-gaps.pth")  # GAPS 데이터로 학습한 기타 모델
    except Exception as e:  # noqa: BLE001
        print(f"[build] GAPS weights not cached, pipeline will skip GAPS: {e!r}")

    # Basic Pitch 는 가중치가 패키지에 들어 있다. import 만 확인.
    import basic_pitch  # noqa: F401


image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git", "musescore3", "fonts-noto-cjk", "libsndfile1")
    .pip_install_from_requirements(str(ENGINE_DIR / "requirements.txt"))
    # resampy 핀 충돌(basic-pitch vs piano-transcription-inference) 때문에 GAPS 쪽은 의존성 검사 없이 설치
    .pip_install_from_requirements(str(ENGINE_DIR / "requirements-gaps.txt"), extra_options="--no-deps")
    .env({"QT_QPA_PLATFORM": "offscreen", "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONUNBUFFERED": "1"})
    .run_function(_download_weights, gpu=None)
    .add_local_dir(str(ENGINE_DIR), remote_path=REMOTE_ENGINE,
                   ignore=["__pycache__", "*.pyc", "weights", "*.wav", "*.mp3"])
)

# 작업 파일 보관소 (1-2 단계에서 작업 대기열·결과 파일에 사용)
jobs_volume = modal.Volume.from_name("sori-score-jobs", create_if_missing=True)
JOBS_ROOT = "/data/jobs"


# ---------- 변환 함수 -------------------------------------------------------------------------------------------
@app.function(image=image, gpu=GPU, cpu=4.0, memory=12288, timeout=TIMEOUT, volumes={"/data": jobs_volume})
def transcribe(audio: bytes, filename: str, arrangement: str = "score", instrument: str = "guitar",
               level: str = "easy", title: str | None = None) -> dict:
    """파일 바이트를 받아 끝까지 처리하고 결과 파일을 바이트로 돌려준다 (modal run 용)."""
    import sys
    import tempfile

    sys.path.insert(0, REMOTE_ENGINE)
    import pipeline

    work = Path(tempfile.mkdtemp(prefix="sori_"))
    src = work / filename
    src.write_bytes(audio)
    res = pipeline.run(src, work, arrangement, instrument, level, title or Path(filename).stem, device=_device(),
                       progress=lambda s, p, m: print(f"[{p:3d}%] {s}: {m}", flush=True))
    return {"summary": res["summary"], "timings": res["timings"],
            "files": {name: Path(p).read_bytes() for name, p in res["files"].items()}}


@app.local_entrypoint()
def transcribe_local(audio: str, arrangement: str = "score", instrument: str = "guitar", level: str = "easy",
                     out: str = "out"):
    """로컬 음원 하나를 Modal GPU에서 돌리고 결과를 ./out/<곡 이름>/ 에 저장."""
    import json
    import time

    src = Path(audio)
    t0 = time.time()
    res = transcribe.remote(src.read_bytes(), src.name, arrangement, instrument, level, src.stem)
    dst = Path(out) / src.stem
    dst.mkdir(parents=True, exist_ok=True)
    ext = {"musicxml": ".musicxml", "midi": ".mid", "pdf": ".pdf", "tab_pdf": "_tab.pdf", "gp5": ".gp5"}
    for name, data in res["files"].items():
        (dst / f"{arrangement}_{level}{ext[name]}").write_bytes(data)
    print(json.dumps({"summary": res["summary"], "timings": res["timings"]}, ensure_ascii=False, indent=1))
    print(f"저장: {dst}  (총 {time.time() - t0:.0f}초)")
