/** 사이트 공통 정보 — 메타 태그·OG·JSON-LD(1-8)와 화면 문구가 모두 여기서 읽는다. */
export const site = {
  name: "소리악보",
  nameEn: "Sori Score",
  tagline: "음원을 올리면 악보가 됩니다",
  description:
    "음원·동영상이나 악보 사진을 올리면 들리는 악기 그대로 총보로 채보하고(가사 사진을 올리면 가사도), 대화로 원하는 악기 편성(피아노·현악·관악·기타 등 18가지 악기)으로 편곡해 MusicXML·MIDI·PDF로 내려받는 웹사이트.",
  keywords: ["음원 악보 변환", "자동 채보", "악보 편곡", "피아노 악보", "합주 편곡", "기타 채보", "MusicXML"],
  url: process.env.NEXT_PUBLIC_SITE_URL ?? "http://localhost:3000",
  locale: "ko_KR",
} as const;

/** 개인정보처리방침·이용약관(/privacy, /terms)에 쓰는 운영자 정보 */
export const operator = {
  name: "와바컴", // 개인사업자
  representative: "문인성",
  businessNumber: "", // 사업자등록번호 — 유료화 때 사이트 아래 사업자 정보에 표시
  email: "m3n89t@gmail.com",
  effectiveDate: "2026년 12월 15일",
} as const;

/** 편성·난이도 선택지 (API 의 arrangement / instrument / level 값과 1:1) */
export const ARRANGEMENTS = [
  { value: "score", label: "총보", hint: "보컬·기타·베이스·드럼을 한 악보에" },
  { value: "duet", label: "기타 2중주", hint: "멜로디 + 반주" },
  { value: "trio", label: "기타 3중주", hint: "멜로디 + 반주 + 베이스" },
  { value: "quartet", label: "기타 4중주", hint: "멜로디 + 화음 선율 + 반주 + 베이스" },
  { value: "custom", label: "자유 편성", hint: "역할마다 원하는 악기 (2-3)" },
] as const;

/** 자유 편성(2-3) — engine/orchestrate.py 의 ROLES·CATALOG 와 같은 값 */
export const ROLES = { melody: "멜로디", harmony: "화음 선율", accomp: "반주", bass: "베이스" } as const;
export const ORCH_INSTRUMENTS = {
  piano: "피아노",
  guitar: "기타",
  classical: "클래식기타",
  ukulele: "우쿨렐레",
  gayageum: "가야금",
  violin: "바이올린",
  viola: "비올라",
  cello: "첼로",
  contrabass: "콘트라베이스",
  bass_guitar: "베이스기타",
  flute: "플루트",
  oboe: "오보에",
  clarinet: "클라리넷",
  alto_sax: "알토색소폰",
  tenor_sax: "테너색소폰",
  trumpet: "트럼펫",
  horn: "호른",
  trombone: "트롬본",
  bassoon: "바순",
} as const;
export type Role = keyof typeof ROLES;
export type OrchInstrument = keyof typeof ORCH_INSTRUMENTS;
/** 반주법 (engine/accomp.py). auto = 곡에 맞춰 고름 */
export type AccompStyle = "auto" | "strum" | "arpeggio" | "block" | "boomchick";
export const ACCOMP_STYLES: Record<AccompStyle, string> = {
  auto: "곡에 맞춰 자동",
  strum: "스트로크",
  arpeggio: "아르페지오",
  block: "길게 누르는 코드",
  boomchick: "쿵짝",
};
export type PartSpec = { role: Role; instrument: OrchInstrument; style?: AccompStyle };

export function describeParts(parts: PartSpec[]): string {
  // 줄 악기 한 대(선율 + 반주가 같은 악기): 엔진이 보표 하나로 쓴다 (engine/orchestrate.py one_player)
  const [a, b] = parts;
  if (parts.length === 2 && a.instrument === b.instrument && ["guitar", "classical", "ukulele"].includes(a.instrument)
    && new Set(parts.map((p) => p.role)).size === 2 && parts.every((p) => p.role === "melody" || p.role === "accomp")) {
    return `${ORCH_INSTRUMENTS[a.instrument]} 한 대`;
  }
  return parts
    .map((p) => `${ROLES[p.role]} ${ORCH_INSTRUMENTS[p.instrument]}${p.style && p.style !== "auto" ? `(${ACCOMP_STYLES[p.style]})` : ""}`)
    .join(" · ");
}
export const INSTRUMENTS = [
  { value: "guitar", label: "기타" },
  { value: "classical", label: "클래식기타" },
] as const;
export const LEVELS = [
  // 쉬운 쪽으로 차례대로 (engine/levels.py, 슬라이더 순서)
  { value: "faithful", label: "원곡 충실", hint: "들린 음을 모두 적어요 (16분음표까지)" },
  { value: "medium", label: "중급", hint: "선율은 그대로, 반주·베이스·드럼은 8분음표로 · 화음은 4음(피아노는 한 손 3음)까지" },
  { value: "easy", label: "쉬운 버전", hint: "8분음표까지 · 기타는 7프렛 안 · 노래 반주는 코드로 쉽게 다시 써요" },
  { value: "beginner", label: "입문", hint: "선율은 한 음씩 · 반 마디에 화음 하나(3음) · 베이스는 반 마디에 한 음 · 드럼은 4분음표" },
] as const;

export type Arrangement = (typeof ARRANGEMENTS)[number]["value"];
export type Instrument = (typeof INSTRUMENTS)[number]["value"];
export type Level = (typeof LEVELS)[number]["value"];

/** 업로드 제한 (변환 서버와 같은 값) */
export const UPLOAD_LIMITS = {
  maxBytes: 300 * 1024 * 1024,
  maxSeconds: 10 * 60, // 한 번에 채보하는 길이
  maxFileSeconds: 30 * 60, // 단계별 화면에서 10분 이하 구간을 고르면 파일은 30분까지 (engine/modal_app.py MAX_FILE_SECONDS)
  // 휴대폰 녹음(.aac·.ogg·.opus·.3gp·.webm)과 무손실(.flac)도 받는다. ffmpeg 가 소리로 바꾼다.
  accept: [".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".mp4", ".mov", ".webm", ".3gp"],
  // <input accept> 용. 안드로이드·iOS 파일 선택창은 확장자만 주면 파일을 못 고르는 경우가 있어 MIME 도 함께 준다.
  acceptAttr: ["audio/*", "video/*"],
  // 악보 파일 (3-4): 음원 대신 악보를 올리면 바로 편곡 재료가 된다 (engine/sheet_import.py)
  scoreAccept: [".musicxml", ".xml", ".mxl", ".mid", ".midi", ".gp5"],
  maxPages: 8, // 악보 사진 한 곡당 장수 (변환 서버 MAX_PAGES)
} as const;

export function isScoreFile(name: string): boolean {
  const ext = `.${name.split(".").pop()?.toLowerCase() ?? ""}`;
  return (UPLOAD_LIMITS.scoreAccept as readonly string[]).includes(ext);
}

/** 링크 채보 (2-4). 변환 서버(engine/modal_app.py LINK_HOSTS)와 같은 목록 */
export const LINK_HOSTS = [
  "youtube.com", "youtu.be", "youtube-nocookie.com", "vimeo.com", "soundcloud.com",
  "drive.google.com", "dropbox.com", "dl.dropboxusercontent.com",
] as const;

/** 글에서 첫 번째 변환 가능한 링크를 찾는다 (없으면 null) */
export function findMediaLink(text: string): string | null {
  const m = text.match(/https?:\/\/[^\s<>"']+/g);
  if (!m) return null;
  for (const raw of m) {
    const url = raw.replace(/[),.;!?]+$/, "");
    try {
      const u = new URL(url);
      if (u.protocol !== "https:") continue;
      const host = u.hostname.toLowerCase();
      if (LINK_HOSTS.some((h) => host === h || host.endsWith("." + h))) return url;
      const ext = u.pathname.toLowerCase().match(/\.[a-z0-9]+$/)?.[0] ?? "";
      if ((UPLOAD_LIMITS.accept as readonly string[]).includes(ext)) return url;
    } catch {
      /* 주소가 아니면 건너뜀 */
    }
  }
  return null;
}

export function isYouTubeLink(url: string): boolean {
  try {
    const host = new URL(url).hostname.toLowerCase();
    return ["youtube.com", "youtu.be", "youtube-nocookie.com"].some((h) => host === h || host.endsWith("." + h));
  } catch {
    return false;
  }
}

/** 링크 채보 안내 문구 (PRD "유튜브 링크 안내 문구"). 처음 링크를 붙일 때 확인받고, 소개 페이지에도 둔다 */
export const LINK_NOTICE = {
  title: "링크 채보는 개인 연습·학습을 돕기 위한 기능입니다.",
  items: [
    "본인이 직접 올린 영상이거나, 권리자에게 이용 허락을 받은 영상만 변환해 주세요.",
    "만든 악보를 판매·배포하거나 공개 게시하려면 원곡 권리자의 허락이 필요합니다.",
    "링크에서 받은 영상과 음원은 보관하지 않습니다. 변환에 쓴 소리는 작업이 끝나면 지우고, 완성된 악보는 이용자가 지울 때까지 보관합니다.",
    "권리자의 요청이 있으면 해당 결과를 즉시 삭제합니다.",
  ],
} as const;

