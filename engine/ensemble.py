"""Arrange a song for a guitar duo or trio from the transcription.

guitar 1: the vocal melody, lifted by octaves so it sings above the others
guitar 2: the accompaniment chords (trio: without the bass note)
guitar 3: the bass line (trio only)

Every part is checked against the fingering rules (engine/fingering.py) and thinned until it can be held.
"""
from __future__ import annotations

import argparse
import levels
from pathlib import Path

from music21 import clef, instrument, key, layout, metadata, note, stream

import fingering
import melody as mel
from score import GRID, TPB, _mark, build_part, drop_empty_voices, write_xml

STD = [64, 59, 55, 50, 45, 40]           # standard tuning, string 1 first
RANGE = {"easy": (40, 79), "faithful": (40, 83)}   # E2 .. G5 (fret 15) / B5 (fret 19)
def _classical():
    inst = instrument.AcousticGuitar()
    inst.instrumentName = "Classical Guitar"
    inst.midiProgram = 24  # GM nylon-string guitar
    return inst


INSTRUMENTS = {"guitar": ("기타", instrument.AcousticGuitar, clef.Treble8vbClef),
               "classical": ("클래식기타", _classical, clef.Treble8vbClef)}


def playable(ps, level):
    """Drop inner notes until the chord fits the hand (keeps top and bottom)."""
    cfg = fingering.MODES[level]
    ps = sorted(set(ps), reverse=True)
    import fretted
    while ps and not fingering.beat_candidates(ps, fretted.guitar_strings(), cfg):
        if len(ps) <= 1:
            return []
        ps.pop(len(ps) // 2 if len(ps) > 2 else -1)
    return sorted(ps)


def fold(p, lo, hi):
    while p > hi:
        p -= 12
    while p < lo:
        p += 12
    return p


def melody_at(line, t):
    for s, length, ps in line:
        if s <= t < s + length:
            return ps[0]
    return None


def arrange(gtr, line, n_parts, level, scale=None):
    lo, hi = RANGE[level]
    accomp, bass, harmony = [], [], []
    for t, length, ps in gtr:
        ps = sorted(ps)
        top = melody_at(line, t)
        ceiling = (top - 2) if top else hi
        if n_parts == 4:
            b = fold(ps[0], 40, 55)
            if t % TPB == 0 or (t % (TPB // 2) == 0 and (not bass or bass[-1][2][0] != b)):
                bass.append((t, length, [b]))
            upper = sorted({fold(p, 55, 76) for p in ps[1:]})
            if top:  # harmony voice sits a third to a sixth under the melody
                diat = [top - d for d in (3, 4) if scale is None or (top - d) % 12 in scale]
                cand = [p for p in upper if 3 <= top - p <= 9] or [fold((diat or [top - 4])[0], 55, 76)]
                h = max(cand)
            else:    # melody resting: the harmony voice carries the top of the accompaniment
                h = upper[-1] if upper else None
            if h is not None and (not harmony or harmony[-1][2][0] != h or t % TPB == 0):
                harmony.append((t, length, [h]))
            inner = sorted({fold(p, 48, 67) for p in ps[1:]} - ({h} if h else set()))
            inner = [p for p in inner if p > b and (h is None or p < h)][-2:]
            inner = playable(inner, level)
            if inner:
                accomp.append((t, length, inner))
            continue
        if n_parts == 3:
            b = fold(ps[0], 40, 55)
            on_beat = t % TPB == 0
            on_half = t % (TPB // 2) == 0
            if on_beat or (on_half and (not bass or bass[-1][2][0] != b)):
                bass.append((t, length, [b]))
            top_f = min(74, ceiling)                    # a low melody: fold the chord under it, not above
            rest = [fold(p, max(46, top_f - 24), top_f) for p in ps[1:]]
            rest = sorted({p for p in rest if p <= ceiling and p > b})[-3:]
        else:
            top_f = min(74, ceiling)
            rest = sorted({fold(p, 40, top_f) for p in ps if fold(p, 40, top_f) <= ceiling})
            rest = (rest[:1] + rest[1:][-3:]) if len(rest) > 4 else rest   # bass + up to 3 above
        rest = playable(rest, level)
        if rest:
            accomp.append((t, length, rest))
    return accomp, bass, harmony


def build_ensemble(an: dict, out, parts=3, instrument="guitar", level="easy", title="소리악보",
                   edits: list[dict] | None = None) -> dict:
    """Write <out>.musicxml and <out>.mid for a guitar duo / trio / quartet (from analysis.json data)."""
    import analysis as A
    import chords as ch
    if parts not in (2, 3, 4):
        raise ValueError(f"parts must be 2, 3 or 4, got {parts}")
    if instrument not in INSTRUMENTS or level not in RANGE:
        raise ValueError(f"unknown instrument/level: {instrument}/{level}")

    import edits as E
    import rhythm as R
    grid = A.GridInfo(an["grid"])
    measure = grid.num_beats * TPB
    # 2-2: chord progression first; it gives the key and cleans the melody and the guitar chords
    segs, ckey = A.chord_data(an)
    scale = ckey.scale
    off = R.bar_offset(an)
    measure = R.bars(an, off)                               # 곡 중간 박자표 바뀜까지
    segs = E.apply_chords(segs, edits, measure, off)        # 3-3
    # 3-1: rhythm-cleaned lines; easy level: accompaniment rewritten from the chords; no vocal: guitar top line
    gtr = R.guitar_events(an, level, segs)
    line = R.melody_line(an, level)
    quiet, moved = an["vocal_stats"]["noise_removed"], an["vocal_stats"]["octave_slips_fixed"]
    dropped = 0
    lo, hi = RANGE[level]
    k = mel.melody_shift(line, gtr, hi)
    line = mel.apply_shift(line, k, hi, 52)
    moved_v = dropped_g = 0
    if not A.preserves_heard_pitches(an, level):
        line, moved_v = ch.snap_line(line, segs, scale, max_len=2 * GRID)
        gtr, dropped_g = ch.clean_chords(gtr, segs, scale)
    import voices as VC
    heard = None
    if VC.wanted(an, level, [instrument]):      # 원곡 충실: 들린 음을 그대로 성부로 나눈다 (화음 선율을 짓지 않음)
        vs, heard = VC.heard_parts(an, parts, level, segs, lo, hi, measure, off,      # 노래 멜로디는 위에서 옥타브·코드 맞춘 것
                                   line if R.parts_present(an)["vocals"] else None)
        line = vs[0]
        harmony, accomp, bass = (vs[1], vs[2], vs[3]) if parts == 4 else ([], vs[1], vs[2] if parts == 3 else [])
    else:
        # 노래가 쉬는 전주·간주·후주: 1번이 기타 가락을 맡는다 (안 그러면 후주 내내 비어 곡이 잘린 것처럼 보인다)
        line = sorted(line + [(t, l, [fold(ps[0], 52, hi)]) for t, l, ps in VC.solo(an, level, line)], key=lambda e: e[0])
        accomp, bass, harmony = arrange(gtr, line, parts, level, scale)

    line, accomp, bass, harmony = ([(t + off, l, p) for t, l, p in ev if t + off >= 0]
                                   for ev in (line, accomp, bass, harmony))
    roles = E.apply_parts({"melody": line, "harmony": harmony, "accomp": accomp, "bass": bass}, edits, measure)   # 3-3
    line, harmony, accomp, bass = roles["melody"], roles["harmony"], roles["accomp"], roles["bass"]
    allev = line + accomp + bass + harmony
    if not allev:
        raise ValueError("만들 음표가 없습니다")
    end = R.bar_start(measure, R.bar_number(measure, max(e[0] + e[1] for e in allev) - 1) + 1)
    bpm = E.tempo(edits, grid.tempo)

    keys = ch.key_sections(allev, ckey, measure, ch.shifted(segs, off))   # 곡 중간 조 바뀜
    ks = [(t, k.m21()) for t, k in keys]

    name, inst_cls, clef_cls = INSTRUMENTS[instrument]
    ts = measure.time_signatures()
    if heard:                                     # 들린 그대로 나눈 성부: 높은 순서
        staves = [("1 (멜로디)", line)] + [(str(i + 2), ev) for i, ev in enumerate(
            [harmony, accomp] if parts == 4 else [accomp])] + ([(f"{parts} (베이스)", bass)] if parts >= 3 else [])
        roles_named = [("melody", 1)] + ([("harmony", 2), ("accomp", 3)] if parts == 4 else [("accomp", 2)]) \
            + ([("bass", parts)] if parts >= 3 else [])
    elif parts == 4:
        staves = [("1 (멜로디)", line), ("2 (화음 선율)", harmony), ("3 (반주)", accomp), ("4 (베이스)", bass)]
        roles_named = [("melody", 1), ("harmony", 2), ("accomp", 3), ("bass", 4)]
    else:
        staves = [("1 (멜로디)", line), ("2 (반주)", accomp)] + ([("3 (베이스)", bass)] if parts == 3 else [])
        roles_named = [("melody", 1), ("accomp", 2)] + ([("bass", 3)] if parts == 3 else [])
    m21parts = [build_part(f"{name} {r}", inst_cls(), ev, clef_cls(), ts, end, ks=ks) for r, ev in staves]
    for q, b in R.tempo_marks(an, bpm, off):     # 곡 중간 빠르기 바뀜 (rhythm.fix_sections)
        m21parts[0].insert(q, _mark(b, R.bars(an).compound))
    segs = ch.shifted(segs, off)

    md = metadata.Metadata(title=title)
    md.composer = f"소리악보 자동 편곡 · {name} {parts}중주 · {levels.label(level)}"
    score = stream.Score()
    score.insert(0, md)
    for p in m21parts:
        score.insert(0, p)
    score.insert(0, layout.StaffGroup(m21parts, symbol="bracket"))
    ch.respell(score, ckey, segs, TPB, keys)
    score = score.makeNotation()
    import balance
    out = Path(out)
    drop_empty_voices(score)
    balance.write_midi(score, out.with_suffix(".mid"))      # 3-7: 코드 이름을 넣기 전에 (넣은 뒤면 화음으로 울린다)
    n_symbols = ch.add_symbols(score.parts[0], segs, ckey, TPB, end, keys)   # after bars exist: into each bar
    for p in score.parts:
        for n in p.recurse().notes:
            for pt in getattr(n, "pitches", ()):
                if pt.accidental is not None and pt.accidental.name == "natural":
                    pt.accidental = None
        p.makeAccidentals(inPlace=True, overrideStatus=True, cautionaryNotImmediateRepeat=False)
    drop_empty_voices(score)
    write_xml(score, out.with_suffix(".musicxml"))      # 슬라이드·이음줄·주법 표시도 여기서 이어진다
    parts_path = out.with_name(out.name + "_parts.json")
    E.write_parts(parts_path, {r: ev for r, ev in roles.items() if r in {q for q, _ in roles_named}}, segs, ckey, measure, bpm)
    return {"key": str(keys[0][1]), "chord_key": str(ckey), "chords": ch.to_json(segs, ckey, TPB), "chord_symbols": n_symbols,
            "snapped": {"melody": moved_v, "guitar_dropped": dropped_g}, "parts_json": str(parts_path),
            "edits": E.describe(edits), "as_heard": heard,
            "tempo": bpm, "time_signature": R.bars(an).name, "melody_octave_shift": k,
            "vocal_noise_removed": quiet + dropped, "octave_slips_fixed": moved, "melody_notes": len(line),
            "harmony_notes": len(harmony), "accomp_events": len(accomp), "bass_notes": len(bass),
            "measures": R.bar_number(measure, end) - 1}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--analysis", required=True, help="analysis.json (pipeline / score.py 가 저장)")
    ap.add_argument("--parts", type=int, choices=(2, 3, 4), default=3)
    ap.add_argument("--instrument", choices=INSTRUMENTS, default="guitar")
    ap.add_argument("--level", choices=("easy", "faithful"), default="easy")
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="소리악보")
    a = ap.parse_args()
    import analysis as A
    print(build_ensemble(A.load(a.analysis), a.out, a.parts, a.instrument, a.level, a.title))


if __name__ == "__main__":
    main()
