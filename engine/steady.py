"""박 추적이 중간에 미끄러진 곡 바로잡기 (드럼이 들리고 빠르기가 고른 곡).

박자 추적은 조용한 구간이나 싱코페이션에서 한 박을 놓치거나 반 박씩 밀려, 그 뒤 마디선이 모두 어긋난다
(영상 악보 '찻잔': 박 간격이 126·145번째에서 1.5배, 뒤 절반이 한 박 밀림. '파이프라인': 세 번). 밀린 곳 뒤에서는
'마디 첫 박' 확률도 어긋나 없는 3/4 구간까지 생긴다. 박 간격이 튄 곳이 있을 때만, 드럼·베이스 소리 시작을
고른 간격으로 새로 따라가고(compound 와 같은 방법) 마디 첫 박을 화음 바뀜 + 원래 마디선 다수결로 다시 정한다.

실측(정답 박에서 0.15박 안): 찻잔 92→99%. 고른 곡(바람·겨울의 찻집·애심)은 건드리지 않는다.

기계 박자로 만든 곡(반주기·댄스곡)은 빠르기가 처음부터 끝까지 하나다 — 한 간격·한 시작점으로 곡 전체가 맞으면
(metronome) 그것을 쓴다. 맞는 곡은 빠르기가 정수로 떨어진다(♩=133.999, 108.000, 69.999). '아모르 파티': 추적은
132.5 로 잡고 네 번 미끄러져 4/4 곡에 없는 3/4 구간이 넷 생겼다.
마디 첫 박(rebar): 사람은 화음과 베이스가 바뀌는 자리를 마디 첫 박으로 듣는다. 둘 다 다른 박을 또렷이 가리키면 그리로 옮긴다.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from compound import HOP, MIN_BEATS, SR, _flux, _load

TIGHT = 400
SLIP = 0.15            # 이웃 박들의 간격에서 이만큼(비율) 벗어나면 '튄 곳'
EVEN = 0.85            # 박 간격의 이 비율 이상이 가운데값의 8% 안이어야 (못 미치면 FAR 배 더 맞을 때만 — 빠르기가 흔들리는 연주)
WINDOW = 32            # 새 박이 이만큼(박)의 구간마다 옛 박보다 소리 시작에 덜 맞으면(WORSE 배 아래) 버린다
WORSE = 0.85
SPAN = 0.04            # 한 빠르기를 찾는 범위 (추적한 빠르기의 위아래 비율)
ON = 0.6               # 추적한 박의 이 비율 이상이 새 박 0.1박 안이어야 (반 박 어긋난 엇박 하이햇에 맞추지 않게)
FAR = 1.5              # 추적이 절반쯤 반 박 밀린 곡: ON 이 모자라도 소리 시작에 이만큼 배 더 맞으면 새 박
REBAR = 1.25           # 다른 박에서 화음(소리)·베이스가 바뀌는 정도가 지금 첫 박의 이만큼 배면 마디선을 옮긴다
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


def uneven(beats) -> bool:
    d = np.diff(np.asarray(beats, float))
    return bool(np.mean(np.abs(d / np.median(d) - 1) < 0.08) < EVEN)


def retrack(env: np.ndarray, beats: np.ndarray) -> np.ndarray | None:
    """고른 간격으로 새로 따라간 박. 옛 박보다 못하면 None."""
    import librosa
    d = np.diff(beats)
    period = float(np.median(d))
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
    if uneven(beats) and _at(env, new).mean() < FAR * _at(env, beats).mean():
        return None      # 박 간격이 들쭉날쭉한 곡은 새 박이 소리 시작에 훨씬 잘 맞을 때만 ('꿈꾸던 어른' 6.95 → 11.4)
    return new


def keep_ends(new: np.ndarray, old: np.ndarray, drums: np.ndarray) -> np.ndarray:
    """드럼이 없는 앞뒤는 추적한 박 그대로: 새 박은 드럼·베이스를 따라가므로 기타뿐인 전주에서 어긋나고 후주 앞에서 끊긴다
    ('꿈꾸던 어른' 전주의 음 자리 오차 9 → 30ms, 끝 20초 빠짐). 두 박이 가장 잘 겹치는 자리에서 잇는다."""
    period = float(np.median(np.diff(new)))
    n = int(period * SR)
    loud = np.sqrt(np.array([np.mean(drums[i: i + n] ** 2) for i in range(0, max(1, len(drums) - n), n)]))
    on = np.flatnonzero(loud > 0.2 * np.percentile(loud, 95))
    if not len(on):
        return new
    first, last = on[0] * period, (on[-1] + 1) * period

    def joint(t: float) -> tuple[int, int] | None:
        """t 가까이(8박)에서 가장 가까운 (옛 박, 새 박). 0.1박 안에 없으면 None."""
        i = np.flatnonzero(np.abs(new - t) <= 8 * period)
        if not len(i):
            return None
        gap = np.abs(old[:, None] - new[i][None])
        a, b = np.unravel_index(int(gap.argmin()), gap.shape)
        return (int(a), int(i[b])) if gap[a, b] < 0.1 * period else None

    out, tail = new, joint(min(last, new[-1]))
    if tail and not len(slips(old[tail[0]:])):
        out = np.concatenate([new[: tail[1]], old[tail[0]:]])
    elif old[-1] - new[-1] > period:             # 이을 자리가 없으면 같은 간격으로 곡 끝까지
        out = np.concatenate([new, np.arange(new[-1] + period, old[-1] + period / 2, period)])
    head = joint(first)
    if head and first > 8 * period and not len(slips(old[: head[0] + 1])):
        out = np.concatenate([old[: head[0]], out[head[1]:]])
    return out


def metronome(env: np.ndarray, beats: np.ndarray) -> np.ndarray | None:
    """곡 전체가 한 빠르기면 그 박 (간격·시작점 하나로 소리 시작에 가장 잘 맞는 것). 아니면 None."""
    fps, n = SR / HOP, len(env)
    e = np.convolve(env, [0.5, 1, 0.5], "same")
    p0 = float(np.median(np.diff(beats))) * fps
    best = (-1.0, p0, 0.0)
    for p in np.arange(p0 * (1 - SPAN), p0 * (1 + SPAN), 0.5 * p0 / n):       # 곡 끝에서 반 칸씩 다르게
        at = np.arange(int((n - 2) // p) - 1) * p
        ph = np.arange(0, p)
        v = e[np.round(at[None] + ph[:, None]).astype(int)].mean(axis=1)
        k = int(v.argmax())
        if v[k] > best[0]:
            best = (float(v[k]), float(p), float(ph[k]))
    new = np.arange(best[2], n - 1, best[1]) / fps
    if len(new) < MIN_BEATS:
        return None
    on = np.mean(np.abs(beats[:, None] - new[None]).min(axis=1) < 0.1 * best[1] / fps)
    if on < ON and _at(env, new).mean() < FAR * _at(env, beats).mean():
        return None
    floor = 0.2 * _at(env, beats).mean()
    for i in range(0, len(beats) - WINDOW, WINDOW):      # 어느 구간에서도 추적한 박보다 못하지 않아야
        a, b = beats[i] - 0.02, beats[i + WINDOW] - 0.02
        y, x = new[(new >= a) & (new < b)], _at(env, beats[i: i + WINDOW]).mean()
        if x > floor and (not len(y) or _at(env, y).mean() < WORSE * x):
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


def _bass_changes(bass: np.ndarray, beats: np.ndarray) -> np.ndarray:
    """박마다 베이스 음이 바로 앞 박과 달라진 정도."""
    import librosa
    c = librosa.feature.chroma_cqt(y=bass, sr=SR, hop_length=512, fmin=32.7, n_octaves=3)
    fr = np.clip((beats * SR / 512).astype(int), 0, c.shape[1] - 1)
    v = np.array([c[:, a: max(b, a + 1)].mean(axis=1) for a, b in zip(fr[:-1], fr[1:])])
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
    out = np.zeros(len(beats))
    out[1: len(v)] = 1 - (v[1:] * v[:-1]).sum(axis=1)
    return out


def rebar(change: np.ndarray, bass: np.ndarray, origin: int, n: int) -> int:
    """마디 첫 박이 몇 박 뒤로 가야 하는가 (0 = 그대로). 화음 바뀜과 베이스 바뀜이 같은 박을 또렷이 가리킬 때만."""
    i = np.arange(len(change)) - origin
    c, b = (np.array([x[i % n == k].mean() for k in range(n)]) for x in (change, bass))
    k = int(np.argmax(c))
    return k if k and k == int(np.argmax(b)) and c[k] > REBAR * c[0] and b[k] > REBAR * b[0] else 0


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


def backbeat(heard: dict, grid) -> list[list[float]] | None:
    """마디마다 [2·4박 스네어(1.5~8kHz), 1·3박 스네어, 1·3박 킥(30~120Hz), 2·4박 킥] 세기 (틱 0 의 마디부터).
    rhythm.has_backbeat 가 '지금 박이 곡의 박인가'를 곡 전체·구간마다 본다."""
    if "drums" not in heard or grid.num_beats != 4 or getattr(grid, "compound", False) or len(grid.beats) < MIN_BEATS:
        return None
    drums, b = heard["drums"], np.asarray(grid.beats, float)[int(grid.origin):]
    k, h = (_at(_flux(drums, *r), b) for r in ((30, 120), (1500, 8000)))
    return [[round(float(v), 2) for v in (h[i + 1] + h[i + 3], h[i] + h[i + 2], k[i] + k[i + 2], k[i + 1] + k[i + 3])]
            for i in range(0, len(b) - 3, 4)]


def fix(grid, heard: dict, stems: str | Path):
    """박이 미끄러진 곡이면 새 grid, 아니면 받은 그대로 (잘못 잡힌 3/4 구간만 뺄 수 있음)."""
    from score import Grid
    old = np.asarray(grid.beats, float)
    if "drums" not in heard or len(old) < MIN_BEATS or grid.num_beats != 4 or getattr(grid, "compound", False):
        return grid
    change = None
    if len(slips(old)):
        env = _envelope(heard)
        new = metronome(env, old)
        if new is None:
            new = retrack(env, old)
            if new is not None and uneven(old):
                new = keep_ends(new, old, heard["drums"])
        if new is not None:
            change = _changes(Path(stems), new)
            grid = Grid(new, first_beat(change, new, grid, 4), 4, 0, [])
    if grid.meters:
        grid.meters = _false_meters(heard, grid)
    if "bass" in heard and not grid.meters:
        # 새 박을 잡을 때 계산한 화음 변화는 마디선 판정에도 그대로 쓸 수 있다.
        if change is None:
            change = _changes(Path(stems), grid.beats)
        k = rebar(change, _bass_changes(heard["bass"], grid.beats), grid.origin, 4)
        if k:
            grid = Grid(grid.beats, grid.origin + k, 4, grid.tab_shift, [])
    return grid
