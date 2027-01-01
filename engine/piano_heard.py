"""피아노 편곡을 들린 연주에서 만든다 (코드만 보고 반주를 새로 짓지 않는다).

2026-12-19 까지 자유 편성은 원곡 충실이어도 들린 연주를 기타 파트에만 썼다. 피아노 한 대로 "들리는 그대로"를 고르면
채보한 피아노 음을 버리고 코드 진행으로 쿵짝 반주를 지어, 정답 악보와 F1 이 '비밀' 93→54%, '썸머' 87→61% 로 떨어졌다
(사용자: "하나도 안맞는데?"). 시험: sample/piano_heard/measure.py

  solo      피아노 한 대(멜로디+반주[+베이스]): {"melody": 오른손 선율, "inner": 오른손 아래 음, "left": 왼손}
            원곡 충실 = 들린 음 그대로, 쉬운 버전 = 선율 + 들린 왼손을 성긴 격자·두 음까지로 줄인 것
  accomp    다른 악기가 선율을 맡을 때의 피아노 반주: 들린 음에서 그 선율만 뺀 것

재료는 채보한 피아노, 피아노가 없거나 아주 드물면 기타. 둘 다 없거나 반주법을 정했으면 코드로 쓴 반주(written)를
왼손에 둔다 — 예전에는 그 반주의 낮은 음까지 오른손에 얹어 칠 수 없는 악보가 나왔다.
"""
from __future__ import annotations

import bisect
from dataclasses import replace

import analysis as A
import chords as ch
import rhythm as R

TPB = R.TPB
COVER = 0.5          # 피아노가 친 마디가 기타가 친 마디의 이 비율은 되어야 피아노를 재료로
UNDER = (3, 12)      # 노래가 울리는 동안 오른손이 함께 칠 수 있는 음: 노래보다 이만큼 아래
INNER_MAX = 2        # 그때 함께 치는 음 수
HAND_MAX = 4         # 피아노가 아닌 재료(기타·베이스)를 옮길 때 한 손이 한 번에 치는 음 수
LOW = 36             # 왼손에 얹는 베이스의 가장 낮은 음 (C2)
REACH = 12           # 그때 왼손이 한 번에 닿는 폭 (한 옥타브)


def source(an: dict, segs, scale, level: str = "faithful") -> tuple[str, list] | None:
    """(악기, 박자 정리된 들린 음)."""
    present = R.parts_present(an)
    bar = an["grid"]["num_beats"] * TPB

    def bars(ev):
        return len({t // bar for t, _, _ in ev})
    pno = R.piano_events(an, "faithful") if present.get("piano") else []
    gtr = R.guitar_events(an, "faithful", segs) if present.get("guitar") and A.events(an, "guitar", "faithful") else []
    if not pno and not gtr:
        return None
    name, ev = ("piano", pno) if pno and bars(pno) >= COVER * bars(gtr) else ("guitar", gtr)
    if name == "piano" and (R.solo_piano(an) or R.is_ensemble(an)):
        pass                        # 들은 음 그대로 (rhythm.solo_piano, 합주)
    elif an.get("origin") != "sheet" and not A.preserves_heard_pitches(an, level):
        ev, _ = ch.clean_chords(ev, segs, scale)
    elif name == "guitar":          # 악보의 셋잇단: 두 손으로 나누면 적을 수 없는 길이가 생긴다 (선율도 같은 16분 격자)
        ev = R.clean_strums(ev, "faithful", coarse_long=False)
    return name, ev


def _no_overlap(ev: list) -> list:
    """한 손: 같은 자리 음은 한 화음으로, 다음 음이 시작하면 앞 음을 끊는다."""
    by: dict[int, tuple[int, set]] = {}
    for t, l, ps in ev:
        if ps and l > 0:
            cur = by.get(t)
            by[t] = (max(l, cur[0]), cur[1] | set(ps)) if cur else (l, set(ps))
    ticks = sorted(by)
    return [(t, min(by[t][0], ticks[i + 1] - t) if i + 1 < len(ticks) else by[t][0], sorted(by[t][1]))
            for i, t in enumerate(ticks)]


def _hand(ps: list[int]) -> list[int]:
    """왼손이 한 번에 잡을 수 있게: 가장 낮은 음 + 한 옥타브 안의 위쪽 음."""
    near = [p for p in ps if p - ps[0] <= REACH]
    return near if len(near) <= HAND_MAX else [near[0], *near[-(HAND_MAX - 1):]]


def _with_song(line: list, rh: list) -> list:
    """노래(오른손 선율)가 울리는 동안은 바로 아래 음만, 쉬는 동안(전주·간주)은 들린 오른손 음을 그대로."""
    line = sorted(line)
    starts = [t for t, _, _ in line]
    out = []
    for t, l, ps in rh:
        i = bisect.bisect_right(starts, t) - 1
        if i >= 0 and t < line[i][0] + line[i][1]:
            top = line[i][2][0]
            keep = [p for p in ps if UNDER[0] <= top - p <= UNDER[1]][-INNER_MAX:]
        else:
            keep = ps[-HAND_MAX:]
            if i + 1 < len(line):                       # 다음 노래 음이 나오면 손을 비운다
                l = min(l, line[i + 1][0] - t)
        if keep and l > 0:
            out.append((t, l, keep))
    return out


def _bass_notes(bass: list, left: list) -> list:
    """왼손에 얹을 들린 베이스: 센박(1·3박)이거나 왼손이 반 박 안에 아무것도 안 치는 자리만, 낮은 도 위로.
    모두 넣으면 아르페지오 사이사이로 두 옥타브씩 뛴다."""
    at = sorted(t for t, _, _ in left)
    out = []
    for t, l, ps in bass:
        i = bisect.bisect_left(at, t - TPB // 2)
        if t % (2 * TPB) == 0 or i == len(at) or at[i] > t + TPB // 2:
            out.append((t, l, [p + 12 if p < LOW else p for p in ps]))
    return out


def _easy_left(left: list, segs, bpb: int, bpm: float, compound: bool = False) -> list:
    """들린 왼손을 성긴 격자(빠를수록 성기게)로 모아 두 음까지. 왼손이 빈 마디는 코드의 근음·5음을 길게."""
    unit = TPB // 2 if bpm < 80 else TPB if bpm < 140 or bpb % 2 else 2 * TPB
    if compound:                                 # 6/8: 큰 박마다
        unit = TPB * 3 // 2
    bar = bpb * TPB
    slots: dict[int, set] = {}
    for t, _, ps in left:
        slots.setdefault(t // unit * unit, set()).update(ps)
    filled = {t // bar for t in slots}
    for s in segs:
        if s.root < 0:
            continue
        for b in range(s.tick // bar, (s.tick + s.length - 1) // bar + 1):
            if b not in filled:
                root = 36 + s.root if s.root >= 4 else 48 + s.root
                slots[max(s.tick, b * bar)] = {root, root + 7}
    ticks = sorted(slots)
    out = []
    for i, t in enumerate(ticks):
        end = min(ticks[i + 1] if i + 1 < len(ticks) else t + bar, (t // bar + 1) * bar)
        ps = sorted(slots[t])
        near = [p for p in ps if p - ps[0] <= REACH]
        out.append((t, end - t, sorted({near[0], near[-1]})))
    return out


def solo(an: dict, level: str, segs, scale, sung: list | None, fit, written: list,
         heard: bool = True) -> dict:
    """sung: 피아노 음역으로 옮긴 노래(또는 선율 악기) 멜로디. 없는 곡은 들린 연주의 맨 윗소리가 선율.
    fit: 코드로 반주를 쓸 때 선율을 오른손 음역으로 옮기는 함수. 들린 기타는 선율이 가운데 도 아래일 때만 한 옥타브 올린다.
    written: 코드로 쓴 왼손 반주. 들린 피아노·기타가 없거나 heard=False(반주법을 정함)일 때 쓴다."""
    src = source(an, segs, scale, level) if heard else None
    name, ev = src or ("chords", [])
    if src is None and not sung:
        sung = fit(R.melody_line(an, level))
    if name == "guitar" and not sung:
        import voices
        top = R.top_line(ev, "faithful")
        low = sorted(ps[0] for _, _, ps in top)[len(top) // 2] < R.PIANO_SPLIT    # 선율이 가운데 도 아래: 왼손에 묻힌다
        ev, sung = voices.without(ev, top), [(t, l, [ps[0] + 12 * low]) for t, l, ps in top]
    mel = {(t, ps[0]) for t, _, ps in R.piano_melody(ev, TPB)}
    hands = (R.written_hands(an, ev) if name == "piano" else None) or R.split_hands(ev, TPB, mel)
    rh, lh = hands
    if name == "piano" and not an.get("piano_left"):
        mel = R.run_melody(ev, mel, TPB)
    if sung:
        melody, inner = list(sung), _with_song(sung, rh)
    else:
        melody = [(t, l, [p for p in ps if (t, p) in mel]) for t, l, ps in rh]
        inner = [(t, l, [p for p in ps if (t, p) not in mel]) for t, l, ps in rh]
        melody, inner = [e for e in melody if e[2]], [e for e in inner if e[2]]
    if src is None:
        lh = list(written)
    bass = R.bass_line(an, "faithful", segs) if R.parts_present(an)["bass"] and (src or level != "easy") else []
    if bass:
        if not A.preserves_heard_pitches(an, level):
            bass, _ = ch.snap_line(bass, segs, scale, max_len=2 * R.GRID)
        bass = _bass_notes(bass, lh)
        on = {t for t, _, _ in bass}
        if src is None:                          # 들린 베이스가 있는 자리는 코드로 쓴 근음 대신 그 음
            lh = [e for e in lh if len(e[2]) > 1 or e[0] not in on]
        lh = lh + bass
    left = _no_overlap(lh)
    if bass or name != "piano":
        left = [(t, l, _hand(ps)) for t, l, ps in left]
    if level == "easy":
        bpm = float(an["grid"].get("tempo") or 100)
        melody = R.clean_line(melody, "easy")
        whole, heard_left, left, inner = R.bars(an), left, [], []
        for a, b, k in whole.spans(max([t + l for t, l, _ in heard_left] + [s.tick + s.length for s in segs] + [0])):
            part = [(t - a, l, ps) for t, l, ps in heard_left if a <= t < b]
            under = [replace(s, tick=max(s.tick, a) - a, length=min(s.tick + s.length, b) - max(s.tick, a))
                     for s in segs if s.tick < b and s.tick + s.length > a]
            left += [(t + a, l, ps) for t, l, ps in _easy_left(part, under, k, bpm, whole.compound)]
    return {"source": name, "melody": melody, "inner": inner, "left": left}


def accomp(an: dict, segs, scale, line: list) -> list | None:
    """다른 악기가 선율을 맡은 원곡 충실 편곡의 피아노 반주. 노래가 없는 곡은 선율이 된 음을 뺀다."""
    src = source(an, segs, scale)
    if src is None:
        return None
    ev = src[1]
    if not R.parts_present(an)["vocals"]:
        import voices
        ev = voices.without(ev, line)
    return ev or None
