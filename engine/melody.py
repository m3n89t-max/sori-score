"""Clean vocal transcription into a singable / playable melody line.

1. drop notes where the vocal stem is near silent (accompaniment bleeding into the vocal stem)
2. fix octave slips against the local melody contour, drop notes that still jump far away
3. keep one note at a time (the highest), snapped to the shared 16th grid
4. choose an octave shift so the melody sits above the accompaniment
"""
from __future__ import annotations

import numpy as np

GRID = 240


def vocal_notes(wav: str, quiet_db: float = -35.0):
    import librosa
    from basic_pitch.inference import predict
    _, _, notes = predict(wav)
    y, sr = librosa.load(wav, sr=22050, mono=True)
    hop = 512
    rms = librosa.feature.rms(y=y, hop_length=hop)[0]
    db = librosa.amplitude_to_db(rms, ref=rms.max())
    fr = lambda t: min(int(t * sr / hop), len(db) - 1)  # noqa: E731
    kept = []
    for start, end, pitch, amp, _ in notes:
        a, b = fr(start), max(fr(end), fr(start) + 1)
        if db[a:b].mean() >= quiet_db:
            kept.append([float(start), float(end), int(pitch), float(amp)])
    kept.sort(key=lambda n: n[0])
    return kept, len(notes) - len(kept)


ISLAND_GAP = 6.0       # 초: 이만큼 떨어지면 다른 덩어리
SUNG_VOICED = 0.15     # 덩어리의 pYIN 유성 확률 평균. 노래 0.3~0.7, 말소리·환호·휘파람 0.01~0.12 ('Hotel California' 라이브)
SPECK = (3, 10.0, -12.0)   # 음 몇 개뿐이고 노래에서 몇 초 넘게 떨어졌고 노래보다 이만큼(dB) 작으면 다른 악기에서 샌 소리


def drop_unsung(notes, wav: str):
    """노래가 이어지는 가장 큰 덩어리에서 멀리 떨어진 음 덩어리 가운데 노래가 아닌 것(전주의 말소리, 끝의 환호, 샌 악기 소리)을 뺀다.
    노래 안이나 바로 옆의 흐린 구절(여럿이 부르는 후렴 화음)은 안 건드린다. (남은 음, 뺀 음 수)"""
    import librosa
    isles: list[list] = []
    end = -1e9
    for n in sorted(notes, key=lambda n: n[0]):
        if n[0] - end > ISLAND_GAP:
            isles.append([])
        isles[-1].append(n)
        end = max(end, n[1])
    if len(isles) < 2:
        return notes, 0
    sr, hop = 16000, 320
    y, _ = librosa.load(wav, sr=sr, mono=True)
    rms = librosa.feature.rms(y=y, frame_length=2048, hop_length=hop)[0]
    loud = float(np.percentile(rms, 95)) + 1e-9
    span = lambda g: (g[0][0], max(n[1] for n in g))                          # noqa: E731
    main = max(isles, key=len)
    keep = []
    for g in isles:
        a, b = span(g)
        if g is not main:
            _, _, prob = librosa.pyin(y[int(max(0, a - 0.2) * sr):int((b + 0.2) * sr)], sr=sr, fmin=65, fmax=1100,
                                      frame_length=2048, hop_length=hop)
            at = lambda t: int((t - max(0, a - 0.2)) * sr / hop)              # noqa: E731
            voiced = np.mean([prob[at(n[0]):max(at(n[1]), at(n[0]) + 2)].mean() for n in g])
            level = np.mean([20 * np.log10(rms[int(n[0] * sr / hop):max(int(n[1] * sr / hop), int(n[0] * sr / hop) + 2)].mean() / loud + 1e-9)
                             for n in g])
            away = max(span(main)[0] - b, a - span(main)[1])
            if voiced < SUNG_VOICED or (len(g) <= SPECK[0] and away > SPECK[1] and level < SPECK[2]):
                continue
        keep += g
    return keep, len(notes) - len(keep)


def fix_octaves(notes, window: int = 8, slip: int = 7, outlier: int = 9):
    if not notes:
        return notes, 0, 0
    pitches = np.array([n[2] for n in notes], float)
    moved = dropped = 0
    out = []
    for i, n in enumerate(notes):
        lo, hi = max(0, i - window), min(len(notes), i + window + 1)
        med = float(np.median(np.delete(pitches[lo:hi], i - lo)) if hi - lo > 1 else pitches[i])
        p = n[2]
        while p - med > slip:
            p -= 12
            moved += 1
        while med - p > slip:
            p += 12
            moved += 1
        if abs(p - med) > outlier:
            dropped += 1
            continue
        out.append([n[0], n[1], p, n[3]])
    return out, moved, dropped


def to_line(notes, grid, min_len: int = GRID):
    """Monophonic line on the grid: (tick, length, [pitch]) events, highest note wins on overlap."""
    cells = {}
    for start, end, pitch, amp in notes:
        t0, t1 = grid.ticks(start), grid.ticks(end)
        t1 = max(t1, t0 + min_len)
        for t in range(t0, t1, GRID):
            cur = cells.get(t)
            if cur is None or pitch > cur[0] or (pitch == cur[0] and amp > cur[1]):
                cells[t] = (pitch, amp, t == t0)
    ev, run = [], None
    for t in sorted(cells):
        p, _, onset = cells[t]
        if run and run[2] == p and run[0] + run[1] == t and not onset:
            run[1] += GRID
        else:
            if run:
                ev.append((run[0], run[1], [run[2]]))
            run = [t, GRID, p]
    if run:
        ev.append((run[0], run[1], [run[2]]))
    # drop lone 16ths that sit between rests (usually consonant noise)
    clean = []
    for i, (t, length, ps) in enumerate(ev):
        prev_gap = t - (ev[i - 1][0] + ev[i - 1][1]) if i else GRID
        next_gap = (ev[i + 1][0] - (t + length)) if i + 1 < len(ev) else GRID
        if length <= GRID and prev_gap >= 2 * GRID and next_gap >= 2 * GRID:
            continue
        clean.append((t, length, ps))
    return clean


def melody_shift(melody, accomp, top_limit: int, target: int = 72) -> int:
    """0, 12 or 24 semitones: lift the melody above the accompaniment's upper voice without leaving the range."""
    if not melody:
        return 0
    mel = np.array([e[2][0] for e in melody])
    acc_top = np.percentile([max(e[2]) for e in accomp], 75) if accomp else 60
    best, best_score = 0, None
    for k in (0, 12, 24):
        m = mel + k
        over = np.mean(m > top_limit)              # share of notes that must be folded back down
        under = np.mean(m <= acc_top)              # share still buried in the accompaniment
        score = abs(np.median(m) - target) / 12 + 3 * over + 2 * under
        if best_score is None or score < best_score:
            best, best_score = k, score
    return best


VOICE_LOW = 62         # 노래의 가운데 높이가 이보다 낮으면 높은음자리표에 덧줄이 많다 → 한 옥타브 올려 적는다 (아래 8)


def voice_shift(melody) -> int:
    """총보의 노래 보표: 들린 높이 그대로, 낮은 노래만 한 옥타브 위로 적는다. 반주와 겹치는지는 보지 않는다(보표가 따로다).
    전에는 melody_shift 로 올린 뒤 C6 을 넘는 음만 하나씩 내려, 후렴의 가장 높은 음들이 갑자기 한 옥타브 아래로 떨어졌다
    ('거짓뿐인 진실' 366음 중 24음, 보컬 높이와 맞는 정도 89→83%)."""
    return 12 if melody and np.median([e[2][0] for e in melody]) < VOICE_LOW else 0


def apply_shift(melody, k: int, top_limit: int, low_limit: int):
    out = []
    for t, length, ps in melody:
        p = ps[0] + k
        while p > top_limit:
            p -= 12
        while p < low_limit:
            p += 12
        out.append((t, length, [p]))
    return out
