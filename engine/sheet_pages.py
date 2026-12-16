"""악보 PDF·사진을 한 줄(system)씩 읽어 MusicXML 하나로 (3-12).

Audiveris 에 책 전체를 맡기면 (1) 한 쪽에서만 오류가 나도 전부 실패하고 (2) 쪽마다 다른 곡으로 나누거나 (3) 줄마다 적힌
파트 이름이 다르면(첫 줄 'I', 다음 줄 이름 없음) 같은 보표를 서로 다른 파트로 갈라 놓는다. 그래서 줄을 잘라 하나씩 읽고
보표 순서대로 잇는다. 잘 안 읽힌 줄(박자가 안 맞는 마디가 있는 줄)은 그림을 달리하거나 보표 하나씩 다시 읽고, 마디마다
박자가 맞는 결과 가운데 가장 많이 나온 것을 쓴다.

    read([악보.pdf | 사진들], work) -> (MusicXML 경로, {"measures", "unread_bars", "systems", ...})
"""
from __future__ import annotations

import copy
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np

SPACE = 20.0            # 읽을 때 보표 줄 간격(px): Audiveris 가 잘 읽는 크기
LOOK_DPI = 200          # 보표를 찾을 때
# 읽어 보는 순서: 이름, 크기, 숫자(손가락 번호) 지우기, 보표 하나씩
TRIES = (("plain", 1.0, True, False), ("raw", 1.0, False, False), ("staff", 1.0, True, True), ("small", 0.85, True, False),
         ("rawstaff", 1.0, False, True), ("big", 1.2, True, False))
WORKERS = 4             # 동시에 돌리는 Audiveris 수


def _render(src: Path, dpi: float, page: int):
    import pypdfium2 as pdfium
    doc = pdfium.PdfDocument(str(src))
    try:
        return doc[page].render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        doc.close()


def pages(files: list[Path]) -> list:
    """[(그림, dpi 를 주면 다시 그려 주는 함수 또는 None)]"""
    from PIL import Image, ImageOps
    out = []
    for f in files:
        if f.suffix.lower() == ".pdf":
            import pypdfium2 as pdfium
            doc = pdfium.PdfDocument(str(f))
            n = len(doc)
            doc.close()
            out += [(_render(f, LOOK_DPI, i), lambda dpi, f=f, i=i: _render(f, dpi, i)) for i in range(n)]
        else:
            out.append((ImageOps.exif_transpose(Image.open(f)).convert("RGB"), None))
    return [_level(*p) for p in out]


def _level(im, again):
    """기울어진 사진·스캔을 바로 세운다: 가로줄이 가장 또렷하게 모이는 각도 (±4도). 똑바르면 그대로."""
    from PIL import Image
    g = im.convert("L")
    k = min(1.0, 1400 / g.width)
    g = g.resize((round(g.width * k), round(g.height * k)), Image.BILINEAR)
    a = np.asarray(g).astype(np.float32)
    ink = np.zeros_like(a)
    ink[2:-2] = np.clip(np.minimum(a[:-4], a[4:]) - a[2:-2] - 8, 0, 60)      # 가는 가로줄만
    small = Image.fromarray(ink.astype(np.uint8))

    def sharp(deg: float) -> float:
        r = np.asarray(small.rotate(deg, resample=Image.BILINEAR)).astype(np.float32).sum(axis=1)
        return float((r ** 2).sum())
    best = max(np.arange(-4, 4.01, 0.5), key=sharp)
    best = max(np.arange(best - 0.4, best + 0.41, 0.1), key=sharp)
    if abs(best) < 0.15 or sharp(best) < 1.2 * sharp(0.0):
        return im, again
    white = (255, 255, 255)
    turn = lambda x: x.rotate(float(best), resample=Image.BICUBIC, fillcolor=white)  # noqa: E731
    return turn(im), (lambda dpi: turn(again(dpi))) if again else None


def _find(rgb: np.ndarray, st: list, like: list) -> list:
    """줄 찾기 + 한두 마디뿐인 짧은 마지막 줄 (왼쪽 끝과 줄 간격이 이 쪽이나 다른 쪽의 줄 like 와 같은 것)."""
    import video_sheet as VS
    like = st or like
    if not like:
        return []
    x0 = int(np.median([s.x0 for s in like]))
    a, w = max(0, x0 - 10), int(0.16 * rgb.shape[1])
    for s in VS._staves(rgb[:, a:a + w], 0.4):
        if s.lines == like[0].lines and abs(s.space - like[0].space) < 0.05 * like[0].space and abs(s.x0 + a - x0) < s.space and all(
                s.bottom < o.top - o.space or s.top > o.bottom + o.space for o in st):
            s.x0, s.x1 = s.x0 + a, s.x1 + a
            st.append(s)
    return VS.find_systems(rgb, sorted(st, key=lambda s: s.top))


def cut(files: list[Path], out_dir: Path) -> list[dict]:
    """줄마다 {"image", "staves"}: 줄 간격 SPACE 로 맞춘 흑백 그림."""
    import video_sheet as VS
    from PIL import Image
    out_dir.mkdir(parents=True, exist_ok=True)
    out = []
    book = pages(files)
    found = [VS.find_staves(np.asarray(im)) for im, _ in book]
    for n, (im, again) in enumerate(book):
        rgb = np.asarray(im)
        walls = _find(rgb, found[n], [s for st in found for s in st])                                    # TAB 보표도 이웃 줄로 친다
        for i, sysm in enumerate(walls):
            if any(s.lines != 5 for s in sysm):
                continue
            k = SPACE / sysm[0].space
            above, below = VS._limits(walls, i, rgb.shape[0])
            s = sysm[0].space
            y0, y1 = max(0, above, sysm[0].top - 12 * s), min(rgb.shape[0], below, sysm[-1].bottom + 12 * s)
            src, f = (again(LOOK_DPI * k), k) if again else (im, 1.0)
            box = src.crop((0, int(y0 * f), src.width, int(y1 * f))).convert("L")
            if not again:
                box = box.resize((max(1, round(box.width * k)), max(1, round(box.height * k))), Image.LANCZOS)
                g = np.asarray(box).astype(float)
                paper = np.percentile(g, 75)
                box = Image.fromarray((255 * np.clip(g / max(1.0, 0.9 * paper), 0, 1)).astype(np.uint8))
            dst = out_dir / f"p{n + 1:02}_{i + 1:02}.png"
            _page(box).save(dst, dpi=(300, 300))
            ones = []                                     # 보표 하나씩: 이웃 보표 줄 바로 앞까지
            for j, st in enumerate(sysm):
                a = y0 if j == 0 else sysm[j - 1].bottom + 0.6 * s
                z = y1 if j + 1 == len(sysm) else sysm[j + 1].top - 0.6 * s
                one = out_dir / f"p{n + 1:02}_{i + 1:02}_s{j + 1}.png"
                _page(box.crop((0, int((a - y0) * k), box.width, int((z - y0) * k)))).save(one, dpi=(300, 300))
                ones.append(one)
            out.append({"image": dst, "ones": ones, "staves": len(sysm), "width": (sysm[0].x1 - sysm[0].x0) / s})
    return out


def _page(box):
    from PIL import Image
    page = Image.new("L", (box.width + 80, box.height + 120), 255)
    page.paste(box, (40, 60))
    return page


def _omr(images: list[Path], out_dir: Path, timeout: int) -> dict[str, Path]:
    """그림 이름 -> .mxl. 여러 Audiveris 를 함께 돌린다 (한 그림의 오류가 번지는 범위도 줄어든다)."""
    from concurrent.futures import ThreadPoolExecutor
    import sheet_import as SI
    groups = [g for g in (images[i::WORKERS] for i in range(WORKERS)) if g]
    with ThreadPoolExecutor(len(groups)) as ex:
        res = list(ex.map(lambda x: SI.recognize_each(x[1], out_dir / str(x[0]), timeout), enumerate(groups)))
    return {p.stem: f for g, r in zip(groups, res) for p, f in zip(g, r) if f is not None}


def _staves(mxl: Path | None, staves: int) -> list | None:
    """한 줄의 .mxl -> 보표마다 (마디 목록, 원래 파트). 보표 사이 마디선이 끊겨 Audiveris 가 한 줄을 위아래 여러 줄로
    나눠 읽었으면(마디가 차례로 이어지고 나머지 칸은 빔) 제자리 보표로 되돌린다. 보표 수가 안 맞으면 None."""
    if mxl is None:
        return None
    from music21 import converter, stream
    import sheet_import as SI
    try:
        sc = converter.parse(str(mxl), forceSource=True)
        if isinstance(sc, stream.Opus):
            sc = max(sc.scores, key=lambda x: len(x.recurse().notes))
        SI.repair_tuplets(sc)
    except Exception:  # noqa: BLE001 — 깨진 줄은 못 읽은 줄로
        return None
    parts = [(p, list(p.getElementsByClass(stream.Measure))) for p in sc.parts]
    bars = max((len(ms) for _, ms in parts), default=0)
    if not bars:
        return None
    for k in range(1, staves + 1):
        if bars % k:
            continue
        size = bars // k
        segs = [(ms[c * size:(c + 1) * size], p) for c in range(k) for p, ms in parts]
        if k > 1 or len(segs) != staves:
            segs = [(ms, p) for ms, p in segs if any(len(m.recurse().notesAndRests) for m in ms)]
        if len(segs) == staves:
            for ms, p in segs if k > 1 else ():             # 아래쪽 줄의 첫 마디: 앞에서 이어지는 음자리표·조표는 안 적혀 있다
                _carry(ms[0], p)
            return segs
    return None


def _carry(m, part) -> None:
    from music21 import clef, key
    for cls in (clef.Clef, key.KeySignature):
        if m.recurse().getElementsByClass(cls).first() is None:
            last = None
            for x in part.getElementsByClass("Measure"):
                if x is m:
                    break
                last = list(x.recurse().getElementsByClass(cls))[-1:] or last
            if last:
                m.insert(0, copy.deepcopy(last[0] if isinstance(last, list) else last))


def _items(m) -> list:
    return [n for n in m.recurse().notesAndRests if "ChordSymbol" not in n.classes and not n.duration.isGrace]


def _beats(m) -> float:
    """마디 길이(4분음표 수). 빈 마디는 0, 쉼표 하나뿐이면 -1 (온마디 쉼표: 어느 박자에나 맞는다)."""
    its = _items(m)
    if not its:
        return 0.0
    if all(n.isRest for n in its) and len(its) == 1:
        return -1.0
    return float(max([v.highestTime for v in m.voices] or [m.highestTime]))


def _fits(m, beats: float) -> bool:
    x = _beats(m)
    return x < 0 or abs(x - beats) < 0.01


def _sig(m) -> tuple:
    return tuple(sorted((round(float(n.getOffsetInHierarchy(m)), 2), round(float(n.quarterLength), 2),
                         tuple(p.midi for p in getattr(n, "pitches", ()))) for n in _items(m) if not n.isRest))


def _triplets(sig: tuple) -> bool:
    """셋잇단(길이 1/3·1/6박)이 세 개 묶음으로 딱 떨어지는 마디."""
    n = Counter(q for _, q, _ in sig if q in (0.33, 0.17, 0.67))
    return bool(n) and sum(n.values()) % 3 == 0


def _time_of(m):
    from music21 import meter
    ts = m.getElementsByClass(meter.TimeSignature).first()
    return float(ts.barDuration.quarterLength) if ts is not None else None


def _plain(ms: list):
    """임시표 없이 적힌 음들 (이 음들은 조표를 따른다). 줄 중간에 조가 바뀌면 거기까지."""
    from music21 import key
    for b, m in enumerate(ms):
        if b and m.recurse().getElementsByClass(key.KeySignature).first() is not None:
            return
        shown = set()
        for n in sorted((n for n in m.recurse().notes if "ChordSymbol" not in n.classes),
                        key=lambda n: float(n.getOffsetInHierarchy(m))):
            for p in n.pitches:
                at = (p.step, p.octave)
                if p.accidental is not None and p.accidental.displayStatus:
                    shown.add(at)
                elif at not in shown:
                    yield p


def _key_of(ms: list) -> int:
    """이 후보가 실제로 쓴 조표(♯ 수): 적힌 조표가 임시표 없는 음들과 어긋나면 음들이 따른 조표."""
    from music21 import key
    k = ms[0].recurse().getElementsByClass(key.KeySignature).first() if ms else None
    said = k.sharps if k is not None else 0
    seen = Counter((p.step, int(p.accidental.alter) if p.accidental else 0) for p in _plain(ms))
    if not seen:
        return said

    def wrong(sharps: int) -> int:
        alter = {p.step: int(p.accidental.alter) for p in key.KeySignature(sharps).alteredPitches}
        return sum(n for (step, a), n in seen.items() if alter.get(step, 0) != a)
    return min(range(-7, 8), key=lambda x: (wrong(x), x != said, abs(x - said)))


_TRANSPOSING = re.compile(r"horn|clarinet|trumpet|sax|cor anglais|호른|클라리넷|트럼펫|색소폰", re.I)   # 조표 없이·다른 조로 적는 악기


def _bare(cands: list, i: int, sharps: int) -> float:
    """보표 i 에서, 그 조라면 올리거나 내릴 자리의 음 가운데 임시표 없이 적힌 비율."""
    from music21 import key
    steps = {p.step for p in key.KeySignature(sharps).alteredPitches}
    bare = full = 0
    for per in cands:
        for c in per:
            if i < len(c) and c[i]:
                full += sum(p.step in steps for m in c[i][0] for n in m.recurse().notes
                            if "ChordSymbol" not in n.classes for p in n.pitches)
                bare += sum(p.step in steps for p in _plain(c[i][0]))
    return bare / full if full >= 4 else 0.0


def _fix_keys(cands: list, n_staves: list[int]) -> None:
    """줄머리 조표를 잘못 읽은 후보를 바로잡는다: 같은 보표의 앞뒤 줄, 같은 조의 다른 보표와 다수결. 임시표가 안 붙은 음만 조표대로.
    (조옮김 악기처럼 늘 다른 조로 적힌 보표는 자기 줄끼리만)"""
    votes = [[Counter(_key_of(c[i][0]) for c in per if i < len(c) and c[i]) for i in range(n)] for per, n in zip(cands, n_staves)]
    usual: dict[int, int] = {}
    for i in range(max(n_staves, default=0)):
        tot = sum((v[i] for v in votes if i < len(v)), Counter())
        if tot:
            usual[i] = tot.most_common(1)[0][0]
    if usual:                                             # 조표를 자주 놓친 보표(0 으로 읽힘)라도 다른 보표의 조로 읽힌 적이 있으면 같은 조
        most = Counter(usual.values()).most_common(1)[0][0]
        for i in usual:
            tot = sum((v[i] for v in votes if i < len(v)), Counter())
            names = " ".join(str(c[i][1].partName) for per in cands for c in per if i < len(c) and c[i])
            # 조표가 정말 없는 보표라면 그 조의 음에 ♯·♭ 이 하나씩 붙어 있다. 하나도 없으면 조표를 못 읽은 것
            if tot[most] >= 0.2 * sum(tot.values()) or (usual[i] == 0 and not _TRANSPOSING.search(names)
                                                        and _bare(cands, i, most) >= 0.8):
                usual[i] = most
    for s, per in enumerate(cands):
        for i in range(n_staves[s]):
            sum_: Counter = Counter()
            for j, v in enumerate(votes[s]):
                if j == i or usual.get(j) == usual.get(i):
                    for k, n in v.items():
                        sum_[k] += n * (1.0 if j == i else 0.7)
            for near in (s - 1, s + 1):
                if 0 <= near < len(votes) and i < len(votes[near]):
                    for k, n in votes[near][i].items():
                        sum_[k] += 0.5 * n
            if not sum_:
                continue
            want = sum_.most_common(1)[0][0]
            for c in per:
                if i < len(c) and c[i] and _key_of(c[i][0]) != want:
                    _rekey(c[i][0], want)


def _mid_keys(cands: list, n_staves: list[int]) -> None:
    """줄 가운데에서 바뀐 조표가 다음 줄머리에서 원래대로면 조표가 아니다 (마디 첫 음의 ♯·♭ 을 조표로 읽은 것)."""
    from music21 import key

    def head(c, i):
        k = c[i][0][0].recurse().getElementsByClass(key.KeySignature).first() if i < len(c) and c[i] and c[i][0] else None
        return k.sharps if k is not None else None
    for s in range(len(cands) - 1):
        for i in range(n_staves[s]):
            after = Counter(h for c in cands[s + 1] if (h := head(c, i)) is not None)
            if not after:
                continue
            for c in cands[s]:
                if head(c, i) is None or head(c, i) != after.most_common(1)[0][0]:
                    continue
                ms = c[i][0]
                for b in range(1, len(ms)):
                    if any(k.sharps != head(c, i) for k in ms[b].recurse().getElementsByClass(key.KeySignature)):
                        _rekey(ms[b:], head(c, i))
                        for m in ms[b:]:
                            for k in list(m.recurse().getElementsByClass(key.KeySignature)):
                                k.activeSite.remove(k)
                        break


def _rekey(ms: list, sharps: int) -> None:
    from music21 import key, pitch
    ks = key.KeySignature(sharps)
    for p in list(_plain(ms)):
        acc = ks.accidentalByStep(p.step)
        p.accidental = pitch.Accidental(acc.name) if acc else None
    for k in list(ms[0].recurse().getElementsByClass(key.KeySignature)):
        k.activeSite.remove(k)
    ms[0].insert(0, key.KeySignature(sharps))


def _add_triplets(m, beats: float) -> None:
    """셋잇단 '3' 을 못 읽어 길어진 마디: 빔 하나에 같은 길이 음 셋인 묶음을 모두 셋잇단으로 바꾸면 박자가 딱 맞을 때만."""
    import sheet_import as SI
    from music21 import duration
    over = _beats(m) - beats
    if over <= 0.01 or len(m.voices) > 1:
        return
    box = m.voices[0] if m.voices else m
    els = [n for n in box.notesAndRests if "ChordSymbol" not in n.classes and not n.duration.isGrace]
    groups = [g for g in SI._beam_groups(els) if len(g) == 3 and len({n.quarterLength for n in g}) == 1
              and not any(n.duration.tuplets for n in g)]
    if not groups or abs(sum(float(g[0].quarterLength) for g in groups) - over) > 0.01:
        return
    for n in (n for g in groups for n in g):
        n.duration.appendTuplet(duration.Tuplet(3, 2, n.duration.type))
    at = 0
    for n in els:
        box.setElementOffset(n, at)
        at += n.duration.quarterLength


def _meters(cands: list) -> list[list[float]]:
    """줄·마디마다 박자. 박자표가 적힌 마디부터 바뀐다(후보 과반이 그렇게 읽었을 때). 처음에 없으면 가장 흔한 마디 길이."""
    common = Counter(_beats(m) for per in cands for c in per for ms, _ in c for m in ms if _beats(m) > 0)
    cur = common.most_common(1)[0][0] if common else 4.0
    out = []
    for per in cands:
        n = _count(per)
        row = []
        for b in range(n):
            votes = Counter(_time_of(ms[b]) for c in per for ms, _ in c if len(ms) == n)
            best = [(v, t) for t, v in votes.items() if t]
            if best and max(best)[0] >= 0.5 * sum(votes.values()):
                cur = max(best)[1]
            row.append(cur)
        out.append(row)
    return out


def _count(per: list) -> int:
    """이 줄의 마디 수: 보표마다 읽은 수의 다수결."""
    votes = Counter(len(ms) for c in per for ms, _ in c)
    return max(votes, key=lambda n: (votes[n], n)) if votes else 0


def _more_chords(m, others: list) -> None:
    """고른 마디에 없는 코드 이름을 다른 후보에서 (읽을 때마다 빠뜨리는 코드가 다르다)."""
    have = [float(c.getOffsetInHierarchy(m)) for c in m.recurse().getElementsByClass("ChordSymbol")]
    for o in others:
        for c in o.recurse().getElementsByClass("ChordSymbol") if o is not m else ():
            at = float(c.getOffsetInHierarchy(o))
            if all(abs(at - h) > 0.9 for h in have):
                m.insert(at, copy.deepcopy(c))
                have.append(at)


def _pick(per: list, staves: int, beats: list[float]) -> tuple[list, int]:
    """보표·마디마다 가장 나은 후보 -> ([보표][마디] = (마디, 원래 파트) 또는 None, 박자가 안 맞는 칸 수)"""
    n, out, bad = len(beats), [], 0
    for i in range(staves):
        row = []
        for b in range(n):
            opts = [(c[i][0][b], c[i][1]) for c in per if c[i] is not None and len(c[i][0]) == n]
            for m, _ in opts:
                _add_triplets(m, beats[b])
            full = [o for o in opts if _beats(o[0]) != 0]
            good = [o for o in full if _fits(o[0], beats[b])]
            if good:
                votes = Counter(_sig(o[0]) for o in good)
                for s in votes:                               # 숫자를 안 지운 그림에서만 나오는 진짜 셋잇단이 묻히지 않게
                    votes[s] += 1.5 * _triplets(s)
                top = max(votes.values())
                same = [o for o in good if votes[_sig(o[0])] == top]
                row.append(max(same, key=lambda o: len(o[0].recurse().getElementsByClass("ChordSymbol"))))
                _more_chords(row[-1][0], [o[0] for o in opts])
            else:
                bad += 1
                row.append(min(full, key=lambda o: abs(_beats(o[0]) - beats[b])) if full else None)
        out.append(row)
    return out, bad


def read(files: list[Path], work: Path, timeout: int = 600):
    """PDF·사진 -> (MusicXML, 정보). 보표를 못 찾으면 None (부르는 쪽이 책 전체 읽기로)."""
    import video_sheet as VS
    from PIL import Image
    strips = cut(files, work / "strips")
    if not strips:
        return None
    cands: list[list] = [[] for _ in strips]              # 줄마다 후보: 보표 목록 (보표 하나씩 읽은 것은 못 읽은 자리가 None)
    todo = list(range(len(strips)))
    picked: list = [None] * len(strips)
    beats: list = [[] for _ in strips]
    for name, scale, erase, alone in TRIES:
        folder = work / name
        folder.mkdir(parents=True, exist_ok=True)
        jobs = {i: strips[i]["ones"] if alone and strips[i]["staves"] > 1 else [strips[i]["image"]] for i in todo}
        imgs = []
        for src in (f for fs in jobs.values() for f in fs):
            dst = folder / src.name
            if erase:
                VS.erase_digits(src, dst)
            else:
                Image.open(src).save(dst, dpi=(300, 300))
            if scale != 1.0:
                im = Image.open(dst)
                im.resize((round(im.width * scale), round(im.height * scale)), Image.LANCZOS).save(dst, dpi=(300, 300))
            imgs.append(dst)
        got = _omr(imgs, work / f"omr_{name}", timeout)
        for i, fs in jobs.items():
            if len(fs) == strips[i]["staves"] and (alone or len(fs) == 1 and strips[i]["staves"] == 1):
                one = [(_staves(got.get(f.stem), 1) or [None])[0] for f in fs]
                if any(one):
                    cands[i].append(one)
            else:
                c = _staves(got.get(fs[0].stem), strips[i]["staves"])
                if c:
                    cands[i].append(c)
        _fix_keys(cands, [s["staves"] for s in strips])
        _mid_keys(cands, [s["staves"] for s in strips])
        beats = _meters([[[x for x in c if x] for c in per] for per in cands])
        picked = [_pick(per, s["staves"], b) for per, s, b in zip(cands, strips, beats)]
        todo = [i for i, (p, bad) in enumerate(picked) if bad or not beats[i]]
        print(f"[sheet_pages] {name}: 남은 줄 {len(todo)}/{len(strips)}, 안 맞는 칸 {sum(b for _, b in picked)}", file=sys.stderr)
        if name == "plain":                               # 셋잇단 '3' 은 숫자를 지우지 않은 그림에서만 보인다: 늘 한 번 더
            todo = list(range(len(strips)))
        if not todo:
            break
    if sum(bool(b) for b in beats) < 0.5 * len(strips):
        return None
    return _join(strips, [p for p, _ in picked], beats, work / "joined.musicxml")


def _join(strips: list[dict], picked: list, beats: list[list[float]], out: Path):
    from music21 import clef, expressions, instrument, key, layout, meter, note, stream
    n = max(Counter(s["staves"] for s in strips).items(), key=lambda x: (x[1], x[0]))[0]
    first = next((p for p, s, b in zip(picked, strips, beats) if b and s["staves"] == n and all(any(r) for r in p)), None)
    src = [next(o for o in row if o)[1] for row in first] if first else [None] * n
    brace = n == 2 and all(isinstance(p, stream.PartStaff) or (getattr(p, "partName", None) or "").strip().lower() in ("piano", "피아노")
                           for p in src)                   # 피아노 큰보표 (Audiveris 는 중괄호로 묶인 두 줄에 Piano 라고 붙인다)
    parts = [stream.PartStaff() if brace else stream.Part() for _ in range(n)]
    for i, p in enumerate(parts):
        p.id = f"P{i + 1}"
        p.partName = src[i].partName if src[i] is not None else None
    mods = (clef, key, meter, layout, expressions, instrument)
    state = [{"clef": None, "key": None, "time": None} for _ in parts]
    per_bar = float(np.median([s["width"] / len(b) for s, b in zip(strips, beats) if b]))     # 못 읽은 줄의 마디 수 어림
    copies: list[dict] = [{} for _ in parts]               # 원래 음표 id -> 옮긴 음표 (이음줄·셈여림 쐐기를 잇기 위해)
    used: list[dict] = [{} for _ in parts]
    bar, unread, cur = 0, [], 4.0
    for p, s, row in zip(picked, strips, beats):
        for b in range(len(row) or max(1, round(s["width"] / per_bar))):
            bar += 1
            cur = row[b] if row else cur
            for i, part in enumerate(parts):
                got = p[i][b] if row and i < len(p) else None
                if got is None:
                    if i < s["staves"] and bar not in unread:
                        unread.append(bar)
                    m = stream.Measure(number=bar)
                    m.append(note.Rest(quarterLength=cur))
                else:
                    olds = list(got[0].recurse().notes)
                    m = copy.deepcopy(got[0])
                    copies[i].update({id(o): c for o, c in zip(olds, m.recurse().notes)})
                    used[i][id(got[1])] = got[1]
                    m.number, m.numberSuffix = bar, None
                    _tidy(m, state[i], mods)
                    if _beats(m) <= 0:                      # 온마디 쉼표는 박자만큼
                        for x in list(m.recurse().notesAndRests):
                            if x.isRest:
                                x.activeSite.remove(x)
                        m.insert(0, note.Rest(quarterLength=cur))
                part.append(m)
    for i, part in enumerate(parts):
        _spanners(part, used[i].values(), copies[i])
    score = stream.Score()
    for p in parts:
        score.insert(0, p)
    if brace:
        score.insert(0, layout.StaffGroup(parts, symbol="brace", barTogether=True))
    elif n > 2:
        score.insert(0, layout.StaffGroup(parts, symbol="bracket"))
    score.write("musicxml", fp=str(out))
    return out, {"systems": len(strips), "unread_bars": unread, "measures": bar}


def _spanners(part, sources, copies: dict) -> None:
    """이음줄·크레셴도 쐐기: 양 끝 음표가 모두 옮겨진 것만."""
    from music21 import dynamics, spanner
    for src in sources:
        for sp in src.recurse().getElementsByClass((spanner.Slur, dynamics.DynamicWedge)):
            ends = [copies.get(id(x)) for x in sp.getSpannedElements()]
            if len(ends) >= 2 and all(e is not None for e in ends):
                part.insert(0, type(sp)(*ends))


def _tidy(m, st: dict, mods) -> None:
    """줄머리마다 되풀이되는 음자리표·조표를 하나로, 쪽 배치와 잘못 읽은 글자(가사·지시말)는 빼고."""
    clef, key, meter, layout, expressions, instrument = mods
    for cls, k, same in ((clef.Clef, "clef", lambda a, b: type(a) is type(b)),
                         (key.KeySignature, "key", lambda a, b: a.sharps == b.sharps),
                         (meter.TimeSignature, "time", lambda a, b: a.ratioString == b.ratioString)):
        for x in list(m.recurse().getElementsByClass(cls)):
            if st[k] is not None and same(x, st[k]):
                x.activeSite.remove(x)
            else:
                st[k] = x
    for x in list(m.recurse().getElementsByClass((layout.LayoutBase, expressions.TextExpression, instrument.Instrument))):
        x.activeSite.remove(x)
    for x in m.recurse().notes:
        x.lyrics = []
