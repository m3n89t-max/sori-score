"""가사를 보컬 음표에 싣는다: 가사 악보(사진·PDF·붙여 넣은 글)가 있으면 그 글자(apply_sheet), 없으면 음원에서 들리는 대로
(사용자 결정 2026-12-29 "일단 최대한 가사가 들리는 대로"; 그 전에는 틀린 글자 때문에 싣지 않았다). sing 이 음표와 순서대로 짝짓는다.
보컬 소리 → Whisper(OpenAI, MIT) 단어 시각 → 음절 → 멜로디 음표에 한 음절씩.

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


def _initial(s: str) -> int:
    return (ord(s) - 0xAC00) // 588 if len(s) == 1 and "가" <= s <= "힣" else -1


def fix_repeats(syls: list) -> list:
    """되풀이되는 노랫말에서 한 번만 다르게 들은 글자를 여러 번 들은 쪽으로 ("거짓뿐인 너의" 다섯 번 속 "과직뿐인 너의").
    앞뒤 글자가 같은 자리가 세 번 넘게 같은 글자이고, 이 자리의 글자가 한 번뿐이며, 첫소리(초성)가 같을 때만 —
    일부러 바꿔 부른 절(가사가 정말 다른 곳)은 첫소리가 다르다."""
    from collections import Counter
    out = [[int(t), s] for t, s in syls]
    text = [s for _, s in out]
    n = len(text)
    for size in (1, 2):
        for left, right in ((3, 3), (0, 5), (5, 0)):
            seen: dict[tuple, list[int]] = {}
            for i in range(left, n - size - right + 1):
                seen.setdefault((tuple(text[i - left:i]), tuple(text[i + size:i + size + right])), []).append(i)
            for at in seen.values():
                if len(at) < 4:
                    continue
                kinds = Counter(tuple(text[i:i + size]) for i in at)
                best, times = kinds.most_common(1)[0]
                for i in at:
                    mine = tuple(text[i:i + size])
                    if times >= 3 and mine != best and kinds[mine] == 1 \
                            and all(_initial(a) == _initial(b) >= 0 for a, b in zip(mine, best)):
                        for j, s in enumerate(best):
                            out[i + j][1] = s
            text = [s for _, s in out]
    return out


SKIP_NOTE = 0.45       # 음절 없이 지나가는 음(앞 음절을 끌며 부른 음) 하나의 값. 단위는 0.44초(♩=137 의 한 박)
SHARE_NOTE = 0.7       # 한 음에 음절이 둘 (그 음을 나눈다)
FAR_SYLLABLE = 3.0     # 이보다 멀면 음표 없는 자리에서 들은 글자


def sing(melody: list, lyrics: list, raw: list, off: int, bpm: float, cell: int = GRID, keep_all: bool = False) -> tuple[list, dict[int, str]]:
    """노랫말을 멜로디 음표에 순서대로 짝짓는다 → (음절에 맞게 나눈 멜로디, {음표 시작 틱: 음절}).

    받아 적은 낱말 시각은 음절마다 정확하지 않아(낱말을 고르게 나눈 값) 가까운 음표에 하나씩 붙이면 줄줄이 밀린다.
    그래서 구절 전체의 순서를 지키며 시각 차이가 가장 작은 짝을 찾는다(동적 계획법). 음 높이·박자는 바꾸지 않는다:
    같은 높이로 이어 불러 한 음으로 합쳐진 음만, 채보가 새 시작을 들은 자리(raw)나 음절 자리에서 다시 나눈다.
    raw: 합치기 전 멜로디 [틱, 길이, [음]] (off 를 더하기 전). keep_all: 가사 악보의 글자는 하나도 버리지 않는다."""
    syl = sorted(([int(t) + off, s] for t, s in lyrics), key=lambda x: x[0])
    notes = sorted((int(t), int(l), list(p)) for t, l, p in melody)
    if not syl or not notes:
        return melody, {}
    starts = sorted({round((int(t) + off) / cell) * cell for t, _, _ in raw})
    pieces: list[tuple[int, int, int]] = []             # (시작, 길이, 몇 번째 음)
    for i, (t, l, _) in enumerate(notes):
        cuts = [t]
        for x in starts:
            if x - cuts[-1] >= cell and t + l - x >= cell and x > t:
                cuts.append(x)
        pieces += [(a, b - a, i) for a, b in zip(cuts, cuts[1:] + [t + l])]
    unit = TPB * bpm / 60 * 0.44                         # 0.44초의 틱
    far = FAR_SYLLABLE if not keep_all else 1e6

    def match(shift: float) -> list[int]:
        """음절마다 조각 번호 (없으면 -1)"""
        n, m, big = len(pieces), len(syl), 1e15
        first = {i: k for k, (_, _, i) in reversed(list(enumerate(pieces)))}
        soft = [first[i] != k for k, (_, _, i) in enumerate(pieces)]
        skip = [0.0 if s else SKIP_NOTE for s in soft]   # 나눌 수 있을 뿐인 자리는 비워도 값이 없다
        # best[k] = 지금까지의 음절을 조각 0..k 에 넣고 마지막 음절이 조각 k 에 있는 값, idle = 마지막 짝이 k 이하
        prev = [big] * (n + 1)                           # prev[k+1]: 마지막으로 쓴 조각이 k (0 = 아직 없음)
        prev[0] = 0.0
        cum = [0.0]
        for s in skip:
            cum.append(cum[-1] + s)
        back: list[list[tuple[int, int]]] = []
        for j in range(m):
            t = syl[j][0] + shift
            cur, frm = [big] * (n + 1), [(0, -1)] * (n + 1)
            low, arg = big, 0                            # min(prev[a] - cum[a]) for a <= k
            for k in range(n):
                v = prev[k] - cum[k]
                if v < low:
                    low, arg = v, k
                a, l, _ = pieces[k]
                d = abs(a - t) / unit
                if d <= far * 1.5:
                    c = low + cum[k] + d
                    if c < cur[k + 1]:
                        cur[k + 1], frm[k + 1] = c, (arg, k)
                    gap = max(0.0, a - t, t - (a + l)) / unit
                    c = prev[k + 1] + SHARE_NOTE + gap    # 앞 음절과 같은 음
                    if c < cur[k + 1]:
                        cur[k + 1], frm[k + 1] = c, (k + 1, k)
            for k in range(n + 1):                        # 이 음절은 악보에 없는 소리
                c = prev[k] + far
                if c < cur[k]:
                    cur[k], frm[k] = c, (k, -1)
            back.append(frm)
            prev = cur
        k = min(range(n + 1), key=lambda k: prev[k] + cum[n] - cum[k])
        got = [-1] * m
        for j in range(m - 1, -1, -1):
            k, got[j] = back[j][k]
        return got

    got = match(0.0)
    diffs = sorted(pieces[k][0] - syl[j][0] for j, k in enumerate(got) if k >= 0)
    if len(diffs) >= 8 and abs(diffs[len(diffs) // 2]) > cell / 2:      # 받아 적은 시각이 통째로 조금 이르거나 늦으면 맞춘 뒤 다시
        got = match(float(diffs[len(diffs) // 2]))
    for j, k in enumerate(got):                           # 제 음표를 못 찾은 음절: 바로 옆 음절의 음표에 함께 ("차가운"의 "차")
        if k < 0:
            near = [(abs(syl[j][0] - syl[x][0]), got[x]) for x in (j - 1, j + 1) if 0 <= x < len(syl) and got[x] >= 0]
            if near and (keep_all or min(near)[0] <= unit):
                got[j] = min(near)[1]
    held: dict[int, list[int]] = {}
    for j, k in enumerate(got):
        if k >= 0:
            held.setdefault(k, []).append(j)
    out, words = [], {}
    k = 0
    for i, (t, l, ps) in enumerate(notes):
        mine = []
        while k < len(pieces) and pieces[k][2] == i:
            mine.append(k)
            k += 1
        cuts: list[tuple[int, str]] = []                  # 이 음 안의 새 시작과 음절
        for x in mine:
            js = held.get(x, [])
            a, room = pieces[x][0], pieces[x][1]
            fit = max(1, min(len(js), room // cell))
            for n_, j in enumerate(js):
                if n_ < fit:
                    # 여러 음절: 부른 자리에 가깝게, 저마다 한 칸은 남기고
                    want = a if n_ == 0 else max(cuts[-1][0] + cell, min(a + room - (fit - n_) * cell,
                                                                        a + round((syl[j][0] - a) / cell) * cell))
                    cuts.append((want, syl[j][1]))
                else:
                    cuts[-1] = (cuts[-1][0], _join(cuts[-1][1], syl[j][1]))
        marks = [c for c, _ in cuts if c > t]
        edges = [t] + marks + [t + l]
        out += [(a, b - a, list(ps)) for a, b in zip(edges, edges[1:])]
        words.update(cuts)
    return out, words


def rehome(words: dict[int, str], melody: list) -> dict[int, str]:
    """수정(음 지우기·옮기기)이나 난이도 줄이기로 음표가 사라진 음절: 반 박 안의 빈 음표로, 없으면 앞 음표에 이어 적는다."""
    notes = sorted(int(t) for t, l, ps in melody if ps)
    have = set(notes)
    out = {t: s for t, s in words.items() if t in have}
    for t in sorted(set(words) - have):
        near = [x for x in notes if x not in out and abs(x - t) <= TPB // 2]
        if near:
            out[min(near, key=lambda x: abs(x - t))] = words[t]
            continue
        before = [x for x in out if x < t and t - x <= 2 * TPB]
        if before:
            out[max(before)] = _join(out[max(before)], words[t])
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
