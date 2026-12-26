"""TAB for the fretted parts of a free instrumentation (guitar, classical guitar, ukulele) -> one Guitar Pro file.

Ukulele: standard re-entrant tuning G4 C4 E4 A4 (string 1 = A4 ... string 4 = G4), and every chord change carries the
common ukulele chord shape (C = 0003, Am = 2000, F = 2010, G = 0232 ...) so MuseScore draws the chord diagram.
Each note or chord gets the string/fret with the least hand movement (same search as fingering.py).
MuseScore 3 turns the .gp5 into the TAB PDF exactly like the guitar TAB of the transcription.
"""
from __future__ import annotations

import guitarpro as gp
from guitarpro import models as gm

import chords as ch
from fingering import MODES, beat_candidates


def fold(p: int, lo: int, hi: int) -> int:
    while p > hi:
        p -= 12
    while p < lo:
        p += 12
    return p

UKULELE = [69, 64, 60, 67]          # string 1..4: A4 E4 C4 G4
GUITAR = [64, 59, 55, 50, 45, 40]   # string 1..6: E4 B3 G3 D3 A2 E2
TUNINGS = {"ukulele": UKULELE, "guitar": GUITAR, "classical": GUITAR}   # 어떤 악기가 줄 악기인지 (기타 조율은 tuning_of)
# 기타 조율 (2026-12-22): 편집 set_tuning 으로 고른다. 1번 줄부터. 화면 web/src/lib/tab.ts TUNINGS 와 같게 둘 것
GUITAR_TUNINGS = {
    "standard": [64, 59, 55, 50, 45, 40],     # E A D G B E
    "drop_d": [64, 59, 55, 50, 45, 38],       # D A D G B E
    "drop_dg": [64, 59, 55, 50, 43, 38],      # D G D G B E (스페인 곡의 클래식기타)
    "half_down": [63, 58, 54, 49, 44, 39],    # E♭ A♭ D♭ G♭ B♭ E♭ (반음 내림)
    "drop_c": [62, 57, 53, 48, 43, 36],       # C G C F A D
    "dadgad": [62, 57, 55, 50, 45, 38],       # D A D G A D
    "open_g": [62, 59, 55, 50, 43, 38],       # D G D G B D
    "open_d": [62, 57, 54, 50, 45, 38],       # D A D F# A D
}
TUNING_NAMES = {"standard": "표준 (EADGBE)", "drop_d": "드롭 D (DADGBE)", "drop_dg": "드롭 D·G (DGDGBE)", "half_down": "반음 내림 (E♭)", "drop_c": "드롭 C (CGCFAD)",
                "dadgad": "DADGAD", "open_g": "오픈 G (DGDGBD)", "open_d": "오픈 D (DADF#AD)"}
CURRENT = "standard"          # pipeline.arrange 가 편곡하는 동안 고른 조율


def guitar_strings() -> list[int]:
    return GUITAR_TUNINGS.get(CURRENT, GUITAR)


def tuning_of(inst: str) -> list[int]:
    return UKULELE if inst == "ukulele" else guitar_strings()
GM_PROGRAM = {"ukulele": 24, "guitar": 25, "classical": 24}   # GM has no ukulele: nylon guitar
MAX_FRET = {"easy": 7, "faithful": 12}
EN = {"ukulele": "Ukulele", "guitar": "Guitar", "classical": "Classical Guitar"}

# Common shapes, written G C E A (string 4 -> 1) like ukulele chord charts. None = muted.
SHAPES: dict[tuple[int, str], tuple[int, int, int, int]] = {
    (0, "maj"): (0, 0, 0, 3), (0, "min"): (0, 3, 3, 3),
    (1, "maj"): (1, 1, 1, 4), (1, "min"): (1, 1, 0, 4),
    (2, "maj"): (2, 2, 2, 0), (2, "min"): (2, 2, 1, 0),
    (3, "maj"): (0, 3, 3, 1), (3, "min"): (3, 3, 2, 1),
    (4, "maj"): (1, 4, 0, 2), (4, "min"): (0, 4, 3, 2),
    (5, "maj"): (2, 0, 1, 0), (5, "min"): (1, 0, 1, 3),
    (6, "maj"): (3, 1, 2, 1), (6, "min"): (2, 1, 2, 0),
    (7, "maj"): (0, 2, 3, 2), (7, "min"): (0, 2, 3, 1),
    (8, "maj"): (5, 3, 4, 3), (8, "min"): (1, 3, 4, 2),
    (9, "maj"): (2, 1, 0, 0), (9, "min"): (2, 0, 0, 0),
    (10, "maj"): (3, 2, 1, 1), (10, "min"): (3, 1, 1, 1),
    (11, "maj"): (4, 3, 2, 2), (11, "min"): (4, 2, 2, 2),
}

# 16th grid -> Guitar Pro durations (longest first): (sixteenths, value, dotted)
_DURS = [(16, 1, False), (12, 2, True), (8, 2, False), (6, 4, True), (4, 4, False), (3, 8, True), (2, 8, False), (1, 16, False)]


def shape_frets(shape) -> list[tuple[int, int]]:
    """(string, fret) list, string 1 first, for a G-C-E-A ordered shape."""
    g, c, e, a = shape
    return [(1, a), (2, e), (3, c), (4, g)]


def shape_pitches(root: int, quality: str) -> list[int] | None:
    """Sounding pitches of the common ukulele shape for a chord (low to high), or None."""
    shape = SHAPES.get((root, quality))
    if shape is None:
        return None
    return sorted(UKULELE[s - 1] + f for s, f in shape_frets(shape))


_BY_PITCHES = {tuple(sorted(UKULELE[s - 1] + f for s, f in shape_frets(sh))): shape_frets(sh) for sh in SHAPES.values()}


def fret_events(events, level: str, tuning=UKULELE):
    """events (tick, length, [pitches]) -> (tick, length, [(string, fret)]) with little hand movement."""
    cfg = dict(MODES[level], max_fret=MAX_FRET[level], max_notes=len(tuning))
    low, high = min(tuning), max(tuning) + cfg["max_fret"]
    out, prev = [], None
    for t, length, ps in events:
        if tuning == UKULELE and tuple(sorted(ps)) in _BY_PITCHES:     # a standard chord shape: keep its fingering
            out.append((t, length, _BY_PITCHES[tuple(sorted(ps))]))
            continue
        ps = sorted({fold(p, low, high) for p in ps}, reverse=True)[: len(tuning)]
        cands = beat_candidates(ps, tuning, cfg)
        while not cands and len(ps) > 1:          # thin the chord from the middle, keep top (melody) and bottom
            ps.pop(len(ps) // 2 if len(ps) > 2 else -1)
            cands = beat_candidates(ps, tuning, cfg)
        if not cands:
            continue
        def move(c):
            if prev is None or c.pos is None:
                return 0
            return abs(c.pos - prev)
        best = min(cands, key=lambda c: c.cost + 0.8 * move(c) + (3 if move(c) > 4 else 0))
        if best.pos is not None:
            prev = best.pos
        out.append((t, length, list(best.frets)))
    return out


def reachable(events, level: str = "faithful") -> tuple[list, int]:
    """기타 한 손에 안 잡히는 화음에서 음을 하나씩 덜어 낸다 (다른 음들이 한 격자로 뭉친 자리, '살아있다는 느낌' 43마디
    E3·F3·C4·F5). 맨 위 음(선율)은 남기고, 다른 옥타브에 같은 음이름이 있는 음부터. TAB 은 이미 이렇게 덜어 내고 있었다."""
    cfg = dict(MODES[level], max_notes=6)
    tuning, out, dropped = guitar_strings(), [], 0
    low, high = min(tuning), max(tuning) + cfg["max_fret"]
    for t, length, ps in events:
        ps = sorted({fold(p, low, 127) for p in ps}, reverse=True)      # 코드에 맞추다 6번 줄 아래로 내려간 음은 한 옥타브 위로
        if ps and ps[0] <= high:
            while len(ps) > 1 and not beat_candidates(ps, tuning, cfg):
                def cost(i):
                    rest = ps[:i] + ps[i + 1:]
                    return (not beat_candidates(rest, tuning, cfg), ps[i] % 12 not in {q % 12 for q in rest}, i == len(ps) - 1, i)
                ps.pop(min(range(1, len(ps)), key=cost))
                dropped += 1
        out.append((t, length, sorted(ps)))
    return out, dropped


def with_taps(fr: list, xs: dict[int, int]) -> list:
    """운지(fret_events)에 막고 치는 소리(taps.place 의 자리)를 얹는다: 안 쓰는 줄에 (줄, None) → TAB 의 X."""
    if not xs:
        return fr
    out, starts = [], sorted({*(e[0] for e in fr), *xs})
    for t, length, sf in fr:
        cut = next((s for s in starts if t < s < t + length), None)
        sf = list(sf)
        if t in xs:
            used = {s for s, _ in sf}
            s = next((s for s in (3, 4, 2, 5, 1, 6) if s not in used), None)
            if s:
                sf.append((s, None))
        out.append((t, cut - t if cut is not None else length, sf))
    have = {e[0] for e in fr}
    for t in sorted(set(xs) - have):
        nxt = next((s for s in starts if s > t), t + 960)
        out.append((t, min(nxt - t, (t // 960 + 1) * 960 - t), [(3, None)]))
    return sorted(out, key=lambda e: e[0])


def _pieces(start16: int, n16: int, bar16: int):
    """Split a duration into notatable pieces that do not cross the bar line."""
    while n16 > 0:
        room = bar16 - start16 % bar16
        take = min(n16, room)
        for d, value, dotted in _DURS:
            if d <= take and (start16 % d == 0 or d < 4):
                yield start16, d, value, dotted
                start16 += d
                n16 -= d
                break


def _bar_pieces(start16: int, n16: int, starts: list[int]):
    """_pieces 와 같지만 마디마다 길이가 달라도 된다. starts: 마디 시작(16분)과 곡 끝."""
    import bisect
    end = min(start16 + n16, starts[-1])
    while start16 < end:
        b = bisect.bisect_right(starts, start16) - 1
        stop = min(end, starts[b + 1])
        for p16, d, value, dotted in _pieces(start16 - starts[b], stop - start16, starts[b + 1] - starts[b]):
            yield p16 + starts[b], d, value, dotted
        start16 = stop


BEAT = 960                  # 4분음표 틱
_THREE = {160: (16, False), 320: (8, False), 640: (4, False)}
_TWO = {120: (32, False), 240: (16, False), 360: (16, True)}


def _slots(events: list, end: int, starts: list[int]):
    """_slot_items 로 나눈다. 선율의 16분과 반주의 셋잇단이 한 박에 겹치면(대화·작업실의 스윙·셔플 반주) 적을 수 없는 길이가
    남는다 → 그 박의 음만 16분 자리로 옮겨 다시 (2026-12-26)."""
    import subdivide
    G = subdivide.GRID
    evs = [e for e in events if 0 <= e[0] < end]
    for _ in range(4):
        items = _slot_items(evs, end, starts)
        bad = {b for t, n, _ in items if (t % G or n % G) and n not in _THREE and n not in _TWO for b in (t // BEAT, (t + n) // BEAT)}
        if not bad:
            break
        evs = _snap16(evs, bad)
    else:
        items = _slot_items(_snap16(evs, None), end, starts)
    for t, length, fr in items:
        if t % G or length % G:
            value, dotted = (_THREE if length in _THREE else _TWO)[length]
            yield t, length, value, dotted, length in _THREE, fr, True
            continue
        first = True
        for p16, d, value, dotted in _bar_pieces(t // G, length // G, starts):
            yield p16 * G, d * G, value, dotted, False, fr, first
            first = False


def _snap16(evs: list, beats: set[int] | None) -> list:
    """beats(없으면 전부) 안의 음을 16분 자리로. 같은 자리에 모인 음은 줄이 겹치지 않는 것만 합친다."""
    import subdivide
    G, out = subdivide.GRID, {}
    for t, length, fr in sorted(evs, key=lambda e: e[0]):
        if beats is None or t // BEAT in beats:
            t, length = t // G * G, max(G, length // G * G)
        if t in out:
            _, n, had = out[t]
            used = {s for s, _ in had}
            out[t] = (t, max(n, length), [*had, *(x for x in fr if x[0] not in used)])
        else:
            out[t] = (t, length, fr)
    return [out[t] for t in sorted(out)]


def _slot_items(events: list, end: int, starts: list[int]) -> list:
    """fretted events → (틱, 길이, 음표 값, 점, 셋잇단, 음 [(줄, 프렛)] 또는 None, 첫 조각인가). 32분·셋잇단 16분 줄(subdivide)이 있는
    8분 칸은 그 안에서만 채우고, 나머지는 16분 격자 그대로."""
    import subdivide
    G = subdivide.GRID
    evs = sorted((e for e in events if 0 <= e[0] < end), key=lambda e: e[0])
    kinds: dict[int, set[int]] = {}
    for t, _, _ in evs:
        if t % G:
            kinds.setdefault(t // subdivide.CELL, set()).add(160 if t % 160 == 0 else 120 if t % 120 == 0 else 1)
    if any(len(k) > 1 or 1 in k for k in kinds.values()):          # TAB 파일로 적을 수 없는 나눔: 16분 자리로
        evs = [(t // G * G, length, fr) for t, length, fr in evs]
    zone = subdivide.zones([t for t, _, _ in evs])
    fine = any(t % G for t, _, _ in evs)
    lens = subdivide.spans(evs, end)[0] if fine else [max(G, length // G * G) for _, length, _ in evs]
    items, cursor = [], 0

    def rest(a: int, b: int) -> None:
        while a < b:                                       # 쉼표는 묶음의 경계를 넘지 않게
            z = zone(a)
            edge = z[1] if z else next((x for x in range(a // 480 * 480 + 480, b, 480) if zone(x)), b)
            items.append((a, min(b, edge) - a, None))
            a = min(b, edge)
    for i, (t, _, fr) in enumerate(evs):
        stop = min(t + lens[i], evs[i + 1][0] if i + 1 < len(evs) else end)
        if stop > t:
            rest(cursor, t)
            items.append((t, stop - t, fr))
            cursor = stop
    rest(cursor, end)
    return items


def _chord_effect(beat, seg: ch.Segment, key: ch.Key):
    shape = SHAPES.get((seg.root, seg.quality))
    if shape is None:
        return
    c = gm.Chord(length=6)
    c.name = seg.label(key.flats)
    frets = [f for f in shape if f]
    c.firstFret = 1 if not frets or max(frets) <= 4 else min(frets)
    c.strings = [shape[3], shape[2], shape[1], shape[0], -1, -1]   # string 1..6 (ukulele uses 1..4)
    c.show = True
    c.newFormat = True
    beat.effect.chord = c


def write_gp5(tracks: list[tuple[str, str, list, bool]], segs, key: ch.Key, tempo: int, measure: int, tpb: int,
              end_tick: int, title: str, path) -> None:
    """tracks: [(name, instrument, fretted events, show chord diagrams)] -> .gp5
    measure: 한 마디 틱 또는 rhythm.Bars (곡 중간 박자표 바뀜: 마디마다 제 길이)"""
    import bisect
    import rhythm as R
    g16 = tpb // 4
    n_bars = max(1, R.bar_number(measure, max(0, end_tick - 1)))
    starts = [R.bar_start(measure, n) // g16 for n in range(1, n_bars + 2)]      # 마디 시작(16분), 끝 하나 더
    total = starts[-1]
    song = gm.Song()
    song.title = title
    song.tempo = int(round(tempo))
    song.tracks = []
    for i, (name, inst, _, _) in enumerate(tracks, start=1):
        tr = gm.Track(song, number=i, name=name, fretCount=15 if inst == "ukulele" else 20)
        tr.strings = [gm.GuitarString(n, v) for n, v in enumerate(tuning_of(inst), start=1)]
        tr.channel.instrument = GM_PROGRAM[inst]
        tr.channel.channel = i - 1
        tr.channel.effectChannel = i - 1
        tr.measures = []
        song.tracks.append(tr)
    song.measureHeaders = []
    for b in range(n_bars):
        song.newMeasure()
        h = song.measureHeaders[-1]
        h.number = b + 1
        h.timeSignature.numerator = (starts[b + 1] - starts[b]) // 4
        h.timeSignature.denominator.value = 4

    chord_segs = sorted((s for s in segs if s.root >= 0), key=lambda s: s.tick)
    for tr, (_, _, events, diagrams) in zip(song.tracks, tracks):
        nxt_seg = 0
        for tick, _, value, dotted, three, fr, first in _slots(events, total * g16, starts):
            p16 = tick // g16
            voice = tr.measures[bisect.bisect_right(starts, p16) - 1].voices[0]
            beat = gm.Beat(voice)
            beat.duration = gm.Duration(value=value, isDotted=dotted, tuplet=gm.Tuplet(3, 2) if three else gm.Tuplet())
            if fr is None:
                beat.status = gm.BeatStatus.rest
            else:
                beat.status = gm.BeatStatus.normal
                kind = gm.NoteType.normal if first else gm.NoteType.tie
                beat.notes = [gm.Note(beat, value=f or 0, velocity=95, string=s, type=kind if f is not None else gm.NoteType.dead)
                              for s, f in fr if f is not None or first]
                if not beat.notes:
                    beat.status = gm.BeatStatus.rest
            if diagrams and fr is not None and first:   # diagram on the first chord played in each chord
                due = None
                while nxt_seg < len(chord_segs) and chord_segs[nxt_seg].tick // g16 <= p16:
                    due = chord_segs[nxt_seg]
                    nxt_seg += 1
                if due is not None and p16 < (due.tick + due.length) // g16:
                    _chord_effect(beat, due, key)
            voice.beats.append(beat)
    gp.write(song, str(path), encoding="utf-8")   # MuseScore on Linux reads the title as UTF-8
