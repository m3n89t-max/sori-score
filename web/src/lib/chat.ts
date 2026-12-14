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
  level: "faithful" | "easy";
  title: string;
  parts: PartSpec[]; // custom 일 때만 쓰임
  chord_sheet: string[]; // 코드 악보에서 읽은 코드 (연주 순서). 없으면 빈 목록
  source_url: string; // 링크 채보(2-4): 사용자가 붙인 링크. 파일 첨부면 빈 문자열
  sources: ("vocals" | "guitar" | "bass" | "drums")[]; // 곡에 있는 파트 (3-2). 빈 목록이면 전부
};

/** AI 가 끝난 곡을 다른 편성으로 다시 편곡할 때 (rearrange 도구) */
export type RearrangeInput = {
  job_id: string;
  arrangement: "score" | "duet" | "trio" | "quartet" | "custom";
  instrument: "guitar" | "classical";
  level: "faithful" | "easy";
  parts: PartSpec[];
  chord_sheet: string[];
};

export type ChatResponse = { content: AssistantBlock[]; stop_reason: string | null } | { error: string };

/** 한 대화에서 보낼 수 있는 최대 메시지 수 (비용 상한) */
export const MAX_CHAT_MESSAGES = 40;
