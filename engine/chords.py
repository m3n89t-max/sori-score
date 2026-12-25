"""Chord extraction (2-2): find the chord progression first, then use it to clean up the transcription.

How it works (no extra model, only librosa):
1. Sum the harmonic stems (guitar, piano, other, bass — not vocals or drums) and take a CQT chroma.
2. Average the chroma over each beat of the shared beat grid (the same grid every part is written on).
3. Score every beat against 24 major/minor triad templates, plus the bass stem's lowest pitch class as a root hint
   and a small bonus for chords that belong to the detected key.
4. Viterbi smoothing so the chord does not flicker beat to beat, then merge equal beats into segments.

The result is a list of Segment(tick, length, root_pc, quality) on the grid's tick scale (score.TPB per beat), so
score.py / ensemble.py can print chord symbols and snap stray notes to chord tones.

    python engine/chords.py --stems stems/            # prints the progression (needs stems/beat_grid.json)
"""
from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass
from pathlib import Path

import librosa
import numpy as np

SR = 22050
HOP = 512
NAMES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NAMES_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
QUALITY_STEPS = {"maj": (0, 4, 7), "min": (0, 3, 7)}
HARMONIC_STEMS = ("guitar", "piano", "other", "bass")

# Krumhansl-Kessler key profiles (major / minor), index 0 = tonic
KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class Segment:
    tick: int          # start, grid ticks
    length: int        # grid ticks
    root: int          # pitch class 0..11, -1 = no chord
    quality: str       # "maj" / "min" / "N"
    name: str = ""     # full name from an uploaded chord sheet ("G7", "C/E", "F#m7"), shown instead of label()

    @property
    def pcs(self) -> set[int]:
        if self.root < 0:
            return set()
        steps = set(QUALITY_STEPS[self.quality])
        tail = re.sub(r"/.*$", "", self.name or "")[1:].lstrip("#b")
        if tail.startswith("maj7"):
            steps.add(11)
        elif "7b5" in tail or "7-5" in tail:
            steps |= {6, 10}
        elif "7" in tail or "9" in tail:
            steps.add(10)
        return {(self.root + s) % 12 for s in steps}

    def label(self, flats: bool = False) -> str:
        if self.root < 0:
            return "N.C."
        if self.name:
            return self.name
        name = (NAMES_FLAT if flats else NAMES_SHARP)[self.root]
        return name + ("m" if self.quality == "min" else "")


@dataclass
class Key:
    tonic: int
    mode: str  # "major" / "minor"

    @property
    def scale(self) -> set[int]:
        steps = (0, 2, 4, 5, 7, 9, 11) if self.mode == "major" else (0, 2, 3, 5, 7, 8, 10)
        return {(self.tonic + s) % 12 for s in steps}

    @property
    def flats(self) -> bool:
        """Spell chord roots with flats in flat keys (F, Bb, Eb ... / Dm, Gm, Cm ...)."""
        major_tonic = self.tonic if self.mode == "major" else (self.tonic + 3) % 12
        return major_tonic in (5, 10, 3, 8, 1, 6)

    def m21(self):
        """music21 조. 내림표 조는 내림표 이름으로 (Bb 장조를 A# 장조로 만들면 조표가 올림표 10개가 된다)."""
        from music21 import key as m21key
        return m21key.Key((NAMES_FLAT if self.flats else NAMES_SHARP)[self.tonic].replace("b", "-"), self.mode)

    def __str__(self) -> str:
        return f"{(NAMES_FLAT if self.flats else NAMES_SHARP)[self.tonic]} {self.mode}"


BASS_ONLY_BELOW = 0.05
BASS_QUIET = 0.05        # 베이스 스템이 나머지의 이만큼도 안 되면(독주) 근음 힌트는 나머지 소리의 낮은 음역에서   # the other harmonic stems under this fraction of the bass energy: chroma from the bass too


def _load_mix(stems: Path) -> tuple[np.ndarray, np.ndarray | None]:
    """Harmonic mix (without vocals/drums) and the bass stem alone (for the root hint).

    The bass is left out of the chroma mix: it plays roots and fifths, rarely the third, and in a bass-heavy mix
    it drowned the chord's third so every minor chord read as major (MR '그 겨울의 찻집' vs its score: root+quality
    41% -> 84%). It still counts through the root hint (bass_pc). Only when the rest is almost silent is it used."""
    mix, bass = None, None
    for name in HARMONIC_STEMS:
        f = next((p for p in (stems / f"{name}.wav", stems / f"{name}.mp3") if p.exists()), None)
        if f is None:
            continue
        y, _ = librosa.load(str(f), sr=SR, mono=True)
        if name == "bass":
            bass = y
            continue
        mix = y if mix is None else (mix[: len(y)] + y[: len(mix)])
    if bass is not None and (mix is None or float(np.mean(mix ** 2)) < BASS_ONLY_BELOW * float(np.mean(bass ** 2))):
        mix = bass if mix is None else (mix[: len(bass)] + bass[: len(mix)])
    if mix is None:
        raise FileNotFoundError(f"no harmonic stems in {stems}")
    return mix, bass


def _per_beat(feat: np.ndarray, starts: np.ndarray, agg=np.median) -> np.ndarray:
    """One column per beat: frames [start_i, start_{i+1}) aggregated (the last beat gets a median-length span)."""
    n = feat.shape[1]
    span = int(np.median(np.diff(starts))) if len(starts) > 1 else n
    ends = np.append(starts[1:], starts[-1] + span)
    cols = []
    for a, b in zip(starts, ends):
        a, b = int(np.clip(a, 0, n - 1)), int(np.clip(b, 1, n))
        cols.append(agg(feat[:, a:max(b, a + 1)], axis=1))
    return np.stack(cols, axis=1)


def detect_key(chroma_beats: np.ndarray) -> Key:
    prof = chroma_beats.sum(axis=1)
    best, key = -np.inf, Key(0, "major")
    for tonic in range(12):
        for mode, kk in (("major", KK_MAJOR), ("minor", KK_MINOR)):
            r = np.corrcoef(prof, np.roll(kk, tonic))[0, 1]
            if r > best:
                best, key = r, Key(tonic, mode)
    return key


def _templates() -> tuple[np.ndarray, list[tuple[int, str]]]:
    rows, labels = [], []
    for quality, steps in QUALITY_STEPS.items():
        for root in range(12):
            t = np.zeros(12)
            for i, s in enumerate(steps):
                t[(root + s) % 12] = 1.0 if i else 1.2   # root slightly heavier
            rows.append(t / np.linalg.norm(t))
            labels.append((root, quality))
    return np.array(rows), labels


def extract(stems: str | Path, beats_sec, origin: int, tpb: int, ticks_of=None, stay: float = 0.85,
            beats_per_bar=4, notes=None) -> tuple[list[Segment], Key]:
    """Chord segments on the beat grid.

    notes: 채보한 반주 이벤트 (기타·피아노) — 소리의 음 성분에 근거로 더한다 (add_notes).

    beats_sec: beat times (seconds) of the grid, origin: grid index of tick 0 (as score.Grid.origin),
    tpb: ticks per beat, ticks_of: optional seconds->ticks function (score.Grid.ticks); default uses beat index.
    """
    stems = Path(stems)
    beats_sec = np.asarray(beats_sec, float)
    mix, bass = _load_mix(stems)
    # harmonic part only: drum leakage and strums smear the chroma otherwise
    mix = librosa.effects.harmonic(mix, margin=2.0)
    chroma = librosa.feature.chroma_cqt(y=mix, sr=SR, hop_length=HOP, bins_per_octave=36)
    starts = librosa.time_to_frames(beats_sec, sr=SR, hop_length=HOP)
    cb = _per_beat(chroma, starts)                                        # (12, n_beats)
    energy = _per_beat(librosa.feature.rms(y=mix, hop_length=HOP), starts, np.mean)[0]

    bass_pc = None
    octaves = 3
    if bass is None or float(np.mean(bass ** 2)) < BASS_QUIET * float(np.mean(mix ** 2)):
        bass, octaves = mix, 2   # 베이스 없는 곡(기타·피아노 독주): 그 악기의 낮은 음역(E1~E3)이 근음을 알려 준다
    if bass is not None:
        bc = librosa.feature.chroma_cqt(y=bass, sr=SR, hop_length=HOP, fmin=librosa.note_to_hz("E1"), n_octaves=octaves)
        bass_pc = _per_beat(bc, starts)
        bass_pc = bass_pc / (bass_pc.max(axis=0, keepdims=True) + 1e-9)

    tick_of = lambda b: ticks_of(beats_sec[b]) if ticks_of else int(round((b - origin) * tpb))  # noqa: E731
    sure = None
    if notes:
        cb, sure = add_notes(cb, notes, tick_of, tpb)
    if bass_pc is not None and not hasattr(beats_per_bar, "beat_in_bar"):      # 중간에 박자표가 바뀌는 곡은 마디 자리가 어긋난다
        half = round(REPEAT_HALF / 1.5) if isinstance(beats_per_bar, BigBeats) else REPEAT_HALF      # 큰 박으로 세도 같은 길이
        cb, bass_pc = share_repeats(cb, bass_pc, int(beats_per_bar), half)
    return _decode(cb, energy, bass_pc, tick_of, tpb, stay, beats_per_bar, sure)


REPEAT_HALF = 8       # 앞뒤 이만큼(박)이 닮아야 같은 진행의 되풀이로 본다
REPEAT_SIM = 0.8      # 그 구간의 음 성분(반주·베이스) 평균 닮음
REPEAT_TOP, REPEAT_W = 4, 0.5      # 가장 닮은 자리 몇 곳을, 얼마나 섞을지


def share_repeats(cb: np.ndarray, bass: np.ndarray, n: int, half: int = REPEAT_HALF) -> tuple[np.ndarray, np.ndarray]:
    """되풀이되는 구간(2절, 돌아온 후렴, 같은 진행의 네 마디)은 같은 코드로 듣는다: 마디 안 자리가 같고 앞뒤 4마디가 닮은 다른
    박들의 음 성분을 섞는다. 한 번은 노래·잡음에 가려도 다른 절에서는 또렷하다. 정답 7곡: 코드 'iruh' 97.6→99.7·'바람' 92→93,
    코드 이름 '애심' 86→93·'찻잔' 92→94, 한 박·반 마디 떨어진 곡 둘('파이프라인'·'겨울의 찻집')."""
    size = np.linalg.norm(cb, axis=0, keepdims=True)
    v, b = cb / (size + 1e-9), bass / (np.linalg.norm(bass, axis=0, keepdims=True) + 1e-9)
    count = v.shape[1]
    alike = (v.T @ v + b.T @ b) / 2
    c, low = v.copy(), b.copy()
    for i in range(count):
        back, ahead = min(half, i), min(half, count - i)
        at = np.array([j for j in range(i % n, count, n) if j != i and j >= back and j + ahead <= count])
        if back + ahead < half or not len(at):
            continue
        d = np.arange(-back, ahead)
        s = alike[i + d, at[:, None] + d].mean(axis=1)
        top = [at[k] for k in np.argsort(-s)[:REPEAT_TOP] if s[k] >= REPEAT_SIM]
        if top:
            c[:, i] = (1 - REPEAT_W) * v[:, i] + REPEAT_W * v[:, top].mean(axis=1)
            low[:, i] = (1 - REPEAT_W) * b[:, i] + REPEAT_W * b[:, top].mean(axis=1)
    return c * size, low / (low.max(axis=0, keepdims=True) + 1e-9)


NOTE_W = 0.5          # 채보한 반주 음표를 소리의 음 성분에 섞는 비율 (정답 7곡: 코드 이름 '찻잔' 85→92, 'iruh' 93→95.5, 떨어진 곡 없음.
                      # 채보한 베이스까지 섞으면 '바람' 92→91 — 베이스는 소리 그대로 본다)


def _note_chroma(events, n: int, tick_of, tpb: int) -> np.ndarray:
    """박마다 울리는 음표의 12음 무게 (12, n). 길게 적힌 음도 한 박에 1까지."""
    out, t0 = np.zeros((12, n)), tick_of(0)
    for t, l, ps in events:
        b = int((t - t0) // tpb)
        end = t - t0 + max(1, l)
        while b < n and b * tpb < end:
            if b >= 0:
                w = (min(end, (b + 1) * tpb) - max(t - t0, b * tpb)) / tpb
                for p in ps:
                    out[p % 12, b] += w
            b += 1
    return out


def add_notes(cb: np.ndarray, notes, tick_of, tpb: int) -> tuple[np.ndarray, np.ndarray]:
    """(소리의 음 성분 + 채보한 반주 음표, 화음이 확실히 울리는 박). 소리만 보면 배음·잔향이 섞이고 음표만 보면 놓친 음이 있어,
    사람처럼 둘 다 본다."""
    harm = _note_chroma(notes, cb.shape[1], tick_of, tpb)
    size = np.linalg.norm(cb, axis=0, keepdims=True)
    has = np.linalg.norm(harm, axis=0, keepdims=True)
    return np.where(has > 0, (1 - NOTE_W) * cb + NOTE_W * size * harm / (has + 1e-9), cb), (harm > 0.2).sum(axis=0) >= 2


STAY_WEAK = 0.97          # 여린박(2·4박)에서 코드가 그대로일 확률: 코드는 거의 마디·반마디에서 바뀐다
STAY_BAR, STAY_HALF = 0.1, 0.2   # 마디 첫 박 / 3박: 소리가 가리키면 거의 그대로 바꾼다
# (영상 악보 2곡 반마디 코드 비교: 고향의 봄 77%→100%, 그 겨울의 찻집 85%→87%; 0.6/0.7 일 때는 반마디 G7 을 놓침)


def _viterbi(prob: np.ndarray, ticks: list[int], tpb: int, beats_per_bar: int, stay: float) -> np.ndarray:
    """Viterbi whose change cost depends on where the beat sits in the bar (change on 1 and 3, rarely on 2·4).
    stay: kept for callers; it sets the weak-beat value only when it is higher than STAY_WEAK."""
    n_states, n = prob.shape
    logp = np.log(prob + 1e-12)
    sw = max(stay, STAY_WEAK)

    def stay_at(b: int) -> float:
        # beats_per_bar: 박 수(int) 또는 rhythm.Bars(곡 중간 박자표 바뀜 — 3/4 마디에서는 첫 박만 쉽게 바뀜)
        if hasattr(beats_per_bar, "beat_in_bar"):
            pos, k = beats_per_bar.beat_in_bar(ticks[b])
        else:
            k = beats_per_bar
            pos = (ticks[b] // tpb) % k if k else 0
        if pos == 0:
            return STAY_BAR
        if (k == 4 and pos == 2) or isinstance(beats_per_bar, BigBeats):
            return STAY_HALF
        return sw

    dp = logp[:, 0].copy()
    back = np.zeros((n_states, n), dtype=int)
    for b in range(1, n):
        p = stay_at(b)
        ls, lc = np.log(p), np.log((1 - p) / (n_states - 1))
        best = int(np.argmax(dp))
        change = dp[best] + lc                       # 다른 아무 상태에서 오는 가장 좋은 길
        keep = dp + ls
        use_change = change > keep
        back[:, b] = np.where(use_change, best, np.arange(n_states))
        # 바로 그 최고 상태 자신으로는 "바뀜"이 아니므로 keep 만
        use_change[best] = False
        back[best, b] = best
        dp = np.where(use_change, change, keep) + logp[:, b]
    path = np.zeros(n, dtype=int)
    path[-1] = int(np.argmax(dp))
    for b in range(n - 1, 0, -1):
        path[b - 1] = back[path[b], b]
    return path


IN_KEY = 0.08             # 조 안의 코드에 주는 덤
MINOR_V = 0.08            # 단조의 딸림화음은 장3화음(E단조의 B7): 이만큼 덤, 단3화음(Bm)은 조 안 덤을 안 준다
KEY_TONIC_W, KEY_CADENCE_W, KEY_LAST_W = 0.5, 0.5, 0.1   # 조 다시 보기: 으뜸화음 길이·딸림→으뜸 비율·마지막 코드
KEY_NEAR = 0.25           # 크로마 상관이 가장 좋은 조보다 이만큼 안쪽인 조만 후보


def _decode(cb: np.ndarray, energy: np.ndarray, bass_pc, tick_of, tpb: int, stay: float = 0.85,
            beats_per_bar: int = 4, sure=None) -> tuple[list[Segment], Key]:
    """Per-beat chroma (12, n) + loudness -> chord segments (template match + Viterbi). Shared by the audio path
    (extract) and the sheet path (from_notes). 음 분포로 조를 잡아 한 번 뽑고, 그 진행으로 조를 다시 보아 다르면 한 번 더."""
    first = detect_key(cb)
    segs = _decode_in(first, cb, energy, bass_pc, tick_of, tpb, stay, beats_per_bar, sure)
    key = key_from_chords(segs, cb, first)
    if key != first:
        segs = _decode_in(key, cb, energy, bass_pc, tick_of, tpb, stay, beats_per_bar, sure)
    return segs, key


def key_from_chords(segs: list[Segment], cb: np.ndarray, first: Key) -> Key:
    """코드 진행으로 조를 다시 본다. 음 분포만 보면 나란한조·딸림조와 헷갈린다('바람바람바람' 라단조 → 가단조)."""
    real = [s for s in segs if s.root >= 0]
    if len(real) < 8:
        return first
    prof = cb.sum(axis=1)
    total = sum(s.length for s in real)
    corr = {(t, m): np.corrcoef(prof, np.roll(kk, t))[0, 1]
            for t in range(12) for m, kk in (("major", KK_MAJOR), ("minor", KK_MINOR))}
    top = max(corr.values())
    best, out = -np.inf, first
    for (t, m), c in corr.items():
        if c < top - KEY_NEAR:
            continue
        q = "min" if m == "minor" else "maj"
        home = sum(s.length for s in real if s.root == t and s.quality == q) / total
        into = [a for a, b in zip(real, real[1:]) if b.root == t and b.quality == q]
        cad = sum(a.root == (t + 7) % 12 and a.quality == "maj" for a in into) / max(1, len(real) - 1)
        v = c + KEY_TONIC_W * home + KEY_CADENCE_W * cad + KEY_LAST_W * (real[-1].root == t and real[-1].quality == q)
        if v > best:
            best, out = v, Key(t, m)
    return out


def _decode_in(key: Key, cb: np.ndarray, energy: np.ndarray, bass_pc, tick_of, tpb: int, stay: float,
               beats_per_bar, sure=None) -> list[Segment]:
    T, labels = _templates()
    norm = cb / (np.linalg.norm(cb, axis=0, keepdims=True) + 1e-9)
    score = T @ norm                                                     # (24, n)
    rel = cb / (cb.max(axis=0, keepdims=True) + 1e-9)                    # 그 박에서 가장 큰 음 대비 (0~1)
    for i, (root, quality) in enumerate(labels):
        tones = [(root + s) % 12 for s in QUALITY_STEPS[quality]]
        if bass_pc is not None:
            score[i] += 0.25 * bass_pc[root]   # (3음·5음 베이스에 점수를 주면 C 베이스가 F 로 읽힘 — 자리바꿈은 이름에서만)
        if key.mode == "minor" and root == (key.tonic + 7) % 12 and MINOR_V:
            score[i] += MINOR_V if quality == "maj" else 0.0
        elif set(tones) <= key.scale:
            score[i] += IN_KEY
        fifth = tones[2]  # 5음이 조 밖이면 실제로 들려야 한다 ('비밀' E단조 B/D# 를 D#m 으로 — A# 이 안 들리는데 베이스 D# 만으로)
        if root not in key.scale and fifth not in key.scale:   # 근음·5음 모두 조 밖일 때만 (부딸림화음 E7·A7, Bm7-5 는 그대로)
            score[i] -= OUT_OF_KEY * np.clip(1 - rel[fifth] / OUT_HEARD, 0, 1)

    # beats with almost no sound -> no chord
    quiet = energy < 0.08 * (np.percentile(energy, 95) + 1e-9)
    n_states = len(labels) + 1
    prob = np.vstack([np.exp(8 * score), np.full((1, score.shape[1]), np.exp(8 * 0.55))])
    prob[-1, quiet] = prob[:-1, quiet].max(axis=0) * 3
    prob[:-1, quiet] *= 0.1
    if sure is not None:                    # 반주가 두 음 넘게 적힌 박은 '코드 없음'이 아니다
        prob[-1, sure & ~quiet] *= 0.1
    prob = prob / prob.sum(axis=0, keepdims=True)
    path = _viterbi(prob, [tick_of(b) for b in range(prob.shape[1])], tpb, beats_per_bar, stay)

    segs: list[Segment] = []
    spans: list[list[int]] = []
    for b, state in enumerate(path):
        tick = tick_of(b)
        root, quality = labels[state] if state < len(labels) else (-1, "N")
        if segs and segs[-1].root == root and segs[-1].quality == quality:
            spans[-1].append(b)
            continue
        segs.append(Segment(tick, 0, root, quality))
        spans.append([b])
    for a, nxt in zip(segs, segs[1:] + [None]):
        a.length = (nxt.tick - a.tick) if nxt else tpb
    for i, (seg, bs) in enumerate(zip(segs, spans)):   # 7화음 등: 3화음을 정한 뒤 그 구간 소리로 이름을 넓힌다
        if seg.root >= 0:
            nxt = segs[i + 1] if i + 1 < len(segs) else None
            seg.name = extended_name(seg, norm[:, bs].mean(axis=1), key, nxt)
            if bass_pc is not None:
                if sure is not None:
                    by_bass(seg, bass_pc[:, bs].mean(axis=1), key)
                seg.name = slash_name(seg, bass_pc[:, bs].mean(axis=1), key)
    for seg, bs in zip(segs, spans):                   # 후보 (AI 검토 review.py 가 애매한 구간만 다시 고른다)
        m = score[:, bs].mean(axis=1)
        top = np.argsort(-m)[:3]
        seg.alts = [[int(labels[i][0]), labels[i][1], round(float(m[i]), 4)] for i in top]
    return [s for s in segs if s.length > 0]


OUT_OF_KEY = 0.5                    # 근음·5음이 조 밖인 코드(D#m·C#m in E단조)의 5음이 안 들릴 때 깎는 값
OUT_HEARD = 0.5                      # 그 박에서 가장 큰 음의 이만큼 들리면 '들림'
SLASH = 1.6                          # 3음·5음 베이스가 근음 베이스의 이만큼 넘게 클 때만 'B/D#'


def by_bass(seg: Segment, bass: np.ndarray, key: Key) -> None:
    """베이스가 3화음의 6도(근음 아래 단3도)에 있으면 그 음이 근음이다: Bm + 베이스 G# = G#m7b5, C + 베이스 A = Am7."""
    six = (seg.root + 9) % 12
    if bass[six] < 0.8 * bass.max() or bass[six] < SLASH * max(bass[(seg.root + s) % 12] for s in QUALITY_STEPS[seg.quality]):
        return
    half = seg.quality == "min"
    if not half and (six + 7) % 12 not in key.scale:
        return
    seg.root, seg.quality = six, "min"
    seg.name = f"{(NAMES_FLAT if key.flats else NAMES_SHARP)[six]}m7{'b5' if half else ''}"


def slash_name(seg: Segment, bass: np.ndarray, key: Key) -> str:
    """베이스(가장 낮은 음역)가 근음이 아니라 3음·5음이면 'B/D#' 처럼 적는다 (피아노 곡의 내려가는 베이스 등)."""
    base = seg.name or seg.label(key.flats)
    if "/" in base:
        return seg.name
    third = (seg.root + (3 if seg.quality == "min" else 4)) % 12
    fifth = (seg.root + 7) % 12
    low = max((third, fifth), key=lambda pc: bass[pc])
    if bass[low] > SLASH * bass[seg.root] and bass[low] >= 0.5 * bass.max():
        return f"{base}/{(NAMES_FLAT if key.flats else NAMES_SHARP)[low]}"
    return seg.name


EXT_7 = 0.55          # 7음이 3화음 음들 평균의 이만큼 이상이면 7화음


def extended_name(seg: Segment, c: np.ndarray, key: Key, nxt: Segment | None = None) -> str:
    """3화음(seg.root, seg.quality) + 그 구간 평균 크로마 c(12) → 'G7', 'Am7', 'Cmaj7', 'Bm7b5' 또는 ''(3화음 그대로).

    딸림화음(조의 5도 위 장3화음)이 으뜸화음으로 갈 때는 V7 로 적는다: 코드 악보의 관례(G7→C, E7→Am)이고, 7음은
    편곡에서 빠지는 일이 많아 소리로는 잘 안 들린다(영상 악보 비교: '고향의 봄' G7 의 F 는 3화음 음의 0.1배).
    sus4 는 지나가는 선율 음·울리는 줄과 구별이 안 돼서 적지 않는다."""
    r = seg.root
    at = lambda i: float(c[(r + i) % 12])  # noqa: E731
    third = 3 if seg.quality == "min" else 4
    triad = (at(0) + at(third) + at(7)) / 3 + 1e-9
    root = (NAMES_FLAT if key.flats else NAMES_SHARP)[r]
    if seg.quality == "maj":
        b7, m7 = at(10), at(11)
        resolves = (r == (key.tonic + 7) % 12 and nxt is not None and nxt.root == key.tonic)
        resolves = resolves or (key.mode == "minor" and r == (key.tonic + 7) % 12)   # 단조의 딸림화음은 어디로 가든 V7 로 적는다
        if resolves or (b7 >= EXT_7 * triad and b7 > m7):
            return root + "7"
        # 장7음이 조 밖이면(D장조의 Amaj7 = G#) 두 배로 크게 들릴 때만: 지나가는 꾸밈음·옆 코드 울림이 대부분
        maj7_ok = (r + 11) % 12 in key.scale or m7 >= 2 * EXT_7 * triad
        if m7 >= EXT_7 * triad and m7 > b7 and maj7_ok:
            return root + "maj7"
        return ""
    if at(6) >= 0.8 * at(7) and at(10) >= EXT_7 * triad:          # 감5도가 완전5도만큼: m7b5
        return root + "m7b5"
    if at(10) >= EXT_7 * triad and at(10) > at(11):
        return root + "m7"
    return ""


def from_notes(events, tpb: int, n_beats: int, stay: float = 0.9) -> tuple[list[Segment], Key]:
    """Chords from written notes (sheet import, 3-4): events (tick, length, [midi]) of every pitched part ->
    per-beat pitch-class weights (by duration, lowest note also feeds the bass vote) -> same decoder as audio."""
    n_beats = max(1, int(n_beats))
    cb = np.zeros((12, n_beats))
    bass = np.zeros((12, n_beats))
    for t, l, ps in events:
        if not ps or l <= 0:
            continue
        b0, b1 = max(0, t // tpb), min(n_beats - 1, (t + l - 1) // tpb)
        for b in range(int(b0), int(b1) + 1):
            lo, hi = max(t, b * tpb), min(t + l, (b + 1) * tpb)
            w = (hi - lo) / tpb
            if w <= 0:
                continue
            for p in ps:
                cb[p % 12, b] += w
            bass[min(ps) % 12, b] += w
    energy = cb.sum(axis=0)
    bass = bass / (bass.max(axis=0, keepdims=True) + 1e-9)
    return _decode(cb, energy, bass, lambda b: b * tpb, tpb, stay)


def at(segs: list[Segment], tick: int) -> Segment | None:
    """Chord sounding at a tick (binary search would do; songs have a few hundred segments at most)."""
    cur = None
    for s in segs:
        if s.tick > tick:
            break
        cur = s
    return cur


def snap_line(events, segs: list[Segment], scale: set[int], max_len: int):
    """Monophonic line (vocal/bass): a short note that fits neither the chord nor the key is moved to the nearest
    chord tone. Long or in-key notes are left alone (passing notes and melody colour stay)."""
    out, moved = [], 0
    for t, length, ps in events:
        p = ps[0]
        seg = at(segs, t)
        if seg and seg.root >= 0 and length <= max_len and p % 12 not in seg.pcs and p % 12 not in scale:
            cands = [p + d for d in range(-2, 3) if (p + d) % 12 in seg.pcs]
            if cands:
                p = min(cands, key=lambda q: (abs(q - ps[0]), q > ps[0]))
                moved += 1
        out.append((t, length, [p]))
    return out, moved


def clean_chords(events, segs: list[Segment], scale: set[int]):
    """Chords (3 notes or more) written under a chord name must sound like that chord: a note outside the chord
    moves to the nearest chord tone within a whole step (usually a misheard fret, e.g. '고향의 봄' G7 G2·C3·D3 →
    G2·B2·D3), otherwise it is dropped if it is also outside the key. The top note (the melody) is kept as played.
    At least two notes stay."""
    out, dropped = [], 0
    for t, length, ps in events:
        seg = at(segs, t)
        if seg and seg.root >= 0 and len(ps) >= 3:
            pcs, fixed, top = seg.pcs, [], max(ps)
            for p in ps:
                if p % 12 in pcs or p == top:          # 맨 위 음은 선율: 그대로
                    fixed.append(p)
                    continue
                cands = [p + d for d in (-1, 1, -2, 2) if (p + d) % 12 in pcs and p + d not in ps]
                if cands:
                    fixed.append(cands[0])
                    dropped += 1
                elif p % 12 in scale:
                    fixed.append(p)
                else:
                    dropped += 1
            fixed = sorted(set(fixed))
            if len(fixed) >= 2:
                ps = fixed
        out.append((t, length, ps))
    return out, dropped


def chord_tone_ratio(events, segs: list[Segment]) -> float:
    """Share of notes (weighted by length) that are tones of the chord sounding at their start."""
    hit = tot = 0
    for t, length, ps in events:
        seg = at(segs, t)
        if not seg or seg.root < 0:
            continue
        for p in ps:
            tot += length
            hit += length if p % 12 in seg.pcs else 0
    return round(hit / tot, 3) if tot else 0.0


class BigBeats(int):
    """한 마디의 큰 박 수 (6/8 = 2): 둘째 큰 박도 반 마디 자리라 코드가 쉽게 바뀐다."""


def for_grid(stems, grid, tpb: int, notes=None) -> tuple[list[Segment], Key]:
    """extract() on a score.Grid, so chord ticks match the parts' ticks exactly."""
    bpb = grid.num_beats
    if getattr(grid, "compound", False) and bpb == 3 and not grid.meters:
        # 6/8: 화음은 4분이 아니라 큰 박(점4분)에서 바뀐다. 4분 자리로 보면 마디 한가운데(1.5박)에서 바뀔 수가 없다
        b = np.asarray(grid.beats, float)
        k = np.arange(-int(grid.origin // 1.5), int((len(b) - 1 - grid.origin) // 1.5) + 1)
        big = np.interp(grid.origin + 1.5 * k, np.arange(len(b)), b)
        return extract(stems, big, int(-k[0]), tpb * 3 // 2, beats_per_bar=BigBeats(2), notes=notes)
    if getattr(grid, "meters", None):
        import rhythm as R
        bpb = R.Bars(grid.num_beats * tpb, [(b * tpb, k, n) for b, k, n in grid.meters])
    return extract(stems, grid.beats, grid.origin, tpb, ticks_of=grid.ticks, beats_per_bar=bpb, notes=notes)


# 조 밖 음(반음계 음)의 관례 이름: 장조 으뜸음에서 #1 ♭3 #4 #5 ♭7 (G장조: G# Bb C# D# F, 단조는 나란한조 기준 —
# E단조의 이끎음 D# 이 Eb 로 적히던 것). 코드 음이면 그 코드의 이름이 먼저 (B7 의 D#, D7 의 F#).
CHROMATIC = {1: "A1", 3: "m3", 6: "A4", 8: "A5", 10: "m7"}


def _chord_names(seg: "Segment", flats: bool) -> dict[int, str]:
    from music21 import harmony
    try:
        cs = harmony.ChordSymbol(_m21_figure(seg.label(flats)))
        return {p.pitchClass: p.name for p in cs.pitches}
    except Exception:  # noqa: BLE001 — 이름을 못 읽는 코드는 건너뜀
        return {}


# ---------- 곡 중간 조 바뀜 ------------------------------------------------------------------------------
KEY_MIN_BARS = 8      # 이만큼(마디) 넘게 이어진 구간만 조표를 바꾼다
KEY_WINDOW = 4        # 마디마다 앞뒤 이만큼(마디)의 음으로 조를 본다
KEY_SWITCH = 2.5      # 조를 바꾸는 값(비터비): 클수록 덜 바뀐다
KEY_TONIC = 0.1      # 으뜸화음 덤
KEY_HOME = 0.05       # 곡의 조에 주는 덤 (마디마다 음 비율로)
KEY_MARGIN = 0.12     # 바꾼 조의 음계에 드는 음 비율이 원래 조보다 이만큼 넘게 높아야
KEY_HOME_CHORD = 0.2  # 바꾼 조의 으뜸화음(장조 I 또는 나란한 단조 i)이 구간 길이의 이만큼은 울려야. 실제 조바꿈 0.21~1.0
                      # ('보헤미안 랩소디'·하이든), 조표가 안 바뀌는 선법 구간 0~0.15 (짐노페디 1번, '파이프라인')
KEY_NEAR_BARS = 16    # 이웃조(조표가 하나 차이)는 이만큼 길어야: 잠깐 들르는 이웃조는 악보에서 임시표로 적는다 (짐노페디 1번 2절)
KEY_TELL = 0.8        # 이웃조는 음 하나(사장조·라장조면 도 대 도♯)만 다르니 그 음이 이만큼은 새 조 쪽이어야 (캐롤 메들리 앞 38마디 0.86)
KEY_LONG = (0.2, 0.08)  # 이웃조가 아닌 긴 구간에서 음이 이만큼 더 맞으면 으뜸화음은 이만큼만 울려도 된다 (자리바꿈이 많은 현악 4중주)
KEY_SHORT = (4, 0.2)  # 짧은 구간(이 마디 수부터)은 차이가 이만큼 커야 ('보헤미안 랩소디' 내림가장조 5마디: 0.87 대 0.48)


def key_sections(events, key: Key, measure, segs: list["Segment"] | None = None) -> list[tuple[int, Key]]:
    """악보에 적을 조 [(시작 틱, 조)] — 첫째는 늘 (0, key). 마디마다 음(길이로 무게)이 어느 조표의 음계에 드는지 보고
    8마디 넘게 다른 조표가 확실히 맞는 구간만 바꾼다. 같은 조표의 장·단조(나란한조)는 바꾸지 않는다."""
    import rhythm as R
    ev = [(t, l, ps) for t, l, ps in events if ps and t >= 0]
    if not ev:
        return [(0, key)]
    n = R.bar_number(measure, max(t for t, _, _ in ev))
    hist = np.zeros((n + 1, 12))
    for t, l, ps in ev:
        b = R.bar_number(measure, t) - 1
        for p in ps:
            hist[b, p % 12] += min(l, 4 * 960)
    major = lambda k: Key(k, "major")                       # noqa: E731
    home = key.tonic if key.mode == "major" else (key.tonic + 3) % 12
    fit = np.zeros((n + 1, 12))
    for b in range(n + 1):
        w = hist[max(0, b - KEY_WINDOW // 2):b + KEY_WINDOW // 2 + 1].sum(axis=0)
        tot = w.sum()
        for k in range(12):
            fit[b, k] = sum(w[pc] for pc in major(k).scale) / tot if tot else (1.0 if k == home else 0.0)
    if segs:                            # 으뜸화음(장조 I 또는 나란한조 vi)이 들리는 조에 덤 (Ab·Eb 처럼 음 하나 차이일 때)
        tonic = np.zeros((n + 1, 12))
        for sg in segs:
            if sg.root < 0:
                continue
            k = sg.root if sg.quality == "maj" else (sg.root + 3) % 12 if sg.quality == "min" else None
            if k is None:
                continue
            b = R.bar_number(measure, max(sg.tick, 0)) - 1
            if 0 <= b <= n:
                tonic[b, k] += sg.length
        for b in range(n + 1):
            w = tonic[max(0, b - KEY_WINDOW // 2):b + KEY_WINDOW // 2 + 1].sum(axis=0)
            if w.sum():
                fit[b] += KEY_TONIC * w / w.sum()
    # 비터비: 조표 12개, 처음은 곡의 조
    score = fit * 10
    score[:, home] += KEY_HOME * 10       # 비슷하면 곡의 조 (가장조 곡의 버금딸림 구간을 라장조로 적지 않게)
    D = score[0] - np.where(np.arange(12) == home, 0, KEY_SWITCH)
    back = np.zeros((n + 1, 12), int)
    for b in range(1, n + 1):
        stay = D
        move = D.max() - KEY_SWITCH
        back[b] = np.where(stay >= move, np.arange(12), int(D.argmax()))
        D = np.maximum(stay, move) + score[b]
    path = [int(D.argmax())]
    for b in range(n, 0, -1):
        path.append(int(back[b, path[-1]]))
    path = path[::-1]
    runs, a = [], 0
    for b in range(1, n + 2):
        if b == n + 1 or path[b] != path[a]:
            runs.append((a, b, path[a]))
            a = b
    def joined(rs):
        out = []
        for a, b, k in rs:
            if out and out[-1][2] == k:
                out[-1] = (out[-1][0], b, k)
            else:
                out.append((a, b, k))
        return out

    def share(a: int, b: int, k: int) -> float:
        return sum(hist[a:b, pc].sum() for pc in major(k).scale) / (hist[a:b].sum() or 1)

    # 한 음 차이인 조가 번갈아 나오면(D·A: 솔이 안 나오는 몇 마디) 이웃 구간의 조로도 똑같이 맞는지 보고 하나로
    for i, (a, b, k) in enumerate(runs):
        for j in (i - 1, i + 1, i - 2, i + 2):
            if 0 <= j < len(runs) and k != home and runs[j][2] != home and (runs[j][2] - k) % 12 in (5, 7) \
                    and share(a, b, runs[j][2]) >= share(a, b, k) - 0.03:
                runs[i] = (a, b, runs[j][2])
                break
    runs = joined(runs)
    # 구간 경계는 앞뒤 마디를 섞어 본 값이라 한두 마디 어긋난다 → 마디마다의 음으로 다시 (±3마디)
    raw = np.array([[sum(hist[b, pc] for pc in major(k).scale) - hist[b].sum() for k in range(12)] for b in range(n + 1)])
    for i in range(len(runs) - 1):
        (a, m, k), (_, z, q) = runs[i], runs[i + 1]
        lo, hi = max(a + 1, m - 3), min(z - 1, m + 3)
        m = max(range(lo, hi + 1), key=lambda c: (raw[lo:c, k].sum() + raw[c:hi, q].sum(), -abs(c - m))) if lo <= hi else m
        runs[i], runs[i + 1] = (a, m, k), (m, z, q)
    # 같은 조 사이에 잠깐(4마디 미만) 낀 조는 조표로 안 적으니 앞뒤를 한 구간으로
    runs = joined([(a, b, runs[i - 1][2]) if 0 < i < len(runs) - 1 and b - a < KEY_SHORT[0] and runs[i - 1][2] == runs[i + 1][2]
                   else (a, b, k) for i, (a, b, k) in enumerate(runs)])

    def tells(a: int, b: int, k: int) -> bool:        # 이웃조: 두 조를 가르는 음이 새 조 쪽인지
        w = hist[a:b].sum(axis=0)
        mine = sum(w[pc] for pc in major(k).scale - major(home).scale)
        other = sum(w[pc] for pc in major(home).scale - major(k).scale)
        return mine >= KEY_TELL * (mine + other) > 0

    def at_home(a: int, b: int, k: int, need: float = KEY_HOME_CHORD) -> bool:      # 새 으뜸화음이 실제로 울리는지: 임시표만 많은 구간에 조표를 넣지 않게
        if not segs:
            return True
        lo, hi = R.bar_start(measure, a + 1), R.bar_start(measure, b + 1)
        inside = [s for s in segs if lo <= s.tick < hi]
        total = sum(s.length for s in inside) or 1
        return max(sum(s.length for s in inside if s.root == r and s.quality == q)
                   for r, q in ((k, "maj"), ((k + 9) % 12, "min"))) >= need * total

    keep = []
    for a, b, k in runs:
        gain = fit[a:b, k].mean() - fit[a:b, home].mean()
        near = (k - home) % 12 in (5, 7)
        if near and b - a < KEY_NEAR_BARS:
            continue
        if near and tells(a, b, k) and at_home(a, b, k):
            keep.append((a, b, k))
            continue
        far = not near and b - a >= KEY_NEAR_BARS and gain >= KEY_LONG[0]
        if k != home and at_home(a, b, k, KEY_LONG[1] if far else KEY_HOME_CHORD) and ((b - a >= KEY_MIN_BARS and gain >= KEY_MARGIN) or (b - a >= KEY_SHORT[0] and gain >= KEY_SHORT[1])):
            keep.append((a, b, k))
    out = [(0, key)]
    for a, b, k in keep:
        tonic, mode = k, "major"
        if segs:                                          # 단조인지: 그 구간 코드에 단조 으뜸화음이 더 많으면
            lo, hi = R.bar_start(measure, a + 1), R.bar_start(measure, b + 1)
            maj = sum(s.length for s in segs if lo <= s.tick < hi and s.root == k and s.quality == "maj")
            mnr = sum(s.length for s in segs if lo <= s.tick < hi and s.root == (k + 9) % 12 and s.quality == "min")
            if mnr > maj:
                tonic, mode = (k + 9) % 12, "minor"
        out += [(R.bar_start(measure, a + 1), Key(tonic, mode)), (R.bar_start(measure, b + 1), key)]
    clean = []
    for t, k in out:                     # 바로 이어진 구간: 되돌아가는 표시는 빼고 다음 조로
        if clean and clean[-1][0] == t:
            clean[-1] = (t, k)
        else:
            clean.append((t, k))
    return [x for i, x in enumerate(clean) if i == 0 or str(x[1]) != str(clean[i - 1][1])]


def key_at(keys: list[tuple[int, Key]] | None, key: Key, tick: int) -> Key:
    k = key
    for t, x in keys or ():
        if t <= tick:
            k = x
    return k


def respell(score, key: Key, segs: list["Segment"] | None = None, tpb: int = 960,
            keys: list[tuple[int, Key]] | None = None) -> None:
    """음 이름을 조에 맞춘다: 조 안의 음은 그 조의 이름으로 (내림가장조의 61 은 C# 이 아니라 Db). 높이는 그대로.
    조 밖 음은 그 자리 코드의 이름(segs 가 있으면), 아니면 CHROMATIC 관례."""
    from music21 import interval, pitch as m21pitch

    def table(key: Key) -> dict[int, str]:
        k = key.m21()
        names = {p.pitchClass: p.name for p in k.pitches}
        major = k if key.mode == "major" else k.relative
        tonic = m21pitch.Pitch(major.tonic.name)
        for deg, iv in CHROMATIC.items():
            pc = (tonic.pitchClass + deg) % 12
            names.setdefault(pc, tonic.transpose(interval.Interval(iv)).name)
        return names
    tables: dict[str, dict[int, str]] = {}
    cache: dict[tuple, dict[int, str]] = {}
    home = key
    for n in score.recurse().notes:
        chord_names = {}
        tick = int(round(float(n.getOffsetInHierarchy(score)) * tpb))
        key = key_at(keys, home, tick)          # 곡 중간 조 바뀜(key_sections): 그 자리의 조로
        names = tables.setdefault(str(key), table(key))
        if segs:
            seg = at(segs, tick)
            if seg is not None and seg.root >= 0:
                chord_names = cache.setdefault((id(seg), key.flats), _chord_names(seg, key.flats))
        for p in getattr(n, "pitches", ()):
            pc = p.pitchClass
            want = names.get(pc) if pc in key.scale else chord_names.get(pc) or names.get(pc)
            if want and want != p.name:
                midi = p.midi
                p.name = want
                p.octave += (midi - p.midi) // 12        # Cb·B# 은 옥타브 숫자가 달라진다


def shifted(segs: list[Segment], off: int) -> list[Segment]:
    return [Segment(s.tick + off, s.length, s.root, s.quality, s.name) for s in segs if s.tick + off >= 0]


_LETTER = {n: i for i, n in enumerate(NAMES_SHARP)} | {n: i for i, n in enumerate(NAMES_FLAT)}


def spell_name(name: str, flats: bool) -> str:
    """코드 이름의 근음·베이스 음 철자를 조에 맞춘다 ('G#maj7/D#' → 내림표 조에서 'Abmaj7/Eb'). 나머지는 그대로."""
    names = NAMES_FLAT if flats else NAMES_SHARP
    if len(name) < 2 or name[1] not in "#b":      # 근음이 흰 건반이면 그대로 ('A/C#' 의 C# 은 A 코드의 3음)
        return name

    def one(m):
        pc = _LETTER.get(m.group(0))
        return names[pc] if pc is not None else m.group(0)
    return re.sub(r"(?:^|(?<=/))[A-G][#b]?", one, name)


def add_symbols(part, segs: list[Segment], key: Key, tpb: int, end_tick: int,
                keys: list[tuple[int, Key]] | None = None) -> int:
    """Put chord names above a music21 part (MusicXML <harmony>, shown by MuseScore and Verovio)."""
    from music21 import duration, harmony, stream
    measures = list(part.getElementsByClass(stream.Measure))
    n = 0
    for s in segs:
        if s.root < 0 or s.tick >= end_tick:
            continue
        flats = key_at(keys, key, s.tick).flats
        root = (NAMES_FLAT if flats else NAMES_SHARP)[s.root].replace("b", "-")
        cs = None
        if s.name:                                   # chord-sheet name: G7, C/E, F#m7 ...
            try:
                cs = harmony.ChordSymbol(_m21_figure(spell_name(s.name, flats) if keys else s.name))
            except Exception:  # noqa: BLE001 — unusual spelling: fall back to the triad
                cs = None
        if cs is None:
            cs = harmony.ChordSymbol(root=root, kind="minor" if s.quality == "min" else "major")
        cs.duration = duration.Duration(0)       # a label, not a sounding chord (else music21 makes a 2nd voice)
        off = s.tick / tpb
        # straight into its bar: inserted at part level, music21 parks it in an extra voice at beat 1
        bar = next((m for m in measures if m.offset <= off < m.offset + m.barDuration.quarterLength), None)
        if bar is not None:
            bar.insert(off - bar.offset, cs)
        else:
            part.insert(off, cs)
        n += 1
    return n


# ---------- chord sheet (2-3b): chord names typed or read from an uploaded sheet --------------------------------
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_NAME_RE = re.compile(r"^\s*([A-Ga-g])([#♯b♭]?)(.*?)\s*(?:/\s*([A-Ga-g][#♯b♭]?))?\s*$")


def parse_name(name: str) -> tuple[int, str, str] | None:
    """'F#m7' -> (6, 'min', 'F#m7'); 'Bb/D' -> (10, 'maj', 'Bb/D'); None if not a chord name."""
    m = _NAME_RE.match(name or "")
    if not m:
        return None
    letter, acc, rest, bass = m.groups()
    pc = _PC[letter.upper()] + (1 if acc in "#♯" and acc else -1 if acc in "b♭" and acc else 0)
    r = rest.replace(" ", "")
    if r and not re.match(r"^(maj|M|m|min|-|dim|o|°|aug|\+|sus|add|\d|\(|ø|7|9|11|13|6)", r):
        return None
    minor = bool(re.match(r"^(m(?!aj)|min|-|dim|o|°|ø)", r))
    clean = letter.upper() + acc.replace("♯", "#").replace("♭", "b") + r + (f"/{bass[0].upper()}{bass[1:]}" if bass else "")
    return pc % 12, "min" if minor else "maj", clean


def _m21_figure(name: str) -> str:
    """music21 spells flats as '-': 'Bb7/Ab' -> 'B-7/A-'."""
    return re.sub(r"(?<=[A-G])b", "-", name)


def _sim(seg: Segment, root: int, quality: str) -> float:
    if seg.root < 0:
        return 0.0
    if seg.root == root and seg.quality == quality:
        return 1.0
    other = {(root + s) % 12 for s in QUALITY_STEPS[quality]}
    shared = len(seg.pcs & other)
    if seg.root == root:
        return 0.6
    return 0.45 if shared >= 2 else 0.0      # relative major/minor, 3rd-related: same two notes


def align_sheet(segs: list[Segment], names: list[str]) -> tuple[list[Segment], dict]:
    """Line a chord sheet (chord names in playing order) up with the chords heard in the audio, and take the
    sheet's names. Monotonic DP over (audio segment, sheet position): the sheet may start after an intro, end
    before the song does, skip a heard chord change (extraction split a chord) or hold one sheet chord over a
    missed change. Unmatched segments keep the audio chord."""
    sheet = [p for p in (parse_name(n) for n in names) if p]
    if not sheet or not segs:
        return segs, {"sheet_chords": len(sheet), "matched": 0}
    n, m = len(segs), len(sheet)
    PRE, POST = -1, m            # before the sheet starts / after it ended
    STAY, NEXT, SKIP, OUT = 0.35, 0.0, 0.9, 0.25   # costs
    INF = float("inf")
    states = list(range(-1, m + 1))
    cost = {s: INF for s in states}
    back: list[dict] = []
    def emit(i, s):
        if s in (PRE, POST):
            return OUT
        return 1.0 - _sim(segs[i], sheet[s][0], sheet[s][1])
    # first segment: before the sheet, or on one of its first chords
    for s in states:
        if s == PRE or 0 <= s < 3:
            cost[s] = emit(0, s) + (0.3 * s if s > 0 else 0)
    back.append({s: None for s in states})
    for i in range(1, n):
        new, bp = {}, {}
        for s in states:
            best, arg = INF, None
            for p in states:
                if cost[p] == INF:
                    continue
                if s == PRE:
                    step = 0 if p == PRE else None
                elif s == POST:
                    step = 0 if p in (POST, m - 1) else None
                elif p == PRE:
                    step = NEXT if s == 0 else (SKIP * s if s < 3 else None)
                elif p == POST:
                    step = None
                elif s == p:
                    step = STAY
                elif s == p + 1:
                    step = NEXT
                elif s == p + 2:
                    step = SKIP
                else:
                    step = None
                if step is None:
                    continue
                c = cost[p] + step
                if c < best:
                    best, arg = c, p
            new[s] = best + emit(i, s) if best < INF else INF
            bp[s] = arg
        cost = new
        back.append(bp)
    end = min(states, key=lambda s: cost[s] + (0.5 * (m - 1 - s) if 0 <= s < m - 1 else 0))
    path = [end]
    for i in range(n - 1, 0, -1):
        path.append(back[i][path[-1]])
    path.reverse()
    out, matched, changed = [], 0, 0
    for seg, s in zip(segs, path):
        if s is None or s in (PRE, POST) or seg.root < 0:
            out.append(seg)
            continue
        root, quality, name = sheet[s]
        matched += 1
        changed += (root, quality) != (seg.root, seg.quality)
        out.append(Segment(seg.tick, seg.length, root, quality, name))
    # merge neighbours that now carry the same sheet chord
    merged: list[Segment] = []
    for s in out:
        if merged and merged[-1].name and merged[-1].name == s.name and merged[-1].tick + merged[-1].length == s.tick:
            p = merged[-1]
            merged[-1] = Segment(p.tick, p.length + s.length, p.root, p.quality, p.name)
        else:
            merged.append(s)
    return merged, {"sheet_chords": m, "matched": matched, "changed_from_audio": changed,
                    "sheet_used": len({s for s in path if s is not None and 0 <= s < m})}


def to_json(segs: list[Segment], key: Key, tpb: int) -> list[dict]:
    return [{"beat": round(s.tick / tpb, 2), "beats": round(s.length / tpb, 2), "chord": s.label(key.flats)} for s in segs]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stems", required=True, help="folder with guitar/bass/... stems and beat_grid.json")
    a = ap.parse_args()
    grid = json.loads((Path(a.stems) / "beat_grid.json").read_text())
    segs, key = extract(a.stems, grid["beats"], grid["origin"], 960)
    print(f"key: {key}")
    bar = grid["num_beats"] * 960
    for s in segs:
        print(f"bar {s.tick // bar + 1:3d} beat {(s.tick % bar) // 960 + 1}: {s.label(key.flats)}")


if __name__ == "__main__":
    main()
