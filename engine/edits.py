"""악보 부분 수정 (3-3): 대화로 "12마디 멜로디 두 번째 음을 라로" 같은 요청을 받아 편곡 결과에 적용한다.

편집 목록은 작업에 누적 저장되고, 다시 만들 때마다 박자 정리 뒤·기보 전에 적용된다.
파트는 역할 이름: melody(보컬·멜로디), accomp(기타·반주), bass, harmony, drums. 마디 번호는 악보에 보이는 번호(1부터).

op            필요한 값
  set_pitch   part, bar, index(그 마디 안 n번째 음, 1부터), pitch("A4" / "A"·"라" = 원래 음에 가장 가까운 옥타브) 또는 semitones
              note(선택, MIDI 번호) = 화음 안에서 바꿀 음. 없으면 맨 윗음
  delete_note part, bar, index, note(선택) = 화음에서 그 음만 지움. 없으면 그 자리 음 전부
  add_note    part, bar, beat(1부터, 소수 가능), pitch("A4"), length(박)  → 같은 때 시작하는 음이 있으면 화음에 더함
  set_length  part, bar, index, length(박)  → 다음 음을 넘지 않게
  transpose   part, bar, bar_end, semitones   (한 옥타브 위 = 12)
  clear       part, bar, bar_end              (쉼표로)
  simplify    part, bar, bar_end              (그 구간을 4분음표 격자로, 같은 음은 합침)
  set_chord   bar, beat(1부터), chord("Am", "G7"…)  → 코드 진행을 바꿈 (코드 이름, 쉬운 버전 반주·베이스에 반영)
  remove_part part
  set_tempo   tempo
  write_bars  part, bar, bar_end, notes([[첫 마디 시작부터 틱, 길이 틱, [MIDI 번호…]], …])  → 그 마디들을 이 음으로 다시 씀
              (작업실 "직접 편집": 끌어 옮기기·붙여넣기·화음·반주 모양을 화면이 계산해 결과만 보낸다)
  heard       bar, bar_end, parts({채보 결과의 파트: 음 목록}), drop, beats, added, removed, moved  → 원음을 다시 듣고 고친 마디
              (relisten.py 가 만든다. 채보 결과에 먼저 적용되므로 어느 편성에나 이어진다)
  transpose_song semitones  → 곡 전체 조옮김 (코드·조표 포함, 드럼 제외). 새 조로 다시 편곡한다 (split_song)
  set_mark    part, bar, bar_end, index(0 = 구간의 모든 음), note, mark(marks.MARKS·clear)  → 악센트·스타카토·손가락 번호 (marks.py)
  set_tuning  tuning(standard·drop_d·drop_dg·half_down·drop_c·dadgad·open_g·open_d)  → 기타 조율 (TAB·GP5 의 줄·프렛, fretted.py)
  set_style   part(accomp), style(strum·arpeggio·block·boomchick·auto), bar·bar_end(없으면 곡 전체)  → 반주법 (accomp.py)
"""
from __future__ import annotations

import json
import re
from pathlib import Path

TPB = 960
OPS = ("set_pitch", "delete_note", "transpose", "clear", "simplify", "set_chord", "remove_part", "set_tempo", "set_style",
       "add_note", "set_length", "write_bars", "transpose_song", "heard", "set_tuning", "set_mark")
SONG_OPS = ("heard", "transpose_song", "set_tempo", "set_chord", "set_style", "set_tuning")     # 다른 편성으로 다시 편곡할 때도 따라가는 수정 (음 하나하나가 아닌 것)
NO_PART = ("set_chord", "set_tempo", "transpose_song", "heard", "set_tuning")
HEARD_PARTS = ("melody", "piano", "bass", "guitar_easy", "guitar_faithful")      # heard: 채보 결과(analysis)의 파트
MAX_SHIFT = 11              # 조옮김 한 번에 반음 수 (옥타브는 파트별 transpose 로)
MAX_LENGTH = 16             # 음 길이 상한 (박)
MAX_WRITE = 2000            # write_bars 한 번에 음(이벤트) 수
MIN_TICKS = TPB // 8        # write_bars 음 길이 하한 (32분음표)
STYLES = ("auto", "strum", "arpeggio", "block", "boomchick")   # accomp.STYLES
PARTS = ("melody", "accomp", "piano", "bass", "harmony", "drums")
MAX_EDITS = 1000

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


def _midi(v) -> int:
    n = int(v)
    if not 12 <= n <= 120:
        raise ValueError(f"음 높이가 범위를 벗어났습니다: {n}")
    return n


def _notes(notes) -> list[list]:
    """write_bars 의 음 목록 검사: [시작 틱, 길이 틱, [MIDI…]], 시작 순서로."""
    if not isinstance(notes, list) or len(notes) > MAX_WRITE:
        raise ValueError(f"notes 는 목록({MAX_WRITE}개 이하)이어야 합니다")
    out = []
    for n in notes:
        if not isinstance(n, (list, tuple)) or len(n) != 3 or not isinstance(n[2], list) or not 1 <= len(n[2]) <= 12:
            raise ValueError("notes 는 [시작, 길이, [음…]] 의 목록")
        t, l = int(n[0]), int(n[1])
        if t < 0 or not MIN_TICKS <= l <= MAX_LENGTH * TPB:
            raise ValueError(f"notes 의 시작·길이가 범위를 벗어났습니다: {t}, {l}")
        out.append([t, l, sorted({_midi(p) for p in n[2]})])
    return sorted(out, key=lambda x: x[0])


def _heard(e: dict) -> dict:
    """heard 검사: 화면이 되돌리기·다시 편곡 때 그대로 돌려보낸다."""
    import relisten
    bar, end = int(e.get("bar") or 0), int(e.get("bar_end") or e.get("bar") or 0)
    parts, drop, beats = e.get("parts"), e.get("drop") or {}, e.get("beats") or []
    if not 1 <= bar <= end <= 2000 or end - bar >= relisten.MAX_BARS:
        raise ValueError("heard 의 마디 범위가 올바르지 않습니다")
    if not isinstance(parts, dict) or not isinstance(drop, dict) or not {*parts, *drop} <= set(HEARD_PARTS):
        raise ValueError(f"heard 의 parts 는 {HEARD_PARTS} 중에서")
    if not isinstance(beats, list) or len(beats) > 200:
        raise ValueError("heard 의 beats 가 올바르지 않습니다")
    c = {"op": "heard", "bar": bar, "bar_end": end, "parts": {k: _notes(v) for k, v in parts.items()},
         "added": max(0, int(e.get("added") or 0)), "removed": max(0, int(e.get("removed") or 0)),
         "moved": max(0, int(e.get("moved") or 0))}
    if drop:
        c["drop"] = {k: [[int(t), _midi(p)] for t, p in v[:100]] for k, v in drop.items()}
    if beats:
        c["beats"] = [[int(k), float(s)] for k, s in beats]
    return c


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
        if op == "heard":
            out.append(_heard(e))
            continue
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
        if op == "set_mark":
            import marks as MK
            base = str(e.get("part") or "").partition(" ")[0]
            if base not in PARTS or base == "drums":
                raise ValueError(f"set_mark 의 part 는 {PARTS[:-1]} 중 하나 (받은 값: {e.get('part')})")
            if e.get("mark") not in (*MK.MARKS, "clear"):
                raise ValueError(f"mark 는 {MK.MARKS} 또는 clear (받은 값: {e.get('mark')})")
            bar = int(e.get("bar") or 0)
            if bar < 1 or bar > 2000:
                raise ValueError("bar 는 1 이상의 마디 번호")
            c.update(part=e["part"], bar=bar, bar_end=max(bar, int(e.get("bar_end") or bar)), index=max(0, int(e.get("index") or 0)),
                     mark=e["mark"])
            if e.get("note"):
                c["note"] = _midi(e["note"])
            out.append(c)
            continue
        if op == "set_tuning":
            import fretted
            if e.get("tuning") not in fretted.GUITAR_TUNINGS:
                raise ValueError(f"tuning 은 {tuple(fretted.GUITAR_TUNINGS)} 중 하나 (받은 값: {e.get('tuning')})")
            out.append({**c, "tuning": e["tuning"]})
            continue
        if op == "transpose_song":
            n = int(e.get("semitones") or 0)
            if n == 0 or abs(n) > MAX_SHIFT:
                raise ValueError(f"transpose_song 의 semitones 는 -{MAX_SHIFT}~{MAX_SHIFT} (0 제외)")
            out.append({**c, "semitones": n})
            continue
        if op not in NO_PART:
            base, _, num = str(e.get("part") or "").partition(" ")        # "accomp 2" = 둘째 반주만, "accomp 1" = 첫 반주만
            if base not in PARTS or (num and not re.fullmatch(r"[1-9]", num)):
                raise ValueError(f"part 는 {PARTS} 중 하나 (받은 값: {e.get('part')})")
            c["part"] = e["part"]
        if op in ("set_pitch", "delete_note", "transpose", "clear", "simplify", "set_chord", "add_note", "set_length", "write_bars"):
            bar = int(e.get("bar") or 0)
            if bar < 1 or bar > 2000:
                raise ValueError("bar 는 1 이상의 마디 번호")
            c["bar"] = bar
        if op in ("transpose", "clear", "simplify", "write_bars"):
            c["bar_end"] = max(bar, int(e.get("bar_end") or bar))
        if op in ("set_pitch", "delete_note", "set_length"):
            idx = int(e.get("index") or 0)
            if idx < 1:
                raise ValueError("index 는 1부터 (마디 안 몇 번째 음)")
            c["index"] = idx
        if op in ("set_pitch", "delete_note") and e.get("note"):
            c["note"] = _midi(e["note"])
        if op in ("add_note", "set_length"):
            length = round(float(e.get("length") or 0) * 4) / 4        # 16분음표 단위
            if not 0.25 <= length <= MAX_LENGTH:
                raise ValueError(f"length 는 0.25~{MAX_LENGTH} 박")
            c["length"] = length
        if op == "write_bars":
            c["notes"] = _notes(e.get("notes"))
        if op == "add_note":
            if base == "drums":
                raise ValueError("드럼에는 음을 더할 수 없습니다")
            pitch = str(e.get("pitch") or "").strip()
            p = parse_pitch(pitch)
            if p is None:
                raise ValueError(f"음 이름을 읽지 못했습니다: {pitch}")
            _midi(p)
            beat = round(float(e.get("beat") or 1) * 4) / 4
            if not 1 <= beat < 33:
                raise ValueError("beat 는 1 이상")
            c["pitch"], c["beat"] = pitch, beat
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


# ---------- 곡 전체 조옮김 -----------------------------------------------------------------------------------------
def shift_name(name: str, n: int) -> str:
    """코드·음 이름을 n 반음 옮긴다: 'Am7/G' +2 -> 'Bm7/A'. 철자(#·b)는 악보에 쓸 때 조에 맞춘다 (chords.spell_name)."""
    def move(m):
        pc = _EN[m.group(1)] + {"#": 1, "b": -1}.get(m.group(2), 0)
        return NAMES[(pc + n) % 12]
    head, sep, bass = name.partition("/")
    note = r"^([A-G])([#b]?)"
    return re.sub(note, move, head) + (sep + re.sub(note, move, bass) if sep else "")


def split_song(edits: list[dict] | None) -> tuple[int, list[dict]]:
    """수정 목록 → (곡 전체를 옮길 반음 수, 옮긴 뒤의 악보에 적용할 나머지 수정).
    조옮김은 채보 결과를 먼저 옮기고 새 조로 편곡하므로, 그 전에 한 수정의 음 이름·코드는 함께 옮겨 적는다."""
    total, out = 0, []
    for e in reversed(edits or []):
        if e["op"] == "transpose_song":
            total += e["semitones"]
            continue
        if total:
            e = dict(e)
            if e["op"] == "set_chord":
                e["chord"] = shift_name(e["chord"], total)
            if e.get("pitch"):
                old = parse_pitch(e["pitch"])
                if _NOTE_RE.match(e["pitch"]).group(3) is None:      # 옥타브 없는 이름("라")은 이름만
                    e["pitch"] = NAMES[(old + total) % 12]
                elif e.get("note"):                                  # 새 조에서 옥타브가 달라져도 맞게 간격으로
                    e["pitch"], e["semitones"] = "", old - e["note"]
                else:
                    e["pitch"] = f"{NAMES[(old + total) % 12]}{(old + total) // 12 - 1}"
            if e.get("note"):
                e["note"] += total
            if e["op"] == "write_bars" and not e["part"].startswith("drums"):
                e["notes"] = [[t, l, [p + total for p in ps]] for t, l, ps in e["notes"]]
        out.append(e)
    return total, out[::-1]


def shift_analysis(an: dict, n: int) -> dict:
    """채보 결과(analysis)를 n 반음 옮긴 사본. 드럼·박자는 그대로, 악기 음역 아래로 내려간 기타·베이스 음은 한 옥타브 위로."""
    if not n:
        return an

    def line(ev, low: int):
        out = []
        for t, l, ps in ev:
            moved = {p + n for p in ps}
            out.append([t, l, sorted({p + 12 if p < low else p for p in moved})])
        return out
    an = dict(an)
    an["melody"] = line(an["melody"], 0)
    an["piano"] = line(an.get("piano") or [], 21)
    an["bass"] = line(an["bass"], 24)
    an["guitar"] = {k: line(v, 40) for k, v in an["guitar"].items()}
    if an.get("piano_left"):
        an["piano_left"] = [[t, p + n + (12 if p + n < 21 else 0)] for t, p in an["piano_left"]]
    an["chords"] = [[c[0], c[1], (c[2] + n) % 12 if c[2] >= 0 else c[2], c[3], *([shift_name(c[4], n)] if len(c) > 4 else [])]
                    for c in an["chords"]]
    an["key"] = [(int(an["key"][0]) + n) % 12, an["key"][1]]
    return an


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


def hits(role: str, part: str) -> bool:
    """수정이 이 역할에 걸리나. "accomp" = 반주 모두, "accomp 2" = 둘째만, "accomp 1" = 첫째(이름은 "accomp")만."""
    return role == part or role.startswith(part + " ") or part == role + " 1"


def pick(ps, note: int | None) -> int:
    """화음에서 고칠 음: note 가 있으면 그 음(없으면 같은 이름의 음), 아니면 맨 윗음."""
    if note is None or not ps:
        return max(ps)
    same = [p for p in ps if p % 12 == note % 12]
    return note if note in ps else min(same, key=lambda p: abs(p - note)) if same else min(ps, key=lambda p: abs(p - note))


def _add(ev, e: dict, measure: int, poly: bool):
    """음 하나 더하기. 같은 때 시작하는 음이 있으면 그 화음에, 아니면 새로. 한 줄 파트는 앞뒤 음과 겹치지 않게 자른다."""
    import rhythm as R
    t = R.bar_start(measure, e["bar"]) + int(round((e["beat"] - 1) * TPB))
    if t >= R.bar_start(measure, e["bar"] + 1):
        return ev
    p, length = parse_pitch(e["pitch"]), int(e["length"] * TPB)
    for i, (s, l, ps) in enumerate(ev):
        if s == t:
            return ev[:i] + [(s, l, sorted({*ps, p}))] + ev[i + 1:]
    if not poly:
        ev = [(s, t - s, ps) if s < t < s + l else (s, l, ps) for s, l, ps in ev]
        nxt = min((x[0] for x in ev if x[0] > t), default=None)
        if nxt is not None:
            length = min(length, nxt - t)
    return sorted(ev + [(t, length, [p])], key=lambda x: x[0])


def overlapping(ev) -> bool:
    """앞 음이 울리는 동안 다음 음이 시작하는 파트인가 (두 손 피아노처럼). 아니면 한 줄로 다룬다."""
    return any(a[0] + a[1] > b[0] for a, b in zip(ev, ev[1:]))


def _write(ev, e: dict, measure: int, poly: bool):
    """그 마디들에서 시작하는 음을 notes 로 바꾼다. 한 줄 파트는 앞뒤 음과 겹치지 않게 자른다."""
    import rhythm as R
    lo, hi = R.bar_start(measure, e["bar"]), R.bar_start(measure, e["bar_end"] + 1)
    new = [(lo + t, l, list(ps)) for t, l, ps in e["notes"] if lo + t < hi]
    out = sorted([x for x in ev if not lo <= x[0] < hi] + new, key=lambda x: x[0])
    if poly:
        return out
    flat: list[tuple] = []
    for t, l, ps in out:
        if flat and t - flat[-1][0] < MIN_TICKS:                 # 거의 같은 때 시작 = 한 화음
            s, sl, sps = flat[-1]
            flat[-1] = (s, max(sl, l), sorted({*sps, *ps}))
            continue
        if flat and flat[-1][0] + flat[-1][1] > t:
            flat[-1] = (flat[-1][0], t - flat[-1][0], flat[-1][2])
        flat.append((t, l, ps))
    return flat


def apply_parts(parts: dict[str, list], edits: list[dict], measure: int) -> dict[str, list]:
    """역할 → 이벤트 목록(악보 좌표, 마디 1 = 틱 0)에 편집을 순서대로 적용한다."""
    import levels
    import marks as MK
    out = {k: [tuple(x) for x in v] for k, v in levels.thin(parts, measure).items()}   # 중급·입문: 수정 전에 덜어 낸다
    marked: dict[str, dict] = {}
    for e in edits or []:
        op = e["op"]
        if op == "set_mark":                     # 표시는 음을 바꾸지 않는다: 악보를 쓸 때 붙인다 (marks.py)
            for role, ev in out.items():
                if hits(role, e["part"]):
                    MK.mark(ev, e, measure, marked.setdefault(role, {}))
            continue
        if op in NO_PART or op == "set_style":   # set_style 은 반주를 만들 때 (accomp.style_lookup), 조옮김은 split_song
            continue
        for role, ev in out.items():
            if not hits(role, e["part"]):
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
            elif op == "add_note":
                out[role] = _add(ev, e, measure, poly=role.startswith("piano") or overlapping(ev))
            elif op == "write_bars":
                out[role] = _write(ev, e, measure, poly=role.startswith("piano") or overlapping(ev))
            elif op in ("set_pitch", "delete_note", "set_length"):
                i = _nth(ev, e, measure)
                if i is None:
                    continue
                t, l, ps = ev[i]
                if op == "set_length":
                    nxt = min((x[0] for x in ev if x[0] > t), default=None)
                    new_l = int(e["length"] * TPB)
                    if nxt is not None and not role.startswith("piano") and not overlapping(ev):      # 한 줄 파트는 다음 음까지만
                        new_l = min(new_l, nxt - t)
                    out[role] = ev[:i] + [(t, max(new_l, TPB // 4), ps)] + ev[i + 1:]
                    continue
                top = pick(ps, e.get("note"))
                if op == "delete_note":
                    rest = [p for p in ps if p != top] if e.get("note") else []
                    out[role] = ev[:i] + ([(t, l, rest)] if rest else []) + ev[i + 1:]
                    continue
                new = parse_pitch(e["pitch"], top) if e.get("pitch") else top + e["semitones"]
                if new is None:
                    continue
                ps2 = sorted({p for p in ps if p != top} | {new}) if len(ps) > 1 else [new]
                out[role] = ev[:i] + [(t, l, ps2)] + ev[i + 1:]
    MK.collect(out, marked)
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


def tuning(edits: list[dict] | None, heard: str | None = None) -> str:
    """고른 기타 조율 (마지막 set_tuning, 없으면 채보하며 들은 조율(solo.tuning), 그것도 없으면 표준)."""
    return next((e["tuning"] for e in reversed(edits or []) if e.get("op") == "set_tuning"), heard or "standard")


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
        elif op == "heard":
            where = f"{e['bar']}~{e['bar_end']}마디" if e["bar_end"] > e["bar"] else f"{e['bar']}마디"
            out.append(f"{where} 원음을 다시 듣고 고침 (더한 음 {e['added']}, 뺀 음 {e['removed']}, 자리 옮긴 음 {e['moved']})")
        elif op == "transpose_song":
            out.append(f"곡 전체 {e['semitones']:+d}반음 조옮김")
        elif op == "add_note":
            out.append(f"{e['bar']}마디 {e['beat']:g}박 {e['part']} {e['pitch']} 더함")
        elif op == "set_length":
            out.append(f"{e['bar']}마디 {e['part']} {e['index']}번째 음 길이 {e['length']:g}박")
        elif op == "write_bars":
            out.append(f"{e['bar']}~{e['bar_end']}마디 {e['part']} 직접 편집")
        elif op == "set_mark":
            import marks as MK
            what = f"{e['index']}번째 음" if e.get("index") else "모든 음"
            end = e.get("bar_end") or e["bar"]
            where = f"{e['bar']}~{end}마디" if end > e["bar"] and not e.get("index") else f"{e['bar']}마디"
            out.append(f"{where} {e['part']} {what} {MK.NAMES[e['mark']]}")
        elif op == "set_tuning":
            import fretted
            out.append(f"기타 조율 → {fretted.TUNING_NAMES[e['tuning']]}")
        elif op == "set_style":
            ko = {"auto": "곡에 맞춰 자동", "strum": "스트로크", "arpeggio": "아르페지오", "block": "길게 누르는 코드",
                  "boomchick": "쿵짝"}[e["style"]]
            where = f"{e['bar']}~{e['bar_end']}마디 " if e.get("bar") else ""
            out.append(f"{where}반주법 → {ko}")
    return out


# ---------- 파트별 음표 목록 (대화에서 악보를 읽을 때) ------------------------------------------------------------------
def write_parts(path, parts: dict[str, list], segs, key, measure: int, tempo_bpm: int, sounding: dict | None = None) -> None:
    """<out>_parts.json: 역할별 이벤트(악보 좌표)와 코드. 화면이 이걸 읽어 "12마디에 뭐가 있나"를 글로 만든다.
    sounding: 적힌 높이와 소리 높이가 다른 역할({"melody": -12} = 높은음자리표 아래 8, 남자 노래) — 화면이 소리 낼 때 더한다."""
    import chords as ch
    data = {
        "tpb": TPB, "measure": int(measure), "tempo": tempo_bpm,
        "parts": {role: [[t, l, ps] for t, l, ps in ev] for role, ev in parts.items() if ev},
        "chords": [[s.tick, s.length, ch.spell_name(s.label(key.flats), key.flats)] for s in segs if s.root >= 0 and s.tick >= 0],
        "key": str(key) if not isinstance(key, str) else key,
    }
    if sounding:
        data["sounding"] = sounding
    if getattr(measure, "compound", False):
        data["meter"] = measure.name     # 6/8 (마디 틱만 보면 3/4 로 읽힌다)
    runs = getattr(measure, "runs", None)
    if runs:                     # 곡 중간 박자표 바뀜: 마디 시작 틱 목록 (화면 score-text.ts 가 마디 번호를 맞춤)
        last = max([t + l for ev in parts.values() for t, l, _ in ev] or [0])
        data["bars"] = measure.starts(last)
    Path(path).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    _ = ch


def note_shift(path, n: int) -> None:
    """parts.json 에 조옮김한 반음 수를 적는다 (화면이 원음과 견줘 들을 때 되돌려 소리 낸다)."""
    if not path:
        return
    p = Path(path)
    p.write_text(json.dumps({**json.loads(p.read_text(encoding="utf-8")), "transpose": n}, ensure_ascii=False,
                            separators=(",", ":")), encoding="utf-8")


def timeline(an: dict) -> list[list[float]]:
    """악보 박마다 [악보 틱, 원음에서의 초] — 원음 파형 위에 마디를 그리고 함께 들을 때.
    악보 파일에서 옮긴 곡은 원음이 없으므로 빈 목록 (영상 악보 + 소리로 합친 곡은 merge 가 남긴 대응표)."""
    import rhythm as R
    if an.get("origin") == "sheet":
        return [[int(t), float(s)] for t, s in (an.get("merged") or {}).get("time_map") or []]
    g, off = an["grid"], R.bar_offset(an)
    return [[int((i - g["origin"]) * TPB + off), round(float(b), 3)] for i, b in enumerate(g["beats"])]
