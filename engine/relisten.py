"""고른 마디만 원음을 다시 듣고 고치기 (3-17).

채보할 때 한 번 들은 것으로 끝내지 않고, 사용자가 고른 마디 앞뒤를 잘라 높이를 조금씩 바꿔(−2~+2 반음) 다섯 번 듣는다.
높이를 바꾸면 모델이 헷갈리는 자리도 달라지므로, 과반(세 번)이 들은 음만 남기면 한 번 들은 것보다 정확하다
(정답 악보 음 F1: 짐노페디 96.0→98.8, '비밀' 94.5→95.3, '썸머' 87.3→87.7, sample/relisten/).
박자도 그 마디 안에서 다시 잡는다 (refit): 빠르기가 흔들리는 곡은 박 추적이 0.1박쯤 밀려 8분음표가 16분 자리로 적힌다.

결과는 수정 하나(edits 의 op "heard")로 남아 되돌릴 수 있고, 채보 결과(analysis) 좌표라 어느 편성에나 적용된다.
"""
from __future__ import annotations

import numpy as np

TPB, GRID = 960, 240
SHIFTS = (0, -1, 1, -2, 2)      # 반음
VOTES = 3                       # 다섯 번 가운데 이만큼 들린 음만
TOL = 0.07                      # 같은 음으로 묶는 시작 시각 차이(초). 현악기처럼 무르게 시작하는 음은 TOL_SOFT 까지
TOL_SOFT = 0.16
CONTEXT = 5.0                   # 고른 마디 앞뒤로 함께 듣는 길이(초)
GAP = 1.0                       # 이어 붙인 다섯 번 사이의 쉼(초)


# ---------- 여러 번 듣기 ------------------------------------------------------------------------------------------
def shifted(y, sr: int, n: int):
    """되감기 속도로 높이를 n 반음 바꾼 소리 (길이는 1/r 배). 음질이 상하지 않는다."""
    import soxr
    return y if n == 0 else soxr.resample(y, sr * 2 ** (n / 12), sr)


def tape(y, sr: int):
    """다섯 번 들을 소리를 한 줄로: (이어 붙인 소리, [(반음, 시작 초, 길이 초), ...]). 모델을 한 번만 부른다."""
    out, marks, t = [], [], 0.0
    for n in SHIFTS:
        z = shifted(y, sr, n)
        out += [z, np.zeros(int(GAP * sr), np.float32)]
        marks.append((n, t, len(z) / sr))
        t += len(z) / sr + GAP
    return np.concatenate(out).astype(np.float32), marks


def untape(notes: list, marks: list) -> list[list]:
    """이어 붙인 소리에서 들은 음 → 번마다 [[시작, 끝, 음, ...], ...] (원래 시각·높이로)."""
    out = []
    for n, t0, dur in marks:
        r = 2 ** (n / 12)
        out.append([[(a - t0) * r, (min(b, t0 + dur) - t0) * r, int(p) - n, *rest]
                    for a, b, p, *rest in notes if t0 - 0.02 <= a < t0 + dur])
    return out


def vote(passes: list[list], need: int = VOTES) -> list[tuple]:
    """같은 높이에서 거의 같은 때 시작한 음을 묶어 [(시작, 끝, 음, 표 수), ...]. need 표 이상만."""
    by: dict[int, list] = {}
    for k, notes in enumerate(passes):
        for a, b, p, *_ in notes:
            by.setdefault(int(p), []).append((a, b, k))
    out = []
    for p, xs in by.items():
        xs.sort()
        groups: list[list] = []
        for x in xs:
            if groups and x[0] - groups[-1][0][0] <= 2 * TOL and x[2] not in {g[2] for g in groups[-1]}:
                groups[-1].append(x)
            else:
                groups.append([x])
        # 무르게 시작하는 음: 번마다 시각이 조금씩 달라 두 묶음으로 갈라졌으면 하나로 (서로 다른 번의 음일 때만)
        merged: list[list] = []
        for g in groups:
            if merged and g[0][0] - np.median([x[0] for x in merged[-1]]) <= TOL_SOFT \
                    and not {x[2] for x in g} & {x[2] for x in merged[-1]}:
                merged[-1] += g
            else:
                merged.append(g)
        for g in merged:
            if len(g) >= need:
                out.append((float(np.median([x[0] for x in g])), float(np.median([x[1] for x in g])), p, len(g)))
    return sorted(out)


# ---------- 박자 다시 잡기 ----------------------------------------------------------------------------------------
# 값은 sample/relisten/sweep.py 로 고름: 박이 맞은 곡은 그대로(짐노페디 95.5, '비밀' 94.9), 일부러 ±0.18박 흔든 박에서는
# 83~87 → 95.5, 81~87 → 94.5 로 되살아난다.
REACH = 0.3                     # 박 하나를 옮길 수 있는 한계 (박)
STEPS = 25
SIGMA = 0.07                    # 사람이 흔들리는 정도 (박)
SLOT = ((0.0, 0.0), (0.25, 2.4), (0.5, 0.75), (0.75, 2.4), (1.0, 0.0))     # 박 안 자리와 벌점 (16분 자리는 비싸게)
BEND = 30.0                     # 옆 박과 길이가 달라지는 데 대한 벌점
STAY = 4.0                      # 추적한 박에서 벗어나는 데 대한 벌점
MIN_GAIN = 0.15                 # 음 하나에 이만큼도 나아지지 않으면 추적한 박 그대로


def clusters(onsets: list[float], join: float = 0.045) -> list[tuple[float, float]]:
    """거의 같은 때 시작한 음들을 하나로: [(시각, 무게)]. 화음은 조금 더 무겁게."""
    out: list[list[float]] = []
    for t in sorted(onsets):
        if out and t - out[-1][-1] <= join and t - out[-1][0] <= 2 * join:
            out[-1].append(t)
        else:
            out.append([t])
    return [(float(np.mean(c)), min(2.0, 1 + 0.25 * (len(c) - 1))) for c in out]


def refit(beats, onsets: list[float]) -> np.ndarray:
    """박 시각을 조금씩(±REACH 박) 옮겨, 음들이 쉬운 자리(박·반 박)에 오고 빠르기는 부드럽게 바뀌도록 (Viterbi)."""
    b = np.asarray(beats, float)
    if len(b) < 3 or len(onsets) < 4:
        return b
    gap = np.diff(b)
    local = np.array([np.median(gap[max(0, i - 4): i + 5]) for i in range(len(gap))])     # 그 둘레의 빠르기
    cl = clusters(onsets)
    offs = np.linspace(-REACH, REACH, STEPS)
    size = np.append(local, local[-1])
    pos = b[:, None] + offs[None, :] * size[:, None]
    stay = STAY * (offs / REACH) ** 2
    slots, pen = np.array([s for s, _ in SLOT]), np.array([p for _, p in SLOT])
    times, weight = np.array([c[0] for c in cl]), np.array([c[1] for c in cl])
    zero = STEPS // 2

    def segment(i: int) -> np.ndarray:
        """박 i 의 자리 a, 다음 박의 자리 c 마다 그 사이 음들의 벌점 + 빠르기 벌점 → (STEPS, STEPS)."""
        A, C = pos[i][:, None], pos[i + 1][None, :]
        L = np.maximum(C - A, 1e-3)
        cost = BEND * np.log(L / local[i]) ** 2
        near = (times >= pos[i][0]) & (times < pos[i + 1][-1])
        for t, w in zip(times[near], weight[near]):
            ph = (t - A) / L
            c = np.min(((ph[..., None] - slots) / SIGMA) ** 2 / 2 + pen, axis=-1)
            cost = cost + np.where((ph >= 0) & (ph < 1), w * np.minimum(c, 6.0), 0.0)
        return cost

    costs = [segment(i) for i in range(len(b) - 1)]
    best, back = stay.copy(), []
    for i, c in enumerate(costs):
        total = best[:, None] + c
        back.append(np.argmin(total, axis=0))
        best = total[back[-1], np.arange(STEPS)] + stay
    k = int(np.argmin(best))
    plain = sum(c[zero, zero] for c in costs)
    if plain - best[k] < MIN_GAIN * len(cl):
        return b
    path = [k]
    for bk in reversed(back):
        path.append(int(bk[path[-1]]))
    return pos[np.arange(len(b)), path[::-1]]


# ---------- 고른 마디 다시 듣기 -----------------------------------------------------------------------------------
MAX_BARS = 16                   # 한 번에 다시 듣는 마디 수
NEAR = GRID                     # 마디선에 걸친 음: 이 안에서 마디를 넘나든다


class NotHeard(ValueError):
    """다시 들을 수 없는 까닭 (사용자에게 그대로 보인다)."""


def whole_mix(an: dict) -> bool:
    """악기를 나누지 않고 원음을 통째로 채보한 곡인가 (피아노 독주·합주곡). 아니면 악기를 나눈 뒤 파트마다 듣는다."""
    src = set(an.get("sources") or ())
    return "piano" in src and src <= {"piano", "lead"} and an.get("lead") != "melody"


def check(an: dict, bar: int, bar_end: int) -> None:
    if an.get("origin") == "sheet":
        raise NotHeard("악보에서 옮긴 곡이라 소리로 다시 채보할 수 없습니다")
    if {"melody", "bass"} & set(an.get("heard") or ()):          # 시험 엔진이 곡 전체를 들은 곡: 우리 모델로 바꿔 쓰면 앞뒤가 안 맞는다
        raise NotHeard("시험 엔진으로 채보한 곡은 마디만 다시 들을 수 없습니다. 시험을 끄고 새로 채보하면 쓸 수 있습니다")
    if not 1 <= bar <= bar_end:
        raise NotHeard("마디 번호가 올바르지 않습니다")
    if bar_end - bar + 1 > MAX_BARS:
        raise NotHeard(f"한 번에 {MAX_BARS}마디까지 다시 들을 수 있습니다")


def _seconds(an: dict, t: float) -> float:
    g = an["grid"]
    b, i = np.asarray(g["beats"], float), t / TPB + g["origin"]
    per = float(np.median(np.diff(b)))
    if i < 0:
        return float(b[0] + i * per)
    if i > len(b) - 1:
        return float(b[-1] + (i - len(b) + 1) * per)
    return float(np.interp(i, np.arange(len(b)), b))


def _mix(wav, multi_model) -> list:
    """원음 통째로 다섯 번 → 합의한 음 [[시작, 끝, 음, program], ...]"""
    import librosa
    import soundfile as sf
    from pathlib import Path
    import multi
    y = librosa.load(str(wav), sr=16000)[0]
    z, marks = tape(y, 16000)
    f = Path(wav).with_name("tape.wav")
    sf.write(str(f), z, 16000)
    passes = untape([n for n in multi_model(f) if n[3] != multi.DRUM], marks)
    out = []
    for a, b, p, _ in vote(passes):             # 악기 번호는 많이 들은 쪽으로
        prog = [n[3] for ns in passes for n in ns if n[2] == p and abs(n[0] - a) <= TOL_SOFT]
        out.append([a, b, p, max(set(prog), key=prog.count) if prog else 0])
    return out


def _guitar(wav, device: str, low: int | None = None) -> list:
    """기타 스템 다섯 번 (우리 모델, 없으면 한 번 듣는 예전 방식)."""
    import crnn
    import librosa
    ck = crnn.MODELS / "guitar.pth"
    lo, hi = crnn.GUITAR_RANGE
    lo = low or lo                              # 6번 줄을 내린 곡 (solo.tuning)
    if ck.exists():
        z, marks = tape(librosa.load(str(wav), sr=crnn.SR)[0], crnn.SR)
        return [[a, b, p] for a, b, p, _ in vote(untape(crnn.notes(z, ck, crnn.GUITAR_TH, device), marks)) if lo <= p <= hi]
    import pipeline
    from pathlib import Path
    return pipeline.guitar_notes(Path(wav), Path(wav).parent, device) or []


def _vocals(wav) -> list:
    """노래 스템 다섯 번 → [[시작, 끝, 음, 세기], ...]"""
    import librosa
    import melody as mel
    import soundfile as sf
    from pathlib import Path
    z, marks = tape(librosa.load(str(wav), sr=22050)[0], 22050)
    f = Path(wav).with_name("vocals_tape.wav")
    sf.write(str(f), z, 22050)
    return [[a, b, p, 0.5] for a, b, p, _ in vote(untape(mel.vocal_notes(str(f))[0], marks))]


def hear(wav, an: dict, work, device: str, multi_model) -> dict:
    """자른 소리(wav) → 파트마다 들은 음(자른 소리 안의 초). 베이스·섞인 피아노는 파일 이름만 (격자가 정해진 뒤 채보)."""
    if whole_mix(an):
        return {"mix": _mix(wav, multi_model)}
    from pathlib import Path
    import pipeline
    src = set(an.get("sources") or ())
    stems = Path(work) / "stems"
    if src == {"guitar"}:                       # 기타 솔로: 나누지 않는다
        return {"guitar": _guitar(wav, device, 38 if an.get("tuning") else None)}
    pipeline.separate(Path(wav), stems, device)
    out: dict = {"stems": stems}
    if "guitar" in src - set(an.get("heard") or ()):      # 여러 악기를 모은 반주는 기타 스템만 다시 들으면 사라진다 → 그대로 둔다
        out["guitar"] = _guitar(stems / "guitar.wav", device)
    if "vocals" in src:
        out["vocals"] = _vocals(stems / "vocals.wav")
    if "lead" in src:                           # 멜로디 악기 모델은 한 번 들은 것이 합의보다 나았다 ('겨울의 찻집' 55.2 대 53.7)
        import crnn
        out["lead"] = crnn.lead(stems, device) or []
    return out


def events(an: dict, heard: dict, t0: float, work) -> tuple[dict, np.ndarray]:
    """들은 음 → (파트 이름 → 이벤트(채보 결과 좌표), 다시 잡은 박 시각). t0: 자른 소리가 원음의 몇 초부터인지."""
    from pathlib import Path
    import multi
    from score import Grid
    g = an["grid"]
    beats = np.asarray(g["beats"], float)
    firm = [n[0] + t0 for k in ("mix", "guitar", "lead") for n in heard.get(k) or []]
    if firm and not an.get("drums"):            # 드럼이 있으면 빠르기는 드럼이 지킨다 (추적한 박 그대로)
        i, j = np.searchsorted(beats, [min(firm) - 0.2, max(firm) + 0.2])
        i, j = max(0, int(i) - 1), min(len(beats), int(j) + 1)
        beats[i:j] = refit(beats[i:j], firm)
    late = lambda ns: [[n[0] + t0, n[1] + t0, *n[2:]] for n in ns]          # noqa: E731
    grid = Grid(beats, g["origin"], g["num_beats"])
    out: dict[str, list] = {}
    if "mix" in heard:
        if "lead" in (an.get("sources") or ()):
            out["melody"], out["piano"], _ = multi.build(late(heard["mix"]), grid)
        else:
            out["piano"] = multi.piano_events(late(heard["mix"]), grid)
    if heard.get("lead"):
        out["melody"] = multi.lead_line(late(heard["lead"]), grid)
    if heard.get("guitar"):
        import fingering
        from score import guitar_events, guitar_tab
        if src_solo := set(an.get("sources") or ()) == {"guitar"}:
            import solo
            heard = {**heard, "guitar": solo.rolled(heard["guitar"])[0]}
        raw = Path(work) / "guitar.gp5"
        shift = guitar_tab(late(heard["guitar"]), grid, raw)
        for level in ("easy", "faithful"):
            fixed = Path(work) / f"guitar_{level}.gp5"
            fingering.correct(str(raw), str(fixed), level)
            out[f"guitar_{level}"] = guitar_events(str(fixed), shift)
        if not {"vocals", "lead"} & set(an.get("sources") or ()) and "guitar" not in (an.get("heard") or ()):
            import subdivide
            out["guitar_faithful"], _ = subdivide.restore(out["guitar_faithful"], late(heard["guitar"]), grid)
        if src_solo:
            out["guitar_faithful"], _ = solo.restore(out["guitar_faithful"], late(heard["guitar"]), grid, an.get("tuning") or "standard")
    if heard.get("vocals"):
        import melody as mel
        out["melody"] = mel.to_line(mel.fix_octaves(late(heard["vocals"]))[0], grid)
    if heard.get("stems"):
        from score import bass_events, poly_events
        cut = Grid(beats - t0, g["origin"], g["num_beats"])                 # 스템은 자른 소리의 시각
        src, stems = set(an.get("sources") or ()), heard["stems"]
        if "bass" in src:
            out["bass"] = bass_events(str(stems / "bass.wav"), cut)
        if "piano" in src - set(an.get("heard") or ()):
            out["piano"] = poly_events(str(stems / "piano.wav"), cut)
    return out, beats


def old_events(an: dict, name: str) -> list:
    return an["guitar"][name[7:]] if name.startswith("guitar_") else an.get(name) or []


def compare(old: list, new: list) -> tuple[int, int, int]:
    """(더한 음, 뺀 음, 자리만 옮긴 음) — 같은 높이가 반 박 안에 있으면 옮긴 것."""
    a = sorted((p, t) for t, _, ps in old for p in ps)
    c = sorted((p, t) for t, _, ps in new for p in ps)
    both = set(a) & set(c)
    a, c, moved = [x for x in a if x not in both], [x for x in c if x not in both], 0
    for p, t in list(c):
        near = [x for x in a if x[0] == p and abs(x[1] - t) <= TPB // 2]
        if near:
            a.remove(min(near, key=lambda x: abs(x[1] - t)))
            c.remove((p, t))
            moved += 1
    return len(c), len(a), moved


def patch(an: dict, new: dict, beats, bar: int, bar_end: int) -> dict:
    """고른 마디의 새 음만 골라 수정 하나(op "heard")로. 틱은 모두 고른 첫 마디의 시작에서 잰다."""
    import rhythm as R
    off = R.bar_offset(an)
    b = R.bars(an, off)
    lo, hi = R.bar_start(b, bar) - off, R.bar_start(b, bar_end + 1) - off
    g = an["grid"]
    was = np.asarray(g["beats"], float)
    moved = not np.allclose(was, beats)

    def again(t: int) -> int:
        """예전 음이 다시 잡은 박에서는 어느 틱인가 (마디선에 걸친 음이 어느 마디 것인지 볼 때)."""
        s = _seconds(an, t)
        i = np.interp(s, beats, np.arange(len(beats)))
        return int(round((i - g["origin"]) * TPB / GRID)) * GRID

    parts, drop, added, removed, shifted_n = {}, {}, 0, 0, 0
    for name, ev in new.items():
        old = [(int(t), int(l), [int(p) for p in ps]) for t, l, ps in old_events(an, name)]
        got = [(int(t), int(l), [int(p) for p in ps]) for t, l, ps in ev if lo <= t < hi]
        if not got and any(lo <= t < hi for t, _, _ in old):
            continue                            # 이 파트는 아무것도 못 들었다: 지우지 않고 그대로 둔다
        gone = []
        if moved:
            now = {(t, p) for t, _, ps in got for p in ps}
            # 앞 마디 끝에 적혀 있던 음이 이 마디의 첫 박이었으면 앞 마디에서 뺀다
            gone = [[t - lo, p] for t, _, ps in old if lo - NEAR <= t < lo and again(t) >= lo for p in ps if (lo, p) in now]
            # 이 마디 끝에 적혀 있던 음이 다음 마디의 첫 박이었으면 다음 마디에 넣는다 (이미 있으면 그대로)
            near = {p for t, _, ps in old if hi <= t <= hi + NEAR for p in ps}
            tail = [(t, l, [p for p in ps if p not in near]) for t, l, ps in ev if t == hi]
            lost = {p for t, _, ps in old if hi - 2 * NEAR <= t < hi and again(t) >= hi for p in ps}
            got += [(int(t), int(l), [p for p in ps if p in lost]) for t, l, ps in tail if lost & set(ps)]
        if name != "guitar_easy":
            x, y, z = compare([e for e in old if lo <= e[0] < hi], got)
            added, removed, shifted_n = added + x, removed + y, shifted_n + z
        parts[name] = [[t - lo, min(l, 16 * TPB), ps] for t, l, ps in got]
        if gone:
            drop[name] = gone
    op = {"op": "heard", "bar": bar, "bar_end": bar_end, "parts": parts, "added": added, "removed": removed, "moved": shifted_n}
    if drop:
        op["drop"] = drop
    if moved:                                   # 원음과 견주어 들을 때의 마디 자리도 함께 옮긴다
        i, j = lo // TPB + g["origin"], -(-hi // TPB) + g["origin"]
        op["beats"] = [[k - g["origin"] - lo // TPB, round(float(beats[k]), 3)] for k in range(max(0, i), min(len(beats), j + 1))]
    return op


def run(sound, an: dict, bar: int, bar_end: int, work, device: str = "cpu", multi_model=None) -> dict:
    """원곡 소리에서 bar~bar_end 마디를 다시 듣고 수정 하나를 돌려준다. an: 지금까지의 수정이 적용된 채보 결과."""
    from pathlib import Path
    import pipeline
    import rhythm as R
    check(an, bar, bar_end)
    off = R.bar_offset(an)
    b = R.bars(an, off)
    s = _seconds(an, R.bar_start(b, bar) - off)
    e = _seconds(an, R.bar_start(b, bar_end + 1) - off)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    t0 = max(0.0, s - CONTEXT)
    wav = pipeline.cut_audio(Path(sound), work / "window.wav", t0, e + CONTEXT - t0)
    new, beats = events(an, hear(wav, an, work, device, multi_model), t0, work)
    op = patch(an, new, beats, bar, bar_end)
    if not any(op["parts"].values()):
        raise NotHeard("그 마디에서는 또렷한 음을 듣지 못해 악보를 그대로 두었습니다")
    if not op["added"] and not op["removed"] and not op["moved"]:
        raise NotHeard("다시 들어도 지금 악보와 같습니다")
    return op


# ---------- 적용 -------------------------------------------------------------------------------------------------
NOTE_OPS = ("set_pitch", "delete_note", "add_note", "set_length", "write_bars", "clear", "simplify", "transpose")


def _without(e: dict, bar: int, bar_end: int, measure) -> list[dict]:
    """앞서 한 음 수정 e 에서 다시 들은 마디를 뺀 나머지. 넓은 구간에 한 옮기기·단순하게는 새로 들은 음에도 그대로 건다."""
    import rhythm as R
    if e["op"] not in NOTE_OPS:
        return [e]
    a, z = e["bar"], e.get("bar_end", e["bar"])
    if z < bar or a > bar_end:
        return [e]
    if bar <= a and z <= bar_end:
        return []
    if e["op"] in ("transpose", "simplify"):
        return [e]
    out = []
    for x, y in ((a, bar - 1), (bar_end + 1, z)):
        if x > y:
            continue
        c = {**e, "bar": x, "bar_end": y}
        if e["op"] == "write_bars":
            base, lo, hi = R.bar_start(measure, a), R.bar_start(measure, x), R.bar_start(measure, y + 1)
            c["notes"] = [[base + t - lo, l, ps] for t, l, ps in e["notes"] if lo <= base + t < hi]
        out.append(c)
    return out


def apply(an: dict, edits: list[dict] | None) -> tuple[dict, list[dict]]:
    """수정 목록의 "heard" 를 채보 결과에 적용한 (사본, 나머지 수정). 없으면 그대로."""
    if not any(e["op"] == "heard" for e in edits or []):
        return an, list(edits or [])
    import rhythm as R
    off = R.bar_offset(an)
    measure = R.bars(an, off)
    g = an["grid"]
    an = {**an, "bar_offset": off, "guitar": dict(an["guitar"]), "grid": {**g, "beats": list(g["beats"])}}   # 마디 번호는 그대로
    rest: list[dict] = []
    for e in edits:
        if e["op"] != "heard":
            rest.append(e)
            continue
        lo, hi = R.bar_start(measure, e["bar"]) - off, R.bar_start(measure, e["bar_end"] + 1) - off
        for name, notes in e["parts"].items():
            gone = {(lo + t, p) for t, p in (e.get("drop") or {}).get(name, [])}
            by: dict[int, list] = {}
            for t, l, ps in old_events(an, name):
                left = [p for p in ps if (t, p) not in gone]
                if left and not lo <= t < hi:
                    by[t] = [t, l, left]
            for t, l, ps in notes:
                cur = by.get(lo + t)
                by[lo + t] = [lo + t, max(l, cur[1]), sorted({*cur[2], *ps})] if cur else [lo + t, l, list(ps)]
            ev = [by[t] for t in sorted(by)]
            if name == "melody":                # 한 줄 선율: 겹치지 않게
                ev = [[t, min(l, nxt - t) if nxt else l, ps[-1:]] for (t, l, ps), nxt in zip(ev, [x[0] for x in ev[1:]] + [None])]
            if name.startswith("guitar_"):
                an["guitar"][name[7:]] = ev
            else:
                an[name] = ev
        beats = an["grid"]["beats"]
        for k, sec in e.get("beats") or []:
            i = lo // TPB + k + g["origin"]
            if 0 < i < len(beats) - 1 and beats[i - 1] < sec < beats[i + 1]:
                beats[i] = sec
        rest = [x for r in rest for x in _without(r, e["bar"], e["bar_end"], measure)]
    return an, rest
