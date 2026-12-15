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

VERSION = 1


class GridInfo:
    """The parts of score.Grid the arrangers use (no audio needed)."""

    def __init__(self, d: dict):
        self.beats = d["beats"]
        self.origin = d["origin"]
        self.num_beats = d["num_beats"]
        self.tab_shift = d.get("tab_shift", 0)
        self.tempo = d["tempo"]


SOURCES = ("vocals", "guitar", "bass", "drums", "piano")   # what a song can contain (pipeline 이 자동 감지)


def build(stems: str | Path, raw_gp5: str | Path | None, tab_dir: str | Path, sources=None,
          mix: str | Path | None = None, device: str = "cpu") -> dict:
    """sources: the parts the song has (subset of SOURCES). A stem that is not wanted, or whose file is missing
    (guitar solo: no separation), is simply empty. raw_gp5 None = no guitar: the beat grid then comes from the
    whole mix (mix). Vocals also get their lyrics (lyrics.py, Whisper) as "lyrics": [[tick, syllable], ...]."""
    import chords as ch
    import fingering
    import melody as mel
    import rhythm
    from score import TPB, GRID, drum_events, guitar_events, make_grid, monophonic_events, poly_events

    stems, tab_dir = Path(stems), Path(tab_dir)
    want = {s for s in (sources or SOURCES) if s in SOURCES}
    if raw_gp5:
        want.add("guitar")
    else:
        want.discard("guitar")

    def stem(name: str) -> Path | None:
        f = stems / f"{name}.wav"
        return f if name in want and f.exists() else None

    if raw_gp5:
        grid = make_grid(str(stems / "guitar.wav"), stems / "beat_grid.json", device)
    else:
        grid = make_grid(str(mix or stems / "input.wav"), stems / "beat_grid.json", device, guitar=False)

    guitar, fing = {"easy": [], "faithful": []}, {"easy": {}, "faithful": {}}
    for level in ("easy", "faithful") if raw_gp5 else ():
        fixed = tab_dir / f"guitar_{level}.gp5"
        fing[level] = fingering.correct(str(raw_gp5), str(fixed), level)
        guitar[level] = guitar_events(str(fixed), grid.tab_shift)

    melody, quiet, moved, dropped = [], 0, 0, 0
    if stem("vocals"):
        raw, quiet = mel.vocal_notes(str(stem("vocals")))
        fixed_notes, moved, dropped = mel.fix_octaves(raw)
        melody = mel.to_line(fixed_notes, grid)
    bass = monophonic_events(str(stem("bass")), grid, 28, 55, "bottom", min_amp=0.45, min_len=2 * GRID) \
        if stem("bass") else []
    drums = drum_events(str(stem("drums")), grid) if stem("drums") else []
    piano = poly_events(str(stem("piano")), grid) if stem("piano") else []
    lyr = []
    if melody:
        try:
            import lyrics as L
            lyr = L.to_ticks(L.syllables(L.transcribe(str(stem("vocals")), device)), grid)
        except Exception as e:  # noqa: BLE001 — 가사는 덤: 실패해도 악보는 만든다
            import sys
            print(f"[analysis] lyrics skipped: {e!r}", file=sys.stderr)
    segs, key = ch.for_grid(stems, grid, TPB)

    an = {
        "version": VERSION,
        "tpb": TPB,
        "sources": sorted(want),
        "grid": {"beats": [float(b) for b in grid.beats], "origin": int(grid.origin), "num_beats": int(grid.num_beats),
                 "tab_shift": int(grid.tab_shift), "tempo": int(grid.tempo)},
        "melody": melody,
        "vocal_stats": {"noise_removed": quiet + dropped, "octave_slips_fixed": moved},
        "guitar": guitar,
        "fingering": fing,
        "bass": bass,
        "drums": drums,
        "piano": piano,
        "lyrics": lyr,
        "chords": [[s.tick, s.length, s.root, s.quality] + ([s.name] if s.name else []) for s in segs],
        "key": [key.tonic, key.mode],
    }
    rhythm.fix_tempo(an)      # 3-1: half/double tempo check, applied to every part at once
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
