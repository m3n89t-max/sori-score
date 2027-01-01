"""Free instrumentation (2-3): any instrument for any role, arranged from analysis.json and the chord progression.

A request is a list of roles, each with an instrument, e.g.
    [{"role": "melody", "instrument": "guitar"}, {"role": "accomp", "instrument": "piano"},
     {"role": "bass", "instrument": "cello"}]

roles
    melody   the vocal melody, moved by octaves into the instrument's range
    harmony  a second voice a third to a sixth under the melody, on chord tones
    accomp   the accompaniment, rewritten from the chord progression in the instrument's idiom.
             Optional "style" (accomp.py): strum / arpeggio / block / boomchick / auto (default: picked for the song;
             guitar and piano at the faithful level keep the transcribed playing, piano_heard.py). edits set_style changes it per bar range.
    bass     easy: chord roots on strong beats / faithful: the transcribed bass line, snapped to the chords

Every part is written at sounding pitch and converted to written pitch at the end, so transposing instruments
(clarinet and trumpet in Bb, alto sax in Eb, horn in F ...) come out right. A piano with two roles is one grand staff.

    python engine/orchestrate.py --analysis analysis.json --parts '[{"role":"melody","instrument":"flute"}, ...]' --out out/score
"""
from __future__ import annotations

import argparse
import levels
import json
from dataclasses import dataclass
from pathlib import Path

from music21 import clef, instrument as m21i, layout, metadata, stream

import accomp as AC
import analysis as A
import balance
import chords as ch
import ensemble
import fretted
import hands as HD
import rhythm as R
import piano_heard as PH
from score import GRID, TPB, add_tempo, build_part, drop_empty_voices, two_voice_part, write_xml

ROLES = ("melody", "harmony", "accomp", "bass")
ROLE_KO = {"melody": "멜로디", "harmony": "화음 선율", "accomp": "반주", "bass": "베이스"}
MAX_PARTS = 6


@dataclass(frozen=True)
class Inst:
    ko: str
    make: type
    clef: type
    lo: int              # sounding range (MIDI)
    hi: int
    poly: bool = False   # can play chords
    family: str = "mono"  # mono | piano | guitar | ukulele | gayageum


def _classical():
    return ensemble._classical()


def _gayageum():
    """music21·GM 에 가야금이 없어 소리는 가장 가까운 고토(GM 107), 이름은 가야금."""
    inst = m21i.Koto()
    inst.instrumentName, inst.instrumentAbbreviation = "Gayageum", "Gyg."
    return inst


CATALOG: dict[str, Inst] = {
    "piano": Inst("피아노", m21i.Piano, clef.TrebleClef, 28, 96, True, "piano"),
    "guitar": Inst("기타", m21i.AcousticGuitar, clef.Treble8vbClef, 40, 83, True, "guitar"),
    "classical": Inst("클래식기타", _classical, clef.Treble8vbClef, 40, 83, True, "guitar"),
    "ukulele": Inst("우쿨렐레", m21i.Ukulele, clef.TrebleClef, 60, 81, True, "ukulele"),
    # 25현 가야금: 곡의 조에 맞춘 7음 조율. 다장조 기본 조율이 E2~A5(25줄), 내림표 조에서는 맨 윗줄이 Ab5
    "gayageum": Inst("가야금", _gayageum, clef.TrebleClef, 40, 80, True, "gayageum"),
    "violin": Inst("바이올린", m21i.Violin, clef.TrebleClef, 55, 93),
    "viola": Inst("비올라", m21i.Viola, clef.AltoClef, 48, 81),
    "cello": Inst("첼로", m21i.Violoncello, clef.BassClef, 36, 72),
    "contrabass": Inst("콘트라베이스", m21i.Contrabass, clef.Bass8vbClef, 28, 55),
    "bass_guitar": Inst("베이스기타", m21i.ElectricBass, clef.Bass8vbClef, 28, 60),
    "flute": Inst("플루트", m21i.Flute, clef.TrebleClef, 60, 93),
    "oboe": Inst("오보에", m21i.Oboe, clef.TrebleClef, 58, 88),
    "clarinet": Inst("클라리넷", m21i.Clarinet, clef.TrebleClef, 50, 86),
    "alto_sax": Inst("알토색소폰", m21i.AltoSaxophone, clef.TrebleClef, 49, 80),
    "tenor_sax": Inst("테너색소폰", m21i.TenorSaxophone, clef.TrebleClef, 44, 75),
    "trumpet": Inst("트럼펫", m21i.Trumpet, clef.TrebleClef, 54, 82),
    "horn": Inst("호른", m21i.Horn, clef.TrebleClef, 41, 77),
    "trombone": Inst("트롬본", m21i.Trombone, clef.BassClef, 40, 72),
    "bassoon": Inst("바순", m21i.Bassoon, clef.BassClef, 34, 72),
}
WINDS = {"flute", "oboe", "clarinet", "alto_sax", "tenor_sax", "trumpet", "horn", "trombone", "bassoon"}
EASY_TRIM = 4   # easy: stay this many semitones under the top of the range


# ---------- small helpers ------------------------------------------------------------------------------------
def fold(p: int, lo: int, hi: int) -> int:
    while p > hi and p - 12 >= lo:
        p -= 12
    while p < lo and p + 12 <= hi:
        p += 12
    return p


def fit_line(events, lo: int, hi: int, target: float = 0.5, full_hi: int | None = None, stay: bool = False):
    """Move a whole line by octaves so most notes fit (centred at `target` of the range).

    Notes still outside are not folded one by one (that breaks the tune, 3-7): the line may first use the whole
    range (`full_hi`), then a phrase (between rests) moves as one; single notes are folded only as a last resort.
    stay: the line is already where it belongs (a harmony under the melody): move it only if it does not fit, and
    down rather than up."""
    if not events:
        return events, 0
    mid = lo + target * (hi - lo)
    full = max(hi, full_hi or hi)
    best = None
    for k in range(-48, 49, 12):
        inside = sum(lo <= ps[0] + k <= full for _, _, ps in events)
        center = abs(sum(ps[0] + k for _, _, ps in events) / len(events) - mid)
        if stay:
            fits = inside >= 0.8 * len(events)
            cand = (fits, k <= 0, -abs(k), k) if fits else (fits, False, inside, k)
        else:
            cand = (inside, -center, k)
        best = cand if best is None or cand > best else best
    k = best[-1]
    phrases: list[list] = []
    for e in events:
        if phrases and e[0] - (phrases[-1][-1][0] + phrases[-1][-1][1]) < TPB:
            phrases[-1].append(e)
        else:
            phrases.append([e])
    out = []
    for ph in phrases:
        # the fewest notes outside; on a tie stay with the rest of the line
        j = min((k, k - 12, k + 12), key=lambda o: (sum(not lo <= ps[0] + o <= full for _, _, ps in ph), abs(o - k)))
        out += [(t, length, [fold(ps[0] + j, lo, full)]) for t, length, ps in ph]
    return out, k


def _strong_ticks(seg: ch.Segment, beats_per_bar: int, step_beats: int):
    """Segment start plus every `step_beats` boundary inside it (bar-aligned)."""
    step = step_beats * TPB
    ts = [seg.tick]
    t = (seg.tick // step + 1) * step
    while t < seg.tick + seg.length:
        ts.append(t)
        t += step
    return ts


def _split(seg: ch.Segment, step_beats: int, beats_per_bar: int):
    ts = _strong_ticks(seg, beats_per_bar, step_beats)
    ends = ts[1:] + [seg.tick + seg.length]
    return list(zip(ts, (b - a for a, b in zip(ts, ends))))




# ---------- role content (sounding pitch) --------------------------------------------------------------------
def _upper(inst: Inst) -> tuple[int, int]:
    """Range for a melody / harmony voice (piano: the right hand)."""
    if inst.family == "gayageum":            # 오른손이 뜯는 가운데~높은 줄
        return 55, inst.hi
    return (55, 88) if inst.family == "piano" else (inst.lo, inst.hi)


def melody_part(line, inst: Inst, level: str):
    lo, hi = _upper(inst)
    return fit_line(line, lo, hi - (EASY_TRIM if level == "easy" else 0), target=0.6, full_hi=hi)[0]


def harmony_part(line, segs, scale, inst: Inst, level: str):
    out = []
    for t, length, ps in line:
        top = ps[0]
        seg = ch.at(segs, t)
        tones = [top - d for d in range(3, 10) if seg and (top - d) % 12 in seg.pcs]
        if not tones:
            tones = [top - d for d in (3, 4) if (top - d) % 12 in scale] or [top - 4]
        out.append((t, length, [max(tones)]))
    lo, hi = _upper(inst)
    return fit_line(out, lo, hi, stay=True)[0]


def bass_part(an, segs, scale, inst: Inst, level: str, beats_per_bar: int):
    lo = max(inst.lo, 28)
    hi = min(inst.hi, lo + 24)
    if level == "faithful" and R.parts_present(an)["bass"]:
        transcribed = R.clean_line(A.events(an, "bass"), level, max_gap=TPB // 2)
        line = transcribed
        if not A.preserves_heard_pitches(an, level):
            line, _ = ch.snap_line(line, segs, scale, max_len=2 * GRID)
        return [(t, length, [fold(ps[0], lo, hi)]) for t, length, ps in line]
    if A.preserves_heard_pitches(an, level):
        return []
    step = 2 if beats_per_bar == 4 else beats_per_bar
    out = []
    for seg in segs:
        if seg.root < 0:
            continue
        for t, length in _split(seg, step, beats_per_bar):
            out.append((t, length, [fold(seg.root + 36, lo, hi)]))
    return out


def on_strings(events, segs, scale):
    """가야금 반주: 줄은 곡의 조(7음)로 맞춰져 있다. 조 밖 음은 왼손으로 줄을 눌러야 하는데 반주는 두 손으로 뜯으므로,
    근음이 아닌 조 밖 음은 같은 코드의 가장 가까운 조 안 음으로 바꾼다 (A단조의 E 코드: G# -> B)."""
    out = []
    for t, length, ps in events:
        seg = ch.at(segs, t)
        new = set()
        for p in ps:
            if seg and p % 12 not in scale and p % 12 != seg.root:
                near = [p + d for d in (-1, 1, -2, 2, -3, 3, -4, 4, -5, 5)
                        if (p + d) % 12 in seg.pcs and (p + d) % 12 in scale]
                p = near[0] if near else p
            new.add(p)
        out.append((t, length, sorted(new)))
    return out


def accomp_part(an, segs, line, inst: Inst, level: str, beats_per_bar: int, has_bass: bool, lo=None, hi=None,
                style: str = "auto", style_at=None):
    lo = inst.lo if lo is None else lo
    hi = inst.hi if hi is None else hi
    family = inst.family
    preserve = A.preserves_heard_pitches(an, level)
    # 반주법(3-5): 정했거나 구간별로 바꿨으면 코드 진행으로 그 주법을 쓴다. auto 면 곡에 맞춰 고르되,
    # 기타 원곡 충실은 채보한 연주 그대로, 한 음 악기의 "길게"는 아래의 움직임 적은 긴 음.
    transcribed = family == "guitar" and level == "faithful" and R.parts_present(an).get("guitar")
    if family == "piano" and level == "faithful" and style == "auto" and not style_at:
        played = PH.accomp(an, segs, ch.Key(*an["key"]).scale, R.melody_line(an, level))
        if played:
            return played
        if preserve:
            return []
    if preserve and family == "guitar" and style == "auto" and not style_at \
            and not A.events(an, "guitar", "faithful"):
        return []
    mono_block = family == "mono" and (style if style != "auto" else AC.choose(an, "mono")) == "block" and not style_at
    if not mono_block and (style != "auto" or style_at or not transcribed):
        gtr_tr = A.events(an, "guitar", "faithful") if R.parts_present(an).get("guitar") else []
        density = R.strum_density(gtr_tr, beats_per_bar) if gtr_tr and level != "easy" else None
        written = AC.write(segs, an, family, level, style, style_at, density, lo, hi)
        if family == "gayageum":
            written = on_strings(written, segs, ch.Key(*an["key"]).scale)
        return balance.keep_under(written, line, lo)   # 3-7
    if inst.family == "guitar":
        gtr = R.guitar_events(an, level, segs)   # easy: chord-pattern strums, faithful: cleaned transcription
        if not preserve:
            gtr, _ = ch.clean_chords(gtr, segs, ch.Key(*an["key"]).scale)
        accomp, _, _ = ensemble.arrange(gtr, line, 3 if has_bass else 2, level, None)
        return accomp
    out, prev = [], None
    # single-line instrument: one sustained chord tone per chord, moving as little as possible
    span_lo, span_hi = lo + (hi - lo) // 4, lo + 3 * (hi - lo) // 4
    for seg in segs:
        if seg.root < 0:
            continue
        cands = [p for p in range(span_lo, span_hi + 1) if p % 12 in seg.pcs]
        if not cands:
            continue
        p = min(cands, key=lambda q: abs(q - prev)) if prev is not None else cands[len(cands) // 2]
        prev = p
        out.append((seg.tick, seg.length, [p]))
    return out


def _merge(*streams):
    """Union of event streams into one (piano staff): same tick -> one chord."""
    by_tick: dict[int, tuple[int, set[int]]] = {}
    for evs in streams:
        for t, length, ps in evs:
            cur = by_tick.get(t)
            by_tick[t] = (min(cur[0], length) if cur else length, (cur[1] if cur else set()) | set(ps))
    return [(t, length, sorted(ps)) for t, (length, ps) in sorted(by_tick.items())]


# ---------- the score --------------------------------------------------------------------------------------
def validate(parts: list[dict]) -> list[dict]:
    if not isinstance(parts, list) or not 1 <= len(parts) <= MAX_PARTS:
        raise ValueError(f"파트는 1~{MAX_PARTS}개여야 합니다")
    out = []
    for p in parts:
        role, inst = p.get("role"), p.get("instrument")
        if role not in ROLES:
            raise ValueError(f"role 은 {ROLES} 중 하나 (받은 값: {role})")
        if inst not in CATALOG:
            raise ValueError(f"instrument 는 {tuple(CATALOG)} 중 하나 (받은 값: {inst})")
        q = {"role": role, "instrument": inst}
        style = p.get("style") or "auto"
        if style not in AC.STYLES:
            raise ValueError(f"style 은 {AC.STYLES} 중 하나 (받은 값: {style})")
        if role == "accomp" and style != "auto":
            q["style"] = style
        out.append(q)
    if not any(p["role"] in ("melody", "accomp") for p in out):
        raise ValueError("멜로디나 반주 중 하나는 있어야 합니다")
    return out


FRETTED_SOLO = ("guitar", "classical", "ukulele")


def one_player(parts: list[dict]) -> str | None:
    """줄 악기 한 대(선율 + 반주를 같은 악기 하나로): 그 악기 이름. 이때는 한 사람이 치므로 보표 하나(두 성부)·TAB 하나로
    쓴다 (2026-12-22: '기타 한 대'가 기타 1·기타 2 두 보표로 나와 두 대처럼 보였다)."""
    if len(parts) != 2 or {p["role"] for p in parts} != {"melody", "accomp"}:
        return None
    inst = parts[0]["instrument"]
    return inst if inst in FRETTED_SOLO and parts[1]["instrument"] == inst else None


def describe(parts: list[dict]) -> str:
    solo = one_player(parts)
    if solo:
        acc = next(p for p in parts if p["role"] == "accomp")
        return f"{CATALOG[solo].ko} 한 대 (멜로디·반주{'·' + AC.STYLE_KO[acc['style']] if acc.get('style') and acc['style'] != 'auto' else ''})"
    return ", ".join(f"{ROLE_KO[p['role']]} {CATALOG[p['instrument']].ko}"
                     + (f"({AC.STYLE_KO[p['style']]})" if p.get("style") else "") for p in parts)


def build(an: dict, parts: list[dict], level: str, out, title: str = "소리악보", edits: list[dict] | None = None) -> dict:
    """Write <out>.musicxml and <out>.mid for the requested instrumentation and return a summary."""
    parts = validate(parts)
    if level not in ("easy", "faithful"):
        raise ValueError("level 은 easy / faithful")
    import edits as E
    grid = A.GridInfo(an["grid"])
    bpb = grid.num_beats
    measure = bpb * TPB
    segs, key = A.chord_data(an)
    scale = key.scale
    off = R.bar_offset(an)
    measure = R.bars(an, off)                               # 곡 중간 박자표 바뀜까지
    segs = E.apply_chords(segs, edits, measure, off)        # 3-3
    melody = R.melody_line(an, level)            # 3-1: rhythm-cleaned; no vocal -> guitar top line
    if not A.preserves_heard_pitches(an, level):
        melody, _ = ch.snap_line(melody, segs, scale, max_len=2 * GRID)
    has_bass = any(p["role"] == "bass" for p in parts)

    # 1) content per requested (role, instrument), sounding pitch
    content: list[tuple[dict, list]] = []
    mel_ref = melody
    import voices as VC
    heard = None
    if VC.wanted(an, level, [p["instrument"] for p in parts]):
        # 같은 기타 여러 대 + 원곡 충실: 들린 음을 높이 순서로 나눈다 (멜로디 > 화음 선율 > 반주 > 베이스 순서로 자리)
        order = sorted(range(len(parts)), key=lambda i: (ROLES.index(parts[i]["role"]), i))
        sung = R.parts_present(an)["vocals"] and parts[order[0]]["role"] == "melody"
        vs, heard = VC.heard_parts(an, len(parts), level, segs, 40, 83, measure, off,
                                   melody_part(melody, CATALOG[parts[order[0]]["instrument"]], level) if sung else None)
        evs: list = [None] * len(parts)
        for rank, i in enumerate(order):
            evs[i] = vs[rank]
        content = [(p, ev) for p, ev in zip(parts, evs)]
    style_at = AC.style_lookup(edits, ("accomp",), measure, off)     # 반주법 수정(set_style)
    if heard:                                    # 반주법을 정했으면 그 반주(곡 전체 또는 정한 마디)는 코드로 쓴다
        top = next((ev for p, ev in content if p["role"] == "melody"), melody)
        for i, (p, ev) in enumerate(content):
            st = p.get("style", "auto")
            if p["role"] != "accomp" or (st == "auto" and not style_at):
                continue
            new = accomp_part(an, segs, top, CATALOG[p["instrument"]], level, bpb, has_bass, style=st, style_at=style_at)
            if st == "auto":
                new = sorted([e for e in ev if not style_at(e[0])] + [e for e in new if style_at(e[0])], key=lambda e: e[0])
            content[i] = (p, new)
    hands = None
    if not heard and all(p["instrument"] == "piano" for p in parts) \
            and sorted(p["role"] for p in parts) in (["accomp", "melody"], ["accomp", "bass", "melody"]):
        # 피아노 한 대: 코드로 새로 짓지 않고 들린 연주를 두 손으로 (piano_heard.py). 반주법을 정했으면 그 주법을 왼손에
        st = next((p.get("style", "auto") for p in parts if p["role"] == "accomp"), "auto")
        gtr_tr = A.events(an, "guitar", "faithful") if R.parts_present(an).get("guitar") else []
        written = [] if A.preserves_heard_pitches(an, level) and st == "auto" and not style_at else AC.write(
            segs, an, "piano", level, st, style_at,
            R.strum_density(gtr_tr, bpb) if gtr_tr and level != "easy" else None)
        sung = melody_part(melody, CATALOG["piano"], level) if R.parts_present(an)["vocals"] else None
        hands = PH.solo(an, level, segs, scale, sung, lambda line: melody_part(line, CATALOG["piano"], level),
                        written, heard=st == "auto")
    if hands:
        mel_ref = hands["melody"]
        inner, left = hands["inner"], hands["left"]
        if style_at:                             # "9~16마디만 아르페지오로": 그 마디만 코드로 새로 쓴다 (왼손 음역)
            new = [e for e in written if style_at(e[0])]
            inner = [e for e in inner if not style_at(e[0])]
            left = sorted([e for e in left if not style_at(e[0])] + new)
        by_role = {"melody": mel_ref, "accomp": inner, "bass": left}
        if not has_bass:
            by_role["accomp"] = _merge(inner, left)
        content = [(p, by_role[p["role"]]) for p in parts]
        heard = {"piano_from": hands["source"]}
    for p in ([] if heard else parts):
        inst = CATALOG[p["instrument"]]
        if p["role"] == "melody":
            ev = melody_part(melody, inst, level)
            if inst.family == "guitar":          # 노래가 쉬는 전주·간주·후주는 기타 가락으로 (voices.solo)
                lead = [(t, l, [fold(ps[0], 52, inst.hi)]) for t, l, ps in VC.solo(an, level, melody)]
                ev = sorted(ev + lead, key=lambda e: e[0])
            mel_ref = ev
        elif p["role"] == "harmony":
            ev = None  # 3-7: built under the melody's final octave, below
        elif p["role"] == "bass":
            ev = bass_part(an, segs, scale, inst, level, bpb)
        else:
            ev = None  # accompaniment needs the melody's final octave (guitar keeps under it)
        content.append((p, ev))
    for i, (p, ev) in enumerate(content):
        if ev is None:
            inst = CATALOG[p["instrument"]]
            if p["role"] == "harmony":
                content[i] = (p, harmony_part(mel_ref, segs, scale, inst, level))
                continue
            content[i] = (p, accomp_part(an, segs, mel_ref, inst, level, bpb, has_bass, style=p.get("style", "auto"),
                                         style_at=style_at))

    # 2) whole-bar offset so the music starts in bar 1 (rhythm.bar_offset: the same bar numbers in every arrangement)
    content = [(p, [(t + off, length, ps) for t, length, ps in ev if t + off >= 0]) for p, ev in content]
    # 3-3: edits by role; a role used twice (two accomp parts) gets the edit on both ("accomp", "accomp 2")
    seen_roles: dict[str, int] = {}
    keyed = []
    for p, ev in content:
        seen_roles[p["role"]] = seen_roles.get(p["role"], 0) + 1
        keyed.append(p["role"] if seen_roles[p["role"]] == 1 else f"{p['role']} {seen_roles[p['role']]}")
    roles = E.apply_parts({k: ev for k, (_, ev) in zip(keyed, content)}, edits, measure)
    content = [(p, roles[k]) for k, (p, _) in zip(keyed, content)]
    allev = [e for _, ev in content for e in ev]
    if not allev:
        raise ValueError("만들 음표가 없습니다")
    end = R.bar_start(measure, R.bar_number(measure, max(e[0] + e[1] for e in allev) - 1) + 1)
    segs = ch.shifted(segs, off)
    bpm = E.tempo(edits, grid.tempo)

    from music21 import key as m21key
    keys = ch.key_sections(allev, key, measure, segs)   # 곡 중간 조 바뀜
    import taps as TP                                   # 3-19: 기타 "탁" 소리 → 들린 반주를 맡은 첫 기타에 x 표
    tapped, xs = next((i for i, (p, ev) in enumerate(content) if ev and p["role"] == "accomp" and not style_at
                       and p["instrument"] in ("guitar", "classical") and p.get("style", "auto") == "auto"), None), {}
    plain = content[tapped][1] if tapped is not None else []
    if tapped is not None:
        ev_x, xs = TP.place(plain, TP.ticks(an, off, level))
        content[tapped] = (content[tapped][0], ev_x)
    import legato as LG                                 # 해머링·풀링·슬라이드: 들린 기타를 그대로 쓴 보표에만
    slurs = LG.ticks(an, off, level) if tapped is not None else []
    # 3) music21 parts; piano roles share one grand staff
    ts = measure.time_signatures()
    counts: dict[str, int] = {}
    for p in parts:
        counts[p["instrument"]] = counts.get(p["instrument"], 0) + 1
    piano_roles = [(p, ev) for p, ev in content if p["instrument"] == "piano"]
    m21parts, groups, seen = [], [], set()
    numbered: dict[str, int] = {}
    solo = one_player(parts)
    for p, ev in content:
        name_inst = p["instrument"]
        inst = CATALOG[name_inst]
        if solo:                                 # 줄 악기 한 대: 선율(꼬리 위)·반주(꼬리 아래) 한 보표
            got = {q["role"]: e for q, e in content}
            up, lo = got["melody"], got["accomp"]
            if not R.parts_present(an)["vocals"]:   # 기타 독주: 위 = 선율 + 안쪽 음, 아래 = 울리는 베이스 (클래식기타 적는 법)
                up, lo = R.fretted_voices(up, lo, int(measure), xs, level)
            part = two_voice_part(inst.ko, inst.make(), up, lo, inst.clef(), ts, end,
                                  ks=[(t, k.m21()) for t, k in keys], part_cls=stream.Part)
            if xs:
                TP.mark(part, xs)
            if not R.parts_present(an)["vocals"]:
                LG.mark(part, slurs)
            m21parts.append(part)
            break
        if name_inst == "piano":
            if "piano" in seen:
                continue
            seen.add("piano")
            if hands:                       # 들린 연주: 오른손 선율(꼬리 위)·아래 음(꼬리 아래), 왼손
                got = {q["role"]: e for q, e in piano_roles}
                in_rh, lh = got["accomp"], got.get("bass")
                if lh is None:
                    in_rh, lh = R.split_hands(in_rh, TPB, set())
                in_rh, lh = HD.fit_hands(in_rh, lh, got["melody"])
                label = "피아노 (" + "·".join(ROLE_KO[q["role"]] for q, _ in piano_roles) + ")"
                ks = [(t, k.m21()) for t, k in keys]
                ps_r = two_voice_part(label, inst.make(), got["melody"], in_rh, clef.TrebleClef(), ts, end, ks=ks)
                ps_l = build_part(label, inst.make(), lh, clef.BassClef(), ts, end, ks=ks, part_cls=stream.PartStaff)
                m21parts += [ps_r, ps_l]
                groups.append(layout.StaffGroup([ps_r, ps_l], name="피아노", abbreviation="Pno.", symbol="brace",
                                                barTogether=True))
                continue
            upper = [e for q, e in piano_roles if q["role"] in ("melody", "harmony")]
            accs = [e for q, e in piano_roles if q["role"] == "accomp"]
            lows = [e for q, e in piano_roles if q["role"] == "bass"]
            if upper:
                rh = _merge(*upper)
                if accs and not lows:   # melody + accompaniment: chords move to the left hand
                    lows = accs          # accomp.py 피아노 반주는 이미 왼손 음역
                elif accs:              # melody + accompaniment + bass: thin chords under the melody
                    rh = _merge(rh, *[[(t, length, [x for x in ps if x < 67][-2:]) for t, length, ps in a] for a in accs])
            else:   # 반주만: 가운데 도(60)를 기준으로 오른손·왼손에 나눈다 (accomp.py 반주는 왼손 음역에서 시작)
                acc = _merge(*accs) if accs else []
                rh = [(t, length, [x for x in ps if x >= 60]) for t, length, ps in acc]
                rh = [e for e in rh if e[2]]
                low = [(t, length, [x for x in ps if x < 60]) for t, length, ps in acc]
                lows = lows + [[e for e in low if e[2]]]
            lh = _merge(*lows) if lows else []
            rh, lh = HD.fit_hands(rh, lh)
            label = "피아노 (" + "·".join(ROLE_KO[q["role"]] for q, _ in piano_roles) + ")"
            ps_r = build_part(label, inst.make(), rh, clef.TrebleClef(), ts, end, part_cls=stream.PartStaff)
            ps_l = build_part(label, inst.make(), lh, clef.BassClef(), ts, end, part_cls=stream.PartStaff)
            m21parts += [ps_r, ps_l]
            groups.append(layout.StaffGroup([ps_r, ps_l], name="피아노", abbreviation="Pno.", symbol="brace",
                                            barTogether=True))
            continue
        numbered[name_inst] = numbered.get(name_inst, 0) + 1
        num = f" {numbered[name_inst]}" if counts[name_inst] > 1 else ""
        label = f"{inst.ko}{num} ({ROLE_KO[p['role']]})"
        if name_inst in WINDS and ev:            # 숨 쉴 자리
            ev = HD.breathe(ev, 60.0 / bpm / TPB)
        clef_cls = inst.clef
        if inst.family == "gayageum" and ev:     # 반주·베이스(낮은 줄)는 낮은음자리표: 멜로디와 나란히 큰보표처럼 읽힌다
            pitches = [x for e in ev for x in e[2]]
            clef_cls = clef.BassClef if sum(pitches) / len(pitches) < 60 else clef.TrebleClef
        m21parts.append(build_part(label, inst.make(), ev, clef_cls(), ts, end))
        if xs and ev is content[tapped][1]:
            TP.mark(m21parts[-1], xs)
        if slurs and ev is content[tapped][1]:
            LG.mark(m21parts[-1], slurs)

    add_tempo(m21parts[0], R.tempo_marks(an, bpm, off), bool(an["grid"].get("compound")))     # 곡 중간 빠르기 바뀜 (rhythm.fix_sections)
    if piano_roles:                              # 줄마다 긴 이름이 자리를 차지하지 않게: 둘째 줄부터는 Pno.
        for mp in m21parts:
            for i in mp.getElementsByClass(m21i.Piano):
                i.partAbbreviation = "Pno."

    score = stream.Score()
    md = metadata.Metadata(title=title)
    md.composer = f"소리악보 자동 편곡 · {describe(parts)} · {levels.label(level)}"
    score.insert(0, md)
    for p in m21parts:
        score.insert(0, p)
    for g in groups:
        score.insert(0, g)
    for p in score.parts:
        if any(True for _ in p.recurse().getElementsByClass(m21key.KeySignature)):
            continue                                    # 들린 피아노(two_voice_part)는 만들 때 이미 넣음
        if not any(isinstance(c, clef.PercussionClef) for c in p.getElementsByClass(clef.Clef)):
            for t_k, k in keys:
                p.insert(t_k / TPB, m21key.KeySignature(k.m21().sharps))
    ch.respell(score, key, segs, TPB, keys)
    score = score.makeNotation()
    out = Path(out)
    drop_empty_voices(score)
    TP.tidy(score)
    balance.write_midi(score, out.with_suffix(".mid"), TP.click_part(xs, score) if xs else None, xs)      # 3-7: sounding pitch, before the chord names (they would sound)
    n_symbols = ch.add_symbols(score.parts[0], segs, key, TPB, end, keys)   # after bars exist: into each bar
    drop_empty_voices(score)
    score.atSoundingPitch = True                                   # everything above was built at sounding pitch
    for p in score.parts:
        p.atSoundingPitch = True
    written = score.toWrittenPitch(inPlace=False)                  # Bb / Eb / F instruments
    drop_empty_voices(written)
    for n in written.recurse().notes:              # drop leftover naturals, then spell accidentals per bar again
        for pt in n.pitches:
            if pt.accidental is not None and pt.accidental.name == "natural":
                pt.accidental = None
    for p in written.parts:
        ks_now = None                              # 조가 바뀐 마디부터는 그 조표로 (늘 첫 조표로 보면 ♮ 가 빠진다)
        for m in p.getElementsByClass(stream.Measure):
            ks_now = next(iter(m.recurse().getElementsByClass(m21key.KeySignature)), ks_now)
            m.makeAccidentals(inPlace=True, overrideStatus=True, cautionaryNotImmediateRepeat=False,
                              useKeySignature=ks_now if ks_now is not None else True)
    if xs:
        TP.tidy(written)
    write_xml(written, out.with_suffix(".musicxml"))      # 셋잇단이 섞인 악보 입력도 저장되게
    if xs:
        TP.silent_xml(out.with_suffix(".musicxml"))
    # TAB for guitar / ukulele parts (ukulele: chord diagrams on the accompaniment)
    tab_tracks = []
    tab_src = list(enumerate(content))
    if solo:                                     # 한 대: TAB 도 한 트랙 (반주에 붙은 x 표 포함)
        got = {q["role"]: (i, e) for i, (q, e) in enumerate(content)}
        acc_i = got["accomp"][0]
        tab_src = [(acc_i, ({"instrument": solo, "role": "accomp"}, _merge(got["melody"][1], plain if xs else got["accomp"][1])))]
        plain = tab_src[0][1][1]
    for i, (p, ev) in tab_src:
        if p["instrument"] in fretted.TUNINGS and ev:
            mine = xs if i == tapped else {}
            ev = plain if mine else ev
            name = fretted.EN[p["instrument"]] if solo else f"{fretted.EN[p['instrument']]} - {p['role'].capitalize()}"   # GP5 text is single-byte
            diagrams = p["instrument"] == "ukulele" and (p["role"] == "accomp" or not any(
                q["instrument"] == "ukulele" and q["role"] == "accomp" for q in parts))
            tab_tracks.append((name, p["instrument"], fretted.with_taps(
                fretted.fret_events(ev, level, fretted.tuning_of(p["instrument"])), mine), diagrams))
    tab_path = None
    if tab_tracks:
        tab_path = out.with_name(out.name + "_tab.gp5")
        fretted.write_gp5(tab_tracks, segs, key, bpm, measure, TPB, end, title, tab_path)
    parts_path = out.with_name(out.name + "_parts.json")
    E.write_parts(parts_path, roles, segs, key, measure, bpm)
    return {"arrangement": "custom", "parts": parts, "tab_gp5": str(tab_path) if tab_path else None, "description": describe(parts),
            "key": str(keys[0][1]), "chord_key": str(key),
            "parts_json": str(parts_path), "edits": E.describe(edits),
            "tempo": bpm, "time_signature": R.bars(an).name, "measures": R.bar_number(measure, end) - 1, "chord_symbols": n_symbols,
            "chords": ch.to_json(segs, key, TPB), "as_heard": heard, "taps": len(xs),
            "notes": {f"{ROLE_KO[p['role']]} {CATALOG[p['instrument']].ko}": sum(len(e[2]) for e in ev)
                      for p, ev in content}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--analysis", required=True)
    ap.add_argument("--parts", required=True, help='JSON: [{"role":"melody","instrument":"flute"}, ...]')
    ap.add_argument("--level", choices=("easy", "faithful"), default="easy")
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="소리악보")
    a = ap.parse_args()
    print(json.dumps(build(A.load(a.analysis), json.loads(a.parts), a.level, a.out, a.title), ensure_ascii=False))


if __name__ == "__main__":
    main()
