"""기타 곡의 낮은 소리 (2026-12-22, '살아있다는 느낌'): 놓치던 두 가지.

① 조용한 베이스: 기타 저음이 베이스 스템으로 새므로 베이스는 40% 넘게 울려야 넣는데(pipeline.PRESENT_BY_STEM), 일부에서만
   치는 베이스(이 곡 33%)는 통째로 빠졌다. 기준을 낮추는 대신 근거를 찾는다: 표준 조율 기타가 못 내는 C2~D#2 가 튕긴 뒤
   이어서 울리고(`find`), 같은 순간의 기타 화음과 함께는 줄을 내려도 한 대로 못 치면(`second_player`) 따로 치는 사람이 있다.
   줄만 내린 기타(드롭 D·C)는 그 음을 화음과 함께 칠 수 있으므로 베이스로 보지 않는다.
② 약하게 들린 근음: 기타 모델이 문턱(0.6) 아래로 들은 E2~A2. 무조건 낮추면 정답 TAB 5곡에서 나아지지 않고 밴드 곡은
   떨어져서(canon 최대 -11), 베이스가 크지 않은 곡에서 그 순간의 맨 아래 음이고 그 자리 코드의 근음일 때만 되살린다(`roots`).
"""
from __future__ import annotations

from pathlib import Path

SR, STEP = 5512, 220
HOP = STEP / SR                 # 칸 간격(초, 약 0.04). 반올림한 값을 쓰면 곡 뒤로 갈수록 시각이 밀린다
LOW, TOP = 36, 39             # C2 ~ D#2 (표준 조율의 기타가 못 내는 자리)
MIN_LEN = 0.4                 # 초: 이보다 짧은 울림은 몸통 치기("탁")·발소리
PROMINENT = 14.0              # dB: 둘레 주파수보다 이만큼 또렷해야 (드럼·웅웅거림이 아니라 음)
LEVEL = -22.0                 # dB: 곡의 큰 기타 저음(E2~A2, 95 백분위) 대비
MIN_NOTES = 4                 # 곡에 이만큼은 나와야 (한두 번은 우연한 울림)
UNPLAYABLE = 0.3              # 이 음들 가운데 기타 한 대로 함께 못 치는 것의 몫
WEAK_TH, WEAK_TOP = 0.4, 45   # 되살릴 약한 음의 세기 문턱, 가장 높은 음(A2)
TOGETHER = 0.09               # 초: 같이 튕긴 것으로 보는 차이


def _env(y, freq: float, win: float):
    """freq 의 세기(진폭) 흐름, HOP 초마다 (Hann 창 win 초)."""
    import numpy as np
    from scipy.signal import fftconvolve
    n = int(win * SR) | 1
    k = np.hanning(n)
    z = y * np.exp(-2j * np.pi * freq * np.arange(len(y)) / SR)
    e = np.abs(fftconvolve(z, k, mode="same")) * 2 / k.sum()
    return e[::STEP]


def find(y) -> list[list]:
    """SR 모노 소리 → [[시작 초, 끝 초, 음], ...] (LOW~TOP). 몇 개 안 되면 빈 목록."""
    import numpy as np
    hz = lambda q: 440.0 * 2 ** ((q - 69) / 12)  # noqa: E731
    db = lambda e: 20 * np.log10(e + 1e-7)  # noqa: E731
    lv = {q: db(_env(y, hz(q), 0.3)) for q in range(LOW - 3, TOP + 7)}
    ref = max(float(np.percentile(lv[q], 95)) for q in range(40, TOP + 7))
    names = sorted(lv)
    allv = np.stack([lv[q] for q in names])
    out = []
    for q in range(LOW, TOP + 1):
        i = names.index(q)
        near = allv[i - 1: i + 2].max(axis=0)
        around = np.median(np.stack([lv[p] for p in names if abs(p - q) >= 3]), axis=0)
        ok = (lv[q] >= near - 1e-9) & (lv[q] - around >= PROMINENT) & (lv[q] >= ref + LEVEL)
        sharp = _env(y, hz(q), 0.12)
        j = 0
        while j < len(ok):
            if not ok[j]:
                j += 1
                continue
            e = j
            while e + 1 < len(ok) and (ok[e + 1] or (e + 2 < len(ok) and ok[e + 2])):
                e += 1
            # 울리는 동안 다시 튕긴 자리(0.12초 안에 5dB 넘게 커짐)에서 나눈다
            cuts, s = [j], db(sharp[max(0, j - 4): e + 1])
            base = max(0, j - 4)
            for k in range(3, len(s)):
                t = base + k
                if s[k] - s[k - 3:k].min() >= 5 and t - cuts[-1] >= 6 and t > j + 3:
                    cuts.append(t)
            for a, b in zip(cuts, cuts[1:] + [e + 1]):
                if (b - a) * HOP >= MIN_LEN:
                    pre = sharp[max(0, a - 5): a + 6]
                    rise = int(np.argmax(np.diff(pre))) + max(0, a - 5) if len(pre) > 1 else a
                    out.append([round(rise * HOP, 3), round(b * HOP, 3), q])
            j = e + 1
    out.sort()
    return out if len(out) >= MIN_NOTES else []


def load(stems) -> "object | None":
    """기타 + 베이스 스템 (없는 것은 빼고)."""
    import librosa
    ys = []
    for n in ("guitar", "bass"):
        f = next((p for p in (Path(stems) / f"{n}.wav", Path(stems) / f"{n}.flac", Path(stems) / f"{n}.mp3") if p.exists()), None)
        if f:
            ys.append(librosa.load(str(f), sr=SR, mono=True)[0])
    if not ys:
        return None
    n = min(map(len, ys))
    return sum(y[:n] for y in ys)


def is_bass(wav) -> bool:
    """드럼 있는 곡의 작은 베이스 스템이 진짜 베이스인가: 또렷한 음이 곡의 1/4 넘게 이어지고, 거의 다 기타 최저음(E2) 아래이며
    (기타 저음이 샌 소리가 아니다) 음이 여러 가지다(킥 드럼이 아니다). 베이스 활동이 29~38% 라 빠졌던 '두렵다는건'·'내가 선택한 길'·
    '얼어붙은 마음'은 98~100% 가 E2 아래."""
    import librosa
    import numpy as np
    y = librosa.load(str(wav), sr=11025, mono=True)[0]
    f, voiced, prob = librosa.pyin(y, fmin=30, fmax=260, sr=11025, frame_length=2048, hop_length=512)
    r = librosa.feature.rms(y=y, frame_length=2048, hop_length=512)[0][:len(f)]
    ok = voiced & (prob > 0.5) & (r > np.percentile(r, 95) * 0.15)
    if ok.mean() < 0.25:
        return False
    m = np.round(12 * np.log2(f[ok] / 440) + 69).astype(int)
    kinds = np.bincount(m % 12, minlength=12) / len(m)
    return bool(np.mean(m < 40) >= 0.8 and (kinds >= 0.04).sum() >= 4)


def second_player(found: list, guitar: list) -> bool:
    """found(`find`)가 기타와 다른 사람이 치는 소리인지: 같이 튕긴 기타 음(초 단위 [시작, 끝, 음])과 한 대로 칠 수 없는 몫."""
    from fingering import MODES, beat_candidates
    if not found or not guitar:
        return False
    low_c = [[62, 57, 53, 48, 43, 36], [64, 59, 55, 50, 45, 36], [64, 59, 55, 50, 43, 36]]      # 드롭 C, 6번 줄만, 6·5번 줄
    low_d = [[64, 59, 55, 50, 45, 38], [62, 57, 55, 50, 45, 38], [62, 59, 55, 50, 43, 38]]      # 드롭 D, DADGAD, 오픈 G
    cfg = dict(MODES["faithful"], max_notes=6)
    bad = 0
    for t, _, q in found:
        ps = {int(p) for a, _, p in guitar if abs(a - t) <= TOGETHER}
        both = sorted(ps | {q}, reverse=True)
        bad += bool(ps) and (len(both) > 6 or not any(beat_candidates(both, tn, cfg) for tn in low_c + (low_d if q >= 38 else [])))
    return bad >= UNPLAYABLE * len(found)


def into_bass(bass: list, found: list, grid) -> list:
    """베이스 스템에서 빠진 `find` 음을 베이스 줄에 넣는다 (Demucs 가 기타 칸으로 보낸 마디가 있다). 한 번에 한 음."""
    from score import GRID
    out = [(int(t), int(l), list(ps)) for t, l, ps in bass]
    for a, b, q in found:
        t0 = grid.ticks(a)
        t1 = max(grid.ticks(b), t0 + 2 * GRID)
        if any(ps[0] == q and t < t1 and t + l > t0 for t, l, ps in out):
            continue
        kept = []
        for t, l, ps in out:
            if t >= t1 or t + l <= t0:
                kept.append((t, l, ps))
            elif t < t0:                                  # 앞 음은 여기서 끊는다
                kept.append((t, t0 - t, ps))
        out = sorted([*kept, (t0, t1 - t0, [q])])
    return out


def roots(guitar: list, weak: list, grid, segs) -> tuple[list, int]:
    """weak([시작, 끝, 음], 문턱 아래로 들린 낮은 음) 가운데 맨 아래 음이면서 코드의 근음인 것만 기타에 되살린다."""
    import chords as ch
    from fingering import MODES, beat_candidates
    from fretted import GUITAR
    from score import GRID
    cfg = dict(MODES["faithful"], max_notes=6)
    ev = {int(t): [int(l), list(ps)] for t, l, ps in guitar}
    added = 0
    for a, b, p in weak:
        t = grid.ticks(a)
        seg = ch.at(segs, t)
        if not seg or seg.root != p % 12:
            continue
        at = min((x for x in ev if abs(x - t) <= GRID), key=lambda x: abs(x - t), default=None)
        if at is None:
            ev[t] = [max(GRID, grid.ticks(b) - t), [p]]
        elif min(ev[at][1]) > p and beat_candidates(sorted([*ev[at][1], p], reverse=True), GUITAR, cfg):
            ev[at][1] = sorted([*ev[at][1], p])
        else:
            continue
        added += 1
    return [(t, l, ps) for t, (l, ps) in sorted(ev.items())], added
