/**
 * 작업실 "직접 편집"의 계산 (3-15): 끌어 옮기기·찍기·복사·화음·박자 정리·반주 모양.
 * 결과는 모두 write_bars("이 마디들을 이 음으로") 한 가지 수정으로 서버에 간다 (engine/edits.py).
 */
import type { ScoreEdit } from "./api";
import type { PartsJson } from "./score-text";
import { barAt, eventsInBar, isDrums, partKey, type NoteEvent, type NoteRef, type PartInfo, type Selection } from "./studio";

export const GRIDS: { value: number; label: string }[] = [
  { value: 1, label: "4분" },
  { value: 0.5, label: "8분" },
  { value: 0.25, label: "16분" },
  { value: 1 / 3, label: "셋잇단" },
];
const LOW = 21;
const HIGH = 108;
const inRange = (p: number) => p >= LOW && p <= HIGH;
const uniq = (ps: number[]) => [...new Set(ps)].sort((a, b) => a - b);

/** 고른 마디의 시작·끝 틱 */
export const spanOf = (starts: number[], s: Selection) => ({ lo: starts[s.bar - 1], hi: starts[Math.min(s.barEnd, starts.length - 1)] });

const inside = (d: PartsJson, role: string, lo: number, hi: number): NoteEvent[] => (d.parts[role] ?? []).filter(([t]) => t >= lo && t < hi);

/** 한 파트의 마디들을 새 음(악보 좌표)으로 다시 쓰는 수정 */
function write(d: PartsJson, starts: number[], role: string, s: Selection, events: NoteEvent[]): ScoreEdit {
  const { lo, hi } = spanOf(starts, s);
  const notes = events
    .filter(([t, , ps]) => t >= lo && t < hi && ps.length)
    .map(([t, l, ps]): NoteEvent => [Math.round(t - lo), Math.min(16 * d.tpb, Math.max(d.tpb / 8, Math.round(l))), uniq(ps)])
    .sort((a, b) => a[0] - b[0]);
  return { op: "write_bars", part: partKey(role, Object.keys(d.parts)), bar: s.bar, bar_end: s.barEnd, notes };
}

/** 같은 마디·파트를 나중에 통째로 다시 썼으면 앞의 수정은 보낼 필요가 없다 (끌 때마다 하나씩 쌓이므로) */
export function compact(edits: ScoreEdit[]): ScoreEdit[] {
  const note = new Set<ScoreEdit["op"]>(["set_pitch", "delete_note", "add_note", "set_length", "transpose", "clear", "simplify", "write_bars"]);
  return edits.filter((e, i) => {
    if (!note.has(e.op)) return true;
    const end = e.bar_end ?? e.bar!;
    return !edits.slice(i + 1).some((w) => w.op === "write_bars" && w.part === e.part && w.bar! <= e.bar! && w.bar_end! >= end);
  });
}

/** 마디 첫 박에서 잰 격자에 맞춘 자리 */
export function snap(starts: number[], tick: number, grid: number): number {
  const t = Math.max(starts[0], tick);
  const lo = starts[barAt(starts, t) - 1];
  return Math.min(starts[starts.length - 1] - grid, lo + Math.round((t - lo) / grid) * grid);
}

// ---- 끌기·찍기 ----
export type NoteChange = { tick: number; length: number; pitch: number };

/** 음 하나를 다른 자리·길이·높이로. single = 한 번에 한 음만 내는 파트(노래·관악기) */
export function changeNote(d: PartsJson, starts: number[], ref: NoteRef, to: NoteChange, single: boolean): { edit: ScoreEdit; ref: NoteRef } | null {
  const ev = d.parts[ref.role] ?? [];
  const src = eventsInBar(ev, starts, ref.bar)[ref.index - 1];
  if (!src || !inRange(to.pitch)) return null;
  const b = barAt(starts, to.tick);
  const s = { bar: Math.min(ref.bar, b), barEnd: Math.max(ref.bar, b) };
  const { lo, hi } = spanOf(starts, s);
  const rest = inside(d, ref.role, lo, hi).flatMap((e): NoteEvent[] => {
    if (e !== src.e) return [e];
    const left = e[2].filter((p) => p !== ref.note);
    return left.length ? [[e[0], e[1], left]] : [];
  });
  return finish(d, starts, ref.role, s, put(rest, to, single), to);
}

/** 빈 곳에 음 찍기 */
export function drawNote(d: PartsJson, starts: number[], role: string, to: NoteChange, single: boolean): { edit: ScoreEdit; ref: NoteRef } | null {
  if (!inRange(to.pitch)) return null;
  const b = barAt(starts, to.tick);
  const s = { bar: b, barEnd: b };
  const { lo, hi } = spanOf(starts, s);
  return finish(d, starts, role, s, put(inside(d, role, lo, hi), to, single), to);
}

function put(events: NoteEvent[], to: NoteChange, single: boolean): NoteEvent[] {
  const at = events.findIndex(([t]) => Math.abs(t - to.tick) < 120);
  if (at < 0) return [...events, [to.tick, to.length, [to.pitch]]];
  return events.map((e, i) => (i !== at ? e : single ? [e[0], to.length, [to.pitch]] : [e[0], Math.max(e[1], to.length), uniq([...e[2], to.pitch])]));
}

function finish(d: PartsJson, starts: number[], role: string, s: Selection, events: NoteEvent[], to: NoteChange) {
  const sorted = [...events].sort((a, b) => a[0] - b[0]);
  const bar = barAt(starts, to.tick);
  const index = eventsInBar(sorted, starts, bar).findIndex(({ e }) => Math.abs(e[0] - to.tick) < 120 && e[2].includes(to.pitch)) + 1;
  return { edit: write(d, starts, role, s, sorted), ref: { role, bar, index: Math.max(1, index), note: to.pitch } };
}

// ---- 복사·붙여넣기 ----
export type Clip = { ticks: number; bars: number; roles: Record<string, NoteEvent[]> };

export function copyBars(d: PartsJson, starts: number[], roles: string[], s: Selection): Clip {
  const { lo, hi } = spanOf(starts, s);
  return {
    ticks: hi - lo,
    bars: s.barEnd - s.bar + 1,
    roles: Object.fromEntries(roles.map((r) => [r, inside(d, r, lo, hi).map(([t, l, ps]): NoteEvent => [t - lo, l, [...ps]])])),
  };
}

/** bar 마디부터 붙인다. 한 파트만 복사했으면 지금 고른 파트(role)에, 여럿이면 제 파트에. */
export function pasteBars(d: PartsJson, starts: number[], clip: Clip, bar: number, role: string): { edits: ScoreEdit[]; selection: Selection } {
  const s = { bar, barEnd: Math.min(starts.length - 1, bar + clip.bars - 1) };
  const { lo } = spanOf(starts, s);
  const from = Object.keys(clip.roles);
  const pairs = from.length === 1 && isDrums(from[0]) === isDrums(role) ? [[from[0], role]] : from.map((r) => [r, r]);
  return {
    selection: s,
    edits: pairs
      .filter(([, to]) => d.parts[to])
      .map(([r, to]) => write(d, starts, to, s, clip.roles[r].map(([t, l, ps]): NoteEvent => [t + lo, l, ps]))),
  };
}

// ---- 고른 마디의 음 바꾸기 ----
const MAJOR = [0, 2, 4, 5, 7, 9, 11];
const MINOR = [0, 2, 3, 5, 7, 8, 10];
const PC: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const pcOf = (l: string, a: string) => (PC[l] + (a === "#" ? 1 : a === "b" || a === "-" ? -1 : 0) + 12) % 12;

function scaleOf(key: string): Set<number> {
  const m = key.match(/^([A-Ga-g])([#b-]?)\s*(major|minor)/);
  if (!m) return new Set(MAJOR);
  const root = pcOf(m[1].toUpperCase(), m[2]);
  return new Set((m[3] === "minor" ? MINOR : MAJOR).map((x) => (x + root) % 12));
}

/** 음계에서 세 번째 음 (3도): dir 1 = 위, -1 = 아래 */
function third(p: number, dir: 1 | -1, scale: Set<number>): number {
  const near = [3, 4].find((k) => scale.has((((p + dir * k) % 12) + 12) % 12));
  return p + dir * (near ?? 4);
}

export type ChordTones = { root: number; bass: number; tones: number[] }; // tones = 근음에서 잰 반음
/** "Am7/G" → 근음·베이스·화음 음 */
export function chordTones(name: string): ChordTones | null {
  const m = name.trim().match(/^([A-G])([#b]?)([^/]*)(?:\/([A-G])([#b]?))?$/);
  if (!m) return null;
  const q = m[3];
  const root = pcOf(m[1], m[2]);
  const maj7 = /maj7|Maj7|M7/.test(q);
  const minor = /^(m(?!aj)|min|-)/.test(q);
  const dim = /dim|°|^o/.test(q) || /b5|-5/.test(q);
  let tones = /sus4|^sus$/.test(q) ? [0, 5, 7] : /sus2/.test(q) ? [0, 2, 7] : [0, minor || /dim|°|^o/.test(q) ? 3 : 4, dim ? 6 : /aug|\+/.test(q) ? 8 : 7];
  if (maj7) tones = [...tones, 11];
  else if (/dim7|°7/.test(q)) tones = [...tones, 9];
  else if (/7|9|11|13/.test(q) && !/add/.test(q)) tones = [...tones, 10];
  else if (/6/.test(q)) tones = [...tones, 9];
  return { root, bass: m[4] ? pcOf(m[4], m[5]) : root, tones };
}

const chordAt = (d: PartsJson, tick: number): ChordTones | null => {
  const c = d.chords.find(([t, l]) => t <= tick && tick < t + l);
  return c ? chordTones(c[2]) : null;
};

export type Transform = "third_up" | "third_down" | "octave" | "chord" | "quantize" | "legato" | "short" | "top" | "low" | "straight";
export const TRANSFORMS: { value: Transform; label: string; hint: string; chords?: boolean; group: "harmony" | "rhythm" }[] = [
  { value: "third_up", label: "3도 위", hint: "조에 맞는 3도 위 음을 겹칩니다", chords: true, group: "harmony" },
  { value: "third_down", label: "3도 아래", hint: "조에 맞는 3도 아래 음을 겹칩니다", chords: true, group: "harmony" },
  { value: "octave", label: "옥타브 겹치기", hint: "맨 윗음의 한 옥타브 아래를 겹칩니다", chords: true, group: "harmony" },
  { value: "chord", label: "코드로 채우기", hint: "박에 떨어지는 음 아래에 그 자리 코드의 음을 채웁니다", chords: true, group: "harmony" },
  { value: "top", label: "한 줄로", hint: "화음의 맨 윗음만 남깁니다", group: "harmony" },
  { value: "low", label: "겹음을 한 음으로", hint: "겹친 음마다 코드에 맞는 가장 낮은 음 하나만 남깁니다 (리듬은 그대로)", group: "harmony" },
  { value: "straight", label: "셋잇단 없애기", hint: "셋잇단음표만 16분 자리로 옮깁니다 (다른 음은 그대로)", group: "rhythm" },
  { value: "quantize", label: "박자 맞추기", hint: "고른 격자(4분·8분·16분)에 음의 시작과 길이를 맞춥니다", group: "rhythm" },
  { value: "legato", label: "이어서", hint: "음마다 다음 음까지 길게 잇습니다", group: "rhythm" },
  { value: "short", label: "짧게 끊기", hint: "음마다 길이를 절반으로 줄입니다", group: "rhythm" },
];

/**
 * 음을 새 자리로 옮긴다. 차례로 치던 음들이 한 자리로 모이면 겹음으로 포개지 않고 그 자리에 가장 가까운 음만 남긴다
 * (전에는 포개서, 16분 줄을 8분에 맞추면 없던 겹음이 생겼다 — 2026-12-29). 처음부터 함께 친 음은 그대로 함께.
 */
function place(ev: NoteEvent[], to: (e: NoteEvent) => [number, number]): NoteEvent[] {
  const by = new Map<number, { from: number; e: NoteEvent }>();
  for (const e of ev) {
    const [at, len] = to(e);
    const cur = by.get(at);
    if (cur && cur.from === e[0]) cur.e = [at, Math.max(cur.e[1], len), uniq([...cur.e[2], ...e[2]])];
    else if (!cur || Math.abs(e[0] - at) < Math.abs(cur.from - at)) by.set(at, { from: e[0], e: [at, len, e[2]] });
  }
  return [...by.values()].map((x) => x.e).sort((a, b) => a[0] - b[0]);
}

/** 셋잇단 자리인가: 16분·32분 격자에 없는 시작 */
export const offGrid = (d: PartsJson, starts: number[], t: number) => (t - starts[barAt(starts, t) - 1]) % (d.tpb / 8) !== 0;

export function transform(d: PartsJson, starts: number[], role: string, s: Selection, kind: Transform, grid: number): ScoreEdit {
  const { lo, hi } = spanOf(starts, s);
  const scale = scaleOf(d.key);
  const ev = inside(d, role, lo, hi);
  let out: NoteEvent[];
  if (kind === "quantize") {
    out = place(ev, ([t, l]) => [Math.min(hi - grid, snap(starts, t, grid)), Math.max(grid, Math.round(l / grid) * grid)]);
  } else if (kind === "straight") {
    const g = d.tpb / 4;
    const odd = (t: number) => offGrid(d, starts, t);
    // 셋잇단 묶음의 첫 음은 자리는 맞아도 길이가 어긋난다 → 끝도 16분 자리로
    out = place(ev, ([t, l]) => {
      const at = odd(t) ? Math.min(hi - g, snap(starts, t, g)) : t;
      const end = odd(t) || l % (d.tpb / 8) !== 0 ? Math.max(at + g, lo + Math.round((t + l - lo) / g) * g) : t + l;
      return [at, end - at];
    }).map(([t, l, ps], i, all) => [t, all[i + 1] ? Math.min(l, Math.max(d.tpb / 8, all[i + 1][0] - t)) : l, ps]);
  } else if (kind === "low") {
    out = ev.map(([t, l, ps]) => {
      const c = chordAt(d, t);
      const pcs = new Set(c?.tones.map((x) => (x + c.root) % 12));
      return [t, l, [Math.min(...(ps.some((p) => pcs.has(p % 12)) ? ps.filter((p) => pcs.has(p % 12)) : ps))]];
    });
  } else if (kind === "legato") out = ev.map(([t, , ps], i) => [t, (ev.find(([u], k) => k > i && u > t)?.[0] ?? hi) - t, ps]);
  else if (kind === "short") out = ev.map(([t, l, ps]) => [t, Math.max(d.tpb / 4, Math.round(l / 2 / (d.tpb / 4)) * (d.tpb / 4)), ps]);
  else
    out = ev.map(([t, l, ps]) => {
      const top = Math.max(...ps);
      let add: number[] = [];
      if (kind === "top") return [t, l, [top]];
      if (kind === "third_up") add = [third(top, 1, scale)];
      else if (kind === "third_down") add = [third(top, -1, scale)];
      else if (kind === "octave") add = [top - 12];
      else if ((t - starts[barAt(starts, t) - 1]) % d.tpb === 0) {
        const c = chordAt(d, t);
        const pcs = new Set(c?.tones.map((x) => (x + c.root) % 12));
        for (let p = top - 3; p > top - 12 && add.length < 2; p--) if (pcs.has(((p % 12) + 12) % 12)) add.push(p);
      }
      return [t, l, uniq([...ps, ...add.filter(inRange)])];
    });
  return write(d, starts, role, s, out);
}

/** 정한 음(악보 좌표)으로 다시 쓰기 (대화의 "새로 쓰기") */
export const writeNotes = write;

export type Harmony = "third_below" | "third_above" | "sixth_below" | "octave_below" | "octave_above" | "unison";
export const HARMONIES: { value: Harmony; label: string }[] = [
  { value: "third_below", label: "3도 아래 화음" },
  { value: "third_above", label: "3도 위 화음" },
  { value: "sixth_below", label: "6도 아래 화음" },
  { value: "octave_below", label: "한 옥타브 아래" },
  { value: "octave_above", label: "한 옥타브 위" },
  { value: "unison", label: "같은 음" },
];

/** 다른 파트의 선율을 따라가는 화음 선율. 박에 떨어지는 음이 코드와 안 맞으면 가까운 코드 음(4도·5도)으로 바꾼다 */
export function harmonize(d: PartsJson, starts: number[], from: string, to: string, s: Selection, kind: Harmony): ScoreEdit {
  const { lo, hi } = spanOf(starts, s);
  const scale = scaleOf(d.key);
  const mod = (p: number) => ((p % 12) + 12) % 12;
  const out = inside(d, from, lo, hi).map(([t, l, ps]): NoteEvent => {
    const top = Math.max(...ps);
    if (kind === "unison") return [t, l, [top]];
    if (kind === "octave_below" || kind === "octave_above") return [t, l, [top + (kind === "octave_above" ? 12 : -12)]];
    const dir = kind === "third_below" ? -1 : 1;
    let p = third(top, dir, scale);
    const c = (t - starts[barAt(starts, t) - 1]) % d.tpb === 0 ? chordAt(d, t) : null;
    if (c) {
      const tones = new Set(c.tones.map((x) => mod(x + c.root)));
      // 6도 아래 = 3도 위를 한 옥타브 내린 것이라 같은 방향으로 고른다
      if (tones.has(mod(top)) && !tones.has(mod(p))) p = [5, 3, 4, 6, 7].map((k) => top + dir * k).find((x) => tones.has(mod(x))) ?? p;
    }
    return [t, l, [kind === "sixth_below" ? p - 12 : p]];
  });
  return write(d, starts, to, s, out.filter(([, , [p]]) => inRange(p)));
}

// ---- 반주 모양: 악보의 코드대로 새로 쓴다 ----
export type Pattern = { value: string; label: string; hint: string };
const CHORDAL: Pattern[] = [
  { value: "block", label: "길게", hint: "코드가 바뀔 때마다 길게" },
  { value: "beats", label: "박마다", hint: "박마다 코드" },
  { value: "eighths", label: "8분으로", hint: "8분음표로 코드 되풀이" },
  { value: "arp", label: "펼쳐서", hint: "8분음표 아르페지오" },
  { value: "boom", label: "쿵짝", hint: "낮은 음 한 번, 코드 한 번 (3박이면 왈츠)" },
];
const BASS: Pattern[] = [
  { value: "root", label: "근음 길게", hint: "코드마다 근음 하나" },
  { value: "roots", label: "근음 박마다", hint: "박마다 근음" },
  { value: "fifth", label: "근음-5음", hint: "근음과 5음을 번갈아" },
  { value: "root8", label: "8분 근음", hint: "8분음표로 근음 되풀이" },
];
const DRUMS: Pattern[] = [
  { value: "eight", label: "8비트", hint: "하이햇 8분 + 킥·스네어" },
  { value: "ballad", label: "발라드", hint: "하이햇 4분 + 킥·스네어" },
  { value: "four", label: "박마다 킥", hint: "박마다 킥 + 엇박 하이햇" },
];
export function patternsFor(i: PartInfo): Pattern[] {
  if (isDrums(i.role)) return DRUMS;
  if (i.role.startsWith("bass")) return BASS;
  return i.single ? CHORDAL.filter((p) => p.value === "arp") : CHORDAL;
}

const median = (xs: number[]) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];
/** pc 이면서 near 에 가장 가까운 음 */
export const nearest = (pc: number, near: number) => {
  const up = near + ((((pc - near) % 12) + 12) % 12);
  return up - near > 6 ? up - 12 : up;
};

export function pattern(d: PartsJson, starts: number[], info: PartInfo, s: Selection, kind: string): ScoreEdit {
  const { role } = info;
  const q = d.tpb;
  const out: NoteEvent[] = [];
  const six = d.meter === "6/8";
  const all = (d.parts[role] ?? []).flatMap((e) => e[2]);
  const mid = all.length ? median(all) : role.startsWith("bass") ? 40 : 60;
  for (let b = s.bar; b <= s.barEnd; b++) {
    const lo = starts[b - 1];
    const hi = starts[b] ?? lo + d.measure;
    const beat = six ? (q * 3) / 2 : q; // 6/8 은 점4분이 한 박
    const beats = Math.max(1, Math.round((hi - lo) / beat));
    if (isDrums(role)) {
      const put = new Map<number, number[]>();
      const hit = (t: number, p: number) => t < hi && put.set(t, uniq([...(put.get(t) ?? []), p]));
      for (let k = 0; k < beats; k++) {
        const t = lo + k * beat;
        const strong = beats === 3 ? k === 0 : k % 2 === 0;
        if (kind === "four") {
          hit(t, 36);
          hit(t + q / 2, 42);
        } else {
          hit(t, strong ? 36 : 38);
          hit(t, 42);
          if (kind === "eight") for (let u = q / 2; u < beat; u += q / 2) hit(t + u, 42);
        }
      }
      out.push(...[...put].map(([t, ps]): NoteEvent => [t, q / 4, ps]));
      continue;
    }
    // 이 마디의 코드 구간
    const segs = d.chords
      .filter(([t, l]) => t < hi && t + l > lo)
      .flatMap(([t, l, name]) => {
        const c = chordTones(name);
        return c ? [{ a: Math.max(lo, t), z: Math.min(hi, t + l), c }] : [];
      });
    for (const { a, z, c } of segs) {
      if (role.startsWith("bass")) {
        const r = nearest(c.bass, Math.min(50, Math.max(33, mid)));
        const five = r + (c.tones[2] ?? 7) > 55 ? r + (c.tones[2] ?? 7) - 12 : r + (c.tones[2] ?? 7);
        if (kind === "root") out.push([a, z - a, [r]]);
        else {
          const step = kind === "root8" ? q / 2 : beat;
          for (let t = a, k = 0; t < z; t += step, k++) out.push([t, Math.min(step, z - t), [kind === "fifth" && k % 2 ? five : r]]);
        }
        continue;
      }
      const root = nearest(c.root, mid - 4);
      const chord = c.tones.slice(0, 4).map((x) => root + x).filter(inRange);
      const low = nearest(c.bass, root - 8);
      if (kind === "block") out.push([a, z - a, chord]);
      else if (kind === "beats" || kind === "eighths") {
        const step = kind === "beats" ? beat : q / 2;
        for (let t = a; t < z; t += step) out.push([t, Math.min(step, z - t), chord]);
      } else if (kind === "arp") {
        const up = [...chord.slice(0, 3), root + 12];
        const order = six || beats === 3 ? [0, 1, 2, 3, 2, 1] : [0, 1, 2, 3, 2, 1, 2, 1];
        for (let t = a; t < z; t += q / 2) out.push([t, Math.min(q / 2, z - t), [up[order[Math.round((t - lo) / (q / 2)) % order.length]] ?? root]]);
      } else
        for (let t = a; t < z; t += beat) {
          const k = Math.round((t - lo) / beat);
          const strong = t === a || (beats === 3 ? k === 0 : k % 2 === 0);
          out.push([t, Math.min(beat, z - t), strong ? [low] : chord]);
        }
    }
  }
  return write(d, starts, role, s, out);
}
