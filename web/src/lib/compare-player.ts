"use client";

import { DrumMachine, Soundfont } from "smplr";
import { drumGroupOf, LEVELS, soundfontName, type BalanceRole } from "./playback";

/**
 * 원음 ↔ 채보 비교 재생 (3-14). 원음은 올린 소리 그대로, 채보음은 악보의 음을 원음의 박 시각에 맞춰 악기 소리로 낸다.
 * 느리게 들을 때 원음의 음높이가 낮아지지 않게 길이만 늘인다(stretch). 모두 브라우저 안에서 한다.
 */
export type CompareMode = "orig" | "score" | "both" | "alt";
export type CompareNote = { midi: number; time: number; duration: number };
export type CompareTrack = { role: string; program: number; notes: CompareNote[] };
export type Where = { sec: number; source: "orig" | "score" | "both" };

type Inst = ReturnType<typeof Soundfont>;
type Drums = ReturnType<typeof DrumMachine>;
type Segment = { from: number; to: number; source: Where["source"]; at: number };

const RATE = 32000; // 원음을 푸는 주파수: 듣고 견주기에 충분하고 10분 곡도 메모리가 감당된다
const AHEAD = 2.5; // 이만큼 앞까지만 미리 건다 (초)
const GAP = 0.25; // 번갈아·반복 사이 쉼

/** 올린 소리(압축 파일) → 한 채널 파형 */
export async function decodeMono(data: ArrayBuffer): Promise<AudioBuffer> {
  const ctx = new OfflineAudioContext(1, 1, RATE);
  const buf = await ctx.decodeAudioData(data);
  if (buf.numberOfChannels === 1) return buf;
  const out = ctx.createBuffer(1, buf.length, buf.sampleRate);
  const mono = out.getChannelData(0);
  for (let c = 0; c < buf.numberOfChannels; c++) {
    const ch = buf.getChannelData(c);
    for (let i = 0; i < mono.length; i++) mono[i] += ch[i] / buf.numberOfChannels;
  }
  return out;
}

/** 파형 그림용: 초당 200칸의 최대 진폭 (가장 큰 곳 = 1) */
export const PEAKS_PER_SEC = 200;
export function peaksOf(buf: AudioBuffer): Float32Array {
  const step = buf.sampleRate / PEAKS_PER_SEC;
  const data = buf.getChannelData(0);
  const out = new Float32Array(Math.ceil(data.length / step));
  let top = 1e-6;
  for (let k = 0; k < out.length; k++) {
    const end = Math.min(data.length, Math.floor((k + 1) * step));
    let m = 0;
    for (let i = Math.floor(k * step); i < end; i++) {
      const v = Math.abs(data[i]);
      if (v > m) m = v;
    }
    out[k] = m;
    if (m > top) top = m;
  }
  for (let k = 0; k < out.length; k++) out[k] /= top;
  return out;
}

/** 음높이는 두고 길이만 1/rate 배 (WSOLA: 겹칠 자리를 앞 조각과 가장 닮은 곳에서 고른다) */
export function stretch(x: Float32Array, rate: number, sampleRate: number): Float32Array<ArrayBuffer> {
  const win = Math.round(sampleRate * 0.05) & ~1;
  const hop = win / 2;
  const seek = Math.round(sampleRate * 0.012);
  const n = Math.max(1, Math.ceil(x.length / rate / hop));
  const out = new Float32Array(n * hop + win);
  const w = new Float32Array(win);
  for (let i = 0; i < win; i++) w[i] = 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / win);
  let prev = 0;
  for (let k = 0; k < n; k++) {
    const ideal = Math.round(k * hop * rate);
    let best = ideal;
    if (k > 0) {
      const target = prev + hop; // 앞 조각이 이어졌다면 왔을 자리
      let score = -Infinity;
      for (let d = -seek; d <= seek; d += 4) {
        const at = ideal + d;
        if (at < 0) continue;
        let s = 0;
        let e = 1e-9;
        for (let i = 0; i < hop; i += 8) {
          const b = x[at + i] ?? 0;
          s += (x[target + i] ?? 0) * b;
          e += b * b;
        }
        s /= Math.sqrt(e);
        if (s > score) {
          score = s;
          best = at;
        }
      }
    }
    for (let i = 0; i < win; i++) out[k * hop + i] += (x[best + i] ?? 0) * w[i];
    prev = best;
  }
  return out;
}

export class ComparePlayer {
  private ctx: AudioContext | null = null;
  private origGain!: GainNode;
  private scoreGain!: GainNode;
  private fonts = new Map<number, { inst: Inst; notes: Set<number> }>();
  private drums: Drums | null = null;
  private groups: string[] = [];
  private buffer: AudioBuffer | null = null;
  private tracks: CompareTrack[] = [];
  private muted = new Set<string>();
  private sources: AudioBufferSourceNode[] = [];
  private segs: Segment[] = [];
  private timer = 0;
  private plan: { list: { from: number; to: number; source: Where["source"] }[]; next: number; loop: boolean; rate: number; end: number; shift: number } | null = null;
  private cursorNotes = { seg: -1, until: 0 };
  private stretched: { key: string; buf: AudioBuffer } | null = null;
  private balance = 0.5;
  private onEnd: (() => void) | null = null;
  playing = false;

  setOriginal(b: AudioBuffer | null) {
    this.buffer = b;
    this.stretched = null;
  }
  setTracks(t: CompareTrack[]) {
    this.tracks = t;
  }
  setMuted(roles: Iterable<string>) {
    this.muted = new Set(roles);
  }
  /** 0 = 원음만 크게, 1 = 채보만 크게, 0.5 = 같이 */
  setBalance(v: number) {
    this.balance = v;
    if (!this.ctx) return;
    this.origGain.gain.value = Math.min(1, 2 * (1 - v));
    this.scoreGain.gain.value = Math.min(1, 2 * v) * 1.1;
  }

  private open() {
    if (this.ctx) return this.ctx;
    const ctx = new AudioContext();
    this.ctx = ctx;
    this.origGain = ctx.createGain();
    this.scoreGain = ctx.createGain();
    this.origGain.connect(ctx.destination);
    this.scoreGain.connect(ctx.destination);
    this.setBalance(this.balance);
    return ctx;
  }

  /** 필요한 악기 소리를 받는다 (처음 한 번 몇 초). 새 음이 생기면 그 음만 더 받는다. */
  private async loadInstruments(tracks: CompareTrack[], shift = 0) {
    const ctx = this.open();
    const need = new Map<number, Set<number>>();
    let drums = false;
    for (const t of tracks) {
      if (t.role.startsWith("drums")) drums ||= t.notes.length > 0;
      else {
        const s = need.get(t.program) ?? new Set<number>();
        t.notes.forEach((n) => s.add(n.midi + shift));
        need.set(t.program, s);
      }
    }
    const wait: Promise<unknown>[] = [];
    for (const [program, notes] of need) {
      const have = this.fonts.get(program);
      if (have && [...notes].every((n) => have.notes.has(n))) continue;
      const all = new Set([...(have?.notes ?? []), ...notes]);
      // 반음 위아래까지 미리: 수정하면서 들을 때 다시 받지 않게
      for (const n of [...all]) for (const d of [-2, -1, 1, 2]) all.add(n + d);
      const inst = Soundfont(ctx, {
        instrument: soundfontName(program),
        destination: this.scoreGain,
        notesToLoad: { notes: [...all].filter((n) => n >= 21 && n <= 108), fallback: "nearest" },
      });
      wait.push(inst.ready.then(() => {
        have?.inst.dispose();
        this.fonts.set(program, { inst, notes: all });
      }));
    }
    if (drums && !this.drums) {
      const d = DrumMachine(ctx, { instrument: "TR-808", destination: this.scoreGain });
      wait.push(d.ready.then(() => {
        this.drums = d;
        this.groups = d.getGroupNames();
      }));
    }
    await Promise.all(wait);
  }

  /** 음 하나 들어 보기 (수정할 때) */
  async tap(program: number, pitches: number[]) {
    const ctx = this.open();
    if (ctx.state === "suspended") await ctx.resume();
    await this.loadInstruments([{ role: "tap", program, notes: pitches.map((midi) => ({ midi, time: 0, duration: 0.6 })) }]);
    const f = this.fonts.get(program)?.inst;
    pitches.forEach((note) => f?.start({ note, velocity: 100, time: ctx.currentTime + 0.02, duration: 0.7 }));
  }

  /** from~to 초를 듣는다. alt = 원음 한 번, 채보 한 번. shift = 채보음을 옮겨 낼 반음 수 (조옮김한 악보를 원음과 견줄 때만) */
  async play(o: { from: number; to: number; mode: CompareMode; rate: number; loop: boolean; shift?: number; onEnd?: () => void }) {
    this.stop();
    const ctx = this.open();
    if (ctx.state === "suspended") await ctx.resume();
    const mode: CompareMode = this.buffer ? o.mode : "score";
    const mine = (this.plan = {
      list: (mode === "alt" ? (["orig", "score"] as const) : [mode]).map((source) => ({ from: o.from, to: o.to, source })),
      next: 0,
      loop: o.loop,
      rate: o.rate,
      end: 0,
      shift: o.shift ?? 0,
    });
    if (mode !== "orig") await this.loadInstruments(this.tracks, mine.shift);
    if (mode !== "score" && o.rate !== 1) await this.prepareStretch(o.from, o.to, o.rate);
    if (this.plan !== mine) return; // 준비하는 사이 멈췄거나 다시 눌렀다
    this.onEnd = o.onEnd ?? null;
    this.playing = true;
    mine.end = ctx.currentTime + 0.1;
    this.segs = [];
    this.cursorNotes = { seg: -1, until: 0 };
    this.pump();
    this.timer = window.setInterval(() => this.pump(), 250);
  }

  private async prepareStretch(from: number, to: number, rate: number) {
    const key = `${from.toFixed(3)}:${to.toFixed(3)}:${rate}`;
    if (!this.buffer || this.stretched?.key === key) return;
    await new Promise((r) => setTimeout(r, 0)); // "준비 중" 표시가 먼저 그려지게
    const sr = this.buffer.sampleRate;
    const part = this.buffer.getChannelData(0).subarray(Math.max(0, Math.floor(from * sr)), Math.max(0, Math.ceil(to * sr)));
    const data = stretch(part, rate, sr);
    const buf = this.open().createBuffer(1, data.length, sr);
    buf.copyToChannel(data, 0);
    this.stretched = { key, buf };
  }

  /** 다음 구간과 음표를 조금씩 앞서 건다 */
  private pump() {
    const ctx = this.ctx;
    const plan = this.plan;
    if (!ctx || !plan || !this.playing) return;
    const now = ctx.currentTime;
    while (plan.end < now + AHEAD && (plan.next < plan.list.length || plan.loop)) {
      const s = plan.list[plan.next % plan.list.length];
      const at = Math.max(plan.end + (plan.next ? GAP : 0), now + 0.05);
      this.segs.push({ ...s, at });
      if (s.source !== "score") this.startOriginal(s.from, s.to, at, plan.rate);
      plan.end = at + (s.to - s.from) / plan.rate;
      plan.next++;
    }
    // 채보음: 창 안에 시작하는 음만
    for (let k = Math.max(0, this.cursorNotes.seg); k < this.segs.length; k++) {
      const g = this.segs[k];
      const lo = k === this.cursorNotes.seg ? this.cursorNotes.until : -1;
      const hi = now + AHEAD;
      if (g.source !== "orig") this.startNotes(g, lo, hi, plan.rate, plan.shift);
      if (g.at > hi) break;
      this.cursorNotes = { seg: k, until: hi };
    }
    if (!plan.loop && plan.next >= plan.list.length && now > plan.end + 0.15) {
      const done = this.onEnd;
      this.stop();
      done?.();
    }
  }

  private startOriginal(from: number, to: number, at: number, rate: number) {
    const ctx = this.ctx!;
    if (!this.buffer) return;
    const src = ctx.createBufferSource();
    const edge = ctx.createGain(); // 자른 자리에서 "틱" 소리가 나지 않게
    const len = (to - from) / rate;
    edge.gain.setValueAtTime(0, at);
    edge.gain.linearRampToValueAtTime(1, at + 0.01);
    edge.gain.setValueAtTime(1, Math.max(at + 0.01, at + len - 0.02));
    edge.gain.linearRampToValueAtTime(0, at + len);
    src.connect(edge).connect(this.origGain);
    const skip = Math.max(0, -from); // 원음 시작보다 앞(빈 첫 마디)
    if (rate === 1) {
      src.buffer = this.buffer;
      if (from + skip < this.buffer.duration && to > 0) src.start(at + skip, from + skip, to - from - skip);
    } else if (this.stretched) {
      src.buffer = this.stretched.buf;
      src.start(at + skip / rate, 0, len);
    }
    this.sources.push(src);
    src.onended = () => {
      this.sources = this.sources.filter((s) => s !== src);
      edge.disconnect();
    };
  }

  private startNotes(g: Segment, lo: number, hi: number, rate: number, shift: number) {
    const lead = this.tracks.some((t) => t.role === "melody" && !this.muted.has(t.role));
    for (const t of this.tracks) {
      if (this.muted.has(t.role)) continue;
      const base = t.role.split(" ")[0];
      const drums = base === "drums";
      const velocity = lead ? LEVELS[(base === "piano" ? "accomp" : base) as BalanceRole] ?? LEVELS.accomp : 96;
      const font = this.fonts.get(t.program)?.inst;
      for (const n of t.notes) {
        if (n.time < g.from - 0.03 || n.time >= g.to - 0.01) continue;
        const time = g.at + Math.max(0, n.time - g.from) / rate;
        if (time <= lo || time > hi) continue;
        const duration = Math.max(0.08, Math.min(n.duration, g.to - n.time) / rate);
        if (!drums) font?.start({ note: n.midi + shift, velocity, time, duration });
        else {
          const group = drumGroupOf(this.groups, n.midi);
          if (group) this.drums?.start({ note: group, velocity, time });
        }
      }
    }
  }

  /** 지금 들리는 자리 (원음 기준 초) */
  where(): Where | null {
    if (!this.ctx || !this.plan || !this.playing) return null;
    const now = this.ctx.currentTime;
    let cur: Segment | null = null;
    for (const s of this.segs) if (s.at <= now + 0.02) cur = s;
    cur ??= this.segs[0] ?? null;
    if (!cur) return null;
    return { sec: Math.min(cur.to, cur.from + Math.max(0, now - cur.at) * this.plan.rate), source: cur.source };
  }

  stop() {
    window.clearInterval(this.timer);
    this.playing = false;
    this.plan = null;
    this.onEnd = null;
    this.segs = [];
    this.sources.forEach((s) => {
      try {
        s.stop();
      } catch {
        /* 아직 시작 전 */
      }
    });
    this.sources = [];
    this.fonts.forEach((f) => f.inst.stop());
    this.drums?.stop();
  }

  dispose() {
    this.stop();
    this.fonts.forEach((f) => f.inst.dispose());
    this.fonts.clear();
    this.drums?.dispose();
    this.drums = null;
    void this.ctx?.close();
    this.ctx = null;
  }
}
