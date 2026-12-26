"""완성된 악보를 사람이 칠 수 있는지 점검 (모든 악기, 2026-12-19).

악보에 적힌 음을 실제 빠르기(초)로 펼쳐, 악기마다 무리인 자리를 센다. 채보 점수(bench)가 높아도 손이 안 닿거나
너무 빠르면 쓸 수 없는 악보라서 함께 잰다. `check(종류, 이벤트)` 의 이벤트는 [(시작 초, 길이 초, [소리 나는 음...])].

    python engine/playable.py 악보.musicxml
"""
from __future__ import annotations

import sys
from collections import Counter

PIANO_SPAN = 14          # 한 손이 한 번에 닿는 폭: 장9도
ROLLED_SPAN = 26         # 굴려 치는 표시(아르페지오)가 있으면 페달로 두 옥타브까지
PIANO_FINGERS = 5
HAND_LEAP, HAND_TIME = 14, 0.22      # 이만큼(반음) 넘게 옮기는 데 이 초도 없으면 무리
FRET_SPAN = 4            # 개방현을 뺀 손가락 폭(칸): 첫째~넷째 손가락
FRET_LEAP, FRET_TIME = 5, 0.25
REPEAT = 0.085           # 같은 음(줄)을 이보다 빨리 다시 치기
RATE = {"piano": 12.0, "fretted": 9.0, "mono": 9.0}     # 1초에 이어 치는 음 수
BREATH = 11.0            # 관악기: 이 초 넘게 쉼 없이


def _fret_options(ps: list[int], tuning: list[int], max_fret: int = 17):
    from fingering import MODES, beat_candidates
    return beat_candidates(sorted(ps, reverse=True), tuning, dict(MODES["faithful"], max_fret=max_fret, max_notes=len(tuning)))


def check(kind: str, events: list, lo: int = 0, hi: int = 127, tuning: list[int] | None = None, wind: bool = False) -> Counter:
    """kind: piano(한 손) | fretted | mono → 무리인 자리 수 (이름별) 와 'n'(전체 자리)."""
    out: Counter = Counter()
    ev = sorted((e[0], e[1], sorted(set(e[2]))) for e in events if e[2])
    out["n"] = len(ev)
    prev, prev_pos, run, breath = None, None, 0, None
    rolled = {e[0] for e in events if len(e) > 3 and e[3]}
    for t, d, ps in ev:
        bad = set()
        gap = t - prev[0] if prev else 9.0
        if ps[0] < lo or ps[-1] > hi:
            bad.add("음역 밖")
        if kind == "piano":
            if ps[-1] - ps[0] > (ROLLED_SPAN if t in rolled else PIANO_SPAN):
                bad.add("손 안 닿음")
            if len(ps) > PIANO_FINGERS:
                bad.add("음 너무 많음")
            if prev and gap < HAND_TIME and min(abs(ps[0] - prev[2][0]), abs(ps[-1] - prev[2][-1])) > HAND_LEAP:
                bad.add("빠른 큰 이동")
        elif kind == "fretted":
            cands = _fret_options(ps, tuning)
            if not cands:
                bad.add("손 안 닿음")
            else:
                pos = [c.pos for c in cands if c.pos is not None]
                if prev_pos and pos and len(pos) == len(cands) and gap < FRET_TIME:
                    if min(abs(a - b) for a in pos for b in prev_pos) > FRET_LEAP:
                        bad.add("빠른 큰 이동")
                prev_pos = pos or prev_pos
        else:
            if len(ps) > 1:
                bad.add("한 음 악기에 화음")
            if prev and gap < 0.15 and abs(ps[-1] - prev[2][-1]) > 12:
                bad.add("빠른 큰 이동")
        if prev and gap < REPEAT and set(ps) & set(prev[2]):
            bad.add("너무 빠른 반복")
        run = run + 1 if prev and gap < 1 / RATE[kind] else 0
        if run >= 3:
            bad.add("너무 빠름")
        if wind:
            if breath is None or (prev and t - (prev[0] + prev[1]) > 0.12):
                breath = t
            elif t + d - breath > BREATH:
                bad.add("숨 쉴 곳 없음")
                breath = t
        for b in bad:
            out[b] += 1
        out["무리"] += bool(bad)
        prev = (t, d, ps)
    return out


def read(path, tuned: str = "standard") -> list[tuple[str, str, list, dict]]:
    """MusicXML → [(파트 이름, 종류, 이벤트(초), check 인자)]. 피아노는 보표마다(손마다), 드럼·TAB 복사 보표는 뺀다."""
    from music21 import chord, converter, harmony, instrument as m21i, note, stream, tempo
    import orchestrate as O
    from fretted import GUITAR_TUNINGS, UKULELE
    sc = converter.parse(str(path)).toSoundingPitch()
    marks = sorted({(float(m.getOffsetInHierarchy(sc)), m.getQuarterBPM()) for m in sc.recurse().getElementsByClass(tempo.MetronomeMark)
                    if m.getQuarterBPM()}) or [(0.0, 100.0)]
    if marks[0][0] > 0:
        marks.insert(0, (0.0, marks[0][1]))

    def sec(q: float) -> float:
        s = 0.0
        for (a, bpm), nxt in zip(marks, marks[1:] + [(float("inf"), 0)]):
            s += max(0.0, min(q, nxt[0]) - a) * 60 / bpm
        return s
    names = {v.ko: k for k, v in O.CATALOG.items()}
    out = []
    for p in sc.parts:
        inst = p.getInstrument(returnDefault=False)
        name = (p.partName or (inst.partName if inst else "") or "").strip()
        if name == "TAB" or "드럼" in name or isinstance(inst, m21i.UnpitchedPercussion):
            continue
        by: dict[float, list] = {}
        for el in p.recurse().notes:
            if el.duration.isGrace or isinstance(el, harmony.Harmony) or not isinstance(el, (note.Note, chord.Chord)):
                continue
            if el.tie and el.tie.type in ("stop", "continue"):
                continue
            q = float(el.getOffsetInHierarchy(p))
            x = by.setdefault(q, [0.0, set(), False])
            x[2] |= any("Arpeggio" in type(e).__name__ for e in el.expressions)
            x[0] = max(x[0], float(el.duration.quarterLength))
            heads = el.notes if isinstance(el, chord.Chord) else [el]        # x 음머리는 막고 치는 소리(taps.py): 잡는 음이 아니다
            x[1] |= {n.pitch.midi for n in heads if n.notehead != "x"}
        ev = [(sec(q), sec(q + l) - sec(q), sorted(ps), r) for q, (l, ps, r) in sorted(by.items()) if ps]
        key = next((k for ko, k in sorted(names.items(), key=lambda x: -len(x[0])) if ko in name), None)
        if isinstance(p, stream.PartStaff) or key == "piano" or "합주" in name:
            out.append((name or "피아노", "piano", ev, {}))
        elif key in ("guitar", "classical", "ukulele") or (key in (None, "bass_guitar", "contrabass") and "베이스" in name):
            tuning = UKULELE if key == "ukulele" else GUITAR_TUNINGS[tuned] if key in ("guitar", "classical") else [43, 38, 33, 28]
            if key == "contrabass":
                out.append((name, "mono", ev, {"lo": 28, "hi": 60}))
            else:
                out.append((name, "fretted", ev, {"tuning": tuning}))
        elif key and key != "gayageum":
            c = O.CATALOG[key]
            out.append((name, "mono", ev, {"lo": c.lo, "hi": c.hi, "wind": key not in ("violin", "viola", "cello")}))
    return out


def report(path, tuned: str = "standard") -> dict:
    """tuned: 기타 조율 (fretted.GUITAR_TUNINGS). {파트: {무리: %, 까닭: 수}}, '전체': 무리 없는 자리 %"""
    res, n, bad = {}, 0, 0
    for name, kind, ev, kw in read(path, tuned):
        c = check(kind, ev, **kw)
        n, bad = n + c["n"], bad + c["무리"]
        k = name
        while k in res:
            k += "'"
        res[k] = {"자리": c["n"], **{w: v for w, v in c.items() if w not in ("n",)}}
    return {"칠 수 있음": round(100 * (1 - bad / max(1, n)), 1), "파트": res}


if __name__ == "__main__":
    for f in sys.argv[1:]:
        print(f, report(f))
