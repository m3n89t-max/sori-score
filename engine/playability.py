"""Check how playable a .gp5 guitar tab is: stretches, high frets, position jumps, string clashes."""
import sys
from collections import Counter

import guitarpro

MAX_SPAN = 4        # frets the fretting hand covers comfortably (open strings excluded)
HIGH_FRET = 12      # above this a classical player has to shift high up the neck
JUMP = 5            # a position change of more than this many frets between beats


def analyse(path: str) -> dict:
    song = guitarpro.parse(path)
    track = song.tracks[0]
    beats = wide = high = jumps = clashes = 0
    frets_all = Counter()
    last_pos = None
    for measure in track.measures:
        for beat in measure.voices[0].beats:
            notes = [n for n in beat.notes if n.type == guitarpro.NoteType.normal]
            if not notes:
                continue
            beats += 1
            strings = [n.string for n in notes]
            if len(strings) != len(set(strings)):
                clashes += 1
            fretted = [n.value for n in notes if n.value > 0]
            for n in notes:
                frets_all[n.value] += 1
            if fretted:
                if max(fretted) - min(fretted) + 1 > MAX_SPAN:
                    wide += 1
                if max(fretted) > HIGH_FRET:
                    high += 1
                pos = min(fretted)
                if last_pos is not None and abs(pos - last_pos) > JUMP:
                    jumps += 1
                last_pos = pos
    total = sum(frets_all.values())
    return {
        "beats": beats,
        "notes": total,
        "open_strings_%": round(100 * frets_all[0] / total, 1),
        "frets_0_5_%": round(100 * sum(c for f, c in frets_all.items() if f <= 5) / total, 1),
        "max_fret": max(frets_all),
        "wide_stretch_beats": wide,
        "high_fret_beats": high,
        "big_jumps": jumps,
        "string_clashes": clashes,
        "capo": getattr(track, "offset", 0),
        "tempo": song.tempo,
    }


if __name__ == "__main__":
    for p in sys.argv[1:]:
        r = analyse(p)
        print(p.split("/")[-1], r)
