"""올린 악보 그대로 (3-12): MusicXML 이나 PDF·사진에서 읽은 악보(Audiveris)를 파트·보표·음표 그대로 내보낸다.

analysis.json 의 역할(멜로디·반주·베이스)로 옮기면 중주 악보의 여러 파트가 한 덩어리가 되어 원래 악보로 돌아갈 수 없다
(사용자 곡 '제비꽃' 기타 4중주 PDF: 네 파트를 합쳐 새로 편곡한 악보가 나옴). 그래서 읽은 MusicXML 을 analysis.json 의
"written_xml" 에 남겨 두고, 총보 · 원곡 충실이거나 부탁한 중주 수가 악보의 파트 수와 같으면 이 길로 간다(wanted).
다른 편성·쉬운 버전은 지금처럼 역할로 편곡한다. 코드 이름은 악보에 적힌 것만 둔다.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path

TPB = 960
COUNT = {"duet": 2, "trio": 3, "quartet": 4}
ROMAN = ("I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X")
_NO_NAME = re.compile(r"^(voice|voice oohs|piano|part[ _-]?\d*|p\d+|music21.*)?$", re.I)   # 이름을 못 읽었을 때 붙는 기본 이름
GUITAR_LOW = 52             # 기타 악보(소리보다 한 옥타브 높게 적음)의 가장 낮은 음 = 적힌 E3


def read_xml(path: str | Path) -> str:
    """.musicxml/.xml/.mxl -> MusicXML 글. (.mxl 은 zip: META-INF 가 가리키는 파일)"""
    path = Path(path)
    if path.suffix.lower() != ".mxl":
        raw = path.read_bytes()
        return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig")
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if n.lower().endswith((".xml", ".musicxml")) and not n.startswith("META-INF")]
        try:
            root = re.search(r'full-path="([^"]+)"', z.read("META-INF/container.xml").decode("utf-8")).group(1)
        except (KeyError, AttributeError):
            root = names[0]
        text = z.read(root if root in names else names[0]).decode("utf-8-sig")
        if "<score-" not in text:                         # 여러 곡 묶음(opus)의 차례 파일: 그 안에서 가장 긴 악보
            text = max((z.read(n).decode("utf-8-sig") for n in names), key=lambda x: x.count("<note") if "<score-" in x else -1)
        return text


def parse(xml: str):
    """-> music21 Score. 여러 악장(Opus)이면 첫 악장이 아니라 파트 수가 같은 것끼리 이어 붙이지 않고 가장 긴 것."""
    from music21 import converter, stream
    s = converter.parse(xml, format="musicxml", forceSource=True)
    if isinstance(s, stream.Opus):
        s = max(s.scores, key=lambda x: len(x.recurse().notes))
    return s


def n_parts(an: dict) -> int:
    return int(an.get("written_parts") or 0)


def wanted(an: dict, arrangement: str, level: str) -> bool:
    if not an.get("written_xml") or level != "faithful":
        return False
    return arrangement == "score" or COUNT.get(arrangement) == n_parts(an)


def role_names(n: int) -> list[str]:
    """보표 순서 → 부분 수정(edits.py)에서 부르는 역할 이름. 4중주는 새로 편곡한 4중주와 같다."""
    few = {1: ["accomp"], 2: ["melody", "accomp"], 3: ["melody", "harmony", "bass"], 4: ["melody", "harmony", "accomp", "bass"]}
    return few.get(n) or ["melody", *(f"harmony {i}" for i in range(1, n - 1)), "bass"]


def _measures(part) -> list:
    from music21 import stream
    return list(part.getElementsByClass(stream.Measure))


def _items(m):
    """마디 안 (시작 박, 음표, 담긴 곳) — 성부가 나뉘어 있어도 시간 순서로. 꾸밈음은 뺀다."""
    from music21 import harmony
    out = []
    for box in (list(m.voices) or [m]):
        for n in box.notes:
            if not isinstance(n, harmony.ChordSymbol) and n.quarterLength > 0:
                out.append((float(n.offset), n, box))
    return sorted(out, key=lambda x: x[0])


def _pitches(n) -> list[int]:
    return sorted(p.midi for p in getattr(n, "pitches", ()))


def _events(part, starts, preserve: bool = False) -> list:
    """(틱, 길이, [음]) — 마디 안에서 같은 때 시작한 음은 하나로."""
    by: dict[int, list] = {}
    if preserve:
        try:
            part = part.stripTies(inPlace=False)
        except Exception:  # noqa: BLE001 — keep readable heads if a tie is malformed
            pass
        groups = {}
        for m, s0 in zip(_measures(part), starts):
            for o, n, _ in _items(m):
                ps = _pitches(n)
                if ps and not (n.tie is not None and n.tie.type in ("stop", "continue")):
                    key = s0 + int(round(o * TPB)), int(round(float(n.quarterLength) * TPB))
                    groups.setdefault(key, set()).update(ps)
        return [(t, length, sorted(ps)) for (t, length), ps in sorted(groups.items())]
    for m, s0 in zip(_measures(part), starts):
        for o, n, _ in _items(m):
            ps = _pitches(n)
            if not ps or (n.tie is not None and n.tie.type in ("stop", "continue")):
                continue
            t = s0 + int(round(o * TPB))
            cur = by.setdefault(t, [0, set()])
            cur[0] = max(cur[0], int(round(float(n.quarterLength) * TPB)))
            cur[1] |= set(ps)
    return [(t, l, sorted(ps)) for t, (l, ps) in sorted(by.items())]


def _rest(n, box) -> None:
    from music21 import note
    r = note.Rest()
    r.duration = n.duration
    box.replace(n, r)


def _set_note(n, old: int, new: int) -> None:
    next(p for p in n.pitches if p.midi == old).midi = new
    n.tie = None


def _apply(part, role: str, e: dict) -> None:
    """부분 수정 하나를 음표에 바로. 마디는 악보 순서(1부터)."""
    import edits as E
    ms = _measures(part)
    lo, hi = e.get("bar", 1), e.get("bar_end", e.get("bar", 1))
    for m in ms[lo - 1:hi]:
        items = _items(m)
        if e["op"] == "clear":
            for _, n, box in items:
                _rest(n, box)
        elif e["op"] == "transpose":
            for _, n, _box in items:
                n.transpose(e["semitones"], inPlace=True)
        elif e["op"] in ("set_pitch", "delete_note"):
            heads = [x for x in items if x[1].tie is None or x[1].tie.type == "start"]   # parts.json 과 같은 순서
            onsets = sorted({o for o, _, _ in heads})
            if e["index"] > len(onsets):
                continue
            here = [x for x in heads if x[0] == onsets[e["index"] - 1]]
            here = [x for x in here if _pitches(x[1])] or here
            if e["op"] == "delete_note" and not e.get("note"):
                for _, n, box in here:
                    _rest(n, box)
                continue
            every = [p for _, n, _box in here for p in _pitches(n)]
            if not every:
                continue
            top = E.pick(every, e.get("note"))                   # 화음 안의 그 음 (없으면 맨 윗음)
            _, n, box = next(x for x in here if top in _pitches(x[1]))
            if e["op"] == "delete_note":
                if len(_pitches(n)) == 1:
                    _rest(n, box)
                else:
                    n.remove(next(p for p in n.pitches if p.midi == top))
                continue
            new = E.parse_pitch(e["pitch"], top) if e.get("pitch") else top + e["semitones"]
            if new is not None:
                _set_note(n, top, new)


def _set_chord(score, e: dict) -> None:
    from music21 import harmony
    ms = _measures(score.parts[0])
    if e["bar"] > len(ms):
        return
    m, at = ms[e["bar"] - 1], float(e["beat"] - 1)
    for c in list(m.recurse().getElementsByClass(harmony.ChordSymbol)):
        if abs(float(c.getOffsetInHierarchy(m)) - at) < 0.01:
            c.activeSite.remove(c)
    import chords as ch
    name = ch.parse_name(e["chord"])[2]
    m.insert(at, harmony.ChordSymbol(re.sub(r"(?<=^[A-G])b", "-", name).replace("/Bb", "/B-").replace("/Eb", "/E-")
                                     .replace("/Ab", "/A-").replace("/Db", "/D-").replace("/Gb", "/G-")))


def _transpose(score, n: int) -> None:
    """곡 전체 조옮김: 음·조표·코드 이름. 새 조는 조표가 적은 쪽 철자로 (라장조 -1 → 올림다장조가 아니라 내림라장조)."""
    from music21 import interval, key
    first = score.recurse().getElementsByClass(key.KeySignature).first()
    old = first.sharps if first is not None else 0
    new = min((s for s in range(-7, 8) if ((s - old) * 7 - n) % 12 == 0), key=lambda s: (abs(s), abs(s - old)))
    a, b = (key.KeySignature(x).asKey("major").tonic for x in (old, new))
    a.octave = b.octave = 4
    while b.midi - a.midi > n + 6:
        b.octave -= 1
    while b.midi - a.midi < n - 6:
        b.octave += 1
    score.transpose(interval.Interval(a, b), inPlace=True)
    for k in score.recurse().getElementsByClass(key.KeySignature):      # 곡 중간 조가 ♯·♭ 8개를 넘으면 같은 소리의 쉬운 조로
        if abs(k.sharps) > 7:
            k.sharps += -12 if k.sharps > 0 else 12
    for x in score.recurse().notes:
        for p in getattr(x, "pitches", ()):
            if p.accidental is not None and abs(p.accidental.alter) > 1:
                p.simplifyEnharmonic(inPlace=True)


def _as_guitar(score, name: str, inst_cls) -> None:
    """기타 중주로 부탁한 악보: 소리는 기타로. 여느 높은음자리표로 적힌 기타 악보는 8 이 붙은 음자리표로 바꾸고 음을 한 옥타브
    내린다 — 종이 위 자리는 그대로, 소리만 맞아진다. 기타의 가장 낮은 음보다 낮게 적힌 음이 있으면 적힌 대로 둔다."""
    from music21 import clef
    clefs = [c for p in score.parts for c in p.recurse().getElementsByClass(clef.Clef)]
    low = min((x for p in score.parts for n in p.recurse().notes for x in _pitches(n)), default=0)
    plain = bool(clefs) and all(type(c) is clef.TrebleClef for c in clefs) and low >= GUITAR_LOW
    for i, p in enumerate(score.parts):
        p.partName = f"{name} {i + 1}"
        _instrument(p, inst_cls())
        if plain:
            for c in list(p.recurse().getElementsByClass(clef.Clef)):
                c.activeSite.replace(c, clef.Treble8vbClef())
            for n in p.recurse().notes:
                for x in getattr(n, "pitches", ()):
                    x.octave = x.implicitOctave - 1


def _instrument(part, inst) -> None:
    from music21 import instrument
    for old in list(part.recurse().getElementsByClass(instrument.Instrument)):
        old.activeSite.remove(old)
    inst.partName = part.partName
    part.insert(0, inst)


def _mend_tuplets(m) -> bool:
    """반만 읽힌 셋잇단(묶음이 다 차지 않음)이 있는 성부는 묶음을 풀어 16분 자리에 맞춘다. 고쳤으면 True.
    다 찬 묶음은 시작·끝 표시만 바로잡는다 (표시가 다른 성부로 넘어가면 MuseScore 가 손상된 파일로 본다)."""
    mended = False
    for box in list(m.voices) or [m]:
        els = sorted((n for n in box.notesAndRests if "ChordSymbol" not in n.classes and not n.duration.isGrace),
                     key=lambda n: float(n.offset))
        groups, cur, broken = [], [], False
        for n in els:
            tups = n.duration.tuplets
            if not tups:
                broken |= bool(cur)
                cur = []
                continue
            cur.append(n)
            unit = sum(float(x.quarterLength) for x in cur) / tups[0].numberNotesNormal
            if len(tups) > 1 or tups[0].tupletMultiplier() != cur[0].duration.tuplets[0].tupletMultiplier():
                broken = True
            elif any(abs(unit - u) < 1e-3 for u in (0.125, 0.25, 0.5, 1.0, 2.0)):
                groups.append(cur)
                cur = []
        if not (broken or cur):
            for g in groups:
                for n in g:
                    kind = "startStop" if len(g) == 1 else "start" if n is g[0] else "stop" if n is g[-1] else None
                    n.duration.tuplets[0].type = kind
            continue
        mended, at = True, 0.0
        ends = [round(float(n.offset + n.quarterLength) * 4) / 4 for n in els]
        starts = [round(float(n.offset) * 4) / 4 for n in els]
        for n, a, b in zip(els, starts, ends):
            at = max(at, a)
            n.duration = type(n.duration)(max(0.25, b - at))
            box.setElementOffset(n, at)
            at += float(n.quarterLength)
    return mended


def _squeeze(m) -> None:
    """박자를 넘친 마디(잘못 읽은 자리)를 박자에 맞게 줄인다: 넘친 채로 두면 MuseScore 가 손상된 파일로 본다. 음은 빼지 않는다.
    이 마디는 줄이기 전에 '비교해 볼 마디' 로 적어 둔다."""
    limit = float(m.barDuration.quarterLength)
    for box in list(m.voices) or [m]:
        els = [n for n in box.notesAndRests if "ChordSymbol" not in n.classes and not n.duration.isGrace]
        over = max((float(n.offset + n.quarterLength) for n in els), default=0.0) - limit
        if over <= 0.01:
            continue
        for rests in (True, False):                       # 쉼표부터, 다음은 긴 음부터
            for n in sorted((n for n in els if n.isRest == rests), key=lambda n: -float(n.quarterLength)):
                if over <= 0.01:
                    break
                cut = over if rests and float(n.quarterLength) <= over + 0.01 else min(over, float(n.quarterLength) / 2)
                cut = min(cut, float(n.quarterLength))
                end = float(n.offset + n.quarterLength)
                if rests and cut >= float(n.quarterLength) - 0.01:
                    cut = float(n.quarterLength)
                    box.remove(n)
                else:
                    n.duration.quarterLength = float(n.quarterLength) - cut
                for x in els:
                    if x is not n and float(x.offset) >= end - 0.01 and x.activeSite is not None:
                        box.setElementOffset(x, float(x.offset) - cut)
                over -= cut


def _names(score) -> None:
    """이름을 못 읽은 파트: 둘 이상이면 로마 숫자(I, II …). 소리는 악보에 악기가 적혀 있지 않으면 피아노로."""
    from music21 import clef, instrument, stream
    parts = list(score.parts)
    if len(parts) == 2 and all(isinstance(p, stream.PartStaff) for p in parts):      # 피아노 큰보표
        for p in parts:
            if _NO_NAME.match((p.partName or "").strip()):
                p.partName, p.partAbbreviation = "피아노", "Pno."
                _instrument(p, instrument.Piano())
        return
    for i, p in enumerate(parts):
        raw = (p.partName or "").strip()
        inst = p.recurse().getElementsByClass(instrument.Instrument).first()
        unknown = bool(_NO_NAME.match(raw)) or raw.upper() in ROMAN
        if _NO_NAME.match(raw):
            p.partName = ROMAN[i] if 1 < len(parts) <= len(ROMAN) else (raw if raw.lower() == "piano" else "")
        p.partAbbreviation = p.partName if p.partName in ROMAN else None
        if inst is None or (unknown and "voice" in (inst.instrumentName or "").lower()) or unknown and isinstance(inst, instrument.Vocalist):
            guitar = any(isinstance(c, clef.Treble8vbClef) for c in p.recurse().getElementsByClass(clef.Clef))
            _instrument(p, instrument.AcousticGuitar() if guitar else instrument.Piano())


def build(an: dict, arrangement: str, instrument_key: str, out, title: str = "소리악보",
          edits: list[dict] | None = None, shift: int = 0) -> dict:
    """<out>.musicxml · <out>.mid · <out>_parts.json"""
    import analysis as A
    import balance
    import chords as ch
    import edits as E
    from music21 import bar, harmony, layout, metadata, repeat, spanner, tempo as m21tempo
    out = Path(out)
    score = parse(an["written_xml"])
    for el in list(score.recurse().getElementsByClass((layout.PageLayout, layout.SystemLayout, layout.StaffLayout))):
        el.activeSite.remove(el)                          # 원본 쪽 크기에 맞춘 줄바꿈: 새 쪽에서는 MuseScore 가 다시 놓는다
    for el in list(score.getElementsByClass("TextBox")):  # 원본에서 읽은 쪽 글자(제목·쪽수)는 제목 칸과 겹친다
        score.remove(el)
    roles = role_names(len(score.parts))
    if arrangement in COUNT:
        from ensemble import INSTRUMENTS
        name, inst_cls, _ = INSTRUMENTS[instrument_key]
        _as_guitar(score, name, inst_cls)
    else:
        _names(score)
    if shift:                                             # 곡 전체 조옮김: 조표·코드 이름까지
        _transpose(score, shift)
    for e in edits or []:
        if e["op"] == "set_chord":
            _set_chord(score, e)
        elif e["op"] in ("set_pitch", "delete_note", "transpose", "clear"):
            for p, r in zip(list(score.parts), roles):
                if E.hits(r, e["part"]):
                    _apply(p, r, e)
    gone = {r for e in edits or [] if e["op"] == "remove_part" for r in roles if E.hits(r, e["part"])}
    if gone and len(gone) < len(roles):
        for p, r in zip(list(score.parts), roles):
            if r in gone:
                score.remove(p, recurse=True)
        roles = [r for r in roles if r not in gone]

    first = _measures(score.parts[0])
    starts, t = [], 0
    for m in first:
        starts.append(t)
        length = m.barDuration.quarterLength if an.get("preserve_written_notation") else (m.duration.quarterLength or m.barDuration.quarterLength)
        t += int(round(float(length) * TPB))
    off_bars = sorted({i + 1 for p in score.parts for i, m in enumerate(_measures(p))      # 박자표와 길이가 다른 마디
                       if (an.get("preserve_written_notation") or 0 < i < len(first) - 1)
                       and abs(float(m.highestTime) - float(m.barDuration.quarterLength)) > 0.01})
    for p in score.parts:
        for i, m in enumerate(_measures(p)):
            if not an.get("preserve_written_notation"):
                if _mend_tuplets(m):
                    off_bars = sorted({*off_bars, i + 1})
                _squeeze(m)
    if list(score.parts[0].recurse().getElementsByClass(m21tempo.MetronomeMark)):      # 빠르기표는 맨 위 파트에만
        for p in list(score.parts)[1:]:
            for x in list(p.recurse().getElementsByClass(m21tempo.MetronomeMark)):
                x.activeSite.remove(x)
    marks = list(score.recurse().getElementsByClass(m21tempo.MetronomeMark))
    bpm = E.tempo(edits, int(an["grid"]["tempo"]))
    if E.tempo(edits, 0) or not marks:
        for x in marks:
            x.activeSite.remove(x)
        first[0].insert(0, m21tempo.MetronomeMark(number=bpm))
    md = metadata.Metadata(title=title)
    who = (score.metadata.composer if score.metadata else None) or ""
    md.composer = who if who and who != "Music21" else "소리악보 · 올린 악보 그대로"
    for old in list(score.getElementsByClass(metadata.Metadata)):
        score.remove(old)
    score.insert(0, md)

    evs = {r: _events(p, starts, bool(an.get("preserve_written_notation"))) for r, p in zip(roles, score.parts)}
    if not any(evs.values()):
        raise RuntimeError("악보에서 음표를 찾지 못했습니다")
    score.write("musicxml", fp=str(out.with_suffix(".musicxml")),
                makeNotation=not an.get("preserve_written_notation"))
    for c in list(score.recurse().getElementsByClass(harmony.ChordSymbol)):
        c.activeSite.remove(c)                            # 코드 이름은 소리 나지 않게 (balance.write_midi)
    try:
        balance.write_midi(score, out.with_suffix(".mid"))      # music21 이 도돌이표를 펼쳐서 쓴다
    except Exception:  # noqa: BLE001 — 도돌이표를 잘못 읽어 펼칠 수 없으면 적힌 순서대로 (악보는 이미 저장됨)
        for p in score.parts:
            for m in _measures(p):
                for side in ("leftBarline", "rightBarline"):
                    if isinstance(getattr(m, side), bar.Repeat):
                        setattr(m, side, None)
        for x in list(score.recurse().getElementsByClass(repeat.RepeatMark)):
            if x.activeSite is not None:
                x.activeSite.remove(x)
        for x in list(score.recurse().getElementsByClass(spanner.RepeatBracket)):
            x.activeSite.remove(x)
        balance.write_midi(score, out.with_suffix(".mid"))
    segs, key = A.chord_data(an)
    segs = E.apply_chords(segs, edits, an["grid"]["num_beats"] * TPB, 0)
    ts = first[0].timeSignature or first[0].getContextByClass("TimeSignature")
    parts_path = out.with_name(out.name + "_parts.json")
    E.write_parts(parts_path, evs, segs, key, an["grid"]["num_beats"] * TPB, bpm)
    _bars(parts_path, starts)
    return {"key": str(key), "chord_key": str(key), "chords": ch.to_json(segs, key, TPB),
            "chord_symbols": (an.get("sheet") or {}).get("chord_symbols", 0), "written": True,
            "staves": [p.partName or "" for p in score.parts], "parts_json": str(parts_path), "edits": E.describe(edits),
            "check_bars": sorted(set(off_bars) | set((an.get("sheet") or {}).get("unread_bars") or [])), "tempo": bpm, "time_signature": ts.ratioString if ts else "4/4",
            "measures": len(first), "notes": {r: sum(len(p) for *_, p in ev) for r, ev in evs.items()}}


def _bars(path: Path, starts: list[int]) -> None:
    import json
    data = json.loads(path.read_text(encoding="utf-8"))
    data["bars"] = starts                                  # 못갖춘마디·박자표 바뀜도 악보의 마디 순서대로
    path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
