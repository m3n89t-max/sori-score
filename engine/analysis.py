"""Everything the arrangers need, computed once per song and saved as analysis.json (2-3).

The heavy work (Demucs stems, Guitab, Basic Pitch, beat grid, chords) happens once. score.py, ensemble.py and
orchestrate.py then build any arrangement from this file in seconds, so a user can look at the full score and ask
for "melody on guitar, accompaniment on piano" without the song being separated and transcribed again.

All events are (tick, length_ticks, [midi pitches]) on the shared beat grid (score.TPB ticks per beat), before any
whole-bar offset — the builders shift them so the first note lands in bar 1.

    python engine/analysis.py --stems stems/ --guitar_gp5 guitar.gp5 --tab_dir tab/ --out analysis.json
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np

VERSION = 1


class GridInfo:
    """The parts of score.Grid the arrangers use (no audio needed)."""

    def __init__(self, d: dict):
        self.beats = d["beats"]
        self.origin = d["origin"]
        self.num_beats = d["num_beats"]
        self.tab_shift = d.get("tab_shift", 0)
        self.compound = bool(d.get("compound"))
        self.tempo = d["tempo"]
        self.meters = d.get("meters") or []


SOURCES = ("vocals", "guitar", "bass", "drums", "piano")   # what a song can contain (pipeline 이 자동 감지)


def preserves_heard_pitches(an: dict, level: str) -> bool:
    """New faithful audio analyses keep heard pitches in every arrangement; old jobs keep their rules."""
    return level == "faithful" and bool(an.get("preserve_heard_pitches")) and an.get("origin") != "sheet"


def lead_in(grid, first: float) -> None:
    """박 추적이 첫 음보다 늦게 시작한 곡('살아있다는 느낌': 첫 음 0.2초, 첫 박 5.9초): 첫 박 간격으로 앞을 이어 전주의
    코드·세기도 듣게 한다. 앞에 붙인 만큼 origin 을 옮기므로 마디선과 틱은 그대로다."""
    beats = [float(b) for b in grid.beats]
    if len(beats) < 5:
        return
    step = float(np.median(np.diff(beats[:5])))
    front: list[float] = []
    while (front[0] if front else beats[0]) - first > 0.5 * step and (front[0] if front else beats[0]) - step >= 0:
        front.insert(0, (front[0] if front else beats[0]) - step)
    if front:
        grid.beats = np.asarray(front + beats)
        grid.origin = int(grid.origin) + len(front)


def build(stems: str | Path, raw_gp5: str | Path | None, tab_dir: str | Path, sources=None,
          mix: str | Path | None = None, device: str = "cpu", multi_notes: list | None = None,
          lead_notes: list | None = None, piano_notes: list | None = None, words: list | None = None,
          guitar_notes: list | None = None, heard_parts: dict | None = None,
          weak_low: list | None = None, low_notes: list | None = None, mix_beats: bool = False,
          printed_meter: str | None = None, meter_evidence: dict | None = None) -> dict:
    """sources: the parts the song has (subset of SOURCES). A stem that is not wanted, or whose file is missing
    (guitar solo: no separation), is simply empty. raw_gp5 None = no guitar: the beat grid then comes from the
    whole mix (mix). Vocals also get their lyrics (lyrics.py, Whisper) as "lyrics": [[tick, syllable], ...].
    guitar_notes: [[시작 초, 끝 초, 음], ...] 기타 전용 모델(GAPS)이 들은 음 — 있으면 raw_gp5 대신 박자 위에 TAB 을 새로 만든다.
    heard_parts: 다악기 모델이 들은 파트별 음표 (multi.parts: 초 단위 [시작, 끝, 음, program]) — 있는 파트는 스템 채보 대신 이 음을
    쓴다. 박자·마디선·코드·조·정리·채우기는 모두 우리 것 (관리자 시험 엔진, 노래하는 곡의 신스 반주).
    weak_low: 기타 모델이 약하게 들은 낮은 음, low_notes: 기타가 못 내는 낮은 음 (둘 다 초 단위 [시작, 끝, 음], low_string.py).
    mix_beats: 기타가 작아 베이스를 빼고서야 들린 곡 — 박은 기타 스템이 아니라 원음 전체에서 (기타 스템으로는 두 배로 잡히고 미끄러졌다).
    words: what Whisper already heard in the vocals stem (pipeline's sung check), so it does not run twice."""
    import chords as ch
    import fingering
    import melody as mel
    import rhythm
    from score import TPB, GRID, bass_events, drum_events, guitar_events, make_grid, poly_events

    stems, tab_dir = Path(stems), Path(tab_dir)
    want = {s for s in (sources or SOURCES) if s in SOURCES}
    heard_parts = heard_parts or {}
    lead_stem = "lead" in (sources or ())   # 반주 음원(MR)의 멜로디 악기: other 스템을 멜로디로 (multi.lead_in_other)
    if "guitar" in heard_parts:
        guitar_notes = [n[:3] for n in heard_parts["guitar"]]
    if multi_notes is not None:      # 합주곡(3-8): 원음 전체를 다악기 모델로 채보한 음표 → 멜로디 + 합주(piano 자리)
        want, raw_gp5, guitar_notes = set(), None, None
    if raw_gp5 or guitar_notes:
        want.add("guitar")
    else:
        want.discard("guitar")

    def stem(name: str) -> Path | None:
        f = stems / f"{name}.wav"
        return f if name in want and f.exists() else None

    if (raw_gp5 or guitar_notes) and "guitar" not in heard_parts and not (mix_beats and guitar_notes):
        grid = make_grid(str(stems / "guitar.wav"), stems / "beat_grid.json", device)
    else:
        grid = make_grid(str(mix or stems / "input.wav"), stems / "beat_grid.json", device, guitar=False)
    rolls, tuned = [], None
    alone = bool(guitar_notes) and want == {"guitar"} and not lead_stem and "guitar" not in heard_parts
    if alone:                                      # 기타 한 대뿐인 곡 (solo.py): 조율, 굴려 친 화음
        import solo as SO
        tuned = SO.tuning(guitar_notes)
        guitar_notes, rolls = SO.rolled([n for n in guitar_notes if n[2] >= 40 or tuned != "standard"])
    if piano_notes and multi_notes is None:        # 굴려 친 화음을 한 화음으로 (박도 그 자리에 맞춘다)
        import multi
        piano_notes, rolls = multi.rolled(piano_notes)
    tracked = grid
    try:                             # 슬로우락: ♩=108 의 3/4 로 잡힌 것을 마디선을 옮겨 6/8 로
        import compound
        import steady
        heard = compound._sources(stems)
        grid = compound.fix(grid, stems, heard)
        grid = steady.fix(grid, heard, stems)      # 추적이 중간에 한 박 놓쳐 마디선이 밀린 곡
        if multi_notes is not None:                # 합주곡: 3박·4박을 오가는 곡의 마디선 (barlines.py)
            import barlines
            grid = barlines.fix(grid, str(mix or stems / "input.wav"), [n for n in multi_notes if n[3] != 128])
        if "drums" not in heard:                   # 드럼 없는 독주: 음이 박의 1/3·2/3 자리에 오면 6/8
            solo = guitar_notes or piano_notes or []
            grid = compound.fix_thirds(grid, [n[0] for n in solo])
            if solo and multi_notes is None:      # 낮은 음이 1.5박마다 오는 3/4 → 6/8
                grid = compound.fix_rolls(grid, solo, str(mix or stems / "input.wav"))
            if piano_notes and multi_notes is None and printed_meter:
                grid = compound.from_printed(grid, piano_notes, printed_meter)
                if getattr(grid, 'printed_meter', None) and meter_evidence:
                    import piano_fidelity as PF
                    grid = PF.regrid(grid, piano_notes, meter_evidence)
        if alone and "drums" not in heard:         # 느려졌다 되돌아오는 독주: 박·마디 첫 박을 음표에서 다시
            grid = SO.barlines(grid, guitar_notes)
        grid.backbeat = steady.backbeat(heard, grid)
    except Exception as e:  # noqa: BLE001 — 실패하면 추적한 박 그대로
        import sys
        print(f"[analysis] beat grid check skipped: {e!r}", file=sys.stderr)
    if guitar_notes:
        lead_in(grid, min(n[0] for n in guitar_notes))
        from score import guitar_tab
        raw_gp5 = tab_dir / "guitar.gp5"
        grid.tab_shift = guitar_tab(guitar_notes, grid, raw_gp5)

    guitar, fing = {"easy": [], "faithful": []}, {"easy": {}, "faithful": {}}
    for level in ("easy", "faithful") if raw_gp5 else ():
        fixed = tab_dir / f"guitar_{level}.gp5"
        fing[level] = fingering.correct(str(raw_gp5), str(fixed), level)
        guitar[level] = guitar_events(str(fixed), grid.tab_shift if guitar_notes else tracked.tab_shift)
        if grid is not tracked and not guitar_notes:      # Guitab 이 바로잡기 전 박자로 쓴 TAB
            guitar[level] = compound.move(guitar[level], tracked, grid)
    if guitar_notes and guitar["faithful"] and not want & {"vocals"} and not lead_stem and "guitar" not in heard_parts:
        import subdivide               # 기타 독주: 16분보다 빠른 줄(32분·셋잇단 16분)을 들린 자리로
        guitar["faithful"], fing["fine"] = subdivide.restore(guitar["faithful"], guitar_notes, grid)

    if alone and guitar["faithful"]:
        guitar["faithful"], fing["restored"] = SO.restore(guitar["faithful"], guitar_notes, grid, tuned)

    melody, quiet, moved, dropped = [], 0, 0, 0
    feel = None               # 노래의 리듬: 늦게 들린 정도, 8분 노래인지 16분 엇박 노래인지 (melody.sung_feel)
    if "melody" in heard_parts:
        import multi
        melody = multi.line_events(heard_parts["melody"], grid)
    elif stem("vocals"):
        raw, quiet = mel.vocal_notes(str(stem("vocals")))
        raw, unsung = mel.drop_unsung(raw, str(stem("vocals")))      # 전주의 말소리·끝의 환호
        quiet += unsung
        fixed_notes, moved, dropped = mel.fix_octaves(raw)
        late, unit = mel.sung_feel(fixed_notes, grid)
        feel = {"late": round(late, 3), "unit": unit}
        melody = mel.to_line(fixed_notes, grid, late=late, snug=True)
    if "bass" in heard_parts:
        import multi
        bass = multi.line_events(heard_parts["bass"], grid, top=False)
    else:
        bass = bass_events(str(stem("bass")), grid) if stem("bass") else []   # 저음 보강 (3-6): pYIN 옥타브 확인·빈 곳 채움
        if low_notes and stem("bass"):
            import low_string
            bass = low_string.into_bass(bass, low_notes, grid)
    if "drums" in heard_parts:
        import multi
        drums = multi.drum_hits(heard_parts["drums"], grid)
    else:
        drums = drum_events(str(stem("drums")), grid) if stem("drums") else []
    if multi_notes is None and drums and grid.num_beats == 4 and not getattr(grid, "barlines", False):
        grid.meters = rhythm.drummed_meters(getattr(grid, "meters", []), drums)      # 코드를 마디에 맞추기 전에
    if "piano" in heard_parts:
        import multi
        piano = multi.piano_events(heard_parts["piano"], grid)
    elif piano_notes and "piano" in want:          # 피아노 독주: 다악기 모델 음표 (multi.solo_piano)
        import multi
        piano = multi.piano_events(piano_notes, grid)
    else:
        piano = poly_events(str(stem("piano")), grid) if stem("piano") else []
    lead = None
    if lead_stem and "melody" in heard_parts:      # 노래가 아니라 악기가 부르는 선율
        lead = "melody"
        want.add("lead")
    if lead_stem and not melody:
        import multi
        if lead_notes:                 # 다악기 모델 음표에서 기타·베이스·드럼을 뺀 맨 위 선율 (multi.lead_line)
            melody = multi.lead_line(lead_notes, grid)
        elif (stems / "other.wav").exists():   # 모델을 못 쓰면 other 스템을 Basic Pitch 로
            raw, quiet = mel.vocal_notes(str(stems / "other.wav"))
            fixed_notes, moved, dropped = mel.fix_octaves(raw)
            melody = mel.to_line(fixed_notes, grid)
        if melody:
            lead = "melody"
            want.add("lead")
    if multi_notes is not None:
        import multi
        melody, piano, lead = multi.build(multi_notes, grid)
        import orchestra
        by = orchestra.heard_by(multi_notes, grid)      # 음마다 들린 악기 무리: 총보를 악기대로 나눠 적는다
        drums = multi.drum_part(multi_notes, grid)
        want = {"lead", "piano"} | ({"drums"} if drums else set())
    lyr = []
    if melody and stem("vocals"):
        try:
            import lyrics as L
            lyr = L.to_ticks(L.syllables(L.transcribe(str(stem("vocals")), device) if words is None else words), grid)
        except Exception as e:  # noqa: BLE001 — 가사는 덤: 실패해도 악보는 만든다
            import sys
            print(f"[analysis] lyrics skipped: {e!r}", file=sys.stderr)
    segs, key = ch.for_grid(stems, grid, TPB, guitar["faithful"] + list(piano) or None)   # 소리 + 채보한 반주 음표
    if weak_low and guitar["faithful"]:            # 약하게 들린 낮은 음 가운데 코드의 근음
        import low_string
        guitar["faithful"], fing["low_roots"] = low_string.roots(guitar["faithful"], weak_low, grid, segs)

    an = {
        "version": VERSION,
        "preserve_heard_pitches": True,   # 새 채보부터 적용. 기존 작업의 음 번호와 수정 기록은 유지한다
        **({"printed_meter": grid.printed_meter} if getattr(grid, "printed_meter", None) else {}),
        **({"raw_piano": [list(n) for n in piano_notes]} if piano_notes and getattr(grid, "printed_meter", None) else {}),
        "tpb": TPB,
        "sources": sorted(want),
        **({"heard": sorted(heard_parts)} if heard_parts else {}),   # 스템이 아니라 곡 전체에서 다악기 모델이 들은 파트
        "lead": lead,                 # 합주곡: 멜로디를 맡은 악기 무리 (multi.FAMILIES), MR 멜로디 악기: "melody"
        "grid": {"beats": [float(b) for b in grid.beats], "origin": int(grid.origin), "num_beats": int(grid.num_beats),
                 "tab_shift": int(grid.tab_shift), "tempo": int(grid.tempo),
                 "meters": [list(map(int, m)) for m in getattr(grid, "meters", [])],
                 **({"compound": True} if grid.compound else {}),
                 **({"barlines": True} if getattr(grid, "barlines", False) else {}),
                 **({"tempos": grid.tempos} if getattr(grid, "tempos", None) else {}),      # 곡 중간 빠르기 바뀜 (barlines.half_time)
                 **({"backbeat": grid.backbeat} if getattr(grid, "backbeat", None) else {})},
        "melody": melody,
        **({"heard_by": by} if multi_notes is not None else {}),
        "vocal_stats": {"noise_removed": quiet + dropped, "octave_slips_fixed": moved},
        "guitar": guitar,
        "fingering": fing,
        "bass": bass,
        "drums": drums,
        "piano": piano,
        **({'piano_fidelity_v2':True,'piano_left':PF.left_hand(piano)} if getattr(grid,'piano_fidelity_v2',False) else {}),
        **({"rolled": sorted({grid.ticks(s) for s in rolls})} if rolls and (alone or piano_notes and "piano" in want) else {}),
        **({"tuning": tuned} if tuned and tuned != "standard" else {}),   # 물결표
        "lyrics": lyr,
        **({"feel": feel} if feel else {}),
        "sung": 1,                    # 노래를 들린 높이로 적고 들린 가사를 싣는 새 방식 (예전 채보는 예전 방식 그대로)
        "chords": [[s.tick, s.length, s.root, s.quality] + ([s.name] if s.name else []) for s in segs],
        "key": [key.tonic, key.mode],
        "chord_alts": [getattr(s, "alts", []) for s in segs],   # 코드마다 후보 3개 [근음, 장·단, 점수] (review.py)
    }
    if an.get('piano_fidelity_v2'):
        PF.held_chords(an)
    rhythm.fix_tempo(an)      # 3-1: half/double tempo check, applied to every part at once
    rhythm.fix_sections(an)   # 곡 중간 빠르기 바뀜: 16분투성이 구간만 두 배로 (한 빠르기로 잡힌 박자 추적 보정)
    an["grid"]["meters"] = rhythm.repeat_meters(an) or an["grid"]["meters"]   # 4/4 속 3/4 네 마디 (여섯 박 되풀이)
    try:                      # 3-13: 소리는 울리는데 음표가 빠진 박을 곡의 흐름대로 채운다 (fill.py)
        import fill
        fill.measure(an, stems, mix)
        fill.apply(an)
    except Exception as e:  # noqa: BLE001 — 채우기는 덤: 실패해도 들린 그대로의 악보는 만든다
        import sys
        print(f"[analysis] fill skipped: {e!r}", file=sys.stderr)
    try:                      # 3-19: 드럼 없는 기타 곡의 "탁" 소리(뮤트·몸통 치기)를 x 표로 (taps.py)
        import taps
        an["taps"] = taps.find(an, stems)
    except Exception as e:  # noqa: BLE001 — 덤: 실패해도 악보는 만든다
        import sys
        print(f"[analysis] taps skipped: {e!r}", file=sys.stderr)
    try:                      # 기타 이음줄: 해머링·풀링·슬라이드 (legato.py)
        import legato
        an["legato"] = legato.find(an, stems)
    except Exception as e:  # noqa: BLE001 — 덤: 실패해도 악보는 만든다
        import sys
        print(f"[analysis] legato skipped: {e!r}", file=sys.stderr)
    return an


def save(an: dict, path: str | Path) -> Path:
    path = Path(path)
    path.write_text(json.dumps(an, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return path


def load(path: str | Path) -> dict:
    an = json.loads(Path(path).read_text(encoding="utf-8"))
    if an.get("version") != VERSION:
        raise ValueError(f"analysis.json version {an.get('version')} != {VERSION}; 곡을 다시 변환해 주세요")
    import rhythm
    rhythm.fix_tempo(an)      # files saved before 3-1: same tempo check on load (no-op once applied)
    return an


def events(an: dict, name: str, level: str | None = None) -> list[tuple[int, int, list[int]]]:
    """JSON lists back to (tick, length, [pitches]) tuples."""
    raw = an[name][level] if level else an[name]
    return [(int(t), int(length), [int(p) for p in ps]) for t, length, ps in raw]


def apply_sheet(an: dict, names: list[str]) -> dict:
    """Chord sheet (2-3b): replace the extracted chords with the sheet's, lined up with the audio. In place."""
    import chords as ch
    segs, _ = chord_data(an)
    aligned, stats = ch.align_sheet(segs, names)
    an["chords"] = [[s.tick, s.length, s.root, s.quality] + ([s.name] if s.name else []) for s in aligned]
    an["chord_sheet"] = {"names": list(names), **stats}
    return stats


def chord_data(an: dict):
    import chords as ch
    segs = [ch.Segment(int(c[0]), int(c[1]), int(c[2]), c[3], c[4] if len(c) > 4 else "") for c in an["chords"]]
    return segs, ch.Key(int(an["key"][0]), an["key"][1])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stems", required=True)
    ap.add_argument("--guitar_gp5", required=True, help="raw Guitab tab (fingering is applied here for both levels)")
    ap.add_argument("--tab_dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--sources", default="", help="곡에 있는 파트, 쉼표로 (vocals,guitar,bass,drums). 비우면 전부")
    a = ap.parse_args()
    srcs = [x.strip() for x in a.sources.split(",") if x.strip()] or None
    print(save(build(a.stems, a.guitar_gp5, a.tab_dir, srcs), a.out))


if __name__ == "__main__":
    main()
