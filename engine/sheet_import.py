"""Sheet music in, analysis.json out (3-4): the arrangers only ever read analysis.json, so a song that arrives as a
score instead of a sound file just needs a different front end.

    MusicXML (.musicxml/.xml/.mxl) · MIDI (.mid/.midi) · Guitar Pro (.gp5)  ->  build()
    PDF / photos (.pdf/.png/.jpg/.jpeg/.webp)  ->  recognize() (Audiveris OMR)  ->  MusicXML  ->  build()

What goes where (roles, same as the audio path):
    melody  <- the voice part, else the highest pitched part (its top line)
    piano   <- the piano part(s), when they are played with two hands (not a one-line lead sheet that just says "Piano")
    guitar  <- every other pitched part, merged (the accompaniment source; for easy arrangements the
               accompaniment is rewritten from the chords anyway)
    bass    <- a part named bass / contrabass, or a low monophonic part
    drums   <- unpitched / percussion parts
    chords  <- chord symbols written on the sheet, else chords decoded from the notes (chords.from_notes)
A lead sheet (one staff + chord names) therefore gives melody + chords, and the accompaniment is written from
the chords. A guitar solo score (one polyphonic staff, no chord names) gives guitar + chords from the notes.

    python engine/sheet_import.py song.musicxml --out analysis.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

TPB = 960
GRID = 240
SHEET_EXT = {".musicxml", ".xml", ".mxl", ".mid", ".midi", ".gp5"}
IMAGE_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
Event = tuple[int, int, list[int]]

AUDIVERIS = os.environ.get("AUDIVERIS_BIN", "/opt/audiveris/bin/Audiveris")

_BASS_WORDS = ("bass", "contrabass", "베이스", "콘트라")
_PIANO_WORDS = ("piano", "피아노", "keyboard", "키보드", "harpsichord", "clavi")
_VOICE_WORDS = ("voice", "vocal", "sing", "lead", "melody", "보컬", "멜로디", "노래", "선율", "flute", "violin")


# ---------- OMR (PDF / photo -> MusicXML) -----------------------------------------------------------------------

def _drum_midi(x) -> int:
    """드럼 음 하나 → GM 번호. MIDI 에서 읽으면 storedInstrument.percMapPitch, MusicXML 은 적힌 자리(displayPitch 는
    music21 에서 함수다 — 값처럼 읽으면 'function' object has no attribute 'midi'). 모르면 스네어(38)."""
    pm = getattr(getattr(x, "storedInstrument", None), "percMapPitch", None)
    if isinstance(pm, int):
        return pm
    dp = getattr(x, "displayPitch", None)
    try:
        dp = dp() if callable(dp) else dp
        # 적힌 자리 → 소리 (score.DRUM_STAFF 의 거꾸로, 흔한 드럼 악보 자리)
        return {"E4": 36, "F4": 36, "G4": 41, "A4": 43, "B4": 45, "C5": 38, "D5": 47, "E5": 50, "F5": 51, "G5": 42,
                "A5": 49, "B5": 49, "D4": 44}.get(dp.nameWithOctave, 38)
    except Exception:  # noqa: BLE001
        return 38

def pages_to_pdf(images: list[Path], pdf: Path) -> Path:
    """Several photos of one song -> one PDF, so Audiveris reads them as one book (one MusicXML)."""
    from PIL import Image, ImageOps
    frames = []
    for p in images:
        im = Image.open(p)
        im = ImageOps.exif_transpose(im).convert("RGB")      # phone photos carry rotation in EXIF
        frames.append(im)
    frames[0].save(pdf, save_all=True, append_images=frames[1:], resolution=300.0)
    return pdf


def _audiveris(inputs: list[Path], out_dir: Path, timeout: int) -> subprocess.CompletedProcess:
    if not Path(AUDIVERIS).exists() and shutil.which("audiveris") is None:
        raise RuntimeError("악보 인식기(Audiveris)가 이 서버에 없습니다")
    exe = AUDIVERIS if Path(AUDIVERIS).exists() else "audiveris"
    cmd = [exe, "-batch", "-transcribe", "-export", "-output", str(out_dir), "--", *map(str, inputs)]
    env = {**os.environ, "JAVA_TOOL_OPTIONS": os.environ.get("JAVA_TOOL_OPTIONS", "-Djava.awt.headless=true")}
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)


def recognize_each(images: list[Path], out_dir: Path, timeout: int = 1200) -> list[Path | None]:
    """Every image is a score of its own (one system of a score video, 3-9) -> its .mxl, or None if unreadable.
    One Audiveris run for all of them: about 3 s per system instead of 10 s of start-up each."""
    out_dir.mkdir(parents=True, exist_ok=True)
    try:
        _audiveris(images, out_dir, timeout)
    except subprocess.TimeoutExpired:
        print("[sheet] Audiveris ran out of time, keeping what it read so far", file=sys.stderr)
    got = {f.stem: f for f in out_dir.rglob("*.mxl")}
    return [got.get(p.stem) for p in images]


def recognize(src: Path, out_dir: Path, pages: list[Path] | None = None, timeout: int = 900) -> Path:
    """Audiveris batch: image/PDF -> out_dir/<name>/<name>.mxl (or several, one per movement -> first)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    inputs = [src] + list(pages or [])
    try:                                          # 한 줄씩 읽어 보표 순서대로 잇기 (3-12). 보표를 못 찾으면 아래 책 전체 읽기
        import sheet_pages
        got = sheet_pages.read(inputs, out_dir / "by_system")
        if got:
            (out_dir / "info.json").write_text(json.dumps(got[1]), encoding="utf-8")
            return got[0]
    except Exception as e:  # noqa: BLE001
        print(f"[sheet] by-system reading failed: {e!r}", file=sys.stderr)
    if len(inputs) > 1 or src.suffix.lower() != ".pdf":
        if any(p.suffix.lower() != ".pdf" for p in inputs) and len(inputs) > 1:
            src = pages_to_pdf(inputs, out_dir / "pages.pdf")
    if not Path(AUDIVERIS).exists() and shutil.which("audiveris") is None:
        raise RuntimeError("악보 인식기(Audiveris)가 이 서버에 없습니다")
    exe = AUDIVERIS if Path(AUDIVERIS).exists() else "audiveris"
    cmd = [exe, "-batch", "-transcribe", "-export", "-output", str(out_dir),
           "-constant", "org.audiveris.omr.sheet.BookManager.useCompression=false",
           "-constant", "org.audiveris.omr.sheet.BookManager.useOpus=true",
           "--", str(src)]
    env = {**os.environ, "JAVA_TOOL_OPTIONS": os.environ.get("JAVA_TOOL_OPTIONS", "-Djava.awt.headless=true")}
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env)
    found = sorted(list(out_dir.rglob("*.xml")) + list(out_dir.rglob("*.mxl")), key=lambda f: f.stat().st_size, reverse=True)
    found = [f for f in found if f.name != "pages.pdf" and not f.name.endswith(".omr")]
    if not found:
        tail = (p.stderr or p.stdout)[-1500:]
        raise RuntimeError("악보를 인식하지 못했습니다. 인쇄된 악보를 정면에서 밝게 찍거나 PDF 로 올려 주세요" + (f"\n{tail}" if tail else ""))
    return found[0]


# ---------- readers --------------------------------------------------------------------------------------------
def _beam_groups(els: list) -> list[list]:
    """한 성부의 음표·쉼표를 빔 묶음으로 (빔 없는 것은 하나씩)."""
    groups, cur = [], []
    for e in els:
        types = e.beams.getTypes() if not e.isRest and e.beams else []
        first = types[0] if types else None
        if first in ("start",) or (first is None and not cur):
            if cur:
                groups.append(cur)
            cur = [e]
            if first is None:
                groups.append(cur)
                cur = []
        elif first in ("continue", "partial"):
            cur.append(e)
        elif first == "stop":
            cur.append(e)
            groups.append(cur)
            cur = []
        else:                                   # 빔 없음, 묶음 중간에 끼면 끊고 따로
            if cur:
                groups.append(cur)
                cur = []
            groups.append([e])
    if cur:
        groups.append(cur)
    return groups


def _voice_len(v) -> float:
    return float(v.highestTime)


def repair_tuplets(score) -> int:
    """악보 인식이 손가락 번호 '3' 을 셋잇단음표 표시로 읽은 것을 되돌린다 (영상 '뉴에이지 피아노': 8분음표 왼손이 1/3박).
    진짜 셋잇단음표는 빔 하나에 음 3개(또는 6개)로 묶인다. 박자표 길이와 마디 길이가 다를 때만, 그 크기가 아닌 빔 묶음의
    셋잇단을 풀어 보고 마디 길이가 박자표와 딱 맞으면 받아들인다. 고친 마디 수를 돌려준다."""
    from music21 import stream
    fixed = 0
    for part in score.parts:
        for m in part.getElementsByClass(stream.Measure):
            try:
                target = float(m.barDuration.quarterLength)
            except Exception:  # noqa: BLE001
                continue
            voices = list(m.voices) or [m]
            if abs(max(_voice_len(v) for v in voices) - target) < 0.01:
                continue
            changed = False
            for v in voices:
                els = list(v.notesAndRests)
                if not any(e.duration.tuplets for e in els) or abs(_voice_len(v) - target) < 0.01:
                    continue
                # 이어 붙은 성부만 (중간에 빈 곳·겹침이 있으면 손대지 않음)
                pos, contiguous = (els[0].offset if els else 0), True
                for e in els:
                    if abs(float(e.offset) - float(pos)) > 0.01:
                        contiguous = False
                        break
                    pos = e.offset + e.quarterLength
                if not contiguous:
                    continue
                start = float(els[0].offset)
                for attempt in ("groups", "all"):
                    plan = []
                    for g in _beam_groups(els):
                        tup = [e for e in g if e.duration.tuplets]
                        if not tup:
                            continue
                        if attempt == "groups" and len(g) in (3, 6) and len(tup) == len(g):
                            continue                # 진짜 셋잇단 모양
                        plan += tup
                    if not plan:
                        continue
                    ids = {id(e) for e in plan if e.duration.tuplets[0].tupletMultiplier() == 2 / 3}
                    if not ids:
                        continue
                    new_len = {id(e): (e.quarterLength * 3 / 2 if id(e) in ids else e.quarterLength) for e in els}
                    total = start + sum(float(x) for x in new_len.values())
                    if abs(total - target) < 0.01:
                        t = start
                        for e in els:
                            ql = new_len[id(e)]
                            if id(e) in ids:
                                e.duration.tuplets = ()
                                e.duration.quarterLength = ql
                            v.setElementOffset(e, t)
                            t += float(ql)
                        changed = True
                        break
            fixed += changed
    return fixed


def _key_from_name(name: str):
    """'GMajor' / 'EFlatMinor' (pyguitarpro) or 'E-' / 'c#' (music21) -> (pc, mode) or None."""
    import chords as ch
    m = re.match(r"^([A-Ga-g])(Flat|Sharp|[-#b]?)(Major|Minor|major|minor)?$", name or "")
    if not m:
        return None
    letter, acc, mode = m.groups()
    pc = ch._PC[letter.upper()] + (1 if acc in ("Sharp", "#") else -1 if acc in ("Flat", "-", "b") else 0)
    mode = (mode or ("minor" if letter.islower() else "major")).lower()
    return pc % 12, mode


def _read_music21(path: Path) -> dict:
    """MusicXML / MIDI -> {"parts": [{"name", "events", "percussion", "mono"}], "chords": [(tick, name)],
    "num_beats", "tempo", "key"}"""
    from music21 import converter, harmony, key as m21key, meter, note, chord as m21chord, tempo as m21tempo, instrument, percussion
    s = converter.parse(str(path), quantizePost=True, quarterLengthDivisors=(4, 3))
    flat = s.flatten()
    ts = flat.getElementsByClass(meter.TimeSignature).first()
    num_beats = int(round(float(ts.barDuration.quarterLength))) if ts else 4
    mm = flat.getElementsByClass(m21tempo.MetronomeMark).first()
    bpm = int(round(mm.getQuarterBPM())) if mm and mm.getQuarterBPM() else 100
    ksig = flat.getElementsByClass(m21key.KeySignature).first()
    key = None
    if ksig is not None:
        k = ksig if isinstance(ksig, m21key.Key) else ksig.asKey()
        key = (k.tonic.pitchClass, k.mode)
    chords = []
    for cs in flat.getElementsByClass(harmony.ChordSymbol):
        fig = (cs.figure or "").replace("-", "b")
        if fig and fig.lower() not in ("n.c.", "nc"):
            chords.append((int(round(float(cs.offset) * TPB)), fig))
    parts = []
    for p in (s.parts if s.parts else [s]):
        try:
            pp = p.stripTies(inPlace=False)
        except Exception:  # noqa: BLE001
            pp = p
        pf = pp.flatten()
        inst = pf.getElementsByClass(instrument.Instrument).first()
        name = " ".join(x for x in (p.partName, getattr(inst, "instrumentName", None), getattr(p, "id", "")) if isinstance(x, str))
        perc = isinstance(inst, instrument.UnpitchedPercussion) or (inst is not None and getattr(inst, "midiChannel", None) == 9)
        ev: list[Event] = []
        for n in pf.notes:                       # Note, Chord, Unpitched, PercussionChord
            t = int(round(float(n.offset) * TPB))
            l = max(GRID // 2, int(round(float(n.quarterLength) * TPB)))
            if isinstance(n, m21chord.Chord):
                ps = sorted({x.midi for x in n.pitches})
            elif isinstance(n, note.Note):
                ps = [n.pitch.midi]
            elif isinstance(n, note.Unpitched):
                perc = True
                ps = [_drum_midi(n)]
            elif isinstance(n, percussion.PercussionChord):
                perc = True
                ps = sorted({_drum_midi(x) for x in n.notes})
            else:
                continue
            if ps:
                ev.append((t, l, ps))
        if ev:
            parts.append({"name": name, "events": _merge(ev), "percussion": perc})
    return {"parts": parts, "chords": chords, "num_beats": num_beats, "tempo": bpm, "key": key,
            "time_signature": ts.ratioString if ts else None}


def _read_gp5(path: Path) -> dict:
    import guitarpro
    try:
        song = guitarpro.parse(str(path), encoding="utf-8")   # our own TABs carry Korean titles
    except Exception:  # noqa: BLE001
        song = guitarpro.parse(str(path))
    hdr = song.measureHeaders[0]
    num_beats = int(round(hdr.timeSignature.numerator * 4 / hdr.timeSignature.denominator.value))
    first = hdr.start
    parts = []
    for tr in song.tracks:
        ev: list[Event] = []
        if tr.isPercussionTrack:
            for m in tr.measures:
                for v in m.voices:
                    for b in v.beats:
                        ps = sorted({n.value for n in b.notes if n.type == guitarpro.NoteType.normal})
                        if ps:
                            ev.append((b.start - first, b.duration.time, ps))
            if ev:
                parts.append({"name": tr.name, "events": _merge(ev), "percussion": True})
            continue
        tuning = [s.value for s in sorted(tr.strings, key=lambda s: s.number)]
        for m in tr.measures:
            for v in m.voices:
                for b in v.beats:
                    ps = sorted({tuning[n.string - 1] + n.value for n in b.notes if n.type == guitarpro.NoteType.normal})
                    if ps:
                        ev.append((b.start - first, b.duration.time, ps))
        if ev:
            low_bass = len(tuning) <= 5 and min(tuning) <= 33
            parts.append({"name": tr.name + (" bass" if low_bass else ""), "events": _merge(ev), "percussion": False})
    key = _key_from_name(getattr(song.key, "name", ""))
    return {"parts": parts, "chords": [], "num_beats": num_beats, "tempo": int(song.tempo), "key": key}


def _merge(ev: list[Event]) -> list[Event]:
    """Same onset -> one chord; sort."""
    out: dict[int, tuple[int, set[int]]] = {}
    for t, l, ps in ev:
        if t in out:
            l0, s0 = out[t]
            out[t] = (max(l0, l), s0 | set(ps))
        else:
            out[t] = (l, set(ps))
    return [(t, l, sorted(ps)) for t, (l, ps) in sorted(out.items())]


# ---------- roles ----------------------------------------------------------------------------------------------
def _top_line(ev: list[Event]) -> list[Event]:
    return [(t, l, [max(ps)]) for t, l, ps in ev]


def _mean_pitch(ev: list[Event]) -> float:
    ps = [p for _, _, pp in ev for p in pp]
    return sum(ps) / len(ps) if ps else 60.0


def _mono_ratio(ev: list[Event]) -> float:
    return sum(1 for _, _, ps in ev if len(ps) == 1) / max(1, len(ev))


def piano_parts(pitched: list[dict]) -> list[dict]:
    """피아노가 친 파트(한 단 또는 오른손·왼손 두 단). 예전에는 피아노 독주 MIDI 도 "기타" 로 적혔다(짐노페디 1번, 2026-12-20).
    악보 프로그램은 악기를 안 정한 보표도 "Piano" 라고 적으므로, 한 음씩만 있는 한 단(멜로디 악보)이나
    세 단 넘게 모두 피아노인 악보(합창·중주)는 피아노로 보지 않는다."""
    found = [p for p in pitched if any(w in p["name"].lower() for w in _PIANO_WORDS)]
    if not found and len(pitched) == 2:           # 손 이름만 적힌 피아노 MIDI ("treble"·"bass", "right"·"left")
        hands = [next((p for p in pitched if re.match(rf"({w})\b", p["name"].lower())), None)
                 for w in ("treble|right|rh|오른손", "bass|left|lh|왼손")]
        if all(hands) and _mono_ratio(hands[1]["events"]) < 0.95:
            found = hands
    if not found or len(found) > 2:
        return []
    if len(found) == 2:                           # 두 단이면 왼손이 낮아야 한 대의 피아노
        return found if _mean_pitch(found[0]["events"]) > _mean_pitch(found[1]["events"]) + 5 else []
    return found if _mono_ratio(found[0]["events"]) < 0.8 else []


def assign_roles(parts: list[dict]) -> dict:
    """-> {"melody": events, "guitar": events, "bass": events, "drums": events, "piano": events,
    "hands": [(tick, pitch)] written on the lower staff, "roles": {part name: role}}"""
    drums = [p for p in parts if p["percussion"]]
    pitched = [p for p in parts if not p["percussion"]]
    roles: dict[str, str] = {p["name"]: "drums" for p in drums}
    keys = piano_parts(pitched)
    pitched = [p for p in pitched if not any(p is k for k in keys)]
    roles.update({p["name"]: "piano" for p in keys})
    bass = [p for p in pitched if any(w in p["name"].lower() for w in _BASS_WORDS)
            or (_mean_pitch(p["events"]) < 46 and _mono_ratio(p["events"]) > 0.8)]
    rest = [p for p in pitched if p not in bass]
    melody_part = None
    if rest:
        voice = [p for p in rest if any(w in p["name"].lower() for w in _VOICE_WORDS)]
        cands = voice or rest
        melody_part = max(cands, key=lambda p: _mean_pitch(p["events"]))
    accomp = [p for p in rest if p is not melody_part]
    melody: list[Event] = []
    guitar: list[Event] = []
    if melody_part:
        if accomp or (keys and voice) or _mono_ratio(melody_part["events"]) >= 0.8:
            melody = _top_line(melody_part["events"])          # a line to sing/play on top
            roles[melody_part["name"]] = "melody"              # lead sheet: accompaniment comes from the chords
        else:
            guitar = melody_part["events"]                     # one polyphonic staff = instrument solo
            roles[melody_part["name"]] = "guitar"
    for p in accomp:
        roles[p["name"]] = "guitar"
    if accomp:
        guitar = _merge([e for p in accomp for e in p["events"]])
    bass_ev = _merge([e for p in bass for e in p["events"]]) if bass else []
    for p in bass:
        roles[p["name"]] = "bass"
    drum_ev = _merge([e for p in drums for e in p["events"]]) if drums else []
    return {"melody": melody, "guitar": guitar, "bass": _top_line(bass_ev) if bass_ev else [],
            "drums": drum_ev, "piano": _merge([e for p in keys for e in p["events"]]), "hands": _left_hand(keys), "roles": roles}


def _left_hand(staves: list[dict]) -> list[tuple[int, int]]:
    """두 단 피아노의 아래 보표에 적힌 음 = 왼손 (rhythm.written_hands)."""
    if len(staves) != 2:
        return []
    right = {(t, p) for t, _, ps in staves[0]["events"] for p in ps}
    return sorted({(t, p) for t, _, ps in staves[1]["events"] for p in ps} - right)


# ---------- analysis.json --------------------------------------------------------------------------------------
def build(path: str | Path, sources=None) -> dict:
    """Any supported sheet file -> analysis dict (same shape as analysis.build). sources (optional) limits the
    parts that are kept, as in the audio path."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".gp5":
        sheet = _read_gp5(path)
    elif ext in SHEET_EXT:
        sheet = _read_music21(path)
    else:
        raise ValueError(f"악보 파일 형식이 아닙니다: {ext}")
    an = build_sheet(sheet, path.name, sources)
    if ext in (".musicxml", ".xml", ".mxl"):       # 올린 악보 그대로 내보낼 원본 (written.py, 3-12)
        try:
            import written
            an["written_xml"] = written.read_xml(path)
            an["written_parts"] = len(written.parse(an["written_xml"]).parts)
        except Exception as e:  # noqa: BLE001 — 안 되면 역할로 편곡하는 길만
            an.pop("written_xml", None)
            print(f"[sheet] as-written copy skipped: {e!r}", file=sys.stderr)
    return an


def build_sheet(sheet: dict, name: str, sources=None) -> dict:
    """The dict of _read_music21 / video_sheet.read -> analysis dict. sheet["piano"]: the staves are one grand staff,
    kept together as the piano part instead of being split into melody + accompaniment."""
    import analysis as A
    import chords as ch
    import rhythm

    if not sheet["parts"]:
        raise RuntimeError("악보에서 음표를 찾지 못했습니다")
    piano: list[Event] = []
    hands: list[tuple[int, int]] = []
    if sheet.get("piano"):
        piano = _merge([e for p in sheet["parts"] for e in p["events"]])
        hands = _left_hand(sheet["parts"])
        r = {"melody": [], "guitar": [], "bass": [], "drums": [], "roles": {"피아노": "piano"}}
    elif sheet.get("tab"):                         # TAB 악보(영상): 기타 한 대가 친 그대로
        r = {"melody": [], "guitar": _merge([e for p in sheet["parts"] for e in p["events"]]), "bass": [], "drums": [],
             "roles": {p["name"]: "guitar" for p in sheet["parts"]}}
    else:
        r = assign_roles(sheet["parts"])
        piano, hands = r["piano"], r["hands"]
    num_beats, tempo = max(1, sheet["num_beats"]), max(30, min(300, sheet["tempo"]))
    measure = num_beats * TPB
    allev = r["melody"] + r["guitar"] + r["bass"] + piano
    end = max((t + l for t, l, _ in allev + r["drums"]), default=measure)
    n_beats = int((end + measure - 1) // measure * num_beats) + num_beats

    # chords: written symbols first, else decoded from the notes
    if sheet["chords"] and (sheet.get("info") or {}).get("video") and allev:
        # 영상에서는 코드 글자를 일부만 읽는다 → 음표로 코드를 정하고, 읽힌 이름은 그 자리에 덮어씀
        segs, key_guess = ch.from_notes(allev, TPB, n_beats)
        key = ch.Key(*sheet["key"]) if sheet["key"] else key_guess
        for tick, sym in sorted(sheet["chords"]):
            parsed = ch.parse_name(sym)
            at = next((s for s in segs if s.tick <= tick < s.tick + s.length), None)
            if parsed is None or at is None:
                continue
            root, quality, clean = parsed
            if at.root == root and at.quality == quality:
                at.name = clean
            elif tick - at.tick < TPB:
                at.root, at.quality, at.name = root, quality, clean
            else:
                segs.insert(segs.index(at) + 1, ch.Segment(tick, at.tick + at.length - tick, root, quality, clean))
                at.length = tick - at.tick
    elif sheet["chords"]:
        segs = []
        for tick, name in sorted(sheet["chords"]):
            parsed = ch.parse_name(name)
            if parsed is None:
                continue
            root, quality, clean = parsed
            if segs and segs[-1].tick == tick:
                segs.pop()
            segs.append(ch.Segment(tick, 0, root, quality, clean))
        if segs and segs[0].tick > 0:
            segs.insert(0, ch.Segment(0, 0, -1, "N"))
        for a, nxt in zip(segs, segs[1:] + [None]):
            a.length = (nxt.tick - a.tick) if nxt else max(TPB, end - a.tick)
        segs = [s for s in segs if s.length > 0]
        _, key_guess = ch.from_notes(allev, TPB, n_beats) if allev else ([], ch.Key(0, "major"))
        key = ch.Key(*sheet["key"]) if sheet["key"] else key_guess
    else:
        segs, key = ch.from_notes(allev, TPB, n_beats) if allev else ([], ch.Key(0, "major"))
        if sheet["key"]:
            key = ch.Key(*sheet["key"])
    if sheet["key"] and allev:                    # 조표만으로는 장조·나란한 단조를 모른다 → 음을 보고 고름
        guess = ch.from_notes(allev, TPB, n_beats)[1]
        if key.mode == "major" and guess.mode == "minor" and (guess.tonic + 3) % 12 == key.tonic % 12:
            key = guess
    if not segs:
        segs = [ch.Segment(0, max(TPB, end), -1, "N")]

    if (sheet.get("info") or {}).get("video"):    # 쉼표뿐인 곳(전주 등)에 지어낸 코드를 적지 않는다
        for g in segs:
            if not any(t < g.tick + g.length and t + l > g.tick for t, l, _ in allev):
                g.root, g.quality, g.name = -1, "N", ""

    want = {s for s in (sources or A.SOURCES) if s in A.SOURCES}
    melody = r["melody"] if "vocals" in want else []
    bass = r["bass"] if "bass" in want else []
    drums = r["drums"] if "drums" in want else []
    guitar = r["guitar"]
    present = [s for s, ev in (("vocals", melody), ("guitar", guitar), ("bass", bass), ("drums", drums), ("piano", piano)) if ev]
    beats = [i * 60.0 / tempo for i in range(n_beats)]
    an = {
        "version": A.VERSION,
        "tpb": TPB,
        "origin": "sheet",
        **({"written_xml": sheet["written_xml"], "written_parts": sheet["written_parts"],
            "preserve_written_notation": True} if sheet.get("written_xml") else {}),
        "sources": present if piano else sorted(set(present) | {"guitar"}),
        "grid": {"beats": beats, "origin": 0, "num_beats": num_beats, "tab_shift": 0, "tempo": tempo,
                 **({"compound": True} if sheet.get("time_signature") in ("6/8", "12/8") else {})},
        "melody": melody,
        "vocal_stats": {"noise_removed": 0, "octave_slips_fixed": 0},
        "guitar": {"easy": guitar, "faithful": guitar},
        "fingering": {lv: {"beats": len(guitar), "dropped_notes": 0, "octave_moved": 0} for lv in ("easy", "faithful")},
        "bass": bass,
        "drums": drums,
        "piano": piano,
        **({"piano_left": [list(h) for h in hands]} if hands else {}),
        "chords": [[s.tick, s.length, s.root, s.quality] + ([s.name] if s.name else []) for s in segs],
        "key": [key.tonic, key.mode],
        "sheet": {"parts": r["roles"], "chord_symbols": len(sheet["chords"]), "measures": int((end + measure - 1) // measure),
                  "file": name, **(sheet.get("info") or {})},
    }
    if not sheet.get("written_tempo"):            # 영상 악보는 마디 길이를 화면에서 재므로 절반·두 배로 바꾸지 않는다
        rhythm.fix_tempo(an)
    return an


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src", help="악보 파일 (.musicxml/.xml/.mxl/.mid/.gp5) 또는 PDF·사진")
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", default=None, help="PDF·사진이면 Audiveris 출력 폴더")
    a = ap.parse_args()
    src = Path(a.src)
    if src.suffix.lower() in IMAGE_EXT:
        src = recognize(src, Path(a.work or tempfile.mkdtemp()))
    an = build(src)
    import analysis as A
    print(A.save(an, a.out), json.dumps(an["sheet"], ensure_ascii=False), an["sources"], an["key"], an["grid"]["tempo"])


if __name__ == "__main__":
    main()
