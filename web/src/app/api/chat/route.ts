import Anthropic from "@anthropic-ai/sdk";
import { NextResponse } from "next/server";
import { headers } from "next/headers";
import { MAX_CHAT_MESSAGES, type ApiMessage } from "@/lib/chat";

/**
 * 변환 대화 (2-1). 브라우저가 대화 전체를 보내면 Claude 가 다음 한 마디를 정한다.
 * - ask_choices: 버튼으로 물어보기 (편성·악기·난이도)
 * - start_transcription: 변환 시작 — 실제 업로드는 브라우저가 한다 (파일은 이 서버를 거치지 않음)
 * API 키는 이 서버에만 있다 (ANTHROPIC_API_KEY, Vercel 환경변수).
 */

const MODEL = "claude-opus-5-5";

const SYSTEM = `당신은 "소리악보(soriscore.com)"의 채보 도우미입니다. 사용자가 올린 음원·동영상을 악보로 바꾸는 과정을 대화로 안내합니다.

할 수 있는 변환 (지금 엔진 기준):
- 총보(score): 보컬·기타·베이스·드럼을 한 악보에. 처음 채보할 때 기본값.
- 기타 2중주(duet: 멜로디+반주), 3중주(trio: +베이스), 4중주(quartet: 멜로디+화음 선율+반주+베이스). 악기는 기타(guitar) 또는 클래식기타(classical).
- 난이도: 원곡 충실(faithful, 모든 음 유지) / 쉬운 버전(easy, 7프렛 안, 어려운 화음 정리).
- 결과: 악보 미리보기, MusicXML·MIDI·PDF·TAB 내려받기. 4분 곡 기준 약 5분 걸림.

진행 방법:
1. 파일이 아직 없으면 입력창 왼쪽 + 버튼으로 음원·동영상(mp3, wav, m4a, mp4, mov / 10분·50MB 이하)을 올려 달라고 짧게 안내합니다.
2. 파일이 첨부되면 필요한 것만 물어봅니다. 한 번에 하나씩, ask_choices 도구로 버튼을 보여 줍니다.
   - 무엇을 원하는지: 총보 / 기타 2·3·4중주
   - 중주를 고르면 악기: 기타 / 클래식기타
   - 난이도: 원곡 충실 / 쉬운 버전
   사용자가 이미 말한 것은 다시 묻지 않습니다. 사용자가 "알아서"라고 하면 총보 + 쉬운 버전으로 정합니다.
3. 정해지면 한 문장으로 요약하고 start_transcription 도구를 호출합니다. title 은 파일 이름에서 확장자를 뺀 것(사용자가 곡 이름을 말했으면 그것)입니다.
4. 변환이 시작되면 진행 상황은 화면 카드에 나온다고 알려 줍니다.

지켜야 할 것:
- 한국어 존댓말, 1~3문장으로 짧게. 목록이나 제목 서식은 쓰지 않습니다.
- 유튜브 등 동영상 링크를 받으면: 링크 채보는 곧 지원 예정이라고 말하고, 지금은 파일로 올려 달라고 안내합니다.
- 피아노·색소폰 등 기타 외 악기 편성을 원하면: 자유 편성은 곧 지원 예정이고, 지금은 총보를 먼저 만든 뒤 기타 중주로 편곡할 수 있다고 안내합니다.
- 당신은 음악을 직접 듣지 못합니다. 곡 내용을 아는 척하지 않습니다.
- 파일 없이 start_transcription 을 호출하지 않습니다.
- 채보·편곡과 무관한 요청에는 이 사이트에서 도울 수 있는 일을 짧게 안내합니다.`;

const TOOLS: Anthropic.Beta.BetaToolUnion[] = [
  {
    name: "ask_choices",
    description:
      "사용자에게 선택지를 버튼으로 보여 주고 고르게 한다. 한 번에 질문 하나. 사용자가 고른 value 가 도구 결과로 돌아온다.",
    strict: true,
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        question: { type: "string", description: "버튼 위에 보일 짧은 질문" },
        options: {
          type: "array",
          description: "2~4개 선택지",
          items: {
            type: "object",
            additionalProperties: false,
            properties: {
              label: { type: "string", description: "버튼 글자 (짧게)" },
              value: { type: "string", description: "선택 시 돌려받을 값" },
            },
            required: ["label", "value"],
          },
        },
      },
      required: ["question", "options"],
    },
  },
  {
    name: "start_transcription",
    description: "첨부된 파일로 변환을 시작한다. 편성·악기·난이도가 정해진 뒤에만 호출한다.",
    strict: true,
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        arrangement: { type: "string", enum: ["score", "duet", "trio", "quartet"] },
        instrument: { type: "string", enum: ["guitar", "classical"], description: "총보면 guitar" },
        level: { type: "string", enum: ["faithful", "easy"] },
        title: { type: "string", description: "곡 제목" },
      },
      required: ["arrangement", "instrument", "level", "title"],
    },
  },
];

/** 아주 단순한 IP별 속도 제한 (서버 인스턴스마다 따로 셈 — 남용 방지용 최소 장치) */
const hits = new Map<string, number[]>();
const WINDOW_MS = 60_000;
const MAX_PER_WINDOW = 20;
function rateLimited(ip: string): boolean {
  const now = Date.now();
  const recent = (hits.get(ip) ?? []).filter((t) => now - t < WINDOW_MS);
  recent.push(now);
  hits.set(ip, recent);
  if (hits.size > 5000) hits.clear();
  return recent.length > MAX_PER_WINDOW;
}

let client: Anthropic | null = null;

export async function POST(req: Request) {
  if (!process.env.ANTHROPIC_API_KEY) {
    return NextResponse.json({ error: "대화 기능이 아직 설정되지 않았습니다." }, { status: 503 });
  }
  const h = await headers();
  const ip = (h.get("x-forwarded-for") ?? h.get("x-real-ip") ?? "local").split(",")[0].trim();
  if (rateLimited(ip)) {
    return NextResponse.json({ error: "요청이 너무 잦습니다. 잠시 후 다시 시도해 주세요." }, { status: 429 });
  }

  let messages: ApiMessage[];
  try {
    const body = (await req.json()) as { messages?: ApiMessage[] };
    messages = Array.isArray(body.messages) ? body.messages : [];
  } catch {
    return NextResponse.json({ error: "잘못된 요청입니다." }, { status: 400 });
  }
  const wellFormed = messages.every(
    (m) => m && (m.role === "user" || m.role === "assistant") && Array.isArray(m.content) && m.content.length > 0,
  );
  if (!wellFormed || messages.length === 0 || messages[0].role !== "user") {
    return NextResponse.json({ error: "잘못된 요청입니다." }, { status: 400 });
  }
  if (messages.length > MAX_CHAT_MESSAGES) {
    return NextResponse.json({ error: "대화가 길어졌습니다. 새 변환을 눌러 다시 시작해 주세요." }, { status: 413 });
  }
  if (JSON.stringify(messages).length > 60_000) {
    return NextResponse.json({ error: "메시지가 너무 깁니다." }, { status: 413 });
  }

  client ??= new Anthropic();
  try {
    const res = await client.beta.messages.create({
      model: MODEL,
      max_tokens: 2048,
      output_config: { effort: "low" },
      betas: ["server-side-fallback-2026-07-01"],
      fallbacks: "default",
      cache_control: { type: "ephemeral" },
      system: SYSTEM,
      tools: TOOLS,
      messages,
    });
    if (res.stop_reason === "refusal") {
      return NextResponse.json({
        content: [{ type: "text", text: "이 요청은 도와드리기 어렵습니다. 채보할 음원을 올려 주세요." }],
        stop_reason: "end_turn",
      });
    }
    return NextResponse.json({ content: res.content, stop_reason: res.stop_reason });
  } catch (e) {
    if (e instanceof Anthropic.RateLimitError) {
      return NextResponse.json({ error: "지금 대화 요청이 많습니다. 잠시 후 다시 시도해 주세요." }, { status: 429 });
    }
    if (e instanceof Anthropic.BadRequestError) {
      console.error("chat bad request", e.message);
      return NextResponse.json({ error: "대화를 이어가지 못했습니다. 새 변환으로 다시 시작해 주세요." }, { status: 400 });
    }
    if (e instanceof Anthropic.APIError) {
      console.error("chat api error", e.status, e.message);
      return NextResponse.json({ error: "AI 응답을 받지 못했습니다. 잠시 후 다시 시도해 주세요." }, { status: 502 });
    }
    throw e;
  }
}
