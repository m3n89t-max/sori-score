"use client";

import { Midi } from "@tonejs/midi";
import { DrumMachine, Soundfont } from "smplr";

/**
 * 악보 재생 (브라우저 안에서만): Verovio 가 만든 MIDI 를 악기 소리(smplr 사운드폰트)로 들려준다.
 * 서버로 보내는 것은 없다. 악기 소리 샘플은 처음 재생할 때 공개 샘플 저장소에서 받아 브라우저가 캐시한다.
 */

// General MIDI 프로그램 번호 → 사운드폰트 악기 이름 (0~79, 나머지는 피아노)
const GM = [
  "acoustic_grand_piano", "bright_acoustic_piano", "electric_grand_piano", "honkytonk_piano", "electric_piano_1",
  "electric_piano_2", "harpsichord", "clavinet", "celesta", "glockenspiel", "music_box", "vibraphone", "marimba",
  "xylophone", "tubular_bells", "dulcimer", "drawbar_organ", "percussive_organ", "rock_organ", "church_organ",
  "reed_organ", "accordion", "harmonica", "tango_accordion", "acoustic_guitar_nylon", "acoustic_guitar_steel",
  "electric_guitar_jazz", "electric_guitar_clean", "electric_guitar_muted", "overdriven_guitar", "distortion_guitar",
  "guitar_harmonics", "acoustic_bass", "electric_bass_finger", "electric_bass_pick", "fretless_bass", "slap_bass_1",
  "slap_bass_2", "synth_bass_1", "synth_bass_2", "violin", "viola", "cello", "contrabass", "tremolo_strings",
  "pizzicato_strings", "orchestral_harp", "timpani", "string_ensemble_1", "string_ensemble_2", "synth_strings_1",
  "synth_strings_2", "choir_aahs", "voice_oohs", "synth_choir", "orchestra_hit", "trumpet", "trombone", "tuba",
  "muted_trumpet", "french_horn", "brass_section", "synth_brass_1", "synth_brass_2", "soprano_sax", "alto_sax",
  "tenor_sax", "baritone_sax", "oboe", "english_horn", "bassoon", "clarinet", "piccolo", "flute", "recorder",
  "pan_flute", "blown_bottle", "shakuhachi", "whistle", "ocarina",
];
const soundfontName = (program: number) => GM[program] ?? GM[0];

type Instrument = ReturnType<typeof Soundfont>;
type Drums = ReturnType<typeof DrumMachine>;
type Note = { midi: number; time: number; duration: number; velocity: number };
type Track = { program: number; drums: boolean; notes: Note[] };

/** GM 드럼 음 번호 → 드럼 머신 샘플 묶음 이름을 찾는 단서 */
function drumHint(n: number): string[] {
  if (n === 35 || n === 36) return ["kick", "bd"];
  if (n === 37 || n === 38 || n === 40) return ["snare", "sd"];
  if (n === 42 || n === 44) return ["hihat-close", "hh-close", "closed", "hh", "hihat"];
  if (n === 46) return ["hihat-open", "hh-open", "open", "oh", "hihat"];
  if (n === 49 || n === 57 || n === 52 || n === 55) return ["crash", "cymbal", "cy"];
  if (n === 51 || n === 53 || n === 59) return ["ride", "cymbal", "cy"];
  if (n === 39) return ["clap", "cp"];
  if (n >= 41 && n <= 50) return ["tom", "lt", "mt", "ht"];
  return ["perc", "rim", "cowbell", "snare"];
}

export function parseMidi(base64: string): { tracks: Track[]; duration: number } {
  const bin = atob(base64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const midi = new Midi(bytes);
  const tracks = midi.tracks
    .filter((t) => t.notes.length)
    .map((t) => ({
      program: t.instrument.number,
      drums: t.instrument.percussion || t.channel === 9,
      notes: t.notes.map((n) => ({ midi: n.midi, time: n.time, duration: n.duration, velocity: Math.round(n.velocity * 127) })),
    }));
  return { tracks, duration: midi.duration };
}

export class Player {
  private ctx: AudioContext | null = null;
  private fonts = new Map<number, Instrument>();
  private drums: Drums | null = null;
  private drumGroups: string[] = [];
  private tracks: Track[] = [];
  private startedAt = 0; // ctx 시각
  private from = 0; // 곡 안에서 시작한 위치(초)
  private rate = 1;
  playing = false;

  /** 재생할 곡을 바꾼다 (악기는 필요할 때 불러온다) */
  setSong(tracks: Track[]) {
    this.stop();
    this.tracks = tracks;
  }

  /** 필요한 악기 소리를 불러온다. 사용자 클릭 안에서 처음 불러야 오디오가 켜진다. */
  async prepare(onProgress?: (ratio: number) => void) {
    this.ctx ??= new AudioContext();
    if (this.ctx.state === "suspended") await this.ctx.resume();
    const ctx = this.ctx;
    const wanted: Promise<void>[] = [];
    const pitched = new Map<number, Set<number>>();
    let needDrums = false;
    for (const t of this.tracks) {
      if (t.drums) needDrums = true;
      else {
        const s = pitched.get(t.program) ?? new Set<number>();
        t.notes.forEach((n) => s.add(n.midi));
        pitched.set(t.program, s);
      }
    }
    for (const [program, notes] of pitched) {
      if (this.fonts.has(program)) continue;
      const inst = Soundfont(ctx, {
        instrument: soundfontName(program),
        notesToLoad: { notes: [...notes], fallback: "nearest" },
      });
      this.fonts.set(program, inst);
      wanted.push(inst.ready);
    }
    if (needDrums && !this.drums) {
      this.drums = DrumMachine(ctx, { instrument: "TR-808" });
      wanted.push(this.drums.ready.then(() => void (this.drumGroups = this.drums!.getGroupNames())));
    }
    let done = 0;
    onProgress?.(wanted.length ? 0 : 1);
    await Promise.all(wanted.map((p) => p.then(() => onProgress?.(++done / wanted.length))));
  }

  /** 곡의 `from` 초부터 `rate` 배속으로 재생 */
  play(from: number, rate: number) {
    if (!this.ctx) return;
    this.stop();
    const t0 = this.ctx.currentTime + 0.12;
    this.startedAt = t0;
    this.from = from;
    this.rate = rate;
    this.playing = true;
    for (const t of this.tracks) {
      const inst = t.drums ? null : this.fonts.get(t.program);
      for (const n of t.notes) {
        if (n.time + n.duration <= from) continue;
        const start = Math.max(n.time, from);
        const time = t0 + (start - from) / rate;
        const duration = (n.time + n.duration - start) / rate;
        if (inst) inst.start({ note: n.midi, velocity: n.velocity, time, duration });
        else if (this.drums) {
          const group = this.drumGroup(n.midi);
          if (group) this.drums.start({ note: group, velocity: n.velocity, time });
        }
      }
    }
  }

  private drumGroup(n: number): string | null {
    for (const hint of drumHint(n)) {
      const g = this.drumGroups.find((x) => x.toLowerCase().includes(hint));
      if (g) return g;
    }
    return null;
  }

  stop() {
    this.playing = false;
    this.fonts.forEach((f) => f.stop());
    this.drums?.stop();
  }

  /** 지금 재생 중인 곡 안의 위치(초) */
  position(): number {
    if (!this.ctx || !this.playing) return this.from;
    return this.from + Math.max(0, this.ctx.currentTime - this.startedAt) * this.rate;
  }

  dispose() {
    this.stop();
    this.fonts.forEach((f) => f.dispose());
    this.drums?.dispose();
    void this.ctx?.close();
    this.fonts.clear();
    this.drums = null;
    this.ctx = null;
  }
}
