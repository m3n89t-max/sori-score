"""기타 한 대로 치는 곡을 빠짐없이 듣기 (2026-12-26, 'Sevilla' — 사용자: "음을 최대한 채보했는지가 중요해", "못갖춘마디 곡이 아니야").

- 원음 그대로 듣기: 기타뿐인 곡을 악기 분리(Demucs)에 거치면 음 일부가 다른 스템으로 샌다. 참고 악보와 견준 재현율 69.5 → 78.4%,
  정답 곡 셋(O Holy Night·아드린느·Maria)은 ±0.6 안 (pipeline.run 이 기타 스템 자리에 원음을 둔다).
  높이를 바꿔 다섯 번 듣기·문턱 더 낮추기는 헛음이 더 많이 늘어 안 씀.
- 굴려 친 화음(`rolled`): 아래 줄부터 0.05~0.09초 간격으로 훑은 화음을 한 화음으로. 그냥 두면 첫 화음의 낮은 음이 마디선 앞
  16분으로 밀려 못갖춘마디처럼 적히고, 나머지는 16분 자리로 흩어졌다.
- 조율(`tuning`): 6번 줄을 레로 내린 곡의 낮은 레(D2)는 E2 아래라 통째로 버려졌고, 표준 조율로 못 잡는 화음의 음도 빠졌다.
- 마디선(`barlines`): 느려졌다 되돌아오는 연주는 박 추적이 한 박을 더 넣어 4/4·3/4 를 오가게 적힌다. 음표에서 박·마디 첫 박·빠르기를
  함께 찾아 3박·4박을 견준다. 지금 박자와 답이 다르고 차이가 뚜렷할 때만 바꾼다.
"""
from __future__ import annotations

import numpy as np

# ---------- 굴려 친 화음 -------------------------------------------------------------------------------------------
GAP, SPAN = 0.095, 0.32       # 초: 줄과 줄 사이, 처음부터 끝까지
RING = 0.12                   # 마지막 줄을 친 뒤에도 모두 이만큼은 함께 울려야 (빠른 음계가 아님)
STEP = 3                      # 반음: 이웃 줄은 이만큼은 떨어진다 (음계는 1~2)


def rolled(notes: list) -> tuple[list[list], list[float]]:
    """[[시작, 끝, 음], ...] → (굴려 친 화음을 첫 소리 자리로 모은 음, 그 화음의 시각)."""
    out = [list(n[:3]) for n in sorted(notes, key=lambda n: (n[0], n[2]))]
    heaps: list[list[list]] = []
    for n in out:
        if heaps and n[0] - heaps[-1][0][0] <= 0.03:
            heaps[-1].append(n)
        else:
            heaps.append([n])
    at, i = [], 0
    while i < len(heaps):
        j, first = i, heaps[i][0][0]
        while (j + 1 < len(heaps) and heaps[j + 1][0][0] - heaps[j][0][0] <= GAP and heaps[j + 1][0][0] - first <= SPAN
               and min(n[2] for n in heaps[j + 1]) >= max(n[2] for n in heaps[j]) + STEP):
            j += 1
        flat = [n for h in heaps[i:j + 1] for n in h]
        if j > i and 3 <= len(flat) <= 6 and (len(flat) >= 4 or j - i >= 2) and min(n[1] for n in flat) >= heaps[j][0][0] + RING:
            at.append(float(first))
            for n in flat:
                n[0] = first
            i = j
        i += 1
    return out, at


# ---------- 조율 ---------------------------------------------------------------------------------------------------
LOWEST = 38                   # D2: 6번 줄을 온음 내린 조율의 맨 아래 음
MIN_LOW = 6                   # E2 아래 음이 이만큼은 들려야 (한두 번은 헛들은 음)
CLEARER = 0.02                # 단순한 조율보다 못 잡는 화음의 몫이 이만큼은 줄어야


def tuning(notes: list) -> str:
    """들은 음을 한 손으로 잡을 수 있는 조율. E2 아래 음이 거의 없으면 표준."""
    from fingering import MODES, beat_candidates
    from fretted import GUITAR_TUNINGS
    if sum(LOWEST <= n[2] < 40 for n in notes) < MIN_LOW:
        return "standard"
    cfg = dict(MODES["faithful"], max_notes=6)
    heaps: dict[float, set] = {}
    first = -1.0
    for a, _, p in sorted(n[:3] for n in notes):
        first = a if a - first > 0.03 else first
        heaps.setdefault(first, set()).add(int(p))
    chords = [sorted(h, reverse=True) for h in heaps.values() if len(h) > 1]
    best, least = "drop_d", 9.0
    for name in ("drop_d", "drop_dg"):
        bad = sum(not beat_candidates(c, GUITAR_TUNINGS[name], cfg) for c in chords) / max(1, len(chords))
        if bad < least - CLEARER:
            best, least = name, bad
    return best


def restore(events: list, notes: list, grid, tuned: str) -> tuple[list, int]:
    """TAB(표준 조율, 16분 격자)을 거치며 빠진 음을 되살린다: 같은 자리의 화음과 그 조율로 함께 잡을 수 있는 음만."""
    from fingering import MODES, beat_candidates
    from fretted import GUITAR_TUNINGS
    from score import GRID
    cfg, strings = dict(MODES["faithful"], max_notes=6), GUITAR_TUNINGS[tuned]
    ev = {int(t): [int(length), list(ps)] for t, length, ps in events}
    where: dict[int, list[int]] = {}
    for t, (_, ps) in ev.items():
        for p in ps:
            where.setdefault(p, []).append(t)
    end = max((t + v[0] for t, v in ev.items()), default=0)
    added = 0
    for a, b, p in sorted(n[:3] for n in notes):
        t, p = grid.ticks(a), int(p)
        if t >= end or any(abs(x - t) < GRID for x in where.get(p, ())):
            continue
        if t in ev:
            if not beat_candidates(sorted({*ev[t][1], p}, reverse=True), strings, cfg):
                continue
            ev[t][1] = sorted({*ev[t][1], p})
        elif any(x // 480 == t // 480 and x % GRID for x in ev):      # 32분·셋잇단으로 나눈 칸은 건드리지 않는다
            continue
        else:
            ev[t] = [max(GRID, grid.ticks(b) - t), [p]]
        where.setdefault(p, []).append(t)
        added += 1
    return [(t, v[0], v[1]) for t, v in sorted(ev.items())], added


# ---------- 박과 마디선 --------------------------------------------------------------------------------------------
FPS = 50
# 음이 시작하는 박 안 자리와 그 무게 (16분, 셋잇단, 그 반)
PLACES = ((0, 1.0), (0.5, 0.55), (0.25, 0.2), (0.75, 0.25), (1 / 3, 0.1), (2 / 3, 0.1), (1 / 6, 0.03), (5 / 6, 0.03))
SPREAD = 0.028                # 초: 자리에서 벗어나는 정도
SHORT, LONG = 0.36, 1.3       # 초: 박 길이
USUAL = 0.55                  # 초: 흔한 박 길이 (배·절반을 가름)
PULL = 40.0                   # 빠르기가 바뀌는 값
STRETCH = (1.0, 1.12, 1.25, 1.4, 1.6)      # 한 박만 늘어짐 (프레이즈 끝에서 숨 고르기) — 빠르기는 그대로
STRETCH_COST = (3.0, 0.5)     # 마디 안에서 / 마디 끝 박에서
DOWN = 2.5                    # 마디 첫 박 증거의 무게
PER_BEAT, EMPTY, TEMPO = 2.0, 0.8, 0.8     # 박마다 드는 값, 음이 없는 박, 흔한 빠르기에서 벗어남
SURE = 0.12                   # 음 무리마다 이만큼 점수가 높아야 박자를 바꾼다 (추적한 박자가 곡 중간에 바뀌는 곡)
SURE_STEADY = 0.3             # 추적한 박자가 한결같은 곡은 이만큼
MIN_HEAPS = 250               # 이보다 짧은 곡은 근거가 모자람


def _heaps(notes: list) -> list[list]:
    out: list[list] = []
    for n in sorted(notes):
        if out and n[0] - out[-1][0][0] <= 0.045:
            out[-1].append(n)
        else:
            out.append([n])
    return out


def _downs(heaps: list, n: int) -> np.ndarray:
    """때마다 '마디 첫 박다움': 새로 나온 낮은 음(길수록) + 앞뒤 0.8초 화음 바뀜 + 함께 치는 음 수."""
    ts = np.array([h[0][0] for h in heaps])
    chroma = np.zeros((len(heaps), 12))
    for i, h in enumerate(heaps):
        for a, b, p in h:
            chroma[i, int(p) % 12] += min(1.0, b - a + 0.2)
    low = np.array([min(x[2] for x in h) for h in heaps])
    rows = []
    for i, h in enumerate(heaps):
        t, bass = ts[i], 0.0
        if low[i] < 55:
            before = [low[j] for j in range(max(0, i - 14), i) if t - ts[j] < 1.6]
            ring = min(1.5, max(x[1] - x[0] for x in h if x[2] == low[i]))
            bass = 0.5 + 0.6 * (low[i] <= min(before, default=99)) + 0.4 * ring / 1.5
        a, b = chroma[(ts >= t - 0.8) & (ts < t - 0.02)].sum(0), chroma[(ts >= t - 0.02) & (ts < t + 0.8)].sum(0)
        change = 1 - a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9) if a.any() else 0.5
        rows.append((bass, change, min(5, len(h))))
    v = np.array(rows, float)
    e = ((v - v.mean(0)) / (v.std(0) + 1e-9)).sum(1)
    out = np.zeros(n)
    for t, x in zip(ts, e):
        for k in range(-2, 3):
            i = int(round(t * FPS)) + k
            if 0 <= i < n:
                y = x * (1 - 0.15 * abs(k))
                out[i] = max(out[i], y) if out[i] else y
    return out


def track(notes: list, per: int) -> tuple[np.ndarray, int, float]:
    """per 박 마디로 읽었을 때 (박 시각, 첫 마디선의 박 번호, 음 무리마다 점수). 상태 = (마디 안 자리, 빠르기)."""
    heaps = _heaps(notes)
    n = int((max(x[0] for x in notes) + 2.5) * FPS)
    size = np.unique(np.round(np.exp(np.arange(np.log(SHORT), np.log(LONG), 0.045)) * FPS).astype(int))
    longest = int(size[-1] * STRETCH[-1]) + 2
    long = np.arange(1, longest + 1).astype(float)
    mu, w = (np.array(x) for x in zip(*PLACES))
    fit = np.zeros((n, longest + 1))                        # fit[시작, 길이]: 그 박 안의 음이 제자리에 있는 정도
    on = np.zeros(n, bool)
    for h in heaps:
        o, weight = h[0][0] * FPS, min(2.0, 0.6 + 0.35 * len(h))
        on[max(0, int(round(o)) - 2): int(round(o)) + 3] = True
        for a in range(max(0, int(o) - longest), min(n, int(o) + 2)):
            x = o - a
            ls = long[max(1, int(x) + 1) - 1:]
            off = ((x / ls)[:, None] - mu[None]) * ls[:, None] / FPS
            p = (w[None] * np.exp(-0.5 * (off / SPREAD) ** 2)).max(1)
            fit[a, max(1, int(x) + 1):] += np.where((x < ls - 1) & (x >= -1), weight * np.log((p + 0.06) / 1.06), 0)
    down = _downs(heaps, n) * DOWN
    ls = np.log(size)
    pen = PULL * np.abs(ls[:, None] - ls[None])
    prior = -TEMPO * np.abs(np.log(size / FPS / USUAL)) - PER_BEAT
    real = np.round(size[:, None] * np.array(STRETCH)[None]).astype(int)
    cost = np.log(np.array(STRETCH)) / np.log(1.25)
    k = np.arange(len(size))
    score = np.full((per, n + longest + 2, len(size)), -1e9)
    back = np.full((per, n + longest + 2, len(size), 2), -1, np.int16)
    first = int(heaps[0][0][0] * FPS)
    for t in range(max(0, first - 2), min(n, first + 3 * FPS)):          # 첫 마디선: 앞에 남는 음마다 값을 치른다
        score[0, t] = -1.5 * sum(h[0][0] * FPS < t - 2 for h in heaps)
    for t in range(max(0, first - 2), n):
        for m in range(per):
            v = score[m, t]
            if v.max() <= -5e8:
                continue
            q = v[None] - pen
            j = q.argmax(1)
            base = q[k, j] + prior - (0 if on[t] else EMPTY) + (down[t] if m == 0 else -0.6 * down[t] / (per - 1))
            nxt = (m + 1) % per
            for x in range(len(STRETCH)):
                b = base + fit[t][real[:, x]] - STRETCH_COST[m == per - 1] * cost[x]
                tt = t + real[:, x]
                up = b > score[nxt, tt, k]
                score[nxt, tt[up], k[up]] = b[up]
                back[nxt, tt[up], k[up], 0], back[nxt, tt[up], k[up], 1] = j[up], real[up, x]
    end = int(heaps[-1][0][0] * FPS)
    top, m, t = max((float(score[m, t].max()), m, t) for m in range(per) for t in range(end + 1, min(end + longest, n + longest)))
    i, out = int(score[m, t].argmax()), [(t / FPS, m)]
    while back[m, t, i, 0] >= 0:
        j, step = (int(x) for x in back[m, t, i])
        t, m, i = t - step, (m - 1) % per, j
        out.append((t / FPS, m))
    out.reverse()
    return np.array([a for a, _ in out]), next(i for i, (_, m) in enumerate(out) if m == 0), top / len(heaps)


def barlines(grid, notes: list):
    """notes: [[시작, 끝, 음], ...] (굴려 친 화음은 모은 뒤). 박자를 바꿀 근거가 모자라면 받은 grid 그대로."""
    from score import Grid
    if getattr(grid, "compound", False) or grid.num_beats not in (3, 4):
        return grid
    notes = [[float(a), float(b), int(p)] for a, b, p in (n[:3] for n in notes)]
    if len(_heaps(notes)) < MIN_HEAPS:
        return grid
    got = {m: track(notes, m) for m in (3, 4)}
    best = max(got, key=lambda m: got[m][2])
    sure = got[best][2] - got[7 - best][2]
    print(f"[solo] now {grid.num_beats}/4, 3: {got[3][2]:.2f} 4: {got[4][2]:.2f}")
    if sure < (SURE if grid.meters else SURE_STEADY) or best == grid.num_beats:
        return grid
    beats, origin, _ = got[best]
    out = Grid(beats, origin, best, 0, [])
    out.barlines = True                      # 마디선은 이미 정했다 (rhythm.repeat_meters 가 다시 나누지 않게)
    return out
