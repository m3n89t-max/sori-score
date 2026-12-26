import type { Level } from "./site";
/**
 * 채팅 대화 형식 — 브라우저와 /api/chat 이 함께 쓴다.
 * 메시지는 Claude API 형식(Anthropic.Beta.BetaMessageParam) 그대로 주고받는다.
 * 그래야 tool_use / tool_result 와 thinking 블록이 바뀌지 않고 다음 요청에 다시 들어간다.
 */
import type Anthropic from "@anthropic-ai/sdk";
import type { PartSpec } from "./site";

/** 이 사이트에서 쓰는 대화 메시지: user / assistant 만, content 는 항상 블록 배열 */
export type ApiBlock = Anthropic.Beta.BetaContentBlockParam;
export type ApiMessage = { role: "user" | "assistant"; content: ApiBlock[] };
export type AssistantBlock = Anthropic.Beta.BetaContentBlock;

/** AI 가 버튼으로 물어볼 때 (ask_choices 도구) */
export type ChoicesInput = {
  question: string;
  options: { label: string; value: string }[];
};

/** AI 가 변환을 시작할 때 (start_transcription 도구) — API 의 업로드 옵션과 1:1 */
export type StartInput = {
  arrangement: "score" | "duet" | "trio" | "quartet" | "custom";
  instrument: "guitar" | "classical";
  level: Level;
  title: string;
  parts: PartSpec[]; // custom 일 때만 쓰임
  chord_sheet: string[]; // 코드 악보에서 읽은 코드 (연주 순서). 없으면 빈 목록
  lyrics_sheet: string; // 가사 악보(사진·PDF)에서 읽은 가사 (부르는 순서). 없으면 빈 문자열
  source_url: string; // 링크 채보(2-4): 사용자가 붙인 링크. 파일 첨부면 빈 문자열
  sources: "guitar"[]; // 빈 목록이면 자동 감지, ["guitar"] = 기타 솔로
  from_video_score: boolean; // 동영상 화면에 보이는 악보를 그대로 옮김 (3-9). 소리로 채보하면 false
  from_sheet: boolean; // 음원 없이 [악보] 사진·PDF 만으로 편곡 (3-4): 첨부한 악보 파일을 올린다
};

/** 악보 부분 수정 (edit_score 도구, 3-3) */
export type EditInput = {
  job_id: string;
  edits: {
    op: "set_pitch" | "delete_note" | "transpose" | "clear" | "simplify" | "set_chord" | "remove_part" | "set_tempo" | "set_style"
      | "add_note" | "set_length" | "transpose_song";
    part: "melody" | "accomp" | "piano" | "bass" | "harmony" | "drums" | "";
    bar: number;
    bar_end: number;
    index: number;
    pitch: string;
    semitones: number;
    chord: string;
    beat: number;
    tempo: number;
    length: number;
    style: "auto" | "strum" | "arpeggio" | "block" | "boomchick" | "";
    tuning: "standard" | "drop_d" | "drop_dg" | "half_down" | "drop_c" | "dadgad" | "open_g" | "open_d" | "";
    mark: "accent" | "staccato" | "tenuto" | "marcato" | "fermata" | "harmonic" | "slide" | "slur" | "hammer" | "pull" | "bend" | "bend_half" | "vibrato" | "palm_mute" | "finger1" | "finger2" | "finger3" | "finger4" | "finger5" | "clear" | "";
  }[];
};

/** 마디 단위 편곡 (arrange_bars 도구, 3-21): 화면이 lib/arrange-tools.ts 로 음을 계산해 수정으로 보낸다 */
export type ArrangeStep = {
  action: "groove" | "chord" | "pattern" | "harmony" | "transform" | "copy" | "write";
  part: string; // "melody"·"accomp 2"·copy 는 "all" 도
  from_part: string;
  bar: number;
  bar_end: number;
  to_bar: number;
  kind: string;
  beat: number;
  grid: number;
  lines: string[];
};
export type ArrangeInput = { job_id: string; undo?: boolean; steps?: Partial<ArrangeStep>[] };

/** 악보 읽기 (read_score 도구, 3-3): 한 파트(all = 모든 파트, outline = 곡 전체 짜임)의 마디 범위를 글로 받는다 */
export type ReadInput = { job_id: string; part: "melody" | "accomp" | "piano" | "bass" | "harmony" | "drums" | "all" | "outline"; bar: number; bar_end: number };

/** 고른 마디를 원음에서 다시 듣고 고치기 (relisten_bars 도구, 3-17) */
export type RelistenInput = { job_id: string; bar: number; bar_end: number };

/** 악보 패널에 보이는 곡 — 대화 요청마다 같이 보내 "이 곡"이 무엇인지 알린다 */
export type Viewing = {
  jobId: string;
  title: string;
  description: string;
  level: string;
  status: string;
  selection?: { bar: number; barEnd: number } | null; // 작업실에서 고른 마디 ("이 부분")
  parts?: string[]; // 작업실에 열린 악보의 파트 ("piano = 피아노")
};

/** AI 가 끝난 곡을 다른 편성으로 다시 편곡할 때 (rearrange 도구) */
export type RearrangeInput = {
  job_id: string;
  arrangement: "score" | "duet" | "trio" | "quartet" | "custom";
  instrument: "guitar" | "classical";
  level: Level;
  parts: PartSpec[];
  chord_sheet: string[];
  lyrics_sheet: string;
};

export type ChatResponse = { content: AssistantBlock[]; stop_reason: string | null } | { error: string };

/** AI 에 보내는 최대 메시지 수 (비용 상한). 넘으면 서버가 오래된 앞부분을 덜어 내고 대화는 이어진다 */
export const MAX_CHAT_MESSAGES = 60;
