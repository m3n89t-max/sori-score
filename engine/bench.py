"""정답 묶음 자동 채점: 엔진을 고칠 때마다 '악보가 있는 곡'들에서 점수가 오르는지 떨어지는지 본다.

곡 자료는 sample/bench/<곡>/ (저작권 음원이라 커밋하지 않음):
  meta.json      제목, 정답(영상 악보에서 옮긴 것) — chords{ref,bars}, melody{pitches}, piano{starts,pages}
  audio.*        음원
  stems/*.mp3    Demucs 로 나눈 소리 (빠른 채점에서 코드 다시 뽑기용)
  analysis.json  마지막 전체 채보 결과

  python engine/bench.py              빠른 채점 (몇십 초, 비용 없음): 저장된 analysis 로 음표 점수,
                                      코드는 지금 chords.py 로 stems 에서 다시 뽑아 채점, 편곡(총보 두 난이도)이 오류 없이 되는지
  python engine/bench.py --full       전체 채점: 곡마다 지금 엔진 코드로 Modal 에서 처음부터 채보(GPU, 곡당 1~3분) → analysis 갱신
  python engine/bench.py --song winter    한 곡만

결과는 sample/bench/history.jsonl 에 쌓이고, 지난번·최고 기록과 비교해 떨어진 항목을 ▼ 로 표시한다(2점 넘게 떨어지면 끝에 경고).
점수 기준:
  코드  반마디마다 근음+장단 일치(이름까지 = 7화음 등 이름도 일치). 처음 몇 반마디 어긋남(±8)은 가장 잘 맞는 자리로 맞춤
  멜로디 음 순서 맞추기(편집 거리)로 맞은 음 개수 → F1, 음이름(옥타브 무시)
  피아노 영상 한 쪽(페이지) 시간 구간마다 음 개수 비교 → F1 (정확한 높이)
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
BENCH = ROOT / "sample" / "bench"
sys.path.insert(0, str(Path(__file__).resolve().parent))

NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
PCS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]
DROP_WARN = 2.0   # 점(%) — 이보다 많이 떨어지면 경고


# ---------- 코드 ----------
def parse_chord(name: str) -> tuple[int, str, str]:
    m = re.match(r"([A-G])([#b]?)(.*)", name)
    root = (NOTE[m[1]] + (1 if m[2] == "#" else -1 if m[2] == "b" else 0)) % 12
    q = m[3]
    fam = "min" if re.match(r"m(?!aj)", q) else "maj"
    ext = q.replace("m", "", 1) if fam == "min" else q
    ext = {"7-5": "m7b5", "7b5": "m7b5", "Maj7": "maj7", "M7": "maj7"}.get(ext, ext)
    return root, fam, ext


def score_chords(ref: dict, an: dict) -> dict:
    events = []
    for tok in ref["ref"].split("|"):
        pos, name = tok.split(" ")
        bar, beat = map(int, pos.split(":"))
        events.append(((bar - 1) * 2 + (beat - 1) // 2, name))
    want, cur, k = [], None, 0
    for h in range(ref["bars"] * 2):
        while k < len(events) and events[k][0] <= h:
            cur = events[k][1]
            k += 1
        want.append(cur)
    hb = an["tpb"] * 2
    got = {}
    for c in an["chords"]:
        s, d, r, q = c[:4]
        nm = c[4] if len(c) > 4 else ""
        for h in range(max(0, s // hb), (s + d) // hb):
            got[h] = (r, q, nm)
    shift = max(range(-8, 9), key=lambda sh: sum(1 for h, n in enumerate(want) if n and (h + sh) in got
                                                   and got[h + sh][0] == parse_chord(n)[0]))
    rq = full = 0
    wrong = []
    for h, n in enumerate(want):
        if not n:
            continue
        r, fam, ext = parse_chord(n)
        e = got.get(h + shift)
        ok = bool(e and e[0] == r and e[1] == fam)
        e_ext = parse_chord(e[2])[2] if e and e[2] else ""
        rq += ok
        full += ok and e_ext == ext
        if not (ok and e_ext == ext):
            said = "-" if not e else e[2] or ("N.C." if e[0] < 0 else PCS[e[0]] + ("m" if e[1] == "min" else ""))
            wrong.append(f"{h // 2 + 1}{'ab'[h % 2]}:{n}→{said}")
    n = sum(1 for x in want if x)
    return {"코드": 100 * rq / n, "코드 이름": 100 * full / n, "_틀림": wrong}


def rechord(an: dict, stems: Path) -> dict:
    """지금 chords.py 로 코드만 다시 뽑는다 (analysis.build 와 같은 호출)."""
    import chords as ch
    from score import Grid
    g = an["grid"]
    grid = Grid(g["beats"], g["origin"], g["num_beats"], g.get("tab_shift", 0))
    segs, key = ch.for_grid(stems, grid, an["tpb"])
    out = dict(an)
    out["chords"] = [[s.tick, s.length, s.root, s.quality] + ([s.name] if s.name else []) for s in segs]
    out["key"] = [key.tonic, key.mode]
    return out


# ---------- 멜로디 ----------
def _hits(a: list[int], b: list[int]) -> int:
    n, m = len(a), len(b)
    D = np.zeros((n + 1, m + 1), int)
    D[:, 0] = range(n + 1)
    D[0, :] = range(m + 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            D[i, j] = min(D[i - 1, j] + 1, D[i, j - 1] + 1, D[i - 1, j - 1] + (a[i - 1] != b[j - 1]))
    i, j, hit = n, m, 0
    while i and j:
        if D[i, j] == D[i - 1, j - 1] + (a[i - 1] != b[j - 1]):
            hit += a[i - 1] == b[j - 1]
            i, j = i - 1, j - 1
        elif D[i, j] == D[i - 1, j] + 1:
            i -= 1
        else:
            j -= 1
    return hit


def score_melody(ref: dict, an: dict) -> dict:
    want = [p % 12 for p in ref["pitches"]]
    got = [(e[2][-1] if isinstance(e[2], list) else e[2]) % 12 for e in sorted(an.get("melody") or [], key=lambda e: e[0])]
    h = _hits(want, got)
    P, R = h / max(len(got), 1), h / max(len(want), 1)
    return {"멜로디": 100 * 2 * P * R / max(P + R, 1e-9)}


# ---------- 피아노 ----------
def score_piano(ref: dict, an: dict) -> dict:
    g = an["grid"]
    beats = np.asarray(g["beats"], float)
    tpb = an["tpb"]
    period = float(np.median(np.diff(beats)))

    def t_of(tick):
        b = tick / tpb + g["origin"]
        return float(np.interp(b, np.arange(len(beats)), beats, left=beats[0] + b * period))

    got = [(t_of(t), q) for t, _, p in (an.get("piano") or []) for q in (p if isinstance(p, list) else [p])]
    starts = ref["starts"]
    h = r = e = 0
    for i, page in enumerate(ref["pages"]):
        if not page:
            continue
        R = Counter(page)
        E = Counter(p for t, p in got if starts[i] <= t < starts[i + 1])
        h += sum((R & E).values())
        r += sum(R.values())
        e += sum(E.values())
    P, Rr = h / max(e, 1), h / max(r, 1)
    return {"피아노": 100 * 2 * P * Rr / max(P + Rr, 1e-9)}


# ---------- 편곡이 되는지 ----------
def arranges(an: dict) -> str:
    import pipeline
    tmp = Path(tempfile.mkdtemp())
    try:
        for level in ("faithful", "easy"):
            pipeline.arrange(json.loads(json.dumps(an)), tmp / f"s_{level}", "score", "guitar", level, "bench")
        return "ok"
    except Exception as e:   # noqa: BLE001 — 어떤 오류든 기록
        return f"실패: {type(e).__name__}: {e}"[:200]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ---------- 전체 채보 ----------
def full_run(song: Path) -> None:
    meta = json.loads((song / "meta.json").read_text(encoding="utf-8"))
    out = Path(tempfile.mkdtemp())
    modal = shutil.which("modal") or str(Path(sys.executable).parent / "Scripts" / "modal.exe")
    cmd = [modal, "run", str(ROOT / "engine" / "modal_app.py"), "--audio", str(song / meta["audio"]),
           "--arrangement", "score", "--level", "faithful", "--out", str(out)]
    print(f"  Modal 채보 중… ({song.name})", flush=True)
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
    found = list(out.rglob("*_analysis.json"))
    if r.returncode or not found:
        raise RuntimeError(f"{song.name} 채보 실패:\n{(r.stdout + r.stderr)[-1500:]}")
    shutil.copy(found[0], song / "analysis.json")
    shutil.rmtree(out, ignore_errors=True)


# ---------- 기록·비교 ----------
def git_rev() -> str:
    try:
        rev = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain", "engine"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
        return rev + ("+수정중" if dirty else "")
    except OSError:
        return "?"


def main() -> None:
    ap = argparse.ArgumentParser(description="정답 묶음 자동 채점")
    ap.add_argument("--full", action="store_true", help="Modal 에서 처음부터 채보 (GPU 비용)")
    ap.add_argument("--song", help="한 곡만 (폴더 이름)")
    ap.add_argument("--no-arrange", action="store_true", help="편곡 오류 검사 생략")
    ap.add_argument("-v", action="store_true", help="틀린 코드 자리 보이기")
    a = ap.parse_args()

    songs = sorted(p for p in BENCH.iterdir() if (p / "meta.json").exists()) if BENCH.exists() else []
    if a.song:
        songs = [p for p in songs if p.name == a.song]
    if not songs:
        sys.exit(f"채점할 곡이 없습니다: {BENCH}/<곡>/meta.json")

    hist_path = BENCH / "history.jsonl"
    history = [json.loads(l) for l in hist_path.read_text(encoding="utf-8").splitlines() if l.strip()] if hist_path.exists() else []
    t0 = time.time()
    results: dict[str, dict] = {}
    for song in songs:
        meta = json.loads((song / "meta.json").read_text(encoding="utf-8"))
        if a.full:
            full_run(song)
        an = json.loads((song / "analysis.json").read_text(encoding="utf-8"))
        if meta.get("chords") and (song / "stems").exists() and not a.full:
            an = rechord(an, song / "stems")
        res: dict = {}
        if meta.get("chords"):
            res.update(score_chords(meta["chords"], an))
        if meta.get("melody"):
            res.update(score_melody(meta["melody"], an))
        if meta.get("piano"):
            res.update(score_piano(meta["piano"], an))
        if not a.no_arrange:
            res["_편곡"] = arranges(an)
        results[song.name] = res

    # 표: 지난번·최고와 비교 (같은 방식 — 빠른/전체 — 끼리)
    mode = "full" if a.full else "quick"
    same = [h for h in history if h.get("mode") == mode]
    last = same[-1]["scores"] if same else {}
    drops = []
    print(f"\n정답 묶음 채점 ({'전체' if a.full else '빠른'}, {git_rev()}, {time.time() - t0:.0f}초)")
    for name, res in results.items():
        meta = json.loads((BENCH / name / "meta.json").read_text(encoding="utf-8"))
        print(f"\n■ {meta['title']} — {meta.get('kind', '')}")
        for k, v in res.items():
            if k.startswith("_"):
                continue
            prev = last.get(name, {}).get(k)
            best = max((h["scores"].get(name, {}).get(k, -1) for h in same), default=-1)
            mark = ""
            if prev is not None:
                d = v - prev
                mark = f"  ▲{d:.1f}" if d > 0.05 else f"  ▼{-d:.1f}" if d < -0.05 else "  ="
                if d < -DROP_WARN:
                    drops.append(f"{meta['title']} {k} {prev:.1f}→{v:.1f}")
            if best >= 0 and v < best - DROP_WARN:
                mark += f" (최고 {best:.1f})"
            print(f"  {k:8s} {v:5.1f}%{mark}")
        if res.get("_편곡") and res["_편곡"] != "ok":
            print(f"  편곡     {res['_편곡']}")
            drops.append(f"{meta['title']} 편곡 {res['_편곡']}")
        if a.v and res.get("_틀림"):
            print("  틀린 코드:", " ".join(res["_틀림"]))

    if not a.song:
        rec = {"time": time.strftime("%Y-%m-%d %H:%M"), "rev": git_rev(), "mode": mode,
               "scores": {n: {k: round(v, 2) for k, v in r.items() if not k.startswith("_")} for n, r in results.items()}}
        with hist_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    if drops:
        print("\n⚠ 떨어진 항목:\n  " + "\n  ".join(drops))
        sys.exit(1)
    print("\n떨어진 항목 없음")


if __name__ == "__main__":
    main()
