/**
 * 악보를 글로 (3-3): 변환 서버의 parts.json(역할별 음표·코드) → "12마디: 박1 C4 4분 …" 형식.
 * AI 가 음악을 듣지 못하므로, 대화에서 "12마디 멜로디 두 번째 음"을 고칠 때 이 글을 읽고 정확히 가리킨다.
 */
export type PartsJson = {
  tpb: number;
  measure: number;
  tempo: number;
  parts: Record<string, [number, number, number[]][]>;
  chords: [number, number, string][];
  key: string;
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
const DRUM: Record<number, string> = { 36: "킥", 38: "스네어", 42: "하이햇" };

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
  const match = roles.filter((r) => r === part || r.startsWith(`${part} `));
  if (match.length === 0) {
    return `이 악보에 ${ROLE_KO[part] ?? part} 파트가 없습니다. 있는 파트: ${roles.map((r) => ROLE_KO[r.split(" ")[0]] ?? r).join(", ")}`;
  }
  const M = data.measure;
  const beats = M / data.tpb;
  const lines: string[] = [];
  const last = Math.max(0, ...Object.values(data.parts).flat().map(([t, l]) => t + l));
  const lastBar = Math.ceil(last / M);
  const hi = Math.min(barEnd, lastBar);
  if (bar > lastBar) return `이 악보는 ${lastBar}마디까지입니다.`;
  for (const role of match) {
    const ev = data.parts[role];
    if (match.length > 1) lines.push(`[${ROLE_KO[role.split(" ")[0]] ?? role}${role.includes(" ") ? ` ${role.split(" ")[1]}` : ""}]`);
    for (let b = bar; b <= hi; b++) {
      const lo = (b - 1) * M;
      const inBar = ev.filter(([t]) => t >= lo && t < lo + M);
      const chords = data.chords.filter(([t]) => t >= lo && t < lo + M).map(([t, , name]) => `${name}@박${(t - lo) / data.tpb + 1}`);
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
      lines.push(`${b}마디${chordTxt}: ${notes.join(", ")}`);
    }
  }
  lines.push(`(${beats}/4 박자, ♩=${data.tempo}, ${data.key}. 번호 n: 은 그 마디 안 n번째 음 = set_pitch/delete_note 의 index)`);
  return lines.join("\n");
}
