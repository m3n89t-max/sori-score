"use client";

import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { PEAKS_PER_SEC, type Where } from "@/lib/compare-player";
import { barAt, eventsInBar, isDrums, koName, type NoteRef, type PartInfo, type Selection, type TimeMap } from "@/lib/studio";
import { snap, type NoteChange } from "@/lib/edit-tools";
import type { PartsJson } from "@/lib/score-text";
import type { PenTool } from "./EditPanel";

type Props = {
  data: PartsJson; // 아직 적용하지 않은 수정까지 반영한 음표
  infos: PartInfo[];
  hidden: Set<string>;
  starts: number[]; // 마디 시작 틱 (끝 하나 포함)
  map: TimeMap;
  peaks: Float32Array | null;
  duration: number; // 원음 길이 (없으면 0)
  selection: Selection | null;
  picked: NoteRef | null;
  cursor: number;
  playing: boolean;
  where: () => Where | null;
  onSelect: (s: Selection) => void;
  onPickNote: (n: NoteRef) => void;
  onCursor: (sec: number) => void;
  /** 직접 편집(3-15): 음 그림을 크게 펼치고 이 파트의 음을 끌고·찍고·지운다 */
  edit?: {
    role: string;
    tool: PenTool;
    grid: number; // 틱
    length: number; // 틱
    height: number; // 음 그림 높이
    pitchOnly: boolean; // 올린 악보 그대로: 높이만
    onChange: (n: NoteRef, to: NoteChange) => void;
    onDraw: (to: NoteChange) => void;
    onErase: (n: NoteRef) => void;
    onTap: (role: string, pitch: number) => void;
  } | null;
};
type Ghost = NoteChange & { ref: NoteRef | null; kind: "move" | "length" | "draw"; start: NoteChange };
const BLACK = new Set([1, 3, 6, 8, 10]);

const HEAD = 18;
type View = { from: number; span: number };

/** 원음 파형 + 마디 눈금 + 채보한 음(피아노 롤). 위는 곡 전체, 아래는 크게 본 구간. */
export default function CompareStrip(p: Props) {
  const { data, infos, hidden, starts, map, peaks, duration, selection, picked, cursor, playing, where, onSelect, onPickNote, onCursor, edit } = p;
  const [ghost, setGhost] = useState<Ghost | null>(null);
  const editRole = edit?.role ?? null;
  const box = useRef<HTMLDivElement>(null);
  const overview = useRef<HTMLCanvasElement>(null);
  const detail = useRef<HTMLCanvasElement>(null);
  const headAll = useRef<HTMLDivElement>(null);
  const headNow = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [view, setView] = useState<View | null>(null);
  const compact = width > 0 && width < 640;

  const secs = useMemo(() => starts.map((t) => map.toSec(t)), [starts, map]);
  const lo = Math.min(0, secs[0]);
  const hi = Math.max(duration, secs[secs.length - 1]);
  const total = Math.max(1, hi - lo);

  // 처음에는 8마디(휴대폰 4마디)쯤 보이게
  const span0 = Math.min(total, Math.max(4, (secs[Math.min(secs.length - 1, compact ? 4 : 8)] ?? total) - secs[0]));
  const v: View = view ?? { from: secs[0], span: span0 };
  const clamp = useCallback(
    (x: View): View => {
      const span = Math.min(total, Math.max(1.5, x.span));
      return { span, from: Math.min(Math.max(lo, x.from), hi - span) };
    },
    [lo, hi, total],
  );
  const viewRef = useRef(v);
  useEffect(() => {
    viewRef.current = v;
  });

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width)));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  // 고른 마디가 보이는 범위 밖이면 그리로
  useEffect(() => {
    if (!selection || playing) return;
    const a = secs[selection.bar - 1];
    const b = secs[Math.min(selection.barEnd, secs.length - 1)];
    const cur = viewRef.current;
    if (a === undefined || (a >= cur.from - 0.01 && Math.min(b, a + cur.span * 0.5) <= cur.from + cur.span)) return;
    setView(clamp({ span: cur.span, from: a - cur.span * 0.15 }));
  }, [selection, secs, clamp, playing]);

  const waveH = peaks ? (compact ? 38 : 54) : 0;
  const rollH = edit ? edit.height : compact ? 64 : 92;
  const H = HEAD + waveH + rollH;
  const OH = peaks ? (compact ? 30 : 40) : 22;

  const fit = useMemo(() => {
    let a = 127;
    let b = 0;
    for (const i of infos) {
      if (isDrums(i.role) || (editRole && !isDrums(editRole) ? i.role !== editRole : hidden.has(i.role))) continue;
      for (const [, , ps] of data.parts[i.role] ?? []) for (const q of ps) {
        if (q < a) a = q;
        if (q > b) b = q;
      }
    }
    if (a > b) return { a: 48, b: 72 };
    if (!editRole) return { a: a - 2, b: b + 2 };
    const more = Math.max(3, Math.ceil((24 - (b - a)) / 2)); // 위아래로 옮길 자리
    return { a: Math.max(21, a - more), b: Math.min(108, b + more) };
  }, [data, infos, hidden, editRole]);
  // 편집 중에는 음이 범위를 벗어날 때만 다시 잡는다 (찍거나 끌 때마다 그림이 움직이면 방금 놓은 음을 놓친다)
  const [held, setHeld] = useState({ role: editRole, ...fit });
  const inside = useMemo(
    () => !!editRole && (data.parts[editRole] ?? []).every(([, , ps]) => isDrums(editRole) || ps.every((q) => q >= held.a && q <= held.b)),
    [data, editRole, held],
  );
  const keep = held.role === editRole && inside;
  if (!keep && (held.role !== editRole || held.a !== fit.a || held.b !== fit.b)) setHeld({ role: editRole, ...fit });
  const range = keep ? held : fit;
  const gridTicks = edit?.grid ?? data.tpb;
  const rowH = rollH / (range.b - range.a + 1);
  const x = (sec: number) => ((sec - v.from) / v.span) * width;
  const y = (pitch: number) => HEAD + waveH + (range.b - pitch) * rowH;
  const noteH = Math.max(3, Math.min(edit ? 14 : 9, rowH * (edit ? 1 : 1.3)));

  // 곡 전체
  useLayoutEffect(() => {
    const g = prepare(overview.current, width, OH);
    if (!g) return;
    g.fillStyle = "#faf8f4";
    g.fillRect(0, 0, width, OH);
    if (peaks) {
      g.fillStyle = "#b9b2a6";
      for (let i = 0; i < width; i++) {
        const m = peakIn(peaks, lo + (i / width) * total, lo + ((i + 1) / width) * total);
        const h = Math.max(1, m * (OH - 4));
        g.fillRect(i, (OH - h) / 2, 1, h);
      }
    } else {
      // 원음이 없으면 멜로디 윤곽으로 곡의 흐름을
      for (const i of infos) {
        if (isDrums(i.role) || hidden.has(i.role)) continue;
        g.fillStyle = i.color;
        for (const [t, , ps] of data.parts[i.role] ?? []) {
          const px = ((map.toSec(t) - lo) / total) * width;
          for (const q of ps) g.fillRect(px, ((range.b - q) / (range.b - range.a + 1)) * (OH - 2), 1.5, 2);
        }
      }
    }
  }, [peaks, width, OH, lo, total, data, infos, hidden, map, range]);

  // 크게 본 구간
  useLayoutEffect(() => {
    const g = prepare(detail.current, width, H);
    if (!g) return;
    const px = (sec: number) => ((sec - v.from) / v.span) * width;
    g.fillStyle = "#fff";
    g.fillRect(0, 0, width, H);
    const rowPx = rollH / (range.b - range.a + 1);
    if (editRole) {
      // 건반 줄무늬와 격자
      for (let q = range.a; q <= range.b; q++) {
        if (!BLACK.has(q % 12)) continue;
        g.fillStyle = "#f5f3ee";
        g.fillRect(0, HEAD + waveH + (range.b - q) * rowPx, width, rowPx);
      }
      const step = gridTicks;
      for (let b = 1; b < starts.length; b++) {
        if (secs[b] < v.from || secs[b - 1] > v.from + v.span) continue;
        for (let t = starts[b - 1] + step, k = 1; t < starts[b] - 1; t += step, k++) {
          const onBeat = Math.abs((k * step) / data.tpb - Math.round((k * step) / data.tpb)) < 0.01;
          g.fillStyle = onBeat ? "#e3dfd6" : "#f0ede6";
          g.fillRect(Math.round(px(map.toSec(t))), HEAD + waveH, 1, rollH);
        }
      }
    }
    // 고른 마디
    if (selection) {
      const a = px(secs[selection.bar - 1]);
      const b = px(secs[Math.min(selection.barEnd, secs.length - 1)]);
      g.fillStyle = "rgba(184,99,43,0.12)";
      g.fillRect(a, 0, b - a, H);
    }
    // 파형
    if (peaks) {
      g.fillStyle = "#8d8578";
      for (let i = 0; i < width; i++) {
        const s = v.from + (i / width) * v.span;
        const m = peakIn(peaks, s, s + v.span / width);
        const h = Math.max(1, m * (waveH - 6));
        g.fillRect(i, HEAD + (waveH - h) / 2, 1, h);
      }
    }
    // 마디 눈금
    g.font = "11px system-ui, sans-serif";
    g.textBaseline = "middle";
    let lastLabel = -100;
    for (let b = 0; b < secs.length; b++) {
      const at = px(secs[b]);
      if (at < -200 || at > width + 1) continue;
      g.fillStyle = "#d9d4ca";
      g.fillRect(Math.round(at), 0, 1, H);
      if (b < secs.length - 1 && at - lastLabel > 26 && at > -20) {
        const on = selection && b + 1 >= selection.bar && b + 1 <= selection.barEnd;
        g.fillStyle = on ? "#8f4a1c" : "#6b6b6b";
        g.fillText(String(b + 1), Math.max(2, at + 4), HEAD / 2 + 1);
        lastLabel = at;
      }
    }
    g.fillStyle = "#e6e3de";
    g.fillRect(0, HEAD + waveH, width, 1);
    // 채보한 음 (멜로디가 맨 위에 그려지게 뒤에서부터)
    const rh = rollH / (range.b - range.a + 1);
    const nh = Math.max(3, Math.min(editRole ? 14 : 9, rh * (editRole ? 1 : 1.3)));
    const order = [...infos].reverse().sort((a, b) => Number(a.role === editRole) - Number(b.role === editRole));
    for (const i of order) {
      if (hidden.has(i.role) && i.role !== editRole) continue;
      const drum = isDrums(i.role);
      for (const [t, l, ps] of data.parts[i.role] ?? []) {
        const a = px(map.toSec(t));
        const b = px(map.toSec(t + l));
        if (b < 0 || a > width) continue;
        for (const q of ps) {
          const top = drum ? H - 4 : HEAD + waveH + (range.b - q) * rh;
          if (top < HEAD + waveH) continue;
          const on = picked && picked.role === i.role && picked.note === q && starts[picked.bar - 1] <= t && t < starts[picked.bar]
            && eventsInBar(data.parts[i.role], starts, picked.bar)[picked.index - 1]?.e[0] === t;
          const moving = ghost?.ref && ghost.kind !== "draw" && on;
          g.globalAlpha = moving ? 0.25 : editRole && i.role !== editRole ? 0.22 : drum ? 0.5 : 0.85;
          g.fillStyle = i.color;
          g.beginPath();
          g.roundRect(a, top, Math.max(2, drum ? 2 : b - a - 1), drum ? 4 : nh, 1.5);
          g.fill();
          g.globalAlpha = 1;
          if (on && !moving) {
            g.strokeStyle = "#1a1a1a";
            g.lineWidth = 2;
            g.strokeRect(a - 1, top - 1, Math.max(4, b - a + 1), nh + 2);
          }
        }
      }
    }
    if (ghost && editRole) {
      const a = px(map.toSec(ghost.tick));
      const b = px(map.toSec(ghost.tick + ghost.length));
      const top = HEAD + waveH + (range.b - ghost.pitch) * rh;
      g.fillStyle = infos.find((i) => i.role === editRole)?.color ?? "#b8632b";
      g.beginPath();
      g.roundRect(a, top, Math.max(4, b - a - 1), nh, 2);
      g.fill();
      g.strokeStyle = "#1a1a1a";
      g.lineWidth = 2;
      g.stroke();
    }
    if (editRole) {
      // 왼쪽 음 이름 (도마다), 끄는 중이면 그 음
      g.font = "10px system-ui, sans-serif";
      for (let q = range.a; q <= range.b; q++) {
        if (q % 12 !== 0) continue;
        const mid = HEAD + waveH + (range.b - q + 0.5) * rh;
        g.fillStyle = "rgba(255,255,255,0.85)";
        g.fillRect(0, mid - 6, 24, 12);
        g.fillStyle = "#6b6b6b";
        g.fillText(koName(q), 3, mid);
      }
      if (ghost) {
        const a = Math.min(width - 34, Math.max(2, px(map.toSec(ghost.tick))));
        const top = HEAD + waveH + (range.b - ghost.pitch) * rh;
        const ly = top > HEAD + waveH + 18 ? top - 17 : top + nh + 3;
        g.fillStyle = "#1a1a1a";
        g.fillRect(a, ly, 34, 14);
        g.fillStyle = "#fff";
        g.fillText(koName(ghost.pitch), a + 4, ly + 7);
      }
    }
  }, [editRole, gridTicks, ghost, width, H, waveH, rollH, v.from, v.span, peaks, data, infos, hidden, map, secs, selection, picked, range, starts]);

  // 지금 자리 표시: 재생 중에는 매 화면, 아니면 커서
  useEffect(() => {
    let raf = 0;
    const place = (sec: number) => {
      const cur = viewRef.current;
      if (headAll.current) headAll.current.style.transform = `translateX(${((sec - lo) / total) * width}px)`;
      if (headNow.current) {
        const at = ((sec - cur.from) / cur.span) * width;
        headNow.current.style.transform = `translateX(${at}px)`;
        headNow.current.style.opacity = at < -1 || at > width + 1 ? "0" : "1";
      }
    };
    if (!playing) {
      place(cursor);
      return;
    }
    const tick = () => {
      const w = where();
      if (w) {
        place(w.sec);
        const cur = viewRef.current;
        if (w.sec > cur.from + cur.span * 0.92 || w.sec < cur.from) setView(clamp({ span: cur.span, from: w.sec - cur.span * 0.08 }));
      }
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [playing, cursor, where, width, lo, total, clamp, v.from, v.span]);

  // 확대·좌우 이동 (휠은 passive 가 아니어야 페이지 확대를 막을 수 있다)
  useEffect(() => {
    const el = detail.current;
    if (!el) return;
    const onWheel = (e: WheelEvent) => {
      const cur = viewRef.current;
      if (e.ctrlKey || e.metaKey) {
        e.preventDefault();
        const at = cur.from + (e.offsetX / el.clientWidth) * cur.span;
        const span = Math.min(total, Math.max(1.5, cur.span * Math.exp(e.deltaY * 0.004)));
        setView(clamp({ span, from: at - (e.offsetX / el.clientWidth) * span }));
      } else if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) {
        e.preventDefault();
        setView(clamp({ span: cur.span, from: cur.from + ((e.deltaX || e.deltaY) / el.clientWidth) * cur.span }));
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [clamp, total]);

  // 누르기: 음 → 그 음, 빈 곳 → 마디. 마우스로 끌면 여러 마디, 손가락으로 끌면 좌우 이동
  const drag = useRef<{ x: number; bar: number; from: number; moved: boolean; touch: boolean } | null>(null);
  const barOfX = (cx: number) => barAt(starts, map.toTick(v.from + (cx / width) * v.span));
  function local(e: React.PointerEvent) {
    const r = e.currentTarget.getBoundingClientRect();
    return { cx: e.clientX - r.left, cy: e.clientY - r.top };
  }
  const pitchAt = (cy: number) => Math.min(range.b, Math.max(range.a, range.b - Math.floor((cy - HEAD - waveH) / rowH)));
  const grab = useRef<{ x: number; y: number; moved: boolean } | null>(null);
  /** 편집 중에 음 그림을 눌렀으면 true (끌기·찍기·지우기 시작) */
  function editDown(cx: number, cy: number): boolean {
    if (!edit || isDrums(edit.role) || cy < HEAD + waveH) return false;
    const hit = noteAt(cx, cy);
    if (edit.tool === "erase") {
      if (hit) edit.onErase(hit);
      return !!hit;
    }
    if (hit) {
      const e = eventsInBar(data.parts[hit.role] ?? [], starts, hit.bar)[hit.index - 1].e;
      const start = { tick: e[0], length: e[1], pitch: hit.note };
      const right = x(map.toSec(e[0] + e[1]));
      const wide = right - x(map.toSec(e[0])) > 20;
      onPickNote(hit);
      grab.current = { x: cx, y: cy, moved: false };
      setGhost({ ...start, start, ref: hit, kind: !edit.pitchOnly && wide && cx > right - 8 ? "length" : "move" });
      return true;
    }
    if (edit.tool !== "draw") return false;
    // 누른 칸의 왼쪽 격자에
    const at = map.toTick(v.from + (cx / width) * v.span);
    const lo = starts[barAt(starts, at) - 1];
    const start = { tick: lo + Math.max(0, Math.floor((at - lo) / edit.grid)) * edit.grid, length: edit.length, pitch: pitchAt(cy) };
    edit.onTap(edit.role, start.pitch);
    grab.current = { x: cx, y: cy, moved: false };
    setGhost({ ...start, start, ref: null, kind: "draw" });
    return true;
  }
  function editMove(cx: number, cy: number) {
    const d = grab.current;
    if (!d || !ghost || !edit) return;
    if (!d.moved && Math.hypot(cx - d.x, cy - d.y) < 4) return;
    d.moved = true;
    const { start } = ghost;
    const at = (px: number) => map.toTick(v.from + (px / width) * v.span);
    const dt = at(cx) - at(d.x);
    const next = { tick: start.tick, length: start.length, pitch: start.pitch };
    if (ghost.kind === "move") {
      next.pitch = Math.min(range.b, Math.max(range.a, start.pitch - Math.round((cy - d.y) / rowH)));
      if (!edit.pitchOnly && Math.abs(dt) >= edit.grid / 2) next.tick = snap(starts, start.tick + dt, edit.grid);
    } else {
      const end = snap(starts, ghost.kind === "draw" ? Math.max(start.tick + start.length, at(cx)) : start.tick + start.length + dt, edit.grid);
      if (ghost.kind === "length" ? Math.abs(dt) >= edit.grid / 2 : at(cx) > start.tick + start.length)
        next.length = Math.min(16 * data.tpb, Math.max(edit.grid, end - start.tick));
    }
    if (next.pitch !== ghost.pitch) edit.onTap(edit.role, next.pitch);
    if (next.tick !== ghost.tick || next.length !== ghost.length || next.pitch !== ghost.pitch) setGhost({ ...ghost, ...next });
  }
  function editUp() {
    const g = ghost;
    grab.current = null;
    setGhost(null);
    if (!g || !edit) return;
    const to = { tick: g.tick, length: g.length, pitch: g.pitch };
    if (!g.ref) edit.onDraw(to);
    else if (to.tick !== g.start.tick || to.length !== g.start.length || to.pitch !== g.start.pitch) edit.onChange(g.ref, to);
  }
  function down(e: React.PointerEvent) {
    const { cx, cy } = local(e);
    e.currentTarget.setPointerCapture(e.pointerId);
    if (editDown(cx, cy)) return;
    drag.current = { x: cx, bar: barOfX(cx), from: v.from, moved: false, touch: e.pointerType !== "mouse" };
  }
  function move(e: React.PointerEvent) {
    if (grab.current) {
      const { cx, cy } = local(e);
      editMove(cx, cy);
      return;
    }
    const d = drag.current;
    if (!d) return;
    const { cx } = local(e);
    if (!d.moved && Math.abs(cx - d.x) < 6) return;
    d.moved = true;
    if (d.touch) setView(clamp({ span: v.span, from: d.from - ((cx - d.x) / width) * v.span }));
    else {
      const b = barOfX(cx);
      const next = { bar: Math.min(b, d.bar), barEnd: Math.max(b, d.bar) };
      if (next.bar !== selection?.bar || next.barEnd !== selection?.barEnd) onSelect(next);
    }
  }
  function up(e: React.PointerEvent) {
    if (grab.current) {
      editUp();
      return;
    }
    const d = drag.current;
    drag.current = null;
    if (!d || d.moved) return;
    const { cx, cy } = local(e);
    const hit = noteAt(cx, cy);
    if (hit) onPickNote(hit);
    else if (e.shiftKey && selection) onSelect({ bar: Math.min(selection.bar, d.bar), barEnd: Math.max(selection.barEnd, d.bar) });
    else onSelect({ bar: d.bar, barEnd: d.bar });
  }
  function noteAt(cx: number, cy: number): NoteRef | null {
    if (cy < HEAD + waveH) return null;
    let best: { ref: NoteRef; d: number } | null = null;
    const slop = 7;
    for (const i of infos) {
      if (isDrums(i.role) || (editRole ? i.role !== editRole : hidden.has(i.role))) continue;
      const ev = data.parts[i.role] ?? [];
      const b0 = Math.max(1, barOfX(cx) - 1);
      for (let b = b0; b <= b0 + 1; b++) {
        eventsInBar(ev, starts, b).forEach(({ e }, k) => {
          const a = x(map.toSec(e[0])) - 3;
          const z = Math.max(a + 10, x(map.toSec(e[0] + e[1])) + 1);
          if (cx < a || cx > z) return;
          for (const q of e[2]) {
            const d = Math.abs(cy - (y(q) + noteH / 2));
            if (d < slop && (!best || d < best.d)) best = { ref: { role: i.role, bar: b, index: k + 1, note: q }, d };
          }
        });
      }
    }
    return (best as { ref: NoteRef } | null)?.ref ?? null;
  }

  /** 곡 전체 줄: 누르거나 끌면 그 자리로 */
  function jump(e: React.PointerEvent) {
    if (e.type === "pointermove" && !(e.buttons & 1)) return;
    const { cx } = local(e);
    const sec = lo + (Math.min(width, Math.max(0, cx)) / width) * total;
    onCursor(sec);
    setView(clamp({ span: v.span, from: sec - v.span * 0.15 }));
  }
  const zoom = (k: number) => {
    const mid = v.from + v.span / 2;
    const span = Math.min(total, Math.max(1.5, v.span * k));
    setView(clamp({ span, from: mid - span / 2 }));
  };

  const pos = (sec: number) => ((sec - lo) / total) * 100;
  return (
    <div ref={box} className="select-none">
      {width > 0 && (
        <>
          <div
            className="relative cursor-pointer touch-none overflow-hidden rounded-t-lg border border-line"
            style={{ height: OH }}
            onPointerDown={jump}
            onPointerMove={jump}
            role="img"
            aria-label="곡 전체 흐름. 누르면 그 자리로 갑니다"
          >
            <canvas ref={overview} style={{ width: "100%", height: OH }} />
            {selection && (
              <div
                className="pointer-events-none absolute inset-y-0 bg-accent/25"
                style={{ left: `${pos(secs[selection.bar - 1])}%`, width: `${pos(secs[Math.min(selection.barEnd, secs.length - 1)]) - pos(secs[selection.bar - 1])}%` }}
              />
            )}
            <div
              className="pointer-events-none absolute inset-y-0 rounded border-2 border-foreground/50 bg-white/20"
              style={{ left: `${pos(v.from)}%`, width: `${(v.span / total) * 100}%` }}
            />
            <div ref={headAll} className="pointer-events-none absolute inset-y-0 left-0 w-0.5 bg-red-600" />
          </div>
          <div className="relative overflow-hidden rounded-b-lg border border-t-0 border-line" style={{ height: H }}>
            <canvas
              ref={detail}
              style={{ width: "100%", height: H, touchAction: edit ? "none" : "pan-y" }}
              className={edit?.tool === "draw" ? "cursor-crosshair" : "cursor-pointer"}
              onPointerDown={down}
              onPointerMove={move}
              onPointerUp={up}
              onPointerCancel={() => {
                drag.current = null;
                grab.current = null;
                setGhost(null);
              }}
              role="img"
              aria-label="원음 파형과 채보한 음. 마디나 음을 누르면 고릅니다. 아래 마디 이동 버튼으로도 고를 수 있습니다"
            />
            <div ref={headNow} className="pointer-events-none absolute inset-y-0 left-0 w-0.5 bg-red-600" />
            <div className="absolute right-1 top-0.5 flex gap-0.5">
              <Zoom label="넓게 보기" onClick={() => zoom(1.6)}>
                −
              </Zoom>
              <Zoom label="크게 보기" onClick={() => zoom(1 / 1.6)}>
                +
              </Zoom>
            </div>
          </div>
        </>
      )}
    </div>
  );
}

function Zoom({ label, onClick, children }: { label: string; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={label}
      title={label}
      className="flex h-6 w-7 items-center justify-center rounded border border-line bg-white/90 text-sm leading-none text-muted hover:border-accent hover:text-accent-ink"
    >
      {children}
    </button>
  );
}

function prepare(c: HTMLCanvasElement | null, w: number, h: number): CanvasRenderingContext2D | null {
  if (!c || !w) return null;
  const k = window.devicePixelRatio || 1;
  c.width = Math.round(w * k);
  c.height = Math.round(h * k);
  const g = c.getContext("2d");
  g?.setTransform(k, 0, 0, k, 0, 0);
  return g;
}

function peakIn(peaks: Float32Array, from: number, to: number): number {
  const a = Math.max(0, Math.floor(from * PEAKS_PER_SEC));
  const b = Math.min(peaks.length, Math.max(a + 1, Math.ceil(to * PEAKS_PER_SEC)));
  let m = 0;
  for (let i = a; i < b; i++) if (peaks[i] > m) m = peaks[i];
  return m;
}
