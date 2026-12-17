"""영상 악보(TAB)로 채보한 결과 → 기타 채보 학습·채점 정답.

영상 악보 모드의 analysis.json 에는 TAB 에서 읽은 음(줄·프렛, sheet.frets)과 악보 박 → 원음 시각 짝(merged.time_map)이
있다. 음(줄·프렛)과 순서는 TAB 을 믿고, 시각은 소리에서 정한다:
  1) 마디 처음·끝 시각 = time_map (박 짝짓기)
  2) 마디 안에서는 TAB 기둥(같은 때 치는 음 묶음)을 순서대로 기타 스템의 어택(onset) 봉우리에 짝짓는다(DP, 순서 유지).
     TAB 리듬을 잘못 읽어도(3/4 를 4/4 로, 기둥 없는 TAB) 순서만 맞으면 시각이 맞는다.
  3) 짝을 못 찾은 기둥의 음은 줄을 모른다(None)로 적는다 — Guitab 학습은 그 음을 가리고(정답도 오답도 아님) 배운다.
박자가 안 맞는 마디(check_bars)는 뺀다. 모델 출력은 쓰지 않는다(채점이 그 모델 쪽으로 기울지 않게).

  python engine/train_labels.py analysis.json --stem guitar_stem.flac --out labels.json
"""
import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np

TUNING = {1: 64, 2: 59, 3: 55, 4: 50, 5: 45, 6: 40}   # 줄 번호(1=높은 E) → 개방현 음
CLEAN_SHARE = 0.999   # 학습 구간: 마디의 기둥을 모두 소리에서 찾음
MIN_SPAN = 4.0       # 학습 구간 최소 길이(초)
SKIP_COL = 0.25      # 기둥을 짝 없이 두는 값 (초 단위 거리와 같은 눈금)
SKIP_PEAK = 0.03     # 봉우리를 건너뛰는 값 (꾸밈음·울림 등 TAB 에 없는 어택)
MAX_DIST = 0.6       # 기대 시각과 이보다 멀면 짝짓지 않음
PITCH_W = 0.4        # 그 음이 소리에 안 보일 때 비용
MIN_SAL = 0.35       # 짝지었어도 그 음 세기가 이보다 약하면 시각을 못 믿음(가림)


class Audio:
    """기타 스템: 어택 봉우리 + 반음 CQT (음 높이별 세기, 모델 없이)."""

    def __init__(self, stem: str):
        import librosa
        y, sr = librosa.load(stem, sr=22050, mono=True)
        self.hop = 256
        self.sr = sr
        env = librosa.onset.onset_strength(y=y, sr=sr, hop_length=self.hop)
        fr = librosa.onset.onset_detect(onset_envelope=env, sr=sr, hop_length=self.hop, backtrack=False,
                                        delta=0.04, wait=2)
        self.peaks = librosa.frames_to_time(fr, sr=sr, hop_length=self.hop)
        c = np.abs(librosa.cqt(y, sr=sr, hop_length=self.hop, fmin=librosa.midi_to_hz(36), n_bins=60))
        c = librosa.amplitude_to_db(c, ref=np.max)
        self.cqt = np.clip((c + 60) / 60, 0, 1)          # 0~1, 음 36~95

    def salience(self, t: float, pitches: list[int]) -> float:
        """그 음들이 이 어택에서 새로 울렸나 (0~1): 어택 뒤(0.02~0.10초) 세기 - 앞(0.08~0.01초 전) 세기.
        앞 음이 계속 울리는 것(긴 베이스 등)은 새 어택으로 치지 않는다."""
        f = lambda x: int(x * self.sr / self.hop)   # noqa: E731
        post = self.cqt[:, f(t + 0.02):max(f(t + 0.02) + 1, f(t + 0.10))]
        pre = self.cqt[:, max(0, f(t - 0.08)):max(1, f(t - 0.01))]
        if post.size == 0 or pre.size == 0:
            return 0.0
        rise = np.clip(post.mean(axis=1) - pre.mean(axis=1), 0, None)
        top = np.sort(rise)[-4:].mean() + 1e-6
        got = [rise[p - 36] for p in pitches if 36 <= p < 96]
        return float(min(1.0, np.mean(got) / top)) if got else 0.0


def align(expect: list[float], pitches: list[list[int]], peaks: np.ndarray, audio: "Audio | None" = None):
    """순서를 지키며 기둥 i 를 봉우리 j 에 짝짓기 (편집 거리식 DP). 비용 = 시각 차이 + 그 음이 안 들림.
    짝 없으면 None."""
    n, m = len(expect), len(peaks)
    D = np.full((n + 1, m + 1), np.inf)
    D[0, :] = np.arange(m + 1) * SKIP_PEAK
    back = np.zeros((n + 1, m + 1), np.int8)
    sal = np.zeros((n, m))
    if audio is not None:
        for i in range(n):
            for j in range(m):
                if abs(expect[i] - peaks[j]) <= MAX_DIST:
                    sal[i, j] = audio.salience(float(peaks[j]), pitches[i])
    for i in range(1, n + 1):
        D[i, 0] = i * SKIP_COL
        back[i, 0] = 1
        for j in range(1, m + 1):
            d = abs(expect[i - 1] - peaks[j - 1])
            c = 0.5 * d + (PITCH_W * (1.0 - sal[i - 1, j - 1]) if audio is not None else 0.5 * d)
            opts = (D[i - 1, j - 1] + (c if d <= MAX_DIST else np.inf), D[i - 1, j] + SKIP_COL, D[i, j - 1] + SKIP_PEAK)
            k = int(np.argmin(opts))
            D[i, j], back[i, j] = opts[k], k
    out: list[float | None] = [None] * n
    i, j = n, m
    while i > 0:
        k = back[i, j] if j > 0 else 1
        if k == 0:
            ok = audio is None or sal[i - 1, j - 1] >= MIN_SAL
            out[i - 1] = float(peaks[j - 1]) if ok else None
            i, j = i - 1, j - 1
        elif k == 1:
            i -= 1
        else:
            j -= 1
    return out


def labels(an: dict, stem: str | None = None) -> dict:
    sheet = an.get("sheet") or {}
    tmap = (an.get("merged") or {}).get("time_map") or []
    if len(tmap) < 8:
        raise ValueError("time_map 없음 (소리와 합치지 못한 곡)")
    xs = np.array([t for t, _ in tmap], float)
    ys = np.array([s for _, s in tmap], float)

    def sec(tick: float) -> float:
        return float(np.interp(tick, xs, ys))
    measure = int(an["grid"]["num_beats"]) * 960
    skip = set(sheet.get("check_bars") or [])
    bars = defaultdict(list)
    for t, l, frets, bar in sheet.get("frets") or []:
        if bar not in skip and xs[0] <= t <= xs[-1]:
            bars[bar].append((t, l, frets))
    audio = Audio(stem) if stem else None
    peaks = audio.peaks if audio else None
    notes, matched, total = [], 0, 0
    spans = []                                   # 마디마다 [시작, 끝, 맞춘 비율]
    for bar, evs in sorted(bars.items()):
        a = (bar - 1) * measure
        ta, tb = sec(a), sec(a + measure)
        cols = sorted({t for t, _, _ in evs})
        col_p = {t: sorted({TUNING[s] + f for tt, _, fr in evs if tt == t for s, f in fr}) for t in cols}
        frac = {t: (t - a) / measure for t in cols}
        expect = [ta + frac[t] * (tb - ta) for t in cols]
        if peaks is not None:
            pk = peaks[(peaks >= ta - 0.15) & (peaks <= tb + 0.15)]
            got = align(expect, [col_p[t] for t in cols], pk, audio)
        else:
            got = expect
        when = dict(zip(cols, got))
        spans.append([ta, tb, sum(g is not None for g in got) / max(len(got), 1)])
        for t, l, frets in evs:
            on = when[t]
            total += 1
            dur = max(0.08, sec(t + l) - sec(t))
            if on is None:                       # 소리에서 못 찾음: 기대 시각에 두되 줄 모름(가림)
                e = ta + frac[t] * (tb - ta)
                for s, f in frets:
                    notes.append([round(e, 4), round(e + dur, 4), None, int(f)])
                continue
            matched += 1
            for s, f in sorted(set(map(tuple, frets))):
                notes.append([round(on, 4), round(on + dur, 4), int(s), int(f)])
    notes.sort(key=lambda n: n[0])
    known = [n for n in notes if n[2] is not None]
    # 학습용 구간: 모든 기둥을 소리에서 찾은 마디가 이어진 곳만 (빈 정답 = "음 없음"으로 배우지 않게)
    keep, cur = [], None
    for ta, tb, share in spans:
        if share >= CLEAN_SHARE and cur and ta - cur[1] < 0.3:
            cur[1] = tb
        elif share >= CLEAN_SHARE:
            cur = [ta, tb]; keep.append(cur)
        else:
            cur = None
    keep = [[round(a, 3), round(b, 3)] for a, b in keep if b - a >= MIN_SPAN]
    return {"notes": notes, "train_spans": keep, "bars": len(bars), "matched_share": round(matched / max(total, 1), 3),
            "known_notes": len(known), "span": [round(notes[0][0], 2), round(notes[-1][1], 2)] if notes else None}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("analysis")
    ap.add_argument("--stem", default=None, help="기타 스템(또는 기타 독주 원음): 어택으로 시각 맞춤")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    res = labels(json.loads(Path(a.analysis).read_text(encoding="utf-8")), a.stem)
    Path(a.out).write_text(json.dumps(res), encoding="utf-8")
    print(f"{len(res['notes'])} notes ({res['known_notes']} timed), {res['bars']} bars, "
          f"matched {res['matched_share']:.0%}, span {res['span']}, "
          f"train {sum(b - a for a, b in res['train_spans']):.0f}s in {len(res['train_spans'])} spans")


if __name__ == "__main__":
    main()
