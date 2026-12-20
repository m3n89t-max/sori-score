"""악보가 나오는 영상 폴더 → 채보 모델 학습 자료 (2026-12-21).

영상마다 화면의 악보(오선·TAB)를 읽고 같은 영상의 소리와 박을 맞춘 뒤(`pipeline.run_sheet` 의 영상 악보 모드, merge.time_map),
악보 음과 원음이 잘 맞는 구간만 잘라 "원음 구간 + 악보에서 읽은 정답 음" 묶음으로 남긴다. 묶음 모양은 회원이 고친 마디(trainset.py)와
같아서 finetune.prepare 가 함께 읽는다.

    python engine/video_train.py scan  <폴더>                 # 영상 목록, 채점 곡(sample/bench)과 같은 곡은 뺌
    python engine/video_train.py stems --work sample/vt         # 기타 스템 (TAB 어택 맞추기, 기타 모델 입력)
    python engine/video_train.py label --work sample/vt         # 맞는 구간 → work/bundles/<이름>/ (원음·기타 스템 조각 + 정답)
    python engine/video_train.py upload --work sample/vt        # 묶음을 Volume sori-score-jobs 의 train_video/ 로

규칙
- 채점 곡은 절대 넣지 않는다: 제목이 아니라 소리(음 성분)로 sample/bench 의 곡과 견준다 (`same_song`).
- 정답은 악보에서 읽은 음뿐: 악보를 못 읽어 소리 채보로 바꾼 마디(merged.repaired_bars), 박자가 안 맞는 마디(sheet.check_bars)가
  든 구간은 버린다 — 모델이 들은 결과로 모델을 가르치면 제 실수를 다시 배운다.
- 악보 음과 원음의 음 성분이 박마다 닮아야(`AGREE`) 그 구간을 쓴다. 우리 채보와 견주지 않는 까닭: 모델이 이미 잘 듣는 곳만 남게 된다.
- 악보가 그 소리의 전부일 때만 다악기 모델(YourMT3+)용(`complete`): 소리에 노래·베이스·드럼처럼 악보에 없는 악기가 들리면
  "그 소리엔 음이 없다"로 잘못 배우므로 멜로디 전용(lead)으로만 표시한다.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "sample" / "bench"
VIDEO_EXT = {".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v"}
SR = 11025
HOP = 2048                 # 음 성분 칸 ≈ 0.19초
SAME = 0.95                # 이보다 닮으면 채점 곡과 같은 곡 (같은 녹음 0.93~1.0)
UNSURE = 0.85              # 이 사이는 "확인 필요"로 뺀다: 같은 곡 다른 연주 0.91, 화음 진행만 비슷한 다른 곡(왕좌의 게임↔Canon) 0.89


def _ffmpeg() -> str:
    import shutil
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def load_audio(path: Path, sr: int = SR, start: float = 0.0, end: float | None = None) -> np.ndarray:
    cmd = [_ffmpeg(), "-v", "error", "-ss", f"{start:.3f}"] + (["-to", f"{end:.3f}"] if end else []) + \
          ["-i", str(path), "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    return np.frombuffer(subprocess.run(cmd, capture_output=True, check=True).stdout, np.float32).copy()


def fingerprint(path: Path) -> np.ndarray:
    """곡 전체의 음 성분 (12 × 칸), 칸마다 크기 1."""
    import librosa
    y = load_audio(path)
    c = librosa.feature.chroma_cqt(y=y, sr=SR, hop_length=HOP)
    return c / np.maximum(np.linalg.norm(c, axis=0, keepdims=True), 1e-9)


def same_song(a: np.ndarray, b: np.ndarray, win: int = 160) -> float:
    """b 에서 고른 30초 조각 몇 개가 a 의 어딘가와 얼마나 닮았나 (조각마다 가장 닮은 자리의 평균). 조옮김은 안 봄."""
    if a.shape[1] < win or b.shape[1] < win:
        win = min(a.shape[1], b.shape[1]) // 2
    if win < 20:
        return 0.0
    best = []
    for s in np.linspace(0, b.shape[1] - win, 5).astype(int):
        piece = b[:, s:s + win]
        scores = [float((a[:, k:k + win] * piece).sum(axis=0).mean()) for k in range(0, a.shape[1] - win + 1, 4)]
        best.append(max(scores, default=0.0))
    return float(np.median(best))


def bench_prints() -> dict:
    out = {}
    for d in sorted(BENCH.iterdir()):
        f = next(iter(sorted(d.glob("audio.*"))), None)
        if f is not None:
            out[d.name] = fingerprint(f)
    return out


def scan(folder: Path) -> list[dict]:
    """폴더의 영상마다 {file, bench, sim}. bench 가 있으면 채점 곡이라 쓰지 않는다."""
    prints = bench_prints()
    rows = []
    for f in sorted(p for p in folder.iterdir() if p.suffix.lower() in VIDEO_EXT):
        fp = fingerprint(f)
        sims = {k: same_song(v, fp) for k, v in prints.items()}
        k = max(sims, key=sims.get) if sims else None
        s = sims.get(k, 0.0)
        rows.append({"file": f.name, "bench": k if s >= SAME else None, "unsure": k if UNSURE <= s < SAME else None,
                     "sim": round(s, 3),
                     "nearest": k, "seconds": round(fp.shape[1] * HOP / SR)})
    return rows


# ---------- 악보 음 → 원음 시각, 맞는 구간 고르기 -------------------------------------------------------------------
TPB = 960
LSR = 22050
LHOP = 512
AGREE = 0.80               # 마디마다 악보 음 성분과 원음 음 성분의 닮음 (악보를 잘못 읽었거나 박이 어긋나면 0.5 아래)
COVER = 0.80               # 원음 음 성분 가운데 악보에 있는 음이름 몫: 이보다 크면 악보가 그 소리의 전부(complete)
MIN_CLIP, MAX_CLIP = 4.0, 20.0
PROGRAM = {"piano": 0, "guitar": 25, "melody": 73, "bass": 33}   # 역할 → GM (멜로디는 모르면 플루트)
TUNING = {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40}


def _plain(x):
    """numpy 수 → 파이썬 수 (json)."""
    return x.item() if hasattr(x, "item") else str(x)


def _sheet_notes(an: dict) -> dict[str, list]:
    """악보에서 읽은 음 {역할: [[틱, 길이, 음], ...]} (드럼 없음). 소리에서 더한 베이스는 merged.added 로 뺀다."""
    added = set((an.get("merged") or {}).get("added") or [])
    out: dict[str, list] = {}
    for role in ("melody", "piano", "bass"):          # piano_left 는 왼손 표시([틱, 음])라 음표가 아니다
        if role in added:
            continue
        ev = an.get(role) or []
        if ev:
            out[role] = [[int(t), int(l), int(p)] for t, l, ps in ev for p in ps]
    g = an.get("guitar")
    ev = (g.get("faithful") if isinstance(g, dict) else g) or []
    if ev:
        out["guitar"] = [[int(t), int(l), int(p)] for t, l, ps in ev for p in ps]
    return out


def _chroma(notes: list, a: float, b: float) -> np.ndarray:
    v = np.zeros(12)
    for s, e, p in notes:
        o = min(e, b) - max(s, a)
        if o > 0:
            v[p % 12] += o
    return v


def label(an: dict, audio: Path, stem: Path | None = None) -> dict:
    """영상 악보 analysis(merged) + 원음 (+ 기타 스템: TAB 어택 맞추기·음 성분은 말소리·반주를 뺀 기타로) → 마디마다 시각·닮음, 쓸 구간 [[시작 초, 끝 초, {역할: [[초, 끝 초, 음]]}, 닮음, 몫]]."""
    import librosa
    mg = an.get("merged") or {}
    tmap = mg.get("time_map") or []
    if not mg.get("ok") or len(tmap) < 8:
        return {"ok": False, "reason": mg.get("reason") or "악보와 소리의 박을 맞추지 못함", "clips": []}
    xs, ys = np.array([t for t, _ in tmap], float), np.array([s for _, s in tmap], float)
    sec = lambda t: float(np.interp(t, xs, ys))          # noqa: E731
    sheet = an.get("sheet") or {}
    bad = set(sheet.get("check_bars") or []) | set(mg.get("repaired_bars") or [])
    import rhythm as R
    bars = R.bars(an, 0)
    roles: dict[str, list] = {}
    if sheet.get("frets"):                               # TAB: 줄·프렛 순서는 TAB, 시각은 기타 어택 (train_labels)
        import train_labels as TL
        lab = TL.labels(an, str(stem or audio))
        roles["guitar"] = [[s, e, TUNING[st] + f] for s, e, st, f in lab["notes"] if st is not None]
        good_spans = lab["train_spans"]
    else:                                                # 오선: 박 사이를 직선으로 나눈 시각은 어긋난다(엘리제 54%만 어택 50ms 안)
        import train_labels as TL                        # → 마디마다 같은 때 치는 음 묶음을 소리의 어택에 순서대로 짝짓는다
        ev = _sheet_notes(an)
        A = TL.Audio(str(stem if stem and "guitar" in ev else audio))
        by_bar: dict[int, list] = {}
        for r, lst in ev.items():
            for t, l, p in lst:
                if xs[0] <= t <= xs[-1]:
                    by_bar.setdefault(bars.number(t), []).append((t, l, p, r))
        roles = {r: [] for r in ev}
        matched = set()
        for b, items in by_bar.items():
            sa, sb = sec(bars.start(b)), sec(bars.start(b + 1))
            cols = sorted({t for t, _, _, _ in items})
            pk = A.peaks[(A.peaks >= sa - 0.15) & (A.peaks <= sb + 0.15)]
            got = TL.align([sec(t) for t in cols], [sorted({p for tt, _, p, _ in items if tt == t}) for t in cols], pk, A)
            when = dict(zip(cols, got))
            if all(g is not None for g in got):
                matched.add(b)
            for t, l, p, r in items:
                on = when[t] if when[t] is not None else sec(t)
                roles[r].append([on, on + max(0.08, sec(t + l) - sec(t)), p])
        good_spans = None
    y = load_audio(audio, LSR)
    C = librosa.feature.chroma_cqt(y=y, sr=LSR, hop_length=LHOP)          # 몫(cover): 원음 전체에서
    G = librosa.feature.chroma_cqt(y=load_audio(stem, LSR), sr=LSR, hop_length=LHOP) if stem and sheet.get("frets") else C   # 닮음
    fr = lambda s: int(s * LSR / LHOP)                    # noqa: E731
    allnotes = [n for v in roles.values() for n in v]
    rows = []
    n_bars = bars.number(int(xs[-1])) + 1
    for b in range(1, n_bars + 1):
        ta, tb = bars.start(b), bars.start(b + 1)
        if ta < xs[0] or tb > xs[-1]:
            continue
        sa, sb = sec(ta), sec(tb)
        if sb - sa < 0.2:
            continue
        s = _chroma(allnotes, sa, sb)
        au = C[:, fr(sa):max(fr(sa) + 1, fr(sb))].mean(axis=1)
        gu = G[:, fr(sa):max(fr(sa) + 1, fr(sb))].mean(axis=1)
        sim = float(s @ gu / (np.linalg.norm(s) * np.linalg.norm(gu) + 1e-9)) if s.sum() else 0.0
        cover = float(au[s > 0].sum() / (au.sum() + 1e-9)) if s.sum() else 0.0
        ok = b not in bad and sim >= AGREE and s.sum() > 0
        if good_spans is not None:                       # TAB: 기둥을 모두 소리에서 찾은 마디만
            ok = ok and any(a - 0.05 <= sa and sb <= z + 0.05 for a, z in good_spans)
        else:                                            # 오선도 같은 규칙
            ok = ok and b in matched
        rows.append([b, round(sa, 3), round(sb, 3), round(sim, 3), round(cover, 3), ok])
    clips, cur = [], []
    for r in rows + [[None, 0, 0, 0, 0, False]]:          # 이어진 좋은 마디를 4~20초로 묶는다
        if r[5] and (not cur or abs(r[1] - cur[-1][2]) < 0.05) and (not cur or r[2] - cur[0][1] <= MAX_CLIP):
            cur.append(r)
            continue
        if cur and cur[-1][2] - cur[0][1] >= MIN_CLIP:
            a, z = cur[0][1], cur[-1][2]
            notes = {k: [[round(s, 3), round(min(e, z), 3), p] for s, e, p in v if a <= s < z] for k, v in roles.items()}
            clips.append({"bars": [cur[0][0], cur[-1][0]], "span": [a, z], "notes": {k: v for k, v in notes.items() if v},
                          "agree": round(float(np.mean([x[3] for x in cur])), 3),
                          "cover": round(float(np.mean([x[4] for x in cur])), 3)})
        cur = [r] if r[5] else []
    seconds = sum(c["span"][1] - c["span"][0] for c in clips)
    return {"ok": True, "tab": bool(sheet.get("frets")), "bars": len(rows), "good_bars": sum(r[5] for r in rows),
            "clips": clips, "seconds": round(seconds, 1), "rows": rows}


def bundles(name: str, res: dict, audio: Path, out: Path, stem: Path | None = None) -> int:
    """구간마다 묶음 (trainset.py 와 같은 모양): <n>.json + <n>.flac (16 kHz 모노, 구간 앞뒤 1초).
    정답은 악보 음, 여유 1초에도 악보 음이 있으면 담는다(없으면 "음 없음"이 아니라 모름 → edited 로 표시)."""
    import time
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*"):
        f.unlink()
    n = 0
    for c in res["clips"]:
        a, z = c["span"]
        s0, s1 = max(0.0, a - 1.0), z + 1.0
        subprocess.run([_ffmpeg(), "-v", "error", "-y", "-ss", f"{s0:.3f}", "-to", f"{s1:.3f}", "-i", str(audio), "-vn",
                        "-ac", "1", "-ar", "16000", str(out / f"{n}.flac")], check=True)
        if stem is not None:                     # 기타 모델은 기타 스템을 듣는다 (crnn guitar)
            subprocess.run([_ffmpeg(), "-v", "error", "-y", "-ss", f"{s0:.3f}", "-to", f"{s1:.3f}", "-i", str(stem),
                            "-ac", "1", "-ar", "16000", str(out / f"{n}_guitar.flac")], check=True)
        after = {k: [[round(s - s0, 3), round(e - s0, 3), p] for s, e, p in v] for k, v in c["notes"].items()}
        complete = c["cover"] >= COVER
        (out / f"{n}.json").write_text(json.dumps({
            "job_id": f"video-{name}", "n": n, "bars": c["bars"], "clip": [round(s0, 3), round(s1, 3)],
            "edited": [round(a - s0, 3), round(z - s0, 3)], "ops": [], "before": {}, "after": after,
            "programs": {k: PROGRAM.get(k, 0) for k in after}, "engine": "video-sheet", "source": "video",
            "complete": complete, "agree": c["agree"], "cover": c["cover"], "created": time.time()},
            ensure_ascii=False, default=_plain), encoding="utf-8")
        n += 1
    return n


def run(work: Path) -> list[dict]:
    """work/in/<이름>.(mp4…) 와 영상 악보 결과 work/out/<이름>/ (오선)·work/out_tab/<이름>/ (--force-tab) → work/bundles/<이름>/.
    둘 다 있으면 쓸 구간이 더 긴 쪽."""
    rows = []
    for f in sorted(p for p in (work / "in").iterdir() if p.suffix.lower() in VIDEO_EXT):
        cands = [json.loads(p.read_text(encoding="utf-8")) for d in ("out_tab", "out")
                 for p in sorted((work / d / f.stem).glob("*_analysis.json"))]
        cands = [an for an in cands if (an.get("sheet") or {}).get("video")]
        if not cands:
            rows.append({"name": f.stem, "ok": False, "reason": "영상 속 악보를 못 읽음 (소리로만 채보됐거나 결과 없음)"})
            continue
        wav = work / "wav" / f"{f.stem}.wav"            # 소리만 한 번 뽑아 둔다 (librosa 가 영상을 못 여는 PC)
        if not wav.exists():
            import soundfile as sf
            wav.parent.mkdir(parents=True, exist_ok=True)
            sf.write(str(wav), load_audio(f, LSR), LSR)
        stem = work / "stem" / f"{f.stem}.flac"
        stem = stem if stem.exists() else None
        tried = []
        for an in cands:
            try:
                tried.append((label(an, wav, stem), an))
            except Exception as e:  # noqa: BLE001
                tried.append(({"ok": False, "reason": f"{type(e).__name__}: {e}"[:160]}, an))
        res, an = max(tried, key=lambda x: (x[0]["ok"], x[0].get("seconds", 0)))
        if not res["ok"]:
            rows.append({"name": f.stem, **res})
            continue
        n = bundles(f.stem, res, wav, work / "bundles" / f.stem, stem)
        (work / "labels").mkdir(exist_ok=True)              # 묶음 폴더 밖에 (prepare 가 묶음으로 읽지 않게)
        (work / "labels" / f"{f.stem}.json").write_text(json.dumps({k: v for k, v in res.items() if k != "clips"}, default=_plain), encoding="utf-8")
        rows.append({"name": f.stem, "ok": True, "tab": res["tab"], "bars": res["bars"], "good_bars": res["good_bars"],
                     "bundles": n, "seconds": res["seconds"],
                     "complete_seconds": round(sum(c["span"][1] - c["span"][0] for c in res["clips"] if c["cover"] >= COVER), 1),
                     "warp": (an.get("merged") or {}).get("warp_score"), "check_bars": len((an.get("sheet") or {}).get("check_bars") or [])})
    return rows


def stems(work: Path) -> None:
    """영상마다 Demucs 기타 스템을 서버(modal_app.real_prep, Volume sori-train data/real/vt_<이름>_stem.flac)에서 받아 work/stem/ 에."""
    import shutil
    from concurrent.futures import ThreadPoolExecutor
    modal = shutil.which("modal") or str(Path(sys.executable).parent / "Scripts" / "modal.exe")
    (work / "stem").mkdir(parents=True, exist_ok=True)

    def one(f: Path) -> str:
        dst = work / "stem" / f"{f.stem}.flac"
        if dst.exists():
            return f"{f.stem} 있음"
        r = subprocess.run([modal, "run", str(ROOT / "engine" / "modal_app.py") + "::real_prep_local", "--name", f"vt_{f.stem}",
                            "--audio", str(f)], capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode:
            return f"{f.stem} 실패 {(r.stdout + r.stderr)[-300:]}"
        subprocess.run([modal, "volume", "get", "--force", "sori-train", f"data/real/vt_{f.stem}_stem.flac", str(dst)], check=True,
                       capture_output=True)
        return f"{f.stem} 받음"
    with ThreadPoolExecutor(3) as ex:
        for m in ex.map(one, sorted(p for p in (work / "in").iterdir() if p.suffix.lower() in VIDEO_EXT)):
            print(m, flush=True)


def upload(work: Path) -> None:
    """묶음을 변환 서버 Volume(sori-score-jobs)의 train_video/<이름>/ 로 (finetune.prepare 가 읽는다)."""
    import shutil
    modal = shutil.which("modal") or str(Path(sys.executable).parent / "Scripts" / "modal.exe")
    for d in sorted((work / "bundles").iterdir()):
        if any(d.glob("*.json")):
            subprocess.run([modal, "volume", "rm", "-r", "sori-score-jobs", f"train_video/{d.name}"], capture_output=True)
            subprocess.run([modal, "volume", "put", "sori-score-jobs", str(d), f"train_video/{d.name}"], check=True)
            print("올림", d.name)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["scan", "stems", "label", "upload"])
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--work", default="sample/vt")
    a = ap.parse_args()
    if a.cmd == "scan":
        for r in scan(Path(a.folder)):
            tag = "채점곡 " + r["bench"] if r["bench"] else "확인 필요 " + r["unsure"] if r["unsure"] else "쓸 수 있음"
            print(f"{tag:16s} 닮음 {r['sim']:.2f} ({r['nearest']})  {r['seconds']:4d}초  {r['file']}")
    elif a.cmd == "label":
        for r in run(Path(a.work)):
            print(json.dumps(r, ensure_ascii=False, default=_plain))
    elif a.cmd == "stems":
        stems(Path(a.work))
    else:
        upload(Path(a.work))


if __name__ == "__main__":
    sys.exit(main())
