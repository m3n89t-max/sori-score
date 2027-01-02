"""Score videos (3-9): a video that SHOWS its sheet music -> clean images of every system, in playing order.

The picture is read one *system* (a staff, or staves joined by a bar line) at a time, not one screen at a time, so the
same code covers the usual kinds of score video:
    - one page replaced by the next        - two rows replaced in turn        - a page scrolling upwards
A system is followed from frame to frame while it stays visible (at any height); systems are put in the order they first
appeared, top to bottom. The median over its frames removes the play cursor, highlights and moving hands; coloured
overlays (lyrics, note names) are dropped because print is black.

    strips = extract("video.mp4", out_dir)      # -> [Strip(image=..., t0=..., t1=..., staves=2), ...]
    python engine/video_sheet.py video.mp4 --out strips/
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

FPS = 2.0                # 초당 살펴보는 장면 수
MAX_W = 1920
LINE_ROW = 0.30          # 화면 폭의 이만큼이 가는 가로줄이면 보표 줄
LINE_ROW_DENSE = 0.16    # 빠른 음의 기둥·꼬리가 줄을 많이 가리는 보표 (이미 찾은 보표와 줄 간격·너비가 같을 때만)
MIN_SEEN = 3             # 이만큼 보여야 진짜 악보 줄 (화면 넘김 효과 거르기)
GONE = 3                 # 이만큼 안 보이면 끝난 줄 (다시 나오면 다시 연주한 것)
SAME = 0.80              # 같은 줄로 보는 닮음(잉크 상관)
KEEP_OBS = 15            # 중간값에 쓰는 장면 수
TAB_CHECK = 30.0         # 오선 줄이 화면에 나온 시간이 이보다 짧으면 TAB 줄도 찾아 더 오래 보인 쪽으로 읽음
OUT_SPACE = 20.0         # 내보내는 그림의 줄 간격(px) — Audiveris 가 잘 읽는 크기 (300dpi 안팎)
PAD = 9                  # 보표 위아래로 남기는 여백(줄 간격의 배수) — 덧줄·8va 표시가 들어갈 자리
LEDGER = 0.8             # 이웃 줄 길이의 이만큼도 안 되는 끝 줄은 덧줄
MIN_SPACE = 5.0          # 줄 간격이 이보다 좁으면 흐려서 못 읽는다


@dataclass
class Staff:
    top: float           # 첫째 줄
    bottom: float        # 다섯째(TAB 은 여섯째) 줄
    space: float
    x0: int
    x1: int
    lines: int = 5


@dataclass
class Strip:
    t0: float
    y: float
    space: float
    staves: int
    x0: int
    x1: int
    sig: np.ndarray
    rows: list = field(default_factory=list)     # 보표마다 (위, 아래) — 첫 줄 기준 px
    t1: float = 0.0
    seen: int = 1
    missed: int = 0
    obs: list = field(default_factory=list)      # (잘림 정도, RGB 조각)
    image: Path | None = None


def _ffmpeg() -> str:
    import shutil
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg                         # 이 PC 처럼 ffmpeg 가 PATH 에 없을 때
    return imageio_ffmpeg.get_ffmpeg_exe()


def frames(video: str | Path, fps: float = FPS):
    """Yield (seconds, RGB array)."""
    exe = _ffmpeg()
    info = subprocess.run([exe, "-hide_banner", "-i", str(video)], capture_output=True, text=True, encoding="utf-8",
                          errors="replace").stderr
    m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})", info)
    if not m:
        return
    w, h = int(m[1]), int(m[2])
    if re.search(r"rotation of -?90", info):      # 세로로 찍은 휴대폰 영상은 ffmpeg 가 돌려서 내보낸다
        w, h = h, w
    if w > MAX_W:
        w, h = MAX_W, int(h * MAX_W / w)
    w, h = w // 2 * 2, h // 2 * 2
    p = subprocess.Popen([exe, "-loglevel", "error", "-i", str(video), "-an", "-vf", f"fps={fps},scale={w}:{h}",
                          "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    size, i = w * h * 3, 0
    try:
        while True:
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            yield i / fps, np.frombuffer(buf, np.uint8).reshape(h, w, 3)
            i += 1
    finally:
        p.stdout.close()
        p.kill()
        p.wait()


# ---------- staves -------------------------------------------------------------------------------------------------
def find_staves(rgb: np.ndarray) -> list[Staff]:
    """Groups of 5 (notation) or 6 (TAB) evenly spaced thin horizontal lines."""
    st = _staves(rgb, LINE_ROW)
    if not st:
        return st
    for threshold in (LINE_ROW_DENSE, 0.10):     # 빽빽한 왼손 화음에 가린 줄: 기존 보표와 간격·너비가 같은 것만
        for s in _staves(rgb, threshold):
            if all(s.bottom < o.top - o.space or s.top > o.bottom + o.space for o in st) and any(
                    abs(s.space - o.space) < 0.05 * o.space and abs(s.x0 - o.x0) < 4 * o.space
                    and abs(s.x1 - o.x1) < 4 * o.space for o in st):
                st.append(s)
    return sorted(st, key=lambda s: s.top)


def _staves(rgb: np.ndarray, line_row: float) -> list[Staff]:
    g = rgb.max(axis=2).astype(np.int16)
    h, w = g.shape
    d = 3
    thin = np.zeros((h, w), bool)                 # 위아래 3px 보다 어두운 점 = 가는 가로줄의 일부
    thin[d:-d] = (g[d:-d] < g[:-2 * d] - 22) & (g[d:-d] < g[2 * d:] - 22)
    count = thin.sum(axis=1)
    need = line_row * w
    rows: list[float] = []
    y = 0
    while y < h:
        if count[y] >= need:
            y2 = y
            while y2 + 1 < h and count[y2 + 1] >= need:
                y2 += 1
            if y2 - y <= 5:
                rows.append(float(np.average(np.arange(y, y2 + 1), weights=count[y:y2 + 1])))
            y = y2 + 1
        else:
            y += 1
    staves: list[Staff] = []
    i = 0
    while i + 4 < len(rows):
        space = rows[i + 1] - rows[i]
        j = i + 1
        while j + 1 < len(rows) and abs((rows[j + 1] - rows[j]) - space) <= max(1.3, 0.12 * space):
            j += 1
        if 6 <= j - i + 1 <= 10 and space >= MIN_SPACE:    # 나란히 놓인 덧줄은 보표 줄이 아니다: 왼쪽 끝까지 이어지지 않음
            i, j = _trim_ledger(thin, rows, i, j, space)
        n = j - i + 1
        if n in (5, 6) and space >= MIN_SPACE:
            space = (rows[j] - rows[i]) / (n - 1)
            band = thin[[int(round(r)) for r in rows[i:j + 1]]] | thin[[min(h - 1, int(round(r)) + 1) for r in rows[i:j + 1]]]
            cols = np.flatnonzero(band.sum(axis=0) >= n - 2)
            if len(cols) > 0.2 * w:
                staves.append(Staff(rows[i], rows[j], space, int(cols[0]), int(cols[-1]), n))
                i = j + 1
                continue
        i += 1
    return staves


def _trim_ledger(thin: np.ndarray, rows: list[float], i: int, j: int, space: float) -> tuple[int, int]:
    def line(k: int) -> np.ndarray:
        y = int(round(rows[k]))
        return thin[max(0, y - 1):y + 2].any(axis=0)
    full = np.sum([line(k) for k in range(i, j + 1)], axis=0)
    cols = np.flatnonzero(full >= j - i - 1)
    if not len(cols):
        return i, j
    x0 = int(cols[0])
    # 낮은 도가 줄지어 나오면 덧줄도 화면 폭의 30% 를 넘는다. 진짜 줄은 끝까지 이어지므로 위아래 끝 가운데 훨씬 짧은 쪽을
    # 뺀다 (왼쪽 끝만 보면 재생 막대가 지날 때 한 칸 밀려, 같은 줄이 다른 줄로 갈라졌다: '꿈꾸던 어른' 12~14마디가 세 번)
    cover = [float(line(k)[x0:int(cols[-1]) + 1].mean()) for k in range(i, j + 1)]
    while len(cover) > 5 and min(cover[0], cover[-1]) < LEDGER * float(np.median(cover)):
        if cover[0] < cover[-1]:
            i, cover = i + 1, cover[1:]
        else:
            j, cover = j - 1, cover[:-1]
    starts = [line(k)[x0:x0 + max(4, int(1.2 * space))].mean() > 0.5 for k in range(i, j + 1)]
    while j - i + 1 > 5 and not starts[j - i]:
        j -= 1
    while j - i + 1 > 5 and not starts[0]:
        i, starts = i + 1, starts[1:]
    return i, j


def find_systems(rgb: np.ndarray, st: list[Staff] | None = None) -> list[list[Staff]]:
    """Staves joined by a bar line running through the gap between them. TAB staves are used as walls, not read."""
    st = find_staves(rgb) if st is None else st
    if not st:
        return []
    g = rgb.max(axis=2)
    out: list[list[Staff]] = []
    for s in st:
        if out and s.lines == 5 and out[-1][-1].lines == 5:
            a = out[-1][-1]
            y0, y1 = int(a.bottom + 2), int(s.top - 2)
            gap = g[y0:y1, max(0, a.x0 - 3 * int(a.space)):a.x1 + 4]
            if 0 < y1 - y0 < 16 * a.space and gap.size:
                bg = np.median(gap)
                if ((gap < bg - 60).mean(axis=0) > 0.93).any():
                    out[-1].append(s)
                    continue
        out.append([s])
    return out


def has_score(video: str | Path, samples: int = 12) -> bool:
    """Is sheet music on screen for most of the video? (the browser does the same check: web/src/lib/video-sheet.ts)"""
    hit = total = 0
    for i, (_, f) in enumerate(frames(video, 0.2)):
        if i >= samples * 4:
            break
        total += 1
        hit += any(s.lines == 5 for s in find_staves(f))
    return total > 0 and hit / total >= 0.4


# ---------- following systems through the video --------------------------------------------------------------------
def _ink(rgb: np.ndarray) -> np.ndarray:
    """0 (paper) .. 1 (black print). max(R,G,B) keeps black dark and makes coloured overlays light."""
    g = rgb.max(axis=2).astype(np.float32)
    bg = float(np.percentile(g, 80))
    return np.clip((bg - g) / max(40.0, bg), 0, 1)


def _shrink(a: np.ndarray, rows: int, cols: int) -> np.ndarray:
    ys = np.linspace(0, a.shape[0], rows + 1).astype(int)
    xs = np.linspace(0, a.shape[1], cols + 1).astype(int)
    c = np.pad(a.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    s = c[ys[1:]][:, xs[1:]] - c[ys[:-1]][:, xs[1:]] - c[ys[1:]][:, xs[:-1]] + c[ys[:-1]][:, xs[:-1]]
    return s / np.maximum(1, np.outer(np.diff(ys), np.diff(xs)))


def _signature(rgb: np.ndarray, sysm: list[Staff]) -> np.ndarray:
    """What is printed on the staves, without the staff lines themselves (every row minus its median)."""
    sig = []
    for s in sysm:
        y0, y1 = int(max(0, s.top - s.space)), int(min(rgb.shape[0], s.bottom + s.space + 1))
        a = _ink(rgb[y0:y1, s.x0:s.x1])
        a = np.clip(a - np.median(a, axis=1, keepdims=True), 0, 1)
        sig.append(_shrink(a, 12, 240))
    v = np.concatenate(sig).ravel()
    v = v - v.mean()
    return v / (np.linalg.norm(v) + 1e-6)


def _paper_end(rgb: np.ndarray, sysm: list[Staff], y1: int) -> float:
    """First row under the system that is no longer paper (a keyboard, a hand, the player's room)."""
    s = sysm[-1]
    x0, x1 = sysm[0].x0, sysm[0].x1
    g = rgb[:, x0:x1].max(axis=2)
    paper = np.percentile(g[int(sysm[0].top):int(s.bottom)], 80)
    y0 = int(s.bottom + s.space)
    dark = (g[y0:y1] < paper - 45).mean(axis=1) > 0.4
    # 한 줄 간격 넘게 이어져야 종이 밖: 촘촘한 꼬리(빔)·셋잇단 괄호 줄은 몇 점 두께라 종이로 본다 ('Canon Rock' TAB)
    need = max(2, int(0.8 * s.space))
    run = 0
    for i, on in enumerate(dark):
        run = run + 1 if on else 0
        if run >= need:
            return float(y0 + i - run + 1 - 2)
    return float(y1)


def _crop(rgb: np.ndarray, sysm: list[Staff], above: float, below: float) -> tuple[float, np.ndarray]:
    """The system with room for ledger lines, limited by its neighbours. Returns (how much was cut off, pixels)."""
    s = sysm[0].space
    want_t, want_b = sysm[0].top - PAD * s, sysm[-1].bottom + PAD * s
    h, w, _ = rgb.shape
    below = min(below, _paper_end(rgb, sysm, int(min(want_b, h))))
    t, b = max(want_t, above), min(want_b, below)
    x0, x1 = max(0, int(min(q.x0 for q in sysm) - 4 * s)), min(w, int(max(q.x1 for q in sysm) + 2 * s))
    pad_t, pad_b = int(round(PAD * s)), int(round(sysm[-1].bottom - sysm[0].top + PAD * s))
    canvas = np.full((pad_t + pad_b, x1 - x0, 3), 255, np.uint8)
    top = int(round(sysm[0].top))
    y0, y1 = max(0, int(t), top - pad_t), min(h, int(b), top + pad_b)
    part = rgb[y0:y1, x0:x1]
    if part.size:
        bg = np.percentile(part.reshape(-1, 3), 80, axis=0)
        canvas[:] = bg.astype(np.uint8)
        canvas[y0 - (top - pad_t):y0 - (top - pad_t) + part.shape[0]] = part
    cut = max(0.0, -want_t) + max(0.0, want_b - h)        # 화면 밖으로 잘린 양만 (이웃 줄에 막힌 것은 늘 같다)
    return cut, canvas


def _limits(systems: list[list[Staff]], i: int, h: int) -> tuple[float, float]:
    cur = systems[i]
    above = 0.0 if i == 0 else (systems[i - 1][-1].bottom + cur[0].top) / 2
    below = float(h) if i + 1 == len(systems) else (cur[-1].bottom + systems[i + 1][0].top) / 2
    return above, below


def follow(video: str | Path, fps: float = FPS, tab: bool = False, max_seconds: float | None = None) -> list[Strip]:
    """화면의 악보 줄을 시간을 따라 추적. tab=True 면 오선 대신 TAB(6줄) 보표만."""
    want = 6 if tab else 5
    active: list[Strip] = []
    done: list[Strip] = []
    for t, rgb in frames(video, fps):
        if max_seconds is not None and t > max_seconds:
            break
        systems = find_systems(rgb)
        if tab:                                   # 오선+TAB 한 단(레슨 영상)에서도 TAB 보표만 따로 (위아래 경계는 이웃 보표)
            systems = [[q] for q in sorted((q for sy in systems for q in sy), key=lambda q: q.top)]
        used: set[int] = set()
        for i, sysm in enumerate(systems):
            if any(s.lines != want for s in sysm):
                continue
            above, below = _limits(systems, i, rgb.shape[0])
            sig = _signature(rgb, sysm)
            best, score = None, SAME
            for k, a in enumerate(active):
                if k in used or a.staves != len(sysm) or abs(a.space - sysm[0].space) > 0.1 * a.space:
                    continue
                c = float(a.sig @ sig)
                if c > score:
                    best, score = k, c
            cut, img = _crop(rgb, sysm, above, below)
            if best is None:
                active.append(Strip(t, sysm[0].top, sysm[0].space, len(sysm), sysm[0].x0, sysm[0].x1, sig, t1=t,
                                    rows=[(q.top - sysm[0].top, q.bottom - sysm[0].top) for q in sysm],
                                    obs=[(cut, img)]))
                used.add(len(active) - 1)
                continue
            a = active[best]
            used.add(best)
            a.seen, a.missed, a.t1 = a.seen + 1, 0, t
            a.obs.append((cut, img))
            if len(a.obs) > 4 * KEEP_OBS:         # 덜 잘린 것부터, 시간은 고르게
                a.obs = sorted(a.obs[::2], key=lambda o: o[0])
        keep = []
        for k, a in enumerate(active):
            if k not in used:
                a.missed += 1
            (done if a.missed >= GONE else keep).append(a)
        active = keep
    strips = [s for s in done + active if s.seen >= MIN_SEEN]
    return sorted(strips, key=lambda s: (round(s.t0 * fps), s.y))


# ---------- clean pictures -----------------------------------------------------------------------------------------
def clean(strip: Strip, out_space: float = OUT_SPACE):
    """Median over the frames -> black print on white, staff spacing OUT_SPACE."""
    from PIL import Image
    least = min(c for c, _ in strip.obs)
    good = [im for c, im in strip.obs if c <= least + 1.0]
    h = min(im.shape[0] for im in good)
    w = min(im.shape[1] for im in good)
    step = max(1, len(good) // KEEP_OBS)
    med = np.median(np.stack([im[:h, :w] for im in good[::step][:KEEP_OBS]]), axis=0)
    g = med.max(axis=2)
    paper = float(np.percentile(g, 75))
    ink = np.clip((paper - g) / max(40.0, 0.75 * paper), 0, 1)
    sat = med.max(axis=2) - med.min(axis=2)
    ink[(sat > 70) & (ink < 0.75)] = 0            # 색 글자·강조 표시
    s = strip.space                               # 보표 안의 진한 색 기호(빨간 ♯ 등)는 악보의 일부 → 밝기로 되살림
    lum = med @ np.array([0.299, 0.587, 0.114])
    on_staff = np.zeros(h, bool)
    for a, b in strip.rows:
        on_staff[int(max(0, PAD * s + a - s)):int(PAD * s + b + s)] = True
    back = on_staff[:, None] & (sat > 70) & (lum < 0.5 * paper)
    ink[back] = np.clip((paper - lum[back]) / (0.75 * paper), 0, 1)
    ink[~on_staff] = np.where(ink[~on_staff] < 0.3, 0, ink[~on_staff])     # 지운 글자의 흐린 테두리
    im = Image.fromarray((255 - 255 * ink).astype(np.uint8))
    k = out_space / strip.space
    im = im.resize((max(1, round(w * k)), max(1, round(h * k))), Image.LANCZOS)
    page = Image.new("L", (im.width + 160, im.height + 120), 255)
    page.paste(im, (80, 60))
    return page


DIGIT_H = (0.6, 1.2)      # 손가락 번호 숫자: 높이(줄 간격 배수)
DIGIT_W = 0.8             # 폭 상한 (온음표 머리 1.4, 코드 이름 글자 높이 1.35 넘음)
DIGIT_FILL = (0.15, 0.75) # 잉크 비율 (음표 머리는 높이가 0.5칸 남짓이라 위 높이에서 이미 빠짐)
TEXT_NEAR = 1.6           # 이 거리 안에 큰 글자(코드 이름)가 있으면 그 글자의 일부 ('Bm' 의 m)


def erase_digits(image: Path, out: Path) -> int:
    """악보 줄 그림에서 손가락 번호(작은 숫자)를 지운 사본. Audiveris 는 손가락 번호 '3' 을 셋잇단음표 표시로,
    다른 숫자를 음표로 읽어 마디가 엉망이 된다 (영상 '뉴에이지 피아노' 72마디 중 36마디). 진짜 셋잇단 '3' 도 같은 크기라
    함께 지워지므로 Audiveris 의 implicitTuplets(마디 길이로 셋잇단 찾기)를 켠다. 지운 숫자 수를 돌려준다."""
    from PIL import Image
    from scipy import ndimage as nd
    im = np.array(Image.open(image).convert("L"))
    ink = im < 128
    s = OUT_SPACE
    lab, _ = nd.label(ink, structure=np.ones((3, 3)))
    boxes = nd.find_objects(lab)
    big = []                                    # 코드 이름 같은 큰 글자
    cand = []
    for i, sl in enumerate(boxes):
        if sl is None:
            continue
        h, w = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if 1.25 * s <= h <= 2.2 * s and w <= 2.0 * s:
            big.append(sl)
        if DIGIT_H[0] * s <= h <= DIGIT_H[1] * s and 0.2 * s <= w <= DIGIT_W * s:
            fill = float((lab[sl] == i + 1).mean())
            if DIGIT_FILL[0] <= fill <= DIGIT_FILL[1]:
                cand.append((i + 1, sl))
    n = 0
    for k, sl in cand:
        cy, cx = (sl[0].start + sl[0].stop) / 2, (sl[1].start + sl[1].stop) / 2
        if any(abs((b[0].start + b[0].stop) / 2 - cy) < 0.8 * s and
               min(abs(b[1].start - cx), abs(b[1].stop - cx)) < TEXT_NEAR * s for b in big):
            continue
        # 흐린 테두리까지: 2px 넓힌 자리에서 다른 기호의 잉크가 아닌 곳은 모두 흰색
        y0, y1 = max(0, sl[0].start - 3), sl[0].stop + 3
        x0, x1 = max(0, sl[1].start - 3), sl[1].stop + 3
        own = nd.binary_dilation(lab[y0:y1, x0:x1] == k, iterations=2)
        other = (lab[y0:y1, x0:x1] != 0) & (lab[y0:y1, x0:x1] != k)
        im[y0:y1, x0:x1][own & ~other] = 255
        n += 1
    Image.fromarray(im).save(out, dpi=(300, 300))
    return n


def extract(video: str | Path, out_dir: str | Path, fps: float = FPS, tab: bool = False,
            max_seconds: float | None = None) -> list[Strip]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    strips = follow(video, fps, tab, max_seconds)
    for i, s in enumerate(strips):
        s.image = out / f"s{i:03d}.png"
        # TAB 은 직접 읽으므로(tab_read) 줄이지 않는다: 작은 숫자가 뭉개지면 5·6, 0·1 을 헷갈린다
        clean(s, max(OUT_SPACE, s.space) if tab else OUT_SPACE).save(s.image, dpi=(300, 300))
        s.obs = []
    return strips


def read_meter(video: str | Path, work: Path, details: bool = False):
    """Read corroborated compound signatures from the start of a score video.

    No digit erasure: signature and tuplet numbers are musical material too.
    Ordinary videos and conflicting readings leave the audio grid alone.
    """
    from collections import Counter
    from music21 import converter, meter, stream
    from PIL import Image
    import sheet_import as SI
    strips = extract(video, work / "strips", fps=1.0, max_seconds=12)
    if not strips:
        return None
    inputs = []
    for i, s in enumerate(strips[:2]):
        for scale in (0.6, 0.75):
            with Image.open(s.image) as im:
                dst = work / f"meter_{i}_{scale}.png"
                im.resize((round(im.width * scale), round(im.height * scale)), Image.Resampling.LANCZOS).save(dst, dpi=(300, 300))
                inputs.append(dst)
    votes = Counter()
    counts = []
    for i, f in enumerate(SI.recognize_each(inputs, work / "omr", timeout=150)):
        if f is None:
            continue
        try:
            score = converter.parse(str(f))
            sigs = {t.ratioString for t in score.recurse().getElementsByClass(meter.TimeSignature)}
            if i < 2 and len(score.parts) == getattr(strips[0], 'staves', len(score.parts)):
                sizes = {len(p.getElementsByClass(stream.Measure)) for p in score.parts}
                if len(sizes) == 1:counts.append(next(iter(sizes)))
            if len(sigs) == 1:
                votes.update(sigs)
        except Exception:  # noqa: BLE001 — visual evidence is optional
            continue
    if votes:
        signature, n = votes.most_common(1)[0]
        if signature == "6/8" and n >= 2 and n == sum(votes.values()):
            evidence = {'signature':signature}
            if (len(strips)>1 and len(counts)==2 and counts[0]==counts[1] and
                    0 < strips[1].t0-strips[0].t1 <= 2 and strips[0].t0 < 4):
                evidence.update(opening_bars=counts[0],transition_seconds=strips[1].t0)
            return evidence if details else signature
    return None


# ---------- 8va / 8vb -----------------------------------------------------------------------------------------------
def octave_lines(image: Path) -> tuple[int, int, list[tuple[int, int, int]]]:
    """Dashed 8va / 8vb lines, which Audiveris leaves out: (left, right end of the staff, [(direction, x0, x1)]).
    direction +1 = above the top staff (sounds higher), -1 = below the bottom staff."""
    from PIL import Image
    dark = np.asarray(Image.open(image).convert("L")) < 140
    sp = int(OUT_SPACE)
    wide = np.flatnonzero(dark.mean(axis=1) > 0.4)
    if not len(wide):
        return 0, 1, []
    top, bottom = int(60 + PAD * sp), int(wide[-1])       # clean() 이 놓은 첫 줄 자리 (긴 점선도 "넓은 줄"이라 wide[0] 은 못 믿음)
    cols = np.flatnonzero(dark[top:top + 4 * sp].sum(axis=0) >= 3)
    left, right = int(cols[0]), int(cols[-1])
    out = []
    for sign, ys in ((1, range(max(0, top - (PAD + 1) * sp), top - sp)), (-1, range(bottom + sp, min(dark.shape[0], bottom + (PAD + 1) * sp)))):
        best = None
        for y in ys:
            e = np.flatnonzero(np.diff(np.concatenate(([0], dark[y].astype(np.int8), [0]))))
            runs = list(zip(e[::2], e[1::2]))
            i = 0
            while i < len(runs):
                j = i
                while (j + 1 < len(runs) and 2 <= runs[j][1] - runs[j][0] <= sp and 2 <= runs[j + 1][0] - runs[j][1] <= sp
                       and abs((runs[j + 1][1] - runs[j + 1][0]) - (runs[i][1] - runs[i][0])) <= 3
                       and abs((runs[j + 1][0] - runs[j][0]) - (runs[i + 1][0] - runs[i][0])) <= 3):
                    j += 1
                a0, a1 = runs[i][0], runs[j][1]   # 점선은 홀로 있다 (글자 획이 아님): 바로 위아래가 비어 있음
                alone = max(dark[max(0, y - 7), a0:a1].mean(), dark[min(len(dark) - 1, y + 7), a0:a1].mean()) < 0.12
                if j - i >= 5 and alone and (best is None or runs[j][1] - runs[i][0] > best[1] - best[0]):
                    best = (int(runs[i][0]), int(runs[j][1]), y)
                i = j + 1
        if best:
            x0, x1, y = best
            mark = dark[max(0, y - sp):y + sp, max(0, x0 - 2 * sp):x0 - 1]        # 점선 왼쪽의 "8"
            if mark.any(axis=1).sum() >= 0.5 * sp:
                out.append((sign, x0 - int(2.2 * sp), x1 + 4))
    return left, right, out


def octave_shifts(image: Path, mxl: Path, staves: int) -> dict[tuple[int, int, int], int]:
    """(staff, bar, onset in 1/96 beat) -> +12 / -12 for the notes under a dashed 8va line, by their printed x."""
    import zipfile
    import xml.etree.ElementTree as ET
    left, right, lines = octave_lines(image)
    if not lines:
        return {}
    with zipfile.ZipFile(mxl) as z:
        name = next(n for n in z.namelist() if n.endswith(".xml") and "META-INF" not in n)
        root = ET.fromstring(z.read(name))
    if root.find(".//octave-shift") is not None:  # 읽기 프로그램이 이미 처리함
        return {}
    found: dict[tuple[int, int, int], int] = {}
    base = 0
    for part in root.findall("part"):
        bars = part.findall("measure")
        total = sum(float(m.get("width") or 0) for m in bars)
        n_staves = max([int(x.text) for x in part.iter("staves")] or [1])
        if not total:
            return {}
        done, div = 0.0, 1
        for b, m in enumerate(bars):
            at = last = 0
            for el in m:
                if el.tag == "attributes" and el.find("divisions") is not None:
                    div = int(el.find("divisions").text)
                elif el.tag in ("backup", "forward"):
                    at += int(el.find("duration").text) * (1 if el.tag == "forward" else -1)
                elif el.tag == "note":
                    onset = last if el.find("chord") is not None else at
                    dur = el.find("duration")
                    if el.find("chord") is None:
                        last = at
                        at += int(dur.text) if dur is not None else 0
                    if el.find("pitch") is None or el.get("default-x") is None:
                        continue
                    staff = base + int(el.findtext("staff") or 1) - 1
                    x = left + (done + float(el.get("default-x"))) / total * (right - left)
                    for sign, x0, x1 in lines:
                        if staff == (0 if sign > 0 else staves - 1) and x0 <= x <= x1:
                            found[(staff, b, round(onset * 96 / div))] = 12 * sign
            done += float(m.get("width") or 0)
        base += n_staves
    return found


# ---------- reading -------------------------------------------------------------------------------------------------
def join(strips: list[Strip], files: list[Path | None]) -> dict:
    """One .mxl per system -> the dict sheet_import.build_sheet takes. Bars are laid end to end; a bar whose length
    does not fit the time signature is squeezed into it and listed in info["check_bars"] so people can be told."""
    from collections import Counter

    from music21 import chord as m21chord, converter, harmony, key as m21key, meter, note, stream, tempo as m21tempo

    TPB = 960
    parts: list[list] = []
    names: Counter = Counter()
    sharps: list[int] = []
    beats_per_bar, bars_by_len = 4.0, Counter()
    signature, signatures = None, Counter()
    chords: list[tuple[int, str]] = []
    check: list[int] = []
    unread, bpm, tick, bar_no = 0, None, 0, 0
    typical = 0                                   # 못 읽은 줄도 자리는 비워 둔다
    times: list[list[float]] = []                 # 줄마다 [시작 틱, 끝 틱, 화면에 나온 처음 초, 마지막 초] — 소리와 맞출 때 (merge.py)
    for s, f in zip(strips, files):
        tick0 = tick
        sc = None
        if f is not None:
            try:
                sc = converter.parse(str(f))
            except Exception:  # noqa: BLE001 — 한 줄이 깨져도 나머지는 살린다
                sc = None
        staves = list(sc.parts) if sc is not None else []
        if not staves or len(staves) != getattr(s, "staves", len(staves)):
            # A lost piano hand is not a valid one-part system. Its guessed meter
            # must not replace the printed signature for all subsequent systems.
            unread += 1
            for _ in range(typical):
                bar_no += 1
                check.append(bar_no)
                tick += int(round(beats_per_bar * TPB))
            times.append([tick0, tick, float(s.t0), float(s.t1)])
            continue
        names.update(p.partName or "" for p in staves)
        ks = [k.sharps for k in sc.recurse().getElementsByClass(m21key.KeySignature)]
        if ks:
            sharps += [Counter(ks).most_common(1)[0][0]] * len(staves)
        mm = sc.recurse().getElementsByClass(m21tempo.MetronomeMark).first()
        if bpm is None and mm is not None and mm.getQuarterBPM():
            bpm = float(mm.getQuarterBPM())
        raw = [list(p.getElementsByClass(stream.Measure)) for p in staves]
        cooked = []
        for p in staves:
            try:
                p = p.stripTies(inPlace=False)
            except Exception:  # noqa: BLE001
                pass
            cooked.append(list(p.getElementsByClass(stream.Measure)))
        try:
            octave = octave_shifts(s.image, f, len(staves))
        except Exception:  # noqa: BLE001 — 옥타브 표시를 못 읽어도 악보는 살린다
            octave = {}
        n_bars = max(map(len, raw))
        typical = n_bars
        while len(parts) < len(staves):
            parts.append([])
        for b in range(n_bars):
            bar_no += 1
            for ms in raw:
                sig = ms[b].getElementsByClass(meter.TimeSignature).first() if b < len(ms) else None
                if sig is not None:
                    beats_per_bar = float(sig.barDuration.quarterLength)
                    signature = sig.ratioString
            length = max((float(ms[b].highestTime) for ms in raw if b < len(ms)), default=beats_per_bar)
            k = beats_per_bar / length if length > beats_per_bar + 0.01 else 1.0
            if abs(length - beats_per_bar) > 0.01 and (bar_no > 1 or length > beats_per_bar):
                check.append(bar_no)
            size = int(round(beats_per_bar * TPB))
            for i, ms in enumerate(cooked):
                if b >= len(ms):
                    continue
                for n in ms[b].flatten().notes:
                    at = int(round(float(n.offset) * k * 8)) * TPB // 8 if k != 1.0 else int(round(float(n.offset) * TPB))
                    if isinstance(n, harmony.ChordSymbol):
                        fig = (n.figure or "").replace("-", "b")
                        if fig:
                            chords.append((tick + at, fig))
                        continue
                    if isinstance(n, m21chord.Chord):
                        ps = sorted({x.midi for x in n.pitches})
                    elif isinstance(n, note.Note):
                        ps = [n.pitch.midi]
                    else:
                        continue
                    up = octave.get((i, b, round(float(n.offset) * 96)), 0)
                    ps = [p + up for p in ps]
                    parts[i].append((tick + min(at, size - TPB // 8), max(TPB // 8, int(round(float(n.quarterLength) * k * 8)) * TPB // 8 if k != 1.0
                                                                                else int(round(float(n.quarterLength) * TPB))), ps))
            bars_by_len[beats_per_bar] += 1
            if signature:
                signatures[signature] += 1
            tick += size
        times.append([tick0, tick, float(s.t0), float(s.t1)])
    if not any(parts):
        raise RuntimeError("영상 속 악보를 읽지 못했습니다")
    import sheet_import as SI
    if bpm is None:                               # 빠르기 표시가 없으면: 전체 박 수 ÷ 악보가 보인 시간
        secs = max(s.t1 for s in strips) - min(s.t0 for s in strips) + 1.0 / FPS
        bpm = tick / TPB / max(5.0, secs) * 60
    num_beats = bars_by_len.most_common(1)[0][0]
    key = None
    if sharps:
        k = m21key.KeySignature(Counter(sharps).most_common(1)[0][0]).asKey("major")
        key = (k.tonic.pitchClass, "major")
    elif bar_no:
        key = (0, "major")
    piano = len(parts) == 2 and names.get("Piano", 0) > sum(names.values()) / 2
    # 큰보표가 아니면 맨 위 보표가 멜로디 (아래 보표가 더 높은 오블리가토일 때도) — sheet_import.assign_roles 가 이름을 본다
    label = ["멜로디" if i == 0 and len(parts) > 1 and not piano else f"보표 {i + 1}" for i in range(len(parts))]
    return {"parts": [{"name": label[i], "events": SI._merge(ev), "percussion": False} for i, ev in enumerate(parts) if ev],
            "chords": chords, "num_beats": int(round(num_beats)), "tempo": int(round(bpm)), "key": key, "piano": piano,
            "written_tempo": True,
            "time_signature": signatures.most_common(1)[0][0] if signatures else None,
            "info": {"video": True, "systems": len(strips), "unread_systems": unread, "bars": bar_no, "check_bars": check,
                     "mixed_meter": len(bars_by_len) > 1, "times": times}}


def _overlaps(notes: list, beats: float) -> bool:
    on = sorted({(n[0], n[1]) for n in notes})
    if not on:
        return False
    if on[-1][0] + on[-1][1] > beats + 1e-6:
        return True
    return any(p + ln > q + 1e-6 for (p, ln), (q, _) in zip(on, on[1:]))


def tab_join(strips: list[Strip]) -> dict:
    """TAB 줄 그림들 → sheet_import.build_sheet 가 받는 dict (tab_read 로 읽음). 4/4 로 본다.
    박자 꼬리로 길이 합이 마디와 안 맞은 마디는 x 위치로 놓고 check_bars 에 넣는다."""
    import sheet_import as SI
    import tab_read
    TPB = 960
    beats = 4.0
    read = tab_read.read_files([s.image for s in strips], beats)
    events: list = []
    fretted: list = []                           # [틱, 길이, [[줄, 프렛], ...], 마디] — 학습 정답용
    check: list[int] = []
    times: list[list[float]] = []
    measure = int(beats * TPB)
    filled: set[int] = set()
    bar_no = 0
    from collections import Counter
    prev_t1 = None
    for s, bars in zip(strips, read):
        first = None
        # 줄의 첫 마디 번호: 읽힌 마디 번호들(번호 - 줄 안 순서)의 다수결. 앞 줄과 겹치거나 조금 건너뛸 수 있다
        # 화면에 앞 줄과 함께 보였던 줄만 앞 마디로 돌아갈 수 있다 (안 겹쳤는데 작은 번호 = 잘못 읽은 번호)
        overlap = prev_t1 is not None and s.t0 <= prev_t1
        lower = bar_no - 8 if overlap else bar_no
        votes = Counter(num - i for i, (num, _) in enumerate(bars or [])
                        if num and lower < num - i <= bar_no + 16)
        start = votes.most_common(1)[0][0] if votes else bar_no + 1
        prev_t1 = s.t1
        for i, (num, notes) in enumerate(bars or []):
            bar_no = start + i
            first = bar_no if first is None else first
            if bar_no in filled:                 # 같은 줄이 다시 보였다
                continue
            filled.add(bar_no)
            tick = (bar_no - 1) * measure
            if _overlaps(notes, beats):         # 음이 겹치거나 마디를 넘침 = 길이를 잘못 읽음 (모자람은 쉼표·벤드 되돌림)
                check.append(bar_no)
            for p, ln, ps, *frets in notes:
                t, l = tick + int(round(p * TPB)), max(TPB // 8, int(round(ln * TPB)))
                events.append((t, l, ps))
                if frets:
                    fretted.append([t, l, [list(x) for x in frets[0]], bar_no])
        if first is not None:
            times.append([(first - 1) * measure, bar_no * measure, float(s.t0), float(s.t1)])
    tick = bar_no * measure
    check = sorted(set(check))
    if not events:
        raise RuntimeError("영상 속 TAB 을 읽지 못했습니다")
    secs = max(s.t1 for s in strips) - min(s.t0 for s in strips) + 1.0 / FPS
    bpm = tick / TPB / max(5.0, secs) * 60
    return {"parts": [{"name": "기타", "events": SI._merge(events), "percussion": False}], "chords": [],
            "num_beats": int(beats), "tempo": int(round(bpm)), "key": None, "piano": False, "tab": True,
            "written_tempo": True,
            "info": {"video": True, "tab": True, "systems": len(strips), "unread_systems": sum(not b for b in read),
                     "bars": bar_no, "check_bars": check, "mixed_meter": False, "times": times,
                     "frets": fretted}}


def retry_incomplete(strips: list[Strip], files: list[Path | None], work: Path) -> list[Path | None]:
    """Retry a system at a smaller scale when OMR lost one of the visible staves.

    Large, clear piano systems can be misread as a single Voice with merged bars.
    Only replace the first reading when the retry recovers the expected staff count.
    """
    from music21 import converter
    from PIL import Image
    import sheet_import as SI

    def count(path):
        if path is None:
            return 0
        try:
            return len(converter.parse(str(path)).parts)
        except Exception:  # noqa: BLE001 — retry an unreadable system too
            return 0

    missing = [i for i, (s, f) in enumerate(zip(strips, files)) if count(f) != s.staves]
    if not missing:
        return files
    inputs = []
    directory = work / "smaller"
    directory.mkdir(parents=True, exist_ok=True)
    for i in missing:
        with Image.open(strips[i].image) as im:
            # 20px staff spacing -> 12px, without changing the printed content.
            im = im.resize((max(1, round(im.width * 0.6)), max(1, round(im.height * 0.6))), Image.Resampling.LANCZOS)
            dst = directory / strips[i].image.name
            im.save(dst, dpi=(300, 300))
            inputs.append(dst)
    result = list(files)
    for i, candidate in zip(missing, SI.recognize_each(inputs, work / "omr_smaller")):
        if count(candidate) == strips[i].staves:
            result[i] = candidate
    return result


def read(video: str | Path, work: str | Path) -> dict:
    """Score video -> sheet dict. Raises RuntimeError when there is no readable score on screen."""
    import sheet_import as SI
    work = Path(work)
    if os.environ.get("SORI_FORCE_TAB"):          # 학습 정답 만들기: 오선+TAB 영상도 TAB(줄·프렛)으로 읽는다
        tabs = extract(video, work / "tab_strips", tab=True)
        if tabs:
            return tab_join(tabs)
    strips = extract(video, work / "strips")
    shown = sum(s.t1 - s.t0 for s in strips)
    if shown < TAB_CHECK:
        # 오선 없이 TAB 만 있는 기타 악보 영상. 오선이 잠깐 보이는 장면(악보 표지·다른 그림)만 있으면 TAB 이 더 오래
        # 보이므로 TAB 으로 읽는다 ('꿈꾸던 어른이 되었나요' 영상: 오선 11초, TAB 200초)
        tabs = extract(video, work / "tab_strips", tab=True)
        if tabs and sum(s.t1 - s.t0 for s in tabs) > 2 * shown:
            return tab_join(tabs)
    if not strips:
        raise RuntimeError("영상에서 악보를 찾지 못했습니다")
    # Tuplet numbers and fingering digits cannot safely be distinguished by size.
    # A literal video-score request must retain the printed marks.
    inputs = [s.image for s in strips]
    files = SI.recognize_each(inputs, work / "omr")
    files = retry_incomplete(strips, files, work)
    if sum(f is not None for f in files) < 0.5 * len(strips):
        raise RuntimeError("영상 속 악보가 흐려서 절반 넘게 읽지 못했습니다")
    result = join(strips, files)
    info = result["info"]
    if info["unread_systems"] or len(info["check_bars"]) > info["bars"] * 0.25:
        raise RuntimeError(f"영상 악보 {info['bars']}마디 중 {len(info['check_bars'])}마디의 리듬을 안정적으로 읽지 못했습니다. 원본 그대로의 채보 품질을 확인할 수 없습니다")
    xml = join_notation(strips, files, work / "recognized.musicxml")
    if xml is None:
        raise RuntimeError("영상 악보의 보표를 모두 읽지 못해 원본 표기를 보존할 수 없습니다")
    result["written_xml"] = xml
    result["written_parts"] = max(s.staves for s in strips)
    result["info"]["notation_preserved"] = True
    return result


def join_notation(strips: list[Strip], files: list[Path | None], out: Path) -> str | None:
    """Keep OMR voices, ties, tuplets and individual durations across systems.

    The event representation is still kept for other arrangements and alignment;
    faithful output uses this notation instead of quantizing it a second time.
    Incomplete systems cannot silently disappear from a literal copy.
    """
    import copy
    from music21 import converter, layout, meter, stream
    scores = []
    for s, f in zip(strips, files):
        if f is None:
            return None
        score = converter.parse(str(f))
        if len(score.parts) != s.staves:
            return None
        scores.append(score)
    count = len(scores[0].parts)
    if any(len(s.parts) != count for s in scores):
        return None
    joined = stream.Score()
    parts = []
    for i, source in enumerate(scores[0].parts):
        part = stream.PartStaff(id=f"staff{i + 1}") if isinstance(source, stream.PartStaff) else stream.Part(id=f"part{i + 1}")
        part.partName = source.partName
        joined.insert(0, part)
        parts.append(part)
    bar, at, length = 0, 0.0, 4.0
    for score in scores:
        rows = [list(p.getElementsByClass(stream.Measure)) for p in score.parts]
        if len({len(ms) for ms in rows}) != 1:
            return None
        for b in range(len(rows[0])):
            bar += 1
            for ms in rows:
                sig = ms[b].getElementsByClass(meter.TimeSignature).first()
                if sig is not None:
                    length = float(sig.barDuration.quarterLength)
            for part, ms in zip(parts, rows):
                m = copy.deepcopy(ms[b])
                m.number, m.numberSuffix = bar, None
                for el in list(m.recurse().getElementsByClass(layout.LayoutBase)):
                    el.activeSite.remove(el)
                part.insert(at, m)
            at += length
    if count == 2 and all(isinstance(p, stream.PartStaff) for p in parts):
        joined.insert(0, layout.StaffGroup(parts, symbol="brace", barTogether=True))
    joined.write("musicxml", fp=str(out), makeNotation=False)
    return out.read_text(encoding="utf-8")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--out", default="strips")
    a = ap.parse_args()
    for s in extract(a.video, a.out):
        print(f"{s.image.name}  {s.t0:6.1f}~{s.t1:6.1f}s  y={s.y:5.0f}  staves={s.staves}  space={s.space:.1f}  seen={s.seen}")
