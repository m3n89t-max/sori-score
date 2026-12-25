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


# ---------- 박을 들은 음에 맞춰 다시 따라가기 ('현악 4중주 캐롤 메들리', 2026-12-25) ----------------------------------
FPS = 50
PULL = 6.0          # 박 길이가 갑자기 바뀌는 값 (클수록 고르게)
PER_BEAT = 1.0      # 박마다 드는 값 (추적한 박에서 음이 시작하는 평균 세기가 1)
HALF_BEAT = 0.4     # 박의 반 자리에서 시작하는 음의 무게
STRETCH = (0.72, 1.45)   # 곡의 박 길이 대비 (느려지는 쪽을 넉넉히)
MEND_SPAN = 24      # 이만큼(박) 안에서 갈라졌다 만나는 구간만
MEND_GAIN = 0.2     # 박·반 박 자리에 맞는 음의 비율이 이만큼은 높아져야


def in_step(notes: list, beats: np.ndarray) -> list:
    """추적한 박은 음 시작보다 고르게 0.05초쯤 늦다 → 음을 그만큼 밀어 박과 견준다."""
    def fit(d):
        return on_grid([(a + d, b, p) for a, b, p in notes], beats)
    d = max((round(0.01 * k, 2) for k in range(-6, 13)), key=lambda d: (fit(d), -abs(d)))
    return [[a + d, b + d, p] for a, b, p in notes]


def retrack(notes: list, beats: np.ndarray, slow: float = STRETCH[1], sub: tuple = ((0.5, HALF_BEAT),),
            pull: float = PULL, bass: tuple | None = None) -> np.ndarray:
    """드럼 없는 합주는 느려지는 악구 끝에서 추적이 한 박을 더 넣거나, 빨라지는 곳에서 한 박을 놓친다. 채보한 음의 시작은
    또렷하므로 (시각, 박 길이) 를 상태로 두고 음이 시작하는 순간에 박이 오도록 곡 전체를 다시 따라간다. 빠르기는 천천히만 바뀐다.
    sub: 박 안에서 음이 시작할 만한 자리와 그 무게 (셋으로 나뉘는 박은 1/3·2/3, compound.fix_rolls).
    bass: (이 높이 아래 음이 시작하는 곳에, 이만큼 더) — 음이 드문 구간은 낮은 음만 박을 알려 준다."""
    f = FPS
    beats = np.asarray(beats, float)
    n = int((max(x[0] for x in notes) + 2) * f)
    on = np.zeros(n + 4 * f)
    for a, b, p in notes:
        on[int(round(a * f))] += (1.0 + 0.5 * (p < LOW)) * min(1.5, 0.5 + (b - a))
    on = np.log1p(np.convolve(on, np.exp(-(np.arange(-4, 5) / 2.0) ** 2), "same"))
    at = np.round(beats * f).astype(int)
    on /= on[at[at < n]].mean() + 1e-9
    if bass:
        low = np.zeros(len(on))
        for a, _, p in notes:
            low[int(round(a * f))] += p < bass[0]
        on += bass[1] * np.minimum(1.0, np.convolve(low, np.exp(-(np.arange(-4, 5) / 2.0) ** 2), "same"))
    base = float(np.median(np.diff(beats)))
    size = np.arange(int(base * STRETCH[0] * f), int(base * slow * f) + 1)
    pen = pull * np.abs(np.log(size)[:, None] - np.log(size)[None])
    top, k = int(size[-1]), np.arange(len(size))
    score = np.full((n + top, len(size)), -1e9)          # 앞에 top 만큼 밀어 둠 (0초보다 앞)
    back = np.full((n, len(size)), -1, np.int16)
    start = int((beats[0] + 1.6 * base) * f)
    inner = [(np.round(size * (1 - x)).astype(int), w) for x, w in sub]
    for t in range(n):
        v = score[t + top - size] - pen                  # v[지금 길이, 앞 길이]
        j = v.argmax(axis=1)
        best = v[k, j]
        if t < start:
            j = np.where(best > 0, j, -1)
            best = np.maximum(best, 0.0)
        back[t] = j
        score[t + top] = best + on[t] + sum(w * on[np.maximum(0, t - q)] for q, w in inner) - PER_BEAT
    tail = score[top + n - int(2.5 * base * f):]
    t, i = np.unravel_index(int(tail.argmax()), tail.shape)
    t, out = int(t) + n - int(2.5 * base * f), []
    while t >= 0:
        out.append(t / f)
        if back[t, i] < 0:
            break
        t, i = t - int(size[i]), int(back[t, i])
    return np.array(out[::-1])


def on_grid(notes: list, beats: np.ndarray) -> float:
    """음의 시작이 박·반 박 자리(±0.08박)에 오는 비율. 음이 모자라면 -1."""
    at = np.array([a for a, _, _ in notes if beats[0] - 0.05 <= a <= beats[-1] + 0.05])
    if len(at) < 8:
        return -1.0
    x = np.interp(at, beats, np.arange(len(beats)))
    return float(np.mean(np.abs(x * 2 - np.round(x * 2)) < 0.16))


def mend(notes: list, beats: np.ndarray, slow: float = STRETCH[1]) -> tuple[np.ndarray, list]:
    """다시 따라간 박을 곡 전체에 쓰면 어떤 곡은 3:2 로 미끄러진다('가을의 전설' 549→490박). 추적한 박과 갈라졌다가 다시 만나는
    짧은 구간에서, 박 수가 하나둘 다르고 음이 뚜렷이 더 잘 맞을 때만 그 구간을 바꿔 끼운다. (박, [(초, 초, 앞 박 수, 새 박 수)])"""
    beats = np.asarray(beats, float)
    new = retrack(notes, beats, slow)
    x = np.interp(new, beats, np.arange(len(beats)))
    same = [(int(round(v)), i) for i, v in enumerate(x) if abs(v - round(v)) < 0.12 and beats[0] <= new[i] <= beats[-1]]
    pairs = [p for k, p in enumerate(same) if k == 0 or p[0] > same[k - 1][0]]
    out, done, last = [], [], 0
    k = 0
    while k + 1 < len(pairs):
        (a, i), (b, j) = pairs[k], pairs[k + 1]
        if b - a == 1 and j - i == 1:
            k += 1
            continue
        m = k + 1                          # 다시 네 박 이어서 만날 때까지
        while m + 4 < len(pairs) and any(pairs[m + q + 1][0] - pairs[m + q][0] != 1 or pairs[m + q + 1][1] - pairs[m + q][1] != 1
                                         for q in range(4)):
            m += 1
        b, j = pairs[m]
        a, i = pairs[k]
        k = m
        old_b, new_b = beats[a:b + 1], new[i:j + 1]
        if b - a > MEND_SPAN or not 1 <= abs((j - i) - (b - a)) <= 2:
            continue
        around = np.median(np.diff(beats[max(0, a - 12):b + 13]))
        gap = np.diff(new_b) / around
        if gap.min() < STRETCH[0] or gap.max() > slow or on_grid(notes, new_b) < on_grid(notes, old_b) + MEND_GAIN:
            continue
        out += list(beats[last:a]) + list(new_b[:-1])
        last = b
        done.append((round(float(beats[a]), 1), round(float(beats[b]), 1), b - a, j - i))
    return np.array(out + list(beats[last:])), done


def odd(bars: list) -> tuple[int, int]:
    """마디 나눔이 얼마나 억지스러운가: (박자표가 바뀌는 횟수, 추적한 박 수가 어긋난 마디 수)."""
    return len(_runs(bars)), sum(k != w for _, k, w in bars)


# ---------- 절반 빠르기로 센 3/4 구간 -------------------------------------------------------------------------------
HALF_RUN = 6        # 이만큼(마디) 넘게 이어지고
HALF_MID = 1.0      # 3박 마디의 한가운데(1.5박)가 이만큼은 마디 첫 박다워야 (캐롤 메들리 끝부분 3.3, 같은 곡의 진짜 3/4 는 -1.3)
HALF_MAX = 190      # 두 배로 적은 빠르기의 위 끝


def half_time(e2: np.ndarray, bars: list, beats: np.ndarray) -> tuple[int, int] | None:
    """♩=150 의 3/4 를 추적이 ♩=75 로 세면 한 마디에 진짜 두 마디가 들어가, 마디 한가운데에서 화음·베이스가 새로 나온다.
    e2: 박과 반 박마다의 증거. 두 배로 적을 구간 (시작 박, 끝 박) 또는 None."""
    best, cur, a = (0.0, None), 0.0, None
    for i, k, w in bars + [(len(beats), 0, 0)]:
        if k != 3 or w != 3 or 2 * i + 5 >= len(e2):
            cur, a = 0.0, None
            continue
        gain = min(e2[2 * i + 3], 3.0) - max(HALF_MID, 0.5 * (e2[2 * i + 2] + e2[2 * i + 4]))
        if cur + gain <= 0:
            cur, a = 0.0, None
            continue
        a, cur = (i if a is None else a), cur + gain
        if cur > best[0]:
            best = (cur, (a, i + 3))
    if best[1] is None:
        return None
    a, b = best[1]
    mid = np.mean([e2[2 * i + 3] for i, k, _ in bars if a <= i < b])
    if (b - a) // 3 < HALF_RUN or mid < HALF_MID or 120 / np.median(np.diff(beats[a:b + 1])) > HALF_MAX:
        return None
    last = bars[-1][0] + 3
    return a, (last if last - b < 3 * HALF_RUN else b)       # 끝에 남은 느려지는 몇 마디는 같은 구간


def double(notes: list, beats: np.ndarray, a: int, b: int) -> tuple[np.ndarray, int]:
    """[a, b) 박을 두 배로 나누고, 빠르기가 바뀌는 앞 이음매를 음에 맞춘다. (새 박, 구간이 시작하는 새 박 번호)"""
    b = min(b, len(beats) - 1)
    part = np.interp(np.arange(2 * a, 2 * b + 1) / 2, np.arange(len(beats)), beats)
    part = mend([n for n in notes if part[0] - 0.05 <= n[0]], part, slow=1.9)[0]      # 짧은 박이라 느려지는 곳은 더 크게 벌어진다
    step, old = float(np.median(np.diff(part))), float(np.median(np.diff(beats[max(0, a - 24):a + 1])))
    ons = np.array([n[0] for n in notes])
    back, best = [part[0]], (-9.0, beats[:a], part)
    lo = max(0, a - 16)
    for _ in range(24):                                      # 구간 시작을 한 박씩 앞으로 당겨 보며 가장 잘 맞는 이음매를
        head = beats[:a][beats[:a] < back[-1] - 0.75 * step]
        gap = back[-1] - head[-1] if len(head) else old
        both = np.r_[head, back[::-1], part[1:]]
        w = both[(both >= beats[lo]) & (both <= part[min(6, len(part) - 1)])]
        rough = np.abs(np.log(np.r_[np.diff(head[head >= beats[lo]]), gap] / old)).mean()   # 추적이 흔들린 박을 남길수록 나쁨
        hit = np.mean([np.abs(ons - t).min() < 0.045 for t in w])                             # 박마다 시작하는 음이 있나
        fit = on_grid(notes, w) + hit - rough
        if fit > best[0]:
            best = (fit, head, np.r_[back[::-1], part[1:]])
        t = back[-1] - step
        near = ons[np.abs(ons - t) < 0.045]
        back.append(float(np.median(near)) if len(near) else t)
    return np.r_[best[1], best[2], beats[b + 1:]], len(best[1])


def fix(grid, audio: str, notes: list):
    """notes: [시작 초, 끝 초, 음, ...] 채보한 음표(드럼 빼고). 바꿀 근거가 모자라면 받은 grid 그대로."""
    import librosa
    from score import Grid
    beats = np.asarray(grid.beats, float)
    if len(beats) < 48 or getattr(grid, "compound", False) or grid.num_beats not in LENS or not notes:
        return grid
    y, sr = librosa.load(audio, sr=22050)
    notes = [n[:3] for n in notes]
    step = in_step(notes, beats)
    e = evidence(y, sr, beats, notes)
    bars, top = split(e, beats)
    better, mended = mend(step, beats)
    if mended:                                             # 마디 나눔이 더 자연스러워질 때만
        e2 = evidence(y, sr, better, notes)
        bars2, top2 = split(e2, better)
        if odd(bars2) < odd(bars):
            beats, e, bars, top = better, e2, bars2, top2
        else:
            mended = []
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
    halves = np.interp(np.arange(2 * len(beats) - 1) / 2, np.arange(len(beats)), beats)
    fast = half_time(evidence(y, sr, halves, notes), bars, beats)
    cut = None
    if fast:
        beats, at = double(step, beats, *fast)
        cut = beats[at]
        bars, _ = split(evidence(y, sr, beats, notes), beats)
    new, origin, main, meters = regrid(beats, bars)
    out = Grid(new, origin, main, 0, meters)
    if cut is not None:                                    # 빠르기표: 앞부분과 두 배 구간
        i = int(np.argmin(np.abs(new - cut)))
        bpm = [int(round(60 / np.median(np.diff(x)))) for x in (new[:i + 1], new[i:])]
        out.tempo = bpm[0]
        out.tempos = [[0, bpm[0]], [(i - origin) * 960, bpm[1]]]
    print(f"[barlines] mended {mended} fast {fast} {getattr(out, 'tempos', '')}")
    out.barlines = True
    return out
