/**
 * 리듬 주법 모음 (3-21): 스트로크·아르페지오 여러 가지와 보사노바·탱고·스윙 같은 장르 리듬.
 * 한 이름이 반주·베이스·드럼에 함께 걸린다. 화면이 음을 계산해 write_bars 로 보낸다.
 *
 * 모양 적는 법: "박 무엇" 을 쉼표로 (박은 0부터, 4분음표 = 1. "1+2/3" = 셋잇단 셋째). 뒤의 ! 는 짧게 끊기.
 *   S 코드 전체(기타는 모든 줄) · C 위쪽 화음(낮은 줄 빼고) · B 낮은 근음 · F 낮은 5음
 *   i m a 기타 오른손 손가락 = 위에서 셋째·둘째·첫째 줄 (다른 악기는 화음의 아래·가운데·위 음). 붙여 쓰면 동시에: Ba
 *   베이스: 1 근음 · 3 · 5 · 8 옥타브 · n 다음 코드 근음으로 가는 반음 / 드럼: k s h o r p(발 하이햇) x(림)
 * 마디가 둘이면 "|" 로 나눠 두 마디씩 되풀이.
 */
import type { PartsJson } from "./score-text";
import { chordTones, nearest, spanOf, writeNotes, type ChordTones } from "./edit-tools";
import type { ScoreEdit } from "./api";
import { isDrums, isPlucked, type NoteEvent, type PartInfo, type Selection } from "./studio";

type Meter = "4" | "3" | "6"; // 2/4 는 4 의 앞 절반
type Shape = Partial<Record<Meter, string>>;
export type Groove = { value: string; label: string; group: "strum" | "arpeggio" | "genre"; bpm: [number, number]; chord: Shape; bass?: Shape; drums?: Shape };

const EIGHT = "0 kh, 0.5 h, 1 sh, 1.5 h, 2 kh, 2.5 h, 3 sh, 3.5 h";
const W3 = { "3": "0 k, 1 h, 2 h" };
const ROCK6 = { "6": "0 kh, 0.5 h, 1 h, 1.5 sh, 2 h, 2.5 h" };

export const GROOVES: Groove[] = [
  // 스트로크
  { value: "strum_quarter", label: "4분 스트로크", group: "strum", bpm: [60, 180], chord: { "4": "0 S, 1 S, 2 S, 3 S", "3": "0 S, 1 S, 2 S", "6": "0 S, 1.5 S" }, bass: { "4": "0 1, 2 5", "3": "0 1", "6": "0 1, 1.5 5" }, drums: { "4": "0 kh, 1 sh, 2 kh, 3 sh", ...W3, ...ROCK6 } },
  { value: "strum_folk", label: "포크 스트로크 (고고)", group: "strum", bpm: [75, 150], chord: { "4": "0 S, 1 S, 1.5 C, 2.5 C, 3 S, 3.5 C", "3": "0 S, 1 S, 1.5 C, 2 S, 2.5 C", "6": "0 S, 1 C, 1.5 S, 2.5 C" }, bass: { "4": "0 1, 2 5, 3 5", "3": "0 1, 2 5", "6": "0 1, 1.5 5" }, drums: { "4": EIGHT, ...W3, ...ROCK6 } },
  { value: "strum_eighth", label: "8비트 스트로크", group: "strum", bpm: [90, 170], chord: { "4": "0 S, 0.5 C, 1 S, 1.5 C, 2 S, 2.5 C, 3 S, 3.5 C", "3": "0 S, 0.5 C, 1 S, 1.5 C, 2 S, 2.5 C", "6": "0 S, 0.5 C, 1 C, 1.5 S, 2 C, 2.5 C" }, bass: { "4": "0 1, 0.5 1, 1 1, 1.5 1, 2 1, 2.5 1, 3 1, 3.5 1", "3": "0 1, 1 1, 2 1", "6": "0 1, 1.5 1" }, drums: { "4": "0 kh, 0.5 h, 1 sh, 1.5 h, 2 kh, 2.5 kh, 3 sh, 3.5 h", ...W3, ...ROCK6 } },
  { value: "strum_sixteenth", label: "16비트 스트로크", group: "strum", bpm: [55, 100], chord: { "4": "0 S, 0.5 S, 0.75 C, 1 S!, 1.5 C, 1.75 C, 2.25 C, 2.5 S, 2.75 C, 3 S!, 3.5 C, 3.75 C", "3": "0 S, 0.5 S, 0.75 C, 1 S!, 1.5 C, 1.75 C, 2 S, 2.5 C, 2.75 C" }, bass: { "4": "0 1, 1.5 1, 2.5 1, 3.5 5", "3": "0 1, 1.5 5" }, drums: { "4": "0 kh, 0.5 h, 1 sh, 1.5 h, 1.75 k, 2 h, 2.5 kh, 3 sh, 3.5 h", ...W3 } },
  { value: "strum_mute", label: "끊어 치기 (커팅)", group: "strum", bpm: [85, 125], chord: { "4": "0 C!, 0.75 C!, 1.5 C!, 2.25 C!, 2.5 C!, 3.5 C!" }, bass: { "4": "0 1!, 0.75 1!, 1.5 8!, 2 1!, 2.75 5!, 3.5 8!" }, drums: { "4": "0 kh, 0.5 h, 0.75 k, 1 sh, 1.5 h, 2 h, 2.25 k, 2.5 kh, 3 sh, 3.5 h" } },
  // 아르페지오
  { value: "arp_basic", label: "기본 아르페지오 (p-i-m-a)", group: "arpeggio", bpm: [55, 130], chord: { "4": "0 B, 0.5 i, 1 m, 1.5 a, 2 F, 2.5 i, 3 m, 3.5 a", "3": "0 B, 0.5 i, 1 m, 1.5 a, 2 m, 2.5 i", "6": "0 B, 0.5 i, 1 m, 1.5 a, 2 m, 2.5 i" }, bass: { "4": "0 1, 2 5", "3": "0 1", "6": "0 1, 1.5 5" } },
  { value: "arp_wave", label: "물결 아르페지오 (p-i-m-a-m-i)", group: "arpeggio", bpm: [50, 110], chord: { "4": "0 B, 0.5 i, 1 m, 1.5 a, 2 m, 2.5 i, 3 m, 3.5 i", "3": "0 B, 0.5 i, 1 m, 1.5 a, 2 m, 2.5 i", "6": "0 B, 0.5 i, 1 m, 1.5 a, 2 m, 2.5 i" }, bass: { "4": "0 1", "3": "0 1", "6": "0 1" } },
  { value: "arp_pinch", label: "겹쳐 뜯기 (베이스와 첫 줄 함께)", group: "arpeggio", bpm: [55, 120], chord: { "4": "0 Ba, 0.5 i, 1 m, 1.5 i, 2 Fa, 2.5 i, 3 m, 3.5 i", "3": "0 Ba, 0.5 i, 1 m, 1.5 i, 2 a, 2.5 i", "6": "0 Ba, 0.5 i, 1 m, 1.5 Fa, 2 i, 2.5 m" }, bass: { "4": "0 1, 2 5", "3": "0 1", "6": "0 1, 1.5 5" } },
  { value: "arp_travis", label: "트래비스 피킹", group: "arpeggio", bpm: [75, 160], chord: { "4": "0 Ba, 1 F, 1.5 m, 2 B, 2.5 a, 3 F, 3.5 m" }, bass: { "4": "0 1, 1 5, 2 1, 3 5" } },
  { value: "arp_pluck", label: "베이스 + 화음 뜯기", group: "arpeggio", bpm: [55, 130], chord: { "4": "0 B, 1 ima, 2 F, 3 ima", "3": "0 B, 1 ima, 2 ima", "6": "0 B, 0.5 ima, 1 ima, 1.5 F, 2 ima, 2.5 ima" }, bass: { "4": "0 1, 2 5", "3": "0 1", "6": "0 1, 1.5 5" } },
  { value: "arp_triplet", label: "셋잇단 아르페지오 (슬로우록)", group: "arpeggio", bpm: [45, 85], chord: { "4": "0 B, 0+1/3 i, 0+2/3 m, 1 a, 1+1/3 m, 1+2/3 i, 2 F, 2+1/3 i, 2+2/3 m, 3 a, 3+1/3 m, 3+2/3 i", "6": "0 B, 0.5 i, 1 m, 1.5 a, 2 m, 2.5 i" }, bass: { "4": "0 1, 2 5", "6": "0 1, 1.5 5" }, drums: { "4": "0 kh, 0+1/3 h, 0+2/3 h, 1 sh, 1+1/3 h, 1+2/3 h, 2 kh, 2+1/3 h, 2+2/3 h, 3 sh, 3+1/3 h, 3+2/3 h", ...ROCK6 } },
  // 장르
  { value: "bossa", label: "보사노바", group: "genre", bpm: [90, 170], chord: { "4": "0 Bima, 1.5 ima, 2 F, 3 ima | 0 B, 1 ima, 2 F, 2.5 ima" }, bass: { "4": "0 1, 1.5 5, 2 5, 3.5 1" }, drums: { "4": "0 khx, 0.5 h, 1 h, 1.5 khx, 2 kh, 2.5 h, 3 hx, 3.5 kh | 0 kh, 0.5 h, 1 hx, 1.5 kh, 2 kh, 2.5 hx, 3 h, 3.5 kh" } },
  { value: "samba", label: "삼바", group: "genre", bpm: [80, 130], chord: { "4": "0 B, 0.5 ima!, 1.25 ima!, 1.75 ima!, 2 F, 2.5 ima!, 3 ima!, 3.75 ima!" }, bass: { "4": "0 1, 0.75 1, 1 5, 1.75 5, 2 1, 2.75 1, 3 5, 3.75 5" }, drums: { "4": "0 kh, 0.5 h, 0.75 k, 1 khx, 1.5 h, 1.75 kx, 2 kh, 2.5 hx, 2.75 k, 3 kh, 3.5 hx, 3.75 k" } },
  { value: "tango", label: "탱고", group: "genre", bpm: [100, 140], chord: { "4": "0 S!, 1 C!, 2 S!, 3 C!, 3.5 C!" }, bass: { "4": "0 1!, 1 5!, 2 1!, 3 5!, 3.5 n!" }, drums: { "4": "0 k, 1 s, 2 k, 3 s, 3.5 s" } },
  { value: "habanera", label: "하바네라 (느린 탱고)", group: "genre", bpm: [55, 110], chord: { "4": "0 B, 1.5 C, 2 F, 3 C" }, bass: { "4": "0 1, 1.5 5, 2 8, 3 5" }, drums: { "4": "0 k, 1.5 x, 2 k, 3 x" } },
  { value: "bolero", label: "볼레로 (라틴 발라드)", group: "genre", bpm: [60, 110], chord: { "4": "0 B, 0.5 i, 1 ma, 1.5 i, 2 F, 2.5 i, 3 ma, 3.5 i" }, bass: { "4": "0 1, 2 5, 3 5" }, drums: { "4": "0 kx, 0.5 h, 1 h, 1.5 h, 2 h, 2.5 h, 3 kx, 3.5 h" } },
  { value: "swing", label: "스윙", group: "genre", bpm: [100, 240], chord: { "4": "0 C!, 1 C!, 2 C!, 3 C!", "3": "0 C!, 1+2/3 C!" }, bass: { "4": "0 1, 1 3, 2 5, 3 n", "3": "0 1, 1 3, 2 5" }, drums: { "4": "0 r, 1 rp, 1+2/3 r, 2 r, 3 rp, 3+2/3 r", "3": "0 r, 1 rp, 1+2/3 r, 2 r" } },
  { value: "charleston", label: "재즈 콤핑 (찰스턴)", group: "genre", bpm: [80, 220], chord: { "4": "0 C, 1+2/3 C!" }, bass: { "4": "0 1, 1 3, 2 5, 3 n" }, drums: { "4": "0 r, 1 rp, 1+2/3 r, 2 r, 3 rp, 3+2/3 r" } },
  { value: "shuffle", label: "셔플 (블루스)", group: "genre", bpm: [70, 150], chord: { "4": "0 S, 0+2/3 C!, 1 S, 1+2/3 C!, 2 S, 2+2/3 C!, 3 S, 3+2/3 C!" }, bass: { "4": "0 1, 0+2/3 1, 1 3, 1+2/3 3, 2 5, 2+2/3 5, 3 3, 3+2/3 3" }, drums: { "4": "0 kh, 0+2/3 h, 1 sh, 1+2/3 h, 2 kh, 2+2/3 h, 3 sh, 3+2/3 h" } },
  { value: "reggae", label: "레게", group: "genre", bpm: [65, 100], chord: { "4": "0.5 C!, 1.5 C!, 2.5 C!, 3.5 C!" }, bass: { "4": "0 1, 1.5 5, 2.5 1, 3 5" }, drums: { "4": "0 h, 0.5 h, 1 h, 1.5 h, 2 khx, 2.5 h, 3 h, 3.5 h" } },
  { value: "waltz", label: "왈츠", group: "genre", bpm: [80, 200], chord: { "3": "0 B, 1 C!, 2 C!" }, bass: { "3": "0 1 | 0 5" }, drums: W3 },
  { value: "march", label: "행진곡", group: "genre", bpm: [90, 140], chord: { "4": "0 B!, 1 C!, 2 F!, 3 C!" }, bass: { "4": "0 1!, 2 5!" }, drums: { "4": "0 k, 1 s, 1.5 s, 2 k, 3 s, 3.25 s, 3.5 s" } },
  { value: "country", label: "컨트리", group: "genre", bpm: [90, 200], chord: { "4": "0 B, 1 C, 1.5 C, 2 F, 3 C, 3.5 C" }, bass: { "4": "0 1, 2 5" }, drums: { "4": "0 kh, 1 xh, 1.5 h, 2 kh, 3 xh, 3.5 h" } },
  { value: "disco", label: "디스코", group: "genre", bpm: [105, 135], chord: { "4": "0.5 C!, 1.5 C!, 2.5 C!, 2.75 C!, 3.5 C!" }, bass: { "4": "0 1, 0.5 8, 1 1, 1.5 8, 2 1, 2.5 8, 3 1, 3.5 8" }, drums: { "4": "0 k, 0.5 o, 1 ks, 1.5 o, 2 k, 2.5 o, 3 ks, 3.5 o" } },
];

const DRUM: Record<string, number> = { k: 36, s: 38, h: 42, o: 46, r: 51, p: 44, x: 37 };

export function meterOf(d: PartsJson, ticks: number): Meter | null {
  if (d.meter === "6/8") return ticks === d.tpb * 3 ? "6" : null;
  const beats = Math.round(ticks / d.tpb);
  return beats === 3 ? "3" : beats === 4 || beats === 2 ? "4" : null;
}
/** 이 곡의 박자에서 쓸 수 있는 리듬 */
export const groovesFor = (d: PartsJson) => GROOVES.filter((g) => g.chord[meterOf(d, d.measure) ?? "4"]);
/** AI 가 고르도록: 이 곡의 박자·빠르기에 맞는 것 먼저 */
export function describeGrooves(d: PartsJson): string {
  const all = groovesFor(d);
  const fits = (g: Groove) => d.tempo >= g.bpm[0] && d.tempo <= g.bpm[1];
  const list = (gs: Groove[]) => gs.map((g) => `${g.value}(${g.label})`).join(", ") || "없음";
  return `이 곡의 박자에서 쓸 수 있는 리듬(groove). 빠르기 ♩=${d.tempo} 에 어울림: ${list(all.filter(fits))}. 쓸 수 있지만 빠르기가 덜 맞음: ${list(all.filter((g) => !fits(g)))}.`;
}

type Hit = { at: number; what: string; short: boolean };
function parse(bar: string): Hit[] {
  return bar.split(",").map((x) => {
    const [pos, w] = x.trim().split(/\s+/);
    const [whole, frac] = pos.split("+");
    const [a, b] = (frac ?? "0/1").split("/").map(Number);
    return { at: Number(whole) + a / b, what: w.replace("!", ""), short: w.endsWith("!") };
  });
}

// ---- 화음 잡기 ----
type Voicing = { low: number; fifth: number; upper: number[]; all: number[] }; // upper = i·m·a
const GUITAR = [40, 45, 50, 55, 59, 64];
const UKULELE = [67, 60, 64, 69];
const shapes = new Map<string, number[] | null>();
/** 누구나 잡는 기타 코드폼 (낮은 줄부터 프렛, x = 안 침) */
const OPEN: Record<string, string> = {
  C: "x32010", D: "xx0232", G: "320003", Dm: "xx0231", C7: "x32310", D7: "xx0212", G7: "320001", B7: "x21202",
  Cmaj7: "x32000", Dmaj7: "xx0222", Gmaj7: "320002", Fmaj7: "xx3210", Dm7: "xx0211", Dsus4: "xx0233", Dsus2: "xx0230",
};
/** 옮겨 잡는 폼: [6번 줄 근음, 5번 줄 근음] (바레 자리에서 잰 프렛) */
const MOVE: [string, string | null, string][] = [
  ["", "022100", "x02220"], ["m", "022000", "x02210"], ["7", "020100", "x02020"], ["m7", "020000", "x02010"],
  ["maj7", "021100", "x02120"], ["sus4", "022200", "x02230"], ["sus2", null, "x02200"], ["m7b5", null, "x0101x"], ["dim", null, "x0121x"],
];
/** 우쿨렐레 (G C E A 순서) */
const UKE: Record<string, string> = {
  C: "0003", D: "2220", E: "4442", F: "2010", G: "0232", A: "2100", Bb: "3211", B: "4322", Cm: "0333", Dm: "2210", Em: "0432", Fm: "1013", Gm: "0231",
  Am: "2000", Bm: "4222", C7: "0001", D7: "2223", E7: "1202", F7: "2313", G7: "0212", A7: "0100", B7: "2322", Cmaj7: "0002", Fmaj7: "2413", Am7: "0000", Dm7: "2213",
};
const sameChord = (a: ChordTones, b: ChordTones) => a.root === b.root && String(a.tones) === String(b.tones);
const play = (form: string, at = 0) => [...form].flatMap((f, i) => (f === "x" ? [] : [GUITAR[i] + Number(f) + at]));

function standardShape(c: ChordTones): number[] | null {
  if (c.bass !== c.root) return null; // 분수 코드는 찾아서
  const open = Object.keys(OPEN).find((n) => sameChord(chordTones(n)!, c));
  if (open) return play(OPEN[open]);
  const m = MOVE.find(([q]) => String(chordTones(`C${q}`)!.tones) === String(c.tones));
  if (!m) return null;
  const e = (c.root + 8) % 12; // 6번 줄에서 근음까지
  const a = (c.root + 3) % 12;
  return m[1] && e <= a ? play(m[1], e) : play(m[2], a);
}

/** 낮은 자리부터 실제로 잡을 수 있는 코드폼 (네 프렛 안, 손가락 넷, 바레 하나). 없으면 null */
export function fretShape(c: ChordTones, strings: number[]): number[] | null {
  const key = `${strings.length}:${c.root}:${c.bass}:${c.tones}`;
  if (shapes.has(key)) return shapes.get(key)!;
  const uk = strings.length === 4 && c.bass === c.root ? Object.keys(UKE).find((n) => sameChord(chordTones(n)!, c)) : undefined;
  const known = strings.length === 6 ? standardShape(c) : uk ? [...UKE[uk]].map((f, i) => strings[i] + Number(f)) : null;
  if (known) {
    shapes.set(key, known);
    return known;
  }
  const pcs = new Set(c.tones.map((x) => (x + c.root) % 12));
  const bassPc = c.bass;
  // 5음은 빠져도 코드가 살아 있다 (줄이 모자랄 때)
  const must = c.tones.filter((x) => c.tones.length <= 3 || (x !== 7)).map((x) => (x + c.root) % 12);
  const uke = strings.length === 4;
  let best: { cost: number; notes: number[] } | null = null;
  for (let pos = 1; pos <= 9; pos++)
    for (let first = 0; first < (uke ? 1 : 3); first++) {
      const pick = (s: number, ok: (pc: number) => boolean): number[] => [0, pos, pos + 1, pos + 2, pos + 3].filter((f, i) => (i === 0 || f <= pos + 3) && ok((s + f) % 12));
      let combos: number[][] = [[]];
      for (let k = first; k < strings.length; k++) {
        const opts = pick(strings[k], (pc) => (k === first && !uke ? pc === bassPc : pcs.has(pc)));
        combos = combos.flatMap((x) => opts.map((f) => [...x, f]));
      }
      for (const fr of combos) {
        if (fr.length !== strings.length - first) continue;
        const notes = fr.map((f, i) => strings[first + i] + f);
        if (!must.every((pc) => notes.some((n) => n % 12 === pc))) continue;
        const on = fr.filter((f) => f > 0);
        const min = Math.min(...on);
        // 바레: 가장 낮은 프렛을 여러 줄에서 누르면 그 사이에 개방현이 없어야 한다
        const lowest = fr.flatMap((f, i) => (f === min ? [i] : []));
        const barre = lowest.length > 1 && fr.slice(lowest[0]).every((f) => f > 0);
        const fingers = on.length - (barre ? lowest.length - 1 : 0);
        if (fingers > 4) continue;
        const cost = (on.length ? min : 0) * 2 + fingers + (barre ? 2 : 0) + first * 0.5 + (new Set(notes).size < notes.length ? 1 : 0);
        if (!best || cost < best.cost) best = { cost, notes };
      }
    }
  const out = best?.notes ?? null;
  shapes.set(key, out);
  return out;
}

function voicing(c: ChordTones, info: PartInfo, mid: number): Voicing {
  const uke = info.label.includes("우쿨렐레");
  if (isPlucked(info) && (uke || info.program < 32)) {
    const all = fretShape(c, uke ? UKULELE : GUITAR);
    if (all) {
      const sorted = [...all].sort((a, b) => a - b);
      const five = (c.root + (c.tones[2] ?? 7)) % 12;
      // 번갈아 치는 낮은 음: 잡은 폼 안의 5음 (낮은 세 줄), 없으면 근음 그대로
      const alt = all.slice(0, 3).find((n) => n % 12 === five && n !== all[0]);
      return { low: uke ? sorted[0] : all[0], fifth: uke ? sorted[1] : alt ?? all[0], upper: all.slice(-3), all: sorted };
    }
  }
  const root = nearest(c.root, Math.min(64, Math.max(55, mid)) - 3);
  const tones = c.tones.length > 3 ? [c.tones[1], c.tones[2], c.tones[3]] : c.tones; // 네 음 코드는 근음을 낮은 음에 맡긴다
  const upper = tones.map((x) => root + x).sort((a, b) => a - b);
  const low = nearest(c.bass, root - 10);
  return { low, fifth: nearest((c.root + (c.tones[2] ?? 7)) % 12, low + 3), upper, all: [...new Set([low, ...upper])] };
}

const median = (xs: number[]) => [...xs].sort((a, b) => a - b)[Math.floor(xs.length / 2)];

/** 한 사람이 선율과 반주를 함께 치는 편성인가 (기타 한 대, 피아노 한 대) */
const samePlayer = (infos: PartInfo[], info: PartInfo) => {
  const lead = infos.find((i) => i.role === "melody");
  if (!lead || lead === info || !info.label.includes("·") || info.role.startsWith("bass")) return null;
  const inst = (i: PartInfo) => i.label.split("·")[1]?.trim();
  if (inst(lead) !== inst(info)) return null;
  return info.program === 0 || (isPlucked(info) && infos.length === 2) ? lead.role : null;
};

/** 한 파트의 마디들을 이 리듬으로 새로 쓴다. 박자가 안 맞는 마디는 원래 음을 둔다. 쓸 모양이 없으면 null */
export function groove(d: PartsJson, starts: number[], info: PartInfo, s: Selection, g: Groove, infos: PartInfo[]): ScoreEdit | null {
  const { role } = info;
  const withBass = infos.some((i) => i.role.startsWith("bass"));
  const lead = samePlayer(infos, info);
  /** 혼자 칠 때 그 순간 울리는 선율 음 */
  const singing = (t: number, end: number) => (lead ? d.parts[lead].filter(([a, l]) => a < end && a + l > t).flatMap((e) => e[2]) : []);
  const drums = isDrums(role);
  const bass = role.startsWith("bass");
  const shape = drums ? g.drums : bass ? g.bass : g.chord;
  if (!shape) return null;
  const all = (d.parts[role] ?? []).flatMap((e) => e[2]);
  const mid = all.length ? median(all) : 60;
  const chordAt = (t: number) => {
    const seg = d.chords.find(([a, l]) => a <= t && t < a + l);
    const c = seg ? chordTones(seg[2]) : null;
    return seg && c ? { c, end: seg[0] + seg[1] } : null;
  };
  const { lo: from, hi: until } = spanOf(starts, s);
  const out: NoteEvent[] = [];
  let used = false;
  for (let b = s.bar; b <= s.barEnd; b++) {
    const lo = starts[b - 1];
    const hi = Math.min(until, starts[b]);
    const m = meterOf(d, hi - lo);
    const bars = m ? shape[m]?.split("|") : undefined;
    if (!bars) {
      out.push(...(d.parts[role] ?? []).filter(([t]) => t >= lo && t < hi)); // 박자가 다른 마디
      continue;
    }
    used = true;
    let hits = parse(bars[(b - s.bar) % bars.length]).map((h) => ({ ...h, t: lo + Math.round(h.at * d.tpb) })).filter((h) => h.t < hi);
    // 베이스 파트가 따로 있으면 피아노·선율 악기 반주는 낮은 음을 맡기고 화음만
    if (!drums && !bass && withBass && !isPlucked(info) && hits.some((h) => /[CSima]/.test(h.what)))
      hits = hits.map((h) => ({ ...h, what: h.what.replace(/[BF]/g, "").replace("S", "C") })).filter((h) => h.what);
    hits.forEach((h, i) => {
      const next = hits[i + 1]?.t ?? hi;
      if (drums) {
        out.push([h.t, Math.min(d.tpb / 4, next - h.t), [...h.what].map((x) => DRUM[x]).sort((x, y) => x - y)]);
        return;
      }
      const at = chordAt(h.t);
      if (!at) return;
      const long = Math.min(next, at.end) - h.t;
      const len = h.short ? Math.min(long, h.at % 1 && (h.at * 3) % 1 < 0.01 ? long : d.tpb / 2) : long;
      let ps: number[];
      if (bass) {
        const r = nearest(at.c.bass, Math.min(45, Math.max(36, all.length ? mid : 40)));
        const rel = (x: number) => (at.c.root + x + 120 - (at.c.bass % 12)) % 12;
        const third = rel(at.c.tones[1] ?? 4);
        const five = rel(at.c.tones[2] ?? 7);
        const after = chordAt(hi) ?? at;
        const target = nearest(after.c.bass, r + 2);
        ps = [{ "1": r, "3": r + third, "5": r + five > 52 ? r + five - 12 : r + five, "8": r + 12, n: target > r ? target - 1 : target + 1 }[h.what] ?? r];
      } else {
        const v = voicing(at.c, info, mid);
        if (h.what === "S") ps = v.all;
        else if (h.what === "C") ps = isPlucked(info) ? v.all.slice(-4) : v.upper;
        else ps = [...h.what].map((x) => ({ B: v.low, F: v.fifth, i: v.upper[0], m: v.upper[1], a: v.upper[2] })[x]!).filter((x) => x !== undefined);
        // 한 번에 한 음만 내는 악기는 펼쳐서: 화음마다 위로 하나씩 돌아가며
        if (info.single) ps = ps.length > 1 ? [v.upper[i % v.upper.length]] : ps;
      }
      const over = singing(h.t, h.t + len);
      if (over.length) {
        // 선율 아래로만. 기타는 남는 손가락이 적어 두 음까지
        ps = ps.filter((p) => p < Math.min(...over) - 1);
        if (isPlucked(info) && ps.length > 2) ps = [Math.min(...ps), Math.max(...ps)];
      }
      if (ps.length) out.push([h.t, len, [...new Set(ps)].sort((x, y) => x - y)]);
    });
  }
  return used && out.some(([t]) => t >= from) ? writeNotes(d, starts, role, s, out) : null;
}
