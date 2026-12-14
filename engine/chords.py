"""Chord extraction (2-2): find the chord progression first, then use it to clean up the transcription.

How it works (no extra model, only librosa):
1. Sum the harmonic stems (guitar, piano, other, bass — not vocals or drums) and take a CQT chroma.
2. Average the chroma over each beat of the shared beat grid (the same grid every part is written on).
3. Score every beat against 24 major/minor triad templates, plus the bass stem's lowest pitch class as a root hint
   and a small bonus for chords that belong to the detected key.
4. Viterbi smoothing so the chord does not flicker beat to beat, then merge equal beats into segments.

The result is a list of Segment(tick, length, root_pc, quality) on the grid's tick scale (score.TPB per beat), so
score.py / ensemble.py can print chord symbols and snap stray notes to chord tones.

    python engine/chords.py --stems stems/            # prints the progression (needs stems/beat_grid.json)
"""
from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from pathlib import Path

import librosa
import numpy as np

SR = 22050
HOP = 512
NAMES_SHARP = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
NAMES_FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
QUALITY_STEPS = {"maj": (0, 4, 7), "min": (0, 3, 7)}
HARMONIC_STEMS = ("guitar", "piano", "other", "bass")

# Krumhansl-Kessler key profiles (major / minor), index 0 = tonic
KK_MAJOR = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KK_MINOR = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])


@dataclass
class Segment:
    tick: int          # start, grid ticks
    length: int        # grid ticks
    root: int          # pitch class 0..11, -1 = no chord
    quality: str       # "maj" / "min" / "N"

    @property
    def pcs(self) -> set[int]:
        if self.root < 0:
            return set()
        return {(self.root + s) % 12 for s in QUALITY_STEPS[self.quality]}

    def label(self, flats: bool = False) -> str:
        if self.root < 0:
            return "N.C."
        name = (NAMES_FLAT if flats else NAMES_SHARP)[self.root]
        return name + ("m" if self.quality == "min" else "")


@dataclass
class Key:
    tonic: int
    mode: str  # "major" / "minor"

    @property
    def scale(self) -> set[int]:
        steps = (0, 2, 4, 5, 7, 9, 11) if self.mode == "major" else (0, 2, 3, 5, 7, 8, 10)
        return {(self.tonic + s) % 12 for s in steps}

    @property
    def flats(self) -> bool:
        """Spell chord roots with flats in flat keys (F, Bb, Eb ... / Dm, Gm, Cm ...)."""
        major_tonic = self.tonic if self.mode == "major" else (self.tonic + 3) % 12
        return major_tonic in (5, 10, 3, 8, 1, 6)

    def __str__(self) -> str:
        return f"{(NAMES_FLAT if self.flats else NAMES_SHARP)[self.tonic]} {self.mode}"


def _load_mix(stems: Path) -> tuple[np.ndarray, np.ndarray | None]:
    """Harmonic mix (without vocals/drums) and the bass stem alone (for the root hint)."""
    mix, bass = None, None
    for name in HARMONIC_STEMS:
        f = next((p for p in (stems / f"{name}.wav", stems / f"{name}.mp3") if p.exists()), None)
        if f is None:
            continue
        y, _ = librosa.load(str(f), sr=SR, mono=True)
        if name == "bass":
            bass = y
        mix = y if mix is None else (mix[: len(y)] + y[: len(mix)])
    if mix is None:
        raise FileNotFoundError(f"no harmonic stems in {stems}")
    return mix, bass


def _per_beat(feat: np.ndarray, starts: np.ndarray, agg=np.median) -> np.ndarray:
    """One column per beat: frames [start_i, start_{i+1}) aggregated (the last beat gets a median-length span)."""
    n = feat.shape[1]
    span = int(np.median(np.diff(starts))) if len(starts) > 1 else n
    ends = np.append(starts[1:], starts[-1] + span)
    cols = []
    for a, b in zip(starts, ends):
        a, b = int(np.clip(a, 0, n - 1)), int(np.clip(b, 1, n))
        cols.append(agg(feat[:, a:max(b, a + 1)], axis=1))
    return np.stack(cols, axis=1)


def detect_key(chroma_beats: np.ndarray) -> Key:
    prof = chroma_beats.sum(axis=1)
    best, key = -np.inf, Key(0, "major")
    for tonic in range(12):
        for mode, kk in (("major", KK_MAJOR), ("minor", KK_MINOR)):
            r = np.corrcoef(prof, np.roll(kk, tonic))[0, 1]
            if r > best:
                best, key = r, Key(tonic, mode)
    return key


def _templates() -> tuple[np.ndarray, list[tuple[int, str]]]:
    rows, labels = [], []
    for quality, steps in QUALITY_STEPS.items():
        for root in range(12):
            t = np.zeros(12)
            for i, s in enumerate(steps):
                t[(root + s) % 12] = 1.0 if i else 1.2   # root slightly heavier
            rows.append(t / np.linalg.norm(t))
            labels.append((root, quality))
    return np.array(rows), labels


def extract(stems: str | Path, beats_sec, origin: int, tpb: int, ticks_of=None, stay: float = 0.85) -> tuple[list[Segment], Key]:
    """Chord segments on the beat grid.

    beats_sec: beat times (seconds) of the grid, origin: grid index of tick 0 (as score.Grid.origin),
    tpb: ticks per beat, ticks_of: optional seconds->ticks function (score.Grid.ticks); default uses beat index.
    """
    stems = Path(stems)
    beats_sec = np.asarray(beats_sec, float)
    mix, bass = _load_mix(stems)
    # harmonic part only: drum leakage and strums smear the chroma otherwise
    mix = librosa.effects.harmonic(mix, margin=2.0)
    chroma = librosa.feature.chroma_cqt(y=mix, sr=SR, hop_length=HOP, bins_per_octave=36)
    starts = librosa.time_to_frames(beats_sec, sr=SR, hop_length=HOP)
    cb = _per_beat(chroma, starts)                                        # (12, n_beats)
    energy = _per_beat(librosa.feature.rms(y=mix, hop_length=HOP), starts, np.mean)[0]

    bass_pc = None
    if bass is not None:
        bc = librosa.feature.chroma_cqt(y=bass, sr=SR, hop_length=HOP, fmin=librosa.note_to_hz("E1"), n_octaves=3)
        bass_pc = _per_beat(bc, starts)
        bass_pc = bass_pc / (bass_pc.max(axis=0, keepdims=True) + 1e-9)

    key = detect_key(cb)
    T, labels = _templates()
    norm = cb / (np.linalg.norm(cb, axis=0, keepdims=True) + 1e-9)
    score = T @ norm                                                     # (24, n)
    for i, (root, quality) in enumerate(labels):
        if bass_pc is not None:
            score[i] += 0.25 * bass_pc[root]
        if {(root + s) % 12 for s in QUALITY_STEPS[quality]} <= key.scale:
            score[i] += 0.08

    # beats with almost no sound -> no chord
    quiet = energy < 0.08 * (np.percentile(energy, 95) + 1e-9)
    n_states = len(labels) + 1
    prob = np.vstack([np.exp(8 * score), np.full((1, score.shape[1]), np.exp(8 * 0.55))])
    prob[-1, quiet] = prob[:-1, quiet].max(axis=0) * 3
    prob[:-1, quiet] *= 0.1
    prob = prob / prob.sum(axis=0, keepdims=True)
    trans = librosa.sequence.transition_loop(n_states, stay)
    path = librosa.sequence.viterbi_discriminative(prob, trans)

    segs: list[Segment] = []
    for b, state in enumerate(path):
        tick = ticks_of(beats_sec[b]) if ticks_of else int(round((b - origin) * tpb))
        root, quality = labels[state] if state < len(labels) else (-1, "N")
        if segs and segs[-1].root == root and segs[-1].quality == quality:
            continue
        segs.append(Segment(tick, 0, root, quality))
    for a, nxt in zip(segs, segs[1:] + [None]):
        a.length = (nxt.tick - a.tick) if nxt else tpb
    segs = [s for s in segs if s.length > 0]
    return segs, key


def at(segs: list[Segment], tick: int) -> Segment | None:
    """Chord sounding at a tick (binary search would do; songs have a few hundred segments at most)."""
    cur = None
    for s in segs:
        if s.tick > tick:
            break
        cur = s
    return cur


def snap_line(events, segs: list[Segment], scale: set[int], max_len: int):
    """Monophonic line (vocal/bass): a short note that fits neither the chord nor the key is moved to the nearest
    chord tone. Long or in-key notes are left alone (passing notes and melody colour stay)."""
    out, moved = [], 0
    for t, length, ps in events:
        p = ps[0]
        seg = at(segs, t)
        if seg and seg.root >= 0 and length <= max_len and p % 12 not in seg.pcs and p % 12 not in scale:
            cands = [p + d for d in range(-2, 3) if (p + d) % 12 in seg.pcs]
            if cands:
                p = min(cands, key=lambda q: (abs(q - ps[0]), q > ps[0]))
                moved += 1
        out.append((t, length, [p]))
    return out, moved


def clean_chords(events, segs: list[Segment], scale: set[int]):
    """Guitar chords: drop notes that fit neither the chord nor the key (usually transcription noise),
    keeping at least two notes so a strum is still a strum."""
    out, dropped = [], 0
    for t, length, ps in events:
        seg = at(segs, t)
        if seg and seg.root >= 0 and len(ps) >= 3:
            keep = [p for p in ps if p % 12 in seg.pcs or p % 12 in scale]
            if len(keep) >= 2 and len(keep) < len(ps):
                dropped += len(ps) - len(keep)
                ps = keep
        out.append((t, length, ps))
    return out, dropped


def chord_tone_ratio(events, segs: list[Segment]) -> float:
    """Share of notes (weighted by length) that are tones of the chord sounding at their start."""
    hit = tot = 0
    for t, length, ps in events:
        seg = at(segs, t)
        if not seg or seg.root < 0:
            continue
        for p in ps:
            tot += length
            hit += length if p % 12 in seg.pcs else 0
    return round(hit / tot, 3) if tot else 0.0


def for_grid(stems, grid, tpb: int) -> tuple[list[Segment], Key]:
    """extract() on a score.Grid, so chord ticks match the parts' ticks exactly."""
    return extract(stems, grid.beats, grid.origin, tpb, ticks_of=grid.ticks)


def shifted(segs: list[Segment], off: int) -> list[Segment]:
    return [Segment(s.tick + off, s.length, s.root, s.quality) for s in segs if s.tick + off >= 0]


def add_symbols(part, segs: list[Segment], key: Key, tpb: int, end_tick: int) -> int:
    """Put chord names above a music21 part (MusicXML <harmony>, shown by MuseScore and Verovio)."""
    from music21 import duration, harmony, stream
    measures = list(part.getElementsByClass(stream.Measure))
    n = 0
    for s in segs:
        if s.root < 0 or s.tick >= end_tick:
            continue
        root = (NAMES_FLAT if key.flats else NAMES_SHARP)[s.root].replace("b", "-")
        cs = harmony.ChordSymbol(root=root, kind="minor" if s.quality == "min" else "major")
        cs.duration = duration.Duration(0)       # a label, not a sounding chord (else music21 makes a 2nd voice)
        off = s.tick / tpb
        # straight into its bar: inserted at part level, music21 parks it in an extra voice at beat 1
        bar = next((m for m in measures if m.offset <= off < m.offset + m.barDuration.quarterLength), None)
        if bar is not None:
            bar.insert(off - bar.offset, cs)
        else:
            part.insert(off, cs)
        n += 1
    return n


def to_json(segs: list[Segment], key: Key, tpb: int) -> list[dict]:
    return [{"beat": round(s.tick / tpb, 2), "beats": round(s.length / tpb, 2), "chord": s.label(key.flats)} for s in segs]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stems", required=True, help="folder with guitar/bass/... stems and beat_grid.json")
    a = ap.parse_args()
    grid = json.loads((Path(a.stems) / "beat_grid.json").read_text())
    segs, key = extract(a.stems, grid["beats"], grid["origin"], 960)
    print(f"key: {key}")
    bar = grid["num_beats"] * 960
    for s in segs:
        print(f"bar {s.tick // bar + 1:3d} beat {(s.tick % bar) // 960 + 1}: {s.label(key.flats)}")


if __name__ == "__main__":
    main()
