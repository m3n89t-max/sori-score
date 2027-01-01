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
노래·밴드 곡(`heard_parts`, 2026-12-21 사용자 요청 "화성에 맞게 채워야"): 노래가 쉬는 전주·간주·후주는 1번 기타가 들린
기타 맨 윗소리를 맡고(`solo`), 맨 아래는 들린 베이스, 그래도 비는 곳은 그 자리 코드로 반주·근음을 쓴다(`fill_gaps`).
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


def split(events: list[Event], n: int, centers: list[float] | None = None, lens: dict | None = None) -> list[list[Event]]:
    """들린 음 → n 성부 [맨 위, ..., 맨 아래]. 각 성부는 한 줄(음이 많으면 가까운 성부가 화음으로 잡음).
    lens: {(틱, 음): 길이} — 두 손을 한 자리로 모은 피아노처럼 음마다 길이가 다를 때."""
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
            gl = max(lens.get((t, p), l) for p in g) if lens else l
            out[v].append((t, gl, sorted(g)))
            last[v] = g[0] if v == 0 else g[-1] if v == n - 1 else g[len(g) // 2]
            until[v] = t + gl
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
    """들리는 그대로 나눌 곳: 원곡 충실 + 모든 파트가 기타 무리 + 곡에 기타나 피아노(합주 포함)가 있음 (악보에서 옮긴 곡은 제외)."""
    import rhythm as R
    return (level == "faithful" and instruments and all(i in ("guitar", "classical") for i in instruments)
            and an.get("origin") != "sheet" and source_of(an) is not None)


def source_of(an: dict) -> str | None:
    """나눌 음이 있는 악기: 기타, 없으면 피아노. 전에는 기타가 없는 곡이면 코드로 단순한 반주를 새로 지어 '아름다운 나라'
    피아노 연주의 음이 4중주에서 46%만 남았다 (2026-12-27, 사용자 "음을 최대한 살려서")."""
    import rhythm as R
    have = R.parts_present(an)
    return "guitar" if have.get("guitar") else "piano" if have.get("piano") else None


def gather(events: list[Event]) -> tuple[list[Event], dict]:
    """두 손으로 나뉜 음을 시작 자리마다 한 화음으로. 돌려주는 값: (음, {(틱, 음): 길이})."""
    by: dict[int, set[int]] = {}
    lens: dict[tuple[int, int], int] = {}
    for t, l, ps in events:
        by.setdefault(t, set()).update(ps)
        for p in ps:
            lens[t, p] = max(l, lens.get((t, p), 0))
    return [(t, max(lens[t, p] for p in ps), sorted(ps)) for t, ps in sorted(by.items())], lens


SHIFT_W = 6.0        # 선율의 옥타브를 도중에 바꿀 때 (한 음이 음역을 벗어나 따로 접히는 비용 1.5 의 네 배)
PHRASE_REST = 480    # 이만큼 쉬고 나면 옥타브를 바꿔도 덜 어색하다


def phrase_shift(line: list[Event], lo: int, hi: int) -> list[int]:
    """선율 음마다 옮길 옥타브(반음). 음 하나씩 접으면 가락이 꺾이므로 되도록 구절 전체를 같은 옥타브로 옮긴다."""
    ks = (0, -12, 12, -24, 24)
    cost, back = [0.0] * len(ks), []
    end = was = None

    def turn_of(t, p, a, b) -> float:
        """옥타브를 a 에서 b 로 바꾸는 비용: 음계 한가운데가 가장 비싸고, 쉰 뒤·길게 머문 뒤·가락이 원래 뛰어 간격이 줄 때 싸다."""
        w = SHIFT_W * abs(b - a) / 12
        if was is None or a == b:
            return 0.0 if was is None else w
        if t - end >= PHRASE_REST:
            return 0.3 * w
        d, new = abs(p - was[1]), abs(p + b - was[1] - a)
        if t - was[0] >= 720:
            w *= 0.6
        return w * (0.4 if d >= 7 and new < d else 2.0 if d <= 5 else 1.0)

    for t, l, ps in line:
        now, frm = [], []
        for j, k in enumerate(ks):
            tc = [cost[i] + turn_of(t, ps[-1], ks[i], k) for i in range(len(ks))]
            i = min(range(len(ks)), key=tc.__getitem__)
            p = ps[-1] + k
            now.append(tc[i] + 0.02 * abs(k) / 12 + (0.0 if lo <= p <= hi else 1.5))
            frm.append(i)
        cost = now
        back.append(frm)
        end, was = t + l, (t, ps[-1])
    out, j = [], min(range(len(ks)), key=lambda i: cost[i])
    for frm in reversed(back):
        out.append(ks[j])
        j = frm[j]
    return out[::-1]


RUN_GAP = 360        # 이만큼(8분의 3/4) 안에 이어지는 음은 한 줄로 본다
RUN_FAST = 150       # 이보다 촘촘한(32분) 줄은 두 사람이 나눠 쳐도 된다
RUN_W = 3.0          # 이어지는 줄을 다른 성부로 넘길 때
FAST_W = 2.5
IDLE = 1920          # 이만큼 쉬면 어느 성부로 가도 앞 음과의 거리는 거의 따지지 않는다
STACK_W = 1.6        # 한 대가 두 음째부터 겹쳐 잡을 때 (쉬는 기타가 있으면 나눠 맡는 쪽이 낫다)
LOW_W = 2.0          # 가장 낮은 음은 맨 아래 성부로 (베이스가 비지 않게)
BASS_TOP = 57        # 이 음(A3) 아래일 때만
BEAM = 24


def _runs(events: list[Event]) -> dict[tuple[int, int], int]:
    """{(틱, 음): 바로 앞 시작 자리에서 이어져 온 음}. 서로 가장 가까운 짝만 (화음 진행은 소리마다 짝지어진다)."""
    out: dict[tuple[int, int], int] = {}
    for (t0, _, a), (t1, _, b) in zip(events, events[1:]):
        if not RUN_FAST < t1 - t0 <= RUN_GAP:
            continue
        for q in b:
            p = min(a, key=lambda x: abs(x - q))
            if abs(p - q) <= 12 and min(b, key=lambda x: abs(x - p)) == q:
                out[t1, q] = p
    return out


def _groups(ps: list[int], n: int) -> list[dict[int, list[int]]]:
    """높은 음부터 놓인 화음 ps 를 n 성부에 나누는 모든 방법 (같은 순간에는 성부가 엇갈리지 않게, 한 성부 MAX_CHORD 까지)."""
    k, out = len(ps), []
    for m in range(1, min(k, n) + 1):
        for cut in combinations(range(1, k), m - 1):
            bounds = (0,) + cut + (k,)
            gs = [ps[bounds[i]:bounds[i + 1]] for i in range(m)]
            if any(len(g) > MAX_CHORD or g[0] - g[-1] > 19 for g in gs):
                continue
            out += [dict(zip(vs, gs)) for vs in combinations(range(n), m)]
    return out


def split_lines(events: list[Event], n: int, lens: dict) -> list[list[Event]]:
    """피아노 음을 n 성부로 나누되 이어지는 줄(아르페지오·음계)은 한 성부가 끝까지 친다. `split` 은 순간마다 높이로만 골라
    16분음표 줄이 세 대에 한 음씩 흩어지고 사이마다 쉼표가 끼었다 ('아름다운 나라' 15·103·127마디, 2026-12-27)."""
    events = [(t, l, sorted(set(ps))) for t, l, ps in sorted(events, key=lambda e: e[0]) if ps]
    if n <= 1 or not events:
        return [list(events)] + [[] for _ in range(n - 1)]
    centers, runs = centers_of(events, n), _runs(events)
    # 상태: (비용, 성부마다 (마지막 시작, 끝, 음들), 앞 상태의 고른 묶음 사슬)
    beam = [(0.0, tuple((-IDLE, 0, ()) for _ in range(n)), None)]
    for t, l, ps in events:
        ps = ps[::-1]
        ways = _groups(ps, n)
        if not ways:                                  # 너무 많다: 성부마다 MAX_CHORD 개까지
            k = len(ps)
            ways = [{v: g for v in range(n) if (g := ps[v * k // n:(v + 1) * k // n][:MAX_CHORD])}]
        base = []
        for w in ways:                                # 앞 상태와 상관없는 비용
            c = 0.0
            for v, g in w.items():
                c += RANGE_W * abs(sum(g) / len(g) - centers[v]) / 12 + STACK_W * (len(g) - 1)
            if ps[-1] <= BASS_TOP and n - 1 not in w:
                c += LOW_W
            base.append(c)
        now = []
        for cost, st, chain in beam:
            for w, c in zip(ways, base):
                c += cost
                for v, g in w.items():
                    s, e, last = st[v]
                    if t - s <= RUN_FAST:             # 32분 줄은 한 대가 다 치기 벅차다: 옆 성부와 나눈다
                        c += FAST_W
                    if last:
                        i = 0 if v == 0 else -1 if v == n - 1 else None      # 맨 위는 윗음, 맨 아래는 아랫음끼리
                        near = abs(last[i] - g[i]) if i is not None else min(abs(a - b) for a in last for b in g)
                        c += _motion(0, near) * max(0.15, 1 - (t - s) / IDLE)
                        if e - t >= 240:              # 울리는 음을 끊는다 (길게 남은 음일수록 아깝다)
                            c += BUSY_W * min(2.0, (e - t) / 960)
                    for q in g:
                        p = runs.get((t, q))
                        if p is not None and p not in last:
                            c += RUN_W
                now.append((c, st, chain, w))
        now.sort(key=lambda x: x[0])
        beam, seen = [], set()
        for c, st, chain, w in now:
            ns = tuple((t, t + max(lens.get((t, q), l) for q in w[v]), tuple(w[v])) if v in w else st[v] for v in range(n))
            if ns in seen:
                continue
            seen.add(ns)
            beam.append((c, ns, (chain, w)))
            if len(beam) >= BEAM:
                break
    picks, chain = [], beam[0][2]
    while chain is not None:
        chain, w = chain
        picks.append(w)
    out: list[list[Event]] = [[] for _ in range(n)]
    for (t, l, _), w in zip(events, reversed(picks)):
        for v, g in w.items():
            if out[v] and out[v][-1][0] + out[v][-1][1] > t:
                pt, _, pp = out[v][-1]
                out[v][-1] = (pt, t - pt, pp)
            out[v].append((t, max(lens.get((t, q), l) for q in g), sorted(g)))
    return out


RING = 480           # 음 뒤의 이만큼(8분)까지의 쉼은 줄을 울려 둔다


def ring(ev: list[Event], segs) -> list[Event]:
    """다음 음까지 짧게 비는 자리는 음을 끌어 채운다 (기타는 줄이 울린다). 화음이 바뀌는 자리는 넘지 않는다."""
    from bisect import bisect_right
    edges = sorted(s.tick for s in segs)
    out = []
    for i, (t, l, ps) in enumerate(ev):
        if i + 1 < len(ev):
            gap = ev[i + 1][0] - t - l
            if 0 < gap <= RING:
                j = bisect_right(edges, t)
                end = min(ev[i + 1][0], edges[j] if j < len(edges) else ev[i + 1][0])
                l = max(l, end - t)
            elif gap > RING and l < RING:              # 길게 쉬기 전의 짧은 음: 8분 자리까지는 울린다
                end = (t // RING + 1) * RING
                l = max(l, (end if end - t >= 240 else end + RING) - t)
        out.append((t, l, ps))
    return out


DIP = 9              # 앞뒤 선율보다 이만큼(장6도) 넘게 아래로
DIP_LONG = 720       # 앞 선율 음이 이만큼은 이어진 뒤에
DIP_NOTES = 3


def without_dips(line: list[Event]) -> list[Event]:
    """선율이 길게 끄는 동안 아래에서 끼어든 반주 음(세 음까지)을 선율에서 뺀다. 앞 음은 다음 선율까지 이어진다."""
    out, i = [], 0
    while i < len(line):
        t, l, ps = line[i]
        j = i + 1
        while j < len(line) and j - i <= DIP_NOTES and line[j][2][-1] <= ps[-1] - DIP:
            j += 1
        if i + 1 < j < len(line) and j - i - 1 <= DIP_NOTES and line[i + 1][0] - t >= DIP_LONG \
                and line[j][0] - line[i + 1][0] <= 960 and line[j][2][-1] - max(e[2][-1] for e in line[i + 1:j]) >= DIP:
            out.append((t, line[j][0] - t, ps))
            i = j
        else:
            out.append(line[i])
            i += 1
    return out


HAND_UP = 57         # 이 위의 음(오른손)은 선율과 같은 옥타브로 옮긴다. 아래는 제자리(낮은 줄 아래면 올림)


def piano_parts(events: list[Event], line: list[Event], n: int, lo: int, hi: int) -> list[list[Event]]:
    """피아노(두 손) 음을 기타 n 대로: 1번 선율, 나머지는 이어지는 줄대로. 기타 음역 밖의 음은 옥타브를 옮긴다."""
    from bisect import bisect_right
    from ensemble import fold
    line = without_dips(line)
    rest, lens = gather(without(events, line))
    ks = phrase_shift(line, max(lo, 52), hi)
    top = [(t, l, [fold(ps[-1] + k, lo, hi)]) for (t, l, ps), k in zip(line, ks)]
    at = [t for t, _, _ in line]
    moved, ml = [], {}
    for t, l, ps in rest:
        i = bisect_right(at, t) - 1
        k = ks[max(i, 0)] if ks else 0
        ceil = top[i][2][0] if i >= 0 and top[i][0] + top[i][1] > t else hi
        qs = set()
        for p in ps:
            q = fold(p + (k if p >= HAND_UP else 0), lo, hi)
            if q > ceil and q - 12 >= lo:        # 선율 위로 올라간 안쪽 음은 한 옥타브 아래로
                q -= 12
            qs.add(q)
            ml[t, q] = max(ml.get((t, q), 0), lens[t, p])
        moved.append((t, max(ml[t, q] for q in qs), sorted(qs)))
    return [top] + split_lines(moved, n - 1, ml)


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


def _sounding_fn(an: dict):
    """곡에서 어느 악기든 울리는가 (다들 쉬는 곳은 채우지 않는다). 세기 기록이 없는 옛 곡은 늘 참."""
    fns = [_active_fn(an, k) for k in (an.get("activity") or {})]
    return (lambda s, e: any(f(s, e) for f in fns)) if fns else (lambda s, e: True)


SOLO_REST = 6 * 960       # 노래가 이만큼(1.5마디) 넘게 쉬는 곳은 1번이 들린 기타·피아노의 맨 윗소리를 맡는다
FILL_GAP = 1440           # 반주·베이스가 이만큼(1.5박) 넘게 비면 그 자리 코드로 채운다


def solo(an: dict, level: str, line: list[Event]) -> list[Event]:
    """노래가 쉬는 전주·간주·후주에서 1번이 칠 가락 (들린 기타, 없으면 피아노의 맨 윗소리). 노래 없는 곡은 []."""
    import rhythm as R
    if not line or not R.parts_present(an)["vocals"] or an.get("origin") == "sheet":
        return []
    top = R.melody_line({**an, "melody": [], "sources": [s for s in an.get("sources") or ("guitar", "piano")
                                                        if s not in ("vocals", "lead")]}, level)
    if not top:
        return []
    start, end = min(top[0][0], line[0][0]), max(t + l for t, l, _ in top)
    out = []
    for a, b in _free(line, start, end):
        if b - a >= SOLO_REST:
            out += [(t, min(l, b - t), ps[-1:]) for t, l, ps in top if a <= t < b]
    return out


def fill_gaps(ev: list[Event], written: list[Event], sounding, end: int) -> tuple[list[Event], int]:
    """ev 가 FILL_GAP 넘게 비고 곡은 울리는 자리에 written(코드로 쓴 반주·근음)을 넣는다. 들린 음은 그대로."""
    add = []
    for a, b in _free(ev, 0, end):
        if b - a < FILL_GAP:
            continue
        for t, l, ps in written:
            cut = min(l, b - t)
            if a <= t < b and cut >= 240 and sounding(t, t + cut):
                add.append((t, cut, list(ps)))
    return sorted(list(ev) + add, key=lambda e: e[0]), len(add)


def _above(ev: list[Event], bass: list[Event]) -> list[Event]:
    """화음에서 그때 울리는 베이스보다 낮거나 같은 음을 뺀다 (베이스가 맡은 음; 홑음은 그대로)."""
    bass = sorted(bass)
    out, i = [], 0
    for t, l, ps in sorted(ev, key=lambda e: e[0]):
        while i < len(bass) and bass[i][0] + bass[i][1] <= t:
            i += 1
        low = bass[i][2][0] if i < len(bass) and bass[i][0] <= t else -1
        out.append((t, l, [p for p in ps if p > low] or ps[-1:]))
    return out


def _root_notes(segs, bpb: int, lo: int = 40, hi: int = 55) -> list[Event]:
    import rhythm as R
    from ensemble import fold
    return [(t, l, [fold(ps[0], lo, hi)]) for t, l, ps in R.root_bass(segs, bpb)]


def _band(an: dict, n: int, level: str, segs, gtr: list[Event], line: list[Event],
          lens: dict | None = None) -> tuple[list[list[Event]], dict]:
    """노래가 있는 곡의 기타 n 대: 노래(쉬는 곳은 기타 가락) · 들린 기타 · 맨 아래 들린 베이스 + 코드로 채우기."""
    import accomp as AC
    import balance
    import rhythm as R
    import analysis as A
    from ensemble import fold
    lead = solo(an, level, line)
    top = sorted(list(line) + lead, key=lambda e: e[0])
    rest = without(gtr, lead)
    sounding, bpb = _sounding_fn(an), int(an["grid"]["num_beats"])
    end = max(t + l for t, l, _ in top + gtr)
    info = {"solo": len(lead)}
    low: list[list[Event]] = []
    if n >= 3 and R.parts_present(an)["bass"]:
        played = _active_fn(an, "bass")          # 베이스가 안 울리는 전주·후주에 새어 든 기타 소리는 뺀다
        has = bool((an.get("activity") or {}).get("bass"))
        low = [[(t, l, [fold(ps[0], 40, 64)]) for t, l, ps in R.bass_line(an, level, segs)
                if not has or played(t, t + min(l, 960))]]
        info["bass"] = "heard"
    mid = split(rest, n - 1 - len(low)) if lens is None else split_lines(rest, n - 1 - len(low), lens)   # lens: 피아노
    vs = [top] + mid + low
    preserve = A.preserves_heard_pitches(an, level)
    if n >= 3 and not preserve:                  # 이전 분석만 코드의 근음으로 빈 곳을 채운다
        vs[-1], info["bass_fill"] = fill_gaps(vs[-1], R.per_meter(an, segs, lambda s, k, _: _root_notes(s, k)), sounding, end)
    k = n - 2 if n >= 3 else 1                   # 반주를 맡은 성부 (3중주 2번, 4중주 3번, 2중주 2번)
    if not preserve:
        written = AC.write(segs, an, "guitar", level, lo=45 if n >= 3 else 40)
        vs[k], info["chord_fill"] = fill_gaps(vs[k], balance.keep_under(written, top, 40), sounding, end)
    if low:
        vs[k] = _above(vs[k], vs[-1])
    if lens is not None:
        vs = [vs[0]] + [ring(v, segs) for v in vs[1:]]
    info["added"] = 0
    if n >= 4 and not preserve:                  # 이전 분석만 가운데 화음 성부를 코드로 받친다
        vs, info["added"] = enrich(vs, segs, sounding)
        import chords as ch
        under = []                               # 사이에 낄 자리가 없어 못 받친 곳은 멜로디 아래 3~9반음의 코드 음
        for t, l, ps in top:
            seg = ch.at(segs, t)
            tones = [ps[0] - d for d in range(3, 10) if seg and seg.root >= 0 and (ps[0] - d) % 12 in seg.pcs]
            if tones:
                under.append((t, l, [tones[0]]))
        vs[1], more = fill_gaps(vs[1], under, sounding, end)
        info["added"] += more
    return vs, info


def heard_parts(an: dict, n: int, level: str, segs, lo: int, hi: int, measure=None, off: int = 0,
                line: list[Event] | None = None) -> tuple[list[list[Event]], dict]:
    """같은 기타 n 대: [맨 위(멜로디), ..., 맨 아래]. 노래가 있으면 맨 위는 노래 멜로디(line: 편곡기가 옥타브를 맞춘 것),
    나머지는 들린 기타·베이스. 음은 악기 음역(lo~hi)으로 옥타브만 옮기고, 잡기 어려운 화음은 가운데 음부터 뺀다."""
    import ensemble
    import rhythm as R
    import analysis as A
    src = source_of(an) or "guitar"
    gtr, lens = (R.guitar_events(an, level, segs), None) if src == "guitar" else gather(R.piano_events(an, level))
    line = R.melody_line(an, level) if line is None else line
    info: dict = {}
    if R.parts_present(an)["vocals"] and n >= 2 and line and gtr:
        vs, info = _band(an, n, level, segs, gtr, line, lens)
    else:
        vs = as_heard(gtr, line, n) if src == "guitar" else piano_parts(R.piano_events(an, level), line, n, lo, hi)
        bar_end = None
        if measure is not None:
            def bar_end(t):
                return R.bar_start(measure, R.bar_number(measure, t + off) + 1) - off
        if src == "piano":
            vs = [ring(v, segs) for v in vs]
        info["added"] = 0
        if not A.preserves_heard_pitches(an, level):
            vs, info["added"] = enrich(vs, segs, _active_fn(an, src), bar_ticks=bar_end)
    out = []
    for i, v in enumerate(vs):
        ev = []
        for t, l, ps in v:
            q = sorted({ensemble.fold(p, lo, hi) for p in ps})
            q = ensemble.playable(q, level) if len(q) > 1 else q
            if q:
                ev.append((t, l, q))
        out.append(ev)
    return out, {"voices": [sum(len(e[2]) for e in v) for v in out], "from": src, **info}
