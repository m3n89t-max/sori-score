"""Arrange a song for a guitar duo or trio from the transcription.

guitar 1: the vocal melody, lifted by octaves so it sings above the others
guitar 2: the accompaniment chords (trio: without the bass note)
guitar 3: the bass line (trio only)

Every part is checked against the fingering rules (engine/fingering.py) and thinned until it can be held.
"""
from __future__ import annotations

import argparse
from pathlib import Path

from music21 import clef, instrument, key, layout, metadata, note, stream, tempo as m21tempo

import fingering
import melody as mel
from score import GRID, TPB, build_part, guitar_events, make_grid

STD = [64, 59, 55, 50, 45, 40]           # standard tuning, string 1 first
RANGE = {"easy": (40, 79), "faithful": (40, 83)}   # E2 .. G5 (fret 15) / B5 (fret 19)
INSTRUMENTS = {"guitar": ("기타", instrument.AcousticGuitar, clef.Treble8vbClef)}


def playable(ps, level):
    """Drop inner notes until the chord fits the hand (keeps top and bottom)."""
    cfg = fingering.MODES[level]
    ps = sorted(set(ps), reverse=True)
    while ps and not fingering.beat_candidates(ps, STD, cfg):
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


def arrange(gtr, line, n_parts, level):
    lo, hi = RANGE[level]
    accomp, bass = [], []
    for t, length, ps in gtr:
        ps = sorted(ps)
        top = melody_at(line, t)
        ceiling = (top - 2) if top else hi
        if n_parts == 3:
            b = fold(ps[0], 40, 55)
            on_beat = t % TPB == 0
            on_half = t % (TPB // 2) == 0
            if on_beat or (on_half and (not bass or bass[-1][2][0] != b)):
                bass.append((t, length, [b]))
            rest = [fold(p, 50, 74) for p in ps[1:]]
            rest = sorted({p for p in rest if p <= ceiling and p > b})[-3:]
        else:
            rest = sorted({fold(p, 40, 74) for p in ps if fold(p, 40, 74) <= ceiling})
            rest = (rest[:1] + rest[1:][-3:]) if len(rest) > 4 else rest   # bass + up to 3 above
        rest = playable(rest, level)
        if rest:
            accomp.append((t, length, rest))
    return accomp, bass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stems", required=True)
    ap.add_argument("--guitar_gp5", required=True)
    ap.add_argument("--parts", type=int, choices=(2, 3), default=3)
    ap.add_argument("--instrument", choices=INSTRUMENTS, default="guitar")
    ap.add_argument("--level", choices=("easy", "faithful"), default="easy")
    ap.add_argument("--out", required=True)
    ap.add_argument("--title", default="소리악보")
    a = ap.parse_args()
    stems = Path(a.stems)

    grid = make_grid(str(stems / "guitar.wav"), stems / "beat_grid.json")
    gtr = guitar_events(a.guitar_gp5, grid.tab_shift)

    raw, quiet = mel.vocal_notes(str(stems / "vocals.wav"))
    fixed, moved, dropped = mel.fix_octaves(raw)
    line = mel.to_line(fixed, grid)
    lo, hi = RANGE[a.level]
    k = mel.melody_shift(line, gtr, hi)
    line = mel.apply_shift(line, k, hi, 52)

    accomp, bass = arrange(gtr, line, a.parts, a.level)

    measure = grid.num_beats * TPB
    allev = line + accomp + bass
    off = -(min(e[0] for e in allev) // measure) * measure
    line, accomp, bass = ([(t + off, l, p) for t, l, p in ev] for ev in (line, accomp, bass))
    end = (max(e[0] + e[1] for e in line + accomp + bass) // measure + 1) * measure

    probe = stream.Stream()
    for t, l, ps in line + accomp:
        for p in ps:
            probe.insert(t / TPB, note.Note(p, quarterLength=max(l, GRID) / TPB))
    ks = probe.analyze("key")

    name, inst_cls, clef_cls = INSTRUMENTS[a.instrument]
    ts = f"{grid.num_beats}/4"
    roles = [("1 (멜로디)", line), ("2 (반주)", accomp)] + ([("3 (베이스)", bass)] if a.parts == 3 else [])
    parts = [build_part(f"{name} {r}", inst_cls(), ev, clef_cls(), ts, end, ks=ks) for r, ev in roles]
    parts[0].insert(0, m21tempo.MetronomeMark(number=grid.tempo))

    md = metadata.Metadata(title=a.title)
    md.composer = f"소리악보 자동 편곡 · {name} {a.parts}중주 · {'쉬운 버전' if a.level == 'easy' else '원곡 충실'}"
    score = stream.Score()
    score.insert(0, md)
    for p in parts:
        score.insert(0, p)
    score.insert(0, layout.StaffGroup(parts, symbol="bracket"))
    score = score.makeNotation()
    for p in score.parts:
        for n in p.recurse().notes:
            for pt in getattr(n, "pitches", ()):
                if pt.accidental is not None and pt.accidental.name == "natural":
                    pt.accidental = None
        p.makeAccidentals(inPlace=True, overrideStatus=True, cautionaryNotImmediateRepeat=False)
    out = Path(a.out)
    score.write("musicxml", fp=str(out.with_suffix(".musicxml")))
    score.write("midi", fp=str(out.with_suffix(".mid")))
    print({"key": str(ks), "melody_octave_shift": k, "vocal_noise_removed": quiet + dropped,
           "octave_slips_fixed": moved, "melody_notes": len(line),
           "accomp_events": len(accomp), "bass_notes": len(bass), "measures": end // measure})


if __name__ == "__main__":
    main()
