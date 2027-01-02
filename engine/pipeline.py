"""One song, start to finish: media file -> stems -> guitar tab -> fingering -> score / ensemble -> PDF.

This is the glue the Modal server (modal_app.py) calls. It only orchestrates; the musical work lives in
fingering.py, melody.py, score.py and ensemble.py. Every stage reports progress through an optional callback
so the web UI can show a progress bar.

    run(src, workdir, arrangement="score", instrument="guitar", level="easy", title="...", device="cuda")

arrangement: "score" (총보) | "duet" | "trio" | "quartet" | "custom" (자유 편성, parts 필요 — orchestrate.py)
level:       "faithful" (원곡 충실) | "medium" (중급) | "easy" (쉬운 버전) | "beginner" (입문) — levels.py

The transcription is saved as out/analysis.json, so rearrange() can build another arrangement of the same song
in seconds, without separating and transcribing it again.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).parent))  # score.py / ensemble.py import each other as top-level modules

AUDIO_EXT = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aiff"}
VIDEO_EXT = {".mp4", ".mov", ".webm", ".mkv"}
# 악보 입력 (3-4): 파일이면 바로, PDF·사진이면 Audiveris 로 읽어서 analysis.json 을 만든다 (sheet_import.py)
SHEET_EXT = {".musicxml", ".xml", ".mxl", ".mid", ".midi", ".gp5"}
IMAGE_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
STEMS = ("vocals", "guitar", "bass", "drums", "piano")     # 채보하는 파트 (Demucs 6개 중 other 는 뺌)
STEM_KO = {"vocals": "보컬", "guitar": "기타", "bass": "베이스", "drums": "드럼", "piano": "피아노", "lead": "멜로디 악기"}
# 자동 감지: 소리가 나는 구간(0.5초 칸) 중 이 악기가 전체 소리의 ACTIVE_SHARE 이상을 차지하는 칸이
# PRESENT_FRACTION 이상이면 "들어 있다". 어쿠스틱 곡(보컬+기타)에서 기타가 베이스·드럼 칸으로 새는 소리가
# 평균 4%, 6% 넘는 칸이 21% 였다 (2026-12-15 실측) — 그보다 넉넉히 위로.
ACTIVE_SHARE = 0.10
PRESENT_FRACTION = 0.25
# 베이스는 더 엄격하게: 기타 저음이 베이스 칸으로 새어 0.22~0.26 이 나왔다(베이스 없는 어쿠스틱 곡, 사용자 확인).
# 진짜 베이스는 곡 대부분에서 울리므로 0.40.
PRESENT_BY_STEM = {"bass": 0.40}
# 또는 평균 비율이 이만큼이면 (일부 구간에서만 크게 나는 악기: 탭 녹음 곡의 기타 share 0.17·active 0.23, 2026-12-15)
PRESENT_SHARE = 0.12
# 반주 음원은 드럼·베이스가 워낙 커서 멜로디 악기가 위 기준에 못 미친다('파이프라인' 리드 기타 share 0.10·active 0.18,
# 베이스·드럼만 적힘). 베이스·드럼만 나온 곡은 음 있는 악기 중 가장 큰 것이 이만큼이면 넣는다.
LEAD_FLOOR = 0.04
BASS_TOP = 150             # Hz: hear_past_bass 가 이 위 소리만 잰다
PARTS = {"duet": 2, "trio": 3, "quartet": 4}

STAGES = ("uploaded", "extracting", "separating", "transcribing", "arranging", "rendering", "done")
# rough share of total time per stage, for the progress bar (sums to 100)
STAGE_PROGRESS = {"uploaded": 0, "extracting": 3, "separating": 10, "transcribing": 45, "arranging": 80,
                  "rendering": 90, "done": 100}

Progress = Callable[[str, int, str], None]


def _noop(stage: str, progress: int, message: str) -> None:
    pass


def _sh(cmd: list[str], env: dict | None = None, timeout: int = 1800) -> str:
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env={**os.environ, **(env or {})})
    if p.returncode != 0:
        raise RuntimeError(f"{cmd[0]} failed ({p.returncode}):\n{p.stderr[-4000:]}")
    return p.stdout


# ---------- stages ---------------------------------------------------------------------------------------------
def extract_audio(src: Path, dst_wav: Path) -> Path:
    """Any audio or video file -> 44.1 kHz stereo WAV (ffmpeg)."""
    _sh(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "2", "-ar", "44100",
         "-acodec", "pcm_s16le", str(dst_wav)])
    return dst_wav


def keep_sound(src: Path, dst: Path) -> bool:
    """편곡할 때 다시 쓸 원곡 소리만 작게 남긴다 (3-10): 동영상은 화면을 버리고 AAC 128k (4분 곡 약 4MB).
    소리가 없는 파일이거나 실패하면 False — 변환 결과에는 영향을 주지 않는다."""
    tmp = dst.with_name("tmp_" + dst.name)
    try:
        _sh(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-map", "0:a:0", "-vn", "-map_metadata", "-1",
             "-ac", "2", "-ar", "44100", "-c:a", "aac", "-b:a", "128k", str(tmp)])
        tmp.replace(dst)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[pipeline] original sound not kept: {str(e)[-300:]}", file=sys.stderr)
        tmp.unlink(missing_ok=True)
        return False


def duration_seconds(wav: Path) -> float:
    out = _sh(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(wav)])
    return float(out.strip() or 0)


def cut_audio(src: Path, dst: Path, start: float, seconds: float) -> Path:
    """소리의 한 부분만 wav 로 (마디 다시 듣기, relisten.py)."""
    _sh(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{seconds:.3f}", "-i", str(src), "-vn",
         "-ac", "2", "-ar", "44100", str(dst)])
    return dst


def separate(wav: Path, out_dir: Path, device: str) -> Path:
    """Demucs htdemucs_6s -> out_dir/{vocals,guitar,bass,drums,other,piano}.wav"""
    tmp = out_dir / "_demucs"
    # Demucs 는 소리를 무작위로 조금 밀어 넣고 나눈다 → 씨앗을 고정해야 같은 곡이 늘 같은 악보가 된다
    run = "import random, torch; random.seed(0); torch.manual_seed(0); from demucs.separate import main; main()"
    _sh([sys.executable, "-c", run, "-n", "htdemucs_6s", "-d", device, "-o", str(tmp), str(wav)])
    produced = next(tmp.glob("htdemucs_6s/*"))
    out_dir.mkdir(parents=True, exist_ok=True)
    for f in produced.glob("*.wav"):
        shutil.move(str(f), out_dir / f.name)
    shutil.rmtree(tmp, ignore_errors=True)
    missing = [s for s in STEMS if not (out_dir / f"{s}.wav").exists()]
    if missing:
        raise RuntimeError(f"Demucs did not produce stems: {missing}")
    return out_dir


def stem_levels(stems: Path, above: float = 0) -> dict[str, dict]:
    """악기마다 {"share": 소리 나는 칸에서 평균 에너지 비율, "active": 이 악기가 뚜렷한 칸의 비율}. above(Hz): 그 위 소리만."""
    import numpy as np
    import soundfile as sf
    names = [n for n in (*STEMS, "other") if (stems / f"{n}.wav").exists()]
    energy = {}
    for n in names:
        y, sr = sf.read(str(stems / f"{n}.wav"), dtype="float32", always_2d=True)
        y = y.mean(axis=1)
        if above:
            from scipy.signal import butter, sosfiltfilt
            y = sosfiltfilt(butter(4, above, "high", fs=sr, output="sos"), y)
        hop = sr // 2
        k = len(y) // hop
        energy[n] = (y[: k * hop].reshape(k, hop) ** 2).mean(axis=1) if k else np.zeros(1)
    k = min(len(e) for e in energy.values())
    total = sum(e[:k] for e in energy.values())
    loud = total > max(float(total.max()) * 1e-3, 1e-8)
    out = {}
    for n in names:
        frac = energy[n][:k][loud] / total[loud] if loud.any() else np.zeros(1)
        out[n] = {"share": round(float(frac.mean()), 3), "active": round(float((frac >= ACTIVE_SHARE).mean()), 3)}
    return out


def heard(levels: dict[str, dict] | None, n: str) -> bool:
    """이 악기가 정말 들리는지 (detect_sources 의 "하나도 없으면 가장 큰 것" 은 빼고)."""
    if not levels or n not in levels:
        return False
    return (levels[n]["active"] >= PRESENT_BY_STEM.get(n, PRESENT_FRACTION)
            or (n != "bass" and levels[n]["share"] >= PRESENT_SHARE))


def detect_sources(levels: dict[str, dict]) -> list[str]:
    """들리는 악기만 (STEMS 안에서). 아무것도 못 찾으면 가장 큰 소리 하나."""
    found = [n for n in STEMS if heard(levels, n)]
    if not found:
        found = [max((n for n in STEMS if n in levels), key=lambda n: levels[n]["share"])]
    if set(found) <= {"bass", "drums"}:
        top = max((n for n in ("guitar", "piano", "vocals") if n in levels), key=lambda n: levels[n]["share"], default=None)
        if top and levels[top]["share"] >= LEAD_FLOOR and levels[top]["share"] >= levels.get("other", {}).get("share", 0):
            found.append(top)
    elif "vocals" in found and set(found) & {"bass", "drums"} and not set(found) & {"guitar", "piano"}:
        # 노래가 소리의 절반이라 반주 악기가 문턱에 못 미친 밴드 곡('비가 오는 날엔' 노래 48%·기타 5%): 노래·베이스·드럼만 적혔다.
        # other 가 더 크면 신스 반주라 run 의 multi.backing 이 맡는다
        top = max((n for n in ("guitar", "piano") if n in levels), key=lambda n: levels[n]["share"], default=None)
        if top and levels[top]["share"] >= LEAD_FLOOR and levels[top]["share"] >= levels.get("other", {}).get("share", 0):
            found.append(top)
    return sorted(found)


def hear_past_bass(stems: Path, levels: dict[str, dict]) -> dict[str, dict]:
    """베이스·드럼만 나온 곡을 BASS_TOP 위 소리로 다시 재 본다. 베이스가 크게 울리는 반주 음원은 에너지의 90% 가 250Hz
    아래라 귀에는 또렷한 기타·멜로디가 '안 들림' 이 된다('꿈꾸던 어른' 6카포 반주 영상: 기타 3%·other 6% → 12%·30%).
    기타·피아노·노래·멜로디 악기가 하나라도 들리면 그 값으로 바꾼 levels, 아니면 받은 그대로."""
    import multi
    sung = heard(levels, "vocals")
    if not set(detect_sources(levels)) <= {"bass", "drums"} or multi.wanted(levels, sung) or multi.lead_in_other(levels, sung):
        return levels
    high = stem_levels(stems, BASS_TOP)
    if not any(heard(high, n) for n in ("guitar", "piano", "vocals")) and not multi.lead_in_other(high, False):
        return levels
    return {n: levels[n] if n in ("bass", "drums") else high[n] for n in levels}


def transcribe_guitar(guitar_wav: Path, out_dir: Path, device: str) -> Path:
    """Guitab -> out_dir/guitar.gp5 (tab on Beat This! beat grid)."""
    _sh(["guitab", "--audio", str(guitar_wav), "--out_dir", str(out_dir), "--name", "guitar", "--device", device])
    gp5 = out_dir / "guitar.gp5"
    if not gp5.exists():
        found = list(out_dir.glob("*.gp5"))
        if not found:
            raise RuntimeError("Guitab produced no .gp5 file")
        gp5 = found[0]
    return gp5


def transcribe_guitar_gaps(guitar_wav: Path, out_mid: Path, device: str) -> Path | None:
    """기타 전용 모델 (hf_midi_transcription, PRD 의 "GAPS") -> MIDI. 못 쓰면 None."""
    try:
        _sh(["midi_transcription", str(guitar_wav), str(out_mid), "--instrument", "guitar", "--device", device])
        return out_mid
    except Exception as e:  # noqa: BLE001 — optional stage
        print(f"[pipeline] GAPS skipped: {e}", file=sys.stderr)
        return None


def guitar_notes(guitar_wav: Path, out_dir: Path, device: str, weak: list | None = None, solo: bool = False) -> list | None:
    """기타 음표 [[시작 초, 끝 초, 음], ...]. 영상 TAB 정답 5곡 모두에서 Guitab 보다 나았다 (2026-12-19, 정답 시각을 믿을 수
    있는 마디의 음표 F1 평균 69.6 -> 74.3, '아드린느' 89.0 -> 94.8). 못 쓰거나 아무것도 못 들으면 None → Guitab."""
    import crnn
    ours = crnn.guitar(guitar_wav, device, weak, solo)             # 우리가 다듬은 모델 (가중치가 있을 때만)
    if ours:
        return ours
    mid = transcribe_guitar_gaps(guitar_wav, out_dir / "gaps.mid", device)
    if not mid or not Path(mid).exists():
        return None
    import pretty_midi
    pm = pretty_midi.PrettyMIDI(str(mid))
    notes = sorted([float(n.start), float(n.end), int(n.pitch)] for i in pm.instruments for n in i.notes if 40 <= n.pitch <= 84)
    return notes or None


# 들린 악기마다 가장 나은 모델 (정답 곡 채점, docs/BENCH.md). 사람이 고르지 않는다: 원음을 나눠 들어 악기를 알아낸 뒤 정한다.
ENGINE_KO = {"ours-guitar": "기타 전용 모델", "guitab": "Guitab", "yourmt3": "다악기 모델(YourMT3+)", "ours-lead": "멜로디 전용 모델",
             "basic_pitch": "Basic Pitch", "drums": "타격 분석", "muscriptor": "MuScriptor"}


def engines_used(srcs: list[str], multi_by: str | None, guitar_by: str | None, lead_by: str | None,
                 heard_parts: dict) -> dict[str, str]:
    """{파트: 쓴 모델} — 화면이 "원음을 듣고 고른 엔진"으로 보여 준다."""
    if multi_by in ("heard", "heard-piano"):
        return {s: "muscriptor" for s in srcs}
    out = {}
    for s in srcs:
        if s in heard_parts:
            out[s] = "yourmt3"
        elif s == "guitar":
            out[s] = guitar_by or "guitab"
        elif s == "lead":
            out[s] = lead_by or ("yourmt3" if multi_by in ("yourmt3", "yourmt3-lead") else "basic_pitch")
        elif s == "piano":
            out[s] = "yourmt3" if multi_by in ("yourmt3", "yourmt3-piano") else "basic_pitch"
        else:
            out[s] = "drums" if s == "drums" else "basic_pitch"
    return out


def correct_fingering(gp5: Path, out_gp5: Path, level: str) -> dict:
    import fingering
    return fingering.correct(str(gp5), str(out_gp5), level)


ARRANGEMENTS = ("score", *PARTS, "custom")


def arrange(an: dict, out_base: Path, arrangement: str, instrument: str, level: str, title: str,
            parts: list[dict] | None = None, edits: list[dict] | None = None) -> dict:
    import levels
    import edits as E
    import fretted
    levels.ACTIVE = levels.extra(level)            # 중급·입문: 바탕 난이도로 편곡한 뒤 edits.apply_parts 에서 덜어 낸다
    tuned = E.tuning(edits, an.get("tuning"))
    fretted.CURRENT = tuned              # 기타 조율: TAB·GP5 의 줄·프렛 (set_tuning)
    try:
        summary = _arrange_song(an, out_base, arrangement, instrument, level, title, parts, edits)
    finally:
        levels.ACTIVE = None
        fretted.CURRENT = "standard"
        import marks
        marks.ACTIVE = None
    if tuned != "standard":
        summary["tuning"] = tuned
    if levels.extra(level):
        summary["level_step"] = level
    return summary


TITLE_WIDTH = 52   # 악보 첫 쪽 제목 한 줄 (한글은 두 칸)


def sheet_title(title: str) -> str:
    """악보에 적을 제목: 영상 제목처럼 길면 '｜' 앞쪽만, 그래도 길면 줄인다 (캐롤 메들리: 제목이 쪽 밖으로 넘쳤다)."""
    import re
    width = lambda t: sum(2 if ord(c) > 0x2E7F else 1 for c in t)                   # noqa: E731
    title = (title or "").strip() or "소리악보"
    if width(title) <= TITLE_WIDTH:
        return title
    head = next((h.strip() for h in re.split(r"[|｜]", title) if width(h.strip()) >= 4), title)
    if width(head) > TITLE_WIDTH:
        while width(head) > TITLE_WIDTH - 1:
            head = head[:-1]
        head = head.rstrip() + "…"
    return head


def _arrange_song(an: dict, out_base: Path, arrangement: str, instrument: str, level: str, title: str,
                  parts: list[dict] | None, edits: list[dict] | None) -> dict:
    import edits as E
    import levels
    import relisten
    title = sheet_title(title)
    an, rest = relisten.apply(an, edits)           # 원음을 다시 듣고 고친 마디 (3-17): 채보 결과부터 바꾼다
    shift, rest = E.split_song(rest)
    if shift:                                      # 곡 전체 조옮김: 채보 결과를 옮긴 뒤 새 조로 편곡
        an = E.shift_analysis(an, shift)
    import written
    if written.wanted(an, arrangement, level):     # 올린 악보(PDF·사진·MusicXML)의 파트 그대로 (3-12)
        summary = written.build(an, arrangement, instrument, out_base, title, rest, shift)
    else:
        summary = _arrange(an, out_base, arrangement, instrument, levels.base(level), title, parts, rest, shift)
    summary["edits"] = E.describe(edits)
    from engine_version import ENGINE_VERSION
    summary["engine_version"] = ENGINE_VERSION
    if shift:
        summary["transpose"] = shift
        E.note_shift(summary.get("parts_json"), shift)
    return summary


def _arrange(an: dict, out_base: Path, arrangement: str, instrument: str, level: str, title: str,
             parts: list[dict] | None, edits: list[dict], shift: int) -> dict:
    if arrangement == "score":
        from score import build_score
        return build_score(an, level, out_base, title, edits)
    if arrangement == "custom":
        import orchestrate
        return orchestrate.build(an, parts or [], level, out_base, title, edits)
    from ensemble import build_ensemble
    return build_ensemble(an, out_base, PARTS[arrangement], instrument, level, title, edits)


def arrange_label(arrangement: str, parts: list[dict] | None) -> str:
    if arrangement == "score":
        return "총보 만들기"
    if arrangement == "custom":
        import orchestrate
        return f"편곡 ({orchestrate.describe(orchestrate.validate(parts or []))})"
    return f"{PARTS[arrangement]}중주 편곡"


def _base(level: str) -> str:
    import levels
    return levels.base(level)


def _check(arrangement: str, level: str, parts: list[dict] | None) -> None:
    if arrangement not in ARRANGEMENTS:
        raise ValueError(f"arrangement must be one of {ARRANGEMENTS}, got {arrangement}")
    import levels
    if level not in levels.LEVELS:
        raise ValueError(f"level must be one of {levels.LEVELS}, got {level}")
    if arrangement == "custom":
        import orchestrate
        orchestrate.validate(parts or [])


def render_pdf(musicxml: Path, pdf: Path) -> Path:
    """MuseScore 3 CLI, headless. 인쇄용(<이름>_print.musicxml: 기타 TAB 보표·한 줄 4마디, score.print_version)이
    있으면 그것으로, 안 되면 화면용으로."""
    printed = musicxml.with_name(musicxml.stem + "_print.musicxml")
    if printed.exists():
        try:
            if ">x</notehead>" in printed.read_text(encoding="utf-8"):
                printed = _tab_crosses(printed)
            _sh(["mscore3", "-o", str(pdf), str(printed)], env={"QT_QPA_PLATFORM": "offscreen"}, timeout=600)
            if pdf.exists() and pdf.stat().st_size > 0:
                return pdf
        except Exception as e:  # noqa: BLE001
            print(f"[pipeline] print version pdf failed: {e!r}", file=sys.stderr)
    _sh(["mscore3", "-o", str(pdf), str(musicxml)], env={"QT_QPA_PLATFORM": "offscreen"}, timeout=600)
    return pdf


def _tab_crosses(printed: Path) -> Path:
    """MuseScore 는 MusicXML 의 x 음머리를 TAB 보표에서 숫자 0 으로 그린다: 제 파일(.mscx)로 바꾼 뒤 그 음을
    '막은 음'(ghost)으로 적으면 X 로 그린다. 안 되면 받은 파일 그대로."""
    import re
    own = printed.with_suffix(".mscx")
    try:
        _sh(["mscore3", "-o", str(own), str(printed)], env={"QT_QPA_PLATFORM": "offscreen"}, timeout=600)
        s = own.read_text(encoding="utf-8")
        fixed = re.sub(r"<Note>(?:(?!</Note>).)*?<head>cross</head>(?:(?!</Note>).)*?</Note>",
                       lambda m: m.group(0) if "<ghost>" in m.group(0) else
                       re.sub(r"(\s*)<head>cross</head>", r"\1<head>cross</head>\1<ghost>1</ghost>", m.group(0)), s, flags=re.S)
        own.write_text(fixed, encoding="utf-8")
        return own
    except Exception as e:  # noqa: BLE001
        print(f"[pipeline] tab crosses skipped: {e!r}", file=sys.stderr)
        return printed


def render_tab_pdf(gp5: Path, pdf: Path) -> Path | None:
    """TAB PDF straight from the fingering-corrected .gp5 (MuseScore 3 imports Guitar Pro files)."""
    try:
        _sh(["mscore3", "-o", str(pdf), str(gp5)], env={"QT_QPA_PLATFORM": "offscreen"}, timeout=600)
        return pdf
    except Exception as e:  # noqa: BLE001 — optional output
        print(f"[pipeline] TAB PDF skipped: {e}", file=sys.stderr)
        return None


# ---------- whole run -----------------------------------------------------------------------------------------
def run(src: str | Path, workdir: str | Path, arrangement: str = "score", instrument: str = "guitar",
        level: str = "easy", title: str = "소리악보", device: str = "cuda", progress: Progress = _noop,
        parts: list[dict] | None = None, chord_sheet: list[str] | None = None,
        sources: list[str] | None = None, pages: list[Path] | None = None, lyrics_sheet: str | None = None,
        multi_model: Callable[[Path], list] | None = None, video_score: bool = False,
        analysis_only: bool = False, piano_heard: list | None = None, heard_all: list | None = None) -> dict:
    """Returns {"files": {name: path}, "summary": {...}, "timings": {stage: seconds}}.

    sources: None (or all four of the old vocals/guitar/bass/drums) = 자동: 악기를 나눈 뒤 실제로 들리는 악기만
    채보한다(stem_levels → detect_sources). ["guitar"] = 기타 솔로: 악기 분리 없이 원음을 바로 채보(더 빠르고 정확).
    그 밖의 목록은 사용자가 고른 그대로. 박자는 기타가 있으면 기타에서, 없으면 원음 전체에서 뽑는다.
    pages: extra photos of the same sheet (3-4), when src is a photo.
    multi_model: wav -> 음표 목록, 합주곡(3-8)용 다악기 모델 (Modal 이 넘겨준다). 없거나 실패하면 Basic Pitch.
    piano_heard: 다른 채보 모델이 피아노 한 대로 들은 음표 [[시작 초, 끝 초, 음, program], ...] (관리자 시험 엔진).
    음은 그대로 쓰고 박자·마디·코드는 우리 것으로.
    heard_all: 다른 채보 모델이 곡 전체에서 들은 음표 (같은 모양) — 파트를 나눠 쓰고(multi.parts) 박자·코드는 우리 것으로.
    analysis_only: 채보 결과(analysis)까지만 만들고 {"analysis": an} 을 돌려준다 (영상 악보와 합칠 때, 3-11).
    """
    _check(arrangement, level, parts)
    if video_score and Path(src).suffix.lower() in VIDEO_EXT:    # 영상 속 악보 그대로 (3-9). 못 읽으면 소리로
        try:
            return run_sheet(src, workdir, arrangement, instrument, level, title, progress, parts, chord_sheet, sources,
                             None, lyrics_sheet, device=device, multi_model=multi_model)
        except Exception as e:  # noqa: BLE001
            print(f"[pipeline] score on screen not readable, using the sound: {e!r}", file=sys.stderr)
            res = run(src, workdir, arrangement, instrument, level, title, device, progress, parts, chord_sheet, sources,
                      None, lyrics_sheet, multi_model)
            res["summary"]["video_score_failed"] = str(e)[:200]
            res["summary"]["origin"] = "audio"
            return res
    if Path(src).suffix.lower() in SHEET_EXT | IMAGE_EXT:
        return run_sheet(src, workdir, arrangement, instrument, level, title, progress, parts, chord_sheet, sources, pages,
                         lyrics_sheet)
    import analysis as A
    asked = sorted({x for x in (sources or []) if x in STEMS})
    auto = not asked or set(asked) >= {"vocals", "guitar", "bass", "drums"}
    src, work = Path(src), Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    stems, tab, out = work / "stems", work / "tab", work / "out"
    for d in (stems, tab, out):
        d.mkdir(exist_ok=True)
    timings: dict[str, float] = {}

    def stage(name: str, msg: str):
        progress(name, STAGE_PROGRESS[name], msg)
        timings[name] = time.time()

    stage("extracting", "소리 추출")
    wav = extract_audio(src, work / "input.wav")
    printed_meter = None
    meter_evidence = None
    if level == "faithful" and src.suffix.lower() in VIDEO_EXT and not analysis_only:
        try:
            import video_sheet
            meter_evidence = video_sheet.read_meter(src, work / "printed_meter", details=True)
            printed_meter = meter_evidence.get('signature') if meter_evidence else None
        except Exception as e:  # noqa: BLE001 — a video need not contain notation
            print(f"[pipeline] printed meter unavailable: {e!r}", file=sys.stderr)

    levels, faint = None, False
    if asked == ["guitar"]:
        stage("separating", "기타 솔로: 악기 분리 건너뜀")
        shutil.copy(wav, stems / "guitar.wav")
        srcs = ["guitar"]
    else:
        stage("separating", "악기 분리 (Demucs)")
        separate(wav, stems, device)
        levels = stem_levels(stems)
        if auto and not piano_heard:
            measured, levels = levels, hear_past_bass(stems, levels)
            faint = levels is not measured
        srcs = ["piano"] if piano_heard else detect_sources(levels) if auto else asked

    import multi
    import verify
    checked: list[tuple[list, dict | None]] = []      # 재검증한 파트마다 (음, 기록) (verify.py)
    notes, multi_by, words, lead_by = None, None, None, None
    heard_parts: dict = {}
    if heard_all:
        heard_parts, multi_by = multi.parts(heard_all), "heard"
        sung = any(n[3] in multi.VOICE for n in heard_all)
        srcs = sorted({"melody": "vocals" if sung else "lead"}.get(k, k) for k in heard_parts)
        stage("transcribing", "채보 (" + "·".join(STEM_KO[x] for x in srcs) + ") · 코드 추출")
    elif piano_heard:
        notes, multi_by = piano_heard, "heard-piano"
        stage("transcribing", "채보 (피아노) · 코드 추출")
    elif auto and multi.wanted(levels, heard(levels, "vocals")):      # 노래 없이 현·관악기가 주된 곡: 나누지 않은 원음을 통째로 (3-8)
        srcs = ["lead", "piano"]
        stage("transcribing", "채보 (합주곡: 멜로디·화음) · 코드 추출")
        try:
            if multi_model is None:
                raise RuntimeError("no multi-instrument model here")
            (notes, rep), multi_by = verify.multi(wav, multi_model, ensemble=True), "yourmt3"
            checked.append((notes, rep))
        except Exception as e:  # noqa: BLE001 — 모델 서버가 안 되면 대신할 것이 있다
            print(f"[pipeline] multi-instrument model skipped: {e!r}", file=sys.stderr)
        if not notes:
            notes, multi_by = multi.basic_pitch_notes(wav), "basic_pitch"
    else:
        if auto and multi.lead_in_other(levels, heard(levels, "vocals")):   # 반주 음원(MR): 멜로디 악기는 other 에
            srcs = sorted(set(srcs) | {"lead"})
        stage("transcribing", "채보 (" + "·".join(STEM_KO[x] for x in srcs) + ") · 코드 추출"
              + (" · 가사" if "vocals" in srcs else ""))
        if auto and "vocals" in srcs and "lead" not in srcs and multi_model is not None:
            try:                                 # 보컬 스템이 노래인지, 노래를 대신하는 악기(색소폰 반주 등)인지
                import lyrics as L
                words, sure = L.listen(str(stems / "vocals.wav"), device)
                if not multi.is_sung(sure, levels["vocals"]["active"] * duration_seconds(wav)):
                    notes = multi_model(wav)
                    if notes:
                        srcs, multi_by = sorted(set(srcs) - {"vocals"} | {"lead"}), "yourmt3-lead"
            except Exception as e:  # noqa: BLE001 — 안 되면 예전처럼 보컬로
                print(f"[pipeline] sung check skipped: {e!r}", file=sys.stderr)
        if auto and multi.solo_piano(srcs, heard(levels, "vocals")):        # 피아노 독주: 원음 전체를 다악기 모델로
            try:
                if multi_model is None:
                    raise RuntimeError("no multi-instrument model here")
                (notes, rep), multi_by = verify.multi(wav, multi_model), "yourmt3-piano"
                checked.append((notes, rep))
            except Exception as e:  # noqa: BLE001 — 안 되면 피아노 스템 Basic Pitch
                print(f"[pipeline] multi-instrument model skipped (piano): {e!r}", file=sys.stderr)
        if "lead" in srcs and not notes:
            try:                                 # 멜로디는 다악기 모델로 (베이스·드럼은 분리한 스템 그대로)
                if multi_model is None:
                    raise RuntimeError("no multi-instrument model here")
                notes, multi_by = multi_model(wav), "yourmt3-lead"
            except Exception as e:  # noqa: BLE001 — 안 되면 other 스템을 Basic Pitch 로
                print(f"[pipeline] multi-instrument model skipped (lead): {e!r}", file=sys.stderr)
        if "lead" in srcs:                       # 멜로디 전용 모델이 있으면 그 음으로 (crnn.py)
            import crnn
            ours = crnn.lead(stems, device)
            if ours:
                notes, multi_by, lead_by = ours, "yourmt3-lead", "ours-lead"
        if auto and "vocals" in srcs and multi_model is not None and not {"guitar", "piano", "lead"} & set(srcs) \
                and sum(levels.get(n, {}).get("share", 0) for n in ("guitar", "piano", "other")) >= PRESENT_SHARE:
            try:                                 # 신시사이저 반주처럼 여러 스템에 흩어져 하나도 못 찾은 반주 (multi.backing)
                heard_parts = multi.backing(multi_model(wav))
                srcs = sorted(set(srcs) | set(heard_parts))
            except Exception as e:  # noqa: BLE001 — 안 되면 예전처럼 노래·베이스·드럼만
                print(f"[pipeline] backing skipped: {e!r}", file=sys.stderr)
    if auto and levels and "vocals" in srcs and "drums" in srcs and "bass" not in srcs \
            and levels["bass"]["active"] >= PRESENT_FRACTION:       # 노래가 커서 문턱(40%)에 못 미친 베이스 (low_string.is_bass)
        try:
            import low_string
            if low_string.is_bass(stems / "bass.wav"):
                srcs = sorted({*srcs, "bass"})
        except Exception as e:  # noqa: BLE001 — 안 되면 예전처럼 베이스 없이
            print(f"[pipeline] bass check skipped: {e!r}", file=sys.stderr)
    own = "guitar" in srcs and "guitar" not in heard_parts
    solo = srcs == ["guitar"] and own             # 기타 한 대뿐인 곡: 분리하며 새어 나간 음까지 원음에서 듣는다 (solo.py)
    if solo and levels is not None and not faint:
        shutil.copy(wav, stems / "guitar.wav")
    weak: list = []
    gtr_notes = guitar_notes(stems / "guitar.wav", tab, device, weak, solo) if own else None
    if heard(levels, "bass") or "bass" in srcs:                    # 큰 베이스가 기타 칸으로 샌 소리일 수 있다
        weak = []
    low_notes: list = []
    if auto and gtr_notes and "bass" not in srcs:      # 일부에서만 치는 베이스: 기타가 못 내는 낮은 음이 근거 (low_string.py)
        try:
            import low_string
            low_notes = low_string.find(low_string.load(stems))
            if low_string.second_player(low_notes, gtr_notes):
                srcs = sorted({*srcs, "bass"})
            else:
                low_notes = []
        except Exception as e:  # noqa: BLE001 — 안 되면 예전처럼 베이스 없이
            low_notes = []
            print(f"[pipeline] low notes skipped: {e!r}", file=sys.stderr)
    raw_gp5 = transcribe_guitar(stems / "guitar.wav", tab, device) if own and not gtr_notes else None
    lead_notes = notes if multi_by == "yourmt3-lead" else None
    piano_notes = notes if multi_by in ("yourmt3-piano", "heard-piano") else None
    an = A.build(stems, raw_gp5, tab, srcs, mix=wav, device=device,
                 multi_notes=None if (lead_notes or piano_notes) else notes, lead_notes=lead_notes,
                 piano_notes=piano_notes, words=words, guitar_notes=gtr_notes, heard_parts=heard_parts,
                 weak_low=weak, low_notes=low_notes,
                 mix_beats=faint, printed_meter=printed_meter, meter_evidence=meter_evidence)
    if multi_by in ("yourmt3", "basic_pitch", "yourmt3-lead"):   # 합주·멜로디 악기 곡의 군더더기 음 정리 (cleanup.py)
        import cleanup
        cleanup.clean_analysis(an)
    verify.record(an, checked)                   # 재검증: 더한 음·뺀 음, 다섯 번이 갈린 마디
    if chord_sheet:                              # 코드 악보를 같이 올렸으면 그 코드로 (소리와 순서 맞춤)
        A.apply_sheet(an, chord_sheet)
    elif os.environ.get("ANTHROPIC_API_KEY"):    # 소리로 애매한 코드만 Claude 가 화성 흐름으로 고른다 (review.py)
        try:
            import review
            review.chords(an)
        except Exception as e:  # noqa: BLE001 — 검토는 덤: 실패하면 들은 그대로
            print(f"[pipeline] ai review skipped: {e!r}", file=sys.stderr)
            an["ai_review"] = {"error": f"{type(e).__name__}"[:80]}
    if lyrics_sheet:                             # 가사 악보를 같이 올렸으면 그 글자로 (받아 적은 가사 시각에 맞춤)
        import lyrics as L
        L.apply_sheet(an, lyrics_sheet)
    A.save(an, out / "analysis.json")
    if analysis_only:
        return {"analysis": an}
    fixed_gp5 = tab / f"guitar_{_base(level)}.gp5"

    stage("arranging", arrange_label(arrangement, parts))
    base = out / "score"
    summary = arrange(an, base, arrangement, instrument, level, title, parts)

    stage("rendering", "PDF 만들기 (MuseScore)")
    render_pdf(base.with_suffix(".musicxml"), base.with_suffix(".pdf"))
    tab_src = Path(summary["tab_gp5"]) if summary.get("tab_gp5") else (fixed_gp5 if fixed_gp5.exists() else None)
    if tab_src and tab_src != out / "tab.gp5":      # 자유 편성의 기타·우쿨렐레 TAB, 총보는 정리된 기타 TAB
        shutil.copy(tab_src, out / "tab.gp5")
    if tab_src:
        render_tab_pdf(out / "tab.gp5", out / "tab.pdf")

    stage("done", "완료")
    files = {"musicxml": base.with_suffix(".musicxml"), "midi": base.with_suffix(".mid"), "pdf": base.with_suffix(".pdf"),
             "analysis": out / "analysis.json"}
    if (out / "tab.gp5").exists():
        files["gp5"] = out / "tab.gp5"
    if (out / "tab.pdf").exists():
        files["tab_pdf"] = out / "tab.pdf"
    if summary.get("parts_json"):
        files["parts"] = Path(summary["parts_json"])

    keys = list(timings)
    secs = {k: round(timings[keys[i + 1]] - timings[k], 1) for i, k in enumerate(keys[:-1])}
    return {"files": {k: str(v) for k, v in files.items()},
            "summary": {**summary, "fingering": an["fingering"].get(_base(level), {}), "arrangement": arrangement,
                        "chord_sheet": an.get("chord_sheet"), "sources": srcs, "detected": auto and levels is not None,
                        "filled": {k: v.get("notes", 0) for k, v in (an.get("filled") or {}).items()}, "ai_review": an.get("ai_review"), "verify": an.get("verify"), "stem_levels": levels, "multi": multi_by, "lead": an.get("lead"),
                        "engines": engines_used(srcs, multi_by, "ours-guitar" if gtr_notes else None, lead_by, heard_parts), "lyrics": len(an.get("lyrics") or []), "lyrics_sheet": an.get("lyrics_sheet"),
                        "tempo_fix": an.get("tempo_fix", 1.0),
                        "printed_meter": an.get("printed_meter"),
                        "instrument": instrument, "level": level},
            "timings": secs}


def run_sheet(src: str | Path, workdir: str | Path, arrangement: str, instrument: str, level: str, title: str,
              progress: Progress = _noop, parts: list[dict] | None = None, chord_sheet: list[str] | None = None,
              sources: list[str] | None = None, pages: list[Path] | None = None, lyrics_sheet: str | None = None,
              device: str = "cuda", multi_model: Callable[[Path], list] | None = None) -> dict:
    """Sheet music in (3-4): MusicXML/MIDI/GP5, or PDF/photos read by Audiveris -> analysis.json -> arrangement.
    No audio stages; the stage names are kept so the web progress bar works (it relabels them for sheet jobs).
    영상 속 악보(3-9)는 악보를 읽는 동안 같은 영상의 소리도 채보해(다른 스레드, GPU) 악보에 없는 베이스·드럼·빠르기·
    코드를 더한다 (merge.py, 3-11). 소리 채보가 안 되거나 박을 못 맞추면 악보만으로."""
    import analysis as A
    import sheet_import as SI
    src, work = Path(src), Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    out = work / "out"
    out.mkdir(exist_ok=True)
    timings: dict[str, float] = {}

    def stage(name: str, msg: str):
        progress(name, STAGE_PROGRESS[name], msg)
        timings[name] = time.time()

    if src.suffix.lower() in VIDEO_EXT:
        import threading

        import merge as MG
        import video_sheet as VS
        sound: dict = {}

        def hear():                             # 같은 영상의 소리 채보 (악보 읽기와 동시에)
            try:
                sound["an"] = run(src, work / "sound", "score", instrument, level, title, device,
                                  multi_model=multi_model, analysis_only=True)["analysis"]
            except Exception as e:  # noqa: BLE001 — 소리는 덤: 실패해도 악보는 그대로
                sound["error"] = f"{type(e).__name__}: {e}"[:200]
                print(f"[pipeline] sound transcription for merge failed: {e!r}", file=sys.stderr)
        th = threading.Thread(target=hear, daemon=True)
        th.start()
        stage("extracting", "영상 속 악보 읽기 · 소리 채보")
        try:
            sheet = VS.read(src, work)
        except Exception:
            # Finish the in-flight GPU pass before starting audio fallback.
            # Two concurrent passes in one container can exhaust GPU memory.
            th.join()
            raise
        stage("transcribing", "음표·코드 정리 · 악보와 소리 맞추기")
        an = SI.build_sheet(sheet, src.name, sources)
        th.join()
        if sound.get("an"):
            try:
                an = MG.merge(an, sound["an"])
            except Exception as e:  # noqa: BLE001 — 합치기가 실패해도 읽은 악보는 살린다
                print(f"[pipeline] merge failed: {e!r}", file=sys.stderr)
                an["merged"] = {"ok": False, "reason": f"{type(e).__name__}: {e}"[:200]}
        else:
            an["merged"] = {"ok": False, "reason": sound.get("error", "소리 채보 없음")}
    else:
        if src.suffix.lower() in IMAGE_EXT:
            stage("extracting", "악보 읽기 (Audiveris)")
            sheet_file = SI.recognize(src, work / "omr", pages)
        else:
            stage("extracting", "악보 파일 읽기")
            sheet_file = src
        stage("transcribing", "음표·코드 정리")
        an = SI.build(sheet_file, sources)
        info = work / "omr" / "info.json"
        if info.exists():                         # 못 읽은 마디 (sheet_pages)
            import json
            an["sheet"].update(json.loads(info.read_text(encoding="utf-8")))
    if chord_sheet:
        A.apply_sheet(an, chord_sheet)
    if lyrics_sheet:
        import lyrics as L
        L.apply_sheet(an, lyrics_sheet)
    A.save(an, out / "analysis.json")

    stage("arranging", arrange_label(arrangement, parts))
    base = out / "score"
    summary = arrange(an, base, arrangement, instrument, level, title, parts)

    stage("rendering", "PDF 만들기 (MuseScore)")
    render_pdf(base.with_suffix(".musicxml"), base.with_suffix(".pdf"))
    files = {"musicxml": base.with_suffix(".musicxml"), "midi": base.with_suffix(".mid"), "pdf": base.with_suffix(".pdf"),
             "analysis": out / "analysis.json"}
    if summary.get("tab_gp5"):
        gp5 = Path(summary["tab_gp5"])
        files["gp5"] = gp5
        if render_tab_pdf(gp5, out / "tab.pdf"):
            files["tab_pdf"] = out / "tab.pdf"
    if summary.get("parts_json"):
        files["parts"] = Path(summary["parts_json"])
    stage("done", "완료")
    keys = list(timings)
    secs = {k: round(timings[keys[i + 1]] - timings[k], 1) for i, k in enumerate(keys[:-1])}
    return {"files": {k: str(v) for k, v in files.items()},
            "summary": {**summary, "arrangement": arrangement, "instrument": instrument, "level": level,
                        "origin": "sheet", "sheet": an.get("sheet"), "sources": an["sources"],
                        "chord_sheet": an.get("chord_sheet"), "merged": an.get("merged")},
            "timings": secs}


def rearrange(analysis_json: str | Path, workdir: str | Path, arrangement: str = "custom", instrument: str = "guitar",
              level: str = "easy", title: str = "소리악보", progress: Progress = _noop,
              parts: list[dict] | None = None, chord_sheet: list[str] | None = None,
              edits: list[dict] | None = None, lyrics_sheet: str | None = None, sung: bool = False) -> dict:
    """Another arrangement of an already transcribed song (seconds, no GPU): analysis.json -> score + PDF.
    edits: 3-3 partial edits ("bar 12 melody 2nd note -> A"), applied after rhythm cleanup, before notation."""
    _check(arrangement, level, parts)
    import analysis as A
    an = A.load(analysis_json)
    if sung and an.get("origin") != "sheet":       # 예전 채보라도 새로 편곡하는 악보는 새 방식으로 (가사·노래 높이, lyrics.sing)
        an["sung"] = 1
    if chord_sheet:
        A.apply_sheet(an, chord_sheet)
    if lyrics_sheet:
        import lyrics as L
        L.apply_sheet(an, lyrics_sheet)
    work = Path(workdir)
    work.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    progress("arranging", STAGE_PROGRESS["arranging"], arrange_label(arrangement, parts))
    base = work / "score"
    summary = arrange(an, base, arrangement, instrument, level, title, parts, edits)
    t1 = time.time()
    progress("rendering", STAGE_PROGRESS["rendering"], "PDF 만들기 (MuseScore)")
    render_pdf(base.with_suffix(".musicxml"), base.with_suffix(".pdf"))
    files = {"musicxml": base.with_suffix(".musicxml"), "midi": base.with_suffix(".mid"), "pdf": base.with_suffix(".pdf")}
    if chord_sheet or lyrics_sheet:                # 코드·가사를 바꿨으면 바뀐 분석 파일을 이 작업의 것으로
        A.save(an, work / "analysis.json")
        files["analysis"] = work / "analysis.json"
    if summary.get("tab_gp5"):                     # 기타·우쿨렐레 파트가 있으면 그 TAB
        gp5 = Path(summary["tab_gp5"])
        files["gp5"] = gp5
        if render_tab_pdf(gp5, work / "tab.pdf"):
            files["tab_pdf"] = work / "tab.pdf"
    if summary.get("parts_json"):
        files["parts"] = Path(summary["parts_json"])
    return {"files": {k: str(v) for k, v in files.items()},
            "summary": {**summary, "arrangement": arrangement, "instrument": instrument, "level": level,
                        "chord_sheet": an.get("chord_sheet"), "lyrics_sheet": an.get("lyrics_sheet"),
                        **({"verify": an["verify"]} if an.get("verify") else {})},
            "timings": {"arranging": round(t1 - t0, 1), "rendering": round(time.time() - t1, 1)}}


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser(description="로컬 실행: python engine/pipeline.py 곡.mp3 --out work/ --arrangement trio")
    ap.add_argument("src")
    ap.add_argument("--out", default="work")
    ap.add_argument("--arrangement", choices=("score", "duet", "trio", "quartet", "custom"), default="score")
    ap.add_argument("--sources", default="", help="곡에 있는 파트, 쉼표로 (vocals,guitar,bass,drums,piano). 비우면 자동 감지")
    ap.add_argument("--parts", default=None, help='custom: JSON [{"role":"melody","instrument":"flute"}, ...]')
    ap.add_argument("--instrument", choices=("guitar", "classical"), default="guitar")
    ap.add_argument("--level", choices=("faithful", "medium", "easy", "beginner"), default="easy")
    ap.add_argument("--title", default=None)
    ap.add_argument("--device", default="cuda")
    a = ap.parse_args()
    res = run(a.src, a.out, a.arrangement, a.instrument, a.level, a.title or Path(a.src).stem, a.device,
              progress=lambda s, p, m: print(f"[{p:3d}%] {s}: {m}", flush=True),
              parts=json.loads(a.parts) if a.parts else None,
              sources=[x.strip() for x in a.sources.split(",") if x.strip()] or None)
    print(json.dumps(res, ensure_ascii=False, indent=1))
