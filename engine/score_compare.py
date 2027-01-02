"""두 악보 견주기: 같은 곡을 다른 서비스(송스크립션 등)나 사람이 채보한 악보와 우리 악보를 비교해 어디가 모자란지 본다.

    python engine/score_compare.py 우리.musicxml 견줄.mxl [--json 결과.json] [--window 15]

정답이 아니라 '견줄 악보'다. 점수가 높다고 맞는 악보라는 뜻은 아니고, 견줄 악보에는 있는데 우리에게 없는 것을 찾는 도구다.
품질 목표(CLAUDE.md "품질 목표")는 정답 묶음(bench.py)에서 재고, 이 도구는 모자란 곳을 찾는 데 쓴다.
견줄 악보를 학습 자료(정답)로 쓰지 않는다 — 송스크립션 약관이 결과물로 모델을 학습하는 것을 막는다.

보는 것:
  빠르기·마디    빠르기표·마디 수 (두 배·절반으로 적었는지)
  끝까지         마지막 음 시각, 구간마다 음 수 비율 (견줄 악보의 절반 아래인 구간)
  음 일치        구간마다 시각을 다시 맞춘 F1 (정확한 높이 / 음이름), 정밀·재현
  코드           같은 시각의 코드 근음·장단 일치
  화음 채움      견줄 악보 코드의 구성음을 그 박에 얼마나 울리는지 (반주가 화음을 채우는지)
  분위기         음 밀도(초당 음 수)·평균 음높이·음역·음 길이 닮음
"""
from __future__ import annotations

import argparse
import bisect
import json
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

NOTE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


# ---------- 읽기 ----------
def _tempo_map(s):
    """(시작 4분음표 자리, 초, 빠르기) 목록 — 악보 속 빠르기표대로."""
    marks = []
    try:
        for a, _b, mm in s.metronomeMarkBoundaries():
            q = mm.getQuarterBPM() or 120.0
            marks.append((float(a), float(q)))
    except Exception:  # noqa: BLE001
        pass
    if not marks:
        marks = [(0.0, 120.0)]
    out, sec = [], 0.0
    for i, (a, q) in enumerate(marks):
        if i:
            pa, pq = marks[i - 1]
            sec += (a - pa) * 60 / pq
        out.append((a, sec, q))
    return out


def _sec(tm, off: float) -> float:
    i = max(0, bisect.bisect_right([x[0] for x in tm], off) - 1)
    a, s, q = tm[i]
    return s + (off - a) * 60 / q


def read(path: str | Path) -> dict:
    """악보 → 음 [(초, 음, 길이초, 파트)], 코드 [(초, 근음, 장단)], 빠르기표, 마디 수. 드럼·TAB 복사 보표는 뺀다."""
    from music21 import converter, harmony

    s = converter.parse(str(path))
    try:
        s = s.toSoundingPitch()
    except Exception:  # noqa: BLE001
        pass
    try:
        # A tie continuation is not another attack, but its duration is part
        # of the sustained note. Skipping continuations without joining them
        # made the same performance score differently after re-barring.
        s = s.stripTies(inPlace=False)
    except Exception:  # noqa: BLE001 — malformed imported ties remain reviewable
        pass
    tm = _tempo_map(s)
    parts = []
    for i, p in enumerate(s.parts):
        name = (p.partName or "").strip()
        if name.upper() == "TAB" or "drum" in name.lower() or "드럼" in name:
            continue
        ns = []
        for n in p.flatten().notes:
            if isinstance(n, harmony.ChordSymbol):
                continue
            if n.tie is not None and n.tie.type in ("stop", "continue"):
                continue
            if getattr(n, "isUnpitched", False) or n.__class__.__name__ in ("Unpitched", "PercussionChord"):
                continue
            t = _sec(tm, float(n.getOffsetInHierarchy(s)))
            d = _sec(tm, float(n.getOffsetInHierarchy(s)) + float(n.quarterLength)) - t
            for x in n.pitches:
                ns.append((t, x.midi, d, i))
        if ns:
            parts.append((name, ns))
    # 같은 악기를 두 번 적은 보표(오선 + TAB 등): 음이름·시각이 80% 넘게 겹치면 하나만
    kept: list = []
    for name, ns in parts:
        key = {(round(t, 1), m % 12) for t, m, _, _ in ns}
        dup = any(len(key & k) >= 0.8 * min(len(key), len(k)) for _, _, k in kept)
        if not dup:
            kept.append((name, ns, key))
    notes = sorted(x for _, ns, _ in kept for x in ns)
    chords = []
    for c in s.flatten().getElementsByClass(harmony.ChordSymbol):
        try:
            root = c.root().pitchClass
            third = any((p.pitchClass - root) % 12 == 3 for p in c.pitches)
            chords.append((_sec(tm, float(c.getOffsetInHierarchy(s))), root, "min" if third else "maj", c.figure))
        except Exception:  # noqa: BLE001
            continue
    bars = max((len(p.getElementsByClass("Measure")) for p in s.parts), default=0)
    from music21 import meter
    meters = sorted({(round(_sec(tm, float(x.getOffsetInHierarchy(s))), 2), x.ratioString)
                     for x in s.parts[0].recurse().getElementsByClass(meter.TimeSignature)})
    return {"notes": notes, "chords": sorted(chords), "tempos": [round(q, 1) for _, _, q in tm],
            "bars": bars, "parts": [n for n, _, _ in kept], "meters": meters}


# ---------- 두 악보 시각 맞추기 ----------
HOP = 0.25


def _frames(notes, end, hop=HOP, bass=True):
    """hop 초 칸마다 음이름 12 (+ 낮은 음(베이스) 음이름 12), 울린 길이로 무게."""
    import numpy as np
    # Equivalent tempo/duration fractions can differ by floating-point noise.
    # Do not move an attack one whole comparison frame at an exact boundary.
    frame = lambda t: int(np.floor(max(0.0, t) / hop + 1e-8))
    n = frame(end) + 2
    F = np.zeros((24 if bass else 12, n))
    for t, m, d, _ in notes:
        a, b = frame(t), frame(t + max(d, hop)) + 1
        F[m % 12, a:b] += 1
        if bass and m < 52:
            F[12 + m % 12, a:b] += 1
    norm = np.linalg.norm(F, axis=0, keepdims=True)
    return F / np.maximum(norm, 1e-9)


def warp(A, B):
    """우리 악보 초 → 견줄 악보 초 (DTW, 음이름 흐름). 두 악보가 빠르기를 다르게 적어(루바토·빠르기 바뀜) 시각이 점점
    어긋나도 같은 음악끼리 짝짓는다. 돌려주는 것: (함수, 짝지은 칸의 닮음 평균)."""
    ea, eb = max(t + d for t, _, d, _ in A), max(t + d for t, _, d, _ in B)
    return warp_frames(_frames(A, ea), _frames(B, eb), HOP)


AUDIO_HOP = 0.1


def audio_frames(path):
    """원음 → (0.1초 칸 음이름 12, 음 시작 시각들)."""
    import librosa
    import numpy as np
    from video_train import load_audio
    sr = 22050
    y = load_audio(Path(path), sr)
    hop = 512
    C = librosa.feature.chroma_cqt(y=y, sr=sr, hop_length=hop)
    per = AUDIO_HOP * sr / hop
    n = int(C.shape[1] / per)
    F = np.stack([C[:, int(i * per):max(int(i * per) + 1, int((i + 1) * per))].mean(axis=1) for i in range(n)], axis=1)
    F = F / np.maximum(np.linalg.norm(F, axis=0, keepdims=True), 1e-9)
    on = librosa.onset.onset_detect(y=y, sr=sr, hop_length=256, units="time")
    return F, [float(x) for x in on]


def warp_frames(FA, FB, hop):
    """칸 흐름 FA → FB 짝짓기 (DTW). (A 초 → B 초 함수, 짝지은 칸 닮음 평균)."""
    import librosa
    import numpy as np
    C = 1.0 - FA.T @ FB
    C[~FA.any(axis=0), :] = 0.5                          # 쉼 칸은 어디와도 중간 값
    C[:, ~FB.any(axis=0)] = 0.5
    _, wp = librosa.sequence.dtw(C=C)
    wp = wp[::-1]
    xa, xb = wp[:, 0] * hop, wp[:, 1] * hop
    sim = float(np.mean([FA[:, i] @ FB[:, j] for i, j in wp if FA[:, i].any() and FB[:, j].any()] or [0]))
    ua, idx = np.unique(xa, return_index=True)          # 같은 우리 칸에 여럿이면 가운데
    ub = np.array([np.median(xb[xa == u]) for u in ua])
    ub = np.maximum.accumulate(ub)
    return (lambda t: float(np.interp(t, ua, ub))), sim


# ---------- 셈 ----------
def f1(X, Y, tol=0.12, pc=False):
    ys: dict = {}
    for t, m, *_ in Y:
        ys.setdefault(m % 12 if pc else m, []).append(t)
    for v in ys.values():
        v.sort()
    used, hit = set(), 0
    for t, m, *_ in X:
        k = m % 12 if pc else m
        L = ys.get(k, [])
        j = bisect.bisect_left(L, t - tol)
        while j < len(L) and L[j] <= t + tol:
            if (k, j) not in used:
                used.add((k, j))
                hit += 1
                break
            j += 1
    p, r = hit / max(1, len(X)), hit / max(1, len(Y))
    return 100 * 2 * p * r / max(1e-9, p + r), 100 * p, 100 * r


def _shift(A, d):
    return [(t + d, *rest) for t, *rest in A]


def windows(A, B, size=15.0, reach=4.0):
    """구간마다 시각을 ±reach 초 안에서 다시 맞춰 비교한다(DTW 로 맞춘 뒤면 작게). 각 구간의 밀기 값도 돌려준다."""
    end = max(t for t, *_ in B)
    rows = []
    for s0 in [i * size for i in range(int(end // size) + 1)]:
        b = [x for x in B if s0 <= x[0] < s0 + size]
        if not b:
            continue
        near = [x for x in A if s0 - 5 <= x[0] < s0 + size + 5]
        d = max((f1([x for x in _shift(near, dd) if s0 - 1 <= x[0] < s0 + size + 1], b, pc=True)[0], dd)
                for dd in [i / 20 for i in range(-int(reach * 20), int(reach * 20) + 1)])[1]
        a = [x for x in _shift(A, d) if s0 <= x[0] < s0 + size]
        e, p = f1(a, b), f1(a, b, pc=True)
        import numpy as np
        rows.append({"from": s0, "shift": d, "ours": len(a), "ref": len(b), "f1": e[0], "precision": e[1],
                     "recall": e[2], "f1_pc": p[0], "recall_pc": p[2],
                     "len_ours": float(np.median([x[2] for x in a])) if a else 0.0, "len_ref": float(np.median([x[2] for x in b]))})
    return rows


def chord_agree(ca, cb, shifts, size, end):
    """견줄 악보 코드가 있는 시각마다(0.5초 간격) 우리 코드 근음·장단이 같은지."""
    if not ca or not cb:
        return None

    def at(cs, t):
        i = bisect.bisect_right([c[0] for c in cs], t) - 1
        return cs[i] if i >= 0 else None
    ok = n = 0
    t = cb[0][0]
    while t < end:
        d = shifts.get(int(t // size), 0.0)
        r, o = at(cb, t), at(ca, t - d)
        if r and o:
            n += 1
            ok += r[1] == o[1] and r[2] == o[2]
        t += 0.5
    return 100 * ok / max(1, n)


def harmony_fill(A, B, cb, shifts, size):
    """견줄 악보 코드 구간마다 그 코드 구성음(근음·3음·5음) 중 몇 개를 울리는지 — 우리 / 견줄 악보."""
    if not cb:
        return None
    tones = lambda r, q: {r, (r + (3 if q == "min" else 4)) % 12, (r + 7) % 12}  # noqa: E731
    got = want = 0
    for k, (t, r, q, _) in enumerate(cb):
        e = cb[k + 1][0] if k + 1 < len(cb) else t + 2
        need = tones(r, q)
        d = shifts.get(int(t // size), 0.0)
        ours = {m % 12 for s, m, *_ in A if t - 0.1 <= s + d < e} & need
        ref = {m % 12 for s, m, *_ in B if t - 0.1 <= s < e} & need
        got += len(ours)
        want += len(ref)
    return 100 * got / max(1, want)


def mood(A, B):
    """분위기 닮음: 초당 음 수, 평균 음높이, 음역(10~90%), 평균 음 길이. 각각 비율·차이와 0~100 닮음."""
    import numpy as np

    def stats(X):
        t = np.array([x[0] for x in X])
        m = np.array([x[1] for x in X], float)
        d = np.array([x[2] for x in X], float)
        span = max(1e-9, t.max() - t.min())
        return {"density": len(X) / span, "pitch": float(m.mean()),
                "range": float(np.percentile(m, 90) - np.percentile(m, 10)), "length": float(np.median(d))}
    a, b = stats(A), stats(B)
    sim = [min(a["density"], b["density"]) / max(a["density"], b["density"]),
           max(0.0, 1 - abs(a["pitch"] - b["pitch"]) / 12),
           min(a["range"], b["range"]) / max(1e-9, max(a["range"], b["range"])),
           min(a["length"], b["length"]) / max(1e-9, max(a["length"], b["length"]))]
    return {"ours": a, "ref": b, "score": 100 * sum(sim) / len(sim)}


def lines(notes):
    """같은 순간(0.05초) 음들 중 맨 위(선율)·맨 아래(베이스)."""
    groups: dict = {}
    for x in notes:
        groups.setdefault(round(x[0] / 0.05), []).append(x)
    top = [max(g, key=lambda x: x[1]) for g in groups.values()]
    low = [min(g, key=lambda x: x[1]) for g in groups.values() if len(g) > 1 or min(g, key=lambda x: x[1])[1] < 52]
    return sorted(top), sorted(low)


def meter_agree(ma, mb, f, end):
    """견줄 악보 시각마다(1초) 박자표가 같은지 (우리 박자표 바뀜 시각은 DTW 로 옮긴 뒤)."""
    if not ma or not mb:
        return None
    ma = sorted((f(t), r) for t, r in ma)
    at = lambda ms, t: next((r for s, r in reversed(ms) if s <= t + 1e-6), ms[0][1])  # noqa: E731
    ts = [i * 1.0 for i in range(int(end) + 1)]
    return 100 * sum(at(ma, t) == at(mb, t) for t in ts) / max(1, len(ts))


def _move(S, f):
    return {**S, "notes": sorted((f(t), m, max(0.0, f(t + d) - f(t)), p) for t, m, d, p in S["notes"]),
            "chords": sorted((f(t), *rest) for t, *rest in S["chords"]),
            "meters": sorted((f(t), r) for t, r in S["meters"])}


def onset_fit(notes, onsets, tol=0.07):
    """악보 음 시작(같은 순간은 하나)이 원음의 음 시작과 맞는 비율: 정밀(악보 시작 중 원음에 있는 것)·재현(원음 시작 중 악보에 있는 것)."""
    ts = sorted({round(t, 2) for t, *_ in notes})

    def near(x, L):
        j = bisect.bisect_left(L, x)
        return (j < len(L) and abs(L[j] - x) <= tol) or (j > 0 and abs(L[j - 1] - x) <= tol)
    hit_p = sum(near(t, onsets) for t in ts)
    hit_r = sum(near(o, ts) for o in onsets)
    P, R = hit_p / max(1, len(ts)), hit_r / max(1, len(onsets))
    return {"precision": round(100 * P, 1), "recall": round(100 * R, 1), "f1": round(100 * 2 * P * R / max(1e-9, P + R), 1)}


def compare(ours: str | Path, ref: str | Path, size: float = 15.0, audio: str | Path | None = None) -> dict:
    A, B = read(ours), read(ref)
    raw = A["notes"]
    vs_audio = None
    if audio:                                   # 두 악보를 각각 원음 시각에 맞춘다 (원음이 기준)
        FX, onsets = audio_frames(audio)
        fits = {}
        for key, S in (("ours", A), ("ref", B)):
            e = max(t + d for t, _, d, _ in S["notes"])
            fn, sim = warp_frames(_frames(S["notes"], e, AUDIO_HOP, bass=False), FX, AUDIO_HOP)
            S2 = _move(S, fn)
            fits[key] = (S2, sim)
        A, B = fits["ours"][0], fits["ref"][0]
        vs_audio = {k: {"chroma": round(v[1], 3), "onsets": onset_fit(v[0]["notes"], onsets)} for k, v in fits.items()}
        f, wsim = (lambda t: t), 1.0
    else:
        f, wsim = warp(A["notes"], B["notes"])
        A = _move(A, f)
        f = lambda t: t  # noqa: E731 — 이미 옮김
    rows = windows(A["notes"], B["notes"], size, reach=0.5)
    shifts = {int(r["from"] // size): r["shift"] for r in rows}
    end = max(t for t, *_ in B["notes"])
    total = lambda k: sum(r[k] for r in rows)  # noqa: E731
    hit_pc = sum(r["recall_pc"] * r["ref"] / 100 for r in rows)
    hit = sum(r["recall"] * r["ref"] / 100 for r in rows)
    P = hit / max(1, total("ours"))
    R = hit / max(1, total("ref"))
    Ppc, Rpc = hit_pc / max(1, total("ours")), hit_pc / max(1, total("ref"))
    q = A["tempos"][0] / max(1e-9, B["tempos"][0])
    ta, la = lines(A["notes"])
    tb, lb = lines(B["notes"])
    thin = [r["from"] for r in rows if r["ref"] >= 8 and r["ours"] < 0.5 * r["ref"]]
    res = {
        "tempo": {"ours": A["tempos"], "ref": B["tempos"], "ratio": round(q, 2),
                  "note": "두 배로 적음" if q > 1.6 else "절반으로 적음" if q < 0.63 else ""},
        "bars": {"ours": A["bars"], "ref": B["bars"]},
        "end": {"ours": round(max(t for t, *_ in A["notes"]), 1), "ref": round(end, 1)},
        "notes": {"ours": len(A["notes"]), "ref": len(B["notes"])},
        "f1": round(100 * 2 * P * R / max(1e-9, P + R), 1), "precision": round(100 * P, 1), "recall": round(100 * R, 1),
        "f1_pc": round(100 * 2 * Ppc * Rpc / max(1e-9, Ppc + Rpc), 1),
        "chords": chord_agree(A["chords"], B["chords"], shifts, size, end),
        "harmony_fill": harmony_fill(A["notes"], B["notes"], B["chords"], shifts, size),
        "mood": mood(raw, B["notes"]),
        "melody_f1": round(f1(ta, tb)[0], 1), "melody_f1_pc": round(f1(ta, tb, pc=True)[0], 1),
        "bass_f1": round(f1(la, lb)[0], 1), "bass_f1_pc": round(f1(la, lb, pc=True)[0], 1),
        "meters": {"ours": A["meters"][:12], "ref": B["meters"][:12], "agree": meter_agree(A["meters"], B["meters"], f, end)},
        "warp_sim": round(wsim, 3),
        "vs_audio": vs_audio,
        "thin_from": thin,
        "windows": rows,
        "parts": {"ours": A["parts"], "ref": B["parts"]},
    }
    return res


def report(r: dict) -> str:
    L = []
    t = r["tempo"]
    L.append(f"빠르기  우리 {t['ours'][0]:g} / 견줄 악보 {t['ref'][0]:g}  (비율 {t['ratio']}) {t['note']}")
    L.append(f"마디 수 우리 {r['bars']['ours']} / {r['bars']['ref']}    파트 우리 {r['parts']['ours']} / {r['parts']['ref']}")
    L.append(f"마지막 음 우리 {r['end']['ours']}초 / {r['end']['ref']}초    음 수 {r['notes']['ours']} / {r['notes']['ref']}")
    if r.get("vs_audio"):
        for k, name in (("ours", "우리"), ("ref", "견줄 악보")):
            v = r["vs_audio"][k]
            L.append(f"원음과 견줌 {name}: 음 성분 닮음 {v['chroma']}  음 시작 맞음 F1 {v['onsets']['f1']} "
                     f"(악보 시작 중 원음에 있음 {v['onsets']['precision']}, 원음 시작 중 악보에 있음 {v['onsets']['recall']})")
    else:
        L.append(f"두 악보 맞춤(DTW) 닮음 {r['warp_sim']}")
    L.append(f"음 일치 F1 {r['f1']} (정밀 {r['precision']} 재현 {r['recall']})   음이름 F1 {r['f1_pc']}")
    L.append(f"맨 위 선율 F1 {r['melody_f1']} (음이름 {r['melody_f1_pc']})   베이스 F1 {r['bass_f1']} (음이름 {r['bass_f1_pc']})")
    m = r["meters"]
    if m["agree"] is not None:
        L.append(f"박자표 같은 시간 {m['agree']:.0f}%   우리 {[x[1] for x in m['ours']]}  견줄 {[x[1] for x in m['ref']]}")
    if r["chords"] is not None:
        L.append(f"코드 일치 {r['chords']:.1f}%")
    if r["harmony_fill"] is not None:
        L.append(f"화음 채움 {r['harmony_fill']:.1f}% (견줄 악보가 울린 코드 구성음 대비)")
    m = r["mood"]
    L.append(f"분위기 닮음 {m['score']:.1f}  - 초당 음 {m['ours']['density']:.2f}/{m['ref']['density']:.2f}, "
             f"평균 음높이 {m['ours']['pitch']:.1f}/{m['ref']['pitch']:.1f}, 음역 {m['ours']['range']:.0f}/{m['ref']['range']:.0f}, "
             f"음 길이 {m['ours']['length']:.2f}/{m['ref']['length']:.2f}초")
    if r["thin_from"]:
        L.append("음이 절반도 안 되는 구간: " + ", ".join(f"{int(s)}초~" for s in r["thin_from"]))
    L.append("구간별 (견줄 악보 초, 밀기, 음 수 우리/견줄, F1 정밀 재현, 음이름F1, 음 길이 중앙값 우리/견줄):")
    for w in r["windows"]:
        L.append(f"  {w['from']:5.0f} {w['shift']:+5.2f} {w['ours']:4d}/{w['ref']:4d}  {w['f1']:5.1f} {w['precision']:5.1f} "
                 f"{w['recall']:5.1f}  {w['f1_pc']:5.1f}  {w['len_ours']:.2f}/{w['len_ref']:.2f}")
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description="두 악보 견주기 (우리 악보 대 견줄 악보)")
    ap.add_argument("ours")
    ap.add_argument("ref")
    ap.add_argument("--window", type=float, default=15.0)
    ap.add_argument("--json")
    ap.add_argument("--audio", help="원음 — 주면 두 악보를 각각 원음 시각에 맞추고, 원음과 얼마나 맞는지도 잰다")
    a = ap.parse_args()
    r = compare(a.ours, a.ref, a.window, a.audio)
    print(report(r))
    if a.json:
        Path(a.json).write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
