/**
 * 단계별로 악보 만들기 (송스크립션식 고르기 화면, 2026-12-22). AI 대화 없이 버튼으로 편성·난이도를 정해 바로 변환을 시작한다.
 * 편성 규칙은 대화의 안내문(app/api/chat/route.ts "한 악기 독주 편곡")과 같게 둔다 — 한쪽을 바꾸면 다른 쪽도 볼 것.
 */
import type { StartInput } from "./chat";
import type { PartSpec } from "./site";

export type Choice =
  | { kind: "score" } // 들리는 악기 모두 (총보)
  | { kind: "solo"; instrument: SoloInstrument; count: number }; // 한 악기 (기타·클래식기타는 2~4대 중주도)

export type Method = "faithful" | "medium" | "easy" | "beginner" | "video";
/** 방식 카드 둘(들리는 그대로 / 초보도 칠 수 있게)과 세부 난이도 슬라이더: 중급은 앞 카드, 입문은 뒤 카드에 묶인다 */
export const cardOf = (m: Method): Method => (m === "medium" ? "faithful" : m === "beginner" ? "easy" : m);

type Family = "piano" | "fretted" | "melodic";
export type SoloInstrument =
  | "piano" | "guitar" | "classical" | "ukulele" | "gayageum"
  | "violin" | "viola" | "cello" | "flute" | "oboe" | "clarinet" | "alto_sax" | "tenor_sax" | "trumpet" | "horn" | "trombone" | "bassoon";

/** 고를 수 있는 악기. main = 처음부터 보이는 것. 베이스기타·콘트라베이스 독주는 엔진이 받지 않는다(선율·반주가 있어야 함) */
export const INSTRUMENTS: { id: SoloInstrument; label: string; icon: string; family: Family; main?: boolean }[] = [
  { id: "piano", label: "피아노", icon: "🎹", family: "piano", main: true },
  { id: "guitar", label: "기타", icon: "🎸", family: "fretted", main: true },
  { id: "classical", label: "클래식기타", icon: "🎸", family: "fretted", main: true },
  { id: "ukulele", label: "우쿨렐레", icon: "🪕", family: "fretted", main: true },
  { id: "violin", label: "바이올린", icon: "🎻", family: "melodic", main: true },
  { id: "cello", label: "첼로", icon: "🎻", family: "melodic", main: true },
  { id: "flute", label: "플루트", icon: "🪈", family: "melodic", main: true },
  { id: "clarinet", label: "클라리넷", icon: "🎵", family: "melodic", main: true },
  { id: "alto_sax", label: "알토 색소폰", icon: "🎷", family: "melodic", main: true },
  { id: "tenor_sax", label: "테너 색소폰", icon: "🎷", family: "melodic", main: true },
  { id: "trumpet", label: "트럼펫", icon: "🎺", family: "melodic", main: true },
  { id: "gayageum", label: "가야금", icon: "🪕", family: "fretted", main: true },
  { id: "viola", label: "비올라", icon: "🎻", family: "melodic" },
  { id: "oboe", label: "오보에", icon: "🎵", family: "melodic" },
  { id: "horn", label: "호른", icon: "📯", family: "melodic" },
  { id: "trombone", label: "트롬본", icon: "🎺", family: "melodic" },
  { id: "bassoon", label: "바순", icon: "🎵", family: "melodic" },
];

export function instrumentOf(id: SoloInstrument) {
  return INSTRUMENTS.find((i) => i.id === id)!;
}

/** 여러 대로 나눠 칠 수 있는 악기 (기타 중주: 들린 기타 음을 높이 순서로 나눔, voices.py) */
export function hasCount(id: SoloInstrument): boolean {
  return id === "guitar" || id === "classical";
}

const COUNT_ARR = { 2: "duet", 3: "trio", 4: "quartet" } as const;
const part = (role: PartSpec["role"], instrument: PartSpec["instrument"]): PartSpec => ({ role, instrument, style: "auto" });

/** 고른 것 → 변환 요청 값 (start_transcription 과 같은 모양) */
export function toStart(
  c: Choice,
  method: Method,
  opts: { title: string; link?: string; guitarSolo?: boolean; withPiano?: boolean },
): StartInput {
  const base: StartInput = {
    arrangement: "score", instrument: "guitar", level: method === "video" ? "faithful" : method, title: opts.title,
    parts: [], chord_sheet: [], lyrics_sheet: "", source_url: opts.link ?? "", sources: [],
    from_video_score: method === "video", from_sheet: false,
  };
  if (c.kind === "score") return base;
  const fam = instrumentOf(c.instrument).family;
  const solo = opts.guitarSolo && (c.instrument === "guitar" || c.instrument === "classical");
  const sources: StartInput["sources"] = solo ? ["guitar"] : [];
  if (hasCount(c.instrument) && c.count >= 2) {
    const n = Math.min(4, c.count) as 2 | 3 | 4;
    return { ...base, arrangement: COUNT_ARR[n], instrument: c.instrument as "guitar" | "classical", sources };
  }
  const ins = c.instrument as PartSpec["instrument"];
  const parts =
    fam === "piano"
      ? [part("melody", "piano"), part("accomp", "piano"), part("bass", "piano")]
      : fam === "fretted"
        ? [part("melody", ins), part("accomp", ins)]
        : opts.withPiano
          ? [part("melody", ins), part("accomp", "piano"), part("bass", "piano")]
          : [part("melody", ins)];
  return { ...base, arrangement: "custom", parts, sources };
}

/** 고른 악기를 사람 말로 ("클래식기타 3대", "바이올린 + 피아노 반주") */
export function choiceLabel(c: Choice, withPiano = false): string {
  if (c.kind === "score") return "들리는 악기 모두 (총보)";
  const name = instrumentOf(c.instrument).label;
  if (hasCount(c.instrument) && c.count >= 2) return `${name} ${c.count}대`;
  if (withPiano && instrumentOf(c.instrument).family === "melodic") return `${name} + 피아노 반주`;
  return `${name} 한 대`;
}

/** 방식 고르기의 설명 (악기에 따라 다르다). 엔진이 실제로 하는 일만 적는다 */
export function methodText(c: Choice, m: Method): { title: string; body: string; hint: string } {
  if (m === "video") {
    return {
      title: "영상 속 악보 그대로",
      body: "화면의 악보를 읽어요. 총보에서는 읽힌 보표와 리듬을 유지하고, 다른 편성은 선택한 악기에 맞게 옮겨요.",
      hint: "인식 오류가 있을 수 있어 원본과 확인해 주세요. 악보가 또렷한 영상에 맞으며 영상 전체를 읽어요.",
    };
  }
  if (m === "medium" || m === "beginner") {
    const t = methodText(c, cardOf(m));
    return m === "medium"
      ? { ...t, title: `${t.title} · 중급`, body: `${t.body} 반주·베이스·드럼은 8분음표로, 화음은 4음까지 줄여요.` }
      : { ...t, title: `${t.title} · 입문`, body: `${t.body} 선율은 한 음씩, 반주는 반 마디에 화음 하나로 더 줄여요.` };
  }
  const easy = m === "easy";
  if (c.kind === "score") {
    return easy
      ? { title: "초보도 칠 수 있게", body: "리듬을 8분음표까지로 줄이고, 기타 반주는 코드에 맞춰 쉽게 다시 써요.", hint: "처음 쳐 보는 곡, 연습용으로 잘 맞아요." }
      : { title: "들리는 그대로", body: "곡에서 들리는 노래·피아노·기타·베이스·드럼을 파트마다 따로, 연주된 그대로 적어요.", hint: "원곡과 똑같이 치고 싶을 때 잘 맞아요." };
  }
  const name = instrumentOf(c.instrument).label;
  const fam = instrumentOf(c.instrument).family;
  const many = hasCount(c.instrument) && c.count >= 2;
  if (easy) {
    if (fam === "piano") return { title: "초보도 칠 수 있게", body: "오른손은 선율 하나, 왼손은 두 음까지로 줄여요.", hint: "녹음에 피아노가 없어도 돼요. 어떤 곡이든 피아노로 칠 수 있게 만들어요." };
    if (many) return { title: "초보도 칠 수 있게", body: `1번 ${name}는 선율, 나머지는 화음과 쉬운 반주로 나눠요.`, hint: "녹음에 기타가 없어도 돼요." };
    if (fam === "fretted") return { title: "초보도 칠 수 있게", body: "선율과 쉬운 코드 반주로 다시 써요.", hint: `녹음에 ${name}가 없어도 돼요. 어떤 곡이든 ${name}로 칠 수 있게 만들어요.` };
    return { title: "초보도 칠 수 있게", body: "노래(주선율)를 리듬을 쉽게 줄여 적어요.", hint: `녹음에 ${name}가 없어도 돼요.` };
  }
  if (fam === "piano") return { title: "들리는 그대로", body: "원곡에서 들린 피아노(없으면 기타) 음을 두 손으로 나눠 적어요. 노래가 있으면 노래 선율이 오른손 맨 위에 와요.", hint: "녹음에 피아노 연주가 또렷할 때 가장 잘 맞아요." };
  if (many) return { title: "들리는 그대로", body: `원곡에서 들린 기타 음을 높이 순서로 ${c.count}대에 나누고, 비는 곳은 화성에 맞게 채워요. 노래가 있으면 1번이 노래 선율이에요.`, hint: "여러 대가 함께 친 영상을 그대로 옮길 때 잘 맞아요." };
  if (fam === "fretted") return { title: "들리는 그대로", body: `원곡에서 들린 기타 음을 그대로 적어요. 노래가 있으면 노래 선율이 맨 위에 와요.`, hint: `녹음에 기타 연주가 또렷할 때 가장 잘 맞아요.` };
  return { title: "들리는 그대로", body: "노래(주선율)를 들린 그대로 적어요.", hint: "선율 악기 연주나 노래가 또렷한 녹음에 잘 맞아요." };
}

/** 시간 표시 (m:ss) */
export function fmtTime(s: number): string {
  const t = Math.max(0, Math.round(s));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

/** "1:23", "83", "1:23.5" → 초. 못 읽으면 null */
export function parseTime(text: string): number | null {
  const m = text.trim().match(/^(?:(\d+):)?(\d+(?:\.\d+)?)$/);
  if (!m) return null;
  return (m[1] ? Number(m[1]) * 60 : 0) + Number(m[2]);
}

/** 고른 구간을 규칙(3초 이상, 10분 이하, 곡 안)에 맞게 */
export function fitClip(start: number, end: number, duration: number, maxSeconds: number, minSeconds = 3): [number, number] {
  const s = Math.min(Math.max(0, start), Math.max(0, duration - minSeconds));
  const e = Math.min(duration, Math.max(s + minSeconds, Math.min(end, s + maxSeconds)));
  return [s, e];
}

/** 걸리는 시간 어림 (GPU 로 곡 길이의 절반쯤 + 준비 1분) */
export function etaText(seconds: number | null): string {
  if (!seconds) return "약 2~4분";
  const lo = Math.max(1, Math.round((seconds * 0.4 + 40) / 60));
  return `약 ${lo}~${lo + 1}분`;
}
