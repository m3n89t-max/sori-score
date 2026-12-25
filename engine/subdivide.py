"""16분보다 빠른 음을 들린 대로 적기: 8분 한 칸마다 16분 둘 · 셋잇단 16분 셋 · 32분 넷 가운데 음의 시각에 맞는 나눔을 고른다.

엔진의 격자는 16분(GRID 240)이라 32분·셋잇단 줄이 옆 16분 자리로 밀려 한 화음으로 뭉쳤다(피아노 '아름다운 나라', 2026-12-25).
모델이 들은 시각은 정확하다(127마디 줄: 8분 칸의 0.33·0.65·0.97). 16분으로는 음이 뭉개지는 칸에서만, 새 나눔이 뚜렷이 잘
맞을 때 바꾼다 — 꾸밈음·흔들린 음을 잘게 쪼개 적지 않게.
"""
from __future__ import annotations

import numpy as np

BEAT, CELL, GRID = 960, 480, 240      # 4분, 8분, 16분 (틱)
FINE = (3, 4)                    # 셋잇단 16분, 32분
SAME = 0.03                      # 이 안(초)에서 시작한 음은 한 번에 친 것
FAST = 0.05                      # 이보다 촘촘하면(초) 사람이 치는 줄이 아니다 (꾸밈음·굴려 치기)
FIT = 0.09                       # 새 나눔 자리에서 벗어난 정도(8분 칸의 몫, 제곱평균)가 이 안이어야
BETTER = 0.6                     # 16분으로 볼 때의 이 배 아래로 줄어야
EDGE = 0.12                      # 칸 끝의 이만큼은 다음 칸 첫 자리


def _heaps(starts) -> list[list[float]]:
    out: list[list[float]] = []
    for s in sorted(starts):
        if out and s - out[-1][0] <= SAME:
            out[-1].append(s)
        else:
            out.append([s])
    return out


def _fit(f: np.ndarray, d: int) -> tuple[float, np.ndarray] | None:
    """8분 칸을 d 로 나눈 자리에 놓았을 때 (어긋남, 자리). 두 번 친 것이 한 자리에 뭉치면 None."""
    slot = np.round(f * d).astype(int)
    if len(set(slot)) < len(slot) or slot.max(initial=0) >= d:
        return None
    return float(np.sqrt(np.mean((f - slot / d) ** 2))), slot


def positions(notes: list, place) -> dict[tuple[float, int], int]:
    """notes: [(시작 초, 음)]. {(시작 초, 음): 틱} — 16분보다 잘게 적을 음만. place: 초 → 틱(반올림 안 한 실수)."""
    first = {s: h[0] for h in _heaps({s for s, _ in notes}) for s in h}
    cells: dict[int, dict[tuple[float, int], tuple[float, float]]] = {}
    for s, p in notes:
        x = place(first[s]) / CELL
        c = int(np.floor(x + EDGE))
        cells.setdefault(c, {})[(s, p)] = (x - c, first[s])

    def part(hits: dict, least: int, coarse: bool) -> tuple[float, dict, bool] | None:
        """한 줄(한 손)을 한 나눔으로: (어긋남 제곱합, {음: 칸 안 틱}, 잘게 나눴나)."""
        at = sorted({v for v in hits.values()})
        f, sec = np.array([a for a, _ in at]), np.array([b for _, b in at])
        rough = float(np.sqrt(np.mean((f - np.round(f * 2) / 2) ** 2)))
        best = None
        if len(at) >= least and (len(at) < 2 or np.diff(sec).min() >= FAST):
            for d in FINE:
                r = _fit(f, d)
                if r and r[0] <= FIT and r[0] < BETTER * rough and (best is None or r[0] < best[0]):
                    best = (r[0], r[1], d)
        if best is None:
            r = _fit(f, 2) if coarse else None
            if r is None or r[0] > FIT:
                return None
            best = (r[0], r[1], 2)
        where = {a: int(k) * (CELL // best[2]) for a, k in zip(at, best[1])}
        return best[0] ** 2 * len(at), {n: where[v] for n, v in hits.items()}, best[2] > 2

    def judge(c: int, least: int) -> dict | None:
        hits = cells.get(c)
        if not hits or len({v for v in hits.values()}) < least:
            return None
        whole = part(hits, least, False)
        n = len({v for v in hits.values()})
        err = np.sqrt(whole[0] / n) if whole else np.inf
        best = whole[1] if whole else None
        ps = sorted({p for _, p in hits})
        for cut in ps[1:]:                    # 두 손이 다르게 나뉜 곳: 오른손 셋잇단 + 왼손 16분
            lo, hi = ({k: v for k, v in hits.items() if (k[1] >= cut) == up} for up in (False, True))
            a, b = part(lo, 3, True), part(hi, 3, True)
            if a and b and (a[2] or b[2]):
                e = np.sqrt((a[0] + b[0]) / (len(set(lo.values())) + len(set(hi.values()))))
                if e < (BETTER * err if whole else FIT) and (best is (whole and whole[1]) or e < both):
                    best, both = {**a[1], **b[1]}, e
        return best

    pick = {c: r for c in cells if (r := judge(c, 3))}       # 8분 안에 세 번 넘게 치면 16분으로는 못 적는다
    for c in list(pick):                                     # 그 줄이 시작하거나 끝나는 옆 칸 (두 번만 쳐도)
        for n in (c - 1, c + 1):
            if n not in pick and (r := judge(n, 2)):
                pick[n] = r
    return {k: c * CELL + t for c, r in pick.items() for k, t in r.items()}


def split_cells(events: list) -> set[int]:
    """잘게 나눠 적는 8분 칸 번호."""
    return {t // CELL for t, _, _ in events if t % GRID}


def restore(events: list, notes: list, grid, lo: int = 40, hi: int = 84) -> tuple[list, int]:
    """기타: TAB(16분 격자)을 거치며 옆 자리로 뭉친 32분·셋잇단 음을 들린 자리로 되돌린다. events: TAB 에서 읽은 [(틱, 길이, 음들)],
    notes: 모델이 들은 [(시작 초, 끝 초, 음)]. 돌려주는 값: (events, 옮긴 음 수)."""
    ns = [(float(n[0]), float(n[1]), int(n[2])) for n in notes if lo <= n[2] <= hi]
    fine = positions([(a, p) for a, _, p in ns], grid.place)
    if not fine:
        return events, 0
    cells: dict[int, list] = {}
    for n in ns:
        if (n[0], n[2]) in fine:
            cells.setdefault(fine[(n[0], n[2])] // CELL, []).append(n)
    for c, hits in cells.items():                  # 끝 화음을 천천히 훑어 친 것은 빠른 줄이 아니라 한 화음
        hits.sort()
        last = hits[-1][0]
        rising = all(x[2] < y[2] and y[0] > x[0] for x, y in zip(hits, hits[1:]))
        alone = not any(last < a and grid.place(a) < (c + 1) * CELL + BEAT or a < hits[0][0] and grid.place(a) >= (c - 1) * CELL for a, _, _ in ns)
        if len(hits) >= 3 and rising and alone and all(b > last for _, b, _ in hits):
            fine.update({(a, p): c * CELL for a, _, p in hits})
    stay = {(grid.ticks(a), p) for a, _, p in ns if (a, p) not in fine}
    gone = {(grid.ticks(a), p) for a, p in fine} - stay
    stop = max((t + length for t, length, _ in events), default=0)      # 끝 음의 울림은 TAB 이 끊은 데까지
    by: dict[int, list] = {}
    for t, length, ps in events:
        if keep := [p for p in ps if (t, p) not in gone]:
            by[t] = [length, keep]
    for a, b, p in ns:
        if (a, p) in fine:
            t = fine[(a, p)]
            length = max(GRID, min(grid.ticks(b), stop) - t // GRID * GRID)
            old = by.get(t)
            by[t] = [max(old[0], length), sorted({*old[1], p})] if old else [length, [p]]
    return [(t, v[0], v[1]) for t, v in sorted(by.items())], len(fine)


def settle(events: list) -> list:
    """한 손(보표)에서 한 8분 칸에 셋잇단과 16분·32분이 섞이면 적을 수 없다 → 많은 쪽으로."""
    cells: dict[int, list[int]] = {}
    for t, _, _ in events:
        cells.setdefault(t // CELL, []).append(t % CELL)
    turn = {}
    for c, at in cells.items():
        three, two = [p for p in at if p % 160 == 0 and p], [p for p in at if p % 160]
        if three and two:
            turn[c] = 160 if len(three) >= len(two) else 120 if any(p % GRID for p in two) else GRID
    if not turn:
        return events
    by: dict[int, list] = {}
    for t, length, ps in events:
        u = turn.get(t // CELL)
        q = int(round(t % CELL / u)) * u + t // CELL * CELL if u else t
        old = by.get(q)
        by[q] = [max(length, old[0]), sorted({*old[1], *ps})] if old else [length, list(ps)]
    return [(t, v[0], v[1]) for t, v in sorted(by.items())]


def zones(starts: list[int]):
    """틱 → 그 틱이 든 묶음 (시작, 끝) 또는 None. 묶음 = 잘게 나눈 8분 칸, 또는 한 박을 셋으로 나눈 8분 셋잇단(올린 악보: 0·320·640)."""
    by: dict[int, set[int]] = {}
    for t in starts:
        by.setdefault(t // BEAT, set()).add(t % BEAT)
    thirds = {b for b, at in by.items() if at & {320, 640} and at <= {0, 320, 640}}
    split = {t // CELL for t in starts if t % GRID and t // BEAT not in thirds}

    def zone(t: int) -> tuple[int, int] | None:
        if t // BEAT in thirds:
            return t // BEAT * BEAT, (t // BEAT + 1) * BEAT
        if t // CELL in split:
            return t // CELL * CELL, (t // CELL + 1) * CELL
        return None
    return zone


def spans(events: list, end: int) -> tuple[list[int], list[tuple[int, int]]]:
    """한 성부의 음 길이와, 묶음(zones)을 채울 쉼표 [(틱, 길이)]. 음이 묶음 한가운데서 끝나거나 쉼표가 그 묶음을 넘으면 적을 수
    없는 길이(셋잇단 하나 + 8분 …)가 되어 MuseScore 가 파일을 열지 못한다 → 음은 묶음 끝에서 끊고 쉼표는 묶음 안에서 채운다."""
    starts = [t for t, _, _ in events]
    zone = zones(starts)
    out, rests = [], []
    last = 0                                                        # 앞 음이 끝난 자리
    for i, (t, length, _) in enumerate(events):
        nxt = starts[i + 1] if i + 1 < len(events) else end
        stop = min(t + max(length, GRID), nxt) if nxt > t else t + max(length, GRID)
        z = zone(t)
        if z:
            if last <= z[0] < t:                                    # 묶음 앞쪽이 빔
                rests.append((z[0], t - z[0]))
            lim = min(nxt, z[1]) if nxt > t else z[1]
            stop = lim                                              # 다음 음이나 묶음 끝까지
            if z[1] - z[0] == BEAT:                                 # 8분 셋잇단은 적힌 길이대로, 남으면 쉼표
                stop = min(lim, t + max(1, round(length / 320)) * 320)
                if stop < lim:
                    rests.append((stop, lim - stop))
        elif (e := zone(stop)) and e[0] < stop and e[0] > t:
            stop = e[0]                                             # 묶음으로 넘어가는 음은 그 앞에서 끊는다
        elif stop % GRID:
            stop = max(t + GRID, stop // GRID * GRID)
        out.append(stop - t)
        last = stop
    return out, rests
