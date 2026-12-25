"""합주곡 총보를 들린 악기대로 나눠 적기 ('가을의 전설', 2026-12-23: 22마디까지 피아노 독주, 23마디부터 오케스트라인데
처음부터 끝까지 '멜로디(현악기) + 합주(피아노 큰보표)'로 적혔다).

다악기 모델은 음마다 악기 무리(GM 번호)를 알려 준다. analysis.json 의 melody·piano(편집·편곡이 쓰는 두 역할)는 그대로 두고
음마다의 악기 무리만 `heard_by` {무리: [[틱, 음], ...]} 로 남긴 뒤, 총보를 적을 때(사용자 수정 뒤) 보표로 나눈다.
모델은 무리까지만 안다: 현악기 안의 바이올린 1·2·비올라·첼로는 소리로 구별한 것이 아니라 음 높이로 나눈 것이다."""
from __future__ import annotations

import bisect

from multi import DRUM

TPB = 960
NEAR = 6.0        # 초: 앞뒤 이만큼 안에
ENOUGH = 5        # 같은 무리의 음이 이만큼은 있어야 그 악기가 연주 중 (한두 음은 잘못 들은 이름)
STAFF_NOTES = 12  # 곡 전체에 이만큼은 있어야 보표를 만든다
KO = {"piano": "피아노", "wood": "목관악기", "brass": "금관악기", "strings": "현악기"}


def family(program: int) -> str:
    if program < 8:
        return "piano"
    if 56 <= program < 64:
        return "brass"
    return "wood" if 64 <= program < 80 else "strings"


def heard_by(notes: list[list], grid) -> dict[str, list]:
    """notes: [시작 초, 끝 초, 음, program] → {무리: [[틱, 음], ...]}. 가끔 튀어나온 이름은 그때 가장 많이 들린 무리로."""
    ns = sorted((float(a), int(p), family(int(g))) for a, _, p, g in notes if g != DRUM)
    at = [n[0] for n in ns]
    out: dict[str, list] = {}
    for a, p, f in ns:
        near = [n[2] for n in ns[bisect.bisect_left(at, a - NEAR):bisect.bisect_right(at, a + NEAR)]]
        if near.count(f) < ENOUGH:
            f = max(set(near), key=near.count)
        out.setdefault(f, []).append([grid.ticks(a), p])
    small = [f for f in out if len(out[f]) < STAFF_NOTES]
    if "piano" in out and "piano" not in small and _plucked(ns):
        small.append("piano")
    if small and len(small) < len(out):
        big = max(out, key=lambda f: len(out[f]))
        for f in small:
            out[big] = sorted(out[big] + out.pop(f))
    return out


PLUCK_SHARE = 0.1   # 피아노로 들린 음이 곡의 이만큼도 안 되고
PLUCK_SPAN = 8.0    # 초: 이만큼 동안 피아노가 음의 대부분인 곳이 한 번도 없으면 현악기를 짧게 끊은 소리를 잘못 들은 것
PLUCK_MOST = 0.7


def _plucked(ns: list) -> bool:
    """현악 4중주의 스타카토를 모델이 피아노로 부른다 (캐롤 메들리: 1,634음 중 74음 → 총보에 없는 피아노 큰보표가 생겼다)."""
    if sum(f == "piano" for _, _, f in ns) >= PLUCK_SHARE * len(ns):
        return False
    at = [n[0] for n in ns]
    for a, _, f in ns:
        if f == "piano":
            here = [n[2] for n in ns[bisect.bisect_left(at, a):bisect.bisect_right(at, a + PLUCK_SPAN)]]
            if len(here) >= ENOUGH and here.count("piano") >= PLUCK_MOST * len(here):
                return False
    return True


QUARTET = (("바이올린 1", "Vn. 1"), ("바이올린 2", "Vn. 2"), ("비올라", "Va."), ("첼로", "Vc."))
QUARTET_LOW = (55, 55, 48, 36)       # 악기마다 가장 낮은 음
QUARTET_FULL = 0.8                   # 음이 울리는 시간의 이만큼은 네 음 이하여야 (울림이 겹쳐 적혀 캐롤 메들리도 0.89)
QUARTET_ONSET = 0.9                  # 함께 시작하는 음은 이만큼이 네 개 이하여야 (더 많으면 큰 현악 합주)
V_MOVE, V_PLACE, V_HOLD = 0.5, 0.12, 5.0   # 성부 나누기: 앞 음과의 거리, 제 음역에서 먼 정도, 끌던 음을 끊는 값
QUARTET_BOTH = 0.3                   # 셋 이상 함께 울리는 시간이 이만큼은 있어야


def quartet(an: dict, melody: list, rest: list) -> list[list] | None:
    """현악기만 있고 한 번에 네 음까지면 현악 4중주: [바이올린 1, 바이올린 2, 비올라, 첼로]. 아니면 None.
    같은 악기 무리라 누가 냈는지는 소리로 모른다 → 높이 순서와 가까이 이어지는 쪽으로 나눈 것."""
    if set(an.get("heard_by") or {}) != {"strings"}:
        return None
    ev = join(melody, rest)
    if len(ev) < 40:
        return None
    step, end = TPB // 4, max(t + l for t, l, _ in ev)
    n = [0] * (end // step + 2)
    for t, l, ps in melody + rest:
        for i in range(t // step, max(t // step + 1, (t + l) // step)):
            n[i] += len(ps)
    on = [x for x in n if x]
    if sum(x <= 4 for x in on) < QUARTET_FULL * len(on) or sum(x >= 3 for x in on) < QUARTET_BOTH * len(on):
        return None
    if sum(len(ps) <= 4 for _, _, ps in ev) < QUARTET_ONSET * len(ev):
        return None
    return _four(melody, rest)


def _four(melody: list, rest: list) -> list[list]:
    from itertools import combinations
    size: dict[tuple[int, int], int] = {}
    for t, l, ps in melody + rest:
        for p in ps:
            size[t, p] = max(size.get((t, p), 0), l)
    at: dict[int, list[int]] = {}
    for t, p in size:
        at.setdefault(t, []).append(p)
    last, until = [76, 69, 60, 48], [0, 0, 0, 0]
    out: list[list] = [[], [], [], []]
    for t in sorted(at):
        ps = sorted(at[t], reverse=True)
        spare = []                                           # 다섯 음 넘게: 안쪽 음부터 (옥타브로 겹친 것, 짧은 것 먼저) 가까운 악기의 두 음 짚기로. 버리면 베토벤 4중주 -1.1
        while len(ps) > 4:
            spare.append(min(ps[1:-1], key=lambda p: (not any(q != p and (q - p) % 12 == 0 for q in ps), size[t, p])))
            ps.remove(spare[-1])
        best, pick = None, None
        for vs in combinations(range(4), len(ps)):
            c = 0.0
            for v, p in zip(vs, ps):
                c += min(abs(p - last[v]), 14) * V_MOVE + 100 * (p < QUARTET_LOW[v]) + V_PLACE * abs(p - (76, 69, 60, 48)[v])
                c += V_HOLD * min(1.0, (until[v] - t) / TPB) if until[v] > t else 0.0      # 아직 끄는 음을 끊는 값
            for v in set(range(4)) - set(vs):                # 쉬지 않고 끄는 성부와 엇갈리지 않게
                if until[v] > t:
                    c += sum(3.0 for w, p in zip(vs, ps) if (w < v) != (p > last[v]) and p != last[v])
            if best is None or c < best:
                best, pick = c, vs
        for v, p in zip(pick, ps):
            if out[v] and out[v][-1][0] + out[v][-1][1] > t:
                a, _, q = out[v][-1]
                out[v][-1] = (a, t - a, q)
            out[v].append((t, size[t, p], [p]))
            last[v], until[v] = p, t + size[t, p]
        for x in spare:                                      # 두 음 짚기: 장6도 안에서 가장 가까운 악기, 한 악기에 두 음까지
            near = [(abs(x - p), v) for v, p in zip(pick, ps) if abs(x - p) <= 9 and x >= QUARTET_LOW[v] and len(out[v][-1][2]) == 1]
            if near:
                out[min(near)[1]][-1][2].append(x)
                out[min(near)[1]][-1][2].sort()
    for ev in out:                                           # 한 성부 안의 8분 이하 틈은 활을 바꾸는 사이 → 다음 음까지, 나머지 끝은 8분 자리로
        for i, (t, l, ps) in enumerate(ev):
            nxt = ev[i + 1][0] if i + 1 < len(ev) else t + l
            e = nxt if 0 < nxt - (t + l) <= TPB // 2 else min(nxt, max(t + TPB // 4, round((t + l) / (TPB // 2)) * (TPB // 2)))
            ev[i] = (t, max(e - t, TPB // 4) if e < nxt else nxt - t, ps)
    return out


def split(an: dict, melody: list, rest: list, off: int) -> dict[str, dict[str, list]] | None:
    """악보 좌표의 선율·합주 음 → {무리: {"melody": 음, "rest": 음}}. 악기를 모르는 곡(예전 채보)이나 한 무리뿐이면 None."""
    by = an.get("heard_by") or {}
    if len(by) < 2:
        return None
    where: dict[int, list] = {}
    every = []
    for f, ns in by.items():
        for t, p in ns:
            where.setdefault(p, []).append((t + off, f))
            every.append((t + off, f))
    every.sort()
    ticks = [e[0] for e in every]

    def who(t: int, p: int) -> set[str]:
        """같은 높이로 가장 가까이 들린 음의 악기 (정리하며 자리·옥타브가 조금 바뀐 음도; 같은 음을
        함께 연주한 악기가 여럿이면 모두), 없으면 그때 많이 들린 악기."""
        near = [(abs(x - t) + (0 if q == p else 240), f) for q in (p, p - 12, p + 12) for x, f in where.get(q, ()) if abs(x - t) <= TPB]
        if near:
            best = min(near)[0]
            return {f for d, f in near if d == best}
        i = bisect.bisect_left(ticks, t)
        around = [f for _, f in every[max(0, i - 5):i + 5]]
        return {max(set(around), key=around.count)}

    out: dict[str, dict[str, list]] = {f: {"melody": [], "rest": []} for f in by}
    for role, ev in (("melody", melody), ("rest", rest)):
        for t, l, ps in ev:
            groups: dict[str, list] = {}
            for p in ps:
                for f in who(t, p):
                    groups.setdefault(f, []).append(p)
            for f, qs in groups.items():
                out[f][role].append((t, l, sorted(qs)))
    return {f: v for f, v in out.items() if v["melody"] or v["rest"]}


def join(a: list, b: list) -> list:
    """두 줄을 한 보표 음 목록으로: 같은 때 시작하면 한 화음으로."""
    by: dict[int, tuple[int, set]] = {}
    for t, l, ps in list(a) + list(b):
        n, s = by.get(t, (0, set()))
        by[t] = (max(n, l), s | set(ps))
    return [(t, l, sorted(s)) for t, (l, s) in sorted(by.items())]
