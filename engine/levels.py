"""난이도 네 단계 (2026-12-22, 송스크립션 편곡 화면 참고).

  faithful  원곡 그대로   들린 음을 모두 (16분 격자)
  medium    중급          원곡 그대로를 바탕으로 반주·베이스·드럼을 8분 격자로, 화음은 한 번에 4음(피아노는 한 손 3음)까지
  easy      쉬운 버전     예전 그대로 (8분 격자, 7프렛 안, 코드로 새로 쓴 반주)
  beginner  입문          쉬운 버전을 바탕으로 멜로디는 한 음씩, 반주는 반 마디에 화음 하나(3음), 베이스는 반 마디에 한 음,
                          드럼은 4분 격자의 킥·스네어·하이햇만

편곡기(score·ensemble·orchestrate)와 채보 결과(analysis.json)는 여전히 faithful·easy 두 가지만 안다: `base()` 로 바탕
난이도를 넘기고, 편곡기가 역할별 음을 다 만든 뒤 사용자 수정을 넣기 직전(edits.apply_parts)에 `thin()` 이 덜어 낸다.
그래서 사용자가 고친 음은 덜어 내지 않는다. 멜로디 음 높이는 바꾸지 않고(입문도 같은 순간 겹친 음만 맨 윗음 하나로),
없는 음을 지어내지 않는다.
"""
from __future__ import annotations

TPB = 960
BASE = {"faithful": "faithful", "medium": "faithful", "easy": "easy", "beginner": "easy"}
LEVELS = tuple(BASE)
NAMES = {"faithful": "원곡 그대로", "medium": "중급", "easy": "쉬운 버전", "beginner": "입문"}   # 화면 이름 (web site.ts LEVELS)

ACTIVE: str | None = None        # pipeline.arrange 가 편곡하는 동안만 "medium" / "beginner"

DRUM_KEEP = {35, 36, 38, 40, 42, 44, 46, 49, 51, 57}    # 입문 드럼: 킥·스네어·하이햇·크래시·라이드


def label(level: str) -> str:
    """악보 머리글의 난이도 이름. 편곡기는 바탕 난이도만 받으므로 편곡 중인 단계(ACTIVE)가 있으면 그 이름."""
    return {"faithful": "원곡 충실", "medium": "중급", "easy": "쉬운 버전", "beginner": "입문"}[ACTIVE or level]


def base(level: str) -> str:
    return BASE.get(level, level)


def extra(level: str) -> str | None:
    return level if level in ("medium", "beginner") else None


def _kind(role: str) -> str:
    r = role.split()[0]
    if r in ("melody", "harmony"):
        return "line"
    if r in ("bass", "drums", "piano"):
        return r
    return "poly"


def _bars(measure):
    import rhythm as R
    return (lambda t: R.bar_start(measure, R.bar_number(measure, t))), (lambda t: R.bar_start(measure, R.bar_number(measure, t) + 1))


def _slots(ev, measure, grid_of):
    """같은 격자 칸(마디 시작에서 센 칸)에 드는 음을 모은다: {칸 시작: [(t, l, ps)...]}, 칸 끝."""
    start_of, end_of = _bars(measure)
    out: dict[int, list] = {}
    ends: dict[int, int] = {}
    for t, l, ps in sorted(ev, key=lambda e: e[0]):
        b = start_of(t)
        g = grid_of(end_of(t) - b)
        s = b + (t - b + g // 3) // g * g          # 칸 앞 1/3 안이면 그 칸, 늦게 친 음은 다음 칸
        s = min(s, end_of(t) - g) if end_of(t) - b >= g else b
        out.setdefault(s, []).append((t, l, list(ps)))
        ends[s] = end_of(t)
    return out, ends


def _lengths(events, ends, longest=None):
    """칸마다 하나씩 남은 음의 길이: 다음 음까지(마디는 넘지 않음). longest 가 있으면 원래 길이를 넘지 않는다."""
    keys = sorted(events)
    out = []
    for i, s in enumerate(keys):
        nxt = keys[i + 1] if i + 1 < len(keys) else 10 ** 12
        ln = min(nxt, ends[s]) - s
        if longest is not None:
            ln = min(ln, max(longest[s], TPB // 4))
        if ln > 0 and events[s]:
            out.append((s, ln, sorted(events[s])))
    return out


def _pick_chord(evs, cap):
    """칸 안에서 가장 오래·많이 울린 화음을 골라 cap 음으로 (맨 아래 + 위에서부터)."""
    t, l, ps = max(evs, key=lambda e: (e[1] * len(e[2]), -e[0]))
    ps = sorted(set(ps))
    if len(ps) <= cap:
        return ps
    return [ps[0], *ps[len(ps) - cap + 1:]]


def _poly(ev, measure, grid_of, cap):
    slots, ends = _slots(ev, measure, grid_of)
    return _lengths({s: _pick_chord(v, cap) for s, v in slots.items()}, ends)


def _line(ev, measure, grid_of):
    """한 줄: 칸마다 첫 음의 맨 윗음, 길이는 원래 길이(다음 음까지)."""
    slots, ends = _slots(ev, measure, grid_of)
    keep = {s: [max(v[0][2])] for s, v in slots.items()}
    longest = {s: max(l for _, l, _ in v) for s, v in slots.items()}
    return _lengths(keep, ends, longest)


def _bass(ev, measure, grid_of):
    slots, ends = _slots(ev, measure, grid_of)
    return _lengths({s: [min(v[0][2])] for s, v in slots.items()}, ends)


def _drums(ev, measure, grid, keep=None):
    slots, ends = _slots(ev, measure, lambda bar: grid)
    hits = {s: sorted({p for _, _, ps in v for p in ps if keep is None or p in keep}) for s, v in slots.items()}
    out = []
    for s in sorted(hits):
        if hits[s]:
            out.append((s, min(grid, ends[s] - s), hits[s]))
    return out


def _half(bar_len: int) -> int:
    """입문 반주의 칸: 4/4·2/4 는 반 마디, 3/4 는 한 마디, 6/8(2880)은 큰 박 하나(1440)."""
    beats = bar_len // TPB
    if bar_len % TPB:
        return bar_len
    if beats == 3:
        return bar_len
    return bar_len // 2 if beats % 2 == 0 else bar_len


def _compound_half(measure):
    return getattr(measure, "compound", False)


def thin(parts: dict[str, list], measure, level: str | None = None) -> dict[str, list]:
    """역할 → 음 목록을 난이도에 맞게 덜어 낸다. faithful·easy 는 그대로."""
    level = level or ACTIVE
    if level not in ("medium", "beginner"):
        return parts
    import rhythm as R
    compound = _compound_half(measure)
    eighth = lambda bar: TPB // 2
    quarter = lambda bar: TPB
    half = (lambda bar: bar // 2) if compound else _half
    out = {}
    for role, ev in parts.items():
        if not ev:
            out[role] = ev
            continue
        k = _kind(role)
        if level == "medium":
            if k == "line":
                out[role] = ev
            elif k == "bass":          # 피아노 왼손을 맡은 베이스(자유 편성 피아노)는 화음을 남긴다
                out[role] = _poly(ev, measure, eighth, 3) if any(len(ps) > 1 for _, _, ps in ev) else _bass(ev, measure, eighth)
            elif k == "drums":
                out[role] = _drums(ev, measure, TPB // 2)
            elif k == "piano":
                rh, lh = R.split_hands(ev, TPB)
                out[role] = sorted(_poly(rh, measure, eighth, 3) + _poly(lh, measure, eighth, 3), key=lambda e: (e[0], e[2][0]))
            else:
                out[role] = _poly(ev, measure, eighth, 4)
        else:
            if k == "line":
                out[role] = _line(ev, measure, eighth)
            elif k == "bass":
                out[role] = _bass(ev, measure, half)
            elif k == "drums":
                out[role] = _drums(ev, measure, TPB, DRUM_KEEP)
            elif k == "piano":
                rh, lh = R.split_hands(ev, TPB)
                out[role] = sorted(_line(rh, measure, eighth) + _bass(lh, measure, half), key=lambda e: (e[0], e[2][0]))
            else:
                out[role] = _poly(ev, measure, half, 3)
    return out


def count(parts: dict[str, list]) -> int:
    return sum(len(ps) for ev in parts.values() for _, _, ps in ev)
