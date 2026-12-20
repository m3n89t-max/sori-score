"""기타의 "탁" 소리 — 줄을 막고 치거나(뮤트 스트로크) 몸통을 두드리는 소리를 악보에 x 표로 (3-19, 2026-12-20).

악기 분리는 이 소리를 드럼 칸으로 보낸다. 드럼이 없는 어쿠스틱 곡('살아있다는 느낌': 드럼 칸 3%·들리는 구간 10%)에서는
"드럼 없음"으로 판단해 통째로 버렸다. 드럼이 없는 기타 곡이면 드럼 칸의 또렷한 타격을 기타의 x 표로 적는다.
음높이가 없는 소리라 음표 목록(파트)에는 넣지 않는다: analysis "taps" = [[틱, 세기], ...] 로 두고 악보를 쓸 때만
기타 보표에 얹는다(마디 속 "몇째 음" 번호·코드·조 판단이 흔들리지 않게).
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

SR = 22050
HOP = 220                  # 10 ms
MIN_HITS = 8               # 곡 전체에서 이만큼은 있어야 주법으로 본다 (한두 번은 잡음)
FLOOR = 0.25               # 또렷한 타격(95 백분위)의 이만큼보다 작으면 새어 나온 소리
OF_GUITAR = 0.12           # 기타 소리 봉우리(95 백분위)에 견줘 이만큼은 커야
OFF_GRID = 0.14            # 16분 자리에서 이만큼(박) 넘게 벗어난 것은 뺀다
BRIGHT = 900.0             # 소리 무게중심(Hz): 이보다 낮으면 기타 저음이 새어 나온 것
NOISY = 0.08               # 소리가 여러 높이에 고르게 퍼진 정도: 탁 소리 0.2~0.5, 영상에 깔린 메트로놈 "삐" 0.015 (마리아 루이사)
STRINGS = (55, 50, 59, 45, 64, 40)      # x 를 적을 자리: 3·4·2·5·1·6번 줄 개방현 높이 중 그 순간 안 쓰는 것


def _peaks(y: np.ndarray, frames: np.ndarray) -> np.ndarray:
    return np.array([float(np.abs(y[f * HOP: f * HOP + int(0.08 * SR)]).max(initial=0.0)) for f in frames])


def hits(drums, guitar) -> list[tuple[float, float]]:
    """드럼 칸 소리에서 또렷한 타격 [(시각 초, 세기 0~1)]."""
    import librosa
    env = librosa.onset.onset_strength(y=drums, sr=SR, hop_length=HOP)
    if not len(env) or env.max() <= 0:
        return []
    fr = librosa.onset.onset_detect(onset_envelope=env, sr=SR, hop_length=HOP, units="frames", delta=0.1)
    if len(fr) < MIN_HITS:
        return []
    pk = _peaks(drums, fr)
    ref = float(np.percentile(pk, 95))
    g = np.abs(guitar[: len(guitar) // SR * SR]).reshape(-1, SR).max(axis=1) if len(guitar) >= SR else np.array([0.0])
    need = max(FLOOR * ref, OF_GUITAR * float(np.percentile(g, 95)))
    S = np.abs(librosa.stft(drums, n_fft=1024, hop_length=HOP))
    f = librosa.fft_frequencies(sr=SR, n_fft=1024)
    out = []
    for k, p in zip(fr, pk):
        s = S[:, k: k + 5].sum(axis=1)
        flat = float(np.exp(np.log(s + 1e-6).mean()) / (s.mean() + 1e-9))
        if p >= need and flat >= NOISY and float((s * f).sum() / (s.sum() + 1e-9)) >= BRIGHT:
            out.append((float(k * HOP / SR), min(1.0, p / (ref + 1e-9))))
    return out


def find(an: dict, stems: str | Path) -> list[list]:
    """analysis 의 박(템포 고친 뒤) 위에 [[틱, 세기], ...]. 드럼이 있는 곡·기타가 없는 곡은 빈 목록."""
    import librosa
    srcs, stems = set(an.get("sources") or ()), Path(stems)
    files = [next((stems / f"{n}{x}" for x in (".wav", ".mp3") if (stems / f"{n}{x}").exists()), None) for n in ("drums", "guitar")]
    beats = np.asarray(an["grid"]["beats"], float)
    if "guitar" not in srcs or "drums" in srcs or an.get("drums") or None in files or len(beats) < 8:
        return []
    dr, gt = (librosa.load(str(x), sr=SR, mono=True)[0] for x in files)
    tpb, origin = an["tpb"], int(an["grid"]["origin"])
    i = np.arange(len(beats))
    by: dict[int, float] = {}
    for t, s in hits(dr, gt):
        if t < beats[0]:                                # 첫 박 앞의 전주는 첫 박 간격으로 이어서
            b = (t - beats[0]) / (beats[1] - beats[0])
        elif t > beats[-1]:
            b = len(beats) - 1 + (t - beats[-1]) / (beats[-1] - beats[-2])
        else:
            b = float(np.interp(t, beats, i))
        q = round(b * 4) / 4
        if abs(b - q) <= OFF_GRID:
            tick = int(round((q - origin) * tpb))
            by[tick] = max(by.get(tick, 0.0), round(s, 2))
    return [[t, s] for t, s in sorted(by.items())] if len(by) >= MIN_HITS else []


def ticks(an: dict, off: int, level: str, unit: int = 240) -> list[int]:
    """악보 좌표(마디 1 = 틱 0)의 x 자리. 쉬운 버전은 반주를 새로 쓰므로 넣지 않는다."""
    if level != "faithful":
        return []
    return sorted({(int(t) + off + unit // 2) // unit * unit for t, _ in an.get("taps") or [] if t + off >= 0})


def place(events: list, at: list[int], tpb: int = 960) -> tuple[list, dict[int, int]]:
    """기타 음표에 x 를 얹는다 → (음표, {틱: x 의 자리 음높이}). 음이 울리는 중이면 거기서 끊고(막는 소리라 줄이 멎는다),
    같은 순간 치는 음이 있으면 함께 적는다."""
    ev = sorted((int(t), int(l), sorted(ps)) for t, l, ps in events)
    have = {t: k for k, (t, _, _) in enumerate(ev)}
    xs: dict[int, int] = {}
    new = []
    for t in at:
        if t in have:
            t0, l, ps = ev[have[t]]
            p = next((q for q in STRINGS if q not in ps and not any(abs(q - x) <= 2 for x in ps)), None)
            if p is None or len(ps) >= 6:
                continue
            ev[have[t]] = (t0, l, sorted([*ps, p]))
            xs[t] = p
        else:
            new.append(t)
            xs[t] = STRINGS[0]
    starts = sorted([*have, *new])
    out = []
    for t, l, ps in ev:
        cut = next((n for n in new if t < n < t + l), None)
        out.append((t, cut - t if cut is not None else l, ps))
    for t in new:
        nxt = next((s for s in starts if s > t), t + tpb)
        out.append((t, min(nxt - t, (t // tpb + 1) * tpb - t), [xs[t]]))    # 박을 넘지 않게
    return sorted(out), xs


def mark(part, xs: dict[int, int], tpb: int = 960) -> None:
    """music21 파트의 그 자리 음머리를 x 로 (소리는 balance.write_midi 가 끄고 click_part 가 타악기로 낸다)."""
    from music21 import chord
    for n in part.recurse().notes:
        p = xs.get(int(round(float(n.getOffsetInHierarchy(part)) * tpb)))
        if p is None:
            continue
        for x in (n.notes if isinstance(n, chord.Chord) else [n]):
            if x.pitch.midi == p:
                x.notehead = "x"


def tidy(score) -> None:
    """마디를 나눈 뒤: 붙임줄로 이어진 x 는 첫 음에만 남기고, x 에는 임시표를 붙이지 않는다."""
    from music21 import chord
    for n in list(score.recurse().notes):
        if not isinstance(n, chord.Chord):
            continue
        for x in [x for x in n.notes if x.notehead == "x"]:
            if x.tie is not None and x.tie.type in ("stop", "continue") and len(n.notes) > 1:
                n.remove(x)
            else:
                x.tie = None
    for n in score.recurse().notes:
        for x in (n.notes if isinstance(n, chord.Chord) else [n]):
            if getattr(x, "notehead", None) == "x" and hasattr(x, "pitch"):
                x.pitch.accidental = None


def click_part(xs: dict[int, int], score, tpb: int = 960):
    """MIDI 에만 넣는 "탁" 소리 파트 (사이드 스틱, GM 37). 마디는 score 의 첫 파트와 같게 (music21 이 마디 있는 파트만 받는다)."""
    from music21 import note, stream
    p = stream.Part(id="taps")
    p.partName = "드럼 (기타 탁)"
    left = sorted(xs)
    for m in score.parts[0].getElementsByClass(stream.Measure):
        a, q = float(m.offset), float(m.barDuration.quarterLength)
        new, at = stream.Measure(number=m.number), 0.0
        for b in [t / tpb - a for t in left if a <= t / tpb < a + q]:
            if b > at:
                new.insert(at, note.Rest(quarterLength=b - at))
            n = note.Unpitched(displayName="C5", quarterLength=0.25)
            n.editorial.drum = 37
            new.insert(b, n)
            at = b + 0.25
        if at < q:
            new.insert(at, note.Rest(quarterLength=q - at))
        p.insert(a, new)
    return p


def silent_xml(path: str | Path) -> None:
    """화면 재생(Verovio)이 x 를 음으로 울리지 않게: 세기 1 로 적어 두면 playback.ts 가 "탁" 소리로 바꾼다."""
    import re
    f = Path(path)
    s = f.read_text(encoding="utf-8")

    def one(m):
        head = re.sub(r'\s(dynamics|end-dynamics)="[^"]*"', "", m.group(1))
        return f'<note{head} dynamics="1">{m.group(2)}</note>' if "<notehead" in m.group(2) and ">x</notehead>" in m.group(2) else m.group(0)
    f.write_text(re.sub(r"<note((?:\s[^>]*)?)>(.*?)</note>", one, s, flags=re.S), encoding="utf-8")
