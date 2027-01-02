"""박자 정리 (3-1): 채보된 음표를 사람이 쓴 악보처럼 다시 적는다.

채보기는 연주의 흔들림(박보다 조금 앞·뒤), 짧은 끊김, 잘게 쪼개진 같은 음을 전부 16분음표로 옮겨 적는다.
그 결과 쉼표와 붙임줄이 흩어지고 박자가 실제보다 훨씬 어려워 보인다. 여기서는

  fix_tempo      템포를 절반·두 배로 잘못 잡았는지(16분음표가 8분음표만큼 많음) 보고 격자를 바로잡는다
  clean_line     단선율(보컬·베이스): 틈 메우기, 같은 음 합치기, 난이도별 격자로 양자화, 긴 음은 더 굵은 격자로
  clean_strums   기타 스트럼: 같은 박의 스트럼 합치기, 격자 양자화, 다음 스트럼까지 울림
  clean_drums    드럼: 격자 양자화
  strum_pattern  쉬운 버전 반주: 채보한 스트럼 대신 코드 진행 + 곡의 스트럼 밀도로 단순한 패턴을 새로 쓴다
  top_line       보컬이 없는 곡: 기타 윗성부를 멜로디로

총보·중주·자유 편성이 모두 melody_line / guitar_events / bass_line / drum_events 로 재료를 받는다.
"""
from __future__ import annotations

TPB = 960            # ticks per beat (score.TPB)
GRID = 240           # 16th
UNIT = {"easy": 480, "faithful": 240}          # 양자화 격자: 쉬운 버전 8분, 원곡 충실 16분
LONG = {"easy": 2 * 480, "faithful": 3 * 240}  # 이 길이부터는 한 단계 굵은 격자(4분 / 8분)에 맞춘다

import numpy as np

from subdivide import settle, split_cells

Event = tuple[int, int, list[int]]


# ---------- 템포 절반·두 배 --------------------------------------------------------------------------------
BACKBEAT_KEEP = 1.2    # 스네어가 2·4박에서, 킥이 1·3박에서 이만큼 배 세면 지금 박이 곡의 박이다 → 두 배로 나누지 않는다


def has_backbeat(g: dict, a: int = 0, b: int | None = None) -> bool:
    """마디 [a, b) 에서 드럼이 지금 박으로 쿵-짝을 치는가 (grid "backbeat" = steady.backbeat).
    스네어·킥 배수: '그 겨울의 찻집' 1.22·2.88, '꿈꾸던 어른' 1.70·1.27, 두 배가 맞는 'Canon Rock' 0.92·1.00."""
    bars = np.asarray(g.get("backbeat") or [], float)[a:b]
    if not len(bars):
        return False
    snare, snare_off, kick, kick_off = bars.sum(axis=0)
    if kick <= 0 or snare < snare_off or kick < kick_off:
        return False
    # 한쪽이 또렷하면 다른 쪽은 조금 흐려도 된다: 하이햇이 스네어 대역을 덮는 곡('꿈꾸던 어른' 6카포 반주 1.09·1.79)
    return bool(snare * kick >= BACKBEAT_KEEP ** 2 * snare_off * kick_off)


SUNG_HALF = 1.6   # 노래 음 시작이 박의 반(8분) 자리에 16분 자리보다 이만큼 배 많아야 박 추적이 절반으로 잡은 것


def sung_slow(an: dict) -> bool:
    """노래하는 곡을 박 추적이 잡은 느린 박 그대로 적을지. 노래(발라드·트로트)는 16분음표가 많아도 사람이 느끼는 박으로
    적는다 — '살아있다는 느낌' 67(송스크립션 65), '미운사랑' 70(사람 악보 76), '꿈꾸던 어른' 72 를 두 배로 적었었다.
    이런 곡의 노래 음은 박 안 네 자리에 고르게 들어간다(박의 반 자리 / 16분 자리 0.8~1.1). 박 추적이 정말 절반으로
    잡았다면 반 자리가 실제 박이라 16분 자리보다 뚜렷이 많다."""
    if "vocals" not in (an.get("sources") or []) or an.get("lead") == "melody":
        return False
    ons = [t for t, _, _ in an.get("melody", [])]
    if len(ons) < 40:
        return False
    slot = np.bincount([(t % 960) // 240 for t in ons], minlength=4)
    return bool(slot[2] < SUNG_HALF * (slot[1] + slot[3]) / 2)


SLOW_BPM = 80        # 이 아래로 추적된 곡만 화음 간격으로 느린 곡인지 본다
SLOW_CHANGES = 8     # 화음 바뀜이 이만큼은 있어야


def slow_harmony(an: dict, a: int = 0, b: int | None = None, least: int = SLOW_CHANGES) -> bool:
    """추적한 느린 박에서 화음이 이미 한 마디에 한 번 바뀌는가. 그러면 16분음표가 많은 느린 곡이다: 두 배로 적으면 화음 하나가
    두 마디를 차지한다. '아드린느를 위한 발라드' 기타 68(악보 68) 4.0박. 두 배가 맞는 곡은 반 마디마다 바뀐다:
    'Canon Rock' 95 → 190 2.0박, '썸머' 77 → 154 2.0박. a, b: 이 마디들만 (곡 중간만 두 배로 적을지, fast_sections)."""
    if float(an["grid"]["tempo"]) > SLOW_BPM:
        return False
    at: list[tuple[int, tuple]] = []
    for c in an.get("chords") or []:
        if c[2] >= 0 and (not at or at[-1][1] != (c[2], c[3])):
            at.append((int(c[0]), (c[2], c[3])))
    bar = int(an["grid"]["num_beats"]) * TPB
    ts = [t / bar for t, _ in at if t >= a * bar and (b is None or t <= b * bar)]
    if len(ts) <= least:
        return False
    gaps = np.diff(ts)
    return bool(np.median(gaps) >= 0.95 and gaps.mean() >= 0.85)


def tempo_scale(an: dict) -> float:
    """2.0 = 두 배로(느리게 잡혀 16분음표투성이), 0.5 = 절반으로, 1.0 = 그대로."""
    tempo = an["grid"]["tempo"]
    if an["grid"].get("compound"):               # 6/8 로 바로잡은 곡: 8분이 큰 박의 1/3 이라 아래 잣대가 안 맞는다
        return 1.0
    # 반주 음원(MR)의 멜로디 악기 줄(lead "melody")은 오블리가토의 16분 장식까지 섞여 있어 템포 판단에 쓰지 않는다
    # ('그 겨울의 찻집' MR: 악보 멜로디는 16분 자리 9%인데 그 줄은 42% → 72를 144로 잘못 두 배)
    mel = [] if an.get("lead") == "melody" else an["melody"]
    onsets = [t for t, _, _ in mel] + [t for t, _, _ in an["guitar"]["easy"]]
    if not an["guitar"]["easy"]:                 # 기타 없는 곡: 피아노가 리듬을 보여 준다
        onsets += [t for t, _, _ in an.get("piano", [])]
    if len(onsets) < 40:
        return 1.0
    backbeat = has_backbeat(an["grid"]) or sung_slow(an) or slow_harmony(an)
    off16 = sum(1 for t in onsets if t % 480) / len(onsets)      # 16분 위치(1·3)에서 시작하는 비율
    off8 = sum(1 for t in onsets if t % 960) / len(onsets)       # 박 밖에서 시작하는 비율
    # 쿵-짝이 지금 박이면 16분음표가 많아도 느린 곡 그대로 ('꿈꾸던 어른' 72)
    if not backbeat and tempo <= 95 and off16 >= 0.35:
        return 2.0
    if not backbeat and tempo <= 80 and off16 >= 0.30:    # 아주 느리게 잡힌 곡은 조금 덜 16분이어도 절반 템포
        return 2.0                               # ('썸머' 피아노: 77로 잡힘·16분 자리 31%, 영상 악보는 4마디에 16박 → 실제 약 155)
    if tempo >= 160 and off16 < 0.04 and off8 < 0.12:
        return 0.5
    return 1.0


def fix_tempo(an: dict) -> float:
    """analysis.json 을 제자리에서 고친다. 한 번만 적용된다(an["tempo_fix"])."""
    if "tempo_fix" in an:
        return float(an["tempo_fix"])
    s = tempo_scale(an)
    an["tempo_fix"] = s
    if s == 1.0:
        return s

    def ev(lst):
        # 두 배로 늘리면 32분·셋잇단(subdivide) 자리도 두 배로 정확히 옮겨진다
        return [[int(t * s) if s == 2.0 else _snap(int(t * s)), max(GRID, _snap(int(l * s))), ps] for t, l, ps in lst]

    an["melody"] = ev(an["melody"])
    an["bass"] = ev(an["bass"])
    an["drums"] = ev(an["drums"])
    if "piano" in an:
        an["piano"] = ev(an["piano"])
    if an.get("rolled"):
        an["rolled"] = [_snap(int(t * s)) for t in an["rolled"]]
    if an.get("piano_left"):
        an["piano_left"] = [[_snap(int(t * s)), p] for t, p in an["piano_left"]]
    if an.get("lyrics"):
        an["lyrics"] = [[int(t * s), text] for t, text in an["lyrics"]]
    if an.get("feel"):                       # 박이 절반이 되면 8분 노래가 16분 노래가 된다 (두 배면 거꾸로)
        an["feel"]["unit"] = 240 if an["feel"]["unit"] * s <= 240 else 480
    an["guitar"] = {lvl: ev(lst) for lvl, lst in an["guitar"].items()}
    segs = []
    for c in an["chords"]:
        segs.append([_snap(int(c[0] * s)), max(GRID, _snap(int(c[1] * s)))] + list(c[2:]))
    an["chords"] = segs
    g = an["grid"]
    g.pop("backbeat", None)      # 마디 번호가 바뀐다
    beats = list(g["beats"])
    if s == 2.0:
        mids = [(a + b) / 2 for a, b in zip(beats, beats[1:])]
        new = [x for pair in zip(beats, mids) for x in pair] + [beats[-1]]
        if len(beats) >= 2:
            new.append(beats[-1] + (beats[-1] - beats[-2]) / 2)
        g["beats"], g["origin"] = new, g["origin"] * 2
    else:
        keep = g["origin"] % 2
        g["beats"], g["origin"] = beats[keep::2], g["origin"] // 2
    g["tempo"] = int(round(g["tempo"] * s))
    if g.get("tempos"):
        g["tempos"] = [[int(t * s), int(round(b * s))] for t, b in g["tempos"]]
    g["tab_shift"] = int(g.get("tab_shift", 0) * s)
    if g.get("meters"):          # 박자표 바뀜: 두 배면 한 마디가 두 마디로(4/4 한 마디 = 새 4박 두 마디와 같은 규칙)
        g["meters"] = [[b * 2, k, n * 2] for b, k, n in g["meters"]] if s == 2.0 else []
    return s


# ---------- 곡 중간 빠르기 바뀜 (구간마다 두 배) ------------------------------------------------------------
SEC_BARS = 8          # 이만큼(마디) 넘게 이어진 구간만
SEC_OFF16 = 0.40      # 구간에서 16분 자리(박의 1·3 칸) 시작 비율이 이만큼 넘고
SEC_REST = 0.30       # 나머지 곡은 이보다 낮아야 (정말 빠르기가 바뀐 것: '보헤미안 랩소디' 록 부분 0.43 대 나머지 0.2)
SEC_MAX_BPM = 95      # 박자 추적이 잡은 그 구간 빠르기가 이 아래일 때만 두 배로


def _onsets_for_tempo(an: dict) -> list[int]:
    mel = [] if an.get("lead") == "melody" else an["melody"]
    ons = [t for t, _, _ in mel] + [t for t, _, _ in an["guitar"]["easy"]]
    if not an["guitar"]["easy"]:
        ons += [t for t, _, _ in an.get("piano", [])]
    return sorted(ons)


def fast_sections(an: dict) -> list[tuple[int, int]]:
    """두 배로 적어야 할 구간 [(시작 마디, 끝 마디)) — 0부터 센 주 박자 마디(박자표 바뀜 구간도 늘 이 마디선으로
    돌아온다). 겹치는 박자표 바뀜은 fix_sections 가 없앤다(반 빠르기로 잡힌 박에서 잘못 본 3/4 이기 쉽다)."""
    g = an["grid"]
    if an.get("origin") == "sheet" or g.get("compound"):
        return []
    if sung_slow(an):                            # 노래가 박 안 네 자리에 고른 발라드: 16분이 많은 후렴도 같은 빠르기다
        return []                                # ('사랑 참' 82 → 후렴만 164, '사랑은' 89 → 178 로 적혀 마디가 두 배로 늘었었다)
    if any((k * n) % g["num_beats"] for _, k, n in g.get("meters") or []) or g.get("barlines"):
        return []                                # 마디선이 주 박자의 배수가 아닌 곡 (barlines.py)
    bar = g["num_beats"] * TPB
    ons = _onsets_for_tempo(an)
    if len(ons) < 80:
        return []
    nb = max(ons) // bar + 1
    n = np.zeros(nb)
    off = np.zeros(nb)
    for t in ons:
        if t >= 0:
            n[t // bar] += 1
            off[t // bar] += bool(t % 480)
    beats = np.asarray(g["beats"], float)
    o, k = int(g["origin"]), int(g["num_beats"])

    def bpm(a: int, b: int) -> float:
        i0, i1 = o + a * k, min(len(beats) - 1, o + b * k)
        return 60.0 / float(np.median(np.diff(beats[i0:i1 + 1]))) if i1 - i0 >= 2 else 999.0
    hot = np.zeros(nb, bool)
    for a in range(0, nb - SEC_BARS + 1):
        w = slice(a, a + SEC_BARS)
        if n[w].sum() >= 3 * SEC_BARS and off[w].sum() / n[w].sum() >= SEC_OFF16:
            hot[w] = True
    out, a = [], 0
    while a < nb:
        if not hot[a]:
            a += 1
            continue
        b = a
        while b < nb and hot[b]:
            b += 1
        while a < b and (n[a] == 0 or off[a] / n[a] < SEC_REST):      # 가장자리는 정말 16분이 많은 마디부터·까지
            a += 1
        while b > a and (n[b - 1] == 0 or off[b - 1] / n[b - 1] < SEC_REST):
            b -= 1
        if b - a >= SEC_BARS and bpm(a, b) <= SEC_MAX_BPM and not has_backbeat(g, a, b):
            if not slow_harmony(an, a, b, SEC_BARS // 2):       # 화음이 한 마디에 한 번: 그냥 16분이 많은 느린 부분
                out.append((a, b))
        a = max(b, a + 1)
    rest = np.ones(nb, bool)
    for a, b in out:
        rest[a:b] = False
    if not out or not rest.any() or off[rest].sum() / max(n[rest].sum(), 1) >= SEC_REST:
        return []
    return out


def fix_sections(an: dict) -> list:
    """fast_sections 구간을 두 배로 적는다(제자리, 한 번만). 박 사이에 박을 넣고 그 구간 음표 자리·길이를 두 배로,
    뒤는 그만큼 민다. 빠르기 표시는 an["grid"]["tempos"] = [[tick, bpm], ...]."""
    if "tempo_sections" in an:
        return an["tempo_sections"]
    secs = fast_sections(an)
    an["tempo_sections"] = [list(x) for x in secs]
    if not secs:
        return []
    g = an["grid"]
    bar = g["num_beats"] * TPB
    spans = [(a * bar, b * bar) for a, b in secs]

    def mt(t: int) -> int:
        shift = 0
        for ta, tb in spans:
            if t >= tb:
                shift += tb - ta
            elif t >= ta:
                return t + shift + (t - ta)
        return t + shift

    def ml(t: int, l: int) -> int:
        return max(GRID, _snap(mt(t + l) - mt(t)))

    def ev(lst):
        return [[mt(int(t)) if t % GRID else _snap(mt(int(t))), ml(int(t), int(l)), ps] for t, l, ps in lst]      # 32분 자리는 그대로
    for k in ("melody", "bass", "drums", "piano"):
        if an.get(k):
            an[k] = ev(an[k])
    an["guitar"] = {lvl: ev(lst) for lvl, lst in an["guitar"].items()}
    if an.get("piano_left"):
        an["piano_left"] = [[_snap(mt(int(t))), p] for t, p in an["piano_left"]]
    if an.get("lyrics"):
        an["lyrics"] = [[mt(int(t)), x] for t, x in an["lyrics"]]
    an["chords"] = [[_snap(mt(int(c[0]))), ml(int(c[0]), int(c[1]))] + list(c[2:]) for c in an["chords"]]
    beats, o = list(g["beats"]), int(g["origin"])
    new = []
    for i, x in enumerate(beats):
        new.append(x)
        t = (i - o) * TPB
        if i + 1 < len(beats) and any(ta <= t < tb for ta, tb in spans):
            new.append((x + beats[i + 1]) / 2)
    g["beats"] = new
    if g.get("meters"):        # 겹친 박자표 바뀜은 없애고, 나머지는 자리만 옮긴다
        g["meters"] = [[mt(b * TPB) // TPB, k, n] for b, k, n in g["meters"]
                       if not any(b * TPB < tb and (b + k * n) * TPB > ta for ta, tb in spans)]
    base = int(g["tempo"])
    tempos, prev = [], None
    for ta, tb in spans:
        if prev is None and ta > 0:
            tempos.append([0, base])
        tempos += [[mt(ta), base * 2], [mt(tb), base]]
        prev = tb
    g["tempos"] = tempos if tempos and tempos[0][0] == 0 else [[0, base]] + tempos
    return an["tempo_sections"]


def tempo_marks(an: dict, bpm: int, off: int = 0) -> list[tuple[float, int]]:
    """악보에 넣을 빠르기 표시 [(4분음표 단위 자리, bpm)]. bpm: 맨 앞 빠르기(사용자가 바꿨으면 그 값) — 비율대로 따라간다."""
    tempos = an["grid"].get("tempos") or [[0, an["grid"]["tempo"]]]
    base = tempos[0][1] or bpm
    marks: list[tuple[float, int]] = []
    for t, b in tempos:              # 앞의 빈 마디를 잘라 낸 곡(off<0)은 그 앞 빠르기가 1마디 첫 자리로
        q = max(0.0, (t + off) / TPB) if marks or t != tempos[0][0] else 0.0     # 첫 빠르기는 늘 1마디 첫 자리 (못갖춘 앞 마디에도)
        if marks and marks[-1][0] >= q:
            marks.pop()
        marks.append((q, int(round(b * bpm / base))))
    return marks


def _snap(t: int, unit: int = GRID) -> int:
    """가장 가까운 격자. 딱 중간이면 뒤쪽(앞당겨 부른 음은 다음 박에 적는다)."""
    return int((t + unit // 2) // unit) * unit


# ---------- 단선율 --------------------------------------------------------------------------------------------
def _fill_gaps(ev: list[Event], max_gap: int) -> list[Event]:
    """다음 음까지의 짧은 틈은 앞 음을 늘려 메운다 (이어 부른 것을 채보기가 끊어 적은 것)."""
    out = []
    for i, (t, length, ps) in enumerate(ev):
        if i + 1 < len(ev):
            gap = ev[i + 1][0] - (t + length)
            if 0 < gap < max_gap:
                length += gap
        out.append((t, length, ps))
    return out


def _quantize_onsets(ev: list[Event], level: str, fine: bool = False, offbeat: bool = False) -> list[Event]:
    """시작점을 격자에 맞춘다. 긴 음은 한 단계 굵은 격자(박 앞뒤로 흔들린 긴 음은 박에 붙인다)."""
    unit, long_len = UNIT[level], LONG[level]
    out = []
    cells = split_cells(ev) if fine else ()
    for t, length, ps in ev:
        u = unit * 2 if length >= long_len and not offbeat and t // 480 not in cells else unit
        q = t if fine and t % GRID else _snap(t, u)                         # 첫 박(틱 0) 앞의 전주는 음수 그대로: 0 으로 밀면 한 화음으로 뭉친다
        out.append((q, length - (q - t), ps))   # 시작이 뒤로 가면 그만큼 짧아지고, 앞으로 가면 길어진다
    return out


def _dedupe(ev: list[Event]) -> list[Event]:
    """같은 시작점에 둘 이상 → 긴 쪽만."""
    by: dict[int, Event] = {}
    for e in ev:
        cur = by.get(e[0])
        if cur is None or e[1] > cur[1]:
            by[e[0]] = e
    return [by[t] for t in sorted(by)]


def _fit_lengths(ev: list[Event], level: str, max_gap: int, fine: bool = False) -> list[Event]:
    """끝점을 격자에 맞추고 다음 음까지의 짧은 틈(max_gap 미만)은 앞 음을 늘려 메운다. 겹침 금지."""
    unit = UNIT[level]
    out = []
    for i, (t, length, ps) in enumerate(ev):
        end = _snap(t + length, unit)
        if i + 1 < len(ev):
            nxt = ev[i + 1][0]
            if nxt - end < max_gap:
                end = nxt
            end = min(end, nxt)
        if fine and (t % GRID or (i + 1 < len(ev) and ev[i + 1][0] - t < unit)):      # 32분·셋잇단: 다음 음이나 8분 칸 끝까지
            end = min([(t // 480 + 1) * 480] + [e[0] for e in ev[i + 1:i + 2]])
        elif end - t < unit:
            end = t + unit
            if i + 1 < len(ev) and end > ev[i + 1][0]:
                continue                       # 격자 한 칸도 안 되는 음: 버린다
        out.append((t, end - t, ps))
    return out


def _merge_fragments(ev: list[Event]) -> list[Event]:
    """같은 음이 16분음표 하나로 쪼개져 다시 시작하면(채보기가 재발음으로 본 흔들림) 하나로 합친다."""
    out: list[Event] = []
    for t, length, ps in ev:
        if out:
            pt, pl, pps = out[-1]
            gap = t - (pt + pl)
            if pps == ps and 0 <= gap <= GRID and (pl <= GRID or length <= GRID):
                out[-1] = (pt, t + length - pt, pps)
                continue
        out.append((t, length, ps))
    return out


def clean_line(ev: list[Event], level: str, max_gap: int = TPB, merge: bool = True, fine: bool = False,
               offbeat: bool = False) -> list[Event]:
    """단선율(보컬 멜로디·베이스) 박자 정리. merge=False: 이어진 같은 음을 합치지 않는다 (합주곡: 정말로 되풀이해 켜는 음).
    offbeat: 16분 엇박으로 부르는 노래(melody.sung_feel) — 긴 음도 들린 16분 자리에 둔다."""
    ev = sorted((int(t), int(l), list(ps)) for t, l, ps in ev if l > 0)
    ev = [(t, min(l, ev[i + 1][0] - t) if i + 1 < len(ev) else l, ps) for i, (t, l, ps) in enumerate(ev)]
    ev = [e for e in ev if e[1] > 0]
    ev = _merge_fragments(ev) if merge else ev
    ev = _fill_gaps(ev, max_gap)
    ev = _dedupe(_quantize_onsets(ev, level, fine, offbeat))
    ev = _fit_lengths(ev, level, max_gap, fine)
    return _merge_same(ev) if merge else ev


def _merge_same(ev: list[Event]) -> list[Event]:
    """양자화 뒤 같은 음이 틈 없이 이어지고 앞 음이 한 박 미만이면 하나로 (잘게 쪼개진 긴 음)."""
    out: list[Event] = []
    for t, length, ps in ev:
        if out:
            pt, pl, pps = out[-1]
            if pps == ps and pt + pl == t and pl < TPB and length < TPB:
                out[-1] = (pt, pl + length, pps)
                continue
        out.append((t, length, ps))
    return out


# ---------- 기타 스트럼 ------------------------------------------------------------------------------------
def clean_strums(ev: list[Event], level: str, coarse_long: bool = True, end_unit: int | None = None,
                 fine: bool = False) -> list[Event]:
    """기타(다성) 박자 정리: 같은 격자 칸의 스트럼은 하나로 합치고, 다음 스트럼까지 울린다(한 마디 이내).
    coarse_long=False: 길게 울린 음도 한 단계 굵은 격자로 옮기지 않는다 (피아노 — 페달로 길게 잡힌 16분음표가
    8분 자리로 옮겨져 옆 음과 화음으로 뭉쳤다, '비밀' 23~30마디).
    fine: 16분보다 잘게 적은 자리(subdivide)를 그대로 둔다."""
    unit = UNIT[level]
    by: dict[int, tuple[int, set[int]]] = {}
    cells = split_cells(ev) if fine else ()
    for t, length, ps in ev:
        if length <= 0 or not ps:
            continue
        u = unit * 2 if coarse_long and length >= LONG[level] and int(t) // 480 not in cells else unit
        q = int(t) if fine and t % GRID else _snap(int(t), u)      # 전주는 음수 자리일 수 있다 (bar_offset 이 1마디부터로 옮긴다)
        cur = by.get(q)
        by[q] = (max(int(length), cur[0]) if cur else int(length), (cur[1] if cur else set()) | set(ps))
    out: list[Event] = []
    ticks = sorted(by)
    for i, t in enumerate(ticks):
        length, ps = by[t]
        end = _snap(t + length, max(unit, end_unit or 0))
        if i + 1 < len(ticks):
            nxt = ticks[i + 1]
            if nxt - end < TPB:
                end = nxt
            end = min(end, nxt)
        end = max(end, t + unit)
        if fine and (t % GRID or (i + 1 < len(ticks) and ticks[i + 1] - t < unit)):      # 32분·셋잇단: 다음 음이나 8분 칸 끝까지
            end = min([(t // 480 + 1) * 480] + ticks[i + 1:i + 2])
        out.append((t, end - t, sorted(ps)))
    return out


def clean_drums(ev: list[Event], level: str) -> list[Event]:
    unit = UNIT[level]
    by: dict[int, set[int]] = {}
    for t, _, ps in ev:
        by.setdefault(_snap(int(t), unit), set()).update(ps)
    ticks = sorted(by)                # 길이는 다음 타까지, 박은 넘지 않게 — 타악기는 울림이 없어 쉼표로 쪼개면 읽기만 어렵다
    return [(t, max(unit, min(b, (t // TPB + 1) * TPB) - t), sorted(by[t])) for t, b in zip(ticks, ticks[1:] + [10 ** 12])]


def top_line(gtr: list[Event], level: str) -> list[Event]:
    """보컬이 없는 곡: 기타의 맨 위 음을 멜로디로."""
    fine = level == "faithful"
    return clean_line([(t, l, [max(ps)]) for t, l, ps in (settle(gtr) if fine else gtr) if ps], level, fine=fine)


# ---------- 쉬운 버전 반주: 코드 진행으로 다시 쓰기 ----------------------------------------------------------------
# 열린 코드 운지의 실음 (낮은 줄부터). 없는 코드는 E형·A형 바레로 만든다.
OPEN_SHAPES = {
    (0, "maj"): [48, 52, 55, 60, 64],          # C   x32010
    (2, "maj"): [50, 57, 62, 66],              # D   xx0232
    (4, "maj"): [40, 47, 52, 56, 59, 64],      # E   022100
    (7, "maj"): [43, 47, 50, 55, 59, 67],      # G   320003
    (9, "maj"): [45, 52, 57, 61, 64],          # A   x02220
    (9, "min"): [45, 52, 57, 60, 64],          # Am  x02210
    (4, "min"): [40, 47, 52, 55, 59, 64],      # Em  022000
    (2, "min"): [50, 57, 62, 65],              # Dm  xx0231
}
E_SHAPE = {"maj": [40, 47, 52, 56, 59, 64], "min": [40, 47, 52, 55, 59, 64]}   # 바레, 근음 6번 줄
A_SHAPE = {"maj": [45, 52, 57, 61, 64], "min": [45, 52, 57, 60, 64]}           # 바레, 근음 5번 줄


def guitar_voicing(root: int, quality: str, max_notes: int = 4) -> list[int]:
    """기타 코드 한 벌(실음). 쉬운 버전: 근음 + 위쪽 음 3개까지."""
    q = "min" if quality == "min" else "maj"
    v = OPEN_SHAPES.get((root, q))
    if v is None:
        fe, fa = (root - 4) % 12, (root - 9) % 12
        v = [p + fe for p in E_SHAPE[q]] if fe <= fa else [p + fa for p in A_SHAPE[q]]
    v = sorted(v)
    if len(v) > max_notes:
        v = [v[0]] + v[-(max_notes - 1):]
    return v


def _pattern(beats_per_bar: int, density: float, compound: bool = False) -> list[float]:
    """마디 안 스트럼 위치(박 단위). density = 채보된 스트럼 수/마디. compound: 6/8 (큰 박 = 1.5박)."""
    if compound:
        return [0] if density <= 1 else [0, 1.5] if density <= 3 else [0, 1, 1.5, 2.5] if density <= 5 else [0, 0.5, 1, 1.5, 2, 2.5]
    if beats_per_bar == 4:
        if density <= 1.5:
            return [0]
        if density <= 3:
            return [0, 2]
        if density <= 5:
            return [0, 1, 2, 3]
        return [0, 1, 1.5, 2.5, 3, 3.5]                  # D DU UDU
    if beats_per_bar == 3:
        if density <= 1.5:
            return [0]
        if density <= 4:
            return [0, 1, 2]
        return [0, 1, 1.5, 2, 2.5]
    if beats_per_bar == 2:
        return [0] if density <= 1.5 else ([0, 1] if density <= 3 else [0, 0.5, 1, 1.5])
    return list(range(beats_per_bar))


def strum_density(gtr: list[Event], beats_per_bar: int) -> float:
    bar = beats_per_bar * TPB
    counts: dict[int, int] = {}
    for t, _, _ in gtr:
        counts[t // bar] = counts.get(t // bar, 0) + 1
    if not counts:
        return 0.0
    vals = sorted(counts.values())
    return float(vals[len(vals) // 2])


def strum_pattern(segs, beats_per_bar: int, density: float, max_notes: int = 4, compound: bool = False) -> list[Event]:
    """코드 진행 위에 단순한 스트럼 패턴. 코드가 바뀌는 자리에는 꼭 스트럼이 온다. N.C. 구간은 쉼."""
    import chords as ch
    if not segs:
        return []
    bar = beats_per_bar * TPB
    pat = [int(b * TPB) for b in _pattern(beats_per_bar, density, compound)]
    first = min(s.tick for s in segs)
    last = max(s.tick + s.length for s in segs)
    ticks: set[int] = set()
    for b in range(first // bar, (last - 1) // bar + 1):
        for off in pat:
            ticks.add(b * bar + off)
    for s in segs:
        if s.root >= 0:
            ticks.add(_snap(s.tick, UNIT["easy"]))
    out: list[Event] = []
    order = sorted(t for t in ticks if first <= t < last)
    for i, t in enumerate(order):
        seg = ch.at(segs, t)
        if seg is None or seg.root < 0:
            continue
        nxt = order[i + 1] if i + 1 < len(order) else last
        end = min(nxt, (t // bar + 1) * bar, seg.tick + seg.length)
        if end <= t:
            continue
        out.append((t, end - t, guitar_voicing(seg.root, seg.quality, max_notes)))
    return out


def root_bass(segs, beats_per_bar: int, lo: int = 28, hi: int = 52) -> list[Event]:
    """쉬운 버전 베이스: 센박마다 코드 근음."""
    out: list[Event] = []
    step = (2 if beats_per_bar == 4 else beats_per_bar) * TPB
    for s in segs:
        if s.root < 0:
            continue
        t = s.tick
        while t < s.tick + s.length:
            nxt = min((t // step + 1) * step, s.tick + s.length)
            p = s.root + 36
            while p < lo:
                p += 12
            while p > hi:
                p -= 12
            out.append((t, nxt - t, [p]))
            t = nxt
    return out


# ---------- 편곡기가 쓰는 입구 --------------------------------------------------------------------------------
def bar_offset(an: dict) -> int:
    """마디 1 이 틱 0 에 오도록 모든 편곡에 똑같이 더하는 값 (온마디 단위). 채보 결과와 코드만 보고 정하므로
    편성이 달라도 마디 번호가 같다 — 대화로 "12마디"를 고칠 때 그 번호가 모든 악보에서 같은 자리다."""
    import analysis as A
    if "bar_offset" in an:                       # 마디를 다시 듣고 고친 곡(relisten.apply): 첫 음이 바뀌어도 마디 번호는 그대로
        return int(an["bar_offset"])
    if an.get("origin") == "sheet":              # 악보에서 옮긴 곡: 적힌 마디 번호 그대로 (앞의 빈 마디도 1마디부터)
        return 0
    measure = an["grid"]["num_beats"] * TPB
    firsts = [t for t, _, _ in an["melody"] + an["guitar"]["easy"] + an["guitar"]["faithful"] + an["bass"] + an["drums"]
              + an.get("piano", [])]
    firsts += [s.tick for s in A.chord_data(an)[0] if s.root >= 0]
    if not firsts:
        return 0
    return -(min(firsts) // measure) * measure


# ---------- 곡 중간 박자표 바뀜 (4/4 속 3/4 몇 마디) ---------------------------------------------------------
METER_GAIN = 6.0     # 바뀐 박자로 읽은 점수가 이만큼(자연로그) 높아야 인정 ('비밀' 39~42마디 10.5, 시험곡 오탐 최고 -3.4)
METER_EPS = 0.02
METER_AFTER = 2       # 바뀐 구간 뒤에 원래 박자 마디가 이만큼은 있어야 '돌아왔다'고 본다


def _bar_fit(a, i: int, k: int) -> float:
    """박 i 에서 시작하는 k박 마디가 '마디 첫 박' 확률 a 에 맞는 정도: 첫 박 log(a), 여린박 log(1-a),
    4박자 3박(반마디)은 중립 (피아노 곡은 반마디에도 첫 박처럼 힘이 들어간다)."""
    import math
    s = math.log(a[i])
    for j in range(1, k):
        if i + j < len(a) and not (k == 4 and j == 2):
            s += math.log(1 - a[i + j])
    return s


def detect_meters(act, main: int, origin: int) -> list[list[int]]:
    """Beat This! 의 박마다 '마디 첫 박' 확률(act, beats 와 같은 순서) → [[시작 박(틱 0 = 0), 박 수, 마디 수], ...].
    main-1 박 마디가 이어진 뒤 원래 마디선 자리로 돌아오는 구간만 찾는다(4/4 속 3/4 네 마디 = 4/4 세 마디).
    박 추적이 반 마디 밀리는 오류(끝부분 리타르단도 등)는 자리가 돌아오지 않아 걸러진다. 곡 끝까지 이어지는 구간은
    돌아오는지 확인할 수 없으므로(짐노페디 1번의 느려지는 끝이 3/4 → 2/4 아홉 마디로 적혔다) 뒤에 원래 마디가
    METER_AFTER 개는 남아 있어야 한다."""
    k = main - 1
    if k < 2 or not act or len(act) < 2 * main:
        return []
    a = [min(1 - METER_EPS, max(METER_EPS, float(x))) for x in act]
    runs = [n for n in range(2, 13) if (n * k) % main == 0]
    cands = []
    for s in range(origin % main, len(a), main):
        for n in runs:
            span = n * k
            if s + span + METER_AFTER * main > len(a):
                break
            base = sum(_bar_fit(a, s + b * main, main) for b in range(span // main))
            alt = sum(_bar_fit(a, s + b * k, k) for b in range(n))
            cands.append((alt - base, s, n))
    taken, out = [], []
    for g, s, n in sorted(cands, reverse=True):
        if g < METER_GAIN:
            break
        e = s + n * k
        if any(s < e2 and s2 < e for s2, e2 in taken):
            continue
        taken.append((s, e))
        out.append([s - origin, k, n])
    return sorted(out)


def drummed_meters(meters: list, drums: list[Event]) -> list:
    """킥이 네 박마다 그대로 되풀이되는데 3/4 로 잡힌 구간을 뺀 meters. 가짜 구간('찻잔' 4곳·'심장이 무너진다' 2곳)은 네 박 뒤
    0.81~1.00, 세 박 뒤 0~0.11 이다. 킥이 적거나 박마다 치면 알 수 없으니 그대로 둔다."""
    out = []
    for b, k, n in meters:
        span = 2 * k * n                             # 8분 칸
        hit = np.zeros(span)
        for t, _, ps in drums:
            i = round((t - b * TPB) / (TPB // 2))
            if 36 in ps and 0 <= i < span:
                hit[i] = 1

        def again(lag: int) -> float:
            x, y = hit[:-lag], hit[lag:]
            return float((x * y).sum() / max(1.0, min(x.sum(), y.sum())))
        if k == 3 and span > 8 and hit.sum() >= 8 and again(8) >= 0.7 and again(6) <= 0.3:
            continue
        out.append([b, k, n])
    return out


REPEAT_SAME = 0.75     # 여섯 박 뒤에 이만큼 그대로 되풀이되고
REPEAT_OTHER = 0.45    # 3·4·8박 뒤는 이만큼도 안 닮아야 (3박 되풀이 = 헤미올라, 4·8박 되풀이 = 보통 4/4)
REPEAT_NOTES = 20      # 여섯 박에 음이 이만큼은 있어야


def repeat_meters(an: dict) -> list[list[int]]:
    """4/4 곡 속 3/4 네 마디 (= 4/4 세 마디): 앞 두 마디(6박)를 그대로 되풀이하고 원래 마디선으로 돌아오는 곳.
    첫 박 확률만으로는 같은 곡도 연주에 따라 놓친다 ('비밀' 39~42마디: 한 연주는 잡고 다른 연주는 못 잡음).
    가진 채보 결과 166개 중 이 규칙에 맞는 곡은 '비밀' 두 연주뿐 (6박 0.81~0.85, 3박 0.28·4박 0.08·8박 0.14)."""
    g, tpb = an["grid"], int(an.get("tpb", TPB))
    if int(g["num_beats"]) != 4 or g.get("compound") or g.get("barlines") or g.get("meters"):
        return []
    at: dict[int, set[int]] = {}
    for role in ("piano", "guitar", "bass", "melody"):
        ev = an.get(role) or []
        for t, _, ps in (ev.get("faithful") or [] if isinstance(ev, dict) else ev):
            at.setdefault(round(t / tpb * 4), set()).update(ps if isinstance(ps, (list, tuple)) else [ps])

    def same(s: int, lag: int, span: int) -> tuple[float, int]:
        a, b = ({(i, p) for i in range(span * 4) for p in at.get((s + d) * 4 + i, ())} for d in (0, lag))
        return len(a & b) / max(1, len(a | b)), min(len(a), len(b))
    out: list[list[int]] = []
    last = len(g["beats"]) - int(g["origin"])
    s = 0
    while s + 12 + METER_AFTER * 4 <= last:
        q, n = same(s, 6, 6)
        others = (same(s, 3, 3), same(s + 6, 3, 3), same(s, 4, 4), same(s + 4, 4, 4), same(s, 8, 4))
        if q >= REPEAT_SAME and n >= REPEAT_NOTES and max(o[0] for o in others) <= REPEAT_OTHER:
            out.append([s, 3, 4])
            s += 12
        else:
            s += 4
    return out


class Bars(int):
    """한 마디 틱(주 박자, int 로 그대로 쓰임) + 곡 중간 박자표 바뀜 runs [(시작 틱, 박 수, 마디 수)].
    detect_meters 의 runs 는 원래 마디선 자리로 돌아오지만 barlines.py 의 것은 아니다 — 마디선은 늘 이 클래스로 셀 것."""

    def __new__(cls, measure: int, runs=()):
        o = super().__new__(cls, int(measure))
        o.runs = sorted((int(t), int(k), int(n)) for t, k, n in runs)
        o.main = int(measure) // TPB
        o.compound = False          # True = 셋으로 나뉘는 박 (6/8, compound.py)
        return o

    @property
    def name(self) -> str:
        return f"{self.main * 2}/8" if self.compound else f"{self.main}/4"

    def starts(self, until: int) -> list[int]:
        """틱 until 을 넘는 첫 마디까지의 마디 시작 틱."""
        out, t, runs = [], 0, list(self.runs)
        while True:
            out.append(t)
            if t > until:
                return out
            if runs and runs[0][0] == t:
                _, k, n = runs.pop(0)
                out += [t + i * k * TPB for i in range(1, n)]
                t += n * k * TPB
            else:
                t += int(self)

    def start(self, n: int) -> int:
        """n 마디(1부터)의 시작 틱."""
        if not self.runs:
            return (n - 1) * int(self)
        until = (n + sum(r[2] for r in self.runs)) * int(self)
        return self.starts(until)[n - 1]

    def number(self, t: int) -> int:
        """틱 t 가 있는 마디 번호(1부터)."""
        if not self.runs:
            return t // int(self) + 1
        import bisect
        return bisect.bisect_right(self.starts(max(t, 0)), t)

    def beat_in_bar(self, t: int) -> tuple[int, int]:
        """(마디 안 몇째 박(0부터), 그 마디 박 수)."""
        if not self.runs:
            return (t // TPB) % self.main, self.main
        a = 0
        for s, k, n in self.runs:
            if s <= t < s + n * k * TPB:
                return ((t - s) // TPB) % k, k
            if t >= s:
                a = s + n * k * TPB
        return ((t - a) // TPB) % self.main, self.main

    def spans(self, until: int) -> list[tuple[int, int, int]]:
        """박자표가 같은 구간 [(시작 틱, 끝 틱, 박 수), ...]. 첫 구간은 틱 0 앞(못갖춘마디)까지 품는다."""
        out, a = [], -1000 * int(self)
        for s, k, n in self.runs:
            if s > a:
                out.append((a, s, self.main))
            a = s + n * k * TPB
            out.append((s, a, k))
        return out + [(a, max(until, a) + int(self), self.main)]

    def time_signatures(self):
        """music21 에 넣을 박자표: 바뀜이 없으면 '4/4', 있으면 [(틱, '3/4'), ...]."""
        ts = self.name
        if not self.runs:
            return ts
        out = [(0, ts)]
        for s, k, n in self.runs:
            if out[-1][0] == s:                 # 바로 이어지는 구간: 같은 자리에 박자표 두 개가 붙지 않게
                out.pop()
            if not out or out[-1][1] != f"{k}/4":
                out.append((s, f"{k}/4"))
            out.append((s + n * k * TPB, ts))
        return out


def bars(an: dict, off: int = 0) -> Bars:
    """악보 좌표(마디 1 = 틱 0, off = bar_offset)의 마디. 박자표 바뀜은 an["grid"]["meters"]."""
    g = an["grid"]
    runs = [(b * TPB + off, k, n) for b, k, n in g.get("meters") or [] if b * TPB + off >= 0]
    b = Bars(g["num_beats"] * TPB, runs)
    b.compound = bool(g.get("compound"))
    return b


def per_meter(an: dict, segs, write) -> list[Event]:
    """코드 진행으로 새로 쓰는 반주·베이스: write(segs, 박 수, 밀린 틱)를 박자표가 같은 구간마다 그 마디선에 맞춰 부른다.
    segs 는 채보 결과 좌표(마디 번호용 off 를 더하기 전). 박자표가 안 바뀌는 곡은 한 번 그대로."""
    m = bars(an)
    if not m.runs or not segs:
        return write(segs, m.main, 0)
    from dataclasses import replace
    out: list[Event] = []
    for a, b, k in m.spans(max(s.tick + s.length for s in segs)):
        part = [replace(s, tick=max(s.tick, a) - a, length=min(s.tick + s.length, b) - max(s.tick, a))
                for s in segs if s.tick < b and s.tick + s.length > a]
        if part:
            out += [(t + a, l, ps) for t, l, ps in write(part, k, a)]
    return out


def bar_start(measure: int, n: int) -> int:
    return measure.start(n) if isinstance(measure, Bars) else (n - 1) * measure


def bar_number(measure: int, t: int) -> int:
    return measure.number(t) if isinstance(measure, Bars) else t // measure + 1


def parts_present(an: dict) -> dict[str, bool]:
    """곡에 실제로 있는 파트. 요청한 구성(an["sources"])과 채보 결과(음표 수)를 함께 본다."""
    bar = an["grid"]["num_beats"] * TPB
    allev = an["melody"] + an["guitar"]["easy"] + an["bass"] + an["drums"] + an.get("piano", [])
    bars = max(1, (max((t + l for t, l, _ in allev), default=bar)) // bar)
    want = set(an.get("sources") or ("vocals", "guitar", "bass", "drums"))
    return {
        "vocals": bool(want & {"vocals", "lead"}) and     # lead: 합주곡의 맨 위 선율 (3-8)
                  len(an["melody"]) >= bars * 0.5,
        "guitar": "guitar" in want and (len(an["guitar"]["easy"]) >= 1 or an.get("origin") == "sheet"),
        "bass": "bass" in want and len(an["bass"]) >= bars * 0.25,
        "drums": "drums" in want and len(an["drums"]) >= (1 if is_ensemble(an) else bars * 2),   # 합주곡은 multi.drum_part 가 이미 가림
             # a real drum part hits every beat or two
        "piano": "piano" in want and len(an.get("piano", [])) >= bars * 0.5,
    }


def melody_line(an: dict, level: str) -> list[Event]:
    """보컬 멜로디(정리됨). 보컬이 없으면 기타 윗성부."""
    import analysis as A
    if parts_present(an)["vocals"]:
        return clean_line(A.events(an, "melody"), level, merge=level != "faithful" or not is_ensemble(an),
                          offbeat=level == "faithful" and (an.get("feel") or {}).get("unit") == GRID)
    if an["guitar"][level] or not an.get("piano"):
        return top_line(A.events(an, "guitar", level), level)
    return clean_line(piano_melody(A.events(an, "piano"), int(an.get("tpb", 960))), level)   # 피아노 곡: 피아노 멜로디


MEL_GAP = 12          # 더 높은 음이 아직 울릴 때 이만큼(반음) 넘게 아래에서 새로 시작한 음은 반주
MEL_HOLD = 1.0       # '아직 울림'으로 보는 최대 길이(박): 페달로 길게 잡힌 음이 뒤 멜로디를 다 막지 않게
MEL_FLOOR = 58       # 이보다 낮은 음은 멜로디로 안 씀 (오른손이 쉴 때 왼손 반주가 멜로디로 끼지 않게: 쉼표로 둔다)


def piano_melody(events: list[Event], tpb: int = 960) -> list[Event]:
    """피아노 음에서 멜로디(맨 윗소리)만. 박마다 가장 높은 음을 잇되
    (1) 더 높은 음이 아직 울리는 동안 그보다 MEL_GAP 넘게 아래에서 시작한 음(오른손이 멜로디를 길게 누를 때의 왼손 음)은 뺀다
    (2) MEL_FLOOR 아래 음은 뺀다 — 곡 전체가 낮은 음역이면(위 음이 30% 미만) 이 문턱은 쓰지 않는다.
    정답 묶음(악보 오른손 맨 윗음) 비교: '비밀' 82→86%, '썸머' 69→81% (그냥 맨 윗음일 때)."""
    by: dict[int, list[tuple[int, int]]] = {}
    for t, l, ps in events:
        for p in ps:
            by.setdefault(t, []).append((l, p))
    times = sorted(by)
    tops = [max(p for _, p in by[t]) for t in times]
    floor = MEL_FLOOR if sum(p >= MEL_FLOOR for p in tops) >= 0.3 * max(len(tops), 1) else 0
    out: list[Event] = []
    held: list[tuple[int, int]] = []          # (끝 tick, 높이)
    for t, top in zip(times, tops):
        l = max(ln for ln, p in by[t] if p == top)
        held = [(e, p) for e, p in held if e > t]
        if top >= floor and not any(p - top > MEL_GAP for _, p in held):
            out.append((t, l, [top]))
        held += [(t + min(ln, int(MEL_HOLD * tpb)), p) for ln, p in by[t]]
    return out


PIANO_SPLIT = 60   # 큰보표: 가운데 도(60)부터 오른손 (score.py 와 같게)


HAND_ZONE = (60, 62)   # 가운데 도·도#: 왼손이 바로 앞에서 아래 음을 쳤으면 왼손 (아르페지오 E3-C4-B3, '비밀' 2마디)
HAND_REACH = 9         # 그 왼손 음에서 이만큼(장6도) 위까지


CHORD_REACH = 12       # 왼손 화음: 같은 순간 친 왼손 음에서 한 옥타브 안의 음(멜로디 아닌 것)은 왼손 ('비밀' G3·B3·E4)
CHORD_TOP = 67         # 그래도 G4 아래만


RUN_ZONE = (46, 63)    # 두 손 사이에서 쉬지 않고 도는 16분음표 줄의 자리 (B♭2~D#4)
RUN_BEATS = 4          # 이만큼(박) 이어져야
RUN_DIP = 53           # 오른손 16분 줄이 가운데 도 아래로 잠깐 내려가는 끝 (F3)
HAND_FAR = 14          # 왼손이 베이스를 짚은 채 닿지 않는 거리 (장9도 넘게)


def middle_run(events: list[Event], tpb: int = 960) -> dict[int, int]:
    """왼손이 베이스와 화음을 번갈아 치며 넘나드는 사이에서 한 손이 도는 16분음표 줄 → {틱: 음} ('비밀' 19~34마디: 오른손이
    G3 F#3 G3 A3 …, 왼손이 낮은 옥타브 ↔ 위쪽 화음). 가운데 도로 나누면 왼손이 옥타브를 짚은 채 16분음표까지 쳐야 했다.
    박마다 2~4번째 16분 자리에 가운데 음 하나씩만 있고, 박머리의 나머지 음은 모두 그 아래(베이스)이거나 모두 그 위(화음)인
    박이 이어지며 아래·위가 둘 다 나오는 구간만."""
    at: dict[int, set[int]] = {}
    for t, _, ps in events:
        at.setdefault(t, set()).update(ps)
    q = tpb // 4
    lo, hi = RUN_ZONE
    runs: dict[int, int] = {}
    group: list[tuple[dict[int, int], str]] = []

    def flush() -> None:
        kinds = [k for _, k in group]
        if len(group) >= RUN_BEATS and kinds.count("low") >= 2 and kinds.count("high") >= 2:
            for notes, _ in group:
                runs.update(notes)
        group.clear()

    if not at:
        return runs
    for b in range(min(at) // tpb * tpb, max(at) + 1, tpb):
        inner = [at.get(b + i * q, set()) for i in (1, 2, 3)]
        extra = [t for t in at if b < t < b + tpb and (t - b) % q] if b in at else [0]
        if extra or not all(len(ps) == 1 and lo <= min(ps) <= hi for ps in inner):
            flush()
            continue
        notes = {b + (i + 1) * q: min(ps) for i, ps in enumerate(inner)}
        near = [p for p in at[b] if lo <= p <= hi and abs(p - notes[b + q]) <= 9]
        if near:
            notes[b] = min(near, key=lambda p: abs(p - notes[b + q]))
        rest = at[b] - {notes.get(b)}
        mid = sum(notes.values()) / len(notes)
        kind = "" if not rest else "low" if max(rest) < mid else "high" if max(rest) > mid + 4 else "x"
        if kind == "x":
            flush()
            continue
        group.append((notes, kind))
    flush()
    for b in range(min(at) // tpb * tpb, max(at) + 1, tpb):        # 오른손 16분 줄이 가운데 도 아래로 잠깐 내려간 박 (G3 B3 F#4 D#4)
        ps, inner = at.get(b), [at.get(b + i * q, set()) for i in (1, 2, 3)]
        if b in runs or not ps or len(ps) < 2 or not all(len(x) == 1 for x in inner):
            continue
        top, line = max(ps), [min(x) for x in inner]
        low = ps - {top}
        if (min(line) < PIANO_SPLIT <= max(line) and min(line) >= RUN_DIP and abs(top - line[0]) <= 9 and max(low) < min(line)
                and min(line) - min(low) > HAND_FAR and max(low) - min(low) <= HAND_FAR):
            runs.update({b: top, **{b + (i + 1) * q: p for i, p in enumerate(line)}})
    return runs


def run_melody(events: list[Event], mel: set, tpb: int = 960) -> set:
    """오른손 보표의 위 성부(선율)로 적을 (틱, 음): middle_run 구간에서는 도는 줄 (화음은 왼손이 치므로)."""
    run = middle_run(events, tpb)
    if not run:
        return mel
    beats = {t // tpb for t in run}
    return {(t, p) for t, p in mel if t // tpb not in beats} | set(run.items())


def split_hands(events: list[Event], tpb: int = 960, melody=None) -> tuple[list[Event], list[Event]]:
    """피아노 음을 오른손·왼손으로. 기본은 가운데 도(60)부터 오른손. 다만 60~63 음은 1박 안에 먼저 친 왼손 음
    (60 미만)에서 HAND_REACH 안이면 왼손 — 왼손 아르페지오 꼭대기의 도가 오른손 보표로 튀어 오르지 않게."""
    low = sorted((t, p) for t, _, ps in events for p in ps if p < PIANO_SPLIT)
    import bisect
    times = [t for t, _ in low]

    if melody is None:
        melody = {(t, ps[0]) for t, _, ps in piano_melody(events, tpb)}
    lows_at: dict[int, int] = {}
    for t, _, ps in events:
        for p in ps:
            if p < PIANO_SPLIT:
                lows_at[t] = min(lows_at.get(t, 999), p)

    def left(t: int, p: int) -> bool:
        if p < PIANO_SPLIT:
            return True
        if p < CHORD_TOP and (t, p) not in melody and t in lows_at and p - lows_at[t] <= CHORD_REACH:
            return True
        if not (HAND_ZONE[0] <= p < HAND_ZONE[1]):
            return False
        i = bisect.bisect_left(times, t)
        j = bisect.bisect_left(times, t - tpb)
        return any(0 < p - q <= HAND_REACH for _, q in low[j:i])

    run = middle_run(events, tpb)
    beats = {t // tpb for t in run}

    def hand(t: int, p: int) -> bool:           # 도는 16분 줄이 있는 박: 그 줄만 오른손
        return run.get(t) != p if t // tpb in beats else left(t, p)
    rh = [(t, l, [p for p in ps if not hand(t, p)]) for t, l, ps in events]
    lh = [(t, l, [p for p in ps if hand(t, p)]) for t, l, ps in events]
    return [e for e in rh if e[2]], [e for e in lh if e[2]]


ENS_LOW = 60        # 합주를 두 손으로 줄일 때 왼손이 맡는 안쪽 음의 위 끝 (가운데 도 아래, 베이스에서 한 옥타브 안)


def is_ensemble(an: dict) -> bool:
    """합주곡(3-8): '피아노' 파트가 실제 피아노가 아니라 선율 밖의 악기들을 모은 것 (반주 음원 멜로디 lead=melody 는 아님)."""
    return bool(an.get("lead")) and an.get("lead") != "melody"


def solo_piano(an: dict) -> bool:
    """피아노 독주: 들은 음을 코드에 맞춰 옮기지 않는다 (chords.clean_chords 는 기타의 잘못 들은 프렛을 위한 것). 정답 네 곡에서 옮긴 음은
    거의 다 제대로 들은 음이었다: '비밀' 다른 연주 37음 중 맞게 고친 것 0, 점수 95.3→93.6·87.6→86.3·98.3→93.0 으로 떨어뜨렸다."""
    return set(an.get("sources") or []) == {"piano"} and not is_ensemble(an)


def ensemble_hands(events: list[Event]) -> tuple[list[Event], list[Event]]:
    """합주(현·관악기 여럿)를 피아노 두 손으로 줄이기: 왼손은 화음의 맨 아래 음(베이스)과 그 위 한 옥타브 안의 가운데 도
    아래 음만, 더 높은 안쪽 음은 가운데 도 아래라도 오른손. 가운데 도로만 나누면 현악기 안쪽 성부가 모두 왼손으로 가
    오른손은 쉼표, 왼손은 두 옥타브 넘는 화음마다 굴려 치기 표시가 붙었다('가을의 전설': 굴려 치기 126→0,
    오른손 음 213→315, 16분·겹점 쉼표 51→25). 경계를 G3 로 내리면 오른손에 덧줄 둘 넘는 음이 100개로 늘었다(56)."""
    at: dict[int, set[int]] = {}             # 같은 순간 친 음 모두 (손마다 나뉜 이벤트로 받아도 같은 결과가 나오게)
    for t, _, ps in events:
        at.setdefault(t, set()).update(ps)
    left_at = {}
    for t, ps in at.items():
        b = min(ps)
        if len(ps) == 1 or b >= PIANO_SPLIT:
            left_at[t] = {b} if b < PIANO_SPLIT else set()
        else:
            left_at[t] = {p for p in ps if p == b or (p < ENS_LOW and p - b <= 12)}
    rh, lh = [], []
    for t, l, ps in events:
        left = sorted(p for p in ps if p in left_at[t])
        right = sorted(p for p in ps if p not in left_at[t])
        if left:
            lh.append((t, l, left))
        if right:
            rh.append((t, l, right))
    return rh, lh


def written_hands(an: dict, events: list[Event], off: int = 0) -> tuple[list[Event], list[Event]] | None:
    """악보에서 옮긴 피아노(영상 악보 3-9): 원본이 적힌 보표 그대로 (오른손, 왼손). 손이 안 적힌 곡이면 None.
    박자 정리·수정으로 자리나 높이가 조금 바뀐 음은 가까운 원본 음의 보표를 따른다. off: events 가 밀린 tick."""
    import bisect
    import analysis as A
    if not an.get("piano_left"):
        return None
    left = {(int(t), int(p)) for t, p in an["piano_left"]}
    src = sorted((t, p, (t, p) in left) for t, _, ps in A.events(an, "piano") for p in ps)
    times = [t for t, _, _ in src]

    def is_left(t: int, p: int) -> bool:
        near = src[bisect.bisect_left(times, t - TPB // 2):bisect.bisect_right(times, t + TPB // 2)]
        if not near:
            return p < PIANO_SPLIT
        return min(near, key=lambda n: (abs(n[1] - p) * 240 + abs(n[0] - t)))[2]

    rh = [(t, l, [p for p in ps if not is_left(t - off, p)]) for t, l, ps in events]
    lh = [(t, l, [p for p in ps if is_left(t - off, p)]) for t, l, ps in events]
    return [e for e in rh if e[2]], [e for e in lh if e[2]]


STRAY_MIN = 84       # C6 부터
STRAY_GAP = 7        # 앞뒤 2박의 다른 음보다 이만큼 넘게 혼자 높고
HARMONICS = {19, 24, 28, 31, 34, 36}     # 울리는 아래 음의 배음 자리(3~8배음)면 채보기가 배음을 음으로 들은 것


def drop_stray_harmonics(ev: list[Event]) -> list[Event]:
    """피아노 채보에서 혼자 튀어 오른 배음을 뺀다 (맨 윗음이라 멜로디로 적혀 "난데없는 높은 음"이 된다).
    정답 곡 '비밀'·'썸머' 에서는 빠지는 음이 없다 (STRAY_GAP 5 부터 빠짐)."""
    notes = [(t, l, p) for t, l, ps in ev for p in ps]

    def stray(t: int, p: int) -> bool:
        if p < STRAY_MIN:
            return False
        near = [q for u, _, q in notes if q != p and abs(u - t) <= 2 * TPB]
        return (bool(near) and p - max(near) >= STRAY_GAP
                and any(p - q in HARMONICS and u <= t + 120 and u + m > t - 120 for u, m, q in notes))
    out = [(t, l, [p for p in ps if not stray(t, p)]) for t, l, ps in ev]
    return [e for e in out if e[2]]


def piano_events(an: dict, level: str) -> list[Event]:
    """피아노 파트(채보한 화음). 기타 스트럼과 같은 방법으로 박자를 정리하되 **손(보표)마다 따로**: 두 손을 한꺼번에
    정리하면 왼손 음이 오른손의 다음 16분음표에서 잘려 '8분음표 + 쉼표'로 적혔다('비밀'·'썸머' 왼손).
    쉬운 버전은 한 손에 한 번에 4음까지."""
    import analysis as A
    if an.get('piano_fidelity_v2') and level=='faithful':
        return A.events(an,'piano')
    if level == "faithful" and (an.get("printed_meter") or {}).get("tracked_subdivision") == "eighth":
        # A tracker eighth becoming a notated eighth halves all tick values.
        # Clean in the original resolution first: cleaning the halved ticks on
        # the usual 16th grid would merge real attacks and change their times.
        original = dict(an)
        original.pop("printed_meter", None)
        original["piano"] = [(t * 2, length * 2, ps) for t, length, ps in an["piano"]]
        original["grid"] = {**an["grid"], "compound": False, "tempo": an["grid"]["tempo"] * 2}
        return [(t // 2, max(60, length // 2), ps) for t, length, ps in piano_events(original, level)]
    raw = A.events(an, "piano")
    if an.get("origin") != "sheet" and not an.get("sheet"):      # 악보에서 읽은 음은 그대로
        raw = drop_stray_harmonics(raw)
    out: list[Event] = []
    ens = is_ensemble(an)
    hands = written_hands(an, raw) or (ensemble_hands(raw) if ens else split_hands(raw, int(an.get("tpb", 960))))
    for hand_ev in hands:
        # 합주는 길게 끄는 현·관악기라 음 끝을 8분 자리로 (16분·겹점 쉼표가 마디마다 생겼다)
        fine = level == "faithful"
        if fine:
            hand_ev = settle(hand_ev)
        ev = clean_strums(hand_ev, level, coarse_long=False, end_unit=TPB // 2 if ens else None, fine=fine)
        if level == "easy":
            ev = [(t, l, ps if len(ps) <= 4 else [ps[0], *ps[-3:]]) for t, l, ps in ev]
        out += ev
    return sorted(out, key=lambda e: (e[0], e[2][0]))


RETRIGGER = 240       # 울리던 같은 음을 이만큼(16분) 안에 또 친 것은 한 음 (기타 채보가 한 음을 두 번 잡음)
RETRIGGER_SEC = 0.12  # 두 번 잡음은 소리의 일이라 초로 잰다: 느린 곡(♩=67)에서 16분(0.22초)은 진짜 다시 친 스트럼
                      # ('살아있다는 느낌' 송스크립션 대비 F1 48.7→53.4)


def drop_retriggers(ev: list[Event], gap: int = RETRIGGER) -> list[Event]:
    """같은 높이 음이 아직 울리는 동안 gap 안에 다시 시작하면 뺀다. 정답 TAB 'Canon Rock' 기타 F1 68.2→70.5
    (정밀 60→68, 재현 80→74), Songscription '보헤미안 랩소디' 와의 일치는 그대로. 8분까지 넓히면 둘 다 나빠졌다."""
    out, last = [], {}
    for t, l, ps in sorted(ev, key=lambda e: e[0]):
        keep = [p for p in ps if not (p in last and t - last[p][0] <= gap and last[p][0] + last[p][1] >= t)]
        for p in ps:
            last[p] = (t, l)
        if keep:
            out.append((t, l, keep))
    return out


BASS_MAX = 57      # 이 음(A3) 아래만 베이스 성부로 (클래식기타의 6·5·4번 줄 낮은 자리)
BASS_GAP = 5       # 같은 순간 울리는 선율보다 이만큼(반음) 넘게 아래여야


def fretted_voices(melody: list[Event], accomp: list[Event], bar: int, xs: dict | None = None,
                   level: str = "faithful") -> tuple[list[Event], list[Event]]:
    """줄 악기 한 대를 클래식기타 악보처럼 두 성부로: 위 = 선율 + 안쪽 음(꼬리 위), 아래 = 베이스(꼬리 아래, 다음 베이스
    음까지 울림 — 한 마디까지). 전에는 다음 음이 나오면 모두 끊어 적었다: 'Sevilla' 원음과 음 성분 닮음 0.723,
    베이스를 울리게만 해도 0.763 (송스크립션 0.787). xs: 기타 "탁" x 표 자리 {틱: 음} — 베이스로 보지 않는다.
    베이스로 볼 음이 없으면 그대로 (선율, 반주)."""
    xs = xs or {}
    mel = sorted(melody)

    def mel_at(t: int) -> int | None:
        on = [max(ps) for t0, l, ps in mel if t0 <= t < t0 + l and ps]
        return max(on) if on else None
    lows: list[tuple[int, int, int]] = []
    rest: list[Event] = []
    for t, l, ps in sorted(accomp):
        cand = [p for p in ps if xs.get(t) != p]
        b = min(cand) if cand else None
        m = mel_at(t)
        if b is not None and b <= BASS_MAX and (m is None or m - b >= BASS_GAP) and (len(cand) > 1 or m is not None or b <= 52):
            lows.append((t, l, b))
            others = [p for p in ps if p != b]
        else:
            others = list(ps)
        if others:
            rest.append((t, l, others))
    if not lows:
        return melody, accomp
    lower: list[Event] = []
    for k, (t, l, b) in enumerate(lows):
        nxt = lows[k + 1][0] if k + 1 < len(lows) else t + bar
        end = min(nxt, t + max(l, min(bar, nxt - t)))
        lower.append((t, max(GRID, end - t), [b]))
    fine = level == "faithful"
    both = list(melody) + rest
    upper = clean_strums(settle(both) if fine else both, level, coarse_long=False, fine=fine)
    return upper, lower


def guitar_events(an: dict, level: str, segs) -> list[Event]:
    """기타 파트. 쉬운 버전이고 보컬이 있으면 코드 진행으로 새로 쓴 반주, 아니면 정리한 채보."""
    import analysis as A
    gtr = A.events(an, "guitar", level)
    if an.get("origin") != "sheet":
        tempo = float(an["grid"].get("tempo") or 120)
        gtr = drop_retriggers(gtr, min(RETRIGGER, int(RETRIGGER_SEC * tempo / 60 * TPB)))
    if not gtr:                       # 반주 기타가 없으면(리드시트 악보, 기타 없는 곡) 코드로 반주를 쓴다
        if A.preserves_heard_pitches(an, level):
            return []
        return per_meter(an, segs, lambda s, k, _: strum_pattern(s, k, 1.0, compound=bool(an["grid"].get("compound"))))
    if level == "easy" and parts_present(an)["vocals"]:
        dense = strum_density(gtr, an["grid"]["num_beats"])
        return per_meter(an, segs, lambda s, k, _: strum_pattern(s, k, dense, compound=bool(an["grid"].get("compound"))))
    if level == "faithful" and an.get("origin") == "sheet":   # 악보에 적힌 박자 그대로 (셋잇단은 격자에 안 맞는다)
        return sorted((int(t), int(l), sorted(ps)) for t, l, ps in gtr if ps and l > 0)
    fine = level == "faithful"
    return clean_strums(settle(gtr) if fine else gtr, level, coarse_long=not an["grid"].get("compound"), fine=fine)   # 6/8 의 큰 박(1.5박)은 4분 격자에 없다


def bass_line(an: dict, level: str, segs) -> list[Event]:
    import analysis as A
    if level == "easy" or not parts_present(an)["bass"]:
        return per_meter(an, segs, lambda s, k, _: root_bass(s, k))
    return clean_line(A.events(an, "bass"), level, max_gap=TPB // 2)


def drum_events(an: dict, level: str) -> list[Event]:
    import analysis as A
    return clean_drums(A.events(an, "drums"), level)
