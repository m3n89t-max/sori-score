"""음에 붙이는 표시 (2026-12-22, 송스크립션 편집 화면 참고): 아티큘레이션과 손가락 번호.

편집 set_mark {part, bar, bar_end, index, note, mark}:
  index 가 있으면 그 마디의 n번째 음(화음이면 note 로 고른 한 음, 없으면 화음 전체),
  index 가 0 이면 bar~bar_end 의 모든 음. mark 는 MARKS 의 하나, "clear" 는 표시를 지운다.

음 목록(t, l, ps)에는 표시 자리가 없다. 그래서 edits.apply_parts 가 수정을 다 넣은 뒤 역할마다 {(틱, 음높이): [표시]} 를
`ACTIVE` 에 남기고, 악보를 쓰는 score.build_part 가 넘겨받은 음 목록과 가장 많이 겹치는 역할의 표시를 붙인다
(피아노는 손을 나눈 뒤라도 같은 (틱, 음높이) 라 찾는다). 같은 순간 같은 음이 다른 파트에도 있어도 그 파트에는 안 붙는다.
"""
from __future__ import annotations

MARKS = ("accent", "staccato", "tenuto", "marcato", "fermata", "harmonic", "slide", "slur",
         "hammer", "pull", "bend", "bend_half", "vibrato", "palm_mute", "finger1", "finger2", "finger3", "finger4", "finger5")
NAMES = {"accent": "악센트", "staccato": "스타카토", "tenuto": "테누토", "marcato": "마르카토", "fermata": "늘임표", "harmonic": "하모닉", "slide": "슬라이드", "slur": "이음줄",
         "hammer": "해머링", "pull": "풀링", "bend": "벤딩(온음)", "bend_half": "벤딩(반음)", "vibrato": "비브라토", "palm_mute": "팜뮤트",
         "finger1": "손가락 1", "finger2": "손가락 2", "finger3": "손가락 3", "finger4": "손가락 4", "finger5": "손가락 5",
         "clear": "표시 지움"}

# 음 위에 적는 기타 주법 글자. MusicXML 의 <hammer-on>·<bend> 는 화면(Verovio)과 PDF(MuseScore)가 서로 다르게 그리거나 빼먹어
# 'Harm.' 처럼 글자로 적는다. RUN: 이어지는 음에 되풀이하지 않고 시작에 한 번만.
TEXTS = {"hammer": "H", "pull": "P", "bend": "↑full", "bend_half": "↑½", "vibrato": "vib.", "palm_mute": "P.M."}
RUN = ("vibrato", "palm_mute")

ACTIVE: dict[str, dict] | None = None      # {역할: {"pairs": {(t, p)}, "marks": {(t, p): [표시]}}}


def collect(parts: dict[str, list], marked: dict[str, dict]) -> None:
    """apply_parts 끝: 역할별 음과 표시를 남긴다. 표시가 하나도 없으면 비운다."""
    global ACTIVE
    if not any(marked.values()):
        ACTIVE = None
        return
    ACTIVE = {}
    for role, ev in parts.items():
        pairs = {(int(t), int(p)) for t, _, ps in ev for p in ps}
        mk = {k: v for k, v in (marked.get(role) or {}).items() if k in pairs and v}
        ACTIVE[role] = {"pairs": pairs, "marks": mk}


def mark(ev, e: dict, measure: int, store: dict) -> None:
    """set_mark 한 건을 store {(t, p): [표시]} 에 넣는다."""
    import edits as E
    if e.get("index"):
        i = E._nth(ev, e, measure)
        if i is None:
            return
        t, _, ps = ev[i]
        targets = [(t, E.pick(ps, e.get("note")))] if e.get("note") else [(t, p) for p in ps]
    else:
        targets = [(t, p) for t, _, ps in ev if E._in_bars(t, e, measure) for p in ps]
    for t, p in targets:
        cur = store.setdefault((int(t), int(p)), [])
        m = e["mark"]
        if m == "clear":
            cur.clear()
        elif m.startswith("finger"):
            cur[:] = [x for x in cur if not x.startswith("finger")] + [m]
        elif m in cur:
            cur.remove(m)            # 같은 표시를 다시 누르면 지운다
        else:
            cur.append(m)


def write_texts(part) -> None:
    """주법 글자(H·P·↑full·vib.·P.M.)를 그 순간에 한 번만 적는다. 기타 한 대는 한 화음이 두 성부로 나뉘어도 글자는 하나."""
    from music21 import expressions, stream
    at: dict[float, list] = {}
    for n in part.recurse().notes:
        have = n.editorial.pop("sori_text", ())
        if n.tie is None or n.tie.type == "start":
            at.setdefault(round(float(n.getOffsetInHierarchy(part)), 4), []).append((n, have))
    last: dict = {}                       # 성부마다 바로 앞 음의 표시 (팜뮤트한 반주 사이에 선율만 치는 음이 끼어도 이어진 것으로)
    for _, ns in sorted(at.items()):
        now: set[str] = set()
        running = set().union(*last.values()) if last else set()
        for n, have in ns:
            v = n.getContextByClass(stream.Voice)
            last[str(v.id) if v is not None else None] = set(have)
            for m in have:
                if m not in now and not (m in RUN and m in running) and n.activeSite is not None:
                    x = expressions.TextExpression(TEXTS[m])
                    x.placement = "above"
                    n.activeSite.insert(n.offset, x)
                now.add(m)


def connect(part) -> int:
    """슬라이드·이음줄 표시가 붙은 음을 같은 성부의 다음 음과 잇는다 (score.write_xml 이 쓰기 직전에). 슬라이드 선은 홑음끼리만
    (legato.mark 와 같은 까닭), 화음이 끼면 이음줄. 붙임줄로 이어진 뒷조각은 건너뛴다. 이은 수."""
    from music21 import chord, expressions, spanner, stream
    write_texts(part)
    groups: dict = {}
    for n in part.recurse().notes:
        v = n.getContextByClass(stream.Voice)
        groups.setdefault(id(v) if v is not None else None, []).append(n)
    done = 0
    cont = lambda n: n.tie is not None and n.tie.type in ("stop", "continue")
    diamond = lambda n: any(getattr(x, "notehead", None) == "diamond" for x in (n.notes if isinstance(n, chord.Chord) else [n]))
    for ns in groups.values():
        ns.sort(key=lambda n: float(n.getOffsetInHierarchy(part)))
        for i, n in enumerate(ns):          # 하모닉이 시작되는 음 위에 "Harm." (TAB 의 손대는 프렛은 MuseScore 가 실음과 안 맞는다며
            if diamond(n) and not cont(n) and (i == 0 or not diamond(ns[i - 1])):   # 다시 매겨 적을 수 없다)
                home = n.activeSite                  # 음에 붙인 글자는 music21 이 쓰지 않아 그 마디(성부)에 넣는다
                if home is not None and not any(isinstance(e, expressions.TextExpression) and e.content == "Harm."
                                                and e.offset == n.offset for e in home.getElementsByClass(expressions.TextExpression)):
                    home.insert(n.offset, expressions.TextExpression("Harm."))
        for i, n in enumerate(ns):
            kind = n.editorial.pop("sori_link", None)
            if not kind or cont(n):
                continue
            nxt = next((m for m in ns[i + 1:] if not cont(m)), None)
            if nxt is None:
                continue
            if kind == "slide" and not isinstance(n, chord.Chord) and not isinstance(nxt, chord.Chord):
                sp = spanner.Glissando(n, nxt)
                sp.lineType, sp.slideType = "solid", "continuous"
            else:
                sp = spanner.Slur(n, nxt)
            part.insert(0, sp)
            done += 1
    return done


def for_events(events) -> dict[tuple[int, int], list[str]]:
    """build_part 가 받은 음 목록에 붙일 표시: 가장 많이 겹치는 역할의 것."""
    if not ACTIVE or not events:
        return {}
    pairs = {(int(t), int(p)) for t, _, ps in events for p in (ps if isinstance(ps, (list, tuple)) else [ps])}
    best, n = None, 0
    for role, d in ACTIVE.items():
        k = len(pairs & d["pairs"])
        if k > n:
            best, n = role, k
    if best is None or n < 0.6 * len(pairs):
        return {}
    return {k: v for k, v in ACTIVE[best]["marks"].items() if k in pairs}


def attach(obj, t: int, ps, found: dict) -> None:
    """music21 음표·화음에 표시를 붙인다. 화음은 아티큘레이션은 화음에, 손가락 번호는 그 음에."""
    if not found:
        return
    from music21 import articulations as A, expressions as X
    kinds = {"accent": A.Accent, "staccato": A.Staccato, "tenuto": A.Tenuto, "marcato": A.StrongAccent}
    seen: set[str] = set()
    notes = list(getattr(obj, "notes", [])) or [obj]
    for p in ps:
        for m in found.get((int(t), int(p)), []):
            if m.startswith("finger"):
                target = next((n for n in notes if getattr(n.pitch, "midi", None) == p), obj)
                target.articulations.append(A.Fingering(int(m[-1])))
            elif m in ("slide", "slur"):   # 다음 음까지 선·이음줄: 마디로 나눈 뒤 connect 가 잇는다
                obj.editorial["sori_link"] = m
            elif m in TEXTS:             # 해머링·풀링은 다음 음까지 이음줄도
                if m not in seen:
                    seen.add(m)
                    obj.editorial["sori_text"] = [*obj.editorial.get("sori_text", []), m]
                if m in ("hammer", "pull"):
                    obj.editorial["sori_link"] = "slur"
            elif m == "harmonic":    # 기타 하모닉 (2026-12-22, '살아있다는 느낌' 72~74마디): 마름모 음머리만.
                # MusicXML <harmonic> 은 MuseScore 가 동그라미를 덧붙이고 TAB 의 줄·프렛(손을 대는 프렛)을 무시해 쓰지 않는다
                target = next((n for n in notes if getattr(n.pitch, "midi", None) == p), obj)
                target.notehead = "diamond"
            elif m not in seen:
                seen.add(m)
                if m == "fermata":
                    obj.expressions.append(X.Fermata())
                else:
                    obj.articulations.append(kinds[m]())
