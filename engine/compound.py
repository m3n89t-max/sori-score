"""셋으로 나뉘는 박(슬로우락·6/8·12/8) 바로잡기.

박자 추적(Beat This!)은 ♩=72 에 셋잇단으로 흐르는 슬로우락을 ♩=108 의 3/4 로 잡는다. 큰 박이 1.5 박마다 오므로
마디선이 박 사이에 놓이고 악보 전체가 어긋나 보인다(영상 악보 '애심'·'이루어질 수 없는 사랑', 2026-12-19).
드럼·베이스가 1박마다 치는지 1.5박마다 치는지를 원음에서 재서(pulse), 1.5박이면 큰 박을 새로 따라가
(pulses) 마디선을 제자리에 놓고 6/8 로 적는다. 음 길이(틱)는 그대로라 편곡 규칙은 3박 마디(2880틱) 그대로 돈다.

실측(1.5박 주기 / 1박 주기, 드럼 높은 소리): 애심 6.0/1.7, 이루어질 수 없는 사랑 7.3/2.1, 나머지 4곡 0.1~0.2/2.9~8.7.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

SR, HOP = 22050, 256
MIN_PULSE = 2.0        # 1.5박 주기의 세기(평균 1 로 맞춘 12칸의 푸리에 크기)가 이만큼 넘고
OVER_BEAT = 1.5        # 1박 주기의 이 배를 넘어야
MIN_BEATS = 48         # 이보다 짧은 곡은 판단하지 않는다
TIGHT = 400            # 큰 박 간격을 얼마나 고르게 볼지 (librosa beat_track 의 tightness)
QUIET = 1e-3           # 드럼·베이스 스템 에너지가 원음(스템 합)의 이만큼도 안 되면 새어 든 소리


def _load(stems: Path, name: str):
    import librosa
    f = next((p for p in (stems / f"{name}.wav", stems / f"{name}.mp3") if p.exists()), None)
    return librosa.load(str(f), sr=SR, mono=True)[0] if f else None


def _flux(y: np.ndarray, lo: float, hi: float) -> np.ndarray:
    import librosa
    s = librosa.power_to_db(np.abs(librosa.stft(y, n_fft=1024, hop_length=HOP)) ** 2, ref=np.max, top_db=60)
    f = librosa.fft_frequencies(sr=SR, n_fft=1024)
    s = s[(f >= lo) & (f < hi)]
    return np.maximum(0, np.diff(s, axis=1, prepend=s[:, :1])).mean(axis=0)


def pulse(env: np.ndarray, beats: np.ndarray) -> np.ndarray:
    """소리 시작 세기를 3박 = 12칸(16분)에 접은 평균 (평균 1). 칸 k = 박 번호 k/4 (mod 3)."""
    n = len(beats)
    t = np.interp(np.arange(0, n - 1, 0.25), np.arange(n), beats)
    fr = np.clip((t * SR / HOP).astype(int), 2, len(env) - 3)
    v = np.max([env[fr + k] for k in (-1, 0, 1)], axis=0)
    v = v[: len(v) // 12 * 12].reshape(-1, 12).mean(axis=0)
    return v / (v.mean() + 1e-12)


def strength(p: np.ndarray) -> tuple[float, float]:
    """(1.5박 주기, 1박 주기) 세기."""
    f = np.abs(np.fft.fft(p))
    return float(f[2]), float(f[3])


def by_section(env: np.ndarray, beats: np.ndarray) -> tuple[float, float]:
    """MIN_BEATS 박 구간마다 잰 strength 의 가운데값. 추적이 중간에 반 박 밀리면 곡 전체 평균에서는 앞뒤가 서로 지운다
    ('이루어질 수 없는 사랑': 같은 곡도 추적이 4/4 로 나온 날은 드럼 8.2→4.7, 베이스 4.6→2.7 로 떨어져 6/8 을 놓쳤다)."""
    rows = [strength(pulse(env, beats[i: i + MIN_BEATS + 1])) for i in range(0, len(beats) - MIN_BEATS, MIN_BEATS)]
    return tuple(np.median(rows or [strength(pulse(env, beats))], axis=0))


def _sources(stems: Path) -> dict:
    """들리는 드럼·베이스 스템 {이름: 소리}."""
    ys = {n: _load(stems, n) for n in ("drums", "bass", "vocals", "guitar", "piano", "other")}
    power = {n: float(np.mean(y ** 2)) for n, y in ys.items() if y is not None}
    total = sum(power.values())
    return {n: ys[n] for n in ("drums", "bass") if power.get(n, 0.0) > QUIET * total}


def detect(heard: dict, beats) -> bool:
    """셋으로 나뉘는 곡인가: 들리는 드럼·베이스가 모두 1박이 아니라 1.5박마다 친다."""
    beats = np.asarray(beats, float)
    if len(beats) < MIN_BEATS or not heard:
        return False
    for n, y in heard.items():
        triple, beat = by_section(_flux(y, *((150, 8000) if n == "drums" else (30, 400))), beats)
        if triple < MIN_PULSE or triple < OVER_BEAT * beat:
            return False
    return True


def pulses(heard: dict, period: float) -> tuple[np.ndarray, int]:
    """큰 박(점4분) 시각과, 마디 첫 박이 짝수째인지(0) 홀수째인지(1). 추적된 박은 이런 곡에서 중간에 반 박씩 미끄러지므로
    ('이루어질 수 없는 사랑' 36마디) 드럼·베이스 시작을 고른 간격으로 새로 따라간다."""
    import librosa
    envs = []
    for n, y in heard.items():
        for lo, hi in ((30, 150), (150, 8000)) if n == "drums" else ((30, 400),):
            e = _flux(y, lo, hi)
            envs.append(e / (e.std() + 1e-9))
    m = min(len(e) for e in envs)
    env = sum(e[:m] for e in envs)
    _, at = librosa.beat.beat_track(onset_envelope=env, sr=SR, hop_length=HOP, bpm=60.0 / period, tightness=TIGHT,
                                    trim=False, units="time")
    at = np.asarray(at, float)
    if len(at) < 8:
        return at, 0
    n = "bass" if "bass" in heard else "drums"
    low = _flux(heard[n], 30, 400 if n == "bass" else 150)
    fr = np.clip((at * SR / HOP).astype(int), 2, len(low) - 3)
    v = np.max([low[fr + k] for k in (-2, -1, 0, 1, 2)], axis=0)
    return at, 0 if v[0::2].mean() >= v[1::2].mean() else 1      # 첫 박 = 베이스가 더 세게 시작하는 쪽 (다른 쪽은 스네어)


THIRDS, HALF, EACH, OFFBEAT = 0.6, 0.2, 0.08, 40


def thirds(onsets, beats) -> bool:
    """추적한 박 하나가 셋으로 나뉘는가 (12/8·6/8 을 점4분 박으로 바르게 잡은 곡, 드럼 없는 기타·피아노 독주).
    박 밖에서 시작하는 음 가운데 1/3·2/3 자리의 몫. 'O Holy Night' 핑거스타일(♩.=70) 0.82·박의 반 0.07, 다른 13곡은
    0~0.21·0.25~0.93. 두 자리가 다 있어야 한다 — 2/3 만 있으면 스윙 8분이라 4/4 로 적는 것이 맞다."""
    b, on = np.asarray(beats, float), np.unique(np.round(np.asarray(onsets, float), 2))
    if len(b) < 16:
        return False
    on = on[(on >= b[0]) & (on < b[-1])]
    ph = np.interp(on, b, np.arange(len(b))) % 1
    off = ph[(ph > 0.12) & (ph < 0.88)]
    if len(off) < OFFBEAT:
        return False
    a, c, h = (float((np.abs(off - x) < 0.07).mean()) for x in (1 / 3, 2 / 3, 0.5))
    return a + c >= THIRDS and h <= HALF and min(a, c) >= EACH


def fix_thirds(grid, onsets):
    """thirds 인 곡이면 추적한 박을 점4분으로 삼아 6/8 로 적은 새 grid, 아니면 받은 그대로. 그냥 두면 셋잇단이 16분 자리로
    밀려 '점4분 + 8분' 투성이가 되고 빠르기도 두 배(140)로 적힌다."""
    if getattr(grid, "compound", False) or grid.num_beats not in (2, 4) or grid.meters or not thirds(onsets, grid.beats):
        return grid
    return _six_eight(np.asarray(grid.beats, float), int(grid.origin) % 2)


ROLL, ROLL_OVER, LOW_SHARE = 3.0, 2.0, 20     # 낮은 음(아래 20%)이 1.5박마다 오는 세기와, 1박마다 오는 세기의 몇 배여야 하는지
THIRD = 0.35           # 큰 박의 1/3·2/3 자리에서 시작하는 음의 무게
EVEN = 6.0             # 박 길이가 갑자기 바뀌는 값 (barlines.PULL 과 같음; 12 는 늘임표에서 박을 하나 더 센다)
BASS = 1.5             # 낮은 음이 시작하는 곳에 더하는 무게
HOLD = 0.1             # 이 안(큰 박의 몫)에서 시작하는 음이 없으면 빈 박 (늘임표로 끄는 곳)
TURN = 3.0             # 빈 박 하나를 빼고 마디 첫 박을 옮기는 값


def rolls(notes: list, beats) -> tuple[float, float]:
    """낮은 음의 시작을 3박 = 12칸에 접은 (1.5박 주기, 1박 주기) 세기. 48박 구간마다 재서 가운데값."""
    b = np.asarray(beats, float)
    low = np.percentile([p for _, _, p in notes], LOW_SHARE)
    hits: dict = {}
    for a, _, p in notes:                # 한꺼번에 친 음은 한 번으로
        hits[round(a / 0.03)] = min(hits.get(round(a / 0.03), (999, 0.0)), (p, a))
    x = np.interp([a for p, a in hits.values() if p < low], b, np.arange(len(b)))
    rows = []
    for i in range(0, max(1, len(b) - MIN_BEATS // 2), MIN_BEATS):
        h = np.bincount(np.round(x[(x >= i) & (x < i + MIN_BEATS)] * 4).astype(int) % 12, minlength=12).astype(float)
        if h.sum() >= 12:
            rows.append(strength(h / h.mean()))
    return tuple(float(v) for v in np.median(rows, axis=0)) if rows else (0.0, 0.0)


def _downbeats(big: np.ndarray, e: np.ndarray, notes: list) -> tuple[np.ndarray, int]:
    """큰 박 둘이 한 마디: 어느 쪽이 첫 박인지 마디 첫 박다움(barlines.evidence)으로 고른다. 늘임표에서 추적이 박을 하나 더 세면
    그 뒤가 모두 반 마디 밀리므로, 음이 시작하지 않는 빈 박에서만 박 하나를 빼고 옮길 수 있다. (박, 첫 박이 홀수째인지)"""
    n, step = len(big), float(np.median(np.diff(big)))
    on = np.sort([a for a, _, _ in notes])
    at = np.searchsorted(on, big)
    near = np.minimum(np.abs(on[np.clip(at, 0, len(on) - 1)] - big), np.abs(on[np.clip(at - 1, 0, len(on) - 1)] - big))
    empty = near > HOLD * step
    e = e - e[~empty].mean()
    e[empty] = -1.0                      # 아무 음도 시작하지 않는 박은 마디 첫 박이기 어렵다
    s = np.zeros(2)                      # s[k] = 지금 박이 마디의 k 째 큰 박
    s += (e[0], 0.0)
    back = np.zeros((n, 2), int)         # 0 이어 감, 1 이 빈 박을 뺌
    for i in range(1, n):
        go = s[::-1] + (e[i], 0.0)
        cut = s - TURN if empty[i] and i > 1 else np.full(2, -np.inf)      # 빼면 자리가 그대로 멈춘다
        back[i] = cut > go
        s = np.maximum(go, cut)
    k, drop, first = int(s.argmax()), [], 0
    for i in range(n - 1, 0, -1):
        if back[i, k]:
            drop.append(i)
        else:
            k = 1 - k
    first = k
    out = big.copy()
    for i in drop:                       # 끄는 동안의 남은 빈 박을 다음 소리까지 고르게
        a, b = i - 1, i + 1
        while a > 0 and empty[a]:
            a -= 1
        while b < n - 1 and empty[b]:
            b += 1
        if b < n:
            keep = [j for j in range(a, b + 1) if j not in drop]
            out[keep] = np.linspace(big[a], big[b], len(keep))
    return np.delete(out, drop), first


def fix_rolls(grid, notes: list, audio: str):
    """드럼 없는 독주의 6/8·12/8 (피아노 '아름다운 나라', 2026-12-25): 추적기는 점4분 두 개를 4분 세 개로 잡아 3/4 로 적는다.
    낮은 음이 1박이 아니라 1.5박마다 오면 큰 박을 음의 시작에 맞춰 새로 따라가 6/8 로. 실측(1.5박/1박): 아름다운 나라 6.1/1.0,
    진짜 3/4 짐노페디 9.8/12.0 · maria 10.0/12.0, 4/4 곡들 0.3~3.3/2.7~12."""
    notes = [n[:3] for n in notes]
    if getattr(grid, "compound", False) or grid.num_beats != 3 or len(grid.beats) < MIN_BEATS or len(notes) < 80:
        return grid
    b = np.asarray(grid.beats, float)
    roll, beat = rolls(notes, b[int(grid.origin) % 3:])
    if roll < ROLL or roll < ROLL_OVER * beat:
        return grid
    import librosa
    import barlines
    first = b[int(grid.origin) % 3:]
    big = np.interp(np.arange(0, len(first) - 1, 1.5), np.arange(len(first)), first)
    big = barlines.retrack(notes, big, sub=((1 / 3, THIRD), (2 / 3, THIRD)), pull=EVEN, bass=(np.percentile([p for _, _, p in notes], LOW_SHARE + 10), BASS))
    y, sr = librosa.load(audio, sr=SR)
    big, odd = _downbeats(big, barlines.evidence(y, sr, big, notes), notes)
    return _six_eight(big, odd)


def from_printed(grid, notes: list, signature: str):
    """Resolve quarter/eighth ambiguity using a visible signature AND bass pulse evidence.

    A fast waltz alone is insufficient. Run before quantization so original note
    times, not already rounded durations, are mapped onto the compound grid.
    """
    if signature != "6/8" or grid.compound or grid.num_beats != 3 or len(notes) < 80:
        return grid
    b = np.asarray(grid.beats, float)[int(grid.origin):]
    candidates = []
    for factor in (1, 2):
        q = b[::factor]
        if len(q) < MIN_BEATS:
            continue
        triple, beat = rolls([n[:3] for n in notes], q)
        if triple >= ROLL and triple >= ROLL_OVER * beat:
            candidates.append((triple / max(beat, 0.1), factor, q))
    if not candidates:
        return grid
    _, factor, q = max(candidates, key=lambda x: x[0])
    big = np.interp(np.arange(0, len(q) - 1, 1.5), np.arange(len(q)), q)
    result = _six_eight(big, 0)
    if factor == 2:
        result.source_grid = grid
    result.printed_meter = {"signature": signature, "tracked_subdivision": "eighth" if factor == 2 else "quarter",
                            "quarter_tempo": grid.tempo / factor}
    return result


def fix(grid, stems: str | Path, heard: dict | None = None):
    """셋으로 나뉘는 곡이면 6/8 로 바로잡은 새 grid(박 = 4분음표, 큰 박 두 개에 세 개), 아니면 받은 그대로."""
    heard = _sources(Path(stems)) if heard is None else heard
    if not detect(heard, grid.beats):
        return grid
    big, odd = pulses(heard, 1.5 * float(grid.period))
    if len(big) < 8:
        return grid
    step = float(np.median(np.diff(big)))
    lead = int(big[0] // step)                                   # 앞쪽: 소리 처음까지 고르게 늘린다
    big = np.concatenate([big[0] - step * np.arange(lead, 0, -1), big])
    return _six_eight(big, (odd + lead) % 2)


def _six_eight(big: np.ndarray, odd: int):
    """큰 박(점4분) 시각 → 4분 격자 6/8 grid. odd: 마디 첫 박이 홀수째 큰 박."""
    from score import Grid
    n = (len(big) - 1) * 3 // 2 + 1                              # 4분 자리 = 큰 박 번호 * 1.5
    # 마디 첫 박(큰 박 odd)이 4분 격자에 놓이도록 거기서부터 센다
    k = np.arange(-int(odd * 1.5), n)
    at = odd + k * 2 / 3
    k, at = k[(at >= 0) & (at <= len(big) - 1)], at[(at >= 0) & (at <= len(big) - 1)]
    beats = np.interp(at, np.arange(len(big)), big)
    g = Grid(beats, int(-k[0]) % 3, 3, 0, [])
    g.compound = True
    return g


def move(events: list, old, new) -> list:
    """옛 박자의 틱으로 적힌 음표를 새 박자의 틱으로 (Guitab 이 제 박자로 쓴 기타 TAB)."""
    from score import GRID, TPB
    idx = np.arange(len(old.beats))

    def sec(t):
        x = t / TPB + old.origin
        if x <= 0 or x >= idx[-1]:
            edge = 0 if x <= 0 else int(idx[-1])
            return float(old.beats[edge] + (x - edge) * old.period)
        return float(np.interp(x, idx, old.beats))
    out = []
    for t, length, ps in events:
        a = new.ticks(sec(t))
        out.append((a, max(GRID, new.ticks(sec(t + length)) - a), ps))
    return out
