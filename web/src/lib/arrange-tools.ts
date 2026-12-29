/**
 * 대화로 편곡하기 (arrange_bars 도구): AI 가 말한 단계(반주 모양·화음 붙이기·마디 복사·새로 쓰기…)를
 * 작업실 편집과 같은 계산(edit-tools.ts)으로 풀어 서버 수정(write_bars·set_chord)으로 바꾼다.
 * 음은 화면이 계산하므로 AI 는 "무엇을 어디에"만 정한다. write 만 AI 가 음을 직접 쓴다.
 */
import type { ScoreEdit } from "./api";
import type { ArrangeStep } from "./chat";
import { chordTones, copyBars, harmonize, HARMONIES, pasteBars, pattern, offGrid, patternsFor, transform, TRANSFORMS, writeNotes } from "./edit-tools";
import { GROOVES, groove, groovesFor } from "./grooves";
import { noteName, ROLE_KO, type PartsJson } from "./score-text";
import { applyEdits, barStarts, isDrums, parsePitch, type NoteEvent, type PartInfo, type Selection } from "./studio";

const DRUM_KEYS: Record<string, number> = { kick: 36, snare: 38, rim: 37, hat: 42, open: 46, crash: 49, ride: 51, tom: 47, floor: 43 };
export const MAX_STEPS = 40;

/** 악기 음역 (실음 MIDI, engine/orchestrate.py 와 같게). 이름은 PartInfo.instrument */
const RANGE: Record<string, [number, number]> = { 피아노: [28, 96], 기타: [40, 83], 클래식기타: [40, 83], 우쿨렐레: [60, 81], 가야금: [40, 80], 바이올린: [55, 93], 비올라: [48, 81], 첼로: [36, 72], 콘트라베이스: [28, 55], 베이스기타: [28, 60], 플루트: [60, 93], 오보에: [58, 88], 클라리넷: [50, 86], 알토색소폰: [49, 80], 테너색소폰: [44, 75], 트럼펫: [54, 82], 호른: [41, 77], 트롬본: [40, 72], 바순: [34, 72] };
const rangeOf = (i: PartInfo): [number, number] | undefined => RANGE[i.instrument ?? ""];

/** 악기가 낼 수 있는 높이로: 구간 전체를 옥타브로 옮기고, 그래도 남는 음은 그 음만 옥타브로 */
function fitRange(e: ScoreEdit, info: PartInfo): ScoreEdit {
  const r = rangeOf(info);
  if (!r || !e.notes?.length) return e;
  const out = (k: number) => e.notes!.flatMap((n) => n[2]).filter((p) => p + k < r[0] || p + k > r[1]).length;
  const k = [0, -12, 12, -24, 24, -36, 36].reduce((a, b) => (out(b) < out(a) ? b : a), 0);
  const fold = (p: number) => {
    while (p > r[1]) p -= 12;
    while (p < r[0]) p += 12;
    return p;
  };
  return { ...e, notes: e.notes.map(([t, l, ps]): NoteEvent => [t, l, [...new Set(ps.map((p) => fold(p + k)))].sort((a, b) => a - b)]) };
}

/** 줄 악기에서 편히 잡는 가장 높은 음 (기타 1번 줄 12프렛 E5, 우쿨렐레 12프렛 A5) */
const COMFORT: Record<string, number> = { 기타: 76, 클래식기타: 76, 우쿨렐레: 81 };

/** 너무 높은 가락을 구절째 한 옥타브 내린다: 쉬거나 크게 뛰는 자리에서 구절을 나눠, 편한 높이를 넘는 구절만 */
function easyReach(d: PartsJson, starts: number[], info: PartInfo, s: Selection): ScoreEdit {
  const top = COMFORT[info.instrument ?? ""] ?? rangeOf(info)?.[1];
  if (!top) throw new StepError(`${info.label} 의 편한 음역을 모릅니다`);
  const low = rangeOf(info)?.[0] ?? 40;
  const lo = starts[s.bar - 1];
  const ev = (d.parts[info.role] ?? []).filter(([t]) => t >= lo && t < starts[s.barEnd]);
  const groups: NoteEvent[][] = [];
  ev.forEach((e, i) => {
    const p = ev[i - 1];
    if (!p || e[0] - p[0] - p[1] >= d.tpb / 2 || Math.abs(Math.max(...e[2]) - Math.max(...p[2])) >= 8) groups.push([]);
    groups[groups.length - 1].push(e);
  });
  const fold = (p: number) => {
    while (p > top && p - 12 >= low) p -= 12;
    return p;
  };
  const notes = groups.flatMap((g) => {
    const ps = g.flatMap((e) => e[2]);
    const k = Math.max(...ps) > top && Math.min(...ps) - 12 >= low ? -12 : 0;
    return g.map(([t, l, q]): NoteEvent => [t, l, q.map((p) => fold(p + k))]);
  });
  return writeNotes(d, starts, info.role, s, notes);
}

/**
 * 고친 뒤의 악보를 세어 AI 에게 알린다: 부탁한 것(겹음·셋잇단 없애기 등)이 정말 됐는지, 고치지 않은 마디에 남았는지.
 * 전에는 "적용했습니다"만 알려 AI 가 겹음이 298곳 남은 악보를 다 됐다고 답했다 (2026-12-29).
 */
export function checkup(d: PartsJson, infos: PartInfo[], edits: ScoreEdit[], old?: PartsJson | null): string {
  const starts = barStarts(d);
  const last = starts.length - 1;
  const lines = infos.filter((i) => !isDrums(i.role)).flatMap((i) => {
    const mine = edits.filter((e) => e.op === "write_bars" && e.part && (e.part === i.role || `${e.part} 1` === i.role));
    if (!mine.length) return [];
    const ev = d.parts[i.role] ?? [];
    if (!ev.length) return [`${i.role}(${i.label}): 음이 없음`];
    const barOf = (t: number) => starts.findIndex((x, k) => t >= x && (k === last || t < starts[k + 1])) + 1;
    const where = (hit: NoteEvent[]) => {
      const bars = [...new Set(hit.map((e) => barOf(e[0])))];
      return hit.length ? `${hit.length}곳(${bars.slice(0, 6).join("·")}${bars.length > 6 ? ` 등 ${bars.length}마디, 마지막 ${bars[bars.length - 1]}마디` : "마디"})` : "0곳";
    };
    const ps = ev.flatMap((e) => e[2]);
    const from = Math.min(...mine.map((e) => e.bar ?? 1));
    const to = Math.max(...mine.map((e) => e.bar_end ?? e.bar ?? 1));
    const high = COMFORT[i.instrument ?? ""];
    // 음이 사라졌는지: 치는 자리 수와 16분·32분 수를 고치기 전과 견준다
    const count = (es: NoteEvent[]) => `치는 자리 ${es.length}곳, 32분 이하 ${es.filter((e) => e[1] <= d.tpb / 8).length}개, 16분 ${es.filter((e) => e[1] > d.tpb / 8 && e[1] <= d.tpb / 4).length}개`;
    const was = old?.parts[i.role];
    return [
      `${i.role}(${i.label}) 고친 마디 ${from}~${to} / 전체 1~${last}. 지금 곡 전체에: 겹음 ${where(ev.filter((e) => e[2].length > 1))}, 셋잇단 ${where(ev.filter((e) => offGrid(d, starts, e[0])))}, `
      + `${was ? `고치기 전 ${count(was)} → 지금 ` : ""}${count(ev)}, 음역 ${noteName(Math.min(...ps))}~${noteName(Math.max(...ps))}${high ? `, 12프렛보다 높은 음 ${where(ev.filter((e) => Math.max(...e[2]) > high))}` : ""}`,
    ];
  });
  return lines.length ? `고친 뒤 센 것:\n${lines.join("\n")}\n사용자가 부탁한 것이 이 숫자에서 아직 남아 있으면 끝났다고 말하지 말고 남은 마디를 바로 이어서 고치세요. 음을 줄여 달라고 하지 않았는데 치는 자리나 16분·32분이 크게 줄었으면 undo 로 되돌리고 다른 방법으로 고치세요.` : "";
}

/** 단계 하나가 잘못됐을 때: AI 가 고쳐 다시 부를 수 있게 까닭을 말한다 */
class StepError extends Error {}

const roleName = (role: string) => {
  const [base, num] = role.split(" ");
  return `${ROLE_KO[base] ?? base}${num ? ` ${num}` : ""}`;
};
const span = (s: Selection) => (s.barEnd > s.bar ? `${s.bar}~${s.barEnd}마디` : `${s.bar}마디`);

function findPart(infos: PartInfo[], name: string): PartInfo {
  const want = name.trim().replace(/ 1$/, "");
  const hit = infos.find((i) => i.role === want);
  if (!hit) throw new StepError(`"${name}" 파트가 없습니다. 있는 파트: ${infos.map((i) => i.role).join(", ")}`);
  return hit;
}

/** 선율 파트가 따로 없는 악보(피아노·기타 독주)의 반주 파트에는 선율도 들어 있다. 반주로 덮으면 선율이 지워진다 */
function keepMelody(infos: PartInfo[], targets: PartInfo[]) {
  if (infos.some((i) => i.role === "melody")) return;
  const hit = targets.find((i) => /^(accomp|piano)/.test(i.role));
  if (hit) throw new StepError(`이 악보는 선율과 반주가 ${hit.role} 한 파트에 함께 있어 반주를 새로 쓰면 선율이 지워집니다. 사용자에게 물어본 뒤 rearrange 로 선율(melody)과 반주(accomp)가 나뉜 편성(예: 같은 악기로 custom melody + accomp)을 만들고 그 곡에 적용하세요`);
}

/** "1 C4 1, 2 E4+G4 0.5" (박 음 길이) → 음 목록. at = 마디 시작 틱(고른 구간 처음부터) */
export function parseLine(line: string, at: number, ticks: number, tpb: number, info: PartInfo, bar: number): NoteEvent[] {
  return line
    .split(",")
    .map((x) => x.trim())
    .filter(Boolean)
    .map((x): NoteEvent => {
      const [beat, names, len, ...rest] = x.split(/\s+/);
      const t = Math.round((Number(beat) - 1) * tpb);
      const l = Math.round(Number(len) * tpb);
      if (rest.length || !names || !Number.isFinite(t) || !Number.isFinite(l)) throw new StepError(`${bar}마디 "${x}" 를 읽지 못했습니다. "박 음 길이" 로 쓰세요 (예: 2.5 E4+G4 0.5)`);
      if (t < 0 || t >= ticks) throw new StepError(`${bar}마디 "${x}": 이 마디는 ${ticks / tpb}박까지입니다`);
      if (l < tpb / 8) throw new StepError(`${bar}마디 "${x}": 길이는 0.125박 이상이어야 합니다`);
      if (t + l > ticks + 1) throw new StepError(`${bar}마디 "${x}": 음이 마디 끝(${ticks / tpb}박)을 넘습니다`);
      const ps = names.split("+").map((n) => {
        if (isDrums(info.role)) {
          const d = DRUM_KEYS[n.toLowerCase()];
          if (!d) throw new StepError(`${bar}마디 "${n}": 드럼은 ${Object.keys(DRUM_KEYS).join("·")} 로 쓰세요`);
          return d;
        }
        const p = /\d/.test(n) ? parsePitch(n) : null;
        if (p === null || p < 21 || p > 108) throw new StepError(`${bar}마디 "${n}": 음은 옥타브까지 쓰세요 (예: F#4)`);
        return p;
      });
      const r = rangeOf(info);
      const bad = r && ps.find((p) => p < r[0] || p > r[1]);
      if (r && bad) throw new StepError(`${bar}마디 "${x}": ${info.label} 의 음역(${noteName(r[0])}~${noteName(r[1])})을 벗어납니다`);
      if (info.single && ps.length > 1) throw new StepError(`${bar}마디 "${x}": ${info.label} 은(는) 한 번에 한 음만 낼 수 있습니다`);
      return [at + t, l, ps];
    });
}

/** AI 가 뺀 값·다른 꼴로 준 값을 채운다 */
function fillStep(s: Partial<ArrangeStep>): ArrangeStep {
  const text = (v: unknown) => (typeof v === "string" ? v.trim() : "");
  const num = (v: unknown) => (Number.isFinite(Number(v)) ? Number(v) : 0);
  const lines: unknown = s.lines;
  return {
    action: text(s.action) as ArrangeStep["action"], part: text(s.part), from_part: text(s.from_part), kind: text(s.kind),
    bar: num(s.bar), bar_end: num(s.bar_end), to_bar: num(s.to_bar), beat: num(s.beat), grid: num(s.grid),
    lines: Array.isArray(lines) ? lines.map((x) => text(x)) : typeof lines === "string" ? lines.split("\n") : [],
  };
}

export type Plan = { edits: ScoreEdit[]; done: string[] } | { error: string };

/** 단계를 차례로 푼다. 뒤 단계는 앞 단계가 끝난 악보를 본다. 하나라도 틀리면 아무것도 고치지 않는다. */
export function planSteps(base: PartsJson, infos: PartInfo[], raw: Partial<ArrangeStep>[]): Plan {
  const steps = (Array.isArray(raw) ? raw : []).map(fillStep);
  if (!steps.length) return { error: "steps 가 비어 있습니다" };
  if (steps.length > MAX_STEPS) return { error: `한 번에 ${MAX_STEPS}단계까지입니다` };
  const starts = barStarts(base);
  const last = starts.length - 1;
  let d = base;
  const edits: ScoreEdit[] = [];
  const done: string[] = [];
  for (const [k, st] of steps.entries()) {
    try {
      if (!Number.isInteger(st.bar) || st.bar < 1 || st.bar > last) throw new StepError(`이 악보는 1~${last}마디입니다 (받은 마디: ${st.bar})`);
      const s: Selection = { bar: st.bar, barEnd: Math.min(last, Math.max(st.bar, st.bar_end || st.bar)) };
      const { list, say } = runStep(d, starts, infos, st, s);
      edits.push(...list);
      d = applyEdits(d, list);
      done.push(say);
    } catch (e) {
      if (!(e instanceof StepError)) throw e;
      return { error: `${k + 1}번째 단계(${st.action}): ${e.message}` };
    }
  }
  return { edits, done };
}

function runStep(d: PartsJson, starts: number[], infos: PartInfo[], st: ArrangeStep, s: Selection): { list: ScoreEdit[]; say: string } {
  const last = starts.length - 1;
  if (st.action === "chord") {
    const name = st.kind.trim();
    if (!chordTones(name)) throw new StepError(`코드 이름을 읽지 못했습니다: ${name}`);
    const beat = Math.max(1, Math.floor(st.beat || 1));
    if ((beat - 1) * d.tpb >= starts[s.bar] - starts[s.bar - 1]) throw new StepError(`${s.bar}마디에는 ${beat}박이 없습니다`);
    const list: ScoreEdit[] = [];
    for (let b = s.bar; b <= s.barEnd; b++) list.push({ op: "set_chord", bar: b, beat, chord: name });
    return { list, say: `${span(s)}${beat > 1 ? ` ${beat}박` : ""} 코드 ${name}` };
  }
  if (st.action === "copy") {
    const to = st.to_bar;
    if (!Number.isInteger(to) || to < 1 || to > last) throw new StepError(`붙일 마디(to_bar)는 1~${last} 이어야 합니다. 곡 뒤에 마디를 새로 만들 수는 없습니다`);
    const all = st.part === "all";
    if (all && st.from_part) throw new StepError("part 가 all 이면 from_part 는 비워 두세요");
    const target = all ? null : findPart(infos, st.part);
    const from = all ? infos.map((i) => i.role) : [findPart(infos, st.from_part || st.part).role];
    if (target && isDrums(target.role) !== isDrums(from[0])) throw new StepError("드럼과 다른 파트끼리는 복사할 수 없습니다");
    const p = pasteBars(d, starts, copyBars(d, starts, from, s), to, target?.role ?? from[0]);
    let list = p.edits;
    if (target && target.role !== from[0]) list = list.map((e) => fitRange(e, target));
    // 화음을 낼 수 없는 파트(노래·관악기)에 붙이면 맨 윗음만
    if (target?.single) list = list.map((e) => ({ ...e, notes: e.notes?.map(([t, l, ps]): NoteEvent => [t, l, [Math.max(...ps)]]) }));
    return { list, say: `${span(s)} ${all ? "모든 파트" : roleName(from[0])} → ${span(p.selection)}${target && target.role !== from[0] ? ` ${roleName(target.role)}` : ""} 복사` };
  }
  if (st.action === "groove") {
    const g = GROOVES.find((x) => x.value === st.kind);
    const can = groovesFor(d);
    if (!g || !can.includes(g)) throw new StepError(`${g ? `${g.label} 은(는) 이 곡의 박자에 맞지 않습니다. ` : ""}쓸 수 있는 groove: ${can.map((x) => x.value).join(", ")}`);
    const all = !st.part || st.part === "all";
    // 선율(melody)과 둘째 선율(harmony)은 건드리지 않는다
    const targets = all ? infos.filter((i) => /^(accomp|piano|bass|drums)/.test(i.role)) : [findPart(infos, st.part)];
    if (!targets.length) throw new StepError(`반주 파트가 없습니다. 있는 파트: ${infos.map((i) => i.role).join(", ")}. rearrange 로 반주가 있는 편성을 먼저 만드세요`);
    keepMelody(infos, targets);
    const made = targets.flatMap((i) => {
      const e = groove(d, starts, i, s, g, infos);
      return e?.notes?.length ? [{ e: fitRange(e, i), i }] : [];
    });
    if (!made.length) throw new StepError(`${span(s)}에 ${g.label} 을(를) 쓸 수 없습니다 (코드가 없거나 그 파트의 모양이 없음)`);
    return { list: made.map((x) => x.e), say: `${span(s)} ${made.map((x) => roleName(x.i.role)).join("·")} ${g.label}` };
  }
  const info = findPart(infos, st.part);
  const name = roleName(info.role);
  if (st.action === "pattern") {
    keepMelody(infos, [info]);
    const has = patternsFor(info);
    const p = has.find((x) => x.value === st.kind);
    if (!p) throw new StepError(`${info.role} 에 쓸 수 있는 모양(kind): ${has.map((x) => x.value).join(", ")}`);
    const e = fitRange(pattern(d, starts, info, s, p.value), info);
    if (!e.notes?.length) throw new StepError(`${span(s)}에 코드가 없어 반주를 쓸 수 없습니다. chord 단계로 코드를 먼저 넣으세요`);
    return { list: [e], say: `${span(s)} ${name} ${p.label}` };
  }
  if (st.action === "harmony") {
    if (isDrums(info.role)) throw new StepError("드럼에는 화음을 쓸 수 없습니다");
    const h = HARMONIES.find((x) => x.value === st.kind);
    if (!h) throw new StepError(`harmony 의 kind: ${HARMONIES.map((x) => x.value).join(", ")}`);
    const from = findPart(infos, st.from_part || "melody");
    if (from.role === info.role) throw new StepError("from_part 와 part 가 같습니다. 같은 파트에 겹치려면 transform 을 쓰세요");
    if (isDrums(from.role)) throw new StepError("드럼을 따라 화음을 쓸 수 없습니다");
    const e = fitRange(harmonize(d, starts, from.role, info.role, s, h.value), info);
    if (!e.notes?.length) throw new StepError(`${span(s)} ${roleName(from.role)}에 음이 없습니다`);
    return { list: [e], say: `${span(s)} ${name} = ${roleName(from.role)} ${h.label}` };
  }
  if (st.action === "transform") {
    if (isDrums(info.role)) throw new StepError("드럼에는 쓸 수 없습니다");
    if (st.kind === "easy_reach") {
      const e = easyReach(d, starts, info, s);
      return { list: [e], say: `${span(s)} ${name} 치기 편한 높이로` };
    }
    const t = TRANSFORMS.find((x) => x.value === st.kind);
    if (!t) throw new StepError(`transform 의 kind: ${TRANSFORMS.map((x) => x.value).join(", ")}, easy_reach`);
    if (t.chords && info.single) throw new StepError(`${info.label} 은(는) 한 번에 한 음만 냅니다. 다른 파트에 harmony 로 붙이세요`);
    const e = transform(d, starts, info.role, s, t.value, Math.round((st.grid || 0.5) * d.tpb));
    return { list: [e], say: `${span(s)} ${name} ${t.label}` };
  }
  if (st.action === "write") {
    const n = s.barEnd - s.bar + 1;
    if (st.lines.length !== n) throw new StepError(`${span(s)}는 ${n}마디인데 lines 가 ${st.lines.length}줄입니다. 한 줄에 한 마디씩 쓰세요 (쉬는 마디는 빈 문자열)`);
    const lo = starts[s.bar - 1];
    const notes = st.lines.flatMap((line, i) => {
      const a = starts[s.bar - 1 + i];
      return parseLine(line, a - lo, starts[s.bar + i] - a, d.tpb, info, s.bar + i);
    });
    return { list: [writeNotes(d, starts, info.role, s, notes.map(([t, l, ps]): NoteEvent => [t + lo, l, ps]))], say: `${span(s)} ${name} 새로 씀` };
  }
  throw new StepError("모르는 action 입니다");
}
