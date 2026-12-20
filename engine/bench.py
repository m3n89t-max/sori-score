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
DROP_WARN = 2.0
PAGE_TOL = 0.75   # 초
RHYTHM_TOL = 0.125   # 박 (32분음표)   # 점(%) — 이보다 많이 떨어지면 경고


# ---------- 코드 ----------
def parse_chord(name: str) -> tuple[int, str, str]:
    name = name.split("/")[0]          # 'B/D#' 의 베이스는 비교에서 뺌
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


def _secs(an: dict):
    """틱 → 원음 초."""
    b, o, T = np.asarray(an["grid"]["beats"], float), an["grid"]["origin"], an["tpb"]
    per, n = float(np.median(np.diff(b))), len(b) - 1

    def f(t):
        x = t / T + o
        return float(b[0] + x * per) if x < 0 else float(b[-1] + (x - n) * per) if x > n else float(np.interp(x, np.arange(n + 1), b))
    return f


def score_timed(ref: dict, an: dict) -> dict:
    """빠르기가 일정한 반주 음원: 정답 박 시각(t0 + i*beat)에 들리는 코드와 비교한다. 순서가 아니라 시각으로 보므로 되풀이되는
    진행에서 점수가 부풀지 않는다. 소리 없는 앞뒤(N.C.)는 뺀다. 마디선: 우리 마디 시작이 정답 마디의 1·3박에서 1/4박 안인 비율."""
    f = _secs(an)
    segs = [(f(c[0]), f(c[0] + c[1]), c) for c in an["chords"]]
    ok = full = n = 0
    wrong = []
    for i, (name, pos) in enumerate(ref["beats"]):
        t = ref["t0"] + (i + 0.5) * ref["beat"]
        c = next((c for a, b, c in segs if a <= t < b), None)
        if c is None or c[2] < 0:
            continue
        n += 1
        root, fam, ext = parse_chord(name)
        hit = c[2] == root and c[3] == fam
        said = c[4] if len(c) > 4 else ""
        ok += hit
        full += hit and (parse_chord(said)[2] if said else "") == ext
        if not hit:
            wrong.append(f"{pos}:{name}→{said or PCS[c[2]] + ('m' if c[3] == 'min' else '')}")
    end = ref["t0"] + len(ref["beats"]) * ref["beat"]
    bar = an["grid"]["num_beats"] * an["tpb"]
    starts = [f(k * bar) for k in range(int(max(c[0] + c[1] for c in an["chords"]) // bar))]
    at = [((t - ref["t0"]) / ref["beat"]) for t in starts if ref["t0"] - 0.1 <= t < end]
    line = sum(abs((x + 1) % 2 - 1) <= 0.25 for x in at) / max(1, len(at))
    return {"코드": 100 * ok / max(1, n), "코드 이름": 100 * full / max(1, n), "마디선": 100 * line, "_틀림": wrong}


def score_tab(ref: list, an: dict, tol: float = 0.1) -> dict:
    """영상 TAB 정답 마디 [[시작 초, 끝 초, [[초, 음], ...]], ...] 대 원곡 충실 기타. 마디마다 시각을 한 번(±0.6초) 맞춘다."""
    f = _secs(an)
    got = sorted((f(t), p) for t, _, ps in an["guitar"]["faithful"] for p in ps)
    hit = want = said = 0
    for s, e, notes in ref:
        near = [g for g in got if s - 1.2 <= g[0] <= e + 1.2]
        best = (0, 0.0)
        for d in sorted(np.arange(-0.6, 0.601, 0.05), key=abs):
            used: set = set()
            for t, p in notes:
                c = [(abs(t + d - u), k) for k, (u, q) in enumerate(near) if q == p and k not in used and abs(t + d - u) <= tol]
                if c:
                    used.add(min(c)[1])
            if len(used) > best[0]:
                best = (len(used), float(d))
        hit, want = hit + best[0], want + len(notes)
        said += sum(s + best[1] - 0.05 <= u < e + best[1] - 0.05 for u, _ in got)
    P, R = hit / max(1, said), hit / max(1, want)
    return {"기타": 100 * 2 * P * R / max(P + R, 1e-9)}


def rechord(an: dict, stems: Path) -> dict:
    """지금 chords.py 로 코드만 다시 뽑는다 (analysis.build 와 같은 호출)."""
    import chords as ch
    from score import Grid
    g = an["grid"]
    grid = Grid(g["beats"], g["origin"], g["num_beats"], g.get("tab_shift", 0), g.get("meters"))
    notes = [tuple(e) for e in an["guitar"]["faithful"] + (an.get("piano") or [])]
    segs, key = ch.for_grid(stems, grid, an["tpb"], notes or None)
    out = dict(an)
    out["chords"] = [[s.tick, s.length, s.root, s.quality] + ([s.name] if s.name else []) for s in segs]
    out["key"] = [key.tonic, key.mode]
    out["chord_alts"] = [getattr(s, "alts", []) for s in segs]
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
def score_piano(ref: dict, an: dict, events: list | None = None, label: str = "피아노") -> dict:
    g = an["grid"]
    beats = np.asarray(g["beats"], float)
    tpb = an["tpb"]
    period = float(np.median(np.diff(beats)))

    def t_of(tick):
        b = tick / tpb + g["origin"]
        return float(np.interp(b, np.arange(len(beats)), beats, left=beats[0] + b * period))

    src = an.get("piano") or [] if events is None else events
    got = sorted((t_of(t), q) for t, _, p in src for q in (p if isinstance(p, list) else [p]))
    starts = ref["starts"]
    # 쪽이 바뀌는 순간 근처 음은 영상의 넘김 시점에 따라 앞·뒤 쪽 어느 쪽에도 들 수 있다: 경계 ±PAGE_TOL 초까지
    # 같은 높이 음을 찾는다 (쪽 안 음을 먼저). 채보 음 하나는 한 번만 맞춘다.
    used = [False] * len(got)
    left = [(i, p) for i, page in enumerate(ref["pages"]) for p in page]
    r, h = len(left), 0
    for tol in (0.0, PAGE_TOL):          # 1차: 쪽 안에서만, 2차: 남은 음을 경계 근처에서
        rest = []
        for i, p in left:
            lo, hi = starts[i] - tol, starts[i + 1] + tol
            j = next((j for j, (t, q) in enumerate(got) if not used[j] and q == p and lo <= t < hi), None)
            if j is None:
                rest.append((i, p))
            else:
                used[j] = True
                h += 1
        left = rest
    e = sum(1 for t, _ in got if starts[0] - PAGE_TOL <= t < starts[len(ref["pages"])] + PAGE_TOL)
    P, Rr = h / max(e, 1), h / max(r, 1)
    wrong = []
    for i in range(len(ref["pages"])):
        miss = sorted(p for k, p in left if k == i)
        extra = sorted(q for (t, q), u in zip(got, used) if not u and starts[i] <= t < starts[i + 1])
        if miss or extra:
            wrong.append(f"\n    {i + 1}쪽 놓침 {miss} 더함 {extra}")
    out = {label: 100 * 2 * P * Rr / max(P + Rr, 1e-9), "_틀림": wrong}
    if ref.get("onsets") and events is None:
        out["피아노 박자"] = piano_rhythm(ref, an, t_of)
        import rhythm as R     # 악보에 적힌 박자 (박자 정리 뒤): 정리가 16분음표를 8분 화음으로 뭉치면 여기서 떨어진다
        out["악보 박자"] = piano_rhythm(ref, an, t_of, R.piano_events(an, "faithful"))
    return out


def score_piano_melody(ref: dict, mel_pages: list, an: dict) -> float:
    """피아노 곡의 멜로디: 악보 오른손 맨 윗음(정답, 쪽마다)과 엔진이 멜로디로 뽑은 음(rhythm.melody_line — 편곡의
    멜로디 악기가 받는 음)을 쪽마다 순서 맞춰 비교, 정확한 높이, F1. 손보정으로 알 수 없는 쪽(None)은 뺌."""
    import rhythm as R
    g = an["grid"]
    beats = np.asarray(g["beats"], float)
    tpb = an["tpb"]
    period = float(np.median(np.diff(beats)))

    def t_of(tick):
        b = tick / tpb + g["origin"]
        return float(np.interp(b, np.arange(len(beats)), beats, left=beats[0] + b * period))

    got = sorted((t_of(t), ps[-1]) for t, _, ps in R.melody_line(an, "faithful"))
    starts = ref["starts"]
    h = r = e = 0
    for i, want in enumerate(mel_pages):
        if want is None:
            continue
        mine = [q for t, q in got if starts[i] <= t < starts[i + 1]]
        h += _hits(want, mine)
        r += len(want)
        e += len(mine)
    P, Rr = h / max(e, 1), h / max(r, 1)
    return 100 * 2 * P * Rr / max(P + Rr, 1e-9)


def piano_rhythm(ref: dict, an: dict, t_of, events=None) -> float:
    """박자: 쪽마다 악보 음의 박 위치(쪽 첫 박 기준)와 채보 음의 박 위치가 ±RHYTHM_TOL 박 안이고 높이가 같은지.
    쪽마다 한 번 위치를 맞춘다(박 추적이 박을 하나 더하거나 빼도 그 뒤 쪽이 모두 틀리지 않게). F1.
    악보 인식이 박자를 망친 쪽(onsets 가 null)은 뺀다."""
    tpb = an["tpb"]
    scale = an.get("tempo_fix", 1.0) or 1.0          # 템포를 두 배로 고친 곡: 악보 4분음표 = 박 추적의 반 박
    src = an.get("piano") or [] if events is None else events
    notes = [(t_of(t), t / tpb * scale, q) for t, _, p in src for q in (p if isinstance(p, list) else [p])]
    starts, beats_in = ref["starts"], ref["page_beats"]
    page_start = [sum(beats_in[:i]) for i in range(len(beats_in))]
    # 전체 위치 맞춤: 쪽 경계 시각으로 첫 쪽의 박 위치를 어림
    hit = r = e = 0
    prev = None
    for i, ons in enumerate(ref["onsets"]):
        if ons is None:
            continue
        lo, hi = starts[i], starts[i + 1]
        mine = [(b, q) for t, b, q in notes if lo - PAGE_TOL <= t < hi + PAGE_TOL]
        want = [(page_start[i] + o, p) for o, p in ons]
        if not mine or not want:
            r += len(want)
            continue
        # 이 쪽의 위치 맞춤 후보: 쪽 안 채보 음의 첫 박을 악보 첫 박에 (4분의 1박 단위로 ±2박)
        base = min(b for t, b, q in notes if lo <= t < hi) - want[0][0] if any(lo <= t < hi for t, _, _ in notes) else 0
        cands = [base + k / 4 for k in range(-8, 9)] + ([prev + k / 4 for k in range(-4, 5)] if prev is not None else [])
        best = (-1, 0.0)
        for sh in cands:
            used, h = set(), 0
            for wb, wp in want:
                j = next((j for j, (b, q) in enumerate(mine) if j not in used and q == wp and abs(b - sh - wb) <= RHYTHM_TOL), None)
                if j is not None:
                    used.add(j)
                    h += 1
            if h > best[0]:
                best = (h, sh)
        prev = best[1]
        hit += best[0]
        r += len(want)
        e += sum(1 for t, b, q in notes if lo <= t < hi)
    P, R = hit / max(e, 1), hit / max(r, 1)
    return 100 * 2 * P * R / max(P + R, 1e-9)


# ---------- 편곡이 되는지 ----------
def score_meters(ref: list, an: dict) -> float:
    """박자표: 정답 meters [[마디, 박 수, 마디 수]](악보 마디 번호) 와 채보 grid.meters 를 마디마다 박 수로 비교 (%)."""
    import rhythm as R
    measure = an["grid"]["num_beats"] * R.TPB
    got = R.bars(an, R.bar_offset(an))
    runs = []
    for bar, k, n in sorted(ref):          # 정답 마디 번호 → 틱 (앞 구간들의 길이를 따라가며)
        want = R.Bars(measure, runs)
        runs.append((want.start(bar), k, n))
    want = R.Bars(measure, runs)
    last = max(t + l for t, l, _ in an.get("piano", []) + an["melody"] + an["bass"]) if (an.get("piano") or an["melody"] or an["bass"]) else measure
    ws, gs = want.starts(last), got.starts(last)
    wl = [b - a for a, b in zip(ws, ws[1:])]
    gl = [b - a for a, b in zip(gs, gs[1:])]
    n = max(len(wl), 1)
    return round(100 * sum(1 for a, b in zip(wl, gl) if a == b) / n, 1)


def score_piano_solo(ref: dict, an: dict) -> float:
    """"피아노 한 대 · 들리는 그대로"(자유 편성) 악보의 음을 정답과 비교. 총보 점수만 보던 동안 이 편곡이 들린 음을
    버리고 코드로 반주를 지어 54% 였던 것을 놓쳤다 (2026-12-19)."""
    import orchestrate
    import rhythm as R
    tmp = Path(tempfile.mkdtemp())
    try:
        parts = [{"role": r, "instrument": "piano"} for r in ("melody", "accomp", "bass")]
        s = orchestrate.build(json.loads(json.dumps(an)), parts, "faithful", tmp / "p", "bench")
        data = json.loads(Path(s["parts_json"]).read_text(encoding="utf-8"))["parts"]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    off = R.bar_offset(an)
    return score_piano(ref, an, [(t - off, l, ps) for ev in data.values() for t, l, ps in ev], "x")["x"]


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
    cmd = [modal, "run", str(ROOT / "engine" / "modal_app.py") + "::transcribe_local", "--audio",
           str(song / meta["audio"] if meta.get("audio") else next(song.glob("audio.*"))),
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
        if (meta.get("chords") or meta.get("timed")) and (song / "stems").exists() and not a.full:
            an = rechord(an, song / "stems")
        res: dict = {}
        if meta.get("chords"):
            res.update(score_chords(meta["chords"], an))
        if meta.get("timed"):
            res.update(score_timed(meta["timed"], an))
        if meta.get("tab"):
            res.update(score_tab(meta["tab"], an))
        if meta.get("melody"):
            res.update(score_melody(meta["melody"], an))
        if meta.get("piano"):
            res.update(score_piano(meta["piano"], an))
            res["피아노 편곡"] = score_piano_solo(meta["piano"], an)
            if meta.get("melody_pages"):
                res["멜로디"] = score_piano_melody(meta["piano"], meta["melody_pages"], an)
        if meta.get("guitar"):          # 영상 TAB 에서 읽은 기타 음 (줄이 화면에 나온 시각마다): 원곡 충실 기타
            res.update(score_piano(meta["guitar"], an, (an.get("guitar") or {}).get("faithful") or [], "기타"))
        if "meters" in meta:
            res["박자표"] = score_meters(meta["meters"], an)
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
            print("  틀린 곳:", " ".join(res["_틀림"]))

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
