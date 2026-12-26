/**
 * 오선보 ↔ TAB 전환 (화면 보기용). MusicXML 의 기타·베이스·우쿨렐레 파트에 줄·프렛을 매겨 TAB 보표로 바꾼다.
 * 서버 악보에는 줄·프렛이 없어서(운지는 GP5 에만) 음높이로 여기서 정한다: 같은 순간의 음은 서로 다른 줄에,
 * 손 위치는 앞 음에서 덜 움직이게, 낮은 프렛·개방현을 먼저. 예전에 변환한 곡에도 그대로 쓸 수 있다.
 * DOM(Document)만 쓰므로 브라우저 DOMParser 결과를 그대로 넘긴다.
 */

export type TabMode = "staff" | "tab" | "both";

type Instrument = { strings: number[]; frets: number };   // 줄 음높이(MIDI): 1번 줄(가장 높은 줄)부터

const GUITAR: Instrument = { strings: [64, 59, 55, 50, 45, 40], frets: 19 };
/** 기타 조율 (engine/fretted.py GUITAR_TUNINGS 와 같게): 편집 set_tuning 으로 고른다. 1번 줄부터 */
export const TUNINGS = {
  standard: { label: "표준 (EADGBE)", strings: [64, 59, 55, 50, 45, 40] },
  drop_d: { label: "드롭 D (DADGBE)", strings: [64, 59, 55, 50, 45, 38] },
  drop_dg: { label: "드롭 D·G (DGDGBE)", strings: [64, 59, 55, 50, 43, 38] },
  half_down: { label: "반음 내림 (E♭)", strings: [63, 58, 54, 49, 44, 39] },
  drop_c: { label: "드롭 C (CGCFAD)", strings: [62, 57, 53, 48, 43, 36] },
  dadgad: { label: "DADGAD", strings: [62, 57, 55, 50, 45, 38] },
  open_g: { label: "오픈 G (DGDGBD)", strings: [62, 59, 55, 50, 43, 38] },
  open_d: { label: "오픈 D (DADF#AD)", strings: [62, 57, 54, 50, 45, 38] },
} as const;
export type Tuning = keyof typeof TUNINGS;
/** 수정 목록에서 고른 기타 조율 (마지막 set_tuning, 없으면 채보하며 들은 조율 summary.tuning, 그것도 없으면 표준) */
export function tuningOf(edits?: { op: string; tuning?: string }[] | null, heard?: unknown): Tuning {
  const t = [...(edits ?? [])].reverse().find((e) => e.op === "set_tuning")?.tuning ?? (typeof heard === "string" ? heard : undefined);
  return t && t in TUNINGS ? (t as Tuning) : "standard";
}
const BASS: Instrument = { strings: [43, 38, 33, 28], frets: 20 };
const UKULELE: Instrument = { strings: [69, 64, 60, 67], frets: 15 };

/** 파트 이름으로 줄 악기인지 판단 (드럼·피아노·보컬 등은 null) */
export function fretted(name: string): Instrument | null {
  const n = name.toLowerCase();
  if (/우쿨|ukulele/.test(n)) return UKULELE;
  if (/베이스|bass/.test(n) && !/더블|콘트라|double|contra/.test(n)) return BASS;
  if (/기타|guitar/.test(n)) return GUITAR;
  return null;
}

export function hasFretted(doc: Document): boolean {
  return Array.from(doc.querySelectorAll("part-list > score-part")).some((sp) => fretted(sp.querySelector("part-name")?.textContent ?? ""));
}

const STEP: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const NAMES = ["C", "C", "D", "D", "E", "F", "F", "G", "G", "A", "A", "B"];
const ALTER = [0, 1, 0, 1, 0, 0, 1, 0, 1, 0, 1, 0];

function midiOf(note: Element): number | null {
  const p = note.querySelector(":scope > pitch");
  if (!p) return null;
  const step = STEP[p.querySelector("step")?.textContent?.trim() ?? ""];
  const oct = Number(p.querySelector("octave")?.textContent);
  if (step === undefined || !Number.isFinite(oct)) return null;
  return (oct + 1) * 12 + step + Number(p.querySelector("alter")?.textContent ?? 0);
}

/** x 표(막고 치는 소리)의 프렛 자리에 넣는 번호: 그림에서 "×" 로 바꾼다 (Verovio 는 TAB 에 x 를 그리지 못함) */
export const TAP_FRET = 99;
export function drawTaps(svg: string): string {
  // 빠르기표 "♩ = 99" 의 99 는 그대로 ('가을의 전설'이 "♩ = ×" 로 보였음): 바로 앞 묶음이 tempo 면 건너뜀
  let last = "";
  return svg.replace(new RegExp(`<g [^>]*class="([^"]+)"|>${TAP_FRET}</tspan>`, "g"), (m, cls?: string) => {
    if (cls !== undefined) {
      last = cls;
      return m;
    }
    return last === "tempo" ? m : ">×</tspan>";
  });
}

type Pos = { string: number; fret: number };   // string: 1 = 가장 높은 줄

/** 한 순간의 음들(높은 음부터)에 줄·프렛 배정. hand = 지금 손 위치(프렛). 못 치는 음은 옥타브를 옮겨 맞춘다. */
function place(pitches: number[], inst: Instrument, hand: number): Pos[] {
  const n = inst.strings.length;
  const lo = Math.min(...inst.strings);
  const hi = Math.max(...inst.strings) + inst.frets;
  const fold = (p: number) => {
    while (p < lo) p += 12;
    while (p > hi) p -= 12;
    return p;
  };
  const ps = pitches.map(fold).slice(0, n);
  const options = ps.map((p) =>
    inst.strings.map((s, i) => ({ string: i + 1, fret: p - s })).filter((o) => o.fret >= 0 && o.fret <= inst.frets),
  );
  let best: Pos[] | null = null;
  let bestCost = Infinity;
  const used = new Set<number>();
  const cur: Pos[] = [];
  const walk = (k: number) => {
    if (k === ps.length) {
      const fretted = cur.filter((c) => c.fret > 0).map((c) => c.fret);
      const span = fretted.length ? Math.max(...fretted) - Math.min(...fretted) : 0;
      if (span > 4) return;
      const center = fretted.length ? (Math.max(...fretted) + Math.min(...fretted)) / 2 : hand;
      const cost =
        cur.reduce((a, c) => a + (c.fret === 0 ? 0 : 1 + c.fret * 0.15), 0) + span * 0.5 + Math.abs(center - hand) * 0.6;
      if (cost < bestCost) {
        bestCost = cost;
        best = cur.map((c) => ({ ...c }));
      }
      return;
    }
    for (const o of options[k]) {
      if (used.has(o.string)) continue;
      // 높은 음일수록 높은 줄(번호가 작은 줄)에: 줄이 엇갈리지 않게
      if (k > 0 && o.string <= cur[k - 1].string) continue;
      used.add(o.string);
      cur.push(o);
      walk(k + 1);
      cur.pop();
      used.delete(o.string);
    }
  };
  walk(0);
  if (best) return best;
  // 동시에 못 잡으면(줄 부족·너무 벌어짐) 음마다 가장 낮은 프렛
  return ps.map((p) => {
    const o = inst.strings.map((s, i) => ({ string: i + 1, fret: p - s })).filter((x) => x.fret >= 0).sort((a, b) => a.fret - b.fret)[0];
    return o ?? { string: n, fret: 0 };
  });
}

function setPitch(note: Element, midi: number) {
  const p = note.querySelector(":scope > pitch");
  if (!p) return;
  const doc = note.ownerDocument;
  const pc = ((midi % 12) + 12) % 12;
  const step = p.querySelector("step");
  const oct = p.querySelector("octave");
  if (step) step.textContent = NAMES[pc];
  if (oct) oct.textContent = String(Math.floor(midi / 12) - 1);
  let alter = p.querySelector("alter");
  if (ALTER[pc]) {
    if (!alter) {
      alter = doc.createElement("alter");
      step?.after(alter);
    }
    alter.textContent = "1";
  } else alter?.remove();
}

/** <part> 하나를 TAB 보표로 바꾼다 (제자리) */
function toTab(part: Element, inst: Instrument) {
  const doc = part.ownerDocument;
  const n = inst.strings.length;
  // 보표 모양: 줄 수, 조율, TAB 음자리표. 박자표는 두고 조표·셈여림 등 오선용 표시는 뺀다
  part.querySelectorAll("attributes").forEach((attr) => {
    attr.querySelectorAll(":scope > key").forEach((k) => k.remove());
    const clefs = attr.querySelectorAll(":scope > clef");
    if (clefs.length || attr.querySelector(":scope > divisions")) {
      clefs.forEach((c) => c.remove());
      const clef = doc.createElement("clef");
      clef.innerHTML = "<sign>TAB</sign><line>5</line>";
      const details = doc.createElement("staff-details");
      const tunings = [...inst.strings]
        .reverse()
        .map((m, i) => `<staff-tuning line="${i + 1}"><tuning-step>${NAMES[m % 12]}</tuning-step>${ALTER[m % 12] ? "<tuning-alter>1</tuning-alter>" : ""}<tuning-octave>${Math.floor(m / 12) - 1}</tuning-octave></staff-tuning>`)
        .join("");
      details.innerHTML = `<staff-lines>${n}</staff-lines>${tunings}`;
      // MusicXML 순서: divisions key time staves part-symbol instruments clef staff-details transpose ...
      const after = attr.querySelector(":scope > transpose, :scope > directive, :scope > measure-style");
      if (after) {
        attr.insertBefore(clef, after);
        attr.insertBefore(details, after);
      } else {
        attr.append(clef, details);
      }
    }
  });
  part.querySelectorAll("transpose").forEach((t) => t.remove());
  // 같은 순간의 음 묶음(<chord/> 로 이어진 음)마다 줄·프렛
  let hand = 2;
  part.querySelectorAll("measure").forEach((measure) => {
    const notes = Array.from(measure.querySelectorAll(":scope > note"));
    for (let i = 0; i < notes.length; i++) {
      if (notes[i].querySelector(":scope > rest") || !notes[i].querySelector(":scope > pitch")) continue;
      const group = [notes[i]];
      while (i + 1 < notes.length && notes[i + 1].querySelector(":scope > chord")) group.push(notes[++i]);
      const isTap = (el: Element) => el.querySelector(":scope > notehead")?.textContent?.trim() === "x";
      const withPitch = group.filter((el) => !isTap(el)).map((el) => ({ el, midi: midiOf(el) })).filter((x): x is { el: Element; midi: number } => x.midi !== null);
      withPitch.sort((a, b) => b.midi - a.midi);
      const pos = place(withPitch.map((x) => x.midi), inst, hand);
      const frets = pos.filter((p) => p.fret > 0).map((p) => p.fret);
      if (frets.length) hand = (Math.max(...frets) + Math.min(...frets)) / 2;
      withPitch.forEach((x, k) => {
        const pp = pos[k];
        if (!pp) {
          x.el.remove();   // 줄보다 음이 많으면 남는 낮은 음은 뺀다
          return;
        }
        setPitch(x.el, inst.strings[pp.string - 1] + pp.fret);   // 옥타브를 옮긴 음이면 그 음으로
        x.el.querySelectorAll(":scope > stem, :scope > beam, :scope > accidental").forEach((e) => e.remove());
        let notations = x.el.querySelector(":scope > notations");
        if (!notations) {
          notations = doc.createElement("notations");
          x.el.append(notations);
        }
        notations.querySelectorAll("technical").forEach((t) => t.remove());
        const tech = doc.createElement("technical");
        tech.innerHTML = `<string>${pp.string}</string><fret>${pp.fret}</fret>`;
        notations.append(tech);
      });
      // 첫 음이 빠졌으면 다음 음의 <chord/> 를 떼어 묶음 머리로
      const used = new Set(pos.slice(0, withPitch.length).map((p) => p.string));
      for (const el of group.filter(isTap)) {
        const free = [3, 4, 2, 5, 1, 6].find((s) => s <= n && !used.has(s));
        if (!free) {
          el.remove();
          continue;
        }
        used.add(free);
        el.querySelectorAll(":scope > stem, :scope > beam, :scope > accidental, :scope > notations").forEach((e) => e.remove());
        const notations = doc.createElement("notations");
        notations.innerHTML = `<technical><string>${free}</string><fret>${TAP_FRET}</fret></technical>`;
        el.append(notations);
      }
      const left = group.filter((el) => el.isConnected);
      if (left.length && left[0].querySelector(":scope > chord")) left[0].querySelector(":scope > chord")?.remove();
    }
  });
  // 셈여림·글자 지시는 TAB 에서 빼고 코드 이름(harmony)은 남긴다
  part.querySelectorAll("direction").forEach((d) => {
    if (!d.querySelector("metronome")) d.remove();
  });
}

/**
 * 보기 방식에 맞게 MusicXML 을 바꾼다.
 * tab: 줄 악기 파트를 TAB 으로. both: 줄 악기 파트 바로 아래에 TAB 보표를 하나 더(소리는 원래 파트만).
 */
export function applyTabMode(xml: string, mode: TabMode, tuning: Tuning = "standard"): string {
  if (mode === "staff") return xml;
  const doc = new DOMParser().parseFromString(xml, "application/xml");
  const parts = Array.from(doc.querySelectorAll("part-list > score-part"));
  for (const sp of parts) {
    const id = sp.getAttribute("id") ?? "";
    const name = sp.querySelector("part-name")?.textContent?.trim() ?? "";
    const found = fretted(name);
    const inst = found === GUITAR && tuning !== "standard" ? { ...GUITAR, strings: [...TUNINGS[tuning].strings] } : found;
    const part = Array.from(doc.querySelectorAll("score-partwise > part")).find((p) => p.getAttribute("id") === id);
    if (!inst || !part) continue;
    if (mode === "tab") {
      toTab(part, inst);
      continue;
    }
    // both: 파트를 복사해 TAB 으로 만들고 원래 파트 바로 뒤에 둔다. 복사본은 소리를 내지 않게 음량 0
    const tabId = `${id}-tab`;
    const sp2 = sp.cloneNode(true) as Element;
    sp2.setAttribute("id", tabId);
    const nm = sp2.querySelector("part-name");
    if (nm) nm.textContent = "TAB";
    const ab = sp2.querySelector("part-abbreviation");
    if (ab) ab.textContent = "TAB";
    sp2.querySelectorAll("[id]").forEach((el) => el.setAttribute("id", `${el.getAttribute("id")}-tab`));
    sp2.querySelectorAll("midi-instrument").forEach((mi) => {
      mi.setAttribute("id", `${mi.getAttribute("id")}-tab`);
      let vol = mi.querySelector("volume");
      if (!vol) {
        vol = doc.createElement("volume");
        mi.append(vol);
      }
      vol.textContent = "0";
    });
    sp.after(sp2);
    const part2 = part.cloneNode(true) as Element;
    part2.setAttribute("id", tabId);
    part2.querySelectorAll("instrument").forEach((el) => el.setAttribute("id", `${el.getAttribute("id")}-tab`));
    part2.querySelectorAll("harmony, lyric").forEach((el) => el.remove());   // 코드 이름·가사는 위 오선보에만
    part2.querySelectorAll("sound, direction").forEach((el) => el.remove());   // 빠르기 표시도 위 오선보에만
    part.after(part2);
    toTab(part2, inst);
  }
  return new XMLSerializer().serializeToString(doc);
}
