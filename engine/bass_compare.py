"""저음 보강(3-6) 비교: 예전 monophonic_events 와 새 bass_events 를 같은 베이스 스템·같은 격자로 돌려 음 수·음역을 비교.

    python engine/bass_compare.py --bass stems/bass.wav --analysis analysis.json
"""
import argparse
import collections
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import score as S  # noqa: E402


def stats(ev):
    ps = [e[2][0] for e in ev]
    return dict(notes=len(ev), below_40=sum(p < 40 for p in ps), mean=round(float(np.mean(ps)), 1) if ps else 0,
                octaves=dict(sorted(collections.Counter(p // 12 * 12 for p in ps).items())), beats=sum(e[1] for e in ev) // S.TPB)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bass", required=True, help="베이스 스템 (wav/mp3)")
    ap.add_argument("--analysis", required=True, help="격자를 가져올 analysis.json")
    a = ap.parse_args()
    g = json.loads(Path(a.analysis).read_text(encoding="utf-8"))["grid"]
    grid = S.Grid(g["beats"], g["origin"], g["num_beats"], g.get("tab_shift", 0))
    t = time.time()
    old = S.monophonic_events(a.bass, grid, 28, 55, "bottom", min_amp=0.45, min_len=2 * S.GRID)
    print("old", round(time.time() - t, 1), "s", stats(old))
    t = time.time()
    new = S.bass_events(a.bass, grid)
    print("new", round(time.time() - t, 1), "s", stats(new))


if __name__ == "__main__":
    main()
