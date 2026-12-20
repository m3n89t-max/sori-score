"""YourMT3+ 파인튜닝 (3-14). 계획·절차는 docs/TRAINING.md, 요약은 CLAUDE.md.

서비스(modal_app.py)와 따로 배포하는 Modal 앱 "sori-score-train". 서비스 이미지와 같은 YourMT3+ 판(YMT3_REV)을 쓴다.

  modal deploy engine/finetune.py                                   # 한 번 (또는 고칠 때)
  modal run engine/finetune.py::stats                               # 모인 학습 묶음 양
  modal run engine/finetune.py::prepare                             # 묶음 → YourMT3+ 학습 자료 (곡 단위로 학습/검증 나눔)
  modal run engine/finetune.py::train --exp ft-20261221 --steps 2000
  modal run engine/finetune.py::evaluate --exp ft-20261221          # 검증 묶음에서 원래 모델 vs 파인튜닝 모델
  modal run engine/finetune.py::promote --exp ft-20261221           # 나아졌을 때만 서비스에 적용 (bench --full 로 한 번 더 확인)
  modal run engine/finetune.py::rollback                            # 원래 모델로 되돌림

볼륨
- sori-score-jobs (서비스와 같음): /jobs/train/<job_id>/<n>.json·.flac — trainset.py 가 모은 묶음 (읽기만)
- sori-score-models: /models/data (YourMT3+ 형식 자료), /models/runs/<exp>/ (체크포인트·평가), /models/current.json (서비스가 쓸 모델)
서비스의 transcribe_multi 는 sori-score-models 만 붙여 current.json 이 있으면 그 체크포인트로 채보한다 (없으면 원래 모델).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import modal

from modal_app import YMT3_CK, YMT3_ROOT, multi_image

app = modal.App("sori-score-train")
jobs_volume = modal.Volume.from_name("sori-score-jobs", create_if_missing=True)
models_volume = modal.Volume.from_name("sori-score-models", create_if_missing=True)

JOBS, MODELS = Path("/jobs"), Path("/models")
DATA = MODELS / "data"                     # YourMT3+ 의 data_home (YMT3_ROOT/../../data → 여기로 링크)
RUNS = MODELS / "runs"
NAME = "sori"                              # 자료 이름 (yourmt3_indexes/sori_<split>_file_list.json)
MIN_BUNDLES = 50                           # 이보다 적으면 학습하지 않는다 (force 로 무시)
VAL_SHARE = 0.1                            # 곡 단위 검증 비율
TRAIN_GPU = os.environ.get("SORI_TRAIN_GPU", "L4")   # bf16 이 되는 GPU (T4 는 안 됨)

# 서비스 채보(modal_app.transcribe_multi)와 같은 모델 구조 인자
MODEL_ARGS = ["-tk", "mc13_full_plus_256", "-dec", "multi-t5", "-nl", "26", "-enc", "perceiver-tf", "-sqr", "1",
              "-ff", "moe", "-wf", "4", "-nmoe", "8", "-kmoe", "2", "-act", "silu", "-epe", "rope", "-rp", "1",
              "-ac", "spec", "-hop", "300", "-atc", "1"]

# 엔진 코드는 multi_image 에 없으므로 필요한 모듈만 싣는다 (modal_app 은 이 파일이 컨테이너에서 다시 import 한다)
train_image = multi_image.add_local_python_source("modal_app", "trainset", "multi")


def _ymt3_path():
    import sys
    sys.path[:0] = [f"{YMT3_ROOT}/amt/src", YMT3_ROOT]


def _link(src: Path, dst: Path):
    """dst → src 링크. 다른 곳을 가리키는 옛 링크는 바꾼다 (옛 자료·옛 실험으로 조용히 학습하는 일을 막음)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink():
        if Path(os.readlink(dst)) == src:
            return
        dst.unlink()
    elif dst.exists():
        raise RuntimeError(f"{dst} 가 링크가 아닌 실제 폴더입니다 — 지우고 다시 돌리세요")
    dst.symlink_to(src, target_is_directory=src.is_dir())


# ---------- 1. 묶음 → YourMT3+ 학습 자료 ----------------------------------------------------------------------
def bundle_notes(bundle: dict):
    """묶음의 정답(after) → YourMT3+ Note 목록. 악기는 bundle["programs"], 드럼은 뺀다."""
    _ymt3_path()
    from utils.note_event_dataclasses import Note
    progs = bundle.get("programs") or {}
    notes = []
    for role, items in (bundle.get("after") or {}).items():
        if role == "drums":
            continue
        prog = int(progs.get(role, 0))
        for s, e, p in items:
            if 0 <= s < e and 0 <= int(p) < 128:
                notes.append(Note(is_drum=False, program=prog, onset=float(s), offset=float(max(e, s + 0.02)),
                                  pitch=int(p), velocity=1))
    return sorted(notes, key=lambda n: (n.onset, n.pitch))


def split_of(job_id: str) -> str:
    """곡 단위로 나눈다 (같은 곡의 마디가 학습·검증 양쪽에 들어가면 점수가 부풀려진다)."""
    import hashlib
    return "validation" if int(hashlib.sha1(job_id.encode()).hexdigest(), 16) % 1000 < VAL_SHARE * 1000 else "train"


@app.function(image=train_image, cpu=4.0, memory=8192, timeout=3600, volumes={"/jobs": jobs_volume, "/models": models_volume})
def prepare(force: bool = False) -> dict:
    import subprocess

    import numpy as np
    import soundfile as sf
    _ymt3_path()
    from utils.note2event import note2note_event

    jobs_volume.reload()
    bundles = sorted((JOBS / "train").glob("*/*.json"))
    # 악보 영상에서 만든 묶음 (video_train.py): 악보가 그 소리의 전부인 것만 — 노래·반주가 악보 밖에 있으면 "음 없음"으로 잘못 배운다
    bundles += [b for b in sorted((JOBS / "train_video").glob("*/*.json"))
                if json.loads(b.read_text(encoding="utf-8")).get("complete")]
    if len(bundles) < MIN_BUNDLES and not force:
        return {"ok": False, "bundles": len(bundles), "reason": f"묶음이 {MIN_BUNDLES}개보다 적습니다"}
    out = DATA / f"{NAME}_16k"
    out.mkdir(parents=True, exist_ok=True)
    lists = {"train": {}, "validation": {}}
    skipped = 0
    for b in bundles:
        d = json.loads(b.read_text(encoding="utf-8"))
        notes = bundle_notes(d)
        flac = b.with_suffix(".flac")
        if not notes or not flac.exists():
            skipped += 1
            continue
        key = f"{d['job_id']}_{d['n']}"
        wav = out / f"{key}.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(flac), "-ac", "1", "-ar", "16000", str(wav)],
                       check=True, timeout=120)
        n_frames = sf.info(str(wav)).frames
        if n_frames <= 32001:                      # YourMT3+ 학습 자료 최소 길이
            skipped += 1
            continue
        progs = sorted({n.program for n in notes})
        dur = n_frames / 16000
        meta = {"id": key, "program": progs, "is_drum": [0] * len(progs), "duration_sec": dur}
        np.save(out / f"{key}_notes.npy", {**meta, "notes": notes}, allow_pickle=True, fix_imports=False)
        np.save(out / f"{key}_note_events.npy", {**meta, "note_events": note2note_event(notes)},
                allow_pickle=True, fix_imports=False)
        split = split_of(d["job_id"])
        lists[split][len(lists[split])] = {
            "sori_id": key, "n_frames": n_frames, "mix_audio_file": str(wav),
            "notes_file": str(out / f"{key}_notes.npy"), "note_events_file": str(out / f"{key}_note_events.npy"),
            "midi_file": None, "program": progs, "is_drum": [0] * len(progs)}
    if not lists["validation"] and len(lists["train"]) > 1:   # 곡이 적어 검증이 비면 하나 옮긴다
        k = max(lists["train"])
        lists["validation"][0] = lists["train"].pop(k)
    idx = DATA / "yourmt3_indexes"
    idx.mkdir(parents=True, exist_ok=True)
    for split, fl in lists.items():
        (idx / f"{NAME}_{split}_file_list.json").write_text(json.dumps(fl, indent=1), encoding="utf-8")
    (idx / f"{NAME}_test_file_list.json").write_text(json.dumps(lists["validation"], indent=1), encoding="utf-8")
    models_volume.commit()
    return {"ok": True, "bundles": len(bundles), "train": len(lists["train"]), "validation": len(lists["validation"]),
            "skipped": skipped}


# ---------- 2. 파인튜닝 ---------------------------------------------------------------------------------------
PRESET = '''
# ---- 소리악보 파인튜닝 설정 (finetune.py 가 넣음) — 트레이너를 만들기 전에 전역 설정을 바꾼다 ----
import os as _os
from config.config import shared_cfg as _sori_cfg
from config.data_presets import data_preset_single_cfg as _sori_presets
_sori_presets["sori"] = {"eval_vocab": [None], "dataset_name": "sori", "train_split": "train",
                         "validation_split": "validation", "test_split": "test", "has_stem": False}
# 이 판의 데이터 모듈은 -bsz 인자가 아니라 전역 설정의 배치 크기를 쓴다
_sori_cfg["BSZ"]["train_sub"] = _sori_cfg["BSZ"]["train_local"] = int(_os.environ.get("SORI_BSZ", "4"))
_sori_cfg["BSZ"]["validation"] = int(_os.environ.get("SORI_VAL_BSZ", "16"))
_sori_cfg["DATAIO"]["num_workers"] = int(_os.environ.get("SORI_WORKERS", "4"))
if _sori_cfg["DATAIO"]["num_workers"] == 0:
    _sori_cfg["DATAIO"]["prefetch_factor"] = None
# 학습률 일정: 원래 학습(10만 걸음)용 그대로면 짧은 파인튜닝은 예열만 하다 끝난다 → 걸음 수에 맞춘다
_sori_steps = int(_os.environ.get("SORI_STEPS", "2000"))
_sori_cfg["LR_SCHEDULE"].update(warmup_steps=max(1, _sori_steps // 10), total_steps=_sori_steps)
# 체크포인트 자리: 로거가 없으면 lightning_logs/ 로 가 버린다 → 실험 폴더로. 가중치만 (작고 빠름)
_sori_cfg["CHECKPOINT"].update(dirpath=_os.path.join("amt/logs", args.project, args.exp_id.split("@")[0], "checkpoints"),
                               save_weights_only=True)
'''


def train_script(src: str) -> str:
    """YourMT3+ 의 train.py 를 고쳐 쓴다: 우리 자료 이름 등록, wandb 기록 줄 빼기(스페이스 판은 wandb 를 안 켠다),
    체크포인트는 CPU 로 먼저 읽기."""
    lines, out, skip = src.splitlines(), [], False
    for ln in lines:
        if ln.startswith("trainer, wandb_logger, dir_info, shared_cfg = initialize_trainer("):
            out.append(PRESET)
        if "# Logging config updated by args" in ln:
            skip = True
        if skip:
            if "wandb_logger.watch(" in ln:
                skip = False
            continue
        out.append(ln)
    text = "\n".join(out) + "\n"
    load = 'torch.load(dir_info["last_ckpt_path"])'
    assert text.count(load) == 1, "train.py 의 체크포인트 읽는 줄이 바뀌었습니다"
    text = text.replace(load, 'torch.load(dir_info["last_ckpt_path"], map_location="cpu", weights_only=False)')   # GPU 없이도, 메모리도 덜
    assert '_sori_presets["sori"]' in text and "wandb_logger.experiment" not in text, "train.py 모양이 바뀌었습니다"
    assert text.index('_sori_presets["sori"]') < text.index("= initialize_trainer("), "설정은 트레이너보다 먼저"
    return text


@app.function(image=train_image, gpu=TRAIN_GPU, cpu=4.0, memory=32768, timeout=6 * 3600, volumes={"/models": models_volume})
def train(exp: str, steps: int = 2000, lr: float = 5e-5, bsz: int = 4, precision: str = "bf16-mixed") -> dict:
    """원래 체크포인트에서 출발해 우리 자료로 더 훈련한다. 학습률은 처음 학습보다 훨씬 작게 (원래 실력을 잊지 않도록)."""
    import shutil
    import subprocess
    import sys
    import time

    models_volume.reload()
    if not (DATA / "yourmt3_indexes" / f"{NAME}_train_file_list.json").exists():
        raise RuntimeError("학습 자료가 없습니다. 먼저 prepare 를 돌리세요")
    _link(DATA, Path(os.path.normpath(f"{YMT3_ROOT}/../../data")))   # YourMT3+ data_home "../../data" (cwd=YMT3_ROOT)
    run = RUNS / exp
    (run / "checkpoints").mkdir(parents=True, exist_ok=True)
    _link(RUNS, Path(YMT3_ROOT) / "amt" / "logs" / NAME)          # save_dir amt/logs/<project=sori>/<exp>
    base = Path(YMT3_ROOT) / "amt" / "logs" / "2024" / YMT3_CK / "checkpoints" / "last.ckpt"
    if not (run / "checkpoints" / "base.ckpt").exists():
        shutil.copy(base, run / "checkpoints" / "base.ckpt")     # train.py 가 exp@base.ckpt 로 이 가중치를 읽고 새로 학습
    (run / "checkpoints" / "last.ckpt").unlink(missing_ok=True)   # 결과는 학습이 새로 쓰는 last.ckpt 뿐
    seen = Path(YMT3_ROOT) / "amt" / "logs" / NAME / exp / "checkpoints" / "base.ckpt"   # train.py 가 볼 자리
    if not seen.exists():
        raise RuntimeError(f"원래 모델을 {seen} 에서 못 찾습니다 (처음부터 학습하게 됨)")
    script = Path(YMT3_ROOT) / "amt" / "src" / "sori_train.py"
    script.write_text(train_script((Path(YMT3_ROOT) / "amt" / "src" / "train.py").read_text()))
    per_epoch = max(8 * bsz * bsz, steps * bsz // 5)               # 검증은 대략 5번. 캐시(4×배치 파일)를 채울 만큼은 돼야 한다
    cmd = ["python", str(script), f"{exp}@base.ckpt", "-p", NAME, "-d", NAME, *MODEL_ARGS,
           "-it", str(steps), "-lr", str(lr), "-bsz", str(bsz), str(bsz), "-se", str(per_epoch),
           "-pr", precision, "-wb", "disabled", "-o", "AdamW", "-s", "cosine"]
    started = time.time()
    env = {**os.environ, "PYTHONPATH": f"{YMT3_ROOT}/amt/src:{YMT3_ROOT}", "SORI_BSZ": str(bsz),
           "SORI_STEPS": str(steps), "SORI_WORKERS": os.environ.get("SORI_WORKERS", "4")}
    log = run / "train.log"
    with open(log, "w") as f:
        rc = subprocess.run([sys.executable, *cmd[1:]], cwd=YMT3_ROOT, env=env, stdout=f, stderr=subprocess.STDOUT).returncode
    models_volume.commit()
    out = run / "checkpoints" / "last.ckpt"
    if "Starting from scratch" in log.read_text():          # 원래 모델 없이 학습했다면 결과를 버린다
        out.unlink(missing_ok=True)
        raise RuntimeError("원래 모델을 읽지 못하고 처음부터 학습했습니다 — 결과를 쓰지 않습니다")
    if rc != 0 or not out.exists():
        raise RuntimeError(f"학습 실패 (rc={rc}, 결과 {'있음' if out.exists() else '없음'}). 기록: {log}\n" + log.read_text()[-3000:])
    shutil.copy(out, run / "model.ckpt")
    (run / "train.json").write_text(json.dumps({"exp": exp, "steps": steps, "lr": lr, "bsz": bsz,
                                                "minutes": round((time.time() - started) / 60, 1)}, indent=1))
    models_volume.commit()
    return {"exp": exp, "model": str(run / "model.ckpt"), "minutes": round((time.time() - started) / 60, 1)}


# ---------- 3. 평가·적용 -------------------------------------------------------------------------------------
def load_model(ckpt: Path | None, device: str):
    """서비스와 같은 방법으로 모델을 읽는다. ckpt 가 있으면 그 가중치 (원래 체크포인트 자리에 링크)."""
    _ymt3_path()
    os.chdir(YMT3_ROOT)
    name = "last.ckpt"
    if ckpt is not None:
        name = "sori_ft.ckpt"
        dst = Path(YMT3_ROOT) / "amt" / "logs" / "2024" / YMT3_CK / "checkpoints" / name
        dst.unlink(missing_ok=True)
        dst.symlink_to(ckpt)
    from model_helper import load_model_checkpoint
    return load_model_checkpoint(args=[f"{YMT3_CK}@{name}", "-p", "2024", *MODEL_ARGS,
                                       "-pr", "16" if device == "cuda" else "32"], device=device).to(device)


def note_f1(ref: list, est: list) -> float:
    """시작 시각 50ms·음높이 일치 F1 (끝 시각 무시, 악기 무시)."""
    import mir_eval
    import numpy as np
    if not ref or not est:
        return 0.0
    hz = lambda ps: np.array([440.0 * 2 ** ((p - 69) / 12) for p in ps])   # noqa: E731
    r, e = np.array([[s, x] for s, x, _ in ref]), np.array([[s, x] for s, x, _ in est])
    return float(mir_eval.transcription.precision_recall_f1_overlap(
        r, hz([p for *_, p in ref]), e, hz([p for *_, p in est]), offset_ratio=None)[2])


@app.function(image=train_image, gpu=TRAIN_GPU, cpu=4.0, memory=16384, timeout=3600,
              volumes={"/models": models_volume, "/jobs": jobs_volume})
def evaluate(exp: str) -> dict:
    """검증 묶음마다 원래 모델과 파인튜닝 모델로 채보해 정답(after)과 비교. 고친 구간(edited)만 따로도 잰다."""
    import numpy as np
    import pretty_midi
    import torch
    models_volume.reload()
    fl = json.loads((DATA / "yourmt3_indexes" / f"{NAME}_validation_file_list.json").read_text())
    device = "cuda" if torch.cuda.is_available() else "cpu"
    res = {}
    for tag, ck in (("base", None), ("ft", RUNS / exp / "model.ckpt")):
        model = load_model(ck, device)
        from model_helper import transcribe
        scores, edited = [], []
        for item in fl.values():
            ref = [(n.onset, n.offset, n.pitch) for n in np.load(item["notes_file"], allow_pickle=True).tolist()["notes"]]
            mid = transcribe(model, {"filepath": item["mix_audio_file"], "track_name": f"{tag}_{item['sori_id']}"})
            est = [(n.start, n.end, n.pitch) for i in pretty_midi.PrettyMIDI(mid).instruments if not i.is_drum for n in i.notes]
            scores.append(note_f1(ref, est))
            job, n = item["sori_id"].rsplit("_", 1)
            src = JOBS / "train" / job / f"{n}.json"
            b = json.loads(src.read_text()) if src.exists() else None
            if b and b.get("edited"):
                a, z = b["edited"]
                edited.append(note_f1([r for r in ref if a <= r[0] < z], [x for x in est if a <= x[0] < z]))
        res[tag] = {"f1": round(100 * sum(scores) / max(1, len(scores)), 1),
                    "f1_edited": round(100 * sum(edited) / max(1, len(edited)), 1) if edited else None, "n": len(scores)}
        del model
        torch.cuda.empty_cache()
    res["gain"] = round(res["ft"]["f1"] - res["base"]["f1"], 1)
    (RUNS / exp / "eval.json").write_text(json.dumps(res, indent=1))
    models_volume.commit()
    return res


@app.function(image=train_image, volumes={"/models": models_volume})
def promote(exp: str, min_gain: float = 1.0, force: bool = False) -> dict:
    """평가에서 min_gain 점 넘게 나아졌을 때만 서비스 모델로 지정한다."""
    models_volume.reload()
    ev = RUNS / exp / "eval.json"
    if not ev.exists():
        raise RuntimeError("먼저 evaluate 를 돌리세요")
    r = json.loads(ev.read_text())
    if r["gain"] < min_gain and not force:
        return {"promoted": False, "gain": r["gain"], "reason": f"{min_gain}점 이상 나아지지 않았습니다"}
    prev = json.loads((MODELS / "current.json").read_text()) if (MODELS / "current.json").exists() else None
    (MODELS / "current.json").write_text(json.dumps({"exp": exp, "ckpt": str(RUNS / exp / "model.ckpt"), "eval": r,
                                                     "previous": prev}, indent=1))
    models_volume.commit()
    return {"promoted": True, "exp": exp, "gain": r["gain"]}


@app.function(image=train_image, volumes={"/models": models_volume})
def rollback() -> dict:
    """한 단계 앞 모델로 (앞이 없으면 원래 모델)."""
    models_volume.reload()
    cur = MODELS / "current.json"
    if not cur.exists():
        return {"model": "base"}
    prev = json.loads(cur.read_text()).get("previous")
    if prev:
        cur.write_text(json.dumps(prev, indent=1))
    else:
        cur.unlink()
    models_volume.commit()
    return {"model": (prev or {}).get("exp", "base")}


@app.function(image=train_image, volumes={"/jobs": jobs_volume})
def stats() -> dict:
    import trainset
    jobs_volume.reload()
    return trainset.stats(JOBS / "train")


@app.local_entrypoint()
def main():
    print(json.dumps(stats.remote(), ensure_ascii=False))
