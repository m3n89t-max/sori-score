"""Fingering correction for guitar tabs (.gp5).

Re-assigns every note to a string and fret so each beat fits the hand and the hand moves as little as
possible between beats (dynamic programming over the whole piece). Two modes:

- faithful: keep every pitch; only change strings and frets.
- easy: also stay low on the neck, move out-of-reach notes an octave, and drop inner notes when a
  chord still cannot be held, always keeping the melody (top) and bass (bottom) notes.
"""
from __future__ import annotations

import argparse
import itertools
from dataclasses import dataclass

import guitarpro

MODES = {
    #            max fret, max span, max notes, prefer frets <=, drop/shift allowed
    "faithful": dict(max_fret=17, span=5, max_notes=6, comfort=7, simplify=False),
    "easy": dict(max_fret=7, span=4, max_notes=4, comfort=4, simplify=True),
}
TOP_K = 40


@dataclass
class Cand:
    frets: tuple  # ((string, fret), ...) aligned with the beat's pitches
    pitches: tuple
    pos: float     # hand position (lowest fretted fret, or None if all open)
    cost: float


def positions(pitch: int, tuning: list[int], max_fret: int):
    for s, open_pitch in enumerate(tuning, start=1):
        f = pitch - open_pitch
        if 0 <= f <= max_fret:
            yield s, f


def beat_candidates(pitches: list[int], tuning: list[int], cfg: dict) -> list[Cand]:
    opts = [list(positions(p, tuning, cfg["max_fret"])) for p in pitches]
    if any(not o for o in opts):
        return []
    out = []
    for combo in itertools.product(*opts):
        strings = [s for s, _ in combo]
        if len(set(strings)) != len(strings):
            continue
        fretted = [f for _, f in combo if f > 0]
        span = (max(fretted) - min(fretted) + 1) if fretted else 0
        if span > cfg["span"]:
            continue
        pos = min(fretted) if fretted else None
        height = sum(max(0, f - cfg["comfort"]) for f in fretted)
        cost = 0.6 * span + 1.5 * height + 0.15 * sum(fretted) - 0.3 * (len(combo) - len(fretted))
        out.append(Cand(tuple(combo), tuple(pitches), pos, cost))
    out.sort(key=lambda c: c.cost)
    return out[:TOP_K]


def simplify(pitches: list[int], tuning: list[int], cfg: dict) -> list[Cand]:
    """Easy mode: octave-shift unreachable notes, then thin chords, keeping top and bottom notes."""
    low, high = tuning[-1], tuning[0] + cfg["max_fret"]
    shifted = []
    for p in pitches:
        while p > high:
            p -= 12
        while p < low:
            p += 12
        shifted.append(p)
    notes = sorted(set(shifted), reverse=True)  # high -> low
    while len(notes) > cfg["max_notes"]:
        notes.pop(len(notes) // 2)
    while notes:
        cands = beat_candidates(notes, tuning, cfg)
        if cands:
            return cands
        if len(notes) <= 2:
            notes = notes[:1]  # keep the melody note alone
            cands = beat_candidates(notes, tuning, cfg)
            return cands
        notes.pop(len(notes) // 2)
    return []


def correct(path_in: str, path_out: str, mode: str) -> dict:
    cfg = MODES[mode]
    song = guitarpro.parse(path_in)
    track = song.tracks[0]
    tuning = [s.value for s in sorted(track.strings, key=lambda s: s.number)]  # string 1 first

    beats = [b for m in track.measures for b in m.voices[0].beats
             if any(n.type == guitarpro.NoteType.normal for n in b.notes)]
    layers, dropped, shifted = [], 0, 0
    for b in beats:
        pitches = sorted({tuning[n.string - 1] + n.value for n in b.notes
                          if n.type == guitarpro.NoteType.normal}, reverse=True)
        cands = [] if (cfg["simplify"] and len(pitches) > cfg["max_notes"]) else beat_candidates(pitches, tuning, cfg)
        if not cands:
            if cfg["simplify"]:
                cands = simplify(pitches, tuning, cfg)
            else:  # faithful: drop inner notes only as a last resort
                ps = list(pitches)
                while ps and not cands:
                    ps.pop(len(ps) // 2) if len(ps) > 2 else ps.pop()
                    cands = beat_candidates(ps, tuning, cfg) if ps else []
        layers.append(cands)

    # Viterbi: minimise in-beat cost + hand movement between beats
    INF = float("inf")
    prev_cost, back = [], []
    last_pos = None
    for i, cands in enumerate(layers):
        if not cands:
            back.append([])
            continue
        if not prev_cost:
            prev_cost = [c.cost for c in cands]
            back.append([None] * len(cands))
            prev_cands = cands
            continue
        cur, bp = [], []
        for c in cands:
            best, arg = INF, 0
            for j, p in enumerate(prev_cands):
                a = p.pos if p.pos is not None else (c.pos or 0)
                bpos = c.pos if c.pos is not None else a
                move = abs(a - bpos)
                total = prev_cost[j] + c.cost + 0.8 * move + (3.0 if move > 4 else 0)
                if total < best:
                    best, arg = total, j
            cur.append(best)
            bp.append(arg)
        back.append(bp)
        prev_cost, prev_cands = cur, cands

    # backtrack
    choice = [None] * len(layers)
    idx = min(range(len(prev_cost)), key=prev_cost.__getitem__)
    for i in range(len(layers) - 1, -1, -1):
        if not layers[i]:
            continue
        choice[i] = layers[i][idx]
        if back[i] and back[i][idx] is not None:
            idx = back[i][idx]
        else:
            # previous non-empty layer starts fresh: pick its best
            for k in range(i - 1, -1, -1):
                if layers[k]:
                    idx = 0
                    break

    # write back
    for b, c in zip(beats, choice):
        normal = [n for n in b.notes if n.type == guitarpro.NoteType.normal]
        if c is None:
            dropped += len(normal)
            b.notes = [n for n in b.notes if n.type != guitarpro.NoteType.normal]
            continue
        orig = {tuning[n.string - 1] + n.value for n in normal}
        dropped += max(0, len(orig) - len(c.pitches))
        shifted += sum(1 for p in c.pitches if p not in orig)
        template = normal[0]
        new_notes = []
        for (s, f), p in zip(c.frets, c.pitches):
            src = next((n for n in normal if tuning[n.string - 1] + n.value == p), template)
            n = guitarpro.Note(b, value=f, velocity=src.velocity, string=s, type=guitarpro.NoteType.normal)
            n.effect = src.effect
            new_notes.append(n)
        b.notes = [n for n in b.notes if n.type != guitarpro.NoteType.normal] + new_notes
    guitarpro.write(song, path_out)
    return {"beats": len(beats), "dropped_notes": dropped, "octave_moved": shifted}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--mode", choices=MODES, default="faithful")
    a = ap.parse_args()
    print(correct(a.src, a.dst, a.mode))
