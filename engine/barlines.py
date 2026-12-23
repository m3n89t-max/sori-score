"""합주곡의 마디선 다시 세우기 — 3박과 4박을 오가는 곡 ('가을의 전설', 2026-12-23).

박 추적은 곡 전체에 박자 하나를 고르고, rhythm.detect_meters 는 '원래 마디선 자리로 정확히 돌아오는' 짧은 구간만 찾는다.
그래서 3/4 → 4/4 → 3/4 로 길게 바뀌는 곡은 어느 한 곳에서 틀어진 뒤 마디선이 화음과 계속 어긋난다. 드럼이 없는 합주는
steady.py 도 못 고친다. 여기서는 사람이 듣는 대로 화음이 바뀌고 낮은 음이 새로 나오는 박을 마디 첫 박으로 보고, 곡 전체에서
가장 잘 맞는 마디 나눔을 찾는다.

- 길게 이어지는 변화는 박자표 바뀜 (grid.meters)
- 한 마디만 박 수가 다르면 대개 느려지는 악구 끝에서 추적이 박을 더 넣거나 놓친 것 → 길이가 맞으면 그 마디의 박을 다시 나눈다
- 두 박자가 모두 길게 나오고, 한 박자로 읽는 것보다 뚜렷이 나을 때만 고친다 (한 박자 곡은 건드리지 않음)
"""
from __future__ import annotations

import numpy as np

LENS = (3, 4)
SWITCH = 6.0        # 박자표가 바뀌는 값
ODD = 4.0           # 한 마디만 추적한 박 수가 다른 값
PER_BAR = 0.3       # 마디마다 드는 값 (짧은 마디로 잘게 나누는 쪽이 유리하지 않게)
SPAN = (0.85, 1.5)  # 어긋난 마디의 길이가 제 박자 마디의 이 배 안이면 빠르기만 흔들린 것 (느려지는 쪽을 넉넉히)
RUN_BARS = 4        # 이만큼 이어져야 그 박자가 '나온다'고 센다
SHARE = 0.2         # 두 박자가 저마다 곡의 이만큼은 있어야
GAIN = 25.0         # 한 박자로 읽은 점수보다 이만큼 높아야
WHOLE = 0.9         # 곡의 이만큼이 한 박자면 그 곡은 한 박자
SAME = 5.0          # 점수 차이가 이만큼도 안 나면 같은 것으로 본다
LOW = 55            # 이 아래는 베이스 음


def evidence(y: np.ndarray, sr: int, beats: np.ndarray, notes: list) -> np.ndarray:
    """박마다 '마디 첫 박다움': 앞뒤 0.5초 화음 바뀜 + 낮은 소리 어택 + 채보한 베이스 음이 새로 나옴(길수록, 음이 바뀌면 더)."""
    import librosa
    hop = 256
    f = sr / hop
    low = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop, fmax=400, n_mels=24)
    c = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop, fmin=librosa.note_to_hz("C2"), n_octaves=4)
    n = min(len(low), c.shape[1])
    cum = np.cumsum(np.c_[np.zeros(12), c[:, :n]], axis=1)
    w = int(0.5 * f)
    bass = np.array([[a, b, p] for a, b, p in notes if p < LOW] or [[-9, -9, 0]], float)
    change, hit, root = (np.zeros(len(beats)) for _ in range(3))
    for j, t in enumerate(beats):
        i = min(int(t * f), n - 2)
        for d in (-6, 0, 6):
            m = min(max(i + d, 1), n - 2)
            p, q = cum[:, m] - cum[:, max(0, m - w)], cum[:, min(n - 1, m + w)] - cum[:, m]
            change[j] = max(change[j], 1 - p @ q / (np.linalg.norm(p) * np.linalg.norm(q) + 1e-9))
        hit[j] = low[max(0, i - 9): i + 10].max()
        lo, hi = beats[max(j - 1, 0)], beats[min(j + 1, len(beats) - 1)]
        beat = (hi - lo) / 2 or 0.6
        here = bass[np.abs(bass[:, 0] - t) < 0.3 * beat]
        if len(here):
            b = here[np.argmin(here[:, 2])]
            prev = bass[(bass[:, 0] < t - 0.3 * beat) & (bass[:, 0] > t - 3.2 * beat)][:, 2]
            prev = prev.min() if len(prev) else 99
            root[j] = 1 + min((b[1] - b[0]) / beat, 2) / 2 + (b[2] < 50) + bool((b[2] - prev) % 12 and b[2] <= prev + 2)

    def z(v):
        return np.clip((v - v.mean()) / (v.std() + 1e-9), -1.5, 2.5)
    return z(change) + 0.6 * z(hit) + z(root)


def _period(beats: np.ndarray) -> np.ndarray:
    d = np.diff(beats)
    d = np.append(d, d[-1])
    return np.array([np.median(d[max(0, i - 12): i + 13]) for i in range(len(d))])


def split(e: np.ndarray, beats: np.ndarray, only: int | None = None) -> tuple[list[tuple[int, int, int]], float]:
    """[(시작 박, 추적한 박 수, 적을 박 수), ...] 와 점수. only: 한 박자로만."""
    n, per = len(e), _period(beats)
    modes = [only] if only else list(LENS)
    best = {(i, m): 0.0 for i in range(max(LENS)) for m in modes}
    back: dict = {}
    for i in range(n):
        for m in modes:                                    # 박자표 바뀜
            v = max((best.get((i, o), -1e9) - SWITCH, o) for o in modes)
            if v[1] != m and v[0] > best.get((i, m), -1e9):
                best[i, m], back[i, m] = v[0], ("switch", i, v[1])
        for m in modes:
            if (i, m) not in best:
                continue
            for k in (2, 3, 4, 5):
                write = m
                if k != m:
                    if i + k >= n:
                        continue
                    size = (beats[i + k] - beats[i]) / (m * per[i])
                    if not SPAN[0] <= size <= SPAN[1]:
                        if k not in LENS:
                            continue
                        write = k                          # 정말 한 박 짧은(긴) 마디
                v = best[i, m] + e[i] - PER_BAR - (ODD if k != m else 0)
                if v > best.get((i + k, m), -1e9):
                    best[i + k, m], back[i + k, m] = v, ("bar", i, m, k, write)
    end = max((key for key in best if key[0] >= n), key=best.get)
    top, out, at = best[end], [], end
    while at in back:
        b = back[at]
        if b[0] == "bar":
            out.append((b[1], b[3], b[4]))
        at = (b[1], b[2])
    return out[::-1], top


def _runs(bars: list) -> list[list[int]]:
    """[[적을 박 수, 마디 수], ...]"""
    out: list[list[int]] = []
    for _, _, w in bars:
        if out and out[-1][0] == w:
            out[-1][1] += 1
        else:
            out.append([w, 1])
    return out


def regrid(beats: np.ndarray, bars: list) -> tuple[np.ndarray, int, int, list[list[int]]]:
    """(새 박, 첫 마디선 박 번호, 주 박자, meters). 추적한 박 수와 적을 박 수가 다른 마디는 고르게 다시 나눈다."""
    first = bars[0][0]
    new = [float(b) for b in beats[:first]]
    total = {m: sum(w for _, _, w in bars if w == m) for m in LENS}
    main = max(total, key=total.get)
    meters: list[list[int]] = []
    pos = 0
    for i, k, w in bars:
        if i + k < len(beats) and k != w:
            new += [float(x) for x in np.linspace(beats[i], beats[i + k], w, endpoint=False)]
        else:
            new += [float(b) for b in beats[i: i + k]]
        if w != main:
            if meters and meters[-1][0] + meters[-1][1] * meters[-1][2] == pos:
                meters[-1][2] += 1
            else:
                meters.append([pos, w, 1])
        pos += w
    return np.array(new), first, main, meters


def fix(grid, audio: str, notes: list):
    """notes: [시작 초, 끝 초, 음, ...] 채보한 음표(드럼 빼고). 바꿀 근거가 모자라면 받은 grid 그대로."""
    import librosa
    from score import Grid
    beats = np.asarray(grid.beats, float)
    if len(beats) < 48 or getattr(grid, "compound", False) or grid.num_beats not in LENS or not notes:
        return grid
    y, sr = librosa.load(audio, sr=22050)
    e = evidence(y, sr, beats, [n[:3] for n in notes])
    bars, top = split(e, beats)
    one = max(split(e, beats, m)[1] for m in LENS)
    runs = _runs(bars)
    share = {m: sum(w * n for w, n in runs if w == m and n >= RUN_BARS) / len(beats) for m in LENS}
    print(f"[barlines] {grid.num_beats}/4 gain {top - one:.0f} share {share}")
    if top - one < GAIN or min(share.values()) < SHARE:
        k = grid.num_beats
        # 한 박자로 읽어도 똑같이 맞고 그 마디선이 지금 마디선이면, 중간에 넣은 박자표 바뀜은 가짜 (3/4 곡 속 2/4 구간)
        if grid.meters and (k == 3 and top - one < SAME or share[k] >= WHOLE):
            lines = [i for i, _, _ in split(e, beats, k)[0]]
            if np.mean([(i - grid.origin) % k == 0 for i in lines]) >= 0.7:
                grid.meters = []
        return grid
    new, origin, main, meters = regrid(beats, bars)
    out = Grid(new, origin, main, 0, meters)
    out.barlines = True
    return out
