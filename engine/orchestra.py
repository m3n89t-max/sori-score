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
    if small and len(small) < len(out):
        big = max(out, key=lambda f: len(out[f]))
        for f in small:
            out[big] = sorted(out[big] + out.pop(f))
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
