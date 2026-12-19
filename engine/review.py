"""AI 검토: 소리로 애매한 코드만 Claude 가 화성 흐름으로 고른다.

코드 추출(chords._decode)이 구간마다 후보 3개와 소리 점수를 남긴다(analysis.json chord_alts). 1·2등 점수 차가 작은
(소리만으로는 가리기 어려운) 구간만 모아, 조·앞뒤 코드 진행·그 마디 멜로디·베이스 음과 함께 Claude 에게 보낸다.
Claude 는 **그 후보 중에서만** 고른다(새 코드를 지어내지 않는다). 확신이 없으면 지금 코드를 둔다.
바꾼 구간은 an["ai_review"] 에 이유와 함께 남는다. 키(ANTHROPIC_API_KEY)가 없거나 실패하면 아무것도 바꾸지 않는다.
"""
from __future__ import annotations

import json
import os
import re
import sys

MODEL = "claude-opus-5-5"
MARGIN = 0.05        # 1·2등 소리 점수 차가 이보다 작으면 '애매'
MAX_ITEMS = 40       # 한 곡에서 묻는 구간 수
MIN_BEATS = 1        # 이 박 수 넘게 머무는 코드만
NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"]


def _name(root: int, quality: str) -> str:
    return "N.C." if root < 0 else NAMES[root] + ("m" if quality == "min" else "")


def _pname(p: int) -> str:
    return f"{NAMES[p % 12]}{p // 12 - 1}"


def ambiguous(an: dict) -> list[int]:
    """물어볼 코드 구간 번호 (애매한 순서, 최대 MAX_ITEMS)."""
    alts, chords = an.get("chord_alts") or [], an.get("chords") or []
    if len(alts) != len(chords):
        return []
    tpb = int(an.get("tpb", 960))
    cand = []
    for i, (c, a) in enumerate(zip(chords, alts)):
        if len(a) < 2 or int(c[2]) < 0 or int(c[1]) <= MIN_BEATS * tpb - 1:
            continue
        gap = a[0][2] - a[1][2]
        if gap < MARGIN:
            cand.append((gap, i))
    return sorted(i for _, i in sorted(cand)[:MAX_ITEMS])


def _context(an: dict, items: list[int]) -> str:
    tpb = int(an.get("tpb", 960))
    bar = int(an["grid"]["num_beats"]) * tpb
    chords = an["chords"]
    key = f"{NAMES[an['key'][0]]} {'minor' if an['key'][1] == 'min' else 'major'}"
    mel = an.get("melody") or []
    if not mel:                                   # 노래가 없으면 기타·피아노 맨 윗음
        src = (an.get("guitar") or {}).get("faithful") or an.get("piano") or []
        mel = [(t, l, [max(ps)]) for t, l, ps in src if ps]
    bass = an.get("bass") or []
    want = {int(chords[i][0]) // bar for i in items}
    bars = sorted({b + d for b in want for d in (-2, -1, 0, 1, 2) if b + d >= 0})
    lines = []
    for b in bars:
        s, e = b * bar, (b + 1) * bar
        ch = [f"{_name(int(c[2]), c[3])}@{(max(int(c[0]), s) - s) // tpb + 1}박"
              for c in chords if int(c[0]) < e and int(c[0]) + int(c[1]) > s]
        m = [_pname(p) for t, _, ps in mel if s <= t < e for p in ps[-1:]][:16]
        lo = [_pname(min(ps)) for t, _, ps in bass if s <= t < e][:8]
        lines.append(f"마디 {b + 1}: 코드 {' '.join(ch) or '-'} | 멜로디 {' '.join(m) or '-'} | 베이스 {' '.join(lo) or '-'}")
    asks = []
    for i in items:
        c, a = chords[i], an["chord_alts"][i]
        t = int(c[0])
        opts = ", ".join(f"{_name(r, q)}({s:.2f})" for r, q, s in a)
        asks.append(f"#{i} 마디 {t // bar + 1} {(t % bar) // tpb + 1}박부터 {int(c[1]) // tpb}박: "
                    f"지금 {_name(int(c[2]), c[3])}, 후보 {opts}")
    return (f"조: {key}, {'6/8' if an['grid'].get('compound') else str(an['grid']['num_beats']) + '/4'}박자\n\n[곡 흐름 (애매한 곳 앞뒤)]\n" + "\n".join(lines)
            + "\n\n[고를 곳] 괄호 안은 소리가 그 코드와 닮은 정도(클수록 소리 근거가 큼)\n" + "\n".join(asks))


PROMPT = """당신은 채보를 검토하는 화성학 전문가입니다. 아래는 음원에서 자동으로 뽑은 코드 진행입니다.
[고를 곳]은 소리만으로는 후보끼리 점수가 비슷해 가리기 어려운 구간입니다. 각 구간에서 조, 앞뒤 코드 진행(종지, II-V-I,
딸림화음 해결, 같은 진행의 되풀이), 그 마디의 멜로디 음과 베이스 음을 보고 가장 자연스러운 코드를 **주어진 후보 중에서만**
고르세요. 소리 점수가 훨씬 낮은 후보는 화성상 확실할 때만 고르고, 확신이 없으면 지금 코드를 그대로 두세요.

{context}

JSON 만 답하세요: {{"choices": [{{"id": 번호, "chord": "후보 이름 그대로", "why": "한국어 한 문장"}}]}}
바꾸지 않을 곳은 빼도 됩니다."""


def chords(an: dict) -> dict:
    """애매한 코드를 Claude 로 다시 고른다 (제자리 수정). 돌려주는 값 = an["ai_review"]."""
    items = ambiguous(an)
    rec = {"asked": len(items), "changed": []}
    an["ai_review"] = rec
    if not items or not os.environ.get("ANTHROPIC_API_KEY"):
        return rec
    import anthropic
    client = anthropic.Anthropic(timeout=90.0, max_retries=2)
    resp = client.beta.messages.create(
        model=MODEL, max_tokens=8000,
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        output_config={"effort": "medium"},
        messages=[{"role": "user", "content": PROMPT.format(context=_context(an, items))}],
    )
    rec["model"] = resp.model
    rec["tokens"] = [resp.usage.input_tokens, resp.usage.output_tokens]
    if resp.stop_reason in ("refusal", "max_tokens"):
        rec["error"] = resp.stop_reason
        return rec
    text = "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")
    m = re.search(r"\{.*\}", text, re.S)
    try:
        choices = json.loads(m.group(0))["choices"] if m else []
    except (json.JSONDecodeError, KeyError, TypeError):
        rec["error"] = "응답을 읽지 못함"
        return rec
    tpb = int(an.get("tpb", 960))
    bar = int(an["grid"]["num_beats"]) * tpb
    allowed = set(items)
    for c in choices if isinstance(choices, list) else []:
        try:
            i, name = int(c["id"]), str(c["chord"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        if i not in allowed:
            continue
        pick = next(((r, q) for r, q, _ in an["chord_alts"][i] if _name(r, q) == name), None)   # 후보 중에서만
        row = an["chords"][i]
        if pick is None or (int(row[2]), row[3]) == pick:
            continue
        before = _name(int(row[2]), row[3])
        an["chords"][i] = [int(row[0]), int(row[1]), pick[0], pick[1]]     # 7화음·자리바꿈 이름은 지운다 (3화음으로)
        rec["changed"].append({"bar": int(row[0]) // bar + 1, "from": before, "to": name, "why": str(c.get("why", ""))[:200]})
    return rec


def main():
    import argparse

    import analysis as A
    ap = argparse.ArgumentParser(description="analysis.json 의 애매한 코드를 Claude 로 다시 고름")
    ap.add_argument("analysis")
    ap.add_argument("--out")
    ap.add_argument("--dry", action="store_true", help="보낼 글만 보여 줌")
    a = ap.parse_args()
    an = A.load(a.analysis)
    if a.dry:
        items = ambiguous(an)
        print(len(items), "곳\n" + (PROMPT.format(context=_context(an, items)) if items else ""))
        return
    print(json.dumps(chords(an), ensure_ascii=False, indent=1))
    if a.out:
        A.save(an, a.out)


if __name__ == "__main__":
    sys.exit(main())
