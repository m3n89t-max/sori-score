"""사람이 칠 수 있게 다듬기: 피아노 두 손 나누기 보정, 관악기 숨 쉴 자리 (2026-12-19). 점검은 playable.py.

음은 빼지 않는다(채보 정확도 그대로). 한 손이 안 닿는 음은 다른 손으로 옮기고, 그래도 넓으면 굴려 치는 표시
(score.build_part 가 SPAN 넘는 피아노 화음에 아르페지오)를 붙인다.
"""
from __future__ import annotations

SPAN = 14               # 한 손이 한 번에 닿는 폭 (장9도)
FINGERS = 5
BREATH_MAX = 8.0        # 관악기: 이 초 넘게 쉼 없이 이어지면
BREATH_MIN = 3.0        # 시작하고 이만큼 지난 뒤의
BREATH_REST = 0.18      # 가장 긴 음 끝을 이만큼(초) 비운다


def _ok(ps) -> bool:
    return len(ps) <= FINGERS and (not ps or max(ps) - min(ps) <= SPAN)


def fit_hands(rh: list, lh: list, melody: list | None = None) -> tuple[list, list]:
    """(오른손, 왼손) 이벤트 → 한 손에 안 닿는 음을 다른 손으로 옮긴 것. melody 는 오른손이 함께 치는 선율(옮기지 않음)."""
    top = {t: list(ps) for t, _, ps in melody or []}
    R = {t: [l, set(ps)] for t, l, ps in rh}
    L = {t: [l, set(ps)] for t, l, ps in lh}
    for t in sorted(set(R) | set(L)):
        m = top.get(t, [])
        while t in R:                                       # 오른손의 낮은 음 → 왼손
            ps = R[t][1]
            if _ok([*ps, *m]) or len([*ps, *m]) < 2:
                break
            p = min(ps)
            held = L.get(t, [R[t][0], set()])
            if not _ok([*held[1], p]) or (m and p >= min(m)):
                break
            L[t] = [held[0], held[1] | {p}]
            ps.discard(p)
            if not ps:
                del R[t]
        while t in L:                                       # 왼손의 높은 음 → 오른손
            ps = L[t][1]
            if _ok(ps) or len(ps) < 2:
                break
            p = max(ps)
            held = R.get(t, [L[t][0], set()])
            if not _ok([*held[1], *m, p]):
                break
            R[t] = [held[0], held[1] | {p}]
            ps.discard(p)
    out = lambda D: [(t, l, sorted(ps)) for t, (l, ps) in sorted(D.items()) if ps]
    return out(R), out(L)


def breathe(events: list, sec_per_tick: float, grid: int = 240) -> list:
    """관악기 선율: 쉼 없이 BREATH_MAX 초 넘게 이어지는 곳의 가장 긴 음 끝을 조금 줄인다 (음 시작은 그대로)."""
    ev = [list(e) for e in sorted(events)]
    need = max(grid, int(-(-BREATH_REST / sec_per_tick // grid)) * grid)
    start = 0
    i = 0
    while i < len(ev):
        t, length, _ = ev[i]
        if i and t - (ev[i - 1][0] + ev[i - 1][1]) >= need / 2:
            start = i
        if (t + length - ev[start][0]) * sec_per_tick > BREATH_MAX:
            cand = [k for k in range(start, i + 1) if (ev[k][0] + ev[k][1] - ev[start][0]) * sec_per_tick >= BREATH_MIN
                    and ev[k][1] >= 2 * need]
            cand = cand or [k for k in range(start, i + 1) if ev[k][1] > need and k > start]
            if cand:
                k = max(cand, key=lambda q: (ev[q][1], q))
                nxt = ev[k + 1][0] if k + 1 < len(ev) else ev[k][0] + ev[k][1]
                ev[k][1] = max(grid, min(ev[k][1], nxt - ev[k][0] - need))
                start = k + 1
                i = max(i, k)
        i += 1
    return [tuple(e) for e in ev]
