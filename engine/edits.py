"""악보 부분 수정 (3-3): 대화로 "12마디 멜로디 두 번째 음을 라로" 같은 요청을 받아 편곡 결과에 적용한다.

편집 목록은 작업에 누적 저장되고, 다시 만들 때마다 박자 정리 뒤·기보 전에 적용된다.
파트는 역할 이름: melody(보컬·멜로디), accomp(기타·반주), bass, harmony, drums. 마디 번호는 악보에 보이는 번호(1부터).

op            필요한 값
  set_pitch   part, bar, index(그 마디 안 n번째 음, 1부터), pitch("A4" / "A"·"라" = 원래 음에 가장 가까운 옥타브) 또는 semitones
  delete_note part, bar, index
  transpose   part, bar, bar_end, semitones   (한 옥타브 위 = 12)
  clear       part, bar, bar_end              (쉼표로)
  simplify    part, bar, bar_end              (그 구간을 4분음표 격자로, 같은 음은 합침)
  set_chord   bar, beat(1부터), chord("Am", "G7"…)  → 코드 진행을 바꿈 (코드 이름, 쉬운 버전 반주·베이스에 반영)
  remove_part part
  set_tempo   tempo
  set_style   part(accomp), style(strum·arpeggio·block·boomchick·auto), bar·bar_end(없으면 곡 전체)  → 반주법 (accomp.py)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TPB = 960
OPS = ("set_pitch", "delete_note", "transpose", "clear", "simplify", "set_chord", "remove_part", "set_tempo", "set_style")
STYLES = ("auto", "strum", "arpeggio", "block", "boomchick")   # accomp.STYLES
PARTS = ("melody", "accomp", "piano", "bass", "harmony", "drums")
MAX_EDITS = 200

_KO = {"도": 0, "레": 2, "미": 4, "파": 5, "솔": 7, "라": 9, "시": 11}
_EN = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_NOTE_RE = re.compile(r"^\s*([A-Ga-g]|도|레|미|파|솔|라|시)\s*([#♯]|[b♭]|샵|플랫)?\s*(-?\d)?\s*$")
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def parse_pitch(text: str, near: int | None = None) -> int | None:
    """'A4' -> 69, 'Bb3' -> 58, '라' / 'A' -> near 에 가장 가까운 A. 못 읽으면 None."""
    m = _NOTE_RE.match(text or "")
    if not m:
        return None
    letter, acc, octave = m.groups()
    pc = _KO.get(letter, _EN.get(letter.upper(), 0))
    pc += 1 if acc in ("#", "♯", "샵") else -1 if acc in ("b", "♭", "플랫") else 0
    pc %= 12
    if octave is not None:
        return (int(octave) + 1) * 12 + pc
    base = near if near is not None else 60
    cands = [p for p in range(base - 11, base + 12) if p % 12 == pc]
    return min(cands, key=lambda p: (abs(p - base), p < base))


def validate(edits) -> list[dict]:
    """API 입력 검사: op 와 필요한 값이 맞는지. 쓰지 않는 값은 버린다."""
    if not isinstance(edits, list) or len(edits) > MAX_EDITS:
        raise ValueError(f"edits 는 목록({MAX_EDITS}개 이하)이어야 합니다")
    out = []
    for e in edits:
        if not isinstance(e, dict) or e.get("op") not in OPS:
            raise ValueError(f"op 는 {OPS} 중 하나")
        op = e["op"]
        c: dict = {"op": op}
        if op == "set_style":
            if e.get("style") not in STYLES:
                raise ValueError(f"style 은 {STYLES} 중 하나 (받은 값: {e.get('style')})")
            c["part"] = "accomp"
            c["style"] = e["style"]
            if e.get("bar"):
                c["bar"] = max(1, int(e["bar"]))
                c["bar_end"] = max(c["bar"], int(e.get("bar_end") or c["bar"]))
            out.append(c)
            continue
        if op not in ("set_chord", "set_tempo"):
            if e.get("part") not in PARTS:
                raise ValueError(f"part 는 {PARTS} 중 하나 (받은 값: {e.get('part')})")
            c["part"] = e["part"]
        if op in ("set_pitch", "delete_note", "transpose", "clear", "simplify", "set_chord"):
            bar = int(e.get("bar") or 0)
            if bar < 1 or bar > 2000:
                raise ValueError("bar 는 1 이상의 마디 번호")
            c["bar"] = bar
        if op in ("transpose", "clear", "simplify"):
            c["bar_end"] = max(bar, int(e.get("bar_end") or bar))
        if op in ("set_pitch", "delete_note"):
            idx = int(e.get("index") or 0)
            if idx < 1:
                raise ValueError("index 는 1부터 (마디 안 몇 번째 음)")
            c["index"] = idx
        if op == "set_pitch":
            pitch, semis = str(e.get("pitch") or "").strip(), int(e.get("semitones") or 0)
            if pitch and parse_pitch(pitch) is None:
                raise ValueError(f"음 이름을 읽지 못했습니다: {pitch}")
            if not pitch and not semis:
                raise ValueError("set_pitch 는 pitch 나 semitones 가 필요합니다")
            c["pitch"], c["semitones"] = pitch, semis
        if op == "transpose":
            c["semitones"] = int(e.get("semitones") or 0)
        if op == "set_chord":
            import chords as ch
            if ch.parse_name(str(e.get("chord") or "")) is None:
                raise ValueError(f"코드 이름을 읽지 못했습니다: {e.get('chord')}")
            c["chord"] = str(e["chord"]).strip()
            c["beat"] = max(1, int(e.get("beat") or 1))
        if op == "set_tempo":
            t = int(e.get("tempo") or 0)
            if not 30 <= t <= 300:
                raise ValueError("tempo 는 30~300")
            c["tempo"] = t
        out.append(c)
    return out


# ---------- 적용 -------------------------------------------------------------------------------------------------
def _in_bars(t: int, e: dict, measure: int) -> bool:
    """measure: 한 마디 틱 또는 rhythm.Bars(곡 중간 박자표 바뀜)."""
    import rhythm as R
    return R.bar_start(measure, e["bar"]) <= t < R.bar_start(measure, e.get("bar_end", e["bar"]) + 1)


def _nth(ev, e: dict, measure: int):
    """마디 안 n번째 음(이벤트)의 목록 위치."""
    hits = [i for i, (t, _, _) in enumerate(ev) if _in_bars(t, {"bar": e["bar"]}, measure)]
    n = e["index"] - 1
    return hits[n] if n < len(hits) else None


def _simplify(ev, lo: int, hi: int):
    """[lo, hi) 구간을 4분음표 격자로: 시작은 가까운 박, 같은 박에 둘 이상이면 긴 것, 길이는 다음 음까지(최소 한 박)."""
    inside = [x for x in ev if lo <= x[0] < hi]
    outside = [x for x in ev if not (lo <= x[0] < hi)]
    by: dict[int, tuple] = {}
    for t, l, ps in inside:
        q = min(max(lo, int((t + TPB // 2) // TPB) * TPB), hi - TPB)
        cur = by.get(q)
        if cur is None or l > cur[1]:
            by[q] = (q, l, ps)
    ticks = sorted(by)
    new = []
    for i, t in enumerate(ticks):
        _, l, ps = by[t]
        nxt = ticks[i + 1] if i + 1 < len(ticks) else hi
        end = min(nxt, max(t + TPB, int((t + l + TPB // 2) // TPB) * TPB))
        if new and new[-1][2] == ps and new[-1][0] + new[-1][1] == t:
            new[-1] = (new[-1][0], end - new[-1][0], ps)
        else:
            new.append((t, end - t, ps))
    return sorted(outside + new)


def apply_parts(parts: dict[str, list], edits: list[dict], measure: int) -> dict[str, list]:
    """역할 → 이벤트 목록(악보 좌표, 마디 1 = 틱 0)에 편집을 순서대로 적용한다."""
    out = {k: [tuple(x) for x in v] for k, v in parts.items()}
    for e in edits or []:
        op = e["op"]
        if op in ("set_chord", "set_tempo", "set_style"):   # set_style 은 반주를 만들 때 (accomp.style_lookup)
            continue
        for role, ev in out.items():
            if role != e["part"] and not role.startswith(e["part"] + " "):
                continue
            if op == "remove_part":
                out[role] = []
            elif op == "clear":
                out[role] = [x for x in ev if not _in_bars(x[0], e, measure)]
            elif op == "transpose":
                out[role] = [(t, l, [p + e["semitones"] for p in ps]) if _in_bars(t, e, measure) else (t, l, ps)
                             for t, l, ps in ev]
            elif op == "simplify":
                import rhythm as R
                out[role] = _simplify(ev, R.bar_start(measure, e["bar"]), R.bar_start(measure, e["bar_end"] + 1))
            elif op in ("set_pitch", "delete_note"):
                i = _nth(ev, e, measure)
                if i is None:
                    continue
                if op == "delete_note":
                    out[role] = ev[:i] + ev[i + 1:]
                    continue
                t, l, ps = ev[i]
                top = max(ps)
                new = parse_pitch(e["pitch"], top) if e.get("pitch") else top + e["semitones"]
                if new is None:
                    continue
                ps2 = sorted({p for p in ps if p != top} | {new}) if len(ps) > 1 else [new]
                out[role] = ev[:i] + [(t, l, ps2)] + ev[i + 1:]
    return out


def apply_chords(segs, edits: list[dict], measure: int, off: int):
    """set_chord: 그 박부터 다음 코드 변화(또는 마디 끝)까지 코드를 바꾼다. segs 는 원래 좌표, off 는 마디 1 의 틱 보정."""
    import chords as ch
    segs = list(segs)
    for e in edits or []:
        if e["op"] != "set_chord":
            continue
        root, quality, name = ch.parse_name(e["chord"])
        import rhythm as R
        start = R.bar_start(measure, e["bar"]) + (e["beat"] - 1) * TPB - off
        end = R.bar_start(measure, e["bar"] + 1) - off
        new = []
        for s in segs:
            s_end = s.tick + s.length
            if s_end <= start or s.tick >= end:          # 밖
                new.append(s)
                continue
            if s.tick < start:                             # 앞부분 남김
                new.append(ch.Segment(s.tick, start - s.tick, s.root, s.quality, s.name))
            if s_end > end:                                # 뒷부분 남김
                new.append(ch.Segment(end, s_end - end, s.root, s.quality, s.name))
        new.append(ch.Segment(start, end - start, root, quality, name))
        segs = sorted(new, key=lambda s: s.tick)
    return segs


def tempo(edits: list[dict], default: int) -> int:
    for e in reversed(edits or []):
        if e["op"] == "set_tempo":
            return e["tempo"]
    return default


def describe(edits: list[dict]) -> list[str]:
    out = []
    for e in edits or []:
        op = e["op"]
        if op == "set_pitch":
            target = e.get("pitch") or f"{e['semitones']:+d}반음"
            out.append(f"{e['bar']}마디 {e['part']} {e['index']}번째 음 → {target}")
        elif op == "delete_note":
            out.append(f"{e['bar']}마디 {e['part']} {e['index']}번째 음 지움")
        elif op == "transpose":
            out.append(f"{e['bar']}~{e['bar_end']}마디 {e['part']} {e['semitones']:+d}반음")
        elif op == "clear":
            out.append(f"{e['bar']}~{e['bar_end']}마디 {e['part']} 쉼")
        elif op == "simplify":
            out.append(f"{e['bar']}~{e['bar_end']}마디 {e['part']} 단순하게")
        elif op == "set_chord":
            out.append(f"{e['bar']}마디 {e['beat']}박 코드 → {e['chord']}")
        elif op == "remove_part":
            out.append(f"{e['part']} 파트 뺌")
        elif op == "set_tempo":
            out.append(f"♩= {e['tempo']}")
        elif op == "set_style":
            ko = {"auto": "곡에 맞춰 자동", "strum": "스트로크", "arpeggio": "아르페지오", "block": "길게 누르는 코드",
                  "boomchick": "쿵짝"}[e["style"]]
            where = f"{e['bar']}~{e['bar_end']}마디 " if e.get("bar") else ""
            out.append(f"{where}반주법 → {ko}")
    return out


# ---------- 파트별 음표 목록 (대화에서 악보를 읽을 때) ------------------------------------------------------------------
def write_parts(path, parts: dict[str, list], segs, key, measure: int, tempo_bpm: int) -> None:
    """<out>_parts.json: 역할별 이벤트(악보 좌표)와 코드. 화면이 이걸 읽어 "12마디에 뭐가 있나"를 글로 만든다."""
    import chords as ch
    data = {
        "tpb": TPB, "measure": int(measure), "tempo": tempo_bpm,
        "parts": {role: [[t, l, ps] for t, l, ps in ev] for role, ev in parts.items() if ev},
        "chords": [[s.tick, s.length, s.label(key.flats)] for s in segs if s.root >= 0 and s.tick >= 0],
        "key": str(key) if not isinstance(key, str) else key,
    }
    if getattr(measure, "compound", False):
        data["meter"] = measure.name     # 6/8 (마디 틱만 보면 3/4 로 읽힌다)
    runs = getattr(measure, "runs", None)
    if runs:                     # 곡 중간 박자표 바뀜: 마디 시작 틱 목록 (화면 score-text.ts 가 마디 번호를 맞춤)
        last = max([t + l for ev in parts.values() for t, l, _ in ev] or [0])
        data["bars"] = measure.starts(last)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    _ = ch
