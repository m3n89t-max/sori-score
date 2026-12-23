"""기타 이음줄 (2026-12-22, 사용자: "기타의 끄는 음이나 슬라이드 음 같은 이음줄이 전혀 없네").

해머링(h)·풀링(p)·슬라이드(s)는 같은 줄에서 왼손만으로 음을 바꾸는 소리다. 소리에서의 근거:
  ① 새 음이 시작되는데 줄을 튕긴 소리(2~8 kHz 의 짧은 잡음)가 약하다 — 곡의 음 시작 가운데값의 WEAK 배 미만
  ② 같은 순간 앞 음이 끊긴다 — 같은 줄이라 앞 음이 더 울릴 수 없다 (다른 줄을 튕기면 앞 음은 계속 울린다)
  ③ 새 음이 분명히 생긴다 (RISE) — 잡음·울림 변화를 음 시작으로 잘못 보지 않게
  ④ 앞 음과 MAX_STEP 반음 안 (해머링·풀링은 손가락 폭 안), 앞 음이 새 음까지 이어져 있음 (쉼 없음)
  슬라이드는 그 사이 반음들이 차례로 잠깐씩 울린다 (SLIDE_MAX 반음까지).
음표 목록에는 넣지 않고(마디 속 음 번호가 안 흔들리게) analysis `legato` [[앞 음 틱, 새 음 틱, 앞 음, 새 음, 'h'|'p'|'s']] 로 두었다가
악보를 쓸 때 기타 보표에 이음줄(해머링·풀링)·글리산도 선(슬라이드)으로 얹는다 (`mark`). 원곡 충실만.
사용자 확인 (2026-12-22, '살아있다는 느낌'): 찾은 3·12·60마디 모두 실제 이어지는 음 — 다만 종류는 12마디 슬라이드(우리 해머링),
60마디 "길게 끄는 음"(우리 미끄럼 0.01초로 못 가림). 그래서 H·P 글자는 쓰지 않고 이음줄만, 선은 근거가 뚜렷할 때만.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

SR, HOP = 22050, 220          # 10 ms
LOW = 28                      # CQT 첫 음 (E1)
BINS = 84
SEARCH = 15                   # 양자화된 음 시작 ±150 ms 안에서 실제 시작을 찾는다
WEAK = 0.5                    # 튕긴 소리 / 곡의 가운데값
RISE = 0.6                    # 새 음 세기 오름 (log) — 반음 하나 해머링은 둘레 칸이 함께 울려 작게 보인다
DROP = -0.4                   # 앞 음 세기 바뀜 (log, 음수 = 줄어듦)
MAX_STEP = 5
SLIDE_MAX = 12
SLIDE_SHARE = 0.5             # 사이 반음 가운데 잠깐 울린 것의 몫
MIN_NOTES = 12                # 홑음이 이만큼은 있어야 잰다
GLIDE = 0.045                 # 앞 음에서 새 음까지 높이가 미끄러진 시간(초) — 이보다 길면 슬라이드 ('살아있다는 느낌' 12마디 시↔도:
                              # 80 ms 동안 47.7→47.5→47.4→47.1, 해머링 도→레는 20 ms 안에 건너뜀). 반음 하나 슬라이드는 사이 음이 없어 이것으로만 안다


def _features(y: np.ndarray):
    import librosa
    C = np.abs(librosa.cqt(y, sr=SR, hop_length=HOP, fmin=librosa.midi_to_hz(LOW), n_bins=BINS, bins_per_octave=12))
    C = np.log1p(C * 100)
    S = np.abs(librosa.stft(y, n_fft=1024, hop_length=HOP)).astype(np.float32)
    f = librosa.fft_frequencies(sr=SR, n_fft=1024)
    n = min(C.shape[1], S.shape[1])
    return C[:, :n], (S[:, :n], f)


def _harm(f, p: int) -> np.ndarray:
    f0 = 440 * 2 ** ((p - 69) / 12)
    h = np.round(f / f0)
    return (h >= 1) & (np.abs(f / (h * f0) - 1) < 0.03)


def _attack(flux, on: int, a: int, b: int) -> float:
    """튕긴 잡음 / 새 음 크기: 음 시작 ±30 ms 에 1.5~9 kHz 의 배음 아닌 자리가 갑자기 커진 양을 새 음 배음 크기로 나눈다.
    앞 음·새 음의 배음 자리는 뺀다 (해머링으로 높이만 바뀌어도 배음 자리가 옮겨 가며 커지므로)."""
    S, f = flux
    keep = (f > 1500) & (f < 9000) & ~_harm(f, a) & ~_harm(f, b)
    if on < 4 or on + 8 >= S.shape[1] or not keep.any():
        return 0.0
    w = S[keep, on - 4:on + 4]
    burst = float(np.maximum(0, np.diff(w, axis=1)).sum(axis=0).max())
    tone = float(S[_harm(f, b) & (f < 5000), on + 2:on + 8].sum(axis=0).mean()) + 1e-6
    return burst / tone


def _sal(C, p: int) -> np.ndarray:
    b = p - LOW
    if b < 0 or b >= BINS:
        return np.zeros(C.shape[1])
    return C[b] + 0.5 * C[b + 12] if b + 12 < BINS else C[b]


def _seconds(an: dict):
    beats = np.asarray(an["grid"]["beats"], float)
    org, tpb = an["grid"]["origin"], an["tpb"]
    idx = np.arange(len(beats))

    def sec(t: int) -> float:
        b = t / tpb + org
        if b < 0:
            return float(beats[0] + b * (beats[1] - beats[0]))
        if b > len(beats) - 1:
            return float(beats[-1] + (b - len(beats) + 1) * (beats[-1] - beats[-2]))
        return float(np.interp(b, idx, beats))
    return sec


def detect(y: np.ndarray, events: list, sec) -> list[list]:
    """events: 기타 [[틱, 길이, [음…]]], sec: 틱 → 초. 홑음으로 시작하는 음 가운데 이음줄로 이어진 것."""
    return decide(measure(y, events, sec), _strings(events))


def _glide(y: np.ndarray, at: float, a: int, b: int) -> float:
    """앞 음 a 에서 새 음 b 로 높이가 옮겨 간 시간(초). 2~5배음 둘레의 가장 센 주파수(포물선 보간)를 5 ms 마다 따라가
    a→b 사이 몫 u 로 바꾼 뒤, 새 음에 닿은 때(u ≥ 0.85)와 그 전 마지막으로 앞 음 쪽(u ≤ 0.3)이던 때의 차."""
    import librosa
    i0, i1 = int((at - 0.3) * SR), int((at + 0.2) * SR)
    if i0 < 0 or i1 > len(y):
        return 0.0
    hop, nfft = 110, 4096
    S = np.abs(librosa.stft(y[i0:i1], n_fft=nfft, hop_length=hop))
    f = librosa.fft_frequencies(sr=SR, n_fft=nfft)
    fa, fb = 440 * 2 ** ((a - 69) / 12), 440 * 2 ** ((b - 69) / 12)
    u = []
    for k in range(S.shape[1]):
        w = num = 0.0
        for h in (2, 3, 4, 5):
            idx = np.where((f >= min(fa, fb) * h * 0.97) & (f <= max(fa, fb) * h * 1.03))[0]
            if len(idx) == 0:
                continue
            j = idx[np.argmax(S[idx, k])]
            if not 0 < j < len(f) - 1:
                continue
            al, be, ga = np.log(S[j - 1:j + 2, k] + 1e-9)
            d = al - 2 * be + ga
            fr = (j + (0.5 * (al - ga) / d if d else 0.0)) * SR / nfft / h
            m = 69 + 12 * np.log2(max(fr, 1.0) / 440)
            w += S[j, k]
            num += S[j, k] * m
        u.append((num / w - a) / (b - a) if w else np.nan)
    u = np.array(u)
    mid = int(0.3 * SR / hop)                    # 찾은 음 시작
    reach = int(0.15 * SR / hop)
    for lo in range(min(len(u) - 2, mid + reach), -1, -1):    # 음 시작 둘레에서 마지막으로 앞 음 쪽이던 때
        if u[lo] <= 0.3:
            hi = next((k for k in range(lo + 1, len(u)) if u[k] >= 0.85), None)
            if hi is not None and hi * hop / SR <= 0.5:
                return (hi - lo - 1) * hop / SR
    return 0.0


def _over(C, p: int) -> np.ndarray:
    """2·3배음 칸 — 낮은 기본음 칸보다 시간 번짐이 짧아 미끄러지는 높이를 따라가기 좋다."""
    rows = [C[q - LOW] for q in (p + 12, p + 19) if 0 <= q - LOW < BINS]
    return np.sum(rows, axis=0) if rows else np.zeros(C.shape[1])


def _passes(C, a: int, b: int, between: list[int], on: int) -> int:
    """새 음 직전(250 ms)에 사이 반음이 차례로 '가장 센 높이'가 된 수 (슬라이드). 해머링·풀링은 a 에서 b 로 바로 건너뛴다."""
    if not between:
        return 0
    span = list(range(min(a, b), max(a, b) + 1))
    M = np.stack([_over(C, q)[max(0, on - 25):on + 3] for q in span])
    top = [span[i] for i in np.argmax(M, axis=0)]
    first = []
    for q in between:
        hits = [i for i in range(len(top) - 1) if top[i] == q and top[i + 1] == q]   # 두 칸(20 ms) 넘게
        if hits:
            first.append(hits[0])
    if any(y < x for x, y in zip(first, first[1:])):    # 차례가 거꾸로면 슬라이드가 아니다
        return 0
    return len(first)


def measure(y: np.ndarray, events: list, sec) -> list[tuple]:
    """이음줄 후보(홑음, 앞 음과 이어짐)마다 (앞 틱, 틱, 앞 음, 음, 오름, 앞 음 바뀜, 튕김, 사이 반음 울림 수, 사이 반음 수, 미끄러진 초)."""
    C, flux = _features(y)
    n = min(C.shape[1], flux[0].shape[1])
    ev = sorted((int(t), int(l), sorted(ps)) for t, l, ps in events)
    cand = []
    for k in range(1, len(ev)):
        t, _, ps = ev[k]
        tp, lp, pp = ev[k - 1]
        if len(ps) != 1 or tp + lp < t - 60:        # 홑음, 앞 음이 새 음까지 이어져 있어야
            continue
        b = ps[0]
        a = min(pp, key=lambda q: abs(q - b))
        if a == b or abs(a - b) > SLIDE_MAX:
            continue
        fi = int(sec(t) * SR / HOP)
        lo, hi = max(12, fi - SEARCH), min(n - 12, fi + SEARCH)
        if hi <= lo:
            continue
        sb, sa = _sal(C, b), _sal(C, a)
        on = lo + int(np.argmax(np.diff(sb[lo - 1:hi + 1])))
        rise = sb[on + 2:on + 8].mean() - sb[on - 8:on - 2].mean()
        drop = sa[on + 3:on + 10].mean() - sa[on - 8:on - 1].mean()
        att = _attack(flux, on, a, b)
        between = list(range(a + 1, b)) if b > a else list(range(a - 1, b, -1))   # 앞 음 → 새 음 차례
        lit = _passes(C, a, b, between, on)
        glide = _glide(y, on * HOP / SR, a, b)
        cand.append((t, tp, a, b, float(rise), float(drop), att, lit, len(between), glide))
    return cand


CLEAN = 0.1                   # 튕긴 소리가 이보다 작으면 우리 TAB 이 다른 줄이라도 이음줄 (운지가 다르게 정해졌을 뿐)
SLID, SLID_DROP = 0.03, -0.2   # 튕긴 소리가 커도 슬라이드로 보는 근거: 사이 반음이 모두 차례로 울림 + 이만큼 미끄러짐 + 앞 음이 줄어듦


def _strings(events: list) -> dict[int, dict[int, int]]:
    """{틱: {음: 우리 TAB 의 줄}}"""
    import fretted
    st = fretted.guitar_strings()
    return {t: {st[s - 1] + k: s for s, k in q} for t, _, q in fretted.fret_events(events, "faithful", st)}


def decide(cand: list[tuple], strings: dict | None = None) -> list[list]:
    """strings: _strings. 'O Holy Night'(영상 TAB 정답): 아르페지오에서 옆 줄로 넘어간 음을 이음줄로 잘못 본 것 6곳 가운데 4곳이
    다른 줄 + 튕긴 소리 0.3 이상, 진짜 슬라이드(미→솔 등)는 튕긴 소리가 커서 모두 놓쳤었다."""
    singles = [c[6] for c in cand]
    if len(singles) < MIN_NOTES:
        return []
    ref = float(np.median(singles)) or 1.0
    out = []
    for t, tp, a, b, rise, drop, att, lit, nb, glide in cand:
        line = (strings or {}).get(tp, {}).get(a)
        same = line is not None and line == strings.get(t, {}).get(b)
        if same and nb >= 1 and lit == nb and glide >= SLID and drop <= SLID_DROP:
            out.append([tp, t, a, b, "s"])
            continue
        if att >= WEAK * ref or rise < RISE or drop > DROP:
            continue
        if strings and not same and att >= CLEAN * ref:
            continue
        slide = (nb >= 1 and lit >= max(1, SLIDE_SHARE * nb)) or glide >= GLIDE
        if slide:
            out.append([tp, t, a, b, "s"])
        elif abs(b - a) <= MAX_STEP:
            out.append([tp, t, a, b, "h" if b > a else "p"])
    return out


def find(an: dict, stems: str | Path) -> list[list]:
    """analysis 의 기타 음표(원곡 충실) 위에. 기타가 없거나 스템이 없으면 빈 목록."""
    import librosa
    stems = Path(stems)
    src = next((stems / f"guitar{x}" for x in (".wav", ".mp3", ".flac") if (stems / f"guitar{x}").exists()), None)
    events = ((an.get("guitar") or {}).get("faithful")) or []
    if "guitar" not in (an.get("sources") or ()) or src is None or not events or len(an["grid"]["beats"]) < 8:
        return []
    y, _ = librosa.load(str(src), sr=SR, mono=True)
    return detect(y, events, _seconds(an))


def ticks(an: dict, off: int, level: str) -> list[tuple]:
    """악보 좌표(마디 1 = 틱 0)로. 쉬운 버전은 반주를 새로 써서 넣지 않는다."""
    if level != "faithful":
        return []
    return [(int(a) + off, int(b) + off, int(p), int(q), k) for a, b, p, q, k in an.get("legato") or [] if a + off >= 0]


def mark(part, pairs: list[tuple], tpb: int = 960, reach: int = 120) -> int:
    """music21 파트(마디로 나뉜 뒤)에 이음줄·글리산도. 같은 높이 음을 그 자리 ±reach 틱에서 찾는다. 붙인 수."""
    from music21 import chord, spanner
    if not pairs:
        return 0
    notes = []
    for n in part.recurse().notes:
        t = int(round(float(n.getOffsetInHierarchy(part)) * tpb))
        if n.tie is not None and n.tie.type in ("stop", "continue"):
            continue                                 # 붙임줄로 이어진 뒷부분은 음 시작이 아니다
        for x in (n.notes if isinstance(n, chord.Chord) else [n]):
            notes.append((t, x.pitch.midi, n))

    def at(t, p):
        hit = [(abs(u - t), u, n) for u, q, n in notes if q == p and abs(u - t) <= reach]
        return min(hit, key=lambda h: h[0])[1:] if hit else None
    done = 0
    for tf, tt, a, b, kind in pairs:
        s_, d_ = at(tf, a), at(tt, b)
        if s_ is None or d_ is None or s_[0] >= d_[0]:
            continue
        src, dst = s_[1], d_[1]
        if kind == "s" and not isinstance(src, chord.Chord) and not isinstance(dst, chord.Chord):
            # 슬라이드 선은 홑음끼리만: 화음에 붙이면 TAB 에서 맨 아래 줄부터 그어지고, 화음 속 한 음에 붙인 줄은
            # music21 이 MusicXML 에 쓰지 못한다 → 화음이 낀 슬라이드는 이음줄로
            sp = spanner.Glissando(src, dst)
            sp.lineType, sp.slideType = "solid", "continuous"
        else:
            sp = spanner.Slur(src, dst)
        part.insert(0, sp)
        done += 1
    return done
