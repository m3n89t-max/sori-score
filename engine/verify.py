"""채보 재검증 (3-20): 한 번 듣고 끝내지 않고, 원음을 조건을 바꿔 다시 들어 채보와 대 본다 — 코딩의 테스트처럼.

곡 전체를 높이만 −2~+2 반음 바꿔 다섯 번 듣고, 세 번 이상 들린 음만 악보에 남긴다(빠진 음은 더하고 헛들은 음은 뺀다).
다섯 번이 많이 갈린 마디는 `bars` 로 남겨 화면이 "확인해 볼 마디"로 알려 준다.

정답 곡으로 고른 것 (sample/verify/, 음 F1, 한 번 → 다섯 번): 피아노 3곡 92.8→94.0, 합주 5곡 87.2→89.9.
해 봤지만 넣지 않은 것:
  - 채보한 음을 소리로 만들어 원음과 견주기: 틀린 구간과 거의 상관이 없다(피아노 0.05, 합주 0.14, 기타 −0.15). 틀린 음은
    대개 옥타브·배음이라 소리가 닮았다. 다섯 번이 갈린 정도는 0.52, 0.64, 0.24.
  - 되풀이·화음으로 애매한 음 가르기: 세 표 규칙과 같거나 낮다.
피아노 독주·합주곡(다악기 모델로 원음을 통째로 듣는 곡)에만 한다. 기타는 8곡이 엇갈려(canon +1.7, maria −0.7, 나머지 ±0.2 안팎)
빼 두었고, 반주 음원 멜로디(lead)는 합의가 한 번보다 낮다(55.2→53.7).
"""
from __future__ import annotations

import sys
from pathlib import Path

import relisten as RL

SR = 16000
DOUBT = {2: 1.0, 3: 1.0, 4: 0.5}     # 표 수마다 의심 무게 (다섯 번 기준)
BAR_DOUBT = 0.5                      # 마디의 의심이 남은 음 수의 이만큼을 넘으면 확인해 볼 마디
BAR_SHARE, BAR_MAX = 0.2, 12         # 그래도 곡의 이만큼, 이 개수까지만 (가장 의심스러운 곳부터)


def agree(passes: list[list]) -> tuple[list[list], dict]:
    """번마다 들은 음 → (합의한 음 [[시작, 끝, 음, program], ...], 기록). passes[0] = 높이를 안 바꾼 번."""
    full = len(passes) == len(RL.SHIFTS)
    need = RL.VOTES if full else len(passes) // 2 + 1
    out, doubt = [], []
    for a, b, p, k in RL.vote(passes, 1):
        if full and k in DOUBT:
            doubt.append([round(a, 3), DOUBT[k]])
        if k < need:
            continue
        prog = [n[3] for ns in passes for n in ns if len(n) > 3 and n[2] == p and abs(n[0] - a) <= RL.TOL_SOFT]
        out.append([a, b, p, max(set(prog), key=prog.count) if prog else 0])
    first: dict[int, list[float]] = {}
    for a, _, p, *_ in passes[0]:
        first.setdefault(int(p), []).append(a)
    same = 0
    for a, _, p, _ in out:
        near = [t for t in first.get(p, []) if abs(t - a) <= RL.TOL_SOFT]
        if near:
            first[p].remove(min(near, key=lambda t: abs(t - a)))
            same += 1
    return out, {"passes": len(passes), "added": len(out) - same, "removed": len(passes[0]) - same,
                 "notes": len(out), "doubt": doubt}


def multi(wav, model) -> tuple[list, dict | None]:
    """원음 통째로 (피아노 독주·합주곡). model: wav → 음표, model.many: [파일] → [음표 또는 None] (한꺼번에).
    세 번도 못 들으면 한 번 들은 그대로 (기록은 None)."""
    many = getattr(model, "many", None)
    if many is None:
        return model(wav), None
    import librosa
    import multi as M
    import soundfile as sf
    try:
        y = librosa.load(str(wav), sr=SR)[0]
        files = []
        for n in RL.SHIFTS:
            f = Path(wav).with_name(f"listen_{n}.flac")
            sf.write(str(f), RL.shifted(y, SR, n), SR)
            files.append(f)
        passes = []
        for n, got in zip(RL.SHIFTS, many(files)):
            if got:
                r = 2 ** (n / 12)
                passes.append([[a * r, b * r, int(p) - n, prog] for a, b, p, prog in got if prog != M.DRUM and b > a])
            elif n == 0:                          # 원래 높이로 들은 것이 없으면 견줄 바탕이 없다
                break
        for f in files:
            f.unlink(missing_ok=True)
        if len(passes) >= 3:
            return agree(passes)
        if passes:
            return passes[0], None
    except Exception as e:  # noqa: BLE001 — 재검증은 덤: 안 되면 한 번 들은 그대로
        print(f"[verify] skipped: {e!r}", file=sys.stderr)
    return model(wav), None


def bars(an: dict, notes: list, doubt: list) -> list[int]:
    """다섯 번이 많이 갈린 마디 번호 (악보에 보이는 번호), 곡 순서로."""
    import bisect
    import rhythm as R
    if not notes:
        return []
    off = R.bar_offset(an)
    b = R.bars(an, off)
    end, starts, n = max(x[0] for x in notes), [], 1
    while not starts or starts[-1] <= end:
        starts.append(RL._seconds(an, R.bar_start(b, n) - off))
        n += 1
    at = lambda t: bisect.bisect_right(starts, t + 0.05)          # noqa: E731 — 마디선에 살짝 앞서 친 음은 그 마디로
    kept: dict[int, int] = {}
    bad: dict[int, float] = {}
    for x in notes:
        kept[at(x[0])] = kept.get(at(x[0]), 0) + 1
    for t, w in doubt:
        bad[at(t)] = bad.get(at(t), 0.0) + w
    rate = {k: v / max(2, kept.get(k, 0)) for k, v in bad.items() if k >= 1}
    top = sorted((k for k in rate if rate[k] >= BAR_DOUBT), key=lambda k: -rate[k])
    return sorted(top[:min(BAR_MAX, max(1, int(BAR_SHARE * (len(starts) - 1))))])


def record(an: dict, heard: list[tuple[list, dict | None]]) -> None:
    """들은 파트마다의 기록 → an["verify"] (화면·summary 용)."""
    done = [(ns, r) for ns, r in heard if r and ns]
    if not done:
        return
    try:
        found = sorted({b for ns, r in done for b in bars(an, ns, r["doubt"])})
    except Exception as e:  # noqa: BLE001
        print(f"[verify] bars skipped: {e!r}", file=sys.stderr)
        found = []
    an["verify"] = {**{k: sum(r[k] for _, r in done) for k in ("added", "removed", "notes")},
                    "passes": max(r["passes"] for _, r in done), "bars": found}
