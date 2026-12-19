"""박 추적이 중간에 미끄러진 곡 바로잡기 (드럼이 들리고 빠르기가 고른 곡).

박자 추적은 조용한 구간이나 싱코페이션에서 한 박을 놓치거나 반 박씩 밀려, 그 뒤 마디선이 모두 어긋난다
(영상 악보 '찻잔': 박 간격이 126·145번째에서 1.5배, 뒤 절반이 한 박 밀림. '파이프라인': 세 번). 밀린 곳 뒤에서는
'마디 첫 박' 확률도 어긋나 없는 3/4 구간까지 생긴다. 박 간격이 튄 곳이 있을 때만, 드럼·베이스 소리 시작을
고른 간격으로 새로 따라가고(compound 와 같은 방법) 마디 첫 박을 화음 바뀜 + 원래 마디선 다수결로 다시 정한다.

실측(정답 박에서 0.15박 안): 찻잔 92→99%. 고른 곡(바람·겨울의 찻집·애심)은 건드리지 않는다.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from compound import HOP, MIN_BEATS, SR, _flux, _load

TIGHT = 400
SLIP = 0.15            # 이웃 박들의 간격에서 이만큼(비율) 벗어나면 '튄 곳'
EVEN = 0.85            # 박 간격의 이 비율 이상이 가운데값의 8% 안이어야 (빠르기가 흔들리는 연주는 건드리지 않음)
WINDOW = 32            # 새 박이 이만큼(박)의 구간마다 옛 박보다 소리 시작에 덜 맞으면(WORSE 배 아래) 버린다
WORSE = 0.85
BACKBEAT = 0.4         # 3/4 로 잡힌 구간에서도 쿵짝 대비가 곡 전체의 이만큼 이어지면 4/4 그대로다


def _at(env: np.ndarray, t) -> np.ndarray:
    fr = np.clip((np.asarray(t) * SR / HOP).astype(int), 2, len(env) - 3)
    return np.max([env[fr + k] for k in (-2, -1, 0, 1, 2)], axis=0)


def _envelope(heard: dict) -> np.ndarray:
    envs = []
    for n, y in heard.items():
        for lo, hi in ((30, 150), (150, 8000)) if n == "drums" else ((30, 400),):
            e = _flux(y, lo, hi)
            envs.append(e / (e.std() + 1e-9))
    m = min(len(e) for e in envs)
    return sum(e[:m] for e in envs)


def slips(beats) -> np.ndarray:
    """박 간격이 이웃(앞뒤 8개의 가운데값)에서 튄 자리."""
    d = np.diff(np.asarray(beats, float))
    near = np.array([np.median(d[max(0, i - 8): i + 9]) for i in range(len(d))])
    return np.flatnonzero(np.abs(d / near - 1) > SLIP)


def retrack(env: np.ndarray, beats: np.ndarray) -> np.ndarray | None:
    """고른 간격으로 새로 따라간 박. 옛 박보다 못하면 None."""
    import librosa
    d = np.diff(beats)
    period = float(np.median(d))
    if np.mean(np.abs(d / period - 1) < 0.08) < EVEN:
        return None
    _, new = librosa.beat.beat_track(onset_envelope=env, sr=SR, hop_length=HOP, bpm=60.0 / period, tightness=TIGHT,
                                     trim=False, units="time")
    new = np.asarray(new, float)
    if len(new) < MIN_BEATS or len(slips(new)):
        return None
    edges = [beats[i] for i in range(0, len(beats) - WINDOW + 1, WINDOW)] + [beats[-1]]      # 끝 자투리는 앞 구간에
    for a, b in zip(edges[:-1], edges[1:]):         # 정말 빠르기가 바뀐 구간이 있으면 새 박이 거기서 진다
        x, y = beats[(beats >= a) & (beats < b)], new[(new >= a) & (new < b)]
        if not len(y) or _at(env, y).mean() < WORSE * _at(env, x).mean():
            return None
    return new


def _changes(stems: Path, beats: np.ndarray) -> np.ndarray:
    """박마다 화음이 바뀐 정도 (앞뒤 두 박의 12음 성분 차이)."""
    import librosa
    ys = [y for y in (_load(stems, n) for n in ("guitar", "piano", "other", "bass")) if y is not None]
    m = min(len(y) for y in ys)
    c = librosa.feature.chroma_cqt(y=sum(y[:m] for y in ys), sr=SR, hop_length=512)
    fr = np.clip((beats * SR / 512).astype(int), 0, c.shape[1] - 1)
    v = np.array([c[:, a: max(b, a + 1)].mean(axis=1) for a, b in zip(fr[:-1], fr[1:])])
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
    out = np.zeros(len(beats))
    for i in range(2, len(v) - 1):
        a, b = v[i - 2: i].sum(axis=0), v[i: i + 2].sum(axis=0)
        out[i] = 1 - a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9)
    return out


def first_beat(change: np.ndarray, new: np.ndarray, old, n: int) -> int:
    """새 박에서 마디 첫 박 자리 (0..n-1): 화음이 바뀌는 자리 + 옛 마디선이 많이 놓인 자리."""
    i = np.arange(len(new))
    score = np.array([change[i % n == k].mean() for k in range(n)]) / (change.mean() + 1e-12)
    starts = np.asarray(old.beats)[old.origin % n:: n]
    starts = starts[(starts >= new[0]) & (starts <= new[-1])]
    at = np.round(np.interp(starts, new, i)).astype(int) % n
    return int(np.argmax(score + np.bincount(at, minlength=n) / max(1, len(at))))


def _false_meters(heard: dict, grid) -> list:
    """드럼의 쿵짝이 그대로 이어지는데 3/4 로 잡힌 구간을 뺀 meters."""
    drums, b = heard["drums"], np.asarray(grid.beats)
    lo, hi = _flux(drums, 30, 120), _flux(drums, 1500, 8000)
    r = _at(hi, b) / (hi.mean() + 1e-9) - _at(lo, b) / (lo.mean() + 1e-9)
    sign = np.where((np.arange(len(b)) - grid.origin) % 2 == 1, 1.0, -1.0)
    whole = float(np.mean(r * sign))
    keep = []
    for s, k, bars in grid.meters:
        a = s + grid.origin
        part = float(np.mean((r * sign)[a: a + k * bars]))
        if whole <= 0 or part < BACKBEAT * whole:
            keep.append([s, k, bars])
    return keep


def fix(grid, heard: dict, stems: str | Path):
    """박이 미끄러진 곡이면 새 grid, 아니면 받은 그대로 (잘못 잡힌 3/4 구간만 뺄 수 있음)."""
    from score import Grid
    old = np.asarray(grid.beats, float)
    if "drums" not in heard or len(old) < MIN_BEATS or grid.num_beats != 4 or getattr(grid, "compound", False):
        return grid
    if len(slips(old)):
        new = retrack(_envelope(heard), old)
        if new is not None:
            return Grid(new, first_beat(_changes(Path(stems), new), new, grid, 4), 4, 0, [])
    if grid.meters:
        grid.meters = _false_meters(heard, grid)
    return grid
