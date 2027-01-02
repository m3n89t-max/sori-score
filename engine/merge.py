"""악보 + 소리 합치기 (3-11): 영상 속 악보(3-9)의 멜로디·반주에 소리 채보의 베이스·드럼·빠르기·코드를 더한다.

영상 악보는 음 높이·박이 정확하지만 대개 멜로디와 피아노(또는 기타) 반주뿐이고 빠르기도 모른다.
같은 영상의 소리를 채보하면 베이스·드럼·실제 빠르기·코드가 나오지만 멜로디는 덜 정확하다.

  align      두 결과의 박을 맞춘다: 박마다 12음 성분(음 길이 가중)을 만들어, 악보 박 = 소리 박 × scale + offset 중
             성분이 가장 잘 겹치는 것 (scale 1·2·½ — 악보 4분음표가 소리 박 둘일 수 있다)
  merge      악보 analysis 를 바탕으로 소리 쪽 베이스·드럼(악보에 없을 때), 빠르기, 코드(악보에 코드 이름이 없을 때)를 옮겨 온다

둘 다 박 단위(TPB 틱)라 곡 중간에 빨라지거나 느려져도 박 번호만 맞추면 된다.
"""
from __future__ import annotations

import numpy as np

TPB = 960


def _pitched(an: dict) -> list:
    ev = list(an.get("melody", [])) + list(an.get("bass", [])) + list(an.get("piano", []))
    ev += list((an.get("guitar") or {}).get("faithful", []))
    return ev


def beat_chroma(events, n_beats: int, scale: float = 1.0) -> np.ndarray:
    """(n_beats, 12): 박마다 울린 음 이름의 길이 합 (scale: 틱을 이 배수로 늘려 다른 쪽 박에 맞춤), 행 정규화."""
    out = np.zeros((n_beats, 12))
    for t, l, ps in events:
        t0, t1 = t * scale / TPB, (t + l) * scale / TPB
        for b in range(max(0, int(t0)), min(n_beats, int(np.ceil(t1)))):
            w = min(t1, b + 1) - max(t0, b)
            if w > 0:
                for p in ps:
                    out[b, p % 12] += w
    norm = np.linalg.norm(out, axis=1, keepdims=True)
    return np.where(norm > 0, out / np.maximum(norm, 1e-9), 0.0)


def _n_beats(events) -> int:
    return int(max((t + l for t, l, _ in events), default=0) // TPB) + 1


PRIOR_WIN = 6             # 화면 시각으로 짐작한 자리에서 이 박 수 안만 찾는다


def _prior(sheet: dict, sound: dict, scale: float) -> float | None:
    """영상 악보 줄이 화면에 나온 시각(sheet.times)으로 짐작한 offset(박). 같은 코드 진행이 되풀이되는 곡은 박 성분만으로
    몇 마디 어긋났는지 모른다('뉴에이지 피아노' 차이 0.009) — 화면과 연주는 함께 가므로 줄의 가운데 시각에 소리 쪽 몇째
    박이 울리는지로 정한다 (줄마다 값의 중앙값)."""
    times = (sheet.get("sheet") or {}).get("times") or []
    beats = np.asarray(sound["grid"]["beats"], float)
    if len(times) < 3 or len(beats) < 8:
        return None
    period = float(np.median(np.diff(beats)))
    idx = np.arange(len(beats))
    ds = []
    for t0, t1, s0, s1 in times:
        tm = (s0 + s1) / 2
        k = float(np.interp(tm, beats, idx)) if beats[0] <= tm <= beats[-1] else (tm - beats[0]) / period
        sound_beat = k - sound["grid"].get("origin", 0)
        ds.append(sound_beat - scale * (t0 + t1) / 2 / TPB)
    return float(np.median(ds))


def _scales(sheet: dict, sound: dict) -> tuple:
    """찾아볼 배율. 영상 악보는 마디 길이를 화면에서 재어 빠르기를 알므로(sheet.times) 소리 빠르기와의 비에 가장 가까운
    하나만 — 되풀이 진행이 많은 곡은 다른 배율 자리가 우연히 더 닮아 보인다('미운사랑' 소리 140 / 악보 76 → 2배)."""
    if not (sheet.get("sheet") or {}).get("times"):
        return (1.0, 2.0, 0.5)
    r = float(sound["grid"].get("tempo") or 0) / max(1.0, float(sheet["grid"].get("tempo") or 0))
    if r <= 0:
        return (1.0, 2.0, 0.5)
    return (min((1.0, 2.0, 0.5), key=lambda k: abs(np.log(r / k))),)


def align(sheet: dict, sound: dict, scales: tuple | None = None) -> dict:
    """악보 틱 t → 소리 틱 t * scale + offset. {"scale", "offset"(틱), "score"(0~1), "overlap"(악보 박 비율)}."""
    se, ae = _pitched(sheet), _pitched(sound)
    if not se or not ae:
        return {"scale": 1.0, "offset": 0, "score": 0.0, "overlap": 0.0, "margin": 0.0}
    na = _n_beats(ae)
    A = beat_chroma(ae, na)
    a_on = np.linalg.norm(A, axis=1) > 0
    cands = []
    for scale in scales or _scales(sheet, sound):
        ns = int(_n_beats(se) * scale) + 1
        S = beat_chroma(se, ns, scale)
        s_on = np.linalg.norm(S, axis=1) > 0
        n_on = max(1, int(s_on.sum()))
        d0 = _prior(sheet, sound, scale)
        for d in range(-ns + 4, na - 4):                 # 소리 박 = 악보 박 + d
            if d0 is not None and abs(d - d0) > PRIOR_WIN:
                continue
            lo, hi = max(0, -d), min(ns, na - d)
            if hi - lo < 8:
                continue
            both = s_on[lo:hi] & a_on[lo + d:hi + d]
            if both.sum() < 0.5 * n_on:                  # 악보의 절반 넘게 겹쳐야
                continue
            sim = float((S[lo:hi][both] * A[lo + d:hi + d][both]).sum(axis=1).mean())
            cands.append((sim, scale, d, float(both.sum() / n_on)))
    if not cands:
        return {"scale": 1.0, "offset": 0, "score": 0.0, "overlap": 0.0, "margin": 0.0}
    sim, scale, d, ov = max(cands)
    # 차이: 같은 배율에서 2박 넘게 떨어진 다음 후보, 다른 배율의 가장 좋은 후보와 견줌
    rest = [c[0] for c in cands if c[1] != scale or abs(c[2] - d) > 2]
    margin = sim - max(rest, default=0.0)
    return {"scale": scale, "offset": d * TPB, "score": round(sim, 3), "overlap": round(ov, 3), "margin": round(margin, 3)}


def _move(events, scale: float, offset, end: int):
    """소리 틱 → 악보 틱. offset: 틱 하나(곡 전체, t_s = (t_a - offset) / scale) 또는 소리 틱 → 악보 틱 함수(warp).
    악보 범위 밖은 버린다."""
    to = offset if callable(offset) else (lambda t: (t - offset) / scale)
    out = []
    for t, l, ps in events:
        ts = int(round(float(to(t)) / 120)) * 120
        if 0 <= ts < end:
            te = int(round(float(to(t + l)) / 120)) * 120
            out.append([ts, max(120, min(te, end) - ts), list(ps)])
    return sorted(out, key=lambda e: (e[0], e[2]))


WARP_WIN = 4.0            # 악보 줄이 화면에 나온 시각 ±이 초 안의 소리 박하고만 짝짓는다
WARP_BAND = 8             # 화면 시각이 없으면: 곡 전체 자리 ±이 박
WARP_SKIP = 0.5           # 소리가 시작되기 전 악보 박 하나를 건너뛰는 값 (잘 맞는 박은 0.1~0.3)
WARP_STEP = 0.25          # 박을 건너뛰거나 두 번 쓰는 값 (빠르기가 바뀐 곳에서만)


def strips_ok(strips: list) -> bool:
    """영상 악보 줄 대부분이 소리와 닮았는지: 몇 줄(잘못 읽은 줄, 소리에 묻힌 독주)만 낮아 평균이 처지는 곡('Canon Rock'
    20줄 중 13줄 0.6 이상, 평균 0.50)도 합친다. 줄마다 화면 시각 ±WARP_WIN 안에서만 짝지으므로 크게 어긋나지 않는다."""
    return len(strips) >= 4 and sum(v >= STRIP_SIM for v in strips) >= STRIP_SHARE * len(strips)


def warp(sheet: dict, sound: dict, scale: float, offset: int):
    """악보 박과 소리 박을 하나씩 짝짓는다(DTW, 박마다 12음 성분). 자유로운 빠르기(루바토)로 소리 박이 구간마다 밀리고
    ('뉴에이지 피아노' 줄마다 +8·-3·-6박), 같은 코드 진행이 되풀이되어 곡 전체 한 자리로는 못 맞춘다.
    영상 악보는 줄이 화면에 나온 시각 근처에서만 짝지어 되풀이 구간과 헷갈리지 않는다.
    돌려주는 것: (소리 틱 → 악보 틱 함수, 짝지은 박의 닮음 평균)."""
    se, ae = _pitched(sheet), _pitched(sound)
    na = _n_beats(ae)
    A = beat_chroma(ae, na)
    ns = int(_n_beats(se) * scale) + 1
    S = beat_chroma(se, ns, scale)
    times = (sheet.get("sheet") or {}).get("times") or []
    gb = np.asarray(sound["grid"]["beats"], float)
    origin = int(sound["grid"].get("origin", 0))
    period = float(np.median(np.diff(gb))) if len(gb) > 1 else 0.5

    def sound_time(j: int) -> float:
        k = j + origin
        if 0 <= k < len(gb):
            return float(gb[k])
        return float(gb[0] + (k * period)) if k < 0 else float(gb[-1] + (k - len(gb) + 1) * period)
    st = np.array([sound_time(j) for j in range(na)])
    allow = np.zeros((ns, na), bool)
    d_all = offset // TPB
    for b in range(ns):
        tick = b * TPB / scale
        sysm = next((x for x in times if x[0] <= tick < x[1]), None)
        if sysm is None and times and tick >= times[-1][1]:
            sysm = times[-1]                       # 마지막 줄 끝의 남은 박
        if sysm is not None:
            allow[b] = (st >= sysm[2] - WARP_WIN) & (st <= sysm[3] + WARP_WIN)
        else:
            lo, hi = max(0, b + d_all - WARP_BAND), min(na, b + d_all + WARP_BAND + 1)
            allow[b, lo:hi] = True
    s_on, a_on = S.any(axis=1), A.any(axis=1)
    cost = 1.0 - S @ A.T
    cost[~s_on, :] = 0.5
    cost[:, ~a_on] = 0.5
    cost[~allow] = np.inf
    D = np.full((ns + 1, na + 1), np.inf)
    D[0, :] = 0.0                              # 소리 앞부분(전주 등)은 건너뛸 수 있다
    D[:, 0] = np.arange(ns + 1) * WARP_SKIP     # 악보 앞부분도: 영상 소리가 곡 중간부터일 때 ('미운사랑' 3마디부터)
    step = np.zeros((ns + 1, na + 1), np.int8)
    for b in range(1, ns + 1):
        row = cost[b - 1]
        for j in range(1, na + 1):
            c = row[j - 1]
            if c == np.inf:
                continue
            opts = (D[b - 1, j - 1], D[b - 1, j] + WARP_STEP, D[b, j - 1] + WARP_STEP)
            k = int(np.argmin(opts))
            D[b, j] = opts[k] + c
            step[b, j] = k
    j = 1 + int(np.argmin(D[ns, 1:]))          # 악보 전체를 건너뛴 끝(j=0)은 빼고
    if not np.isfinite(D[ns, j]):
        return None, 0.0
    b, pairs = ns, []
    while b > 0 and j > 0:
        pairs.append((b - 1, j - 1))
        k = step[b, j]
        if k == 0:
            b, j = b - 1, j - 1
        elif k == 1:
            b -= 1
        else:
            j -= 1
    pairs.reverse()
    if len(pairs) < 8:                         # 악보를 거의 다 건너뛴 짝짓기 = 못 맞춤
        return None, 0.0
    sims = [1 - cost[x, y] for x, y in pairs if s_on[x] and a_on[y]]
    per: dict[int, list[float]] = {}               # 줄마다 닮음 (영상 악보)
    for x, y in pairs:
        if s_on[x] and a_on[y] and times:
            k = next((i for i, z in enumerate(times) if z[0] <= x * TPB / scale < z[1]), None)
            if k is not None:
                per.setdefault(k, []).append(1 - cost[x, y])
    warp.strips = [float(np.mean(v)) for v in per.values() if len(v) >= 4]
    by: dict[int, list[int]] = {}
    for x, y in pairs:
        by.setdefault(y, []).append(x)
    xs = np.array(sorted(by), float) * TPB                       # 소리 틱
    ys = np.array([np.mean(by[y]) for y in sorted(by)]) * TPB / scale   # 악보 틱
    if times:
        xs, ys = _line_fit(pairs, times, scale, xs, ys)
    ys = np.maximum.accumulate(ys)
    if len(xs) < 2:
        return None, 0.0
    slope = TPB / scale / TPB

    def to_sheet(t):
        t = float(t)
        if t < xs[0]:
            return ys[0] + (t - xs[0]) * slope
        if t > xs[-1]:
            return ys[-1] + (t - xs[-1]) * slope
        return float(np.interp(t, xs, ys))
    return to_sheet, round(float(np.mean(sims)) if sims else 0.0, 3)


def _line_fit(pairs, times, scale: float, xs, ys):
    """악보 줄마다 짝지은 박들에 곧은 선(한 줄 안은 빠르기가 거의 같다)을 맞춰 그 줄의 짝을 바꾼다.
    박마다 짝짓기는 같은 코드가 이어지는 곳에서 한 마디를 늘이거나 줄이곤 한다('미운사랑' 12마디를 두 마디로 →
    뒤 코드가 한 마디씩 밀림). 벗어난 짝은 빼고 다시 맞추고, 선이 이상한 줄(빠르기 반·두 배)은 짝짓기 그대로.
    xs, ys: 박마다 짝짓기의 (소리 틱, 악보 틱). 돌려주는 것도 같은 꼴."""
    P = np.array(pairs, float)                     # (악보 박(배율 적용), 소리 박)
    pts = []

    def robust(q):
        keep = np.ones(len(q), bool)
        a, c = np.polyfit(q[:, 0], q[:, 1], 1)
        for _ in range(4):
            res = np.abs(q[:, 1] - (a * q[:, 0] + c))
            new = res <= max(1.5, float(np.median(res[keep])) * 2.5)
            if new.sum() < 4 or (new == keep).all():
                break
            keep = new
            a, c = np.polyfit(q[keep, 0], q[keep, 1], 1)
        return a, c
    for t0, t1, _, _ in times:
        b0, b1 = t0 * scale / TPB, t1 * scale / TPB
        q = P[(P[:, 0] >= b0) & (P[:, 0] < b1)]
        line = None
        if len(q) >= 4:
            a, c = robust(q)
            if 0.6 <= a <= 1.6:
                line = (a, c)

        if line is None:
            inside = (ys >= t0) & (ys < t1)
            pts += list(zip(xs[inside], ys[inside]))
        else:
            a, c = line
            pts += [((a * b0 + c) * TPB, float(t0)), ((a * b1 + c) * TPB - 1, float(t1) - 1)]
    pts.sort()
    out_x, out_y = [], []
    for x, y in pts:                               # 앞뒤가 뒤집힌 점(줄 경계에서 겹침)은 버린다
        if out_x and (x <= out_x[-1] or y < out_y[-1]):
            continue
        out_x.append(x)
        out_y.append(y)
    return np.array(out_x), np.array(out_y)


MIN_SCORE = 0.45          # 정렬 점수(박 성분 코사인 평균)가 이보다 낮으면 합치지 않는다 ('겨울' MR 0.58, 독주 0.86~0.97)
MIN_MARGIN = 0.06         # 2박 넘게 떨어진 다음 후보보다 이만큼 높아야 (되풀이되는 곡은 20마디 뒤도 꽤 맞는다: '겨울' 0.45)
STRIP_SIM = 0.6          # 줄 닮음이 이 이상이면 맞은 줄
STRIP_SHARE = 0.6        # 맞은 줄이 이만큼이면 평균이 MIN_WARP 아래여도 합친다
MIN_WARP = 0.55           # 영상 악보: 박마다 짝지은 닮음 평균이 이 이상이면 합친다 ('미운사랑' 0.59, '뉴에이지' 0.78)
MIN_PART = 16             # 소리 쪽 파트가 이만큼 음이 있어야 옮긴다


CAPO_SURE = 0.7           # 그대로도 이만큼 닮았으면 다른 조는 보지 않는다
CAPO_GAIN = 0.15           # 옮긴 쪽 닮음이 그대로보다 이만큼 높아야 다른 조로 본다


def capo_shift(sheet: dict, sound: dict, al: dict) -> int:
    """악보가 소리와 다른 조로 적힌 반음 수 (소리 + 이 값 = 악보, -5~6). 카포를 끼고 치는 기타 악보는 C 로 적고 G♭ 으로
    울린다('꿈꾸던 어른' 6카포 C키 영상). 그대로 견준 닮음보다 뚜렷이 나은 조가 있을 때만, 없으면 0."""
    import edits as E

    def sim(n: int) -> float:
        a = E.shift_analysis(sound, n) if n else sound
        x = align(sheet, a) if n else al
        w = warp(sheet, a, x["scale"], x["offset"])[1]
        return max(w, x["score"])
    base = sim(0)                                # 조표는 믿지 않는다 (C장조 악보의 4/4 'C' 를 플랫으로 읽기도 한다)
    if base >= CAPO_SURE:
        return 0
    best, n = max((sim(n), n) for n in range(-5, 7) if n)
    return n if best >= MIN_WARP and best >= base + CAPO_GAIN else 0


def merge(sheet: dict, sound: dict) -> dict:
    """악보 analysis(sheet) 에 소리 analysis(sound, fix_tempo 적용 전후 무관)를 더한 새 analysis.
    맞출 수 없으면 sheet 그대로에 an["merged"]["ok"]=False 와 까닭."""
    import copy

    import rhythm as R
    sheet, sound = copy.deepcopy(sheet), copy.deepcopy(sound)
    R.fix_tempo(sound)
    al = align(sheet, sound)
    key_shift = 0 if sheet.get("preserve_written_notation") else capo_shift(sheet, sound, al)
    if key_shift:                                # 카포 악보: 소리를 적힌 조로 옮겨 맞춘다
        import edits as E
        sound = E.shift_analysis(sound, key_shift)
        sheet["key"] = list(sound["key"])
        al = align(sheet, sound)
    info = {"ok": False, **al, **({"key_shift": key_shift} if key_shift else {})}
    scale = al["scale"]
    warp.strips = []
    to_sheet, wsim = warp(sheet, sound, scale, al["offset"])        # 박마다 짝짓기 (루바토·되풀이)
    strips = list(warp.strips)

    def rank(f, w, st):                          # 맞은 줄 수, 그다음 평균 닮음
        return (-1, 0.0) if f is None else (sum(v >= STRIP_SIM for v in st), w)
    if (sheet.get("sheet") or {}).get("times") and (to_sheet is None or wsim < MIN_WARP):
        for sc in (1.0, 2.0, 0.5):               # 화면 빠르기로 고른 배율이 안 맞으면 (박 검출이 절반·두 배로 잡힌 소리) 나머지도
            if sc == scale:
                continue
            al2 = align(sheet, sound, (sc,))
            warp.strips = []
            f2, w2 = warp(sheet, sound, sc, al2["offset"])
            if rank(f2, w2, warp.strips) > rank(to_sheet, wsim, strips):
                al, scale, to_sheet, wsim, strips = al2, sc, f2, w2, list(warp.strips)
        info.update(al)
    info["warp_score"] = wsim
    if strips:
        info["strips_ok"] = f"{sum(v >= STRIP_SIM for v in strips)}/{len(strips)}"
    timed = bool((sheet.get("sheet") or {}).get("times")) and to_sheet is not None
    if timed and (wsim >= MIN_WARP or strips_ok(strips)):
        pass                                     # 화면 시각으로 묶은 짝짓기가 맞으면 곡 전체 한 자리의 차이는 안 따짐
    elif al["score"] < MIN_SCORE or al.get("margin", 1.0) < MIN_MARGIN:
        info["reason"] = f"악보와 소리의 박을 맞추지 못함 (점수 {al['score']}, 차이 {al.get('margin')}, 박 짝 {wsim})"
        sheet["merged"] = info
        return sheet
    offset = to_sheet if to_sheet is not None and (timed or wsim >= al["score"] - 0.02) else al["offset"]
    end = max((t + l for t, l, _ in _pitched(sheet)), default=0)
    end = (end // TPB + 1) * TPB
    added = []
    repaired = [] if sheet.get("preserve_written_notation") else _repair_bars(sheet, sound, scale, offset, end)
    if repaired:
        added.append("bars")
    have = lambda k: len(sheet.get(k) or []) >= MIN_PART   # noqa: E731
    for part in ("bass", "drums"):
        if not sheet.get("preserve_written_notation") and not have(part) and len(sound.get(part) or []) >= MIN_PART:
            sheet[part] = _move(sound[part], scale, offset, end)
            added.append(part)
    full_harmony = len(sheet.get("piano") or []) >= MIN_PART      # 피아노 악보: 화음이 다 적혀 있어 악보 음으로 정한 코드
    if (not sheet.get("preserve_written_notation") and not (sheet.get("sheet") or {}).get("chord_symbols")
            and not full_harmony and sound.get("chords")):
        # 멜로디·반주 악보에 코드 이름이 없으면 소리에서 뽑은 코드 ('겨울' 정답 대비: 소리 86%, 악보 음으로 짐작 38%)
        to = offset if callable(offset) else (lambda t: (t - offset) / scale)
        half = int(sheet["grid"]["num_beats"]) * TPB // 2

        def snap(x: float) -> int:               # 코드는 마디·반마디에서 바뀐다: 1박 안이면 그 자리로
            near = round(x / half) * half
            return int(near) if abs(x - near) <= TPB else int(round(x / 240)) * 240
        moved = []
        for c in sound["chords"]:
            t, l = c[0], c[1]
            ts = snap(float(to(t)))
            te = snap(float(to(t + l)))
            ts, te = max(0, ts), min(end, te)
            if moved and ts < moved[-1][0] + moved[-1][1]:
                ts = moved[-1][0] + moved[-1][1]
            if te > ts:
                moved.append([ts, te - ts] + list(c[2:]))
        if moved:
            sheet["chords"] = moved            # 조는 악보의 조표 그대로
            added.append("chords")
    if callable(offset):
        info["time_map"] = time_map(offset, sound, end)
    tempo = int(round(sound["grid"]["tempo"] / scale))
    if 30 <= tempo <= 300:
        g = sheet["grid"]
        g["tempo"] = tempo
        g["beats"] = [i * 60.0 / tempo for i in range(len(g["beats"]))]
        added.append("tempo")
    srcs = list(sheet.get("sources") or [])
    for part in ("bass", "drums"):
        if part in added and part not in srcs:
            srcs.append(part)
    sheet["sources"] = srcs
    sheet["tempo_fix"] = 1.0             # 악보 박 그대로 (소리 쪽은 위에서 이미 맞춤)
    info.update(ok=True, added=added, tempo=tempo, repaired_bars=repaired)
    sheet["merged"] = info
    return sheet


def time_map(to_sheet, sound: dict, end: int) -> list[list]:
    """악보 박마다 [악보 틱, 원음에서의 초]. 박 짝짓기(소리 틱 → 악보 틱)를 뒤집은 것.
    악보 음을 원음 시각에 놓을 때(학습 정답 만들기·원음과 함께 재생) 쓴다."""
    gb = np.asarray(sound["grid"]["beats"], float)
    origin = int(sound["grid"].get("origin", 0))
    if len(gb) < 2:
        return []
    period = float(np.median(np.diff(gb)))
    idx = np.arange(len(gb))

    def sec(x: float) -> float:
        k = x / TPB + origin
        if k < 0:
            return float(gb[0] + k * period)
        if k > len(gb) - 1:
            return float(gb[-1] + (k - len(gb) + 1) * period)
        return float(np.interp(k, idx, gb))
    xs = np.arange(-origin * TPB, (len(gb) - origin + 8) * TPB, TPB / 8)
    ys = np.maximum.accumulate(np.array([float(to_sheet(x)) for x in xs]))
    out = []
    for b in range(0, end // TPB + 1):
        tick = b * TPB
        if tick < ys[0] or tick > ys[-1]:
            continue
        out.append([tick, round(sec(float(np.interp(tick, ys, xs))), 3)])
    return out


REPAIR_SIM = 0.5         # 악보 마디와 소리 마디의 음 성분 닮음이 이보다 낮으면 악보를 잘못 읽은 것


def _bar_chroma(events, lo: int, hi: int) -> np.ndarray:
    v = np.zeros(12)
    for t, l, ps in events:
        w = min(t + l, hi) - max(t, lo)
        if w > 0:
            for p in ps:
                v[p % 12] += w
    n = np.linalg.norm(v)
    return v / n if n else v


def _repair_bars(sheet: dict, sound: dict, scale: float, offset: int, end: int) -> list[int]:
    """피아노 독주: 악보를 잘못 읽은 마디(박자가 안 맞아 check_bars 에 든 마디, 소리와 음 성분이 딴판인 마디)를 그 자리의
    소리 채보로 바꾼다. 소리 채보 피아노는 음·박이 95% 안팎('비밀')이라 깨진 악보 마디보다 낫다.
    악보 인식은 손가락 번호를 셋잇단음표로 읽는 등 마디 전체를 망가뜨린다('뉴에이지 피아노' 72마디 중 36마디).
    바꾼 마디 번호(1부터)를 돌려준다."""
    import rhythm as R
    if not (len(sheet.get("piano") or []) >= MIN_PART and len(sound.get("piano") or []) >= MIN_PART
            and set(sound.get("sources") or []) <= {"piano"}):
        return []
    measure = int(sheet["grid"]["num_beats"]) * TPB
    mapped = [tuple(e) for e in _move(sound["piano"], scale, offset, end)]
    check = set((sheet.get("sheet") or {}).get("check_bars") or [])
    piano = [tuple(e) for e in sheet["piano"]]
    left = {(int(t), int(p)) for t, p in sheet.get("piano_left") or []}
    done = []
    for b in range(end // measure + 1):
        lo, hi = b * measure, (b + 1) * measure
        sv = [e for e in piano if lo <= e[0] < hi]
        av = [e for e in mapped if lo <= e[0] < hi]
        if not av:
            continue
        sim = float(_bar_chroma(sv, lo, hi) @ _bar_chroma(av, lo, hi)) if sv else 0.0
        if (b + 1) not in check and sim >= REPAIR_SIM:
            continue
        piano = [e for e in piano if not lo <= e[0] < hi] + [(t, min(l, hi - t + 2 * TPB), ps) for t, l, ps in av]
        left = {(t, p) for t, p in left if not lo <= t < hi}
        _, lh = R.split_hands(av, TPB)
        left |= {(t, p) for t, _, ps in lh for p in ps}
        done.append(b + 1)
    if done:
        sheet["piano"] = [list(e) for e in sorted(piano)]
        if sheet.get("piano_left") is not None or left:
            sheet["piano_left"] = [list(x) for x in sorted(left)]
    return done
