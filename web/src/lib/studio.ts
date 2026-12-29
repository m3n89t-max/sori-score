/**
 * 악보 작업실(3-14)의 계산: 악보 틱 ↔ 원음 시각, 마디 자리, 수정 미리 적용(서버 engine/edits.py 와 같은 규칙).
 */
import { MARKS, TECHS } from "./api";
import { TUNINGS, type Tuning } from "./tab";
import type { ScoreEdit } from "./api";
import { noteName, ROLE_KO, type PartsJson } from "./score-text";
import { ORCH_INSTRUMENTS, type PartSpec } from "./site";

/** [악보 틱, 원음에서의 초] 박마다 (서버 /jobs/{id}/timeline) */
export type Beats = [number, number][];
export type Timeline = { beats: Beats; sound: boolean };
export type NoteEvent = [number, number, number[]];
export type Selection = { bar: number; barEnd: number };
export type NoteRef = { role: string; bar: number; index: number; note: number };

export const isDrums = (role: string) => role.startsWith("drums");
/** "accomp 2" → { part: "accomp", label: "반주 2" } */
export const partOf = (role: string) => role.split(" ")[0];
/** 수정이 이 역할에 걸리나 (engine/edits.py hits): "accomp" = 반주 모두, "accomp 2" = 둘째만, "accomp 1" = 첫째만 */
const hits = (role: string, part: string) => role === part || role.startsWith(`${part} `) || part === `${role} 1`;
/** 이 파트 하나만 가리키는 이름 (같은 역할이 둘이면 첫째는 "accomp 1") */
export const partKey = (role: string, roles: string[]) =>
  !role.includes(" ") && roles.some((r) => r.startsWith(`${role} `)) ? `${role} 1` : role;

// ---- 마디 ----
/** 1마디부터 마지막 마디까지의 시작 틱 + 끝 틱 하나 */
export function barStarts(d: PartsJson): number[] {
  const last = Math.max(1, ...Object.values(d.parts).flat().map(([t, l]) => t + l));
  const out = d.bars?.length ? d.bars.filter((t) => t < last) : [];
  if (!out.length) for (let t = 0; t < last; t += d.measure) out.push(t);
  const end = d.bars?.[out.length] ?? out[out.length - 1] + d.measure;
  return [...out, end];
}

/** 틱이 있는 마디 번호(1부터) */
export function barAt(starts: number[], tick: number): number {
  let lo = 0;
  let hi = starts.length - 2;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (starts[mid] <= tick) lo = mid;
    else hi = mid - 1;
  }
  return lo + 1;
}

// ---- 악보 틱 ↔ 초 ----
export type TimeMap = { toSec: (tick: number) => number; toTick: (sec: number) => number; synced: boolean };

/** 박 시각표로 만든 변환. 시각표가 없으면(악보 파일에서 옮긴 곡) 악보의 빠르기로. */
export function timeMap(beats: Beats, d: PartsJson): TimeMap {
  if (beats.length < 2) {
    const k = 60 / (d.tempo || 100) / d.tpb;
    return { toSec: (t) => t * k, toTick: (s) => s / k, synced: false };
  }
  const xs = beats.map((b) => b[0]);
  const ys = beats.map((b) => b[1]);
  return { toSec: (t) => interp(xs, ys, t), toTick: (s) => interp(ys, xs, s), synced: true };
}

function interp(xs: number[], ys: number[], x: number): number {
  let lo = 0;
  let hi = xs.length - 1;
  while (hi - lo > 1) {
    const mid = (lo + hi) >> 1;
    if (xs[mid] <= x) lo = mid;
    else hi = mid;
  }
  // 시각표 밖은 끝에서 몇 박의 평균 빠르기로 잇는다
  if (x < xs[0]) hi = Math.min(xs.length - 1, 4);
  if (x > xs[xs.length - 1]) lo = Math.max(0, xs.length - 5);
  const dx = xs[hi] - xs[lo] || 1;
  return ys[x > xs[xs.length - 1] ? hi : lo] + ((x - xs[x > xs[xs.length - 1] ? hi : lo]) * (ys[hi] - ys[lo])) / dx;
}

// ---- 음 이름 ----
const FLAT = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"];
const KO = ["도", "도♯", "레", "미♭", "미", "파", "파♯", "솔", "라♭", "라", "시♭", "시"];
const LETTER: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11, 도: 0, 레: 2, 미: 4, 파: 5, 솔: 7, 라: 9, 시: 11 };
export const koName = (p: number) => `${KO[((p % 12) + 12) % 12]}${Math.floor(p / 12) - 1}`;
export { noteName };

/** "A4", "라", "Bb3" → MIDI. 옥타브가 없으면 near 에 가까운 쪽 (edits.py parse_pitch) */
export function parsePitch(text: string, near = 60): number | null {
  const m = text.match(/^\s*([A-Ga-g]|도|레|미|파|솔|라|시)\s*([#♯]|[b♭]|샵|플랫)?\s*(-?\d)?\s*$/);
  if (!m) return null;
  const acc = m[2] ? (["#", "♯", "샵"].includes(m[2]) ? 1 : -1) : 0;
  const pc = (LETTER[m[1].toUpperCase()] ?? LETTER[m[1]]) + acc;
  if (m[3] !== undefined) return (Number(m[3]) + 1) * 12 + ((pc + 12) % 12);
  let best = near;
  for (let p = near - 11; p < near + 12; p++) {
    if (((p - pc) % 12 + 12) % 12) continue;
    if (((best - pc) % 12 + 12) % 12 || Math.abs(p - near) < Math.abs(best - near) || (Math.abs(p - near) === Math.abs(best - near) && p > best)) best = p;
  }
  return best;
}

const transposeName = (name: string, n: number, flats: boolean) =>
  name.replace(/(^|\/)([A-G])([#b]?)/g, (_, pre: string, l: string, a: string) => {
    const pc = (LETTER[l] + (a === "#" ? 1 : a === "b" ? -1 : 0) + n + 24) % 12;
    return pre + (flats ? FLAT[pc] : noteName(pc).replace(/-?\d+$/, ""));
  });

const FLAT_MAJOR = new Set([1, 3, 5, 8, 10]); // Db Eb F Ab Bb
const FLAT_MINOR = new Set([0, 2, 3, 5, 7, 10]); // Cm Dm Ebm Fm Gm Bbm
/** "D major" → { pc, minor } */
function parseKey(key: string) {
  const m = key.match(/^([A-Ga-g])([#b-]?)\s*(major|minor)/);
  if (!m) return null;
  return { pc: (LETTER[m[1].toUpperCase()] + (m[2] === "#" ? 1 : m[2] ? -1 : 0) + 12) % 12, minor: m[3] === "minor" };
}
/** 조 이름을 우리말로 (반음 n 만큼 옮긴 것). "D major", 2 → "마장조 (E)" */
export function keyLabel(key: string, n = 0): string {
  const k = parseKey(key);
  if (!k) return key;
  const pc = (k.pc + n + 24) % 12;
  const flats = (k.minor ? FLAT_MINOR : FLAT_MAJOR).has(pc);
  const eng = flats ? FLAT[pc] : noteName(pc).replace(/-?\d+$/, "");
  const ko = { C: "다", D: "라", E: "마", F: "바", G: "사", A: "가", B: "나" }[eng[0]] ?? "";
  const acc = eng[1] === "#" ? "올림" : eng[1] === "b" ? "내림" : "";
  return `${acc}${ko}${k.minor ? "단조" : "장조"} (${eng}${k.minor ? "m" : ""})`;
}

// ---- 수정 미리 적용 (engine/edits.py apply_parts 와 같은 규칙) ----
/** 화음에서 고칠 음 */
function pick(ps: number[], note?: number): number {
  if (note === undefined) return Math.max(...ps);
  if (ps.includes(note)) return note;
  const same = ps.filter((p) => (p - note) % 12 === 0);
  return (same.length ? same : ps).reduce((a, b) => (Math.abs(b - note) < Math.abs(a - note) ? b : a));
}

export function eventsInBar(ev: NoteEvent[], starts: number[], bar: number): { i: number; e: NoteEvent }[] {
  const lo = starts[bar - 1] ?? Infinity;
  const hi = starts[bar] ?? Infinity;
  return ev.flatMap((e, i) => (e[0] >= lo && e[0] < hi ? [{ i, e }] : []));
}

function simplify(ev: NoteEvent[], lo: number, hi: number, tpb: number): NoteEvent[] {
  const by = new Map<number, NoteEvent>();
  for (const [t, l, ps] of ev) {
    if (t < lo || t >= hi) continue;
    const q = Math.min(Math.max(lo, Math.floor((t + tpb / 2) / tpb) * tpb), hi - tpb);
    const cur = by.get(q);
    if (!cur || l > cur[1]) by.set(q, [q, l, ps]);
  }
  const ticks = [...by.keys()].sort((a, b) => a - b);
  const out: NoteEvent[] = [];
  ticks.forEach((t, i) => {
    const [, l, ps] = by.get(t)!;
    const end = Math.min(ticks[i + 1] ?? hi, Math.max(t + tpb, Math.floor((t + l + tpb / 2) / tpb) * tpb));
    const prev = out[out.length - 1];
    if (prev && prev[0] + prev[1] === t && String(prev[2]) === String(ps)) prev[1] = end - prev[0];
    else out.push([t, end - t, ps]);
  });
  return [...ev.filter(([t]) => t < lo || t >= hi), ...out].sort((a, b) => a[0] - b[0]);
}

/** 앞 음이 울리는 동안 다음 음이 시작하는 파트인가 (edits.py overlapping) */
const overlapping = (ev: NoteEvent[]) => ev.some((e, i) => i > 0 && ev[i - 1][0] + ev[i - 1][1] > e[0]);

/** 그 마디들을 notes 로 다시 쓴다 (edits.py _write) */
function writeBars(ev: NoteEvent[], lo: number, hi: number, notes: NoteEvent[], poly: boolean, tpb: number): NoteEvent[] {
  const fresh = notes.filter(([t]) => lo + t < hi).map(([t, l, ps]): NoteEvent => [lo + t, l, [...ps]]);
  const out = [...ev.filter(([t]) => t < lo || t >= hi), ...fresh].sort((a, b) => a[0] - b[0]);
  if (poly) return out;
  const flat: NoteEvent[] = [];
  for (const [t, l, ps] of out) {
    const prev = flat[flat.length - 1];
    if (prev && t - prev[0] < tpb / 8) {
      prev[1] = Math.max(prev[1], l);
      prev[2] = [...new Set([...prev[2], ...ps])].sort((a, b) => a - b);
      continue;
    }
    if (prev && prev[0] + prev[1] > t) prev[1] = t - prev[0];
    flat.push([t, l, ps]);
  }
  return flat;
}

/** 아직 서버에 보내지 않은 수정을 화면·소리에 먼저 반영한 사본 */
export function applyEdits(d: PartsJson, edits: ScoreEdit[]): PartsJson {
  if (!edits.length) return d;
  const starts = barStarts(d);
  const parts: Record<string, NoteEvent[]> = {};
  for (const [r, ev] of Object.entries(d.parts)) parts[r] = ev.map((e) => [e[0], e[1], [...e[2]]]);
  let chords = d.chords;
  const start = (bar: number) => starts[bar - 1] ?? starts[starts.length - 1] + (bar - starts.length) * d.measure;
  for (const e of edits) {
    if (e.op === "set_chord" && e.bar && e.chord) {
      const lo = start(e.bar) + ((e.beat ?? 1) - 1) * d.tpb;
      const hi = start(e.bar + 1);
      const next: PartsJson["chords"] = [];
      for (const [t, l, name] of chords) {
        if (t + l <= lo || t >= hi) next.push([t, l, name]);
        else {
          if (t < lo) next.push([t, lo - t, name]);
          if (t + l > hi) next.push([hi, t + l - hi, name]);
        }
      }
      chords = [...next, [lo, hi - lo, e.chord] as [number, number, string]].sort((a, b) => a[0] - b[0]);
      continue;
    }
    if (!e.part) continue;
    const lo = e.bar ? start(e.bar) : 0;
    const hi = e.bar ? start((e.bar_end ?? e.bar) + 1) : Infinity;
    for (const role of Object.keys(parts)) {
      if (!hits(role, e.part)) continue;
      const ev = parts[role];
      const inside = (t: number) => t >= lo && t < hi;
      const poly = role.startsWith("piano") || overlapping(ev);
      if (e.op === "remove_part") parts[role] = [];
      else if (e.op === "clear") parts[role] = ev.filter((x) => !inside(x[0]));
      else if (e.op === "transpose") parts[role] = ev.map((x) => (inside(x[0]) ? [x[0], x[1], x[2].map((p) => p + (e.semitones ?? 0))] : x));
      else if (e.op === "simplify") parts[role] = simplify(ev, lo, hi, d.tpb);
      else if (e.op === "write_bars") parts[role] = writeBars(ev, lo, hi, e.notes ?? [], poly, d.tpb);
      else if (e.op === "add_note") {
        const t = lo + Math.round(((e.beat ?? 1) - 1) * d.tpb);
        const p = parsePitch(e.pitch ?? "");
        if (p === null || t >= start(e.bar! + 1)) continue;
        const same = ev.findIndex((x) => x[0] === t);
        if (same >= 0) {
          parts[role] = ev.map((x, i) => (i === same ? [x[0], x[1], [...new Set([...x[2], p])].sort((a, b) => a - b)] : x));
          continue;
        }
        let len = (e.length ?? 1) * d.tpb;
        let rest = ev;
        if (!poly) {
          rest = ev.map((x) => (x[0] < t && t < x[0] + x[1] ? [x[0], t - x[0], x[2]] : x));
          const nxt = ev.find((x) => x[0] > t);
          if (nxt) len = Math.min(len, nxt[0] - t);
        }
        parts[role] = [...rest, [t, len, [p]] as NoteEvent].sort((a, b) => a[0] - b[0]);
      } else if (e.op === "set_pitch" || e.op === "delete_note" || e.op === "set_length") {
        const hit = eventsInBar(ev, starts, e.bar!)[(e.index ?? 1) - 1];
        if (!hit) continue;
        const [t, l, ps] = hit.e;
        let next: NoteEvent | null;
        if (e.op === "set_length") {
          let len = (e.length ?? 1) * d.tpb;
          const nxt = ev.find((x) => x[0] > t);
          if (nxt && !poly) len = Math.min(len, nxt[0] - t);
          next = [t, Math.max(len, d.tpb / 4), ps];
        } else {
          const old = pick(ps, e.note);
          if (e.op === "delete_note") {
            const left = e.note !== undefined ? ps.filter((p) => p !== old) : [];
            next = left.length ? [t, l, left] : null;
          } else {
            const to = e.pitch ? parsePitch(e.pitch, old) : old + (e.semitones ?? 0);
            if (to === null) continue;
            next = [t, l, [...new Set([...ps.filter((p) => p !== old), to])].sort((a, b) => a - b)];
          }
        }
        parts[role] = ev.flatMap((x, i) => (i === hit.i ? (next ? [next] : []) : [x]));
      }
    }
  }
  return { ...d, parts, chords };
}

// ---- 파트 이름·소리 ----
const GM: Record<string, number> = {
  piano: 0, guitar: 25, classical: 24, ukulele: 24, gayageum: 107, violin: 40, viola: 41, cello: 42, contrabass: 43,
  bass_guitar: 33, flute: 73, oboe: 68, clarinet: 71, alto_sax: 65, tenor_sax: 66, trumpet: 56, horn: 60, trombone: 57, bassoon: 70,
};
/** 줄을 손가락으로 짚는 악기(기타·우쿨렐레·베이스기타, GM 24~39)인지 — 해머링·벤딩 같은 주법 버튼을 보일 때 */
export const isPlucked = (i?: { program: number } | null) => !!i && i.program >= 24 && i.program < 40;

export type PartInfo = { role: string; label: string; program: number; color: string; single: boolean; instrument?: string }; // single = 한 번에 한 음 (노래·관악기), instrument = 악기 이름 (총보면 없음)
/** 역할별 색: 멜로디만 포인트 색, 나머지는 서로 구분되는 차분한 색 */
const COLORS: Record<string, string> = { melody: "#b8632b", harmony: "#7a4fa3", accomp: "#2f6f9f", piano: "#2f6f9f", bass: "#2e7d5b", drums: "#8a8a8a" };

export function partInfos(d: PartsJson, arrangement: string, instrument: string, specs?: PartSpec[] | null): PartInfo[] {
  const seen: Record<string, number> = {};
  const byKey = new Map<string, PartSpec>();
  for (const s of specs ?? []) {
    seen[s.role] = (seen[s.role] ?? 0) + 1;
    byKey.set(seen[s.role] === 1 ? s.role : `${s.role} ${seen[s.role]}`, s);
  }
  return Object.keys(d.parts).map((role) => {
    const base = partOf(role);
    const num = role.includes(" ") ? ` ${role.split(" ")[1]}` : "";
    const spec = byKey.get(role);
    const inst = arrangement === "custom" ? spec?.instrument : undefined;
    const group = ["duet", "trio", "quartet"].includes(arrangement);
    const program = inst
      ? GM[inst]
      : group
        ? GM[instrument] ?? 25
        : { melody: 0, accomp: 25, piano: 0, bass: 33, harmony: 0, drums: 0 }[base] ?? 0;
    return {
      role,
      label: `${ROLE_KO[base] ?? base}${num}${inst ? ` · ${ORCH_INSTRUMENTS[inst]}` : ""}`,
      program,
      color: COLORS[base] ?? COLORS.accomp,
      instrument: inst ? ORCH_INSTRUMENTS[inst] : group ? (instrument === "classical" ? "클래식기타" : "기타") : undefined,
      single: (program >= 56 && program <= 79) || (arrangement === "score" && base === "melody"),
    };
  });
}

/** 길이(박) → 사람 말 */
export const LENGTHS: { value: number; label: string }[] = [
  { value: 0.25, label: "16분" }, { value: 0.5, label: "8분" }, { value: 0.75, label: "점8분" }, { value: 1, label: "4분" },
  { value: 1.5, label: "점4분" }, { value: 2, label: "2분" }, { value: 3, label: "점2분" }, { value: 4, label: "온음표" },
];
export function lengthLabel(beats: number): string {
  return LENGTHS.find((l) => Math.abs(l.value - beats) < 0.01)?.label ?? `${Math.round(beats * 100) / 100}박`;
}

/** 수정 한 건을 짧은 말로 (적용 전 목록) */
export function describeEdit(e: ScoreEdit): string {
  const [base, num] = (e.part ?? "").split(" ");
  const role = base ? `${ROLE_KO[base] ?? base}${num ? ` ${num}` : ""}` : "";
  const bars = e.bar ? (e.bar_end && e.bar_end !== e.bar ? `${e.bar}~${e.bar_end}마디 ` : `${e.bar}마디 `) : "";
  switch (e.op) {
    case "set_pitch": return `${bars}${role} ${e.note !== undefined ? noteName(e.note) : `${e.index}번째 음`} → ${e.pitch || `${e.semitones}반음`}`;
    case "delete_note": return `${bars}${role} ${e.note !== undefined ? noteName(e.note) : `${e.index}번째 음`} 지움`;
    case "add_note": return `${bars}${role} ${e.beat}박에 ${e.pitch} 더함`;
    case "set_length": return `${bars}${role} ${e.index}번째 음 ${lengthLabel(e.length ?? 1)}`;
    case "transpose": return `${bars}${role} ${e.semitones === 12 ? "한 옥타브 위로" : e.semitones === -12 ? "한 옥타브 아래로" : `${e.semitones}반음`}`;
    case "clear": return `${bars}${role} 비움`;
    case "write_bars": return `${bars}${role} 직접 편집`;
    case "simplify": return `${bars}${role} 단순하게`;
    case "heard": return `${bars}원음을 다시 듣고 고침`;
    case "set_mark": return `${bars}${role} ${e.index ? `${e.index}번째 음` : "모든 음"} ${e.mark === "clear" ? "표시 지움" : e.mark?.startsWith("finger") ? `손가락 ${e.mark.slice(-1)}` : [...MARKS, ...TECHS].find((m) => m.value === e.mark)?.name ?? e.mark}`;
    case "set_tuning": return `기타 조율 → ${TUNINGS[(e.tuning ?? "standard") as Tuning]?.label ?? e.tuning}`;
    case "set_chord": return `${bars}${e.beat && e.beat > 1 ? `${e.beat}박 ` : ""}코드 → ${e.chord}`;
    default: return e.op;
  }
}

export const shiftChord = (name: string, n: number, key: string): string => {
  const k = parseKey(key);
  const flats = k ? (k.minor ? FLAT_MINOR : FLAT_MAJOR).has((k.pc + n + 24) % 12) : false;
  return transposeName(name, n, flats);
};
