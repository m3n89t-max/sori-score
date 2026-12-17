"""기타 채보 모델(Guitab) 다듬기 학습 — Modal 앱 `sori-train`.

Guitab 저장소(github.com/DanieleMorotti/guitab, 학습 코드 공개)를 판 고정으로 받아, 학습 자료와 결과는 Volume
`sori-train`(/vol/data, /vol/runs)에 둔다. 자료·가중치는 커밋하지 않는다.

  modal run engine/train_app.py::setup            # GuitarSet(CC BY 4.0) 받기 + 목록 + 특징 캐시
  modal run engine/train_app.py::evaluate --checkpoint weights/guitab_e25.safetensors
  modal run --detach engine/train_app.py::train --name ft1 --args "--size small --init weights/guitab_e25.safetensors ..."
"""
from pathlib import Path

import modal

GUITAB_SHA = "b2537dcd1ad68fa2c1cde35496a353b0a33081d6"
ROOT = "/guitab"

image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git", "unzip", "curl")
    .run_commands(
        f"git clone https://github.com/DanieleMorotti/guitab {ROOT} && cd {ROOT} && git checkout {GUITAB_SHA}",
        f"pip install -r {ROOT}/requirements.txt",
        f"pip install -e {ROOT} --no-deps",
    )
)
vol = modal.Volume.from_name("sori-train", create_if_missing=True)
app = modal.App("sori-train")


def _link():
    """저장소의 data/·runs/·weights/ 를 Volume 으로."""
    import os
    for name in ("data", "runs", "weights"):
        target = Path("/vol") / name
        target.mkdir(parents=True, exist_ok=True)
        link = Path(ROOT) / name
        if link.is_symlink():
            continue
        if link.exists():                         # 저장소에 들어 있는 파일(eval_chunks.json 등)은 Volume 으로 옮김
            for f in link.iterdir():
                dst = target / f.name
                if not dst.exists():
                    os.system(f"cp -rn '{f}' '{target}/'")
            os.system(f"rm -rf '{link}'")
        link.symlink_to(target)
    os.chdir(ROOT)


def _sh(cmd: str):
    import subprocess
    print("$", cmd, flush=True)
    subprocess.run(cmd, shell=True, check=True)


@app.function(image=image, volumes={"/vol": vol}, cpu=8.0, memory=16384, timeout=4 * 3600)
def setup():
    _link()
    gs = Path(ROOT) / "data" / "guitarset"
    gs.mkdir(parents=True, exist_ok=True)
    for z, d in (("annotation.zip", "annotation"), ("audio_mono-mic.zip", "audio_mic")):
        if not (gs / d).exists() or not any((gs / d).iterdir()):
            # Zenodo 는 Modal 에서 받기를 막는다(403): PC 에서 받아 `modal volume put sori-train <zip> upload/` 로 올린 것을 쓴다
            up = Path("/vol/upload") / z
            if not up.exists():
                raise RuntimeError(f"{up} 없음: PC 에서 받아 modal volume put sori-train {z} upload/{z}")
            _sh(f"mkdir -p {gs/d} && unzip -q -o {up} -d {gs/d}")
            # 압축 안에 폴더가 한 겹 더 있으면 끌어올림
            _sh(f"cd {gs/d} && for x in */; do [ -d \"$x\" ] && mv \"$x\"* . 2>/dev/null; done; true")
    _sh("python scripts/prepare_guitarset.py")
    _sh("python scripts/guitarset_shift.py")
    _sh("python scripts/build_cache.py --workers 8")
    vol.commit()


@app.function(image=image, volumes={"/vol": vol}, gpu="T4", cpu=4.0, memory=16384, timeout=3600)
def evaluate(checkpoint: str = "weights/guitab_e25.safetensors", split: str = "test", extra: str = ""):
    _link()
    from guitab.paths import fetch
    fetch(Path(ROOT) / checkpoint) if checkpoint.startswith("weights/") else None
    _sh(f"python scripts/evaluate.py --checkpoint {checkpoint} --split {split} --device cuda {extra}")


@app.function(image=image, volumes={"/vol": vol}, gpu="T4", cpu=8.0, memory=32768, timeout=24 * 3600)
def train(name: str, args: str):
    _link()
    from guitab.paths import fetch
    for w in ("guitab_e25.safetensors", "guitab_e19.safetensors"):
        fetch(Path(ROOT) / "weights" / w)
    vol.commit()
    import subprocess
    import threading
    import time

    stop = threading.Event()

    def commit_loop():                             # 학습 중에도 결과가 Volume 에 남게
        while not stop.wait(600):
            try:
                vol.commit()
            except Exception as e:  # noqa: BLE001
                print("commit failed", e)

    threading.Thread(target=commit_loop, daemon=True).start()
    try:
        subprocess.run(f"python scripts/train.py --out runs/{name} --device cuda --resume {args}",
                       shell=True, check=True)
    finally:
        stop.set()
        time.sleep(1)
        vol.commit()


@app.function(image=image, volumes={"/vol": vol}, timeout=600)
def shell(cmd: str):
    """Volume 안 확인용."""
    _link()
    _sh(cmd)


@app.function(image=image, volumes={"/vol": vol}, gpu="T4", cpu=4.0, memory=16384, timeout=3600)
def stem_eval(checkpoint: str = "weights/guitab_e25.safetensors") -> dict:
    """선수 05(시험) 곡: 깨끗한 녹음 vs 노래 섞고 Demucs 로 뽑은 기타. 음높이 F1·줄+프렛 F1 (±50ms)."""
    _link()
    import csv
    import json

    from guitab.evaluation import match_f1
    from guitab.guitar import OPEN_PITCH
    from guitab.inference import load_model, predict, extract_notes
    from guitab.audio import compute_cqt, load_audio
    from guitab.paths import fetch

    ck = Path(ROOT) / checkpoint
    fetch(ck)
    model = load_model(str(ck), "cuda")

    def run(path):
        tab, onset = predict(model, compute_cqt(load_audio(str(path))), "cuda")
        return extract_notes(tab, onset, model.decoding)

    def ref(song):
        notes = json.loads((Path(ROOT) / "data/custom/labels" / f"{song}.json").read_text())["notes"]
        return [{"onset": a, "string": s, "fret": f, "pitch": OPEN_PITCH[s] + f} for a, b, s, f in notes]

    rows = [r for r in csv.DictReader(open(Path(ROOT) / "data/guitarset.csv")) if r["split"] == "test"]
    res = {"clean": [], "stem": []}
    for r in rows:
        song = f"gsv_{r['sample_id']}"
        rf = ref(song)
        for kind, path in (("clean", Path(ROOT) / "data/guitarset/audio_mic" / f"{r['sample_id']}_mic.wav"), ("stem", Path(ROOT) / "data/custom/test_audio" / f"{song}.flac")):
            est = run(path)
            for n in est:
                n.setdefault("pitch", OPEN_PITCH[n["string"]] + n["fret"])
            res[kind].append((match_f1(rf, est, key=("pitch",)), match_f1(rf, est)))
    out = {k: {"pitch_f1": round(sum(a for a, _ in v) / len(v), 4), "tab_f1": round(sum(b for _, b in v) / len(v), 4),
               "n": len(v)} for k, v in res.items()}
    print(checkpoint, out, flush=True)
    return out


@app.function(image=image, volumes={"/vol": vol}, cpu=8.0, memory=16384, timeout=3 * 3600)
def cache():
    """새로 넣은 자료(data/custom 등)의 특징 캐시. 이미 있는 파일은 그대로."""
    _link()
    _sh("python scripts/build_cache.py --workers 8")
    vol.commit()


@app.function(image=image, volumes={"/vol": vol}, gpu="T4", cpu=4.0, memory=16384, timeout=3600)
def real_eval(checkpoint: str = "weights/guitab_e25.safetensors", names: str = "", decoding: str = "") -> dict:
    """실제 곡(영상 TAB 정답, data/real/<이름>.json)에서 원음·기타 스템 채보의 음높이 F1·줄+프렛 F1 (±50ms)."""
    _link()
    import json

    from guitab.audio import compute_cqt, load_audio
    from guitab.evaluation import match_f1
    from guitab.guitar import OPEN_PITCH
    from guitab.inference import extract_notes, load_model, predict
    from guitab.paths import fetch

    ck = Path(ROOT) / checkpoint
    fetch(ck)
    model = load_model(str(ck), "cuda")
    if decoding:                              # 시험: 음 뽑기 설정 덮어쓰기 (JSON)
        model.decoding = {**model.decoding, **json.loads(decoding)}
        print("decoding", model.decoding, flush=True)
    real = Path(ROOT) / "data/real"
    out = {}
    for name in [n for n in names.split(",") if n] or sorted(p.stem for p in real.glob("*.json")):
        lab = json.loads((real / f"{name}.json").read_text())["notes"]
        ref = [{"onset": a, "string": s, "fret": f, "pitch": OPEN_PITCH[s] + f} for a, b, s, f in lab if s is not None]
        masked = sorted(a for a, b, s, f in lab if s is None)   # 시각을 못 맞춘 정답 음: 그 근처 채보 음은 채점에서 뺌
        lo, hi = min(r["onset"] for r in ref) - 1, max(r["onset"] for r in ref) + 1
        res = {}
        for kind in ("mix", "stem"):
            tab, onset = predict(model, compute_cqt(load_audio(str(real / f"{name}_{kind}.flac"))), "cuda")
            import bisect
            allon = sorted([r["onset"] for r in ref] + masked)

            def near(t, w):                      # 정답 음이 w 초 안에 있나
                k = bisect.bisect_left(allon, t - w)
                return k < len(allon) and allon[k] <= t + w
            # 정답이 있는 구간만 (레슨 영상의 되풀이 연주 등 TAB 이 안 덮은 곳은 뺌), 시각 못 맞춘 정답 음 근처도 뺌
            est = [n for n in extract_notes(tab, onset, model.decoding) if lo <= n["onset"] <= hi and near(n["onset"], 1.5)
                   and not any(abs(n["onset"] - m) < 0.1 for m in masked)]
            for n in est:
                n.setdefault("pitch", OPEN_PITCH[n["string"]] + n["fret"])
            if kind == "stem":
                all_est = extract_notes(tab, onset, model.decoding)
                (real / f"{name}_est.json").write_text(json.dumps(
                    [[n["onset"], n["string"], n["fret"], n.get("pitch", OPEN_PITCH[n["string"]] + n["fret"])] for n in all_est]))
            if kind == "stem":                    # 정답 시각이 통째로 밀렸는지 (±2초)
                import numpy as np
                best = max((match_f1([{**r, "onset": r["onset"] + d} for r in ref], est, key=("pitch",)), round(d, 2))
                           for d in np.arange(-2, 2.01, 0.05))
                print(name, "best shift", best, flush=True)
                tr = max((match_f1([{**r, "pitch": r["pitch"] + k} for r in ref], est, key=("pitch",)), k)
                         for k in range(-12, 13))
                print(name, "best transpose", tr, flush=True)
            res[kind] = {"pitch_f1": round(match_f1(ref, est, key=("pitch",)), 4),
                         "pitch_f1_100ms": round(match_f1(ref, est, tol=0.1, key=("pitch",)), 4),
                         "tab_f1": round(match_f1(ref, est), 4), "ref": len(ref), "est": len(est)}
        out[name] = res
        print(name, res, flush=True)
    vol.commit()
    return out


@app.function(image=image, volumes={"/vol": vol}, cpu=2.0, memory=4096, timeout=1800)
def add_real(names: str, copies: int = 4):
    """data/real/<이름>.json + <이름>_stem.flac 을 사용자 자료(ss_train)로. 짧은 GuitarSet 자료에 묻히지 않게 copies 벌."""
    _link()
    import csv
    import shutil
    cd = Path(ROOT) / "data/custom"
    real = Path(ROOT) / "data/real"
    sel = list(csv.DictReader(open(cd / "selection.csv")))
    summ = list(csv.DictReader(open(cd / "labels_summary.csv")))
    sel = [r for r in sel if not r["songId"].startswith("real_")]
    summ = [r for r in summ if not r["songId"].startswith("real_")]
    for name in names.split(","):
        for k in range(copies):
            sid = f"real_{name}_{k}"
            shutil.copy(real / f"{name}_stem.flac", cd / "audio" / f"{sid}.flac")
            shutil.copy(real / f"{name}.json", cd / "labels" / f"{sid}.json")
            sel.append({"songId": sid, "split": "ss_train"})
            summ.append({"songId": sid, "status": "ok"})
    for f, rows, keys in (("selection.csv", sel, ["songId", "split"]), ("labels_summary.csv", summ, ["songId", "status"])):
        with open(cd / f, "w", newline="") as h:
            w = csv.DictWriter(h, fieldnames=keys); w.writeheader(); w.writerows(rows)
    vol.commit()
    print(len(sel), "custom songs")
