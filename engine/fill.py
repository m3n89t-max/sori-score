"""빠진 곳 채우기 (3-13): 들린 음은 그대로 두고, 그 악기 소리가 분명히 울리는데 음표가 없는 박만 채운다.

1) 채보할 때(analysis.build) `measure` 가 파트마다 박별 소리 세기(`activity`, 그 악기 큰 소리 대비 비율)와
   원곡의 박별 음 성분(`beat_chroma`)을 analysis.json 에 남긴다.
2) `apply` 는 소리는 울리는데(activity ≥ ACTIVE) 음표가 안 걸친 박이 2박 넘게 이어진 곳(구멍)을 찾아
   (가) 곡 안에서 같은 흐름이 되풀이되는 마디(음 성분·코드가 닮은 곳)의 그 파트를 옮겨 오고
   (나) 그런 곳이 없으면 드럼만 주변 마디의 리듬을 이어 간다. 이전 분석의 반주·베이스 패턴 채우기는 호환용이다.
   멜로디는 지어내지 않는다 — 되풀이되는 곳에서만 가져온다.
   정말 쉬는 곳(소리가 안 울림)은 채우지 않는다. 채운 곳은 an["filled"] 에 남는다.
activity 가 없는 예전 analysis.json 은 건드리지 않는다.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

TPB = 960
ACTIVE = 0.2          # 그 악기의 큰 소리(95 백분위) 대비 이만큼(-14dB) 넘으면 '울린다'
MIN_RUN = 2           # 이만큼(박) 넘게 이어진 구멍만 채운다
MIN_COVER = 0.4       # 울리는 박 중 음표가 걸친 박이 이보다 적은 파트는 채보 자체가 듬성듬성 — 지어내지 않는다
SIM = {"melody": 0.9}  # 되풀이로 볼 음 성분 닮음(앞뒤 한 마디 포함 박마다 코사인 평균)
SIM_DEFAULT = 0.8
CHORD_MATCH = {"melody": 0.9}
CHORD_MATCH_DEFAULT = 0.75
CONTEXT = {"melody": 0.6}   # 멜로디는 구멍 앞뒤 마디의 멜로디도 이만큼 같아야 (1절·2절처럼 정말 되풀이)
NEAR_BARS = 4         # 이어 갈 마디를 찾는 거리
PARTS = ("melody", "bass", "drums", "piano", "guitar")


# ---------- 1) 채보할 때: 박별 소리 세기 · 음 성분 ------------------------------------------------------
def _per_beat(y: np.ndarray, sr: int, beats: np.ndarray, hop: int = 512) -> np.ndarray:
    import librosa
    rms = librosa.feature.rms(y=y, hop_length=hop)[0]
    fr = librosa.time_to_frames(beats, sr=sr, hop_length=hop)
    fr = np.clip(fr, 0, len(rms))
    out = np.zeros(len(beats))
    for i in range(len(beats)):
        a = fr[i]
        b = fr[i + 1] if i + 1 < len(beats) else min(len(rms), a + max(1, int(np.median(np.diff(fr))) if len(fr) > 1 else 1))
        out[i] = float(rms[a:max(b, a + 1)].mean()) if a < len(rms) else 0.0
    return out


def measure(an: dict, stems: str | Path, mix: str | Path | None = None, sr: int = 22050) -> None:
    """an["activity"][파트] = 박마다 그 악기 소리 세기(그 악기 95 백분위 대비, 0~2), an["beat_chroma"] = 박마다 12음 성분.
    박은 an["grid"]["beats"](템포 고친 뒤) — tick = (박 번호 - origin) * TPB."""
    import librosa
    stems = Path(stems)
    beats = np.asarray(an["grid"]["beats"], float)
    if len(beats) < 4:
        return
    src = {"guitar": "guitar", "bass": "bass", "drums": "drums", "piano": "piano"}
    srcs = set(an.get("sources") or ())
    src["melody"] = "vocals" if "vocals" in srcs else ("other" if an.get("lead") == "melody" else None)
    for part in {"guitar", "piano"} & set(an.get("heard") or ()):      # 여러 악기를 모은 반주는 other 스템에 가장 많다
        src[part] = "other"
    if an.get("lead") not in (None, "melody"):        # 합주곡(3-8): 멜로디·합주 모두 원음 전체에서
        src["melody"] = src["piano"] = None
    cache: dict[str, np.ndarray] = {}

    def load(name: str | None) -> np.ndarray | None:
        f = (next((stems / f"{name}{x}" for x in (".wav", ".mp3") if (stems / f"{name}{x}").exists()), None)
             if name else Path(mix) if mix else None)
        if f is None or not f.exists():
            return None
        key = str(f)
        if key not in cache:
            cache[key], _ = librosa.load(str(f), sr=sr, mono=True)
        return cache[key]

    act = {}
    for part in PARTS:
        ev = an["guitar"]["faithful"] if part == "guitar" else an.get(part) or []
        if len(ev) < 8:
            continue
        y = load(src.get(part))
        if y is None:
            continue
        e = _per_beat(y, sr, beats)
        ref = float(np.percentile(e[e > 1e-6], 95)) if (e > 1e-6).any() else 0.0
        if ref <= 0:
            continue
        act[part] = [round(float(min(2.0, x / ref)), 2) for x in e]
    an["activity"] = act
    y = load(None) if mix else next(iter(cache.values()), None)
    if y is not None:
        c = librosa.feature.chroma_stft(y=y, sr=sr, hop_length=2048)
        fr = np.clip(librosa.time_to_frames(beats, sr=sr, hop_length=2048), 0, c.shape[1] - 1)
        cb = np.stack([c[:, fr[i]:max(fr[i] + 1, fr[i + 1] if i + 1 < len(fr) else fr[i] + 1)].mean(axis=1)
                       for i in range(len(fr))])
        cb = cb / (np.linalg.norm(cb, axis=1, keepdims=True) + 1e-9)
        an["beat_chroma"] = [[round(float(v), 2) for v in row] for row in cb]


# ---------- 2) 채우기 -----------------------------------------------------------------------------------
def _chords(an: dict):
    import chords as ch
    segs = [ch.Segment(int(c[0]), int(c[1]), int(c[2]), c[3], c[4] if len(c) > 4 else "") for c in an.get("chords", [])]
    starts = [s.tick for s in segs]
    import bisect

    def at(t: int):
        i = bisect.bisect_right(starts, t) - 1
        if i < 0 or t >= segs[i].tick + segs[i].length:
            return None
        return segs[i] if segs[i].root >= 0 else None
    return at


def _covered(ev: list, n: int, origin: int, onset_only: bool) -> np.ndarray:
    cov = np.zeros(n, bool)
    for t, l, _ in ev:
        i = t // TPB + origin
        if 0 <= i < n:
            cov[i] = True
        if not onset_only:
            j = i + 1
            while j < n and (j - origin) * TPB + TPB // 2 < t + l:
                cov[j] = True
                j += 1
    return cov


def _runs(mask: np.ndarray, bar: int, origin: int) -> list[tuple[int, int]]:
    """mask 가 참인 박이 이어진 구간 [a, b), 마디 경계에서 끊는다."""
    out, i, n = [], 0, len(mask)
    while i < n:
        if not mask[i]:
            i += 1
            continue
        j = i + 1
        while j < n and mask[j] and (j - origin) % bar:
            j += 1
        out.append((i, j))
        i = j
    return out


def _shift(p: int, d: int) -> int:
    d %= 12
    return p + (d - 12 if d > 6 else d)


def _fit(p: int, seg) -> int:
    """코드 밖 음을 가장 가까운 코드 음으로."""
    pcs = seg.pcs if seg else set()
    if not pcs or p % 12 in pcs:
        return p
    return min((p + d for d in (-1, 1, -2, 2, -3, 3) if (p + d) % 12 in pcs), key=lambda q: abs(q - p), default=p)


def _fill_part(an: dict, part: str, ev: list, act: np.ndarray, chroma: np.ndarray | None, chord_at,
               bar: int, origin: int) -> tuple[list, list]:
    n = len(act)
    drums = part == "drums"
    cov = _covered(ev, n, origin, drums)
    loud = act >= ACTIVE
    if loud.sum() < 8 or (cov & loud).sum() < MIN_COVER * loud.sum():
        return [], []
    holes = [(a, b) for a, b in _runs(loud & ~cov, bar, origin) if b - a >= MIN_RUN]
    if not holes:
        return [], []
    onsets = sorted(ev, key=lambda e: e[0])
    sim_need = SIM.get(part, SIM_DEFAULT)
    chord_need = CHORD_MATCH.get(part, CHORD_MATCH_DEFAULT)
    added, runs = [], []

    def tick(i: int) -> int:
        return (i - origin) * TPB

    def notes_in(a: int, b: int) -> list:
        ta, tb = tick(a), tick(b)
        return [e for e in onsets if ta <= e[0] < tb]

    def name(s) -> str:
        return s.label() if s else ""

    def context(a: int, b: int, s: int) -> float | None:
        """구멍 앞뒤 한 마디에서 이 파트 음(시작 자리·음 이름)이 옮겨 올 곳과 얼마나 같은지 (F1). 음이 적으면 None."""
        want = [(t - tick(a - bar), p % 12) for t, _, ps in notes_in(a - bar, a) for p in ps[-1:]]
        want += [(t - tick(a - bar), p % 12) for t, _, ps in notes_in(b, b + bar) for p in ps[-1:]]
        got = [(t - tick(a - bar + s), p % 12) for t, _, ps in notes_in(a - bar + s, a + s) for p in ps[-1:]]
        got += [(t - tick(a - bar + s), p % 12) for t, _, ps in notes_in(b + s, b + bar + s) for p in ps[-1:]]
        if len(want) < 3 or len(got) < 3:
            return None
        used, hit = set(), 0
        for t, p in want:
            j = next((j for j, (u, q) in enumerate(got) if j not in used and q == p and abs(u - t) <= TPB // 8), None)
            if j is not None:
                used.add(j)
                hit += 1
        return 2 * hit / (len(want) + len(got))

    for a, b in holes:
        best = None
        for k in range(-(n // bar), n // bar + 1):
            s = k * bar
            if k == 0 or a + s < 0 or b + s > n:
                continue
            if cov[a + s:b + s].mean() < 0.8:
                continue
            if chroma is not None:
                w = [i for i in range(max(0, a - bar), min(n, b + bar)) if 0 <= i + s < n]
                sim = float(np.mean([chroma[i] @ chroma[i + s] for i in w])) if w else 0.0
            else:
                sim = 0.0
            cm = np.mean([name(chord_at(tick(i))) == name(chord_at(tick(i + s))) for i in range(a, b)])
            if sim >= sim_need and cm >= chord_need:
                ctx = context(a, b, s)
                if part in CONTEXT and (ctx is None or ctx < CONTEXT[part]):
                    continue
                score = (ctx or 0.0, sim, -abs(k))
                if best is None or score > best[0]:
                    best = (score, s)
        how, src = None, []
        if best:
            how, s = "repeat", best[1]
            src = [(t - s * TPB, min(l, tick(b) - (t - s * TPB)), list(ps)) for t, l, ps in notes_in(a + s, b + s)]
        elif drums or (part != "melody" and not an.get("preserve_heard_pitches")):
            for k in [-1, -2, -3, -4, 1, 2, 3, 4][: 2 * NEAR_BARS]:
                s = k * bar
                if a + s < 0 or b + s > n or cov[a + s:b + s].mean() < 0.8:
                    continue
                how = "pattern"
                for t, l, ps in notes_in(a + s, b + s):
                    tt = t - s * TPB
                    if not drums:
                        cs, cd = chord_at(t), chord_at(tt)
                        if cs is None or cd is None:
                            continue
                        ps = [_shift(p, cd.root - cs.root) for p in ps]
                        if part != "bass":
                            ps = [_fit(p, cd) for p in ps]
                        ps = sorted(set(ps))
                    src.append((tt, min(l, tick(b) - tt), ps))
                break
        src = [(t, l, ps) for t, l, ps in src if l > 0 and ps]
        if src:
            added += src
            runs.append([tick(a), b - a, how])
    return added, runs


def apply(an: dict) -> dict:
    """제자리에서 채운다. 돌려주는 값 = {파트: 채운 음 수}. 한 번만(an["filled"] 가 있으면 그대로)."""
    if "filled" in an or not an.get("activity") or an.get("origin") == "sheet":
        return {k: v.get("notes", 0) for k, v in (an.get("filled") or {}).items()}
    g = an["grid"]
    bar, origin = int(g["num_beats"]), int(g.get("origin", 0))
    chroma = np.asarray(an["beat_chroma"], float) if an.get("beat_chroma") else None
    chord_at = _chords(an)
    filled = {}
    for part, act in an["activity"].items():
        act = np.asarray(act, float)
        keys = [("guitar", lvl) for lvl in ("faithful", "easy")] if part == "guitar" else [(part, None)]
        for name, lvl in keys:
            ev = an[name][lvl] if lvl else an.get(name) or []
            add, runs = _fill_part(an, part, [(int(t), int(l), ps) for t, l, ps in ev], act, chroma, chord_at, bar, origin)
            if not add:
                continue
            merged = sorted([list(e) for e in ev] + [[int(t), int(l), [int(p) for p in ps]] for t, l, ps in add],
                            key=lambda e: e[0])
            if lvl:
                an[name][lvl] = merged
            else:
                an[name] = merged
            if lvl in (None, "faithful"):
                filled[part] = {"notes": len(add), "runs": runs}
    an["filled"] = filled
    return {k: v["notes"] for k, v in filled.items()}
