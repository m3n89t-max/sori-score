"""Build one full score (vocal, guitar, bass, drums) on a shared beat grid and write MusicXML + MIDI.

Inputs: the separated stems (Demucs), the fingering-corrected guitar tab (.gp5), and the beat grid that the
guitar tab was written on, so every part lines up bar for bar.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import guitarpro
import librosa
import numpy as np
from music21 import (chord, percussion, key, clef, duration, instrument, layout, metadata, meter, note, stream,
                     tempo as m21tempo)

TPB = 960          # ticks per quarter (Guitar Pro)
GRID = 240         # 16th-note grid


# ---------- beat grid -------------------------------------------------------------------------------------
class Grid:
    def __init__(self, beats, origin, num_beats, tab_shift=0):
        self.tab_shift = tab_shift  # grid tick where the guitar tab's tick 0 sits (Guitab drops leading empty bars)
        self.beats = np.asarray(beats, float)
        self.period = float(np.median(np.diff(self.beats)))
        self.origin, self.num_beats = origin, num_beats
        self.tempo = int(round(60.0 / self.period))

    def ticks(self, t: float) -> int:
        b = self.beats
        if t < b[0]:
            idx = (t - b[0]) / self.period
        elif t > b[-1]:
            idx = len(b) - 1 + (t - b[-1]) / self.period
        else:
            idx = float(np.interp(t, b, np.arange(len(b))))
        return int(round((idx - self.origin) * TPB / GRID)) * GRID


def make_grid(guitar_wav: str, cache: Path) -> Grid:
    if cache.exists():
        d = json.loads(cache.read_text())
        return Grid(d["beats"], d["origin"], d["num_beats"], d.get("tab_shift", 0))
    from guitab.inference import transcribe_file
    from guitab.paths import DEFAULT_CHECKPOINT
    from guitab.tab import BeatGrid, detect_beats
    notes, onset = transcribe_file(str(DEFAULT_CHECKPOINT), guitar_wav, "cpu", {}, None, with_onset=True)
    beats, downs = detect_beats(guitar_wav, "cpu", onset)
    g = BeatGrid(beats, downs)
    measure = g.num_beats * TPB
    first = min(g.ticks(n["onset"], GRID) for n in notes)
    shift = (first // measure) * measure  # same rule as guitab.tab.notes_to_tokens
    cache.write_text(json.dumps({"beats": list(map(float, g.beats)), "origin": int(g.origin),
                                 "num_beats": int(g.num_beats), "tab_shift": int(shift)}))
    return Grid(g.beats, g.origin, g.num_beats, int(shift))


# ---------- parts as (tick, length_ticks, [midi pitches]) events -------------------------------------------
def guitar_events(gp5: str, shift: int = 0):
    song = guitarpro.parse(gp5)
    track = song.tracks[0]
    tuning = [s.value for s in sorted(track.strings, key=lambda s: s.number)]
    first = track.measures[0].start
    ev = []
    for m in track.measures:
        for b in m.voices[0].beats:
            ps = sorted(tuning[n.string - 1] + n.value for n in b.notes if n.type == guitarpro.NoteType.normal)
            if ps:
                ev.append((b.start - first + shift, b.duration.time, ps))
    return ev


def monophonic_events(wav: str, grid: Grid, lo: int, hi: int, keep: str, min_amp: float, min_len: int = GRID):
    """Basic Pitch notes -> one line: on overlaps keep the top (melody) or bottom (bass) note."""
    from basic_pitch.inference import predict
    _, _, notes = predict(wav)
    cells = {}
    for start, end, pitch, amp, _ in notes:
        if not (lo <= pitch <= hi) or amp < min_amp:
            continue
        t0, t1 = grid.ticks(start), grid.ticks(end)
        if t1 - t0 < min_len:
            t1 = t0 + min_len
        for t in range(t0, t1, GRID):
            cur = cells.get(t)
            better = cur is None or (pitch > cur[0] if keep == "top" else pitch < cur[0])
            if better or (cur and abs(cur[0] - pitch) == 0 and amp > cur[1]):
                cells[t] = (int(pitch), float(amp), t == t0)
    ev, run = [], None
    for t in sorted(cells):
        p, _, onset = cells[t]
        if run and run[2] == p and run[0] + run[1] == t and not onset:
            run[1] += GRID
        else:
            if run:
                ev.append((run[0], run[1], [run[2]]))
            run = [t, GRID, p]
    if run:
        ev.append((run[0], run[1], [run[2]]))
    return ev


def drum_events(wav: str, grid: Grid):
    """Kick / snare / hi-hat from band-limited onsets of the drum stem (GM drum pitches 36 / 38 / 42)."""
    y, sr = librosa.load(wav, sr=22050, mono=True)
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=256))
    freqs = librosa.fft_frequencies(sr=sr, n_fft=2048)
    bands = {36: (30, 150), 38: (180, 2500), 42: (6000, 11000)}
    hits = {}
    peak = float(np.abs(y).max()) or 1.0
    for pitch, (lo, hi) in bands.items():
        env = S[(freqs >= lo) & (freqs < hi)].sum(axis=0)
        onset_env = librosa.onset.onset_strength(S=librosa.amplitude_to_db(S[(freqs >= lo) & (freqs < hi)]), sr=sr)
        frames = librosa.onset.onset_detect(onset_envelope=onset_env, sr=sr, hop_length=256, units="frames",
                                            delta=0.25, wait=4)
        thresh = 0.25 * env.max()
        for f in frames:
            if env[min(f, len(env) - 1)] < thresh:
                continue
            t = grid.ticks(f * 256 / sr)
            hits.setdefault(t, set()).add(pitch)
    _ = peak
    return [(t, GRID, sorted(ps)) for t, ps in sorted(hits.items())]


# ---------- music21 score ----------------------------------------------------------------------------------
def build_part(name, inst, events, clef_obj, ts, end_tick, drums=False, ks=None):
    part = stream.Part(id=name)
    inst.partName = name
    inst.partAbbreviation = name
    part.insert(0, inst)
    part.insert(0, clef_obj)
    part.insert(0, meter.TimeSignature(ts))
    if ks is not None and not drums:
        part.insert(0, key.KeySignature(ks.sharps))
    events = sorted(e for e in events if e[0] >= 0)
    for i, (t, length, ps) in enumerate(events):
        nxt = events[i + 1][0] if i + 1 < len(events) else end_tick
        length = max(GRID, min(length, nxt - t))
        q = length / TPB
        if drums:
            obj = percussion.PercussionChord([note.Unpitched(displayName={36: "F4", 38: "C5", 42: "G5"}[p]) for p in ps]) \
                if len(ps) > 1 else note.Unpitched(displayName={36: "F4", 38: "C5", 42: "G5"}[ps[0]])
        elif len(ps) == 1:
            obj = note.Note(ps[0])
        else:
            obj = chord.Chord(ps)
        obj.duration = duration.Duration(q)
        part.insert(t / TPB, obj)
    if not events or events[-1][0] < end_tick:
        filler = note.Rest(quarterLength=1)
        part.insert((end_tick - TPB) / TPB, filler)
    part.makeRests(fillGaps=True, inPlace=True, timeRangeFromBarDuration=True)
    return part


def build_score(stems, guitar_gp5, out, title="소리악보") -> dict:
    """Write <out>.musicxml and <out>.mid (full score: vocal, guitar, bass, drums) and return a summary."""
    stems, out = Path(stems), Path(out)

    grid = make_grid(str(stems / "guitar.wav"), stems / "beat_grid.json")
    ts = f"{grid.num_beats}/4"
    gtr = guitar_events(guitar_gp5, grid.tab_shift)
    import melody as mel
    raw, _ = mel.vocal_notes(str(stems / "vocals.wav"))
    voc = mel.to_line(mel.fix_octaves(raw)[0], grid)
    k = mel.melody_shift(voc, gtr, 84)
    voc = mel.apply_shift(voc, k, 84, 55)
    bas = monophonic_events(str(stems / "bass.wav"), grid, 28, 55, "bottom", min_amp=0.45, min_len=2 * GRID)
    drm = drum_events(str(stems / "drums.wav"), grid)

    # 2-2: chord progression first, then snap stray notes to it
    import chords as ch
    segs, ckey = ch.for_grid(stems, grid, TPB)
    voc, moved_v = ch.snap_line(voc, segs, ckey.scale, max_len=2 * GRID)
    bas, moved_b = ch.snap_line(bas, segs, ckey.scale, max_len=2 * GRID)
    gtr, dropped_g = ch.clean_chords(gtr, segs, ckey.scale)

    measure = grid.num_beats * TPB
    start = min(e[0] for e in gtr + voc + bas + drm)
    off = -(start // measure) * measure  # whole bars, so barlines stay where the beat grid put them
    gtr, voc, bas, drm = ([(t + off, l, p) for t, l, p in ev] for ev in (gtr, voc, bas, drm))
    end = max(e[0] + e[1] for e in gtr + voc + bas + drm)
    end = (end // measure + 1) * measure

    probe = stream.Stream()
    for t, l, ps in voc + gtr:
        for p in ps:
            probe.insert(t / TPB, note.Note(p, quarterLength=max(l, GRID) / TPB))
    ks = probe.analyze("key")
    md = metadata.Metadata(title=title)
    md.composer = "소리악보 자동 채보"
    score = stream.Score()
    score.insert(0, md)
    parts = [
        build_part("보컬", instrument.Vocalist(), voc, clef.TrebleClef(), ts, end, ks=ks),
        build_part("기타", instrument.AcousticGuitar(), gtr, clef.Treble8vbClef(), ts, end, ks=ks),
        build_part("베이스", instrument.ElectricBass(), bas, clef.Bass8vbClef(), ts, end, ks=ks),
        build_part("드럼", instrument.UnpitchedPercussion(), drm, clef.PercussionClef(), ts, end, drums=True),
    ]
    parts[0].insert(0, m21tempo.MetronomeMark(number=grid.tempo))
    segs = ch.shifted(segs, off)
    n_symbols = ch.add_symbols(parts[0], segs, ckey, TPB, end)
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
    score.write("musicxml", fp=str(out.with_suffix(".musicxml")))
    score.write("midi", fp=str(out.with_suffix(".mid")))
    return {"key": str(ks), "chord_key": str(ckey), "chords": ch.to_json(segs, ckey, TPB), "chord_symbols": n_symbols,
            "chord_tone_ratio": {"guitar": ch.chord_tone_ratio(gtr, segs), "bass": ch.chord_tone_ratio(bas, segs)},
            "snapped": {"vocal": moved_v, "bass": moved_b, "guitar_dropped": dropped_g},
            "vocal_octave_shift": k, "tempo": grid.tempo, "time_signature": ts,
            "measures": end // measure,
            "notes": {"vocal": len(voc), "guitar": sum(len(e[2]) for e in gtr), "bass": len(bas),
                      "drums": sum(len(e[2]) for e in drm)}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stems", required=True)
    ap.add_argument("--guitar_gp5", required=True)
    ap.add_argument("--out", required=True, help="output path without extension")
    ap.add_argument("--title", default="소리악보")
    a = ap.parse_args()
    print(build_score(a.stems, a.guitar_gp5, a.out, a.title))


if __name__ == "__main__":
    main()
