"""TAB(기타 6줄 숫자 악보) 그림 읽기 — 영상 속 악보가 TAB 뿐일 때(3-9 한계 'TAB 만 있는 악보').

Audiveris 는 TAB 을 읽지 못한다. TAB 은 줄 위의 숫자(프렛)와 아래의 기둥·꼬리(박자)뿐이라 직접 읽는다:
 1. 6줄과 마디선을 찾는다.
 2. 줄 위에 놓인 작은 글자 덩어리 = 프렛 숫자. 글꼴로 그린 0~9 모양과 견주어 읽는다(두 자리는 붙은 두 글자).
 3. 같은 x 의 숫자들 = 한 번에 친 음. 그 아래 기둥 끝의 꼬리 수로 길이(없음 4분, 하나 8분, 둘 16분)를 정해
    마디 처음부터 차례로 놓는다. 길이 합이 마디와 안 맞으면 x 위치 비례로 놓는다.
줄은 위에서부터 1번(높은 E) 줄, 표준 조율.

    python engine/tab_read.py 줄그림.png        # 읽은 마디 출력
"""
from __future__ import annotations

import argparse
import functools
from pathlib import Path

import numpy as np

TUNING = [64, 59, 55, 50, 45, 40]     # 1번 줄(맨 위) ~ 6번 줄
GLYPH = (18, 18)                       # 글자 모양을 견줄 크기
MIN_MATCH = 0.55                       # 글자 모양 닮음이 이보다 낮으면 숫자가 아님 (TAB 글자 'T','A','B', 기호)


# ---------- 숫자 모양 ------------------------------------------------------------------------------------------------
def _fonts() -> list[Path]:
    want = ["times", "georgia", "arial", "verdana", "tahoma", "DejaVuSerif", "DejaVuSans", "LiberationSerif-Regular",
            "LiberationSans-Regular", "FreeSerif", "FreeSans", "cour", "DejaVuSansMono"]
    found = []
    for root in (Path("C:/Windows/Fonts"), Path("/usr/share/fonts"), Path("/usr/local/share/fonts")):
        if root.exists():
            files = {f.stem: f for f in root.rglob("*.ttf")}
            found += [files[w] for w in want if w in files]
    return found


def _norm(bw: np.ndarray) -> np.ndarray:
    """글자 덩어리(참/거짓) → 높이를 맞추고 폭 비율은 살린 GLYPH 크기 (가운데 정렬), 평균 0·길이 1."""
    from PIL import Image
    h, w = bw.shape
    H, W = GLYPH
    nw = max(1, min(W, round(w * H / max(h, 1))))
    im = Image.fromarray((bw * 255).astype(np.uint8)).resize((nw, H), Image.BILINEAR)
    out = np.zeros(GLYPH, float)
    x0 = (W - nw) // 2
    out[:, x0:x0 + nw] = np.asarray(im, float) / 255
    v = out - out.mean()
    n = np.linalg.norm(v)
    return v / n if n else v


@functools.lru_cache(maxsize=1)
def _templates() -> list[tuple[int, np.ndarray]]:
    from PIL import Image, ImageDraw, ImageFont
    out = []
    for f in _fonts():
        try:
            font = ImageFont.truetype(str(f), 64)
        except Exception:  # noqa: BLE001
            continue
        for d in range(10):
            im = Image.new("L", (90, 100), 0)
            ImageDraw.Draw(im).text((10, 5), str(d), fill=255, font=font)
            a = np.asarray(im) > 128
            ys, xs = np.nonzero(a)
            if len(ys):
                out.append((d, _norm(a[ys.min():ys.max() + 1, xs.min():xs.max() + 1])))
    return out


LEARN_SURE = 0.8        # 이만큼 확실히 읽힌 글자는 그 영상의 글꼴 본보기가 된다
LEARN_MARGIN = 0.12      # 둘째 후보보다 이만큼 앞선 글자만 본보기로 (헷갈린 글자가 섞이면 배운 본보기가 틀린다)
LEARN_MIN = 3            # 숫자 하나에 본보기가 이만큼 모여야 쓴다


def classify(bw: np.ndarray, learned: dict | None = None) -> tuple[int, float]:
    """글꼴 본보기와 (있으면) 이 영상에서 배운 본보기 중 가장 닮은 숫자. 배운 본보기는 영상마다 다른 TAB 글꼴을
    잡는다('Canon Rock' 의 5 가 글꼴 본보기로는 6 과 헷갈림)."""
    v = _norm(bw)
    font: dict[int, float] = {}
    for d, t in _templates():
        font[d] = max(font.get(d, -1.0), float((v * t).sum()))
    if not font:
        return -1, 0.0
    holes = _holes(bw)                            # 막힌 구멍 수: 5·6, 0·1, 3·8 을 가른다
    for d in font:
        if holes not in HOLES[d]:
            font[d] -= 0.15
    if learned:                                   # 배운 본보기가 있는 숫자는 글꼴 닮음과 반씩
        for d, t in learned.items():
            font[d] = (font.get(d, 0.0) + float((v * t).sum())) / 2
    order = sorted(font.values(), reverse=True)
    d = max(font, key=font.get)
    classify.margin = order[0] - (order[1] if len(order) > 1 else 0.0)   # 둘째 후보와의 차이 (배우기에 씀)
    return d, font[d]


HOLES = {0: (1,), 1: (0,), 2: (0,), 3: (0,), 4: (0, 1), 5: (0,), 6: (1,), 7: (0,), 8: (2, 1), 9: (1,)}


def _holes(bw: np.ndarray) -> int:
    """글자 안의 막힌 빈 곳 수 (테두리에 닿지 않은 바탕 덩어리, 아주 작은 것 빼고)."""
    from scipy import ndimage as nd
    pad = np.pad(~bw, 1, constant_values=True)
    lab, n = nd.label(pad)
    border = set(np.unique(np.concatenate([lab[0], lab[-1], lab[:, 0], lab[:, -1]])))
    sizes = nd.sum(np.ones_like(lab), lab, index=range(1, n + 1))
    min_size = max(2, bw.size * 0.015)
    return sum(1 for i, sz in zip(range(1, n + 1), sizes) if i not in border and sz >= min_size)


def learn(samples: list[tuple[int, float, np.ndarray]]) -> dict:
    """확실히 읽힌 글자들의 평균 모양 → {숫자: 본보기}."""
    out = {}
    for d in range(10):
        vs = [_norm(bw) for k, sc, bw in samples if k == d and sc >= LEARN_SURE]
        if len(vs) >= LEARN_MIN:
            m = np.mean(vs, axis=0)
            m = m - m.mean()
            out[d] = m / (np.linalg.norm(m) or 1)
    return out


# ---------- 그림 읽기 ------------------------------------------------------------------------------------------------
def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    out, start = [], None
    for i, v in enumerate(list(mask) + [False]):
        if v and start is None:
            start = i
        elif not v and start is not None:
            out.append((start, i))
            start = None
    return out


def find_lines(ink: np.ndarray) -> tuple[list[float], int, int] | None:
    """6줄의 y(가운데), 보표 왼쪽·오른쪽 끝."""
    frac = ink.mean(axis=1)
    rows = _runs(frac > 0.45)
    ys = [(a + b - 1) / 2 for a, b in rows]
    best = None
    for i in range(len(ys) - 5):
        g = np.diff(ys[i:i + 6])
        if g.min() > 4 and g.max() < 1.25 * g.min():
            best = ys[i:i + 6]
            break
    if best is None:
        return None
    r = int(round(best[0]))
    cols = np.nonzero(ink[r])[0]
    return best, int(cols.min()), int(cols.max())


def read_image(img: np.ndarray, beats: float = 4.0, learned: dict | None = None,
               samples: list | None = None) -> list | None:
    """흰 바탕 검은 글씨 그림(회색조 0~255) → 마디마다 (적힌 마디 번호 또는 None, [(박 위치, 길이(박), [MIDI 음])])."""
    from scipy import ndimage as nd
    paper = float(np.percentile(img, 75))
    ink = img < paper - max(25.0, 0.12 * paper)   # TAB 줄은 흐린 회색인 일이 많다
    found = find_lines(ink)
    if found is None:
        return None
    L, x0, x1 = found
    d = float(np.mean(np.diff(L)))
    top, bot = int(L[0] - 0.2 * d), int(L[5] + 0.2 * d)
    band = ink[top:bot + 1]
    # 마디선: 6줄 전체를 지나는 세로줄
    full = ink[int(L[0]):int(L[5]) + 1].mean(axis=0) > 0.9   # 첫 줄~여섯째 줄 사이만 (위아래 여백을 넣으면 0.95 경계)
    # 맨 윗줄 음의 기둥도 6줄을 다 지난다: 오선 아래로 이어지면 기둥 (마디선은 오선에서 끝난다)
    under = ink[int(L[5] + 0.6 * d):int(L[5] + 1.4 * d)]

    def is_bar(a: int, b: int) -> bool:
        return under.size == 0 or under[:, max(0, a - 1):b + 1].mean(axis=0).max() < 0.5
    bars = [int((a + b - 1) / 2) for a, b in _runs(full) if is_bar(a, b)]
    bars = sorted({x0, x1, *bars})
    merged = [bars[0]]
    for b in bars[1:]:
        if b - merged[-1] > 2 * d:
            merged.append(b)
    bars = merged
    # 보표 줄(긴 가로 실행) 지우기 → 숫자만
    clean = ink.copy()
    # 기둥(가는 세로줄)이 보표 안까지 올라와 숫자에 붙는다 → 그 줄에서 폭이 좁은 곳만 지운다 (숫자 몸통은 넓다)
    thin_w = max(2, int(0.25 * d))
    for c in range(clean.shape[1]):
        for a0, b0 in _runs(clean[:, c]):
            if b0 - a0 < 2.6 * d:                   # 위아래로 붙은 숫자 두 개(1.9d)보다 길어야 기둥
                continue
            for y in range(a0, b0):
                row = clean[y]
                l = c
                while l > 0 and row[l - 1]:
                    l -= 1
                r = c
                while r + 1 < len(row) and row[r + 1]:
                    r += 1
                if r - l + 1 <= thin_w:
                    clean[y, l:r + 1] = False
    frac = ink.mean(axis=1)
    for y in L:
        rows = [yy for yy in range(int(y - 3), int(y + 4)) if 0 <= yy < len(frac) and frac[yy] > 0.25]
        if not rows:
            continue
        above, below = max(0, rows[0] - 2), min(ink.shape[0] - 1, rows[-1] + 2)
        glyph = ink[above] | ink[below]          # 줄 위아래로 이어지는 곳 = 줄에 닿은 숫자 ('4' 의 가로획)
        for yy in rows:
            for a, b in _runs(clean[yy]):
                if b - a > 1.0 * d:
                    seg = clean[yy, a:b]
                    seg[~glyph[a:b]] = False
    for b in bars:
        clean[:, max(0, b - 3):b + 4] = False
    # 이웃 줄의 숫자가 위아래로 붙는다 → 줄 사이 가운데를 자른다 (숫자는 줄 가운데에 놓인다)
    lab0, _ = nd.label(clean, structure=np.ones((3, 3)))
    for i, sl in enumerate(nd.find_objects(lab0), 1):
        if sl is None or sl[0].stop - sl[0].start < 1.3 * d:
            continue
        part = lab0[sl] == i
        for k in range(5):
            ya, yb = int(L[k] - sl[0].start), int(L[k + 1] - sl[0].start)
            if not (0 <= ya < part.shape[0] and 0 <= yb < part.shape[0] and part[ya].any() and part[yb].any()):
                continue                         # 두 줄 모두에 숫자가 걸친 덩어리만 자른다
            mid = (L[k] + L[k + 1]) / 2 - sl[0].start
            lo, hi = int(max(0, mid - 0.12 * d)), int(min(part.shape[0], mid + 0.12 * d + 1))
            if hi - lo < 2:
                continue
            y = lo + int(np.argmin(part[lo:hi].sum(axis=1)))
            sub = clean[sl]
            sub[y][part[y]] = False             # 가장 가는 줄에서 자른다
    lab, n = nd.label(clean[int(L[0] - 0.8 * d):int(L[5] + 0.8 * d)], structure=np.ones((3, 3)))
    yoff = int(L[0] - 0.8 * d)
    glyphs = []
    for i, sl in enumerate(nd.find_objects(lab), 1):
        if sl is None:
            continue
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if w > 0.95 * d and 0.4 * d <= h <= 1.15 * d:   # 숫자에 붙어 남은 보표 줄 토막(한두 점 두께)을 떼어 본다
            part = lab[sl] == i
            cols = np.flatnonzero(part.sum(axis=0) > 3)
            if len(cols):
                sl = (sl[0], slice(sl[1].start + int(cols[0]), sl[1].start + int(cols[-1]) + 1))
                w = sl[1].stop - sl[1].start
                if w < 0.35 * d:                  # 남은 게 가는 토막(미끄럼선·붙임줄 끝)이면 숫자 아님
                    continue
        if not (0.4 * d <= h <= 1.15 * d and 0.12 * d <= w <= 0.95 * d):
            continue
        cy = yoff + (sl[0].start + sl[0].stop) / 2
        line = int(np.argmin([abs(cy - y) for y in L]))
        if abs(cy - L[line]) > 0.3 * d:
            continue
        if sl[1].stop < bars[0] + 2.2 * d:      # 맨 앞 'TAB' 글자
            continue
        bw = lab[sl] == i
        digit, score = classify(bw, learned)
        if score < MIN_MATCH:
            continue
        if samples is not None and classify.margin >= LEARN_MARGIN:
            samples.append((digit, score, bw))
        glyphs.append([sl[1].start, sl[1].stop, line, digit, h, score])
    if glyphs:                                   # 숫자는 키가 고르다: 훨씬 작은 조각(기둥 토막 등)은 버린다
        hm = float(np.median([g[4] for g in glyphs]))
        # 위아래로 붙은 숫자를 잘라 낸 아래쪽은 조금 낮다: 모양이 숫자와 꽤 닮으면 0.75 배까지
        glyphs = [g for g in glyphs if g[4] >= 0.8 * hm or (g[4] >= 0.75 * hm and g[5] >= 0.58)]
    glyphs.sort(key=lambda g: (g[2], g[0]))
    nums = []                                   # (x 가운데, 줄, 프렛)
    for g in glyphs:
        if nums and nums[-1][1] == g[2] and g[0] - nums[-1][3] < 0.3 * d and nums[-1][2] < 3:
            x, ln, fr, _ = nums[-1]
            nums[-1] = ((x + (g[0] + g[1]) / 2) / 2, ln, fr * 10 + g[3], g[1])
        else:
            nums.append(((g[0] + g[1]) / 2, g[2], g[3], g[1]))
    out = []
    for a, b in zip(bars, bars[1:]):
        inside = sorted((x, ln, fr) for x, ln, fr, _ in nums if a < x < b)
        if b - a < 3 * d:
            continue
        cols: list[list] = []
        for x, ln, fr in inside:
            if cols and x - cols[-1][0] < 0.6 * d:
                cols[-1][1].append((ln, fr))
            else:
                cols.append([x, [(ln, fr)]])
        if not cols and out == [] and a == bars[0] and b - a < 6 * d:
            continue                             # 맨 앞 'TAB' 표시 자리
        lengths = [_stem_length(ink, x, L, d) for x, _ in cols]
        pos = _positions([x for x, _ in cols], lengths, a, b, beats)
        walked = _walk(cols, _stems(ink, a, b, L, d), d, beats)
        if walked is not None:
            pos, lengths = walked
        notes = []
        for (x, frets), p, ln in zip(cols, pos, lengths):
            ps = sorted({TUNING[s] + f for s, f in frets if 0 <= f <= 24})
            if ps:                               # 네 번째: (줄 1~6, 프렛) — 학습 정답(줄까지)용
                notes.append((p, ln or 0.5, ps, sorted({(s + 1, f) for s, f in frets if 0 <= f <= 24})))
        out.append((_bar_number(ink, a, b, L, d), notes))
    return out


def _split_wide(bw: np.ndarray, h: int) -> list[tuple[int, np.ndarray]]:
    """붙어 버린 글자 덩어리를 글자 수(폭 ÷ 글자 폭)만큼, 잉크가 가장 적은 세로줄에서 나눈다."""
    w = bw.shape[1]
    n = max(1, min(3, int(round(w / (0.62 * h)))))
    cuts = [0]
    col = bw.sum(axis=0)
    for k in range(1, n):
        c = int(round(k * w / n))
        lo, hi = max(cuts[-1] + 1, c - int(0.2 * h)), min(w - 1, c + int(0.2 * h) + 1)
        cuts.append(lo + int(np.argmin(col[lo:hi])) if hi > lo else c)
    cuts.append(w)
    out = []
    for a, b in zip(cuts, cuts[1:]):
        piece = bw[:, a:b]
        ys = np.nonzero(piece.any(axis=1))[0]
        xs = np.nonzero(piece.any(axis=0))[0]
        if len(ys) and len(xs):
            out.append((a + int(xs[0]), piece[ys[0]:ys[-1] + 1, xs[0]:xs[-1] + 1]))
    return out


def _bar_number(ink: np.ndarray, a: int, b: int, L: list[float], d: float) -> int | None:
    """마디선 오른쪽 위의 작은 마디 번호. 줄이 화면에 다시 나오거나 건너뛰어도 마디를 제자리에 놓는다."""
    from scipy import ndimage as nd
    y0, y1 = int(max(0, L[0] - 1.6 * d)), int(L[0] - 0.15 * d)
    x0, x1 = int(max(0, a - 0.8 * d)), int(min(ink.shape[1], a + 6.0 * d, b - 0.8 * d))     # 첫 마디는 'TAB' 뒤에 적힘
    if y1 <= y0 or x1 <= x0:
        return None
    lab, _ = nd.label(ink[y0:y1, x0:x1], structure=np.ones((3, 3)))
    digs = []
    for i, sl in enumerate(nd.find_objects(lab), 1):
        if sl is None:
            continue
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if not (0.3 * d <= h <= 0.9 * d and w <= 2.4 * d) or sl[1].stop >= x1 - x0:
            continue
        if digs and sl[1].start - max(x for x, *_ in digs) > 2.0 * d:
            continue                                 # 멀리 떨어진 글자(다른 표시)
        for x0p, piece in _split_wide(lab[sl] == i, h):
            dg, sc = classify(piece)
            if sc < 0.45:                            # 작고 흐린 글씨 (틀린 번호는 tab_join 이 앞뒤 번호로 거른다)
                return None
            digs.append((sl[1].start + x0p, sl[0].start, sl[0].stop, dg))
    if not digs or len(digs) > 3:
        return None
    tops = [t for _, t, _, _ in digs]
    if max(tops) - min(tops) > 0.3 * d:          # 한 줄로 늘어선 글자여야
        return None
    return int("".join(str(dg) for *_, dg in sorted(digs)))


def _stem_length(ink: np.ndarray, x: float, L: list[float], d: float) -> float | None:
    """음 아래 기둥 끝의 꼬리 수 → 길이(박). 기둥이 없으면 None."""
    xs = int(round(x))
    y0, y1 = int(L[5] + 0.4 * d), min(ink.shape[0], int(L[5] + 5 * d))
    best = None
    for dx in range(-int(0.5 * d), int(0.5 * d) + 1):
        c = xs + dx
        if not 0 <= c < ink.shape[1]:
            continue
        col = ink[y0:y1, max(0, c - 1):c + 2].any(axis=1)   # 기둥 굵기 안 한 점 빈 곳(흐린 화면)은 잇는다
        rr = _runs(col)
        if rr and max(b - a for a, b in rr) > 1.2 * d:
            a, b = max(rr, key=lambda r: r[1] - r[0])
            if best is None or y0 + b > best[1]:      # 기둥 끝(꼬리 자리)까지 가장 길게 닿는 세로줄
                best = (c, y0 + b)
    if best is None:
        return None
    c, yb = best
    beams = 0
    in_beam = False
    for y in range(yb - 1, max(y0, int(yb - 1.2 * d)), -1):
        row = ink[y]
        left = row[max(0, c - int(0.6 * d)):c - 1].mean() if c > 1 else 0
        right = row[c + 2:c + int(0.6 * d)].mean() if c + 2 < len(row) else 0
        stub = row[c + 2:c + 2 + max(2, int(0.25 * d))]     # 홀로 선 8분음표의 짧은 깃발 (기둥 오른쪽 몇 점)
        on = max(left, right) > 0.8 or (stub.size > 0 and stub.all())
        if on and not in_beam:
            beams += 1
        in_beam = on
    return {0: 1.0, 1: 0.5, 2: 0.25}.get(beams, 0.125)


def _stems(ink: np.ndarray, a: int, b: int, L: list[float], d: float) -> list[tuple[float, float]]:
    """마디 안 오선 아래 기둥 모두 (x, 길이 박). 오선에 붙은 기둥은 꼬리 수로 4분·8분·16분, 따로 떨어진 짧은 기둥은
    2분음표(Guitar Pro TAB 표기). 숫자 없는 기둥(벤드 되돌림 등 붙은 음)도 시간을 차지하므로 함께 돌려준다."""
    y0, y1 = int(L[5] + 0.4 * d), min(ink.shape[0], int(L[5] + 5 * d))
    lo, hi = int(a + 0.3 * d), int(b - 0.3 * d)
    if hi <= lo or y1 <= y0:
        return []
    reg = ink[y0:y1, lo:hi]
    best = []
    for c in range(reg.shape[1]):
        rr = _runs(reg[:, c])
        best.append(max(rr, key=lambda r: r[1] - r[0]) if rr else None)
    out, c = [], 0
    while c < len(best):
        r = best[c]
        if r is None or r[1] - r[0] < 0.4 * d:
            c += 1
            continue
        e = c
        while e + 1 < len(best) and best[e + 1] is not None and best[e + 1][1] - best[e + 1][0] >= 0.4 * d:
            e += 1
        if e - c + 1 <= 0.3 * d:                 # 가는 세로 줄만 (넓으면 쉼표·글자)
            k = max(range(c, e + 1), key=lambda i: best[i][1] - best[i][0])
            top, bot = best[k]
            x = lo + (c + e) / 2
            if top <= 0.2 * d or bot - top >= 1.2 * d:
                ln = _stem_length(ink, x, L, d) or 1.0
            else:
                ln = 2.0
            out.append([x, ln, y0 + bot])
        c = e + 1
    return [(x, ln) for x, ln, _ in _triplets(ink, out, d)]


def _triplets(ink: np.ndarray, stems: list, d: float) -> list:
    """꼬리 아래 '3'(셋잇단 괄호): 가장 가까운 기둥 셋의 길이를 2/3 로."""
    from scipy import ndimage as nd
    if len(stems) < 3:
        return stems
    yb = int(np.median([s[2] for s in stems]))
    xa, xb = int(min(s[0] for s in stems) - d), int(max(s[0] for s in stems) + d)
    reg = ink[yb + int(0.1 * d):min(ink.shape[0], yb + int(1.8 * d)), max(0, xa):xb]
    if reg.size == 0:
        return stems
    lab, n = nd.label(reg)
    for i, sl in enumerate(nd.find_objects(lab), 1):
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if not (0.35 * d <= h <= 1.0 * d and 0.15 * d <= w <= 0.8 * d):
            continue
        digit, score = classify(lab[sl] == i)
        if digit != 3 or score < MIN_MATCH:
            continue
        cx = max(0, xa) + (sl[1].start + sl[1].stop) / 2
        near = sorted(range(len(stems)), key=lambda k: abs(stems[k][0] - cx))[:3]
        if max(abs(stems[k][0] - cx) for k in near) > 3 * d:
            continue
        for k in near:
            stems[k][1] = stems[k][1] * 2 / 3
    return stems


def _walk(cols: list, stems: list, d: float, beats: float):
    """기둥을 왼쪽부터 차례로 시간에 놓고 숫자 묶음을 가까운 기둥에 붙인다. 기둥 길이 합이 마디보다 길거나
    기둥 없는 숫자가 있으면 None (x 비례로). 기둥이 하나도 없고 숫자 묶음이 하나면 온음표."""
    if not cols:
        return None
    if not stems:
        return ([0.0], [float(beats)]) if len(cols) == 1 else None
    t, at = 0.0, []
    for x, ln in stems:
        at.append((x, t, ln))
        t += ln
    if t > beats + 1e-6:
        return None
    pos, lens = [], []
    for x, _ in cols:
        k = min(range(len(at)), key=lambda i: abs(at[i][0] - x))
        if abs(at[k][0] - x) > 0.6 * d:
            return None
        pos.append(at[k][1])
        lens.append(at[k][2])
    if len(set(pos)) < len(pos):
        return None
    return pos, lens


def _positions(xs: list[float], lengths: list, a: int, b: int, beats: float) -> list[float]:
    """꼬리로 정한 길이를 차례로 더해 박 위치. 합이 마디와 다르거나 길이를 모르면 x 비례(8분 격자)."""
    if xs and all(ln is not None for ln in lengths) and abs(sum(lengths) - beats) < 1e-6:
        out, t = [], 0.0
        for ln in lengths:
            out.append(t)
            t += ln
        return out
    if not xs:
        return []
    m = xs[0] - a                                 # 첫 음 앞 여백만큼 끝에도 여백이 있다고 본다
    span = max(1.0, (b - m) - xs[0])
    return [min(beats - 0.5, round((x - xs[0]) / span * beats * 2) / 2) for x in xs]


def read_file(path: str | Path, beats: float = 4.0):
    return read_files([path], beats)[0]


def read_files(paths: list, beats: float = 4.0) -> list:
    """여러 줄 그림(한 영상)을 읽는다. 영상 글꼴을 배워 다시 읽는 방법(learn)은 쓰지 않는다: 서버 글꼴(DejaVu)로는
    기둥 토막을 '1'·'3' 본보기로 배워 음이 두 배가 됐다('Canon Rock'). 5·6·0·1 은 구멍 수로 가른다."""
    from PIL import Image
    return [read_image(np.asarray(Image.open(p).convert("L"), float), beats) for p in paths]


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image")
    a = ap.parse_args()
    for i, (num, bar) in enumerate(read_file(a.image) or [], 1):
        print(i, num, bar)
