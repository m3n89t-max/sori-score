"""멜로디 또렷하게 (3-7): 멜로디가 반주에 묻히지 않게 한다.

  keep_under  코드로 새로 쓴 반주가 멜로디와 같거나 더 높은 음을 치지 않게 한다
  set_levels  MIDI 파일의 파트별 세기: 멜로디는 크게, 반주·드럼은 작게 (MP3 도 이 MIDI 로 만든다)

화면 재생은 브라우저가 MusicXML 로 따로 소리를 내므로 같은 규칙이 web/src/lib/playback.ts 에도 있다. 같이 고칠 것.
"""
from __future__ import annotations

from pathlib import Path

LEVELS = {"melody": 112, "harmony": 78, "bass": 80, "drums": 66, "accomp": 68}
MIN_GAP = 2          # 반주의 맨 위 음은 멜로디보다 적어도 이만큼(반음) 아래


def write_piano_events(path: str | Path, events: list, bpm: float, tpb: int = 960, tempo_marks=None) -> None:
    """Export the performed piano events without notation-generated reattacks.

    Splitting a chord over new barlines can make the notation library emit an
    extra note-on at a tie continuation. The event timeline is authoritative.
    """
    import mido
    by_pitch = {}
    for t, length, ps in events:
        for pitch in ps:
            key = int(pitch), int(t)
            by_pitch[key] = max(by_pitch.get(key, 0), int(length))
    pitched = {}
    for (pitch, t), length in by_pitch.items():
        pitched.setdefault(pitch, []).append((t, length))
    messages = []
    for pitch, notes in pitched.items():
        notes.sort()
        for i, (t, length) in enumerate(notes):
            end = min(t + length, notes[i + 1][0]) if i + 1 < len(notes) else t + length
            if t < 0 or end <= t:
                continue
            messages += [(t, 1, pitch), (end, 0, pitch)]
    mf = mido.MidiFile(ticks_per_beat=tpb)
    track = mido.MidiTrack(); mf.tracks.append(track)
    track.append(mido.MetaMessage("time_signature", numerator=6, denominator=8))
    track.append(mido.Message("program_change", program=0))
    timeline = [(int(round(q*tpb)),-1,mido.MetaMessage('set_tempo',tempo=mido.bpm2tempo(b))) for q,b in (tempo_marks or [(0,bpm)])]
    timeline += [(t,on,mido.Message('note_on' if on else 'note_off',note=pitch,velocity=90 if on else 0)) for t,on,pitch in sorted(messages)]
    last = 0
    for t,order,message in sorted(timeline,key=lambda x:(x[0],x[1])):
        track.append(message.copy(time=t-last))
        last = t
    mf.save(str(path))


def keep_under(accomp, line, lo: int = 40):
    """멜로디가 울리는 동안의 반주: 멜로디에 닿는 위쪽 음을 뺀다(화음은 2음 이상 남김, 한 음은 옥타브 아래로).
    멜로디 자체가 낮아(첼로 등) 반주 절반 이상이 아래로 들어갈 수 없으면 원래대로 둔다."""
    if not accomp or not line:
        return accomp
    line = sorted(line)
    out, checked, stuck, first = [], 0, 0, 0
    for t, length, ps in sorted(accomp):
        while first < len(line) and line[first][0] + line[first][1] <= t:
            first += 1
        tops, i = [], first
        while i < len(line) and line[i][0] < t + length:
            tops.append(line[i][2][0])
            i += 1
        if not tops:
            out.append((t, length, ps))
            continue
        checked += 1
        ceiling = min(tops) - MIN_GAP
        keep = [p for p in ps if p <= ceiling]
        if len(ps) == 1 and not keep:
            p = ps[0]
            while p > ceiling and p - 12 >= lo:
                p -= 12
            keep = [p]
        elif len(keep) < min(2, len(ps)):
            keep = sorted(ps)[:2]
        stuck += max(keep) > ceiling
        out.append((t, length, keep))
    return accomp if checked and stuck > checked / 2 else out


def role_of(name: str) -> str | None:
    """보표 이름 → 역할. 피아노 한 대가 여러 역할이면("멜로디·반주") 오른손의 맨 위 음이 멜로디."""
    if "멜로디" in name or name == "보컬":
        return "melody"
    if "화음 선율" in name:
        return "harmony"
    if "베이스" in name:
        return "bass"
    if "드럼" in name or name == "Percussion":      # music21 이 드럼 트랙에 붙이는 이름
        return "drums"
    return "accomp"


def write_midi(score, path: str | Path, extra=None, mute: dict[int, int] | None = None) -> None:
    """MIDI 저장 + 파트별 세기. 코드 이름(chords.add_symbols)을 넣기 전의 악보를 줄 것:
    music21 은 코드 이름도 화음으로 소리 내서 멜로디 트랙에 섞는다. extra: 소리만 내는 파트 (taps.click_part).
    mute: {틱: 음높이} 반주 파트에서 음으로 울리지 않을 x 표 자리 (taps.place)."""
    from music21 import note, percussion
    if extra is not None:
        score.insert(0, extra)
        try:
            return write_midi(score, path, mute=mute)
        finally:
            score.remove(extra)
    drums = []
    for n in score.recurse().notes:
        if isinstance(n, percussion.PercussionChord):
            drums += [x for x in n.notes if isinstance(x, note.Unpitched)]
        elif isinstance(n, note.Unpitched):
            drums.append(n)
    for n in drums:              # 안 정해 주면 music21 이 모든 타악기를 60(봉고)으로 쓴다
        n.storedInstrument = _drum(n.displayName, n.editorial.get("drum"))
    score.write("midi", fp=str(path))
    for n in drums:              # 악보(MusicXML)에는 남기지 않는다
        n.storedInstrument = None
    set_levels(path, mute)


def _drum(display: str, gm: int | None = None):
    """GM 타악기 번호(score.drum_note 가 적어 둠), 없으면 보표 자리로: F4 킥 36, C5 스네어 38, G5 하이햇 42."""
    from music21 import instrument
    if gm and gm not in (36, 38, 42):
        inst = instrument.UnpitchedPercussion()
        inst.percMapPitch = gm
        return inst
    inst = {"F4": instrument.BassDrum, "C5": instrument.SnareDrum}.get(display, instrument.HiHatCymbal)()
    inst.percMapPitch = {"F4": 36, "C5": 38}.get(display, 42)
    return inst


def set_levels(path: str | Path, mute: dict[int, int] | None = None) -> bool:
    """MIDI 를 제자리에서 고친다. 멜로디 파트가 없는 악보(기타 솔로 등)는 그대로 둔다."""
    from music21 import midi
    mf = midi.MidiFile()
    mf.open(str(path))
    try:
        mf.read()
    finally:
        mf.close()
    meta, voice = midi.MetaEvents.SEQUENCE_TRACK_NAME, midi.ChannelVoiceMessages.NOTE_ON
    tracks = []
    for tr in mf.tracks:
        name = next((e.data for e in tr.events if e.type == meta), b"")
        tracks.append((tr, role_of(name.decode("utf-8", "ignore") if isinstance(name, bytes) else str(name))))
    melody = next((i for i, (_, r) in enumerate(tracks) if r == "melody"), None)
    for tr, role in tracks if mute else ():
        now = 0
        for e in tr.events:
            if e.isDeltaTime():
                now += e.time
            elif e.type == voice and role == "accomp" and mute.get(round(now * 960 / mf.ticksPerQuarterNote)) == e.pitch:
                e.velocity = 0
    if melody is None:
        if mute:
            _save(mf, path)
        return False
    for i, (tr, role) in enumerate(tracks):
        if role == "melody" and i != melody:
            role = "accomp"                    # 피아노 큰보표의 왼손 (이름이 같다)
        now, starts = 0, {}
        for e in tr.events:
            if e.isDeltaTime():
                now += e.time
            elif e.type == voice and e.velocity:
                starts.setdefault(now, []).append(e)
        for evs in starts.values():
            top = max(e.pitch for e in evs)
            for e in evs:
                e.velocity = LEVELS["accomp" if role == "melody" and e.pitch != top else role]
    _save(mf, path)
    return True


def _save(mf, path: str | Path) -> None:
    mf.open(str(path), "wb")
    try:
        mf.write()
    finally:
        mf.close()
