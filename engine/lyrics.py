"""가사: 가사 악보(사진·PDF 에서 읽은 글)를 보컬 음표에 싣는다. 음원에서 받아 적은 글자는 악보에 싣지 않고
(흘려 부른 가사는 사람도 못 알아듣는다 — 사용자 판단, 2026-12-15), 부른 위치를 맞추는 데만 쓴다.
보컬 소리 → Whisper(OpenAI, MIT) 단어 시각 → 음절 → apply_sheet 로 악보 글자를 그 시각에 → 멜로디 음표에 한 음절씩.

    transcribe(vocals.wav, device)  -> [(start, end, "단어"), ...]       (초)
    syllables(words)                -> [(time, "음"), ...]              한글·한자·가나는 글자마다, 영어는 단어마다
    to_ticks(syllables, grid)       -> [[tick, "음"], ...]              analysis.json 의 "lyrics" (격자 틱, 편곡 전 좌표)
    attach(melody_events, lyrics, off) -> {음표 시작 틱: "음"}          score.py 가 보컬 음표에 붙인다

Whisper 가 노래 가사를 완벽히 받아 적지는 못한다(특히 화음·효과가 많은 구간). 그래서 확신이 낮은 구간·
반주만 있는 구간에서 흔히 지어내는 문장("시청해 주셔서 감사합니다" 등)은 버리고, 멜로디 음표 가까이에 있는 음절만 붙인다.
"""
from __future__ import annotations

import re
import sys

TPB = 960
GRID = 240
MODEL = "turbo"          # large-v3-turbo: large-v3 에 가까운 정확도, 훨씬 빠름 (가중치는 이미지 빌드 때 받음)

# 반주·무음 구간에서 Whisper 가 지어내는 대표 문장 (방송 자막 학습의 흔적)
HALLUCINATIONS = ("시청해 주셔서", "시청해주셔서", "구독", "좋아요", "자막", "MBC", "KBS", "SBS", "뉴스",
                  "Thank you for watching", "Thanks for watching", "Subtitles by", "subscribe", "Amara.org")
_SYL = re.compile(r"[가-힣぀-ヿ一-鿿]")     # 한글 음절, 가나, 한자: 한 글자 = 한 음
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?")


def transcribe(wav: str, device: str = "cuda") -> list[tuple[float, float, str]]:
    return listen(wav, device)[0]


def listen(wav: str, device: str = "cuda") -> tuple[list[tuple[float, float, str]], int]:
    """(낱말, 확신 있게 받아 적은 음절 수). 악기 소리에서 지어낸 글자는 확률이 낮거나 여러 번 다시 시도한 끝에 나와서
    둘째 값으로 노래인지 악기인지 가른다(multi.is_sung). 낱말 수는 돌릴 때마다 달라 못 쓴다."""
    import whisper
    model = whisper.load_model(MODEL, device=device)
    try:
        res = model.transcribe(wav, word_timestamps=True, condition_on_previous_text=False, fp16=device == "cuda",
                               no_speech_threshold=0.6, compression_ratio_threshold=2.2,
                               hallucination_silence_threshold=2.0, verbose=None)
    finally:
        del model
        if device == "cuda":
            import torch
            torch.cuda.empty_cache()
    words, sure = [], 0
    for seg in res.get("segments", []):
        text = seg.get("text", "")
        if seg.get("no_speech_prob", 0) > 0.6 and seg.get("avg_logprob", 0) < -0.8:
            continue
        if any(h.lower() in text.lower() for h in HALLUCINATIONS):
            continue
        if seg.get("avg_logprob", -9) > -0.6 and seg.get("temperature", 1) <= 0.2:
            sure += len(syllables([(0.0, 0.0, w["word"]) for w in seg.get("words", [])]))
        for w in seg.get("words", []):
            if w.get("probability", 1) < 0.2:
                continue
            words.append((float(w["start"]), float(w["end"]), w["word"].strip()))
    print(f"[lyrics] {res.get('language')} · {len(words)} words, {sure} sure syllables", file=sys.stderr)
    return words, sure


def syllables(words: list[tuple[float, float, str]]) -> list[tuple[float, str]]:
    out = []
    for start, end, word in words:
        sy = _SYL.findall(word)
        if not sy:                                         # 영어 등: 단어 하나가 한 음
            sy = _WORD.findall(word)
            if not sy:
                continue
        step = (end - start) / len(sy)
        out += [(start + i * step, s) for i, s in enumerate(sy)]
    return out


def to_ticks(syls: list[tuple[float, str]], grid) -> list[list]:
    return [[int(grid.ticks(t)), s] for t, s in syls]


def _join(a: str, b: str) -> str:
    return a + b if _SYL.match(b) and _SYL.match(a[-1:]) else f"{a} {b}"


def attach(melody: list, lyrics: list, off: int = 0, keep_all: bool = False) -> dict[int, str]:
    """멜로디 음표(악보 좌표, 마디 1 = 틱 0)마다 한 음절. 음절 시각에서 가까운 빈 음표(한 박 안, 없으면 두 박 안의
    다음 음표)에 붙이고, 그런 음표가 없으면 바로 앞 음표가 아직 울리는 중일 때만 그 음표에 이어 붙인다(빠르게 부른 구간).
    keep_all: 가사 악보에서 온 가사 — 한 글자도 버리지 않는다(붙일 데가 없으면 앞 음표에, 맨 앞이면 다음 음표에)."""
    spans = {int(t): int(length) for t, length, ps in melody if len(ps) == 1}
    notes = sorted(spans)
    out: dict[int, str] = {}
    i, last = 0, None
    waiting: list[str] = []                          # 첫 음표 전에 온 글자 (keep_all)
    for tick, text in sorted((int(t) + off, s) for t, s in lyrics):
        while i < len(notes) and notes[i] < tick - TPB // 2:
            i += 1
        cand = [j for j in (i, i + 1) if j < len(notes) and abs(notes[j] - tick) <= TPB]
        if not cand and i < len(notes) and notes[i] - tick <= 2 * TPB and (last is None or tick >= last + spans[last]):
            cand = [i]
        if cand:
            j = min(cand, key=lambda j: abs(notes[j] - tick))
            out[notes[j]] = "".join(waiting) + text if waiting else text
            waiting = []
            last, i = notes[j], j + 1
        elif last is not None and (keep_all or (tick < last + spans[last] + GRID and len(out[last]) < 8)):
            out[last] = _join(out[last], text)
        elif keep_all:
            waiting.append(text)
    return out


def sheet_syllables(text: str) -> list[str]:
    """가사 악보(사진·PDF 에서 읽은 글)를 부르는 순서의 음절로. 한글은 글자마다, 영어는 단어마다."""
    out = []
    for word in text.split():
        sy = _SYL.findall(word) or _WORD.findall(word)
        out += sy
    return out


def apply_sheet(an: dict, text: str) -> dict:
    """가사 악보의 글자를 받아 적은 가사(an["lyrics"])의 시각에 맞춰 넣는다. 제자리에서 고치고 통계를 돌려준다.

    받아 적은 음절과 악보 음절을 글자 단위로 맞춰(difflib) 같은 글자는 그 시각, 틀리게 들은 글자는 그 구간의 시각을
    나눠 쓰고, 못 들은 글자는 앞뒤 맞은 글자 사이에 고르게 넣는다. 받아 적은 가사가 없으면 멜로디 음표에 차례로 한 음절씩.
    처음 받아 적은 가사는 an["lyrics_heard"] 에 남겨, 다른 가사 악보로 다시 맞출 수 있게 한다."""
    import difflib
    sheet = sheet_syllables(text)[:3000]
    heard = an.get("lyrics_heard")
    if heard is None:
        heard = an["lyrics_heard"] = list(an.get("lyrics") or [])
    heard = sorted([int(t), s] for t, s in heard)
    if not sheet:
        return {"syllables": 0}
    if len(heard) < 8:                                   # 받아 적은 가사가 거의 없음: 멜로디 음표에 차례로
        onsets = sorted({int(t) for t, _, ps in an.get("melody", []) if ps})
        an["lyrics"] = [[t, s] for t, s in zip(onsets, sheet)]
        stats = {"syllables": len(sheet), "matched": 0, "placed": len(an["lyrics"]), "mode": "melody"}
        an["lyrics_sheet"] = stats
        return stats
    ticks = [t for t, _ in heard]
    sm = difflib.SequenceMatcher(None, [s for _, s in heard], sheet, autojunk=False)
    placed: list[list] = []
    matched = 0
    for op, i1, i2, j1, j2 in sm.get_opcodes():
        n = j2 - j1
        if op == "equal":
            placed += [[ticks[i1 + k], sheet[j1 + k]] for k in range(n)]
            matched += n
        elif op == "replace":                            # 틀리게 들은 구간: 그 구간의 시각을 고르게 나눔
            a = ticks[i1]
            b = ticks[i2] if i2 < len(ticks) else ticks[i2 - 1] + GRID * (i2 - i1)
            placed += [[int(a + (b - a) * k / n), sheet[j1 + k]] for k in range(n)]
        elif op == "insert":                             # 못 들은 글자: 앞뒤 사이에
            a = ticks[i1 - 1] if i1 > 0 else max(0, ticks[0] - GRID * 2 * n)
            b = ticks[i1] if i1 < len(ticks) else ticks[-1] + GRID * 2 * (n + 1)
            placed += [[int(a + (b - a) * (k + 1) / (n + 1)), sheet[j1 + k]] for k in range(n)]
    an["lyrics"] = placed
    stats = {"syllables": len(sheet), "matched": matched, "placed": len(placed), "mode": "aligned",
             "match_ratio": round(matched / len(sheet), 2)}
    an["lyrics_sheet"] = stats
    return stats


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser(description="보컬 소리 → 가사 단어 시각")
    ap.add_argument("wav")
    ap.add_argument("--device", default="cuda")
    a = ap.parse_args()
    print(json.dumps(syllables(transcribe(a.wav, a.device)), ensure_ascii=False))
