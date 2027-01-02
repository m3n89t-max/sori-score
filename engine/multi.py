"""관현악·합주곡 채보 (3-8): 보컬이 없고 현·관악기 소리가 주된 곡.

Demucs 는 현·관악기를 "other" 로 몰아넣고, 예전에는 그 트랙을 쓰지 않아 곡의 대부분이 악보에서 빠졌다
(사용자 곡 The Ludlows: other 79%, 악보에는 피아노 16%만). 이런 곡은 나누지 않은 원음 전체를 다악기 모델
(YourMT3+, modal_app.transcribe_multi)로 채보해서
    melody  맨 위 선율 (한 음씩)
    piano   나머지 전부를 큰보표 하나로 줄인 "합주"
로 적는다. analysis.json 의 모양은 그대로라 편곡·수정이 모두 된다. 모델을 못 쓰면 Basic Pitch 로 대신한다.

정답 악보 5곡(현악 4중주 등, FluidSynth 로 낸 소리) 실측 2026-12-16, 음표 F1: 예전 0.09~0.72 / Basic Pitch 원음 0.41~0.83 /
YourMT3+ 0.75~0.97.
"""
from __future__ import annotations

import numpy as np

GRID, TPB = 240, 960
OTHER_SHARE = 0.35          # 현·관악기(other)가 이만큼이면 합주곡
MAX_CHORD = 6
DRUM = 128                  # 음표의 program 자리에 쓰는 드럼 표시

# General MIDI program → 멜로디 보표 이름 (모델은 악기 "무리"까지만 구분한다)
FAMILIES = (("piano", "피아노", range(0, 8)), ("guitar", "기타", range(24, 32)), ("strings", "현악기", range(40, 56)),
            ("brass", "금관악기", range(56, 64)), ("reed", "목관악기", range(64, 72)), ("flute", "플루트", range(72, 80)))


def wanted(levels: dict | None, sung: bool) -> bool:
    """이 곡을 합주곡으로 채보할지. 노래가 있으면(sung) 예전 방식(보컬이 멜로디)."""
    return bool(levels) and not sung and levels.get("other", {}).get("share", 0) >= OTHER_SHARE


LEAD_SHARE, LEAD_ACTIVE = 0.10, 0.25    # 반주 음원(MR)의 멜로디 악기: 베이스·드럼이 커서 비율은 작게 나온다


def lead_in_other(levels: dict | None, sung: bool) -> bool:
    """노래 없는 반주 음원(MR)에서 멜로디를 연주하는 악기가 other 에 있는지. 베이스·드럼은 그대로 두고 other 만
    멜로디로 채보한다 (analysis.build "lead"). 예: '그 겨울의 찻집' MR — other 12.7%·활동 37%, 기타 4%·보컬 4%,
    예전에는 베이스·드럼만 나와 멜로디가 통째로 빠졌다."""
    if not levels or sung or "other" not in levels:
        return False
    o = levels["other"]
    if o.get("share", 0) < LEAD_SHARE or o.get("active", 0) < LEAD_ACTIVE:
        return False
    return all(o["share"] >= levels.get(n, {}).get("share", 0) for n in ("guitar", "piano", "vocals"))


NOT_LEAD = set(range(24, 40))     # 기타(24~31)·베이스(32~39): 반주 음원에서 멜로디를 맡지 않는다


SINGING = {52, 53, 54} | set(range(64, 80))   # 노래를 대신하는 소리: 목소리·리드(색소폰 등)·플루트류. 사람 노래도 65 로 적는다
LEAD_GAP = 2.0                                # 이 초보다 길게 비어야 다른 악기의 맨 위 선율로 채운다
SUNG_SYLLABLES = 20                           # 보컬 스템이 소리 나는 1분에 확신 있게 받아 적힌 음절이 이보다 적으면 노래가 아니라 악기


def is_sung(syllables: int, active_seconds: float) -> bool:
    """보컬 스템이 정말 사람 노래인지. 색소폰 같은 멜로디 악기도 Demucs 는 보컬 스템으로 보낸다(노래방 반주).
    syllables 는 lyrics.listen 의 둘째 값. 실측(여러 번): 노래 100~305음절, 반주 '미운 사랑'·'그 겨울의 찻집' 2~4."""
    return syllables >= SUNG_SYLLABLES * active_seconds / 60


def lead_line(notes: list[list], grid) -> list:
    """반주 음원(MR)의 멜로디: 다악기 모델 음표에서 드럼·기타·베이스를 빼고, 노래를 대신하는 악기(SINGING)의
    선율을 먼저, 그 악기가 LEAD_GAP 초 넘게 쉬는 곳만 나머지의 맨 위 선율로 (오블리가토 현악이 끼어드는 것을 막는다)."""
    left = [n for n in notes if n[3] != DRUM and n[3] not in NOT_LEAD]
    lead = skyline([n for n in left if n[3] in SINGING])
    rest = [n for n in skyline(left) if not any(m[0] - LEAD_GAP < n[0] < m[1] + LEAD_GAP for m in lead)]
    melody, _, _ = build(lead + rest, grid)
    return melody


def basic_pitch_notes(wav: str) -> list[list]:
    """다악기 모델을 못 쓸 때: 원음 전체를 Basic Pitch 로. 악기는 모른다(program 0)."""
    from basic_pitch.inference import predict
    return [[float(a), float(b), int(p), 0] for a, b, p, _, _ in predict(str(wav))[2]]


def skyline(notes: list[list], low: int = 12, window: float = 4.0) -> list[list]:
    """맨 위 선율에 드는 음. 멜로디가 쉬는 동안 드러난 반주(앞뒤 몇 초의 선율보다 한 옥타브 넘게 낮은 음)는 뺀다."""
    notes = sorted(notes, key=lambda n: (n[0], -n[2]))
    top = []
    for i, n in enumerate(notes):
        mid = n[0] + min(0.05, (n[1] - n[0]) / 2)
        covered = any(m[2] > n[2] and m[0] <= mid < m[1] - 0.03 for m in notes[max(0, i - 60):i + 12])
        if not covered:
            top.append(n)
    starts = np.array([n[0] for n in top])
    pitch = np.array([n[2] for n in top])
    out = []
    for n in top:
        near = pitch[(starts > n[0] - window) & (starts < n[0] + window)]
        if n[2] >= np.median(near) - low:
            out.append(n)
    return out


def build(notes: list[list], grid) -> tuple[list, list, str]:
    """(melody 이벤트, 나머지를 합친 이벤트, 멜로디를 맡은 악기 무리). notes: [시작 초, 끝 초, 음, program]."""
    pitched = [n for n in notes if n[3] != DRUM and n[1] > n[0] and 21 <= n[2] <= 108]
    # 같은 음을 여러 악기가 겹쳐 내면 하나로
    merged: dict[tuple[int, int], list] = {}
    for n in pitched:
        k = (grid.ticks(n[0]), int(n[2]))
        if k not in merged or n[1] > merged[k][1]:
            merged[k] = [n[0], n[1], int(n[2]), n[3]]
    lead = skyline(list(merged.values()))
    by: dict[int, list] = {}
    for n in lead:
        t = grid.ticks(n[0])
        if t not in by or n[2] > by[t][2]:
            by[t] = n
    ticks = sorted(by)
    melody = []
    for i, t in enumerate(ticks):
        n = by[t]
        length = max(GRID, grid.ticks(n[1]) - t)
        if i + 1 < len(ticks):
            length = min(length, ticks[i + 1] - t)
        melody.append((t, length, [n[2]]))
    used = {(t, by[t][2]) for t in ticks}
    rest: dict[int, dict[int, int]] = {}
    for (t, p), n in merged.items():
        if (t, p) not in used:
            rest.setdefault(t, {})[p] = max(GRID, grid.ticks(n[1]) - t)
    accomp = []
    for t in sorted(rest):
        ps = sorted(rest[t])
        if len(ps) > MAX_CHORD:                      # 가장 낮은 음과 위쪽 음들을 남긴다
            ps = [ps[0], *ps[-(MAX_CHORD - 1):]]
        accomp.append((t, int(np.median([rest[t][p] for p in ps])) // GRID * GRID or GRID, ps))
    votes: dict[str, float] = {}
    for n in by.values():
        fam = next((f for f, _, r in FAMILIES if n[3] in r), "strings")
        votes[fam] = votes.get(fam, 0) + n[1] - n[0]
    return melody, accomp, max(votes, key=votes.get) if votes else "strings"


VOICE = {52, 53, 54}        # 목소리
BACKING_CHORD = 4           # 여러 악기를 한 줄로 모은 반주: 한 번에 이만큼까지
TOGETHER = 0.05             # 초: 이 안에 시작하면 같이 친 음
FAMILY_SHARE = 0.15         # 기타·건반 가운데 작은 쪽이 이만큼도 안 되면 큰 쪽에 합친다


def thin(notes: list[list], bass: list[list]) -> list[list]:
    """신시사이저·기타·현이 겹친 반주를 한 악기 악보로 줄인다. 사람이 옮겨 적을 때처럼 베이스와 똑같이 울리는 낮은 음과
    옥타브로 겹친 속 음을 빼고, 맨 위·맨 아래 음은 남긴다 ('아모르 파티': 6~7음 덩어리가 16분마다 이어졌다)."""
    low = sorted((n[0], int(n[2])) for n in bass)
    at = np.array([t for t, _ in low])
    out, group = [], []

    def flush():
        if not group:
            return
        ps = {int(n[2]) for n in group}
        a, b = np.searchsorted(at, [group[0][0] - TOGETHER, group[0][0] + 2 * TOGETHER]) if len(at) else (0, 0)
        doubled = {p for _, p in low[a:b]}
        keep = {p for p in ps if not (p < 52 and any((p - q) % 12 == 0 for q in doubled))}
        ps = sorted(keep if len(keep) >= 2 else ps)
        while len(ps) > BACKING_CHORD:
            inner = ps[1:-1]
            twice = [p for p in inner if any(q != p and (q - p) % 12 == 0 for q in ps)]
            ps.remove(min(twice or inner))
        for p in ps:
            out.append(max((n for n in group if int(n[2]) == p), key=lambda n: n[1]))
        group.clear()

    for n in sorted(notes, key=lambda n: n[0]):
        if group and n[0] - group[0][0] > TOGETHER:
            flush()
        group.append(n)
    flush()
    return out


def _accomp(left: list[list], bass: list[list]) -> dict[str, list]:
    """반주 음 → {"guitar": [...]} / {"piano": [...]} (뜯는 악기 / 건반·현·신스). 작은 쪽은 큰 쪽에 합친다."""
    g, p = [n for n in left if 24 <= n[3] < 32], [n for n in left if not 24 <= n[3] < 32]
    if len(g) < FAMILY_SHARE * len(left):
        g, p = [], left
    elif len(p) < FAMILY_SHARE * len(left):
        g, p = left, []
    return {k: thin(v, bass) for k, v in (("guitar", g), ("piano", p)) if v}


def backing(notes: list[list]) -> dict[str, list]:
    """노래하는 곡의 반주: 다악기 모델 음표에서 드럼·베이스·노래(와 노래를 따라가는 선율 악기)를 뺀 나머지를 한 파트로.
    신스 반주는 악기 이름이 마디마다 바뀌어 들리므로(기타·현·리드) 나누면 빈 보표에 조각만 흩어진다."""
    left = [n for n in notes if n[3] != DRUM and not 32 <= n[3] < 40 and n[3] not in SINGING and 40 <= n[2] <= 96]
    if not left:
        return {}
    name = "guitar" if sum(24 <= n[3] < 32 for n in left) >= len(left) / 2 else "piano"
    return {name: thin(left, [n for n in notes if 32 <= n[3] < 40])}


def parts(notes: list[list]) -> dict[str, list]:
    """다악기 모델이 들은 곡 전체 → 파트별 음표 {melody, guitar, piano, bass, drums} (초 단위, 없는 파트는 없음)."""
    bass = [n for n in notes if 32 <= n[3] < 40]
    tune = VOICE if any(n[3] in VOICE for n in notes) else SINGING
    out = {"melody": [n for n in notes if n[3] in tune], "bass": bass, "drums": [n for n in notes if n[3] == DRUM],
           **_accomp([n for n in notes if n[3] != DRUM and not 32 <= n[3] < 40 and n[3] not in tune], bass)}
    return {k: v for k, v in out.items() if v}


def line_events(notes: list[list], grid, top: bool = True) -> list:
    """한 줄 파트(멜로디·베이스) 이벤트. 같이 울리면 top=True 는 위, False 는 아래 음."""
    by: dict[int, list] = {}
    for n in notes:
        t = grid.ticks(n[0])
        if t not in by or (n[2] > by[t][2]) == top:
            by[t] = n
    ticks = sorted(by)
    return [(t, max(GRID, min(grid.ticks(by[t][1]), b) - t), [int(by[t][2])])
            for t, b in zip(ticks, ticks[1:] + [10 ** 12])]


def drum_hits(notes: list[list], grid) -> list:
    by: dict[int, set] = {}
    for n in notes:
        by.setdefault(grid.ticks(n[0]), set()).add(int(n[2]))
    return [(t, GRID, sorted(by[t])) for t in sorted(by)]


DRUM_HITS = 24              # 합주곡에서 타악기 보표를 만드는 가장 적은 타격 수


def drum_part(notes: list[list], grid) -> list:
    """합주곡의 타악기(작은북·심벌 등) 이벤트. 몇 번 안 들렸으면 만들지 않는다."""
    hits = [n for n in notes if n[3] == DRUM]
    return drum_hits(hits, grid) if len(hits) >= DRUM_HITS else []


PIANO_CHORD = 10            # 두 손: 한 박에 이만큼까지


def solo_piano(srcs, sung: bool) -> bool:
    """피아노 혼자 치는 곡: 피아노 스템 Basic Pitch 대신 원음 전체를 다악기 모델로 (piano_events).
    실측 '썸머'(히사이시 조) 피아노 영상 악보와 페이지별 음 비교: Basic Pitch F1 76% → YourMT3+ 85%."""
    return not sung and set(srcs) == {"piano"}


ROLL_GAP, ROLL_SPAN = 0.09, 0.25     # 굴려 친 화음: 아래에서 위로 이만큼(초) 안의 간격으로, 처음부터 끝까지 이만큼 안에
ROLL_TIGHT = 0.06                    # 한 음씩만 올라가면 빠른 줄과 헷갈리므로 이만큼 붙어 있어야
ROLL_RING = 0.25                     # 마지막 음이 나온 뒤에도 모두 이만큼은 함께 울려야


def rolled(notes: list[list]) -> tuple[list[list], list[float]]:
    """굴려 친 화음(아르페지오 물결표)을 한 화음으로 모은다 → (음표, 모은 화음의 시각). 그냥 두면 음이 16분 자리로 흩어져
    '16분 + 붙임줄' 로 적힌다. 피아노 '아름다운 나라': 두 손이 0.07초 간격으로 세 번에 나눠 쌓는다. 빠른 줄은 한 음씩
    여섯 번 넘게 이어지므로 셋~다섯 무리에서 끝나는 것만."""
    out = [list(n) for n in sorted(notes, key=lambda n: (n[0], n[2]))]
    heaps: list[list[list]] = []
    for n in out:
        if heaps and n[0] - heaps[-1][0][0] <= 0.03:
            heaps[-1].append(n)
        else:
            heaps.append([n])
    at, i = [], 0
    while i < len(heaps):
        j = i
        while j + 1 < len(heaps) and heaps[j + 1][0][0] - heaps[j][0][0] <= ROLL_GAP:
            j += 1
        run = heaps[i:j + 1]
        flat = [n for h in run for n in h]
        lows, highs = [min(n[2] for n in h) for h in run], [max(n[2] for n in h) for h in run]
        gaps = [b[0][0] - a[0][0] for a, b in zip(run, run[1:])]
        if (3 <= len(run) <= 5 and len(flat) >= 4 and sum(gaps) <= ROLL_SPAN
                and all(b > a for v in (lows, highs) for a, b in zip(v, v[1:]))
                and (sum(len(h) > 1 for h in run) >= 2 or max(gaps) <= ROLL_TIGHT)
                and min(n[1] for n in flat) >= run[-1][0][0] + ROLL_RING):
            at.append(float(run[0][0][0]))
            for n in flat:
                n[0] = run[0][0][0]
        i = j + 1
    return out, at


def piano_events(notes: list[list], grid) -> list:
    """다악기 모델 음표 전부(드럼 제외) → 피아노 큰보표 이벤트 [(tick, 길이, [음...])], 같은 칸에서 시작하는 음은 화음."""
    if getattr(grid,'piano_fidelity_v2',False):
        import piano_fidelity as PF
        return PF.events(notes,grid)
    source = getattr(grid, "source_grid", None)
    if source is not None:
        return [(t // 2, max(60, length // 2), ps) for t, length, ps in piano_events(notes, source)]
    by: dict[int, dict[int, int]] = {}
    import subdivide
    notes = rolled([n for n in notes if n[3] != DRUM])[0]
    fine = subdivide.positions([(n[0], int(n[2])) for n in notes if n[1] > n[0] and 21 <= n[2] <= 108], grid.place)      # 32분·셋잇단
    for s, e, p, prog in notes:
        if e <= s or not 21 <= p <= 108:
            continue
        t = fine.get((s, int(p)), grid.ticks(s))
        by.setdefault(t, {})[int(p)] = max(by.get(t, {}).get(int(p), 0), max(GRID, grid.ticks(e) - t))
    out = []
    for t in sorted(by):
        ps = sorted(by[t])
        if len(ps) > PIANO_CHORD:
            ps = [ps[0], *ps[-(PIANO_CHORD - 1):]]
        out.append((t, int(np.median([by[t][p] for p in ps])) // GRID * GRID or GRID, ps))
    return out
