/**
 * 악보를 글로 (3-3): 변환 서버의 parts.json(역할별 음표·코드) → "12마디: 박1 C4 4분 …" 형식.
 * AI 가 음악을 듣지 못하므로, 대화에서 "12마디 멜로디 두 번째 음"을 고칠 때 이 글을 읽고 정확히 가리킨다.
 */
export type PartsJson = {
  tpb: number;
  measure: number;
  /** 곡 중간 박자표가 바뀌면 마디 시작 틱 목록 (없으면 모든 마디가 measure 길이) */
  bars?: number[];
  tempo: number;
  meter?: string; // "6/8": 셋으로 나뉘는 박 (마디 틱만 보면 3/4)
  parts: Record<string, [number, number, number[]][]>;
  chords: [number, number, string][];
  key: string;
  transpose?: number; // 곡 전체를 옮긴 반음 수 (원음보다 높으면 +)
  sounding?: Record<string, number>; // 적힌 높이보다 소리가 다른 역할 (남자 노래 높은음자리표 아래 8: melody -12)
};

export const ROLE_KO: Record<string, string> = {
  melody: "멜로디",
  accomp: "반주",
  piano: "피아노",
  bass: "베이스",
  harmony: "화음 선율",
  drums: "드럼",
};

const NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"];
const DRUM: Record<number, string> = {
  35: "킥", 36: "킥", 37: "림샷", 38: "스네어", 39: "손뼉", 40: "스네어", 41: "탐", 42: "하이햇", 43: "탐", 44: "하이햇(발)", 45: "탐",
  46: "하이햇(열림)", 47: "탐", 48: "탐", 49: "크래시", 50: "탐", 51: "라이드", 52: "크래시", 53: "라이드", 54: "탬버린", 55: "크래시",
  56: "카우벨", 57: "크래시", 59: "라이드",
};

export function noteName(p: number): string {
  return `${NAMES[((p % 12) + 12) % 12]}${Math.floor(p / 12) - 1}`;
}

function durName(ticks: number, tpb: number): string {
  const q = ticks / tpb;
  const table: [number, string][] = [
    [4, "온음표"], [3, "점2분"], [2, "2분"], [1.5, "점4분"], [1, "4분"], [0.75, "점8분"], [0.5, "8분"], [0.25, "16분"],
  ];
  const hit = table.find(([v]) => Math.abs(v - q) < 0.01);
  return hit ? hit[1] : `${q.toFixed(2)}박`;
}

/** 한 파트의 bar~barEnd 마디를 글로. 마디 번호는 악보에 보이는 번호(1부터). */
export function describeBars(data: PartsJson, part: string, bar: number, barEnd: number): string {
  const roles = Object.keys(data.parts);
  const match = part === "all" ? roles.filter((r) => data.parts[r].length) : roles.filter((r) => r === part || r.startsWith(`${part} `));
  if (match.length === 0) {
    return `이 악보에 ${ROLE_KO[part] ?? part} 파트가 없습니다. 있는 파트: ${roles.map((r) => ROLE_KO[r.split(" ")[0]] ?? r).join(", ")}`;
  }
  const M = data.measure;
  const beats = M / data.tpb;
  const lines: string[] = [];
  const last = Math.max(0, ...Object.values(data.parts).flat().map(([t, l]) => t + l));
  const starts = data.bars;
  /** b 마디(1부터)의 시작 틱 */
  const barStart = (b: number): number => {
    if (!starts || starts.length === 0) return (b - 1) * M;
    if (b - 1 < starts.length) return starts[b - 1];
    return starts[starts.length - 1] + (b - starts.length) * M;
  };
  const lastBar = starts && starts.length
    ? Math.max(1, starts.filter((s) => s < last).length)
    : Math.ceil(last / M);
  const hi = Math.min(barEnd, lastBar);
  if (bar > lastBar) return `이 악보는 ${lastBar}마디까지입니다.`;
  for (const role of match) {
    const ev = data.parts[role];
    if (match.length > 1) lines.push(`[${ROLE_KO[role.split(" ")[0]] ?? role}${role.includes(" ") ? ` ${role.split(" ")[1]}` : ""}]`);
    for (let b = bar; b <= hi; b++) {
      const lo = barStart(b);
      const hiTick = barStart(b + 1);
      const inBar = ev.filter(([t]) => t >= lo && t < hiTick);
      const chords = data.chords.filter(([t]) => t >= lo && t < hiTick).map(([t, , name]) => `${name}@박${(t - lo) / data.tpb + 1}`);
      const chordTxt = chords.length ? ` (코드 ${chords.join(" ")})` : "";
      if (inBar.length === 0) {
        lines.push(`${b}마디${chordTxt}: 쉼`);
        continue;
      }
      const notes = inBar.map(([t, l, ps], i) => {
        const beat = (t - lo) / data.tpb + 1;
        const name = role.startsWith("drums")
          ? ps.map((p) => DRUM[p] ?? String(p)).join("+")
          : ps.length > 1
            ? `[${ps.map(noteName).join(" ")}]`
            : noteName(ps[0]);
        return `${i + 1}:박${Number.isInteger(beat) ? beat : beat.toFixed(2)} ${name} ${durName(l, data.tpb)}`;
      });
      const barBeats = (hiTick - lo) / data.tpb;
      const meterTxt = barBeats !== beats ? ` [${barBeats}/4]` : "";
      lines.push(`${b}마디${meterTxt}${chordTxt}: ${notes.join(", ")}`);
    }
  }
  lines.push(`(${data.meter ? `${data.meter} 박자(박 번호는 4분음표 기준, 큰 박은 박1·박2.5)` : `${beats}/4 박자`}, ♩=${data.tempo}, ${data.key}. 번호 n: 은 그 마디 안 n번째 음 = set_pitch/delete_note 의 index)`);
  return lines.join("\n");
}

/** 곡 전체 짜임: 마디마다 코드와 파트별 음 수, 앞에 나온 마디와 선율·코드가 거의 같으면 "=n". 후렴·간주를 찾을 때 읽는다 */
export function describeOutline(data: PartsJson, starts: number[]): string {
  const roles = Object.keys(data.parts).filter((r) => data.parts[r].length);
  const lead = roles.find((r) => r === "melody") ?? roles.find((r) => !r.startsWith("drums")) ?? roles[0];
  const total = starts.length - 1;
  const prints: Set<string>[] = [];
  const lines: string[] = [];
  for (let b = 1; b <= total; b++) {
    const lo = starts[b - 1];
    const hi = starts[b];
    const inBar = (r: string) => data.parts[r].filter(([t]) => t >= lo && t < hi);
    const chords = data.chords.filter(([t, l]) => t < hi && t + l > lo).map(([, , n]) => n).filter((n, i, a) => n !== a[i - 1]);
    const print = new Set(inBar(lead).flatMap(([t, , ps]) => [`${Math.round((t - lo) / (data.tpb / 4))}:${Math.max(...ps) % 12}`]));
    const same = print.size < 2 ? -1 : prints.findIndex((p) => [...print].filter((x) => p.has(x)).length / new Set([...p, ...print]).size >= 0.7);
    prints.push(print);
    lines.push(`${b}${same >= 0 ? `=${same + 1}` : ""} ${chords.join(" ") || "-"} | ${roles.map((r) => inBar(r).length).join(" ")}`);
  }
  return [
    `모두 ${total}마디, ${data.meter ?? `${data.measure / data.tpb}/4`} 박자, ♩=${data.tempo}, ${data.key}.`,
    `한 줄 = "마디 코드 | 파트별 음 수(${roles.join(" ")})". "17=1" 은 17마디 선율이 1마디와 거의 같다는 뜻(되풀이).`,
    ...lines,
  ].join("\n");
}
