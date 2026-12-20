"""파인튜닝 경로 시험 (GPU·Modal 없이, 몇 분). YourMT3+ 판을 바꾸거나 finetune.py 를 고친 뒤 돌린다.

가짜 곡(배음 있는 합성음) 묶음을 만들어 finetune.py 의 prepare → train(3걸음) → evaluate → promote/rollback 을
이 컴퓨터에서 그대로 돌린다. 볼륨은 작업 폴더로 대신한다.

  python engine/finetune_smoke.py --ymt3 <YourMT3+ 스페이스를 받은 폴더> --work /tmp/ft
  (받기: huggingface_hub.snapshot_download("mimbres/YourMT3", repo_type="space", revision=modal_app.YMT3_REV,
         allow_patterns=["model_helper.py", "amt/src/**", f"amt/logs/2024/{modal_app.YMT3_CK}/**"]))
Python 3.11 + modal_app.multi_image 와 같은 패키지(torch 2.5.1 등). 메모리 8GB 면 SORI_WORKERS=0 으로.
주의: 순수 사인파는 모델이 아무것도 못 듣는다(점수 0) — 그래서 배음과 감쇠를 넣은 소리로 만든다.
"""
from __future__ import annotations

import argparse
import json
import os
import random
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))


class _Vol:
    def reload(self):
        pass

    def commit(self):
        pass


def make_bundles(jobs: Path, songs: int = 6, per_song: int = 3, fs: int = 16000) -> int:
    import numpy as np
    import soundfile as sf
    random.seed(1)
    for j in range(songs):
        for n in range(per_song):
            d = jobs / "train" / f"song{j}"
            d.mkdir(parents=True, exist_ok=True)
            y, notes, t = np.zeros(int(4.0 * fs)), [], 0.2
            while t < 3.5:
                p, dur = random.choice([60, 62, 64, 65, 67, 69, 71, 72]), random.choice([0.25, 0.5])
                f, k = 440 * 2 ** ((p - 69) / 12), np.arange(int(dur * 1.6 * fs)) / fs
                tone = sum((0.6 ** h) * np.sin(2 * np.pi * f * (h + 1) * k) for h in range(8)) * np.exp(-3 * k)
                s = int(t * fs)
                y[s:s + len(tone)] += tone[:len(y) - s]
                notes.append([round(t, 3), round(t + dur, 3), p])
                t += dur
            sf.write(d / f"{n}.wav", (0.3 * y / abs(y).max()).astype("float32"), fs)
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(d / f"{n}.wav"), str(d / f"{n}.flac")], check=True)
            (d / f"{n}.wav").unlink()
            (d / f"{n}.json").write_text(json.dumps({
                "job_id": f"song{j}", "n": n, "bars": [1, 2], "clip": [0, 4.0], "edited": [1.0, 3.0],
                "ops": [{"op": "heard", "bar": 1}], "before": {}, "after": {"piano": notes}, "programs": {"piano": 0}}))
    return songs * per_song


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ymt3", required=True)
    ap.add_argument("--work", default="/tmp/ft")
    ap.add_argument("--steps", type=int, default=3)
    a = ap.parse_args()
    os.environ.setdefault("SORI_WORKERS", "0")
    import modal_app
    import finetune as F
    modal_app.YMT3_ROOT = F.YMT3_ROOT = str(Path(a.ymt3).resolve())
    work = Path(a.work)
    F.jobs_volume = F.models_volume = _Vol()
    F.JOBS, F.MODELS = work / "jobs", work / "models"
    F.DATA, F.RUNS = F.MODELS / "data", F.MODELS / "runs"
    print("bundles", make_bundles(F.JOBS))
    print("prepare", F.prepare._raw_f_(force=True))
    print("train", F.train._raw_f_("smoke", steps=a.steps, bsz=1, precision="32"))
    r = F.evaluate._raw_f_("smoke")
    print("evaluate", r)
    assert r["base"]["f1"] > 50, "원래 모델이 합성음을 못 듣습니다 — 평가 경로를 확인하세요"
    print("promote", F.promote._raw_f_("smoke", force=True), "rollback", F.rollback._raw_f_())
    print("ok")


if __name__ == "__main__":
    main()
