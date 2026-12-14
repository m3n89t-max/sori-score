"""Compare guitar transcriptions with no reference score: pairwise agreement, range, polyphony."""
import itertools
import json

import mir_eval
import numpy as np
import pretty_midi

from guitab.inference import transcribe_file
from guitab.paths import DEFAULT_CHECKPOINT

GTR_PROGRAMS = set(range(24, 32))


def from_midi(path, programs=None):
    pm = pretty_midi.PrettyMIDI(path)
    notes = [n for i in pm.instruments if not i.is_drum and (programs is None or i.program in programs)
             for n in i.notes]
    return [(n.start, n.end, n.pitch) for n in notes]


gtb = transcribe_file(str(DEFAULT_CHECKPOINT), "/tmp/sori/stems/guitar.wav", "cpu", {}, None)
gtb = gtb[0] if isinstance(gtb, tuple) else gtb
models = {
    "Guitab": [(n["onset"], n["offset"], n["pitch"]) for n in gtb],
    "GAPS": from_midi("/tmp/sori/gaps_guitar.mid"),
    "YourMT3+": from_midi("/home/claude/YourMT3/model_output/ymt3_guitar.mid"),
    "BasicPitch": from_midi("/tmp/sori/bp_guitar.mid"),
}


def arr(notes):
    iv = np.array([[s, max(e, s + 0.05)] for s, e, _ in notes])
    hz = np.array([pretty_midi.note_number_to_hz(p) for *_, p in notes])
    return iv, hz


stats = {}
for name, notes in models.items():
    on = np.array(sorted(s for s, _, _ in notes))
    poly = max(int(np.sum((on >= t) & (on < t + 0.05))) for t in on[::5]) if len(on) else 0
    stats[name] = {"notes": len(notes),
                   "outside_guitar_range": sum(1 for *_, p in notes if p < 40 or p > 88),
                   "max_onsets_in_50ms": poly}

agree = {a: {} for a in models}
for a, b in itertools.permutations(models, 2):
    ra, rb = arr(models[a]), arr(models[b])
    f = mir_eval.transcription.precision_recall_f1_overlap(ra[0], ra[1], rb[0], rb[1],
                                                         onset_tolerance=0.05, offset_ratio=None)[2]
    agree[a][b] = round(f, 2)
for a in models:
    stats[a]["mean_agreement_with_others"] = round(float(np.mean(list(agree[a].values()))), 3)

# which instruments YourMT3+ heard in the full mix
mix = pretty_midi.PrettyMIDI("/home/claude/YourMT3/model_output/ymt3_mix.mid")
heard = {("Drums" if i.is_drum else (pretty_midi.program_to_instrument_name(i.program) if i.program < 128 else f"prog{i.program}")): len(i.notes)
         for i in mix.instruments}

print(json.dumps({"stats": stats, "pairwise_F1": agree, "ymt3_full_mix_instruments": heard},
                 ensure_ascii=False, indent=1))
