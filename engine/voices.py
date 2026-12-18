"""들리는 그대로 N 성부 (같은 악기 여러 대: 기타 4중주처럼).

받아 적은 음(여러 대가 함께 친 소리를 한 줄로 받아 적은 것)을 높이와 흐름으로 N 성부에 나눈다. 화음 선율·반주를
새로 짓지 않는다. 성부 고르기는 대위법의 성부 진행 규칙을 비용으로 쓴다:
  - 성부끼리 엇갈리지 않는다 (높은 음은 위 성부로, 순서 유지)
  - 앞 음에서 가까운 음으로 (같은 음 > 2도 > 3도 > 도약)
  - 성부마다 제 음역 가운데에 머문다
  - 두 성부가 같은 쪽으로 움직여 완전5도·8도가 이어지지 않게 (병행 5·8도)
`enrich`: 그 악기 소리는 울리는데(analysis activity) 한 성부만 코드 하나 내내 비어 있으면, 그 코드의 음으로 받친다
(공통음 유지 > 가까운 코드 음, 위 성부와 같은 음·병행 5·8도 피함, 맨 아래 성부는 근음). 음이 풍성해지되 들린 음은
그대로다.
"""
from __future__ import annotations

from itertools import combinations

Event = tuple[int, int, list[int]]

RANGE_W = 0.6        # 제 음역 가운데에서 한 옥타브 벗어날 때 비용
BUSY_W = 1.0         # 아직 울리는 성부의 음을 끊고 새 음을 줄 때
PARALLEL_W = 1.5     # 병행 5·8도
TOP_BONUS = 1.0      # 가장 높은 음은 맨 위 성부(멜로디)로
MAX_CHORD = 3        # 한 성부가 한 번에 잡는 음 (기타 한 대)


def _motion(a: int | None, b: int) -> float:
    if a is None:
        return 0.0
    d = abs(a - b)
    if d == 0:
        return 0.0
    if d <= 2:
        return 0.4
    if d <= 4:
        return 0.9
    if d <= 7:
        return 1.8
    return 1.8 + (d - 7) * 0.4


def _parallel(pairs: list[tuple[int, int | None, int]]) -> float:
    """pairs: (성부, 앞 음, 새 음). 같은 쪽으로 움직여 완전5도·8도(같은 음 포함)가 이어지면 비용."""
    cost = 0.0
    for (_, a0, a1), (_, b0, b1) in combinations(pairs, 2):
        if a0 is None or b0 is None or a0 == a1 or b0 == b1:
            continue
        if (a1 - a0) * (b1 - b0) > 0 and abs(a0 - b0) % 12 in (0, 7) and abs(a1 - b1) % 12 in (0, 7):
            cost += PARALLEL_W
    return cost


def centers_of(events: list[Event], n: int) -> list[float]:
    """성부마다 음역 가운데: 들린 음 높이 분포를 n 등분한 가운데 (0 = 맨 위)."""
    ps = sorted(p for _, _, q in events for p in q)
    if not ps:
        return [60.0] * n
    return [float(ps[min(len(ps) - 1, int(len(ps) * (n - 1 - v + 0.5) / n))]) for v in range(n)]


def split(events: list[Event], n: int, centers: list[float] | None = None) -> list[list[Event]]:
    """들린 음 → n 성부 [맨 위, ..., 맨 아래]. 각 성부는 한 줄(음이 많으면 가까운 성부가 화음으로 잡음)."""
    if n <= 1:
        return [list(events)]
    centers = centers or centers_of(events, n)
    out: list[list[Event]] = [[] for _ in range(n)]
    last: list[int | None] = [None] * n
    until = [0] * n

    def cost(v: int, p: int, t: int) -> float:
        c = _motion(last[v], p) + RANGE_W * abs(p - centers[v]) / 12
        if until[v] > t:
            c += BUSY_W
        return c

    for t, l, ps in sorted(events, key=lambda e: e[0]):
        ps = sorted(set(ps), reverse=True)            # 높은 음부터
        if not ps:
            continue
        k = len(ps)
        if k <= n:                                    # 음 k 개를 성부 k 개에 순서대로 (엇갈림 없음)
            best, pick = None, None
            for vs in combinations(range(n), k):
                c = sum(cost(v, p, t) for v, p in zip(vs, ps))
                c += _parallel([(v, last[v], p) for v, p in zip(vs, ps)])
                if vs[0] == 0:
                    c -= TOP_BONUS
                if best is None or c < best:
                    best, pick = c, vs
            groups = {v: [p] for v, p in zip(pick, ps)}
        else:                                         # 음이 성부보다 많다: 위·아래는 끝 음, 가운데는 묶음
            best, pick = None, None
            for cut in combinations(range(1, k), n - 1):   # ps 를 순서대로 n 묶음으로 자른다
                bounds = (0,) + cut + (k,)
                gs = [ps[bounds[i]:bounds[i + 1]] for i in range(n)]
                if any(len(g) > MAX_CHORD for g in gs):
                    continue
                c = sum(cost(v, g[0], t) for v, g in enumerate(gs))
                c += sum(len(g) - 1 for g in gs) * 0.3 + (len(gs[0]) - 1) * 1.0   # 멜로디 성부는 홑음이 좋다
                if best is None or c < best:
                    best, pick = c, gs
            if pick is None:                          # 너무 많다: 성부마다 MAX_CHORD 개까지 (가운데 음을 버림)
                pick = [ps[i * k // n:(i + 1) * k // n][:MAX_CHORD] for i in range(n)]
            groups = {v: g for v, g in enumerate(pick) if g}
        for v, g in groups.items():
            if out[v] and out[v][-1][0] + out[v][-1][1] > t:          # 앞 음을 이 자리에서 끊는다
                pt, pl, pp = out[v][-1]
                if t > pt:
                    out[v][-1] = (pt, t - pt, pp)
                else:
                    out[v].pop()
            out[v].append((t, l, sorted(g)))
            last[v] = g[0] if v == 0 else g[-1] if v == n - 1 else g[len(g) // 2]
            until[v] = t + l
    return out


def without(events: list[Event], line: list[Event], tol: int = 120) -> list[Event]:
    """events 에서 line(멜로디)이 가져간 음을 뺀다 (같은 음높이, 시작 ±tol)."""
    taken: dict[int, list[int]] = {}
    for t, _, ps in line:
        for p in ps:
            taken.setdefault(p, []).append(t)
    out = []
    for t, l, ps in events:
        rest = [p for p in ps if not any(abs(t - u) <= tol for u in taken.get(p, ()))]
        if rest:
            out.append((t, l, rest))
    return out


def as_heard(events: list[Event], line: list[Event] | None, n: int) -> list[list[Event]]:
    """n 성부: 멜로디(line, 없으면 맨 윗음 흐름) + 남은 들린 음을 n-1 성부로."""
    if not line or n <= 1:
        return split(events, n)
    return [list(line)] + split(without(events, line), n - 1)


def _sounding(ev: list[Event], s: int, e: int) -> bool:
    return any(t < e and t + l > s for t, l, _ in ev)


def _pitch_at(ev: list[Event], t: int, before: bool = True) -> int | None:
    """t 바로 앞(before) 또는 t 이후 처음 울리는 이 성부의 음 (화음이면 가운데)."""
    cand = [(et, ps) for et, el, ps in ev if (et < t if before else et >= t)]
    if not cand:
        return None
    et, ps = max(cand) if before else min(cand)
    return ps[len(ps) // 2]


GAP = 1920           # 성부가 이만큼(2박) 넘게 비고 소리는 울리면 코드 음으로 받친다


def _free(ev: list[Event], s: int, e: int) -> list[tuple[int, int]]:
    """[s, e) 안에서 이 성부가 울리지 않는 구간들."""
    busy = sorted((max(s, t), min(e, t + l)) for t, l, _ in ev if t < e and t + l > s)
    out, cur = [], s
    for a, b in busy:
        if a > cur:
            out.append((cur, a))
        cur = max(cur, b)
    if cur < e:
        out.append((cur, e))
    return out


def _span(ev: list[Event], s: int, e: int) -> tuple[int, int]:
    ps = [p for t, l, q in ev if t < e and t + l > s for p in q]
    return min(ps), max(ps)


def _support(voices, v: int, n: int, s: int, e: int, seg, centers, playing) -> int | None:
    """성부 v 의 [s, e) 받침 음: 코드 음 중 위·아래 성부 사이, 앞 음에서 가깝게(공통음 우선), 맨 아래는 근음,
    위 성부와 같은 음 이름·3음 겹침·병행 5·8도는 피한다."""
    above = next((u for u in range(v - 1, -1, -1) if u in playing), None)
    below = next((u for u in range(v + 1, n) if u in playing), None)
    hi_lim = _span(voices[above], s, e)[0] if above is not None else None   # 위 성부의 가장 낮은 음 아래
    lo_lim = _span(voices[below], s, e)[1] if below is not None else None   # 아래 성부의 가장 높은 음 위
    prev = _pitch_at(voices[v], s)
    third = (seg.root + (3 if seg.quality == "min" else 4)) % 12
    best, pick = None, None
    for p in range(int(centers[v]) - 9, int(centers[v]) + 10):
        if p % 12 not in seg.pcs:
            continue
        if (hi_lim is not None and p >= hi_lim) or (lo_lim is not None and p <= lo_lim):
            continue
        c = _motion(prev, p) + RANGE_W * abs(p - centers[v]) / 12
        if v == n - 1 and p % 12 != seg.root:
            c += 1.5
        if hi_lim is not None and p % 12 == hi_lim % 12:
            c += 0.8 + (1.0 if p % 12 == third else 0.0)
        if above is not None and prev is not None:
            a0 = _pitch_at(voices[above], s)
            c += _parallel([(above, a0, hi_lim if hi_lim is not None else a0), (v, prev, p)])
        if best is None or c < best:
            best, pick = c, p
    return pick


def enrich(voices: list[list[Event]], segs, active, centers: list[float] | None = None,
           bar_ticks=None) -> tuple[list[list[Event]], int]:
    """비어 있는 성부를 코드 음으로 받친다. active(s, e) -> 그 악기 소리가 울리는가. bar_ticks(t) -> 다음 마디 시작.
    돌려주는 값: (성부들, 더한 음 수)."""
    n = len(voices)
    if n < 2:
        return voices, 0
    centers = centers or centers_of([e for v in voices for e in v], n)
    voices = [list(v) for v in voices]
    added = 0
    for seg in segs:
        if seg.root < 0 or seg.length < GAP:
            continue
        ws, seg_end = seg.tick, seg.tick + seg.length
        while ws < seg_end:                             # 마디마다 따로 (받침 음이 마디를 넘지 않게)
            we = min(seg_end, bar_ticks(ws)) if bar_ticks is not None else seg_end
            if we <= ws:
                break
            for v in range(1, n):                       # 멜로디(0)는 지어내지 않는다
                for fs, fe in _free(voices[v], ws, we):
                    if fe - fs < GAP or not active(fs, fe):
                        continue
                    playing = [u for u in range(n) if u != v and _sounding(voices[u], fs, fe)]
                    if len(playing) < (1 if n >= 3 else 2):   # 다들 쉬는 곳은 일부러 쉰 것 (2중주는 받치지 않음)
                        continue
                    p = _support(voices, v, n, fs, fe, seg, centers, playing)
                    if p is not None:
                        voices[v].append((fs, fe - fs, [p]))
                        voices[v].sort(key=lambda x: x[0])
                        added += 1
            ws = we
    return voices, added


# ---------- 편곡기에서 쓰는 입구 ------------------------------------------------------------------------------
def wanted(an: dict, level: str, instruments: list[str]) -> bool:
    """들리는 그대로 나눌 곳: 원곡 충실 + 모든 파트가 기타 무리 + 곡에 기타가 있음 (악보에서 옮긴 곡은 제외)."""
    import rhythm as R
    return (level == "faithful" and instruments and all(i in ("guitar", "classical") for i in instruments)
            and an.get("origin") != "sheet" and R.parts_present(an).get("guitar", False))


def _active_fn(an: dict, part: str = "guitar"):
    act = (an.get("activity") or {}).get(part)
    o = an["grid"].get("origin", 0)

    def active(s: int, e: int) -> bool:
        if not act:
            return False
        i0, i1 = int(s // 960 + o), int(-(-e // 960) + o)
        seg = act[max(0, i0):max(0, min(len(act), i1))]
        return bool(seg) and sum(x >= 0.2 for x in seg) >= 0.6 * len(seg)
    return active


def heard_parts(an: dict, n: int, level: str, segs, lo: int, hi: int, measure=None, off: int = 0) -> tuple[list[list[Event]], dict]:
    """같은 기타 n 대: [맨 위(멜로디), ..., 맨 아래]. 노래가 있으면 맨 위는 노래 멜로디, 나머지는 들린 기타.
    음은 악기 음역(lo~hi)으로 옥타브만 옮기고, 한 번에 잡기 어려운 화음은 가운데 음부터 뺀다."""
    import ensemble
    import rhythm as R
    gtr = R.guitar_events(an, level, segs)
    line = R.melody_line(an, level)
    if R.parts_present(an)["vocals"]:
        vs = [list(line)] + split(gtr, n - 1)
    else:
        vs = as_heard(gtr, line, n)
    bar_end = None
    if measure is not None:
        def bar_end(t):
            return R.bar_start(measure, R.bar_number(measure, t + off) + 1) - off
    vs, added = enrich(vs, segs, _active_fn(an), bar_ticks=bar_end)
    out = []
    for i, v in enumerate(vs):
        ev = []
        for t, l, ps in v:
            q = sorted({ensemble.fold(p, lo, hi) for p in ps})
            q = ensemble.playable(q, level) if len(q) > 1 else q
            if q:
                ev.append((t, l, q))
        out.append(ev)
    return out, {"voices": [sum(len(e[2]) for e in v) for v in out], "added": added}
