"""Build one full score (the parts the song has: vocal, guitar, bass, drums) on a shared beat grid -> MusicXML + MIDI + TAB.

Inputs: the separated stems (Demucs), the fingering-corrected guitar tab (.gp5), and the beat grid that the
guitar tab was written on, so every part lines up bar for bar.
"""
from __future__ import annotations

import argparse
import levels
import json
from fractions import Fraction
from pathlib import Path

import guitarpro
import librosa
import numpy as np
import hands as HD
from music21 import (chord, expressions, percussion, key, clef, duration, instrument, layout, metadata, meter, note, stream,
                     tempo as m21tempo)

TPB = 960          # ticks per quarter (Guitar Pro)
GRID = 240         # 16th-note grid


# ---------- beat grid -------------------------------------------------------------------------------------
class Grid:
    def __init__(self, beats, origin, num_beats, tab_shift=0, meters=None):
        self.tab_shift = tab_shift  # grid tick where the guitar tab's tick 0 sits (Guitab drops leading empty bars)
        self.meters = list(meters or [])   # 곡 중간 박자표 바뀜 [[시작 박, 박 수, 마디 수]] (rhythm.detect_meters)
        self.beats = np.asarray(beats, float)
        self.period = float(np.median(np.diff(self.beats)))
        self.origin, self.num_beats = origin, num_beats
        self.compound = False       # 셋으로 나뉘는 박(6/8, compound.py): 마디는 3박(4분) 그대로, 적는 박자표만 6/8
        d = np.diff(self.beats)         # 추적기는 박을 0.02초 칸에 놓아 가운데값이 한쪽으로 쏠린다 ('포뇨' 118 을 117 로) → 튄 박을 뺀 평균
        near = d[np.abs(d / self.period - 1) < 0.08]
        self.tempo = int(round(60.0 / float(near.mean() if len(near) >= 16 else self.period)))

    def ticks(self, t: float) -> int:
        return int(round(self.place(t) / GRID)) * GRID

    def place(self, t: float) -> float:
        """초 → 틱 (격자에 맞추기 전)."""
        b = self.beats
        if t < b[0]:
            idx = (t - b[0]) / self.period
        elif t > b[-1]:
            idx = len(b) - 1 + (t - b[-1]) / self.period
        else:
            idx = float(np.interp(t, b, np.arange(len(b))))
        return (idx - self.origin) * TPB


def make_grid(audio: str, cache: Path, device: str = "cpu", guitar: bool = True) -> Grid:
    """Beat This! 박자. guitar=True: 기타 소리 — Guitab 과 같은 방법(기타 onset 도 박 추적에 씀, tab_shift 계산).
    guitar=False: 기타 없는 곡 — 원음 전체에서 박자만 (tab_shift 0)."""
    if cache.exists():
        d = json.loads(cache.read_text())
        return Grid(d["beats"], d["origin"], d["num_beats"], d.get("tab_shift", 0), d.get("meters"))
    from guitab.tab import BeatGrid, detect_beats
    shift = 0
    with _downbeat_activation() as act:
        if guitar:
            from guitab.inference import transcribe_file
            from guitab.paths import DEFAULT_CHECKPOINT
            notes, onset = transcribe_file(str(DEFAULT_CHECKPOINT), audio, device, {}, None, with_onset=True)
            beats, downs = detect_beats(audio, device, onset)
        else:
            notes, (beats, downs) = [], detect_beats(audio, device, None)
    g = BeatGrid(beats, downs)
    measure = g.num_beats * TPB
    if notes:
        first = min(g.ticks(n["onset"], GRID) for n in notes)
        shift = (first // measure) * measure  # same rule as guitab.tab.notes_to_tokens
    import rhythm as R
    meters = R.detect_meters(act.get("beats"), int(g.num_beats), int(g.origin))
    cache.write_text(json.dumps({"beats": list(map(float, g.beats)), "origin": int(g.origin),
                                 "num_beats": int(g.num_beats), "tab_shift": int(shift), "meters": meters}))
    return Grid(g.beats, g.origin, g.num_beats, int(shift), meters)


class _downbeat_activation:
    """detect_beats 안에서 guitab.beats.pick_downbeats 가 받는 '마디 첫 박' 확률을 박마다 꺼낸다.
    (guitab 은 곡 전체에 박자 하나만 고르므로, 중간 박자표 바뀜은 이 값으로 rhythm.detect_meters 가 찾는다)"""

    def __enter__(self):
        import guitab.beats as B
        self.mod, self.orig, self.out = B, B.pick_downbeats, {}

        def spy(beats, down_act, *a, **k):
            try:
                fr = np.clip(np.round(np.asarray(beats) * B.FPS).astype(int), 0, len(down_act) - 1)
                self.out["beats"] = [float(x) for x in np.asarray(down_act, dtype=float)[fr]]
            except Exception as e:      # 박자표 바뀜은 덤 — 실패해도 박 추적은 그대로
                print(f"[grid] downbeat activation unavailable: {e!r}")
            return self.orig(beats, down_act, *a, **k)
        B.pick_downbeats = spy
        return self.out

    def __exit__(self, *exc):
        self.mod.pick_downbeats = self.orig
        return False


def guitar_tab(notes: list, grid: Grid, path: str | Path) -> int:
    """기타 음표 [[시작 초, 끝 초, 음], ...] 를 이 박자 위의 TAB(.gp5)으로 (Guitab 의 TAB 쓰기를 그대로 씀).
    돌려주는 값: 앞의 빈 마디를 뺀 TAB 의 첫 틱 (Grid.tab_shift)."""
    from guitab.gp5 import write_gp5
    from guitab.tab import notes_to_tokens

    class _G:
        num_beats, tempo = int(grid.num_beats), int(grid.tempo)

        @staticmethod
        def ticks(t, _unit):
            return grid.ticks(t)

    ns = [{"onset": float(a), "offset": float(b), "pitch": int(p)} for a, b, p in notes if 40 <= p <= 84]
    tokens = notes_to_tokens(ns, _G, "guitar", GRID) if ns else None
    if tokens is None:
        raise RuntimeError("No notes were transcribed")
    write_gp5(tokens, path)
    measure = grid.num_beats * TPB
    return min(grid.ticks(n["onset"]) for n in ns) // measure * measure


# ---------- parts as (tick, length_ticks, [midi pitches]) events -------------------------------------------
def guitar_events(gp5: str, shift: int = 0):
    song = guitarpro.parse(gp5)
    track = song.tracks[0]
    tuning = [s.value for s in sorted(track.strings, key=lambda s: s.number)]
    first = track.measures[0].start
    ev = []
    for m in track.measures:
        for b in m.voices[0].beats:
            ps = sorted(tuning[n.string - 1] + n.value for n in b.notes if n.type == guitarpro.NoteType.normal)
            if ps:
                ev.append((b.start - first + shift, b.duration.time, ps))
    return ev


def monophonic_events(wav: str, grid: Grid, lo: int, hi: int, keep: str, min_amp: float, min_len: int = GRID):
    """Basic Pitch notes -> one line: on overlaps keep the top (melody) or bottom (bass) note."""
    from basic_pitch.inference import predict
    _, _, notes = predict(wav)
    cells = {}
    for start, end, pitch, amp, _ in notes:
        if not (lo <= pitch <= hi) or amp < min_amp:
            continue
        t0, t1 = grid.ticks(start), grid.ticks(end)
        if t1 - t0 < min_len:
            t1 = t0 + min_len
        for t in range(t0, t1, GRID):
            cur = cells.get(t)
            better = cur is None or (pitch > cur[0] if keep == "top" else pitch < cur[0])
            if better or (cur and abs(cur[0] - pitch) == 0 and amp > cur[1]):
                cells[t] = (int(pitch), float(amp), t == t0)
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
    return ev


FUNDAMENTAL = 18.0        # dB: 기본음이 한 옥타브 위 배음보다 이만큼 넘게 작으면 옥타브를 잘못 센 것 (진짜 베이스 6곡 1% 아래)
BASS_FLOOR = 0.06         # 곡의 큰 베이스(95 백분위) 대비 이 크기(-24dB) 아래는 샌 소리 (진짜 음은 -11dB 안쪽, 샌 것은 -48dB 아래)


def bass_events(wav: str, grid: Grid, lo: int = 24, hi: int = 60, min_amp: float = 0.3, min_len: int = 2 * GRID):
    """Bass line with the low end taken seriously (3-6).

    Basic Pitch alone under-reports low notes: their amplitudes come out weak (so a fixed amplitude cut drops
    them) and the fundamental of E1-A1 is often missed, leaving the note an octave up. So:
      1. Basic Pitch with softer thresholds (lower onset/frame thresholds, shorter minimum note);
      2. pYIN f0 track of the stem (27-400 Hz): a note whose f0 says "an octave lower" is moved down;
      3. stretches where pYIN is confidently voiced but Basic Pitch found nothing are added as notes.
    """
    from basic_pitch.inference import predict
    # (minimum_frequency/maximum_frequency 는 주지 않는다: 이 Basic Pitch 판에서는 음표가 하나도 안 나온다)
    _, _, notes = predict(wav, onset_threshold=0.4, frame_threshold=0.25, minimum_note_length=90)
    y, sr = librosa.load(wav, sr=11025, mono=True)      # bass only needs <400 Hz: half the rate, half the pYIN time
    hop, frame = 256, 2048
    f0, voiced, vprob = librosa.pyin(y, fmin=27.0, fmax=400.0, sr=sr, frame_length=frame, hop_length=hop)
    rms = librosa.feature.rms(y=y, frame_length=frame, hop_length=hop)[0]
    floor = BASS_FLOOR * float(np.percentile(rms, 95))
    loud = rms >= 0.12 * (np.percentile(rms, 95) + 1e-9)
    midi = np.where(np.isfinite(f0), librosa.hz_to_midi(np.nan_to_num(f0, nan=1.0)), np.nan)
    n_fr = len(midi)
    fr = lambda t: int(np.clip(t * sr / hop, 0, n_fr - 1))  # noqa: E731

    def f0_median(a: float, b: float) -> tuple[float, float] | None:
        """(median f0 in midi, mean voicing probability) over the span, or None when pYIN heard nothing."""
        sl = slice(fr(a), max(fr(b), fr(a) + 1))
        seg, pv = midi[sl], vprob[sl]
        keep = np.isfinite(seg)
        if keep.sum() < 2:
            return None
        return float(np.median(seg[keep])), float(np.mean(pv[keep]))

    power = np.abs(librosa.stft(y, n_fft=4096, hop_length=hop))
    hz_bin = sr / 4096

    def rings(a: float, b: float, p: int) -> bool:
        """p 의 기본음이 정말 울리는지: 한 옥타브 위보다 FUNDAMENTAL 넘게 작으면 pYIN 이 반으로 잘못 센 것
        ('살아있다는 느낌' F2 를 F1 로: F1 -57dB, F2 -26dB)."""
        f = 440.0 * 2 ** ((p - 69) / 12)
        at = lambda x: float(np.median(power[max(0, int(round(x / hz_bin)) - 1): int(round(x / hz_bin)) + 2, fr(a): fr(b) + 1].max(axis=0)))  # noqa: E731
        return 20 * np.log10((at(f) + 1e-9) / (at(2 * f) + 1e-9)) > -FUNDAMENTAL

    cells: dict[int, tuple[int, float, bool]] = {}
    covered = np.zeros(n_fr, bool)
    for start, end, pitch, amp, _ in notes:
        if amp < min_amp or rms[fr(start): fr(end) + 1].max() < floor:
            continue
        p = int(pitch)
        heard = f0_median(start, end)
        if heard is not None and heard[1] >= 0.6:   # pYIN hears a fundamental exactly an octave away: move
            med = heard[0]
            if abs(med - (p - 12)) <= 1.5 and p - 12 >= lo and rings(start, end, p - 12):
                p -= 12
            elif abs(med - (p + 12)) <= 1.5 and p + 12 <= hi:
                p += 12
        if p < 40 and p + 12 <= hi and not rings(start, end, p):      # Basic Pitch 가 한 옥타브 낮게 들은 음
            p += 12
        if not (lo <= p <= hi):
            continue
        covered[fr(start):max(fr(end), fr(start) + 1)] = True
        t0, t1 = grid.ticks(start), grid.ticks(end)
        if t1 - t0 < min_len:
            t1 = t0 + min_len
        for t in range(t0, t1, GRID):
            cur = cells.get(t)
            if cur is None or p < cur[0] or (p == cur[0] and amp > cur[1]):
                cells[t] = (p, float(amp), t == t0)

    # 3. voiced, loud, uncovered stretches -> notes (split where the pitch jumps)
    ok = voiced & loud & ~covered & np.isfinite(midi) & (vprob >= 0.7)
    i = 0
    while i < n_fr:
        if not ok[i]:
            i += 1
            continue
        j = i
        while j + 1 < n_fr and ok[j + 1] and abs(midi[j + 1] - midi[i]) < 1.5:
            j += 1
        if (j - i + 1) * hop / sr >= 0.12:
            p = int(round(float(np.median(midi[i:j + 1]))))
            if p + 12 <= hi and not rings(i * hop / sr, j * hop / sr, p):
                p += 12
            if lo <= p <= hi:
                t0, t1 = grid.ticks(i * hop / sr), grid.ticks((j + 1) * hop / sr)
                for t in range(t0, max(t1, t0 + min_len), GRID):
                    cells.setdefault(t, (p, 0.3, t == t0))
        i = j + 1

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
    return ev


def poly_events(wav: str, grid: Grid, lo: int = 21, hi: int = 108, min_amp: float = 0.4, max_notes: int = 6):
    """피아노(다성): Basic Pitch 음표를 같은 16분 칸에서 시작하는 것끼리 화음으로. 칸마다 가장 센 음 max_notes 개.
    저음(3-6): 낮은 음은 Basic Pitch 세기가 약하게 나오므로 가중치를 주고, 화음의 가장 낮은 음은 늘 남긴다."""
    from basic_pitch.inference import predict
    _, _, notes = predict(wav, frame_threshold=0.25)
    by: dict[int, dict[int, tuple[float, int]]] = {}
    for start, end, pitch, amp, _ in notes:
        w = amp * (1.0 + max(0.0, (60 - pitch) / 60.0))        # C1 x2 ... C4 x1
        if not (lo <= pitch <= hi) or w < min_amp:
            continue
        t0 = grid.ticks(start)
        length = max(GRID, grid.ticks(end) - t0)
        cur = by.setdefault(t0, {})
        if pitch not in cur or w > cur[pitch][0]:
            cur[int(pitch)] = (float(w), int(length))
    ev = []
    for t in sorted(by):
        ranked = sorted(by[t].items(), key=lambda kv: -kv[1][0])
        top = ranked[:max_notes]
        lowest = min(by[t])
        if lowest not in {p for p, _ in top}:
            top = top[:-1] + [(lowest, by[t][lowest])]
        ev.append((t, min(l for _, (_, l) in top), sorted(p for p, _ in top)))
    return ev


# 드럼 스템에서 듣는 타격: GM 번호 → (주파수 띠, 가까운 센 타격의 이만큼은 커야). 정답을 아는 밴드 16곡에서 고른 값 (sample/drums/)
DRUM_BANDS = {36: ((30, 150), 0.2), 38: ((180, 5000), 0.3), 42: ((7000, 11000), 0.08)}
DRUM_NEAR = 10.0      # 초: 세기를 견주는 앞뒤 범위 (곡에서 가장 큰 한 방과 견주면 조용한 절이 통째로 빠진다)
DRUM_FLOOR = 0.1      # 곡 전체 센 타격의 이만큼도 안 되는 곳은 드럼이 쉬는 곳 (다른 악기에서 샌 소리)
DRUM_RISE = 0.35      # 타격 직전보다 이만큼은 솟아야 (울림이 흔들린 것이 아니라)
DRUM_CLAP = (0.4, 0.1)  # 박수·환호: 앞뒤 3초의 0.25초 칸마다 가장 작은 소리가 가장 큰 소리의 0.4 넘게 깔리고 (드럼은 타격 사이에 꺼져
                        # 0.02~0.2, 'Hotel California' 라이브의 환호 0.44~0.57) 그 바닥이 타격의 0.1 넘을 때 (조용한 데서 친 한 타는 남긴다)


def drum_hits(y, sr: int = 22050, hop: int = 256) -> list[tuple[float, int]]:
    """드럼 소리 → [(초, 36 킥·38 스네어·42 하이햇)]."""
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=hop))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    hits = []
    for pitch, ((lo, hi), need) in DRUM_BANDS.items():
        band = S[(freqs >= lo) & (freqs < hi)]
        env = band.sum(axis=0)
        if not env.max():
            continue
        frames = librosa.onset.onset_detect(onset_envelope=librosa.onset.onset_strength(S=librosa.amplitude_to_db(band), sr=sr),
                                            sr=sr, hop_length=hop, units="frames", delta=0.05, wait=4)
        frames = [f for f in frames if f < len(env)]
        if not frames:
            continue
        # 시작 칸은 소리가 커지기 직전이라 세기는 그 뒤 5칸(약 0.06초)의 꼭대기로 잰다
        peak = np.array([env[f:f + 5].max() for f in frames])
        gain = peak - np.array([env[max(0, f - 3):f + 1].min() for f in frames])
        t = np.array(frames) * hop / sr
        top = float(np.percentile(gain, 95))
        for i in range(len(frames)):
            near = gain[np.abs(t - t[i]) <= DRUM_NEAR]
            ref = max(float(np.percentile(near, 90)), DRUM_FLOOR * top) if len(near) > 3 else top
            if gain[i] >= need * ref and gain[i] >= DRUM_RISE * peak[i]:
                hits.append((float(t[i]), pitch))
    whole = S[freqs > 150].sum(axis=0)
    block = max(1, int(0.25 * sr / hop))
    m = len(whole) // block
    cells = whole[: m * block].reshape(m, block) if m else np.ones((1, 1))
    floor, steady = cells.min(axis=1), cells.min(axis=1) / (cells.max(axis=1) + 1e-9)

    def clapping(t: float) -> bool:
        f, w = int(t * sr / hop), int(3 * sr / hop / block)
        at = slice(max(0, f // block - w), f // block + w + 1)
        return np.median(steady[at]) >= DRUM_CLAP[0] and np.median(floor[at]) >= DRUM_CLAP[1] * whole[f:f + 5].max()
    return sorted(h for h in hits if not clapping(h[0]))


def drum_events(wav: str, grid: Grid):
    """Kick / snare / hi-hat from band-limited onsets of the drum stem (GM drum pitches 36 / 38 / 42)."""
    y, sr = librosa.load(wav, sr=22050, mono=True)
    hits: dict[int, set[int]] = {}
    for sec, pitch in drum_hits(y, sr):
        hits.setdefault(grid.ticks(sec), set()).add(pitch)
    return [(t, GRID, sorted(ps)) for t, ps in sorted(hits.items())]


# ---------- music21 score ----------------------------------------------------------------------------------
def drop_empty_voices(score) -> int:
    """makeNotation / toWrittenPitch leave measures with an extra voice holding only a whole-bar rest.
    MuseScore ignores it, but browser players (Verovio) add its length and play at half speed. Remove them."""
    removed = 0
    for m in list(score.recurse().getElementsByClass(stream.Measure)):
        vs = list(m.voices)
        if len(vs) < 2:
            continue
        from music21 import harmony
        for v in vs:
            if any(not isinstance(n, harmony.Harmony) for n in v.notes):
                continue
            for h in list(v.getElementsByClass(harmony.Harmony)):   # keep its chord names on the bar
                v.remove(h)
                m.insert(v.offset + h.offset, h)
            m.remove(v)
            removed += 1
        m.flattenUnnecessaryVoices(inPlace=True)
    return removed


# 드럼 보표 자리 (GM 타악기 번호 → 자리). 소리에서 딴 드럼은 36·38·42 뿐이지만 MIDI·시험 엔진은 여러 북·심벌을 쓴다
DRUM_STAFF = {35: "E4", 36: "F4", 37: "C5", 38: "C5", 39: "C5", 40: "C5", 41: "G4", 42: "G5", 43: "A4", 44: "D4", 45: "B4",
              46: "G5", 47: "D5", 48: "D5", 49: "A5", 50: "E5", 51: "F5", 52: "B5", 53: "F5", 54: "G5", 55: "B5", 56: "E5",
              57: "A5", 59: "F5", 69: "G5", 70: "G5"}


def drum_note(ps):
    """드럼 한 자리. 번호는 editorial 에 적어 두어 MIDI 가 그 소리를 낸다 (balance.write_midi). 모르는 타악기는 스네어 자리."""
    notes = []
    for p in ps:
        n = note.Unpitched(displayName=DRUM_STAFF.get(p, "C5"))
        n.editorial.drum = int(p)
        notes.append(n)
    return percussion.PercussionChord(notes) if len(notes) > 1 else notes[0]


HAND_SPAN = HD.SPAN   # 이보다 넓은 피아노 화음은 굴려 치는 표시


def build_part(name, inst, events, clef_obj, ts, end_tick, drums=False, ks=None, part_cls=stream.Part, lyrics=None, rolled=(), timing_scale=1):
    """lyrics: {음표 시작 틱: 가사} (보컬 줄). rolled: 굴려 친 피아노 화음의 틱 (multi.rolled)."""
    part = part_cls(id=name)
    inst.partName = name
    inst.partAbbreviation = name
    part.insert(0, inst)
    part.insert(0, clef_obj)
    for t_sig, sig in ([(0, ts)] if isinstance(ts, str) else ts):   # ts: "4/4" 또는 [(틱, "3/4"), ...] (rhythm.Bars)
        part.insert(t_sig / TPB, meter.TimeSignature(sig))
    if ks is not None and not drums:      # ks: 조 하나 또는 [(틱, 조)] (곡 중간 조 바뀜, chords.key_sections)
        for t_k, k in (ks if isinstance(ks, list) else [(0, ks)]):
            part.insert(t_k / TPB, key.KeySignature(k.sharps))
    events = sorted(e for e in events if e[0] >= 0)
    import marks as MK
    found = {} if drums else MK.for_events(events)          # 악센트·스타카토·손가락 번호 (set_mark)
    fine, gaps = [], []
    minimum = GRID // timing_scale
    if any(t * timing_scale % GRID for t, _, _ in events):  # 32분·셋잇단 줄이 있는 성부 (subdivide)
        import subdivide
        scaled = [(t * timing_scale, length * timing_scale, ps) for t, length, ps in events]
        fine, gaps = subdivide.spans(scaled, end_tick * timing_scale)
        fine = [length // timing_scale for length in fine]
        gaps = [(t // timing_scale, length // timing_scale) for t, length in gaps]
    for t, length in gaps:
        part.insert(Fraction(t, TPB), note.Rest(quarterLength=Fraction(length, TPB)))
    for i, (t, length, ps) in enumerate(events):
        nxt = events[i + 1][0] if i + 1 < len(events) else end_tick
        length = fine[i] if fine else max(minimum, min(length, nxt - t))
        q = Fraction(length, TPB)
        if drums:
            obj = drum_note(ps)
        elif len(ps) == 1:
            obj = note.Note(ps[0])
            if lyrics and t in lyrics:
                obj.lyric = lyrics[t]
        else:
            obj = chord.Chord(ps)
            if t in rolled or isinstance(inst, instrument.Piano) and max(ps) - min(ps) > HAND_SPAN:
                obj.expressions.append(expressions.ArpeggioMark())     # 한 손에 안 닿는 화음: 굴려 치기
        obj.duration = duration.Duration(q)
        MK.attach(obj, t, ps, found)
        part.insert(Fraction(t, TPB), obj)
    # 마지막 마디까지 쉼표로 채움 — 끝 음이 아직 울리면 그 뒤부터 (겹치면 마지막 마디가 넘친다)
    tail = min(TPB, end_tick - max(events[-1][0] + max(minimum, events[-1][1]), 0)) if events else TPB
    if tail > 0:
        part.insert((end_tick - tail) / TPB, note.Rest(quarterLength=tail / TPB))
    part.makeRests(fillGaps=True, inPlace=True, timeRangeFromBarDuration=True)
    return part


def _mark(bpm: float, compound: bool, precise: bool = False):
    """빠르기표. 6/8 은 관례대로 점4분음표 기준(♩=108 → ♩.=72)."""
    if compound:
        from music21 import duration as m21duration
        return m21tempo.MetronomeMark(number=bpm * 2 / 3 if precise else int(round(bpm * 2 / 3)), referent=m21duration.Duration(1.5))
    return m21tempo.MetronomeMark(number=bpm)


def add_tempo(part, marks, compound: bool = False, precise: bool = False, playback_before: float = 0) -> None:
    """빠르기표 [(박, bpm)]. 이미 마디로 나뉜 파트(two_voice_part)는 그 마디 안에 넣는다 — 파트에 바로 넣으면
    MusicXML 로 나가지 않아 피아노 악보에 빠르기가 안 적히고 늘 120 으로 재생됐다."""
    bars = list(part.getElementsByClass(stream.Measure))
    for q, b in marks:
        mark = m21tempo.MetronomeMark(text='Rubato', numberSounding=b) if q < playback_before else _mark(b, compound, precise)
        if playback_before and q == playback_before:
            mark.text = 'A tempo'
        home = next((m for m in reversed(bars) if m.offset <= q), None)
        if home is None:
            part.insert(q, mark)
        else:
            home.insert(q - home.offset, mark)


def sound_octave_lower(part) -> None:
    """높은음자리표 보표를 '아래 8'(Treble8vb)로 바꾸고 음을 한 옥타브 내린다 — 악보에 보이는 자리는 그대로, 소리·MusicXML 높이는
    실음. 남자 노래를 한 옥타브 올려 높은음자리표에 적던 것('꿈꾸던 어른' 파바로티: 보컬 평균 D5, 송스크립션 합창 C#4 —
    음이름은 49% 맞고 높이는 0%)을 테너 악보 적는 법으로."""
    from music21 import clef as m21clef
    for c in list(part.recurse().getElementsByClass(m21clef.TrebleClef)):
        c.activeSite.replace(c, m21clef.Treble8vbClef())
    for n in part.recurse().notes:
        n.transpose(-12, inPlace=True)


def two_voice_part(name, inst, upper, lower, clef_obj, ts, end_tick, ks=None, part_cls=stream.PartStaff, rolled=(), timing_scale=1):
    """한 보표에 두 성부: upper(멜로디, 꼬리 위)와 lower(반주, 꼬리 아래). 반주가 없는 마디는 한 성부로.
    반주 성부의 쉼표는 숨긴다(손으로 쓴 피아노 악보처럼 멜로디 쉼표만 보이게)."""
    if not lower:
        return build_part(name, inst, upper, clef_obj, ts, end_tick, ks=ks, part_cls=part_cls, rolled=rolled, timing_scale=timing_scale)
    import copy
    pu = build_part(name, inst, upper, copy.deepcopy(clef_obj), ts, end_tick, ks=ks, rolled=rolled, timing_scale=timing_scale).makeNotation()
    pl = build_part(name, copy.deepcopy(inst), lower, copy.deepcopy(clef_obj), ts, end_tick, ks=ks, rolled=rolled, timing_scale=timing_scale).makeNotation()
    part = part_cls(id=name)
    inst.partName = name
    inst.partAbbreviation = name
    part.insert(0, inst)
    mus, mls = list(pu.getElementsByClass(stream.Measure)), list(pl.getElementsByClass(stream.Measure))
    for k, mu in enumerate(mus):
        ml = mls[k] if k < len(mls) else None
        m = stream.Measure(number=mu.number)
        for el in mu.getElementsByClass((clef.Clef, meter.TimeSignature, key.KeySignature)):
            m.insert(el.offset, el)
        has_lower = ml is not None and any(True for _ in ml.notes)
        if not has_lower:
            for el in mu.notesAndRests:
                m.insert(el.offset, el)
        else:
            for vid, src, stem in (("1", mu, "up"), ("2", ml, "down")):
                v = stream.Voice(id=vid)
                for el in src.notesAndRests:
                    if el.isRest:
                        if vid == "2":
                            el.style.hideObjectOnPrint = True
                    else:
                        el.stemDirection = stem
                    v.insert(el.offset, el)
                m.insert(0, v)
        part.append(m)
    return part


def orchestra_parts(own: dict, parts: list, groups: list, ts, end: int, ks) -> None:
    """들린 악기 무리마다 보표 (orchestra.split): 목관·금관은 한 줄, 피아노는 큰보표, 현악기는 선율·안쪽 화음·낮은 음 세 줄."""
    import orchestra as OR
    import rhythm as R

    def staff(name, short, inst, ev, clf, cls=stream.Part):
        if inst.transposition is not None:                   # 실음으로 적는다
            inst.transposition = None
        p = build_part(name, inst, ev, clf, ts, end, ks=ks, part_cls=cls)
        inst.partAbbreviation = short
        parts.append(p)
        return p
    for f, short, make in (("wood", "목관", instrument.Clarinet), ("brass", "금관", instrument.Trumpet)):
        if f in own:
            ev = OR.join(own[f]["melody"], own[f]["rest"])
            low = sorted(p for _, _, ps in ev for p in ps)
            staff(OR.KO[f], short, make(), ev, clef.TrebleClef() if low[len(low) // 2] >= 57 else clef.BassClef())
    if "piano" in own:
        mel, rest = own["piano"]["melody"], own["piano"]["rest"]
        top = {(t, p) for t, _, ps in mel for p in ps}
        rh, lh = R.split_hands(OR.join(mel, rest), TPB, top)
        up = [(t, l, [p for p in ps if (t, p) in top]) for t, l, ps in rh]
        inner = [(t, l, [p for p in ps if (t, p) not in top]) for t, l, ps in rh]
        up, inner = [e for e in up if e[2]], [e for e in inner if e[2]]
        inner, lh = HD.fit_hands(inner, [e for e in lh if e[2]], up)
        ps_r = two_voice_part("피아노", instrument.Piano(), up, inner, clef.TrebleClef(), ts, end, ks=ks)
        ps_l = build_part("피아노", instrument.Piano(), [e for e in lh if e[2]], clef.BassClef(), ts, end, ks=ks, part_cls=stream.PartStaff)
        parts += [ps_r, ps_l]
        groups.append(layout.StaffGroup([ps_r, ps_l], name="피아노", abbreviation="Pno.", symbol="brace", barTogether=True))
    if "strings" in own:
        mid, low = R.ensemble_hands(own["strings"]["rest"])
        mine = []
        for name, short, inst, ev, clf in (
                ("멜로디 (현악기)", "선율", instrument.Violin(), own["strings"]["melody"], clef.TrebleClef()),
                ("현악 화음", "화음", instrument.Viola(), [e for e in mid if e[2]], clef.TrebleClef()),
                ("현악 저음", "저음", instrument.Violoncello(), [e for e in low if e[2]], clef.BassClef())):
            if ev:
                mine.append(staff(name, short, inst, ev, clf))
        if len(mine) > 1:
            groups.append(layout.StaffGroup(mine, symbol="bracket", barTogether=True))


def quartet_parts(voices: list, parts: list, groups: list, ts, end: int, ks) -> None:
    """현악 4중주 네 보표 (orchestra.quartet)."""
    import orchestra as OR
    made = []
    for (name, short), inst, clf, ev in zip(OR.QUARTET, (instrument.Violin, instrument.Violin, instrument.Viola, instrument.Violoncello),
                                            (clef.TrebleClef, clef.TrebleClef, clef.AltoClef, clef.BassClef), voices):
        p = build_part(name, inst(), ev, clf(), ts, end, ks=ks)
        p.getInstrument(returnDefault=False).partAbbreviation = short
        made.append(p)
    parts += made
    groups.append(layout.StaffGroup(made, symbol="bracket", barTogether=True))


OTTAVA_HIGH = 86   # D6 (덧줄 3개)부터 "높은 음"
OTTAVA_KEEP = 74   # 8va 안에 함께 넣을 수 있는 가장 낮은 음 (한 옥타브 내려 적어도 보표 안·바로 아래)
OTTAVA_MIN = 4     # 높은 음이 이만큼 이어지고
OTTAVA_SPAN = 2.0  # 2박 넘게 이어질 때만 (짧게 끊긴 8va 여러 개는 덧줄보다 읽기 어렵다)


def cross_clefs(part) -> int:
    """왼손이 위쪽 화음까지 넘나드는 곳: 덧줄이 셋 넘는 화음(가장 낮은 음이 가운데 도 이상)은 높은음자리표로, 다음 낮은 음에서
    되돌린다 (사람이 적은 '비밀' 악보와 같게). 같은 마디 안에 낮은 음도 있는 마디만."""
    from music21 import clef as m21clef
    now_high, count = False, 0
    for m in part.getElementsByClass(stream.Measure):
        ns = sorted(m.recurse().notes, key=lambda n: float(n.getOffsetInHierarchy(m)))
        ps = [[p.midi for p in n.pitches] for n in ns]
        mixed = any(min(x) >= 60 and max(x) >= 67 for x in ps) and any(max(x) < 60 for x in ps)
        for n, x in zip(ns, ps):
            high = mixed and min(x) >= 60 and max(x) >= 67
            if high != now_high and (high or max(x) < 60 or not mixed):
                m.insert(float(n.getOffsetInHierarchy(m)), m21clef.TrebleClef() if high else m21clef.BassClef())
                now_high, count = high, count + 1
    return count


OTTAVA_LOW = 57       # 높은음자리표에서 이 음(A3) 아래는 덧줄 셋 — 줄지어 나오면 8vb
OTTAVA_LOW_KEEP = 63
OTTAVA_LOW_MIN = 8


def _ottava_low(part, slots: dict, times: list) -> int:
    from music21 import spanner
    ok = [all(max(p.midi for p in n.pitches) <= OTTAVA_LOW_KEEP for n in slots[t]) for t in times]
    count = i = 0
    while i < len(times):
        j = i
        while ok[i] and j + 1 < len(times) and ok[j + 1]:
            j += 1
        if ok[i] and sum(min(p.midi for n in slots[t] for p in n.pitches) < OTTAVA_LOW for t in times[i:j + 1]) >= OTTAVA_LOW_MIN:
            o = spanner.Ottava([n for t in times[i:j + 1] for n in slots[t]], type="8vb")
            o.placement = "below"
            o.transposing = False
            part.insert(0, o)
            count += 1
        i = j + 1
    return count


def add_ottava(score) -> int:
    """높은음자리표 보표에서 덧줄이 많은 구간에 8va 를 단다 (손으로 쓴 악보처럼; '비밀' 25~26마디 원본 악보도 8va).
    시간 순서로 본다: 그 순간 시작하는 음이 (모든 성부에서) 모두 OTTAVA_KEEP 이상인 칸이 이어지는 구간 중
    OTTAVA_HIGH 이상 음이 OTTAVA_MIN 칸 넘게 있는 곳에 8va 하나. 음 높이는 실음 그대로, 표시만 한 옥타브 내림
    (MusicXML octave-shift). 넣은 구간 수를 돌려준다."""
    from music21 import clef as m21clef, spanner
    count = 0
    for part in score.parts:
        clefs = list(part.recurse().getElementsByClass(m21clef.Clef))
        if not clefs or type(clefs[0]) is not m21clef.TrebleClef:
            continue
        slots: dict[float, list] = {}
        for n in part.recurse().notes:
            slots.setdefault(float(n.getOffsetInHierarchy(part)), []).append(n)
        times = sorted(slots)
        count += _ottava_low(part, slots, times)
        ok = [all(min(p.midi for p in n.pitches) >= OTTAVA_KEEP for n in slots[t]) for t in times]
        high = [any(max(p.midi for p in n.pitches) >= OTTAVA_HIGH for n in slots[t]) for t in times]
        i = 0
        while i < len(times):
            if not ok[i]:
                i += 1
                continue
            j = i
            while j + 1 < len(times) and ok[j + 1]:
                j += 1
            span = (times[j] - times[i]) if j > i else 0.0
            if sum(high[i:j + 1]) >= OTTAVA_MIN and span >= OTTAVA_SPAN:
                # 앞뒤의 높지 않은 칸은 빼고 높은 음 첫~끝 칸만 (보표 안 음까지 8va 로 덮지 않게)
                a = next(k for k in range(i, j + 1) if high[k])
                b = max(k for k in range(i, j + 1) if high[k])
                notes = [n for t in times[a:b + 1] for n in slots[t]]
                o = spanner.Ottava(notes, type="8va")
                o.transposing = False      # 음표는 실음, 표시만 옮김
                part.insert(0, o)
                count += 1
            i = j + 1
    return count



# ---------- 인쇄용 악보 (PDF): 기타 아래 TAB 보표 + 음 많은 곡은 한 줄 4마디 ---------------------------------
TAB_ID = "TAB"
DENSE_NOTES = 8       # 가장 바쁜 파트가 마디마다 평균 이만큼 넘게 치면 한 줄(system)에 PRINT_BARS 마디
PRINT_BARS = 4


def tab_part(gtr, level: str, ts, end_tick: int, xs: dict[int, int] | None = None, slurs: list | None = None):
    """기타 음(실음)과 같은 박자의 TAB 보표. 돌려주는 값: (파트, {틱: {음높이: (줄, 프렛)}}).
    xs: 막고 치는 소리(taps.py) — 그 줄에 x 음머리, pipeline.render_pdf 가 TAB 의 X 로 바꾼다."""
    import fretted
    import taps as TP
    fr = fretted.with_taps(fretted.fret_events(gtr, level, fretted.guitar_strings()), xs or {})
    evs, frets, tap_at = [], {}, {}
    for t, l, sf in fr:
        ps = [fretted.GUITAR[s_ - 1] + (f or 0) for s_, f in sf]      # f None = x (개방현 자리에 적는다)
        tap_at.update({t: p for p, (_, f) in zip(ps, sf) if f is None})
        frets[t] = {p: (s_, f or 0) for p, (s_, f) in zip(ps, sf)}
        evs.append((t, l, sorted(set(ps))))
    inst = instrument.AcousticGuitar()
    part = build_part(TAB_ID, inst, evs, clef.TabClef(), ts, end_tick)
    TP.mark(part, tap_at)
    if slurs:
        import legato as LG
        LG.mark(part, slurs)
    part.insert(0, layout.StaffLayout(staffLines=6))
    return part, frets


def _tab_numbers(xml: Path, frets: dict[int, dict[int, tuple[int, int]]]) -> None:
    """music21 은 화음 안 음마다 줄·프렛을 내보내지 못한다: 쓴 MusicXML 의 TAB 보표 음에 <string>·<fret> 을 넣고
    6줄 조율(staff-tuning)을 적는다. 이어진 음(붙임줄)은 앞 음의 줄·프렛."""
    import bisect
    import xml.etree.ElementTree as ET
    text = xml.read_text(encoding="utf-8")
    head = text[:text.index("<score-partwise")]
    root = ET.fromstring(text[len(head):])
    pid = next((sp.get("id") for sp in root.iter("score-part") if (sp.findtext("part-name") or "") == TAB_ID), None)
    part = next((p for p in root.iter("part") if p.get("id") == pid), None)
    if part is None:
        return
    starts = sorted(frets)
    STEP = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
    div, cur, onset = 1, 0, 0
    for m in part.iter("measure"):
        for el in list(m):
            if el.tag == "attributes":
                if el.findtext("divisions"):
                    div = int(el.findtext("divisions"))
                sd = el.find("staff-details")
                if sd is not None and sd.find("staff-tuning") is None:
                    import fretted
                    for i, p in enumerate(reversed(fretted.guitar_strings())):   # 6번 줄부터 (고른 조율)
                        tu = ET.SubElement(sd, "staff-tuning", line=str(i + 1))
                        n_ = ["C", "D", "D", "E", "E", "F", "G", "G", "A", "A", "B", "B"][p % 12]   # 내림표 이름 (E♭ 조율)
                        ET.SubElement(tu, "tuning-step").text = n_
                        if p % 12 in (1, 3, 6, 8, 10):
                            ET.SubElement(tu, "tuning-alter").text = "-1"
                        ET.SubElement(tu, "tuning-octave").text = str((p + (1 if p % 12 in (1, 3, 6, 8, 10) else 0)) // 12 - 1)
            elif el.tag == "backup":
                cur -= int(el.findtext("duration") or 0)
            elif el.tag == "forward":
                cur += int(el.findtext("duration") or 0)
            elif el.tag == "note":
                d = int(el.findtext("duration") or 0)
                if el.find("chord") is None:
                    onset = cur
                    cur += d
                pt = el.find("pitch")
                if pt is None:
                    continue
                midi = (int(pt.findtext("octave")) + 1) * 12 + STEP[pt.findtext("step")] + int(float(pt.findtext("alter") or 0))
                tick = onset * TPB // div
                i = bisect.bisect_right(starts, tick) - 1
                sf = None
                while i >= 0 and sf is None:          # 붙임줄로 이어진 음: 그 음을 시작한 자리까지 거슬러
                    sf = frets[starts[i]].get(midi)
                    i -= 1
                if sf is None:
                    continue
                no = el.find("notations")
                if no is None:
                    no = ET.SubElement(el, "notations")
                tech = no.find("technical")
                if tech is None:
                    tech = ET.SubElement(no, "technical")
                ET.SubElement(tech, "string").text = str(sf[0])
                ET.SubElement(tech, "fret").text = str(sf[1])
    xml.write_text(head + ET.tostring(root, encoding="unicode"), encoding="utf-8")


def print_version(score, path: Path, tab=None, quiet_rubato=False) -> Path:
    """PDF 용 MusicXML (화면용 MusicXML 은 그대로). tab: (tab_part 결과) 이면 맨 아래 기타 다음에 TAB 보표."""
    import copy as _copy
    if quiet_rubato:
        from music21 import expressions
        score = _copy.deepcopy(score)
        for mark in list(score.recurse().getElementsByClass(m21tempo.MetronomeMark)):
            if mark.text == 'Rubato' and mark.number is None:
                home = mark.activeSite
                home.replace(mark, expressions.TextExpression('Rubato'))
    parts = list(score.parts)
    busiest = 0.0
    for p in parts:
        ms = list(p.getElementsByClass(stream.Measure))
        counts = [len(m.recurse().notes) for m in ms]
        full = [c for c in counts if c]
        if full:
            busiest = max(busiest, sum(full) / len(full))
    added = None
    if tab is not None:
        tp, frets = tab
        tp = tp.makeNotation()
        import taps as TP
        TP.tidy(tp)
        score.insert(0, tp)
        added = tp
    if busiest > DENSE_NOTES:
        for i, m in enumerate(score.parts[0].getElementsByClass(stream.Measure)):
            if i and i % PRINT_BARS == 0:
                m.insert(0, layout.SystemLayout(isNew=True))
    write_xml(score, path)
    if added is not None:
        _tab_numbers(path, tab[1])
        score.remove(added)
    return path


def write_xml(score, path) -> None:
    """MusicXML 로 저장. 악보에서 옮긴 음(영상 TAB 의 셋잇단 등)이 music21 이 적을 수 없는 길이 조합이면
    16분·셋잇단 격자로, 그래도 안 되면 16분 격자로 맞춰 다시 쓴다 (예전엔 이 오류로 영상 악보 전체를 버렸다)."""
    from music21.musicxml.xmlObjects import MusicXMLExportException
    import marks as MK
    for p in score.parts:            # 슬라이드·이음줄 표시 (set_mark) → 다음 음까지
        MK.connect(p)
    for divisors in (None, (4, 3), (4,)):
        try:
            if divisors:
                print(f"[score] inexpressible durations: quantize to {divisors}", flush=True)
                for p in score.parts:
                    for m in p.getElementsByClass(stream.Measure):
                        m.quantize(divisors, processOffsets=True, processDurations=True, inPlace=True, recurse=True)
                # 격자에 맞추며 생긴 아주 짧은 조각(2048분음표 등)은 지운다
                for el in list(score.recurse().notesAndRests):
                    if 0 < el.quarterLength < 1 / 16 or el.duration.type in ("inexpressible", "2048th", "1024th",
                                                                             "512th", "256th", "128th"):
                        el.activeSite.remove(el)
            score.write("musicxml", fp=str(path))
            return
        except MusicXMLExportException:
            if divisors == (4,):
                raise

def build_score(an: dict, level: str, out, title="소리악보", edits: list[dict] | None = None) -> dict:
    """Write <out>.musicxml, <out>.mid and <out>_tab.gp5 (full score) from analysis.json data.

    Only the parts the song actually has (rhythm.parts_present: requested sources x transcribed notes).
    Every line goes through rhythm.py first, so the notation reads like a written score, not a piano roll.
    Easy level: the guitar accompaniment and the bass are rewritten from the chord progression.
    """
    import analysis as A
    import chords as ch
    import edits as E
    import fretted
    import melody as mel
    import multi
    import rhythm as R
    out = Path(out)

    grid = A.GridInfo(an["grid"])
    bpb = grid.num_beats
    present = R.parts_present(an)
    segs, ckey = A.chord_data(an)
    scale = ckey.scale
    off = R.bar_offset(an)                                  # 마디 1 = 틱 0 (모든 편성 공통)
    measure = R.bars(an, off)                               # int(한 마디 틱) 그대로 + 곡 중간 박자표 바뀜
    ts = measure.time_signatures()
    segs = E.apply_chords(segs, edits, measure, off)        # 3-3: 코드 수정은 반주를 만들기 전에

    preserve_heard_pitches = A.preserves_heard_pitches(an, level)
    has_heard_guitar = bool(A.events(an, "guitar", level)) if preserve_heard_pitches else True
    gtr = R.guitar_events(an, level, segs) if present["guitar"] and has_heard_guitar else []
    import accomp as AC
    import balance
    rewritten = False
    style_at = AC.style_lookup(edits, ("accomp",), measure, off)     # 반주법 수정(set_style)
    if gtr and (style_at or (level == "easy" and present["vocals"])):  # 쉬운 버전 반주: 곡에 맞는 주법으로 새로 씀
        tr = A.events(an, "guitar", "faithful")
        gtr = AC.write(segs, an, "guitar", level, "auto", style_at, R.strum_density(tr, bpb) if tr else None)
        rewritten = True
    voc = R.melody_line(an, level) if present["vocals"] else []
    bas = R.bass_line(an, level, segs) if present["bass"] else []
    drm = R.drum_events(an, level) if present["drums"] else []
    pno = R.piano_events(an, level) if present.get("piano") else []
    as_written = level == "faithful" and bool((an.get("sheet") or {}).get("video"))   # 영상 악보 그대로(3-9): 적힌 음을 코드에 맞춰 바꾸지 않는다
    # 통째로 들은 곡(피아노 독주·합주)은 들은 음 그대로: 코드에 맞춰 옮긴 음이 거의 다 틀렸다 (합주 17곡 정밀 81→86, 88→91)
    as_heard = level == "faithful" and (R.solo_piano(an) or R.is_ensemble(an))
    if pno and not as_written and not as_heard and not preserve_heard_pitches:
        pno, _ = ch.clean_chords(pno, segs, scale)
    k = 0
    if voc:
        if an.get("lead") or (an.get("sheet") or {}).get("video"):   # 영상 악보(3-9)는 적힌 높이 그대로, 악기 선율은 들린 높이 그대로 (남자 노래처럼 올리지 않음)
            k = 0
        elif an.get("sung"):         # 노래: 들린 높이 그대로 (낮은 노래만 한 옥타브 위 + 아래 8), 음역 때문에 접는 음 없이
            k = mel.voice_shift(voc)
            voc = mel.apply_shift(voc, k, 96, 43)
        else:
            k = mel.melody_shift(voc, gtr or pno, 84)
            voc = mel.apply_shift(voc, k, 84, 55)

    # 2-2: chord progression first, then snap stray notes to it
    moved_v = moved_b = dropped_g = 0
    if not as_written:
        if not preserve_heard_pitches:
            if not as_heard:
                voc, moved_v = ch.snap_line(voc, segs, scale, max_len=2 * GRID)
            bas, moved_b = ch.snap_line(bas, segs, scale, max_len=2 * GRID)
            gtr, dropped_g = ch.clean_chords(gtr, segs, scale)
        if gtr and an.get("origin") != "sheet":
            gtr, n_far = fretted.reachable(gtr)
            dropped_g += n_far
    if rewritten:                                           # 3-7: 새로 쓴 반주는 멜로디 아래로 (채보한 연주는 그대로)
        gtr = balance.keep_under(gtr, voc)

    gtr, voc, bas, drm, pno = ([(t + off, l, p) for t, l, p in ev if t + off >= 0] for ev in (gtr, voc, bas, drm, pno))
    words: dict[int, str] = {}
    if an.get("sung") and present["vocals"] and an.get("lyrics") and (an.get("lyrics_sheet") or not an.get("lead")):   # 들린 가사(또는 가사 악보)를 음표에 짝짓는다
        import lyrics as L
        heard = an["lyrics"] if an.get("lyrics_sheet") else L.fix_repeats(an["lyrics"])
        voc, words = L.sing(voc, heard, an["melody"], off, grid.tempo, GRID if level == "faithful" else 2 * GRID, bool(an.get("lyrics_sheet")))
    roles = E.apply_parts({"melody": voc, "accomp": gtr, "piano": pno, "bass": bas, "drums": drm}, edits, measure)   # 3-3
    voc, gtr, pno, bas, drm = roles["melody"], roles["accomp"], roles["piano"], roles["bass"], roles["drums"]
    import lyrics as L
    # 가사: 가사 악보(사진·PDF)가 있으면 그 글자, 없으면 들리는 대로 (2026-12-29 사용자 "일단 최대한 가사가 들리는 대로 넣어줘").
    # sung 표시가 없는 예전 채보는 예전처럼 가사 악보가 있을 때만 (고친 음의 자리가 흔들리지 않게).
    lyr = L.rehome(words, voc) if an.get("sung") else L.attach(voc, an.get("lyrics") or [], off, keep_all=True) if present["vocals"] and an.get("lyrics_sheet") else {}
    allev = gtr + voc + bas + drm + pno
    if not allev:
        raise ValueError("만들 음표가 없습니다")
    end = max(e[0] + e[1] for e in allev)
    end = R.bar_start(measure, R.bar_number(measure, max(end - 1, 0)) + 1)      # 마디선에서 끝나면 빈 마디를 더하지 않는다
    bpm = E.tempo(edits, (an.get("printed_meter") or {}).get("quarter_tempo", grid.tempo))

    # the key the chords were extracted in (chord names match) + 곡 중간 조 바뀜 (악보에서 옮긴 곡은 적힌 조표 그대로라 안 함)
    keys = ch.key_sections(voc + gtr + pno + bas, ckey, measure, ch.shifted(segs, off)) \
        if not as_written and an.get("origin") != "sheet" else [(0, ckey)]
    ks = [(t, k.m21()) for t, k in keys]
    md = metadata.Metadata(title=title)
    md.composer = "소리악보 자동 채보 · " + levels.label(level)
    score = stream.Score()
    score.insert(0, md)
    parts = []
    import taps as TP                                       # 3-19: 기타의 "탁" 소리 → x 표
    gtr_x, xs = TP.place(gtr, TP.ticks(an, off, level)) if gtr and not rewritten else (gtr, {})
    import legato as LG                                     # 해머링·풀링(이음줄)·슬라이드(선)
    slurs = LG.ticks(an, off, level) if gtr and not rewritten else []
    groups = []
    import orchestra as OR
    own = OR.split(an, voc, pno, off) if pno and R.is_ensemble(an) else None
    if own:                                                  # 합주곡: 들린 악기대로 보표를 나눈다 (피아노 독주로 시작하는 곡 등)
        orchestra_parts(own, parts, groups, ts, end, ks)
        # 아래의 '멜로디 + 합주 큰보표'는 쓰지 않는다
    four = OR.quartet(an, voc, pno) if pno and not own and level == "faithful" and R.is_ensemble(an) else None
    if four:                                                 # 현악 4중주: 네 악기 보표
        quartet_parts(four, parts, groups, ts, end, ks)
        own = True
    if voc and not own:
        lead = {f: (ko, make) for (f, ko, _), make in zip(multi.FAMILIES, (
            instrument.Piano, instrument.AcousticGuitar, instrument.Violin, instrument.Trumpet, instrument.Clarinet,
            instrument.Flute))}.get(an.get("lead"))          # 합주곡(3-8): 선율을 맡은 악기 무리
        v_name, v_inst = (f"멜로디 ({lead[0]})", lead[1]()) if lead else ("보컬", instrument.Vocalist())
        if an.get("lead") == "melody":                       # 반주 음원(MR)의 멜로디 악기 (악기 이름은 모름)
            v_name, v_inst = "멜로디", instrument.Flute()
        if lead and v_inst.transposition is not None:        # 실음으로 적는다
            v_inst.transposition = None
        parts.append(build_part(v_name, v_inst, voc, clef.TrebleClef(), ts, end, ks=ks, lyrics=lyr))
        if k == 12:                 # 남자 노래: 보이는 자리는 그대로, 높이음자리표 아래 8 (한 옥타브 낮게 소리남) — 실음으로 적는다
            sound_octave_lower(parts[-1])
    if pno and not own and an.get('piano_fidelity_v2') and level=='faithful':
        import piano_fidelity as PF
        rh,lh = R.written_hands(an,pno,off)
        ps_r = PF.staff('피아노',rh,clef.TrebleClef(),ts,end,ks)
        ps_l = PF.staff('피아노',lh,clef.BassClef(),ts,end,ks)
        parts += [ps_r,ps_l]
        groups.append(layout.StaffGroup([ps_r,ps_l],name='피아노',abbreviation='Pno.',symbol='brace',barTogether=True))
    elif pno and not own:   # 큰보표: 가운데 도(60)부터 오른손
        # 오른손: 멜로디(꼬리 위)와 반주(꼬리 아래)를 나눠 적는다 (rhythm.piano_melody — 편곡의 멜로디와 같은 규칙)
        timing_scale = 2 if not an.get("piano_left") and (an.get("printed_meter") or {}).get("tracked_subdivision") == "eighth" else 1
        hand_input = [(t * timing_scale, length * timing_scale, ps) for t, length, ps in pno]
        mel = {(t, ps[0]) for t, _, ps in R.piano_melody(hand_input, TPB)}
        hands = R.written_hands(an, pno, off)
        if not hands and not R.is_ensemble(an):
            mel = R.run_melody(hand_input, mel, TPB)
        if hands:                                # 원본 악보의 보표 그대로, 멜로디는 오른손 보표에서만
            mel = {(t, ps[0]) for t, _, ps in R.piano_melody(hands[0], TPB)}
        ensemble = R.is_ensemble(an)
        rh, lh = hands or (R.ensemble_hands(hand_input) if ensemble else R.split_hands(hand_input, TPB, mel))
        rh_mel = [(t, l, [p for p in ps if (t, p) in mel]) for t, l, ps in rh]
        rh_acc = [(t, l, [p for p in ps if (t, p) not in mel]) for t, l, ps in rh]
        rh_mel, rh_acc = [e for e in rh_mel if e[2]], [e for e in rh_acc if e[2]]
        if not hands:                                        # 한 손에 안 닿는 음은 다른 손으로
            rh_acc, lh = HD.fit_hands(rh_acc, [e for e in lh if e[2]], rh_mel)
        if timing_scale != 1:
            rh_mel, rh_acc, lh = ([(t // timing_scale, length // timing_scale, ps) for t, length, ps in ev]
                                  for ev in (rh_mel, rh_acc, lh))
        p_name = "합주" if ensemble else "피아노"
        waves = {t + off for t in an.get("rolled") or []} if level == "faithful" else set()      # 굴려 친 화음
        ps_r = two_voice_part(p_name, instrument.Piano(), rh_mel, rh_acc, clef.TrebleClef(), ts, end, ks=ks, rolled=waves, timing_scale=timing_scale)
        ps_l = build_part(p_name, instrument.Piano(), [e for e in lh if e[2]], clef.BassClef(), ts, end, ks=ks,
                          part_cls=stream.PartStaff, rolled=waves, timing_scale=timing_scale)
        parts += [ps_r, ps_l]
        groups.append(layout.StaffGroup([ps_r, ps_l], name=p_name, abbreviation="합주" if ensemble else "Pno.", symbol="brace", barTogether=True))
    if gtr:
        if (an.get("sheet") or {}).get("video") and voc:      # 영상 악보의 아래 보표(3-9): 무슨 악기인지 모르므로 적힌 높이 그대로
            parts.append(build_part("둘째 선율", instrument.Flute(), gtr, clef.TrebleClef(), ts, end, ks=ks))
        else:
            waves = {t + off for t in an.get("rolled") or []} if level == "faithful" else set()
            up, lo = ([], []) if voc else R.fretted_voices([], gtr_x, int(measure), xs, level)
            if lo:                      # 노래 없는 기타 곡: 위 성부 + 울리는 베이스 (클래식기타 적는 법, rhythm.fretted_voices)
                parts.append(two_voice_part("기타", instrument.AcousticGuitar(), up, lo, clef.Treble8vbClef(), ts, end,
                                            ks=ks, part_cls=stream.Part, rolled=waves))
            else:
                parts.append(build_part("기타", instrument.AcousticGuitar(), gtr_x, clef.Treble8vbClef(), ts, end, ks=ks, rolled=waves))
            TP.mark(parts[-1], xs)
            LG.mark(parts[-1], slurs)
    if bas:
        parts.append(build_part("베이스", instrument.ElectricBass(), bas, clef.Bass8vbClef(), ts, end, ks=ks))
    if drm:
        parts.append(build_part("드럼", instrument.UnpitchedPercussion(), drm, clef.PercussionClef(), ts, end, drums=True))
    rubato = (an.get('printed_meter') or {}).get('rubato_tempo_marks')
    tempo_marks = [(q,b*bpm/an['printed_meter']['quarter_tempo']) for q,b in rubato] if rubato else [(0,bpm)] if an.get('printed_meter') else R.tempo_marks(an,bpm,off)
    add_tempo(parts[0], tempo_marks, measure.compound, precise=bool(an.get("printed_meter")),playback_before=rubato[-1][0] if rubato else 0)
    segs = ch.shifted(segs, off)
    for p in parts:
        score.insert(0, p)
    for g in groups:
        score.insert(0, g)
    if len(parts) > 1 and not groups:
        score.insert(0, layout.StaffGroup(parts, symbol="bracket"))
    ch.respell(score, ckey, segs, TPB, keys)
    score = score.makeNotation()
    drop_empty_voices(score)
    if pno and not own and not an.get("piano_left") and R.middle_run(pno, TPB):     # 왼손이 넘나드는 곳만
        cross_clefs(next(p for p in score.parts if type(next(iter(p.recurse().getElementsByClass(clef.Clef)), None)) is clef.BassClef))
    add_ottava(score)
    TP.tidy(score)
    balance.write_midi(score, out.with_suffix(".mid"), TP.click_part(xs, score) if xs else None, xs)      # 3-7: 코드 이름을 넣기 전에 (넣은 뒤면 화음으로 울린다)
    if (an.get("printed_meter") or {}).get("tracked_subdivision") == "eighth" and pno and not (voc or gtr or bas or drm):
        balance.write_piano_events(out.with_suffix(".mid"), pno, bpm, tempo_marks=tempo_marks)
    # 임시표는 코드 이름을 넣기 전에 (넣은 뒤면 'C#m' 의 G# 이 마디 안 임시표로 세어져 뒤의 G 에 ♮ 가 붙는다),
    # 마디마다 따로 (앞 마디 D# 때문에 다음 마디 D 에 ♮ 를 붙이지 않게)
    for p in score.parts:
        for n in p.recurse().notes:
            for pt in getattr(n, "pitches", ()):
                if pt.accidental is not None and pt.accidental.name == "natural":
                    pt.accidental = None
        for m in p.getElementsByClass(stream.Measure):
            m.makeAccidentals(inPlace=True, overrideStatus=True, cautionaryNotImmediateRepeat=False,
                              useKeySignature=True, searchKeySignatureByContext=True)
    n_symbols = ch.add_symbols(score.parts[0], segs, ckey, TPB, end, keys)   # after bars exist: into each bar
    drop_empty_voices(score)
    if xs:
        TP.tidy(score)                                     # 임시표를 다시 매기며 x 에 붙은 것
    write_xml(score, out.with_suffix(".musicxml"))
    if xs:
        TP.silent_xml(out.with_suffix(".musicxml"))
    try:                     # 인쇄용(PDF): 기타 아래 TAB 보표, 음 많은 곡은 한 줄 4마디 — 안 되면 화면용으로 PDF
        guitar_staff = gtr and not ((an.get("sheet") or {}).get("video") and voc)
        print_version(score, out.with_name(out.name + "_print.musicxml"),
                      tab_part(gtr, level, ts, end, xs, slurs) if guitar_staff else None,
                      quiet_rubato=bool(rubato))
    except Exception as e:  # noqa: BLE001
        print(f"[score] print version skipped: {e!r}", flush=True)
    tab_path = None
    if gtr:   # TAB that matches the staff (the Guitab tab is at the raw rhythm / old tempo)
        tab_path = out.with_name(out.name + "_tab.gp5")
        fretted.write_gp5([("Guitar", "guitar", fretted.with_taps(fretted.fret_events(gtr, level, fretted.guitar_strings()), xs), False)],
                          segs, ckey, bpm, measure, TPB, end, title, tab_path)
    parts_path = out.with_name(out.name + "_parts.json")
    E.write_parts(parts_path, roles, segs, ckey, measure, bpm, {"melody": -12} if k == 12 and voc else None)
    return {"key": str(keys[0][1]), "chord_key": str(ckey), "chords": ch.to_json(segs, ckey, TPB), "chord_symbols": n_symbols,
            "parts": [p for p, ev in (("vocals", voc), ("piano", pno), ("guitar", gtr), ("bass", bas), ("drums", drm)) if ev],
            "lyrics": len(lyr), "lyrics_heard": bool(lyr) and not an.get("lyrics_sheet"), "taps": len(xs),
            "tab_gp5": str(tab_path) if tab_path else None, "parts_json": str(parts_path),
            "edits": E.describe(edits),
            "tempo_fix": an.get("tempo_fix", 1.0),
            "chord_tone_ratio": {"guitar": ch.chord_tone_ratio(gtr, segs), "bass": ch.chord_tone_ratio(bas, segs)},
            "snapped": {"vocal": moved_v, "bass": moved_b, "guitar_dropped": dropped_g},
            "vocal_octave_shift": k, "tempo": bpm, "time_signature": measure.name,
            "meter_changes": [list(r) for r in measure.runs],
            "key_changes": [[R.bar_number(measure, t), str(k)] for t, k in keys[1:]],
            "measures": R.bar_number(measure, end) - 1,
            "notes": {"vocal": len(voc), "guitar": sum(len(e[2]) for e in gtr), "bass": len(bas),
                      "piano": sum(len(e[2]) for e in pno),
                      "drums": sum(len(e[2]) for e in drm)}}


def main():
    ap = argparse.ArgumentParser(description="총보: analysis.json 하나로, 또는 stems + 원본 Guitab 탭으로")
    ap.add_argument("--analysis", help="analysis.json (pipeline 이 저장)")
    ap.add_argument("--stems")
    ap.add_argument("--guitar_gp5", help="raw Guitab tab (with --stems)")
    ap.add_argument("--level", choices=("easy", "faithful"), default="easy")
    ap.add_argument("--out", required=True, help="output path without extension")
    ap.add_argument("--title", default="소리악보")
    a = ap.parse_args()
    import analysis as A
    if a.analysis:
        an = A.load(a.analysis)
    else:
        an = A.build(a.stems, a.guitar_gp5, Path(a.out).parent)
        A.save(an, Path(a.out).parent / "analysis.json")
    print(build_score(an, a.level, a.out, a.title))


if __name__ == "__main__":
    main()
