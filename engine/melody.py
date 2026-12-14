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
