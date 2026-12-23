"""반주법 (3-5): 같은 코드 진행을 곡에 어울리는 방식으로 친다.

반주법(style)
  strum      스트로크 — 박마다 코드를 한꺼번에 (기타·우쿨렐레: 다운·업 패턴, 피아노: 박마다 화음)
  arpeggio   아르페지오 — 코드 음을 하나씩 (베이스 → 위로 → 아래로, 8분음표. 쉬운 버전이고 빠른 곡이면 4분음표)
  block      길게 누르는 코드 — 코드가 바뀔 때(또는 마디마다) 한 번 누르고 길게
  boomchick  쿵짝 — 센박은 근음 하나, 여린박은 위쪽 화음 (3/4 이면 쿵짝짝 왈츠)
  auto       곡에 맞춰 고름 (choose): 원곡 기타를 뜯었는지(한 번에 1~2음) 긁었는지(3음 이상), 박자, 빠르기를 본다

음 높이는 모두 실음(sounding pitch). 악기마다 코드 모양(voicing)만 다르고 리듬 틀은 같다.
마디·구간마다 반주법을 바꿀 수 있다 (edits.py set_style: "후렴만 스트로크").
"""
from __future__ import annotations

import analysis as A
import chords as ch
import rhythm as R

TPB = R.TPB
STYLES = ("auto", "strum", "arpeggio", "block", "boomchick")
STYLE_KO = {"auto": "곡에 맞춰 자동", "strum": "스트로크", "arpeggio": "아르페지오", "block": "길게 누르는 코드",
            "boomchick": "쿵짝"}


# ---------- 곡에 맞는 반주법 고르기 ---------------------------------------------------------------------------------
def features(an: dict) -> dict:
    """원곡 반주의 특징: 빠르기, 박자, 기타를 한 번에 몇 음씩 쳤는지, 박마다 몇 번 쳤는지."""
    grid = an["grid"]
    bpb = int(grid["num_beats"])
    bpm = float(grid.get("tempo") or 100)
    f = {"bpm": bpm, "beats_per_bar": bpb, "compound": bool(grid.get("compound")), "picked": None, "onsets_per_beat": None}
    try:
        gtr = A.events(an, "guitar", "faithful") if R.parts_present(an).get("guitar") else []
    except (KeyError, TypeError):
        gtr = []
    if len(gtr) >= 16:
        span = (max(t + l for t, l, _ in gtr) - min(t for t, _, _ in gtr)) / TPB or 1
        f["picked"] = round(sum(len(ps) <= 2 for _, _, ps in gtr) / len(gtr), 2)   # 한 번에 1~2음 = 뜯는 주법
        f["onsets_per_beat"] = round(len(gtr) / span, 2)
    return f


def choose(an: dict, family: str) -> str:
    """곡에 어울리는 반주법. family: guitar | ukulele | piano | gayageum | mono."""
    f = features(an)
    bpm, bpb = f["bpm"], f["beats_per_bar"]
    if family == "mono":                       # 한 음 악기: 느리면 코드 음을 하나씩, 아니면 길게
        return "arpeggio" if bpm < 100 else "block"
    if family == "gayageum":                   # 뜯는 악기: 줄을 하나씩, 빠른 곡은 낮은 줄 + 위 화음
        return "boomchick" if bpm >= (110 if bpb == 3 else 120) else "arpeggio"
    if f["picked"] is not None:                # 원곡 기타가 있으면 그 주법을 따른다
        if f["picked"] >= 0.6 and f["onsets_per_beat"] >= 1.2:
            return "arpeggio"
        if f["picked"] <= 0.4:
            return "boomchick" if family == "piano" and bpm >= 100 else "strum" if family != "piano" else "arpeggio"
    if f["compound"]:                          # 슬로우락(6/8): 8분 여섯 개를 흘려 친다
        return "arpeggio"
    if bpb == 3:
        return "boomchick" if bpm >= 110 else "arpeggio"
    if bpm < 85:                               # 발라드
        return "arpeggio"
    return "boomchick" if family == "piano" else "strum"


# ---------- 악기별 코드 모양 --------------------------------------------------------------------------------------
def _fold(p: int, lo: int, hi: int) -> int:
    while p > hi and p - 12 >= lo:
        p -= 12
    while p < lo and p + 12 <= hi:
        p += 12
    return p


def voicing(seg: ch.Segment, family: str, level: str, lo: int = 40, hi: int = 83) -> list[int]:
    """낮은 음부터. 첫 음이 베이스(근음)."""
    r = seg.root
    third = 3 if seg.quality == "min" else 4
    if family == "guitar":
        return R.guitar_voicing(r, seg.quality, 4 if level == "easy" else 5)
    if family == "ukulele":
        import fretted
        return fretted.shape_pitches(r, seg.quality) or sorted(_fold(r + 60 + s, 60, 76) for s in (0, third, 7))
    if family in ("piano", "gayageum"):        # 펼친 화음: 근음 - 5도 - 옥타브 - 10도
        b = _fold(r + 36, 41, 52)
        return [b, b + 7, b + 12, b + 12 + third]
    # 한 음 악기: 음역 가운데쯤의 근음·3음·5음·옥타브
    mid_lo = lo + (hi - lo) // 4
    b = _fold(r + 48, mid_lo, mid_lo + 11)
    return [b, b + third, b + 7, b + 12]


# ---------- 리듬 틀 ---------------------------------------------------------------------------------------------------
ARP_ORDER = {4: [0, 1, 2, 3, 2, 1, 2, 1], 3: [0, 1, 2, 3, 2, 1], 2: [0, 1, 2, 3]}   # p i m a m i m i


def _chunks(segs, bpb: int):
    """코드 구간을 마디 경계에서 자른 조각 (tick, length, seg)."""
    bar = bpb * TPB
    for s in segs:
        if s.root < 0:
            continue
        t = s.tick
        while t < s.tick + s.length:
            end = min(s.tick + s.length, (t // bar + 1) * bar)
            yield t, end - t, s
            t = end


def _arpeggio(t0: int, length: int, v: list[int], bpb: int, unit: int, mono: bool) -> list:
    order = ARP_ORDER.get(bpb, [0, 1, 2, 3])
    out, i, t = [], 0, t0
    while t < t0 + length:
        step = min(unit, t0 + length - t)
        k = order[i % len(order)] if not mono else [0, 1, 2, 3, 2, 1][i % 6]
        out.append((t, step, [v[min(k, len(v) - 1)]]))
        i += 1
        t += step
    return out


def _strum(t0: int, length: int, v: list[int], bpb: int, density: float, family: str, compound: bool = False) -> list:
    bar = bpb * TPB
    pat = sorted({int(b * TPB) for b in R._pattern(bpb, density, compound)})
    ticks = sorted({t0} | {(t0 // bar) * bar + p for p in pat if t0 <= (t0 // bar) * bar + p < t0 + length})
    chord = v if family != "piano" else v[1:]      # 피아노는 근음 없이 위 화음 (근음은 베이스·왼손)
    out = []
    for i, t in enumerate(ticks):
        end = ticks[i + 1] if i + 1 < len(ticks) else t0 + length
        out.append((t, end - t, list(chord)))
    return out


def _boomchick(t0: int, length: int, v: list[int], bpb: int, compound: bool = False) -> list:
    bar = bpb * TPB
    step = TPB * 3 // 2 if compound else TPB          # 6/8 은 큰 박마다 쿵 / 짝
    out, t, n = [], t0, 0
    while t < t0 + length:
        beat = (t % bar) // step
        end = min(t0 + length, (t // step + 1) * step)
        strong = beat == 0 or (bpb == 4 and beat == 2)
        if strong:     # 쿵: 근음, 같은 코드 안 두 번째 쿵은 5도
            out.append((t, end - t, [v[0] if n % 2 == 0 else v[0] + 7]))
            n += 1
        else:          # 짝: 위 화음
            out.append((t, end - t, sorted(set(v[1:]))))
        t = end
    return out


def write(segs, an: dict, family: str, level: str, style: str = "auto", style_at=None, density: float | None = None,
          lo: int = 40, hi: int = 83, at: tuple[int, int] | None = None) -> list:
    """코드 진행 → 반주 이벤트 (tick, length, [pitches]). style_at(tick) 가 있으면 구간마다 그 반주법(없으면 style)."""
    bpb = int(an["grid"]["num_beats"])
    bpm = float(an["grid"].get("tempo") or 100)
    auto = choose(an, family) if style == "auto" else style
    if density is None:
        density = 2.0 if level == "easy" else (4.0 if bpm < 140 else 2.0)
    compound = bool(an["grid"].get("compound"))
    unit = TPB // 2 if (level != "easy" or bpm < 100 or compound) else TPB
    out = []
    if R.bars(an).runs and at is None:             # 곡 중간 박자표 바뀜: 구간마다 그 박자·마디선으로
        return R.per_meter(an, segs, lambda s, k, a: write(s, an, family, level, style, style_at, density, lo, hi, (k, a)))
    bpb, shift = at or (bpb, 0)
    for t, length, seg in _chunks(segs, bpb):
        st = (style_at(t + shift) if style_at else None) or auto
        if st == "auto":
            st = choose(an, family)
        v = voicing(seg, family, level, lo, hi)
        if family == "mono":
            st = st if st == "arpeggio" else "block"
        if st == "arpeggio":
            out += _arpeggio(t, length, v, bpb, unit, family == "mono")
        elif st == "strum":
            out += _strum(t, length, v, bpb, density, family, compound)
        elif st == "boomchick":
            out += _boomchick(t, length, v, bpb, compound)
        else:  # block
            out.append((t, length, [v[len(v) // 2]] if family == "mono" else list(v)))
    return out


def style_lookup(edits: list[dict] | None, part_keys: tuple[str, ...], measure: int, off: int):
    """set_style 편집 → style_at(tick) (tick 은 편곡 전 좌표, 마디 번호는 악보에 보이는 번호). 없으면 None."""
    rules = [e for e in edits or [] if e["op"] == "set_style" and e["part"] in part_keys]
    if not rules:
        return None

    def at(t: int) -> str | None:
        import rhythm as R
        bar = R.bar_number(measure, t + off)
        hit = None
        for e in rules:                    # 뒤에 한 편집이 앞의 것을 덮는다
            if e.get("bar", 1) <= bar <= e.get("bar_end", 10_000):
                hit = e["style"]
        return hit
    return at
