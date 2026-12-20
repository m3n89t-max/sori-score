"""학습용 자료 모으기 (3-13): 사용자가 고친 마디를 "원음 구간 + 고치기 전 음 + 고친 뒤 음" 한 묶음으로 남긴다.

- 학습에 쓰기로 동의한 회원의 곡만 (status `train_ok`). 동의가 없으면 아무것도 남기지 않는다.
- 원음 소리(sound.m4a, 3-10)가 남아 있는 곡만 — 소리가 없으면 정답 음표만으로는 학습할 수 없다.
- 마디를 짚은 수정(set_pitch·delete_note·clear·heard 등)만. 파트 전체 조옮김·삭제는 채보 정답이 아니라 편곡 취향이라 뺀다.
- 고친 마디만 정답이다. 안 고친 마디는 맞았는지 모르므로 담지 않는다.

묶음: /data/train/<job_id>/<n>.json + <n>.flac (16 kHz 모노, YourMT3+ 입력과 같은 형식)
  json: {job_id, n, bars:[처음, 끝], clip:[시작 초, 끝 초], ops:[...], before:{역할:[[초, 끝 초, 음]]}, after:{...},
         engine, created}
  음표 시각은 잘라 낸 소리 파일 기준 초 → 파인튜닝 때 그대로 MIDI 정답이 된다 (`to_midi`).
곡을 지우거나 동의를 거두면 `forget(job_id)` 로 묶음을 지운다.
"""
from __future__ import annotations

import bisect
import json
import shutil
import subprocess
import time
from pathlib import Path

TRAIN_ROOT = Path("/data/train")
MARGIN = 1.0                 # 잘라 낼 소리 앞뒤 여유 (초)
SKIP_OPS = {"transpose", "remove_part", "set_tempo", "set_style", "set_chord", "simplify"}


def _seconds(an: dict, off: int, tpb: int):
    """악보 틱 → 원음 초. 악보 틱 - off = 분석 틱, 분석 틱 / tpb + origin = 박 번호, 박 번호 → beats 시각(사이는 직선)."""
    g = an["grid"]
    beats = [float(b) for b in g["beats"]]
    origin = int(g.get("origin", 0))

    def f(tick: int) -> float:
        x = (tick - off) / tpb + origin
        i = max(0, min(len(beats) - 2, int(x // 1)))
        return beats[i] + (x - i) * (beats[i + 1] - beats[i])
    return f


def _bars_of(edit: dict) -> tuple[int, int] | None:
    if edit.get("op") in SKIP_OPS or "bar" not in edit:
        return None
    a = int(edit["bar"])
    return a, int(edit.get("bar_end") or a)


def _notes_in(parts: dict, t0: int, t1: int, sec) -> dict:
    out = {}
    for role, events in (parts.get("parts") or {}).items():
        notes = [[round(sec(t), 3), round(sec(t + d), 3), p] for t, d, ps in events if t0 <= t < t1 for p in ps]
        if notes:
            out[role] = sorted(notes)
    return out


def collect(job_id: str, st: dict, analysis: Path, old_parts: Path | None, new_parts: Path, sound: Path,
            root: Path = TRAIN_ROOT) -> int:
    """process_arrange 가 수정을 적용한 뒤 부른다. 이번에 새로 들어온 수정만 묶는다. 남긴 묶음 수를 돌려준다."""
    if not st.get("train_ok") or not sound.exists() or not old_parts or not old_parts.exists():
        return 0
    import rhythm as R
    edits = list(st.get("edits") or [])
    done = int(st.get("train_saved") or 0)
    new = [e for e in edits[done:] if _bars_of(e)]
    if not new:
        return 0
    an = json.loads(analysis.read_text(encoding="utf-8"))
    old, cur = json.loads(old_parts.read_text(encoding="utf-8")), json.loads(new_parts.read_text(encoding="utf-8"))
    tpb = int(cur.get("tpb") or an.get("tpb") or 960)
    sec = _seconds(an, R.bar_offset(an), tpb)
    starts = list(cur.get("bars") or [])
    if not starts:
        return 0

    def tick_of(bar: int) -> int:                  # 악보에 보이는 마디 번호 → 시작 틱 (parts.json bars, 1마디 = 0번)
        if bar - 1 < len(starts):
            return int(starts[max(0, bar - 1)])
        return int(starts[-1]) + (bar - len(starts)) * int(cur.get("measure") or 4 * tpb)

    out_dir = root / job_id
    out_dir.mkdir(parents=True, exist_ok=True)
    n0 = len(list(out_dir.glob("*.json")))
    saved = 0
    for e in new:
        a, b = _bars_of(e)
        t0, t1 = tick_of(a), tick_of(b + 1)
        before, after = _notes_in(old, t0, t1, sec), _notes_in(cur, t0, t1, sec)
        if before == after:
            continue
        s0, s1 = max(0.0, sec(t0) - MARGIN), sec(t1) + MARGIN
        n = n0 + saved
        flac = out_dir / f"{n}.flac"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{s0:.3f}", "-to", f"{s1:.3f}", "-i", str(sound),
                        "-ac", "1", "-ar", "16000", str(flac)], check=True, timeout=120)
        shift = lambda notes: {r: [[round(x - s0, 3), round(y - s0, 3), p] for x, y, p in v] for r, v in notes.items()}  # noqa: E731
        (out_dir / f"{n}.json").write_text(json.dumps({
            "job_id": job_id, "n": n, "bars": [a, b], "clip": [round(s0, 3), round(s1, 3)],
            "ops": [e], "before": shift(before), "after": shift(after),
            "engine": (st.get("summary") or {}).get("multi") or st.get("engine"), "created": time.time(),
        }, ensure_ascii=False), encoding="utf-8")
        saved += 1
    return saved


def forget(job_id: str, root: Path = TRAIN_ROOT) -> None:
    """곡 삭제·동의 철회 때 그 곡의 묶음을 모두 지운다."""
    shutil.rmtree(root / job_id, ignore_errors=True)


def to_midi(bundle: Path, out: Path) -> Path:
    """묶음의 고친 뒤 음(정답)을 MIDI 로 — 같은 이름의 .flac 과 짝지어 파인튜닝 자료가 된다."""
    import pretty_midi
    d = json.loads(Path(bundle).read_text(encoding="utf-8"))
    pm = pretty_midi.PrettyMIDI()
    for role, notes in d["after"].items():
        inst = pretty_midi.Instrument(program=0, name=role)
        inst.notes = [pretty_midi.Note(velocity=80, pitch=int(p), start=float(s), end=max(float(e), float(s) + 0.05))
                      for s, e, p in notes]
        pm.instruments.append(inst)
    pm.write(str(out))
    return out


def stats(root: Path = TRAIN_ROOT) -> dict:
    """모인 양: 곡 수·묶음 수·소리 길이(분). 파인튜닝은 수십 시간 분량부터 효과가 보인다."""
    files = list(root.glob("*/*.json"))
    minutes = sum((lambda c: c[1] - c[0])(json.loads(f.read_text(encoding="utf-8"))["clip"]) for f in files) / 60
    return {"songs": len({f.parent.name for f in files}), "bundles": len(files), "minutes": round(minutes, 1)}


def _test() -> None:
    """작은 가짜 곡으로 시각 변환·마디 범위·전후 비교를 확인한다 (ffmpeg 없이)."""
    an = {"grid": {"beats": [i * 0.5 for i in range(40)], "origin": 0, "num_beats": 4}, "tpb": 960}
    sec = _seconds(an, 0, 960)
    assert sec(0) == 0.0 and sec(960) == 0.5 and abs(sec(480) - 0.25) < 1e-9
    assert _bars_of({"op": "transpose", "bar": 3}) is None and _bars_of({"op": "heard", "bar": 2, "bar_end": 3}) == (2, 3)
    parts = {"parts": {"piano": [[0, 480, [60, 64]], [3840, 960, [67]]]}}
    assert _notes_in(parts, 3840, 7680, sec) == {"piano": [[2.0, 2.5, 67]]}
    print("trainset ok")


if __name__ == "__main__":
    _test()
