"""가사 자동 인입: 보컬 소리 → Whisper(OpenAI, MIT) 단어 시각 → 음절 → 멜로디 음표에 한 음절씩.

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
    words = []
    for seg in res.get("segments", []):
        text = seg.get("text", "")
        if seg.get("no_speech_prob", 0) > 0.6 and seg.get("avg_logprob", 0) < -0.8:
            continue
        if any(h.lower() in text.lower() for h in HALLUCINATIONS):
            continue
        for w in seg.get("words", []):
            if w.get("probability", 1) < 0.2:
                continue
            words.append((float(w["start"]), float(w["end"]), w["word"].strip()))
    print(f"[lyrics] {res.get('language')} · {len(words)} words", file=sys.stderr)
    return words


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


def attach(melody: list, lyrics: list, off: int = 0) -> dict[int, str]:
    """멜로디 음표(악보 좌표, 마디 1 = 틱 0)마다 한 음절. 음절 시각에서 한 박 안쪽의 가장 가까운 빈 음표에 붙이고,
    그런 음표가 없으면 바로 앞 음표가 아직 울리는 중일 때만 그 음표에 이어 붙인다(빠르게 부른 구간)."""
    spans = {int(t): int(length) for t, length, ps in melody if len(ps) == 1}
    notes = sorted(spans)
    out: dict[int, str] = {}
    i, last = 0, None
    for tick, text in sorted((int(t) + off, s) for t, s in lyrics):
        while i < len(notes) and notes[i] < tick - TPB // 2:
            i += 1
        cand = [j for j in (i, i + 1) if j < len(notes) and abs(notes[j] - tick) <= TPB]
        if cand:
            j = min(cand, key=lambda j: abs(notes[j] - tick))
            out[notes[j]] = text
            last, i = notes[j], j + 1
        elif last is not None and tick < last + spans[last] + GRID and len(out[last]) < 8:
            out[last] = _join(out[last], text)
    return out


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser(description="보컬 소리 → 가사 단어 시각")
    ap.add_argument("wav")
    ap.add_argument("--device", default="cuda")
    a = ap.parse_args()
    print(json.dumps(syllables(transcribe(a.wav, a.device)), ensure_ascii=False))
