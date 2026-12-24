"""다악기 채보(YourMT3+ 등) 뒤 군더더기 음 정리 (3-12).

analysis.json 의 melody·piano 는 [[시작 tick, 길이 tick, [음, ...]], ...] (TPB 960).
세 가지를 고친다. 각 규칙은 따로 켜고 끌 수 있고, 몇 개를 고쳤는지 돌려준다.

1. 쪼개진 같은 음 합치기 (merge_chopped)
   길게 울린 현악기·패드 소리를 모델이 16분음표로 잘게 다시 친 것처럼 적는다.
   같은 음이 틈 없이 이어진 아주 짧은 음 묶음(16분 이하 3개 이상, 8분 이하 5개 이상)을 한 음으로 합친다.
   실제로 되풀이해 치는 반주(8분 4개 이하)는 그대로 둔다.
2. 멜로디 옥타브 튐 바로잡기 (fix_melody_octaves)
   오케스트라가 옥타브로 겹쳐 연주하면 맨 윗음 고르기가 한 옥타브 위 소리를 멜로디로 잡는다.
   2박보다 짧은 음이 앞뒤 음들의 가운데 높이보다 10반음 넘게 높고, 옥타브 내리면 훨씬 가까워지면 내린다.
   앞뒤에서 크게 튄 아주 짧은 음(16분 이하)은 지운다.
3. 피아노의 멜로디 겹침 지우기 (drop_doubling)
   피아노 화음의 맨 윗소리가 멜로디와 같은 순간(±16분) 같은 음이름(동음·옥타브)이거나 멜로디보다 높으면 지운다.
   안쪽 화음 음과 가장 낮은 음(베이스)은 남긴다.
"""
from __future__ import annotations

from statistics import median

TPB = 960
ENSEMBLE_RUNS = (4, 7)      # 합주곡에서 합치는 이어짐: 16분 이하 4개, 8분 이하 7개부터


def _flat(events):
    return [[t, d, p] for t, d, ps in events for p in ps]


def _group(notes):
    """[[t, d, p]] -> [[t, d, [p...]]] (같은 시작·길이끼리 묶음, 시간순)."""
    by = {}
    for t, d, p in notes:
        by.setdefault((t, d), []).append(p)
    return [[t, d, sorted(set(ps))] for (t, d), ps in sorted(by.items())]


def merge_chopped(events, tpb: int = TPB, short16_run: int = 3, short8_run: int = 5):
    s16, s8 = tpb // 4, tpb // 2
    notes = sorted(_flat(events), key=lambda n: (n[2], n[0]))
    out, merged, i = [], 0, 0
    while i < len(notes):
        j = i
        while (j + 1 < len(notes) and notes[j + 1][2] == notes[i][2]
               and notes[j + 1][0] == notes[j][0] + notes[j][1] and notes[j][1] <= s8 and notes[j + 1][1] <= s8):
            j += 1
        run = notes[i:j + 1]
        n = len(run)
        if n >= 2 and ((max(x[1] for x in run) <= s16 and n >= short16_run) or n >= short8_run):
            out.append([run[0][0], run[-1][0] + run[-1][1] - run[0][0], run[0][2]])
            merged += n - 1
        else:
            out.extend(run)
        i = j + 1
    return _group(out), merged


def fix_melody_octaves(events, tpb: int = TPB, window: int = 4, far: int = 10, piano=None):
    """events 는 한 음씩(단선율). piano 가 있으면 같은 순간 피아노에 한 옥타브 아래 음이 있을 때만 내린다
    (겹침의 증거. 이 곡처럼 멜로디가 진짜로 옥타브 뛰는 곡이 있다). 반환: (새 events, 옮긴 수, 지운 수)."""
    pf = _flat(piano or [])
    mel = [[t, d, ps[-1]] for t, d, ps in sorted(events)]
    moved = dropped = 0
    keep = []
    for i, (t, d, p) in enumerate(mel):
        around = [x[2] for x in mel[max(0, i - window):i] + mel[i + 1:i + 1 + window] if x[1] >= tpb // 2]   # 짧은 잡음은 기준에서 뺌
        if not around:
            keep.append([t, d, p])
            continue
        med = median(around)
        prev_p = mel[i - 1][2] if i else None
        next_p = mel[i + 1][2] if i + 1 < len(mel) else None
        if (d <= tpb // 4 and prev_p is not None and next_p is not None
                and abs(p - prev_p) >= far and abs(p - next_p) >= far):
            dropped += 1                        # 앞뒤로 크게 튄 짧은 음: 잡음
            continue
        best = p                                # 아래로만 (옥타브 겹침은 위 소리를 잘못 잡은 것), 긴 음은 진짜 절정일 수 있어 둠
        for k in (-12,):
            if abs(p + k - med) < abs(best - med):
                best = p + k
        doubled = piano is None or any(n[2] == p - 12 and n[0] - tpb // 4 <= t < n[0] + n[1] for n in pf)
        if d < 2 * tpb and doubled and p > med + far and abs(best - med) <= abs(p - med) - 6:
            p, moved = best, moved + 1
        keep.append([t, d, p])
    return [[t, d, [p]] for t, d, p in keep], moved, dropped


def drop_doubling(piano, melody, tpb: int = TPB, near: int | None = None):
    near = tpb // 4 if near is None else near
    mel = sorted((t, d, ps[-1]) for t, d, ps in melody)
    starts = [m[0] for m in mel]
    import bisect
    out, dropped, above = [], 0, 0
    for t, d, ps in piano:
        lo = bisect.bisect_left(starts, t - near)
        cands = [m for m in mel[lo:lo + 6] if abs(m[0] - t) <= near]
        sounding = [m for m in mel[max(0, lo - 6):lo + 6] if m[0] <= t < m[0] + m[1]]
        bass = min(ps)
        kept = []
        top = max(ps)
        for p in ps:
            if p == top and (p != bass or len(ps) == 1):   # 맨 윗소리만: 안쪽 화음 음은 화성이라 남긴다
                if any((m[2] - p) % 12 == 0 for m in cands) and not (len(ps) == 1 and p < 55):
                    dropped += 1
                    continue
                if sounding and p > max(m[2] for m in sounding):
                    above += 1
                    continue
            kept.append(p)
        if kept:
            out.append([t, d, kept])
    return out, dropped, above


def onto_barline(events, starts, tpb: int = TPB):
    """마디선 바로 앞 16분에서 시작해 마디선을 넘어 반 박 넘게 울리는 음을 첫 박으로 옮긴다. starts: 새 코드가 시작하는
    마디선 {틱: 코드 음이름들} — 그 코드의 음일 때만 (새 화음이 살짝 앞서 들린 것. 진짜 당김음이 많은 곡은 부르지 않는다)."""
    g = tpb // 4
    there = {(t, p) for t, _, ps in events for p in ps}
    out, moved = [], 0
    for t, d, p in _flat(events):
        pcs = starts.get(t + g)
        if pcs and d - g >= tpb // 2 and p % 12 in pcs:
            moved += 1
            if (t + g, p) in there:             # 첫 박에 같은 음이 이미 있다
                continue
            t, d = t + g, d - g
        out.append([t, d, p])
    return _group(out), moved


def clean_analysis(an: dict, tpb: int | None = None) -> dict:
    """an["melody"]·an["piano"] 를 제자리에서 정리하고 요약을 an["cleanup"] 에 남긴다."""
    tpb = tpb or an.get("tpb") or TPB
    rep = {}
    mel, piano = an.get("melody") or [], an.get("piano") or []
    # 합주곡(원음을 통째로 다섯 번 들은 음): 겹침·옥타브는 여러 악기가 정말로 함께 낸 소리다. 정답 있는 17곡에서 지운 겹침의
    # 87~94%, 합친 되풀이 음의 78%가 진짜 음이었다 → 아주 길게 이어진 잘게 쪼개짐만 합친다 (2026-12-24, '벼랑 위의 포뇨')
    ensemble = bool(an.get("heard_by"))
    if ensemble:
        for k in ("melody", "piano"):
            an[k], rep[f"{k}_merged"] = merge_chopped(an.get(k) or [], tpb, *ENSEMBLE_RUNS)
        mel = piano = []
    if mel:
        mel, rep["melody_merged"] = merge_chopped(mel, tpb)
        mel, rep["melody_octave_moved"], rep["melody_dropped"] = fix_melody_octaves(mel, tpb, piano=piano)
        an["melody"] = mel
    if piano:
        piano, rep["piano_merged"] = merge_chopped(piano, tpb)
        if mel:
            piano, rep["piano_doubling_dropped"], rep["piano_above_dropped"] = drop_doubling(piano, mel, tpb)
        an["piano"] = piano
    if (an.get("grid") or {}).get("barlines"):      # 마디선을 화음으로 다시 세운 곡 (barlines.py)
        import analysis as A
        import rhythm as R
        segs = [c for c in A.chord_data(an)[0] if c.root >= 0]
        lines = set(R.bars(an).starts(max((c.tick for c in segs), default=0)))
        starts = {c.tick: c.pcs for c in segs if c.tick in lines}
        for k in ("melody", "piano"):
            if an.get(k):
                an[k], rep[f"{k}_onto_barline"] = onto_barline(an[k], starts, tpb)
    an["cleanup"] = rep
    return rep
