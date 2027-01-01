"use client";

import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import JobCard from "./JobCard";
import StartWizard, { type WizardStart } from "./StartWizard";
import { MAX_RELISTEN_BARS, arrangeJob, attachJob, createTicket, editJob, fetchParts, getJob, logArrangement, readMediaDuration, refundTicket, relistenJob, songEdits, uploadJob, uploadJobFromLink, waitReady, whenReady, type ScoreEdit } from "@/lib/api";
import { currentProfile, providersLabel, refreshProfile } from "@/lib/auth";
import type { ApiBlock, ApiMessage, ArrangeInput, AssistantBlock, ChatResponse, ChoicesInput, EditInput, ReadInput, RearrangeInput, RelistenInput, StartInput, Viewing } from "@/lib/chat";
import { checkup, planSteps } from "@/lib/arrange-tools";
import { describeGrooves } from "@/lib/grooves";
import { describeBars, describeOutline, type PartsJson } from "@/lib/score-text";
import { barStarts, partInfos } from "@/lib/studio";
import { history, useHistory } from "@/lib/history";
import { isSheetFile, readSheet, SHEET_ACCEPT, SHEET_MAX_FILES, type SheetAttachment } from "@/lib/sheet";
import { showsScore } from "@/lib/video-sheet";
import { ARRANGEMENTS, describeParts, findMediaLink, isScoreFile, isYouTubeLink, LINK_NOTICE, site, UPLOAD_LIMITS } from "@/lib/site";

type Props = {
  /** 사용자가 처음 말을 걸었을 때 (새로 고침 복원 기능이 대화를 가리지 않도록 페이지에 알림) */
  onFirstMessage?: () => void;
  /** 지난 변환을 다른 편성으로 바꾸려고 연 대화 (사이드바의 "다른 악기로 편곡") */
  source?: { jobId: string; title: string };
  /** 악보 패널에 보이는 곡 (3-3) — 대화 요청마다 AI 에게 알려 "이 곡"의 대상을 정한다 */
  viewing?: Viewing | null;
  /** 변환이 시작되거나 결과를 보려 할 때 악보 패널에 그 곡을 연다 */
  onOpenJob?: (jobId: string) => void;
  /** 악보 작업실 옆의 좁은 대화창 (3-14): 첫 화면 문구 대신 짧은 안내 */
  docked?: boolean;
};

/** start_transcription 도구 하나의 실행 상태 (tool_use id 별) */
type Run =
  | { state: "uploading"; ratio: number; title: string }
  | { state: "started"; jobId: string }
  | { state: "edited"; summary: string[] }
  | { state: "waiting" }
  | { state: "failed"; error: string };

type ToolUse = Extract<AssistantBlock, { type: "tool_use" }>;

function fmtBytes(n: number) {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)}MB` : `${Math.round(n / 1024)}KB`;
}
function fmtSec(s: number) {
  return `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초`;
}
const ATTACH_PREFIX = "[첨부 파일] ";
const SCORE_PREFIX = "[악보 파일] ";   // MusicXML·MIDI·GP5 (3-4)
const SOURCE_PREFIX = "[편곡할 곡] ";
const SHEET_PREFIX = "[악보] ";        // 사진·PDF·글: 음원과 같이 오면 코드 악보, 혼자 오면 편곡할 악보 (3-4)
const LINK_PREFIX = "[링크] ";
/** 편곡 기록용: 이 결정 직전 사용자가 한 말 (최근 3개, 첨부 표시는 뺌, 600자까지) */
function recentUserWords(messages: ApiMessage[]): string {
  const said: string[] = [];
  for (let i = messages.length - 1; i >= 0 && said.length < 3; i--) {
    const m = messages[i];
    if (m.role !== "user") continue;
    const text = m.content
      .filter((b): b is Extract<ApiBlock, { type: "text" }> => b.type === "text")
      .map((b) => b.text.split("\n").filter((l) => !/^\[(첨부 파일|악보 파일|악보|링크|편곡할 곡)\]/.test(l)).join(" ").trim())
      .filter(Boolean)
      .join(" ");
    if (text) said.unshift(text);
  }
  return said.join(" / ").slice(-600);
}
const LINK_NOTICE_KEY = "sori.link.notice.v1"; // 링크 채보 안내 문구를 확인한 브라우저
const TOOL_NAMES = new Set(["start_transcription", "rearrange", "edit_score", "read_score", "relisten_bars", "arrange_bars"]);
const READ_MAX_BARS = 16;
const READ_MAX_BARS_ALL = 8; // 모든 파트를 한꺼번에 읽을 때
/** 대화로 편곡한 묶음의 앞·뒤 수정 개수 — "방금 것만 되돌려"가 한 묶음을 통째로 되돌리게 */
const undoKey = (jobId: string) => `sori.chat.undo.${jobId}`;
type UndoMark = { from: number; to: number };
function readMarks(jobId: string): UndoMark[] {
  try {
    return JSON.parse(window.localStorage.getItem(undoKey(jobId)) ?? "[]") as UndoMark[];
  } catch {
    return [];
  }
}
function saveMarks(jobId: string, marks: UndoMark[]) {
  try {
    window.localStorage.setItem(undoKey(jobId), JSON.stringify(marks.slice(-30)));
  } catch {
    // 저장이 막힌 브라우저: 되돌리기가 마지막 수정 하나로 줄 뿐이다
  }
}

/** 탭 소리 녹음이 되는 환경인지 (PC 크롬·엣지 등 화면 공유 + MediaRecorder). 바뀌지 않으므로 구독은 비어 있다 */
function subscribeNever() {
  return () => {};
}
function canRecordNow(): boolean {
  const mobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
  return !mobile && typeof navigator.mediaDevices?.getDisplayMedia === "function" && typeof MediaRecorder !== "undefined";
}

function labelOf(arrangement: StartInput["arrangement"], parts?: StartInput["parts"]): string | undefined {
  if (arrangement === "custom" && parts?.length) return describeParts(parts);
  return ARRANGEMENTS.find((a) => a.value === arrangement)?.label;
}

/** 마지막 AI 메시지에서 아직 결과를 보내지 않은 도구 호출들 */
function pendingToolUses(messages: ApiMessage[]): ToolUse[] {
  const last = messages[messages.length - 1];
  if (!last || last.role !== "assistant") return [];
  return (last.content as unknown as AssistantBlock[]).filter((b): b is ToolUse => b.type === "tool_use");
}

/**
 * 메인 채팅 (2-1). 입력창 하나 + 왼쪽 + 버튼(파일 첨부). AI 가 버튼으로 편성·난이도를 물은 뒤 변환을 시작한다.
 * 파일은 브라우저에 머물다가 AI 가 start_transcription 을 부르면 변환 서버로 바로 올라간다.
 */
export default function Chat({ onFirstMessage, source, viewing, onOpenJob, docked = false }: Props) {
  const items = useHistory();
  const [messages, setMessages] = useState<ApiMessage[]>([]);
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const [file, setFile] = useState<{ file: File; duration: number | null; score?: boolean; onScreen?: boolean } | null>(null);
  const [looking, setLooking] = useState(false); // 동영상 화면에 악보가 있는지 살피는 중 (3-9)
  const [sheets, setSheets] = useState<SheetAttachment[]>([]);
  // 보낸 악보 사진·PDF 는 AI 가 start_transcription(from_sheet) 을 부를 때까지 들고 있는다 (3-4)
  const sentSheetsRef = useRef<SheetAttachment[]>([]);
  const [text, setText] = useState("");
  // 링크 채보·탭 녹음 안내 문구: 처음 쓸 때 보여 주고 "확인했어요"를 눌러야 진행한다 (보내려던 글을 들고 있는다)
  const [linkNotice, setLinkNotice] = useState<{ kind: "link"; text: string; link: string } | { kind: "record" } | null>(null);
  // 탭 소리 녹음 (2-4 대안): PC 브라우저의 화면 공유로 다른 탭(유튜브 등)의 소리만 녹음해 첨부한다
  const canRecord = useSyncExternalStore(subscribeNever, canRecordNow, () => false);   // 서버 렌더는 false
  const [rec, setRec] = useState<{ seconds: number } | null>(null);
  const recRef = useRef<{ recorder: MediaRecorder; stream: MediaStream; chunks: Blob[]; timer: number; started: number; mime: string } | null>(null);
  const [thinking, setThinking] = useState(false);
  // 도구(올리기·수정·다시 듣기)를 처리하는 중인 수. 그동안 새 말을 보내면 도구 결과가 대화에서 빠지므로 막는다
  const [working, setWorking] = useState(0);
  // 단계별로 악보 만들기 (2026-12-22): 파일을 올리거나 링크만 보내면 열린다. AI 없이 버튼으로 골라 바로 시작
  const [wizard, setWizard] = useState<{ startAt: "source" | "trim" | "instrument"; link?: string; focusLink?: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const textRef = useRef<HTMLTextAreaElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);
  // 같은 start_transcription 을 두 번 실행하지 않도록
  const startedRef = useRef(new Set<string>());

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages, thinking, runs]);

  async function ask(next: ApiMessage[]) {
    setMessages(next);
    setThinking(true);
    setError(null);
    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ messages: next, viewing: viewing ?? null }),
      });
      const body = (await res.json()) as ChatResponse;
      if (!res.ok || "error" in body) throw new Error("error" in body ? body.error : `오류 (${res.status})`);
      const withReply: ApiMessage[] = [...next, { role: "assistant", content: body.content as unknown as ApiBlock[] }];
      setMessages(withReply);
      const action = body.content.find((b): b is ToolUse => b.type === "tool_use" && TOOL_NAMES.has(b.name));
      if (action) {
        const run = { rearrange: runRearrange, edit_score: runEdit, read_score: runRead, relisten_bars: runRelisten, arrange_bars: runArrangeBars }[action.name] ?? runStart;
        setWorking((n) => n + 1);
        void run(action, withReply).finally(() => setWorking((n) => n - 1));
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : "AI 응답을 받지 못했습니다");
    } finally {
      setThinking(false);
    }
  }

  /** AI 가 변환을 시작하라고 하면: 업로드 → 작업 카드 → 결과를 AI 에게 알려 마무리 한 마디를 받는다 */
  async function runStart(tool: ToolUse, current: ApiMessage[], local?: { file: typeof file; clip: [number, number] | null }) {
    if (startedRef.current.has(tool.id)) return;
    startedRef.current.add(tool.id);
    const input = tool.input as StartInput;
    const src = local ? local.file : file;   // 단계별 화면은 고른 파일(링크면 null)을 넘긴다
    let planUsed: string | null = null;
    // 악보로 편곡 (3-4): 음원 없이 악보 사진·PDF 만 첨부했으면 그 파일(들)을 올린다. 첫 장이 PDF 면 한 권, 사진이면 여러 장
    const sheetFiles = input.from_sheet && !src ? sentSheetsRef.current.filter((s) => s.kind !== "text") : [];
    const sheetMain = sheetFiles[0]?.file ?? null;
    const sheetPages = sheetFiles[0]?.kind === "pdf" ? [] : sheetFiles.slice(1).filter((s) => s.kind === "image").map((s) => s.file);
    // 링크 채보 (2-4): 파일이 없고 AI 가 source_url 을 줬으면(대화에 [링크] 가 있었을 때) 서버가 링크에서 소리를 받는다
    const link = !src && !sheetMain ? findMediaLink(input.source_url?.trim() ?? "") : null;
    let result: { content: string; is_error?: boolean };
    if (!src && !link && !sheetMain) {
      setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: input.from_sheet ? "첨부된 악보가 없습니다" : "첨부된 파일이 없습니다" } }));
      result = {
        content: input.from_sheet
          ? "악보 사진·PDF 첨부가 남아 있지 않아 시작하지 못했습니다. 사용자에게 + 버튼으로 악보를 다시 올려 달라고 안내하세요."
          : "첨부된 파일도 링크도 없어 시작하지 못했습니다. 사용자에게 + 버튼으로 파일을 올리거나 링크를 붙여 달라고 안내하세요.",
        is_error: true,
      };
    } else {
      const upload = src?.file ?? sheetMain;
      const title = input.title?.trim() || (upload ? upload.name.replace(/\.[^.]+$/, "") : "링크 곡");
      setRuns((r) => ({ ...r, [tool.id]: { state: "uploading", ratio: 0, title } }));
      let pending: Awaited<ReturnType<typeof createTicket>> | null = null;
      try {
        const t = await createTicket({ title, arrangement: input.arrangement });
        pending = t;
        const { ticket, apiUrl, plan } = t;
        planUsed = plan;
        const parts = input.arrangement === "custom" ? input.parts : undefined;
        const chordSheet = input.chord_sheet?.length ? input.chord_sheet : undefined;
        const lyricsSheet = input.lyrics_sheet?.trim() ? input.lyrics_sheet.trim().slice(0, 6000) : undefined;
        const videoScore = !!input.from_video_score && !!src && !src.score && /\.(mp4|mov|webm)$/i.test(src.file.name);
        const sources = input.sources?.length && !sheetMain ? input.sources : undefined;
        const opts = { arrangement: input.arrangement, instrument: input.instrument, level: input.level, title, parts, chordSheet, lyricsSheet, sources,
          pages: sheetMain ? sheetPages : undefined, videoScore, clip: local?.clip };
        const { job_id, access_key } = upload
          ? await uploadJob(apiUrl, ticket, upload, opts, (ratio) =>
              setRuns((r) => ({ ...r, [tool.id]: { state: "uploading", ratio, title } })),
            )
          : await uploadJobFromLink(apiUrl, ticket, link!, opts);
        pending = null;
        if (plan === "member") void attachJob(job_id);
        logArrangement({
          kind: "start", job: job_id, request: recentUserWords(current),
          origin: sheetMain || videoScore ? "sheet" : src?.score ? "score" : link ? "link" : "audio",
          arrangement: input.arrangement, instrument: input.instrument, level: input.level,
          sources: sources, parts,
        });
        history.add({
          jobId: job_id,
          accessKey: access_key,
          apiUrl,
          title,
          arrangement: input.arrangement,
          level: input.level,
          description: labelOf(input.arrangement, parts),
          createdAt: new Date().toISOString(),
          status: "running",
          plan,
        });
        setRuns((r) => ({ ...r, [tool.id]: { state: "started", jobId: job_id } }));
        setFile(null);
        if (sheetMain) sentSheetsRef.current = [];
        onOpenJob?.(job_id);
        result = {
          content:
            plan === "preview"
              ? `변환을 시작했습니다 (작업 ${job_id}). 비회원 맛보기라 결과는 악보 앞부분만 보입니다 — 회원가입(${providersLabel})하면 2곡을 전체 악보·재생·내려받기로 쓸 수 있다고 한 줄로 알려 주세요.`
              : sheetMain || src?.score
                ? `악보를 읽어 편곡을 시작했습니다 (작업 ${job_id}, 악보 ${sheetMain ? sheetFiles.length + "장" : "파일"}). 사진 악보는 1~2분, 악보 파일은 몇 초 뒤 악보 패널에 결과가 나옵니다. 읽기 오류가 있으면 "3마디 둘째 음을 솔로"처럼 말해 고칠 수 있다고 안내하세요.`
                : videoScore
                ? `영상 속 악보를 읽기 시작했습니다 (작업 ${job_id}). 보통 2~3분 걸리고 악보 패널에 결과가 나옵니다. 악보를 읽지 못하면 저절로 소리로 채보합니다. 영상의 악보와 비교해 다른 곳이 있으면 "3마디 둘째 음을 솔로"처럼 말해 고칠 수 있다고 안내하세요.`
                : `변환을 시작했습니다 (작업 ${job_id}). 진행 상황은 화면 카드에 표시됩니다.`
              + (plan === "member" && t.credits != null ? ` 회원 남은 곡: ${t.credits}곡.` : ""),
        };
      } catch (e) {
        if (pending?.plan === "member") await refundTicket(pending.ticket);
        const msg = e instanceof Error ? e.message : "업로드하지 못했습니다";
        setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: msg } }));
        result = { content: `시작하지 못했습니다: ${msg}`, is_error: true };
      } finally {
        void refreshProfile();
      }
    }
    const answer: ApiMessage = { role: "user", content: [{ type: "tool_result", tool_use_id: tool.id, content: result.content, is_error: result.is_error }] };
    if (local) {   // 단계별 화면: AI 를 부르지 않고 마무리 한 마디만 (AI 가 멈춰도 채보는 된다)
      const said = result.is_error
        ? "시작하지 못했어요. 위의 까닭을 확인하고 다시 해 보시거나, 원하는 것을 말씀해 주세요."
        : planUsed === "preview"
          ? `변환을 시작했어요. 비회원 맛보기라 악보 앞부분만 보여요. ${providersLabel}로 가입하면 2곡을 전체 악보로 쓸 수 있어요.`
          : "변환을 시작했어요. 악보가 나오면 '이 부분 쉽게', '3마디 둘째 음을 솔로', '반주를 피아노로'처럼 말해 고칠 수 있어요.";
      setMessages([...current, answer, { role: "assistant", content: [{ type: "text", text: said }] }]);
      return;
    }
    await ask([...current, answer]);
  }

  /** 단계별 화면에서 "악보 만들기 시작": 고른 것을 대화 기록에도 남겨(나중에 대화로 고칠 때 AI 가 알도록) 바로 올린다 */
  function startFromWizard(r: WizardStart) {
    const src = r.link ? null : file;
    setWizard(null);
    if (r.link) window.localStorage.setItem(LINK_NOTICE_KEY, "1");
    const id = `wiz_${Date.now().toString(36)}`;
    const head: ApiBlock[] = src
      ? [{ type: "text", text: `${ATTACH_PREFIX}${src.file.name} (${fmtBytes(src.file.size)}${src.duration !== null ? `, ${fmtSec(src.duration)}` : ""})` }]
      : [{ type: "text", text: `${LINK_PREFIX}${r.link}` }];
    const tool = { type: "tool_use", id, name: "start_transcription", input: r.input } as ToolUse;
    const current: ApiMessage[] = [
      ...messages,
      { role: "user", content: [...head, { type: "text", text: `단계별로 골라 시작: ${r.summary}` }] },
      { role: "assistant", content: [{ type: "text", text: "고르신 대로 악보를 만들기 시작할게요." }, tool] as unknown as ApiBlock[] },
    ];
    if (messages.length === 0) onFirstMessage?.();
    setMessages(current);
    setWorking((n) => n + 1);
    void runStart(tool, current, { file: src, clip: r.clip }).finally(() => setWorking((n) => n - 1));
  }


  /** 끝난 곡을 다른 편성으로: 원본 작업의 열쇠로 변환 서버에 바로 요청 (파일·사용량 필요 없음) */
  async function runRearrange(tool: ToolUse, current: ApiMessage[]) {
    if (startedRef.current.has(tool.id)) return;
    startedRef.current.add(tool.id);
    const input = tool.input as RearrangeInput;
    const src = history.all().find((h) => h.jobId === input.job_id);
    let result: { content: string; is_error?: boolean };
    if (!src?.accessKey || !src.apiUrl) {
      setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: "원본 곡을 찾지 못했습니다" } }));
      result = { content: "그 작업 번호의 곡을 이 브라우저 기록에서 찾지 못했습니다. 파일을 다시 올려 달라고 안내하세요.", is_error: true };
    } else {
      const parts = input.arrangement === "custom" ? input.parts : undefined;
      try {
        // 조옮김·빠르기·코드처럼 곡 전체에 걸린 수정은 새 편성에도 이어 준다
        const carried = songEdits((await getJob(src.apiUrl, src.jobId, src.accessKey).catch(() => null))?.edits);
        const { job_id, access_key } = await arrangeJob(src.apiUrl, src.jobId, src.accessKey, {
          arrangement: input.arrangement,
          instrument: input.instrument,
          level: input.level,
          parts,
          title: src.title,
          chord_sheet: input.chord_sheet?.length ? input.chord_sheet : undefined,
          lyrics_sheet: input.lyrics_sheet?.trim() ? input.lyrics_sheet.trim().slice(0, 6000) : undefined,
          edits: carried,
        });
        history.add({
          jobId: job_id,
          accessKey: access_key,
          apiUrl: src.apiUrl,
          title: src.title,
          arrangement: input.arrangement,
          level: input.level,
          description: labelOf(input.arrangement, parts),
          sourceJob: src.sourceJob ?? src.jobId,
          createdAt: new Date().toISOString(),
          status: "running",
          plan: src.plan,
        });
        logArrangement({
          kind: "rearrange", job: job_id, source_job: src.sourceJob ?? src.jobId, request: recentUserWords(current),
          arrangement: input.arrangement, instrument: input.instrument, level: input.level, parts,
        });
        setRuns((r) => ({ ...r, [tool.id]: { state: "started", jobId: job_id } }));
        onOpenJob?.(job_id);
        result = { content: `다시 편곡을 시작했습니다 (작업 ${job_id}, 원본 ${src.sourceJob ?? src.jobId}). 몇 초 뒤 화면 카드에 결과가 나옵니다.` };
      } catch (e) {
        const msg = e instanceof Error ? e.message : "다시 편곡하지 못했습니다";
        setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: msg } }));
        result = { content: `시작하지 못했습니다: ${msg}`, is_error: true };
      }
    }
    await ask([
      ...current,
      { role: "user", content: [{ type: "tool_result", tool_use_id: tool.id, content: result.content, is_error: result.is_error }] },
    ]);
  }

  /** 악보 부분 수정 (3-3): 악보 패널 곡에 수정을 보내면 서버가 같은 편성으로 제자리에서 다시 만든다 */
  async function runEdit(tool: ToolUse, current: ApiMessage[]) {
    if (startedRef.current.has(tool.id)) return;
    startedRef.current.add(tool.id);
    const input = tool.input as EditInput & { reset?: boolean };
    const job = history.all().find((h) => h.jobId === input.job_id);
    let result: { content: string; is_error?: boolean };
    if (!job?.accessKey || !job.apiUrl) {
      setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: "곡을 찾지 못했습니다" } }));
      result = { content: "그 작업 번호의 곡을 이 브라우저 기록에서 찾지 못했습니다. 왼쪽 기록에서 곡을 열어 달라고 안내하세요.", is_error: true };
    } else if (job.plan === "preview") {
      setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: "맛보기 악보는 수정할 수 없습니다" } }));
      result = { content: "맛보기(비회원) 악보는 수정할 수 없습니다. 회원가입 후 '전체 악보 열기'를 누르면 수정할 수 있다고 안내하세요.", is_error: true };
    } else {
      // 빈 값("", 0)은 빼고 보낸다
      const edits: ScoreEdit[] = (input.edits ?? []).map((e) => {
        const out: ScoreEdit = { op: e.op };
        if (e.part) out.part = e.part;
        if (e.bar) out.bar = e.bar;
        if (e.bar_end) out.bar_end = e.bar_end;
        if (e.index) out.index = e.index;
        if (e.pitch) out.pitch = e.pitch;
        if (e.semitones) out.semitones = e.semitones;
        if (e.chord) out.chord = e.chord;
        if (e.beat) out.beat = e.beat;
        if (e.tempo) out.tempo = e.tempo;
        if (e.style) out.style = e.style;
        if (e.tuning) out.tuning = e.tuning;
        if (e.mark) out.mark = e.mark;
        if (e.length) out.length = e.length;
        return out;
      });
      try {
        const { apiUrl, jobId, accessKey } = job;
        setRuns((r) => ({ ...r, [tool.id]: { state: "waiting" } }));
        const res = await whenReady(apiUrl, jobId, accessKey, () => editJob(apiUrl, jobId, accessKey, edits, !!input.reset, !!currentProfile()?.train_consent));
        history.touch(job.jobId);
        logArrangement({
          kind: "edit", job: job.jobId, request: recentUserWords(current), arrangement: job.arrangement, level: job.level,
          edits: input.reset ? [] : edits, detail: input.reset ? "reset" : undefined,
        });
        onOpenJob?.(job.jobId);
        setRuns((r) => ({ ...r, [tool.id]: { state: "edited", summary: res.edits } }));
        result = {
          content: res.count
            ? `수정을 적용하는 중입니다 (누적 ${res.count}개): ${res.edits.join("; ")}. 몇 초 뒤 악보가 새로 그려집니다.`
            : "수정을 모두 되돌렸습니다. 몇 초 뒤 악보가 새로 그려집니다.",
        };
      } catch (e) {
        const msg = e instanceof Error ? e.message : "수정을 적용하지 못했습니다";
        setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: msg } }));
        result = { content: `수정을 적용하지 못했습니다: ${msg}`, is_error: true };
      }
    }
    await ask([
      ...current,
      { role: "user", content: [{ type: "tool_result", tool_use_id: tool.id, content: result.content, is_error: result.is_error }] },
    ]);
  }

  /** 고른 마디를 원음에서 다시 듣고 고치기 (3-17): 서버가 1~2분 걸려 제자리에서 다시 만든다 */
  async function runRelisten(tool: ToolUse, current: ApiMessage[]) {
    if (startedRef.current.has(tool.id)) return;
    startedRef.current.add(tool.id);
    const input = tool.input as RelistenInput;
    const job = history.all().find((h) => h.jobId === input.job_id);
    const bar = Math.max(1, input.bar || 1);
    const end = Math.min(Math.max(bar, input.bar_end || bar), bar + MAX_RELISTEN_BARS - 1);
    let result: { content: string; is_error?: boolean };
    try {
      if (!job?.accessKey || !job.apiUrl) throw new Error("곡을 찾지 못했습니다. 왼쪽 기록에서 곡을 열어 주세요");
      const { apiUrl, jobId, accessKey } = job;
      setRuns((r) => ({ ...r, [tool.id]: { state: "waiting" } }));
      await whenReady(apiUrl, jobId, accessKey, () => relistenJob(apiUrl, jobId, accessKey, bar, end));
      history.touch(job.jobId);
      logArrangement({
        kind: "edit", job: job.jobId, request: recentUserWords(current), arrangement: job.arrangement, level: job.level,
        edits: [{ op: "heard", bar, bar_end: end }], detail: "relisten",
      });
      onOpenJob?.(job.jobId);
      setRuns((r) => ({ ...r, [tool.id]: { state: "edited", summary: [`${bar}${end > bar ? `~${end}` : ""}마디 원음을 다시 듣는 중 (1~2분)`] } }));
      result = { content: `${bar}~${end}마디의 원음을 다시 듣기 시작했습니다. 1~2분 뒤 악보가 새로 그려집니다. 고칠 것이 없거나 듣지 못하면 악보는 그대로 두고 작업실에 까닭이 나옵니다.` };
    } catch (e) {
      const msg = e instanceof Error ? e.message : "원음을 다시 듣지 못했습니다";
      setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: msg } }));
      result = { content: `원음을 다시 듣지 못했습니다: ${msg}`, is_error: true };
    }
    await ask([
      ...current,
      { role: "user", content: [{ type: "tool_result", tool_use_id: tool.id, content: result.content, is_error: result.is_error }] },
    ]);
  }

  /** 마디 단위 편곡 (3-21): 반주 모양·화음 선율·복사·새로 쓰기를 화면이 계산해 한 묶음으로 보내고, 다 그려진 뒤의 결과를 AI 에게 알린다 */
  async function runArrangeBars(tool: ToolUse, current: ApiMessage[]) {
    if (startedRef.current.has(tool.id)) return;
    startedRef.current.add(tool.id);
    const input = tool.input as ArrangeInput;
    const job = history.all().find((h) => h.jobId === input.job_id);
    let result: { content: string; is_error?: boolean };
    let forAi = false; // AI 가 단계를 잘못 쓴 것: 사용자에게 보이지 않고 AI 가 고쳐 다시 부르거나 말로 설명한다
    try {
      if (!job?.accessKey || !job.apiUrl) throw new Error("곡을 찾지 못했습니다. 왼쪽 기록에서 곡을 열어 주세요");
      if (job.plan === "preview") throw new Error("맛보기 악보는 수정할 수 없습니다. 회원가입 후 전체 악보로 열어 주세요");
      const { apiUrl, jobId, accessKey } = job;
      setRuns((r) => ({ ...r, [tool.id]: { state: "waiting" } }));
      await waitReady(apiUrl, jobId, accessKey);
      const before = await getJob(apiUrl, jobId, accessKey);
      const had = before.edits ?? [];
      const trainOk = !!currentProfile()?.train_consent;
      let marks = readMarks(jobId);
      let summary: string[];
      let sent: ScoreEdit[] = [];
      let counted = "";
      let old: PartsJson | null = null; // 고치기 전 악보
      if (input.undo) {
        if (!had.length) throw new Error("되돌릴 수정이 없습니다");
        // 그 사이 작업실에서 고친 것이 있으면 묶음의 끝이 맞지 않는다 → 마지막 수정 하나만
        const mark = marks[marks.length - 1];
        const keep = mark && mark.to === had.length ? mark.from : had.length - 1;
        await editJob(apiUrl, jobId, accessKey, had.slice(0, keep), true, trainOk);
        marks = marks.filter((m) => m.to <= keep);
        summary = [`방금 고친 것 되돌림 (수정 ${had.length - keep}개)`];
      } else {
        if (before.summary?.written) throw new Error("올린 악보를 그대로 옮긴 곡이라 새로 쓸 수 없습니다. 먼저 다른 편성으로 편곡하면 됩니다");
        const data = await fetchParts<PartsJson>(apiUrl, jobId, accessKey, Date.now());
        const plan = planSteps(data, partInfos(data, before.arrangement, before.instrument, before.parts), input.steps ?? []);
        old = data;
        if ("error" in plan) {
          forAi = true;
          throw new Error(plan.error);
        }
        sent = plan.edits;
        await editJob(apiUrl, jobId, accessKey, sent, false, trainOk);
        marks = [...marks.filter((m) => m.to <= had.length), { from: had.length, to: had.length + sent.length }];
        summary = plan.done;
      }
      history.touch(jobId);
      onOpenJob?.(jobId);
      await waitReady(apiUrl, jobId, accessKey);
      const after = await getJob(apiUrl, jobId, accessKey);
      if (after.edit_error) throw new Error(after.edit_error);
      saveMarks(jobId, marks);
      if (sent.length) {
        // 부탁한 것이 정말 됐는지 AI 가 숫자로 확인하게 (못 읽어도 수정은 된 것)
        const now = await fetchParts<PartsJson>(apiUrl, jobId, accessKey, Date.now()).catch(() => null);
        if (now) counted = checkup(now, partInfos(now, after.arrangement, after.instrument, after.parts), sent, old);
      }
      logArrangement({
        kind: "edit", job: jobId, request: recentUserWords(current), arrangement: job.arrangement, level: job.level,
        edits: sent.map(({ notes, ...e }) => (notes ? { ...e, index: notes.length } : e)), detail: input.undo ? "undo" : "arrange",
      });
      setRuns((r) => ({ ...r, [tool.id]: { state: "edited", summary } }));
      result = { content: `악보에 적용했습니다: ${summary.join("; ")}. 악보가 새로 그려졌습니다.${counted ? `\n${counted}` : ""}` };
    } catch (e) {
      const msg = e instanceof Error ? e.message : "편곡하지 못했습니다";
      setRuns((r) => (forAi ? Object.fromEntries(Object.entries(r).filter(([id]) => id !== tool.id)) : { ...r, [tool.id]: { state: "failed", error: msg } }));
      result = { content: `악보를 고치지 못했습니다(악보는 그대로입니다): ${msg}`, is_error: true };
    }
    await ask([
      ...current,
      { role: "user", content: [{ type: "tool_result", tool_use_id: tool.id, content: result.content, is_error: result.is_error }] },
    ]);
  }

  /** 악보 읽기 (3-3): 서버의 parts.json 을 받아 마디별 음표를 글로 만들어 AI 에게 준다 */
  async function runRead(tool: ToolUse, current: ApiMessage[]) {
    if (startedRef.current.has(tool.id)) return;
    startedRef.current.add(tool.id);
    const input = tool.input as ReadInput;
    const job = history.all().find((h) => h.jobId === input.job_id);
    let result: { content: string; is_error?: boolean };
    if (!job?.accessKey || !job.apiUrl) {
      result = { content: "그 작업 번호의 곡을 이 브라우저 기록에서 찾지 못했습니다.", is_error: true };
    } else {
      try {
        await waitReady(job.apiUrl, job.jobId, job.accessKey); // 고치는 중이면 고친 뒤의 악보를 읽는다
        const data = await fetchParts<PartsJson>(job.apiUrl, job.jobId, job.accessKey, Date.now());
        const bar = Math.max(1, input.bar || 1);
        const end = Math.min(Math.max(bar, input.bar_end || bar), bar + (input.part === "all" ? READ_MAX_BARS_ALL : READ_MAX_BARS) - 1);
        result = { content: input.part === "outline" ? `${describeOutline(data, barStarts(data))}\n${describeGrooves(data)}` : describeBars(data, input.part, bar, end) };
      } catch (e) {
        const msg = e instanceof Error ? e.message : "악보를 읽지 못했습니다";
        result = { content: `악보를 읽지 못했습니다: ${msg}. 변환이 끝난 곡인지, 예전 방식으로 변환된 곡(수정 불가)은 아닌지 확인하세요.`, is_error: true };
      }
    }
    await ask([
      ...current,
      { role: "user", content: [{ type: "tool_result", tool_use_id: tool.id, content: result.content, is_error: result.is_error }] },
    ]);
  }

  /** 사용자 입력(글 또는 버튼 선택)을 보낸다. 대기 중인 도구 호출에는 결과를 붙여 대화 형식을 맞춘다. */
  function send(opts: { text?: string; choice?: { label: string; value: string }; linkAccepted?: boolean }) {
    if (thinking || looking || working > 0) return;
    const typed = opts.text?.trim() ?? "";
    // 링크 채보 (2-4): 글에 변환할 수 있는 링크가 있으면 [링크] 로 표시해 AI 에게 알린다. 처음엔 안내 문구부터.
    const link = !file && typed ? findMediaLink(typed) : null;
    // 링크만 붙였으면 단계별 화면으로 (설명을 함께 적었으면 대화로)
    if (link && typed.replace(/[),.;!?]+$/, "") === link && sheets.length === 0 && !opts.choice) {
      setText("");
      setWizard({ startAt: "instrument", link });
      return;
    }
    if (link && !opts.linkAccepted && typeof window !== "undefined" && window.localStorage.getItem(LINK_NOTICE_KEY) !== "1") {
      setLinkNotice({ kind: "link", text: typed, link });
      return;
    }
    const pending = pendingToolUses(messages).filter((t) => t.name === "ask_choices");
    const content: ApiBlock[] = [];
    for (const t of pending) {   // tool_result 블록은 메시지 맨 앞에 와야 한다
      content.push({
        type: "tool_result",
        tool_use_id: t.id,
        content: opts.choice ? `사용자 선택: ${opts.choice.value} (${opts.choice.label})` : `사용자가 버튼 대신 직접 입력함: ${typed}`,
      });
    }
    if (link) content.push({ type: "text", text: `${LINK_PREFIX}${link}` });
    if (source && messages.length === 0) {
      content.push({ type: "text", text: `${SOURCE_PREFIX}${source.title} (작업 번호 ${source.jobId})` });
    }
    const prefix = file?.score ? SCORE_PREFIX : ATTACH_PREFIX;
    const isNewAttachment = file && !messages.some((m) => JSON.stringify(m.content).includes(`${prefix}${file.file.name}`));
    if (isNewAttachment && file) {
      content.push({
        type: "text",
        text: `${prefix}${file.file.name} (${fmtBytes(file.file.size)}${file.duration !== null ? `, ${fmtSec(file.duration)}` : ""}${file.onScreen ? ", 화면에 악보가 보임" : ""})`,
      });
    }
    if (sheets.length) {
      content.push({ type: "text", text: `${SHEET_PREFIX}${sheets.map((s) => s.name).join(", ")}` });
      for (const s of sheets) content.push(...s.blocks);
      sentSheetsRef.current = sheets;
    }
    if (opts.choice) content.push({ type: "text", text: opts.choice.label });
    else if (typed && typed !== link) content.push({ type: "text", text: typed });   // 링크만 붙였으면 [링크] 한 번만
    if (content.length === 0) return;
    setText("");
    setSheets([]);
    if (messages.length === 0) onFirstMessage?.();
    void ask([...messages, { role: "user", content }]);
  }

  async function pickMany(list: FileList | File[] | null | undefined) {
    for (const f of Array.from(list ?? [])) await pick(f);
  }

  async function pick(f: File | undefined, knownDuration?: number) {
    setError(null);
    if (!f) return;
    const ext = `.${f.name.split(".").pop()?.toLowerCase() ?? ""}`;
    if (isSheetFile(f.name)) {
      if (sheets.length >= SHEET_MAX_FILES) {
        setError(`악보 사진은 한 번에 ${SHEET_MAX_FILES}장까지 올릴 수 있습니다.`);
        return;
      }
      try {
        const s = await readSheet(f);
        setSheets((cur) => [...cur, s].slice(0, SHEET_MAX_FILES));
        textRef.current?.focus();
      } catch (e) {
        setError(e instanceof Error ? e.message : "악보를 읽지 못했습니다");
      }
      return;
    }
    if (isScoreFile(f.name)) {   // 악보 파일 (3-4): 길이 없음, 바로 편곡 재료
      if (f.size > UPLOAD_LIMITS.maxBytes) {
        setError(`파일이 ${fmtBytes(f.size)} 입니다. ${UPLOAD_LIMITS.maxBytes / 1024 / 1024}MB 이하만 올릴 수 있습니다.`);
        return;
      }
      setFile({ file: f, duration: null, score: true });
      textRef.current?.focus();
      return;
    }
    if (!(UPLOAD_LIMITS.accept as readonly string[]).includes(ext)) {
      setError(`지원하지 않는 형식입니다. 음원 ${UPLOAD_LIMITS.accept.join(", ")}, 악보 파일 ${UPLOAD_LIMITS.scoreAccept.join(", ")}, 악보 사진·PDF ${SHEET_ACCEPT.join(", ")} 를 올릴 수 있습니다.`);
      return;
    }
    if (f.size > UPLOAD_LIMITS.maxBytes) {
      setError(`파일이 ${fmtBytes(f.size)} 입니다. ${UPLOAD_LIMITS.maxBytes / 1024 / 1024}MB 이하만 올릴 수 있습니다.`);
      return;
    }
    // 브라우저 녹음(MediaRecorder) 파일은 길이 정보가 없어 읽히지 않으므로 잰 시간을 그대로 쓴다
    const duration = knownDuration ?? (await readMediaDuration(f));
    if (duration !== null && duration > UPLOAD_LIMITS.maxFileSeconds) {
      setError(`길이가 ${fmtSec(duration)} 입니다. 30분 이하 파일을 올려 주세요 (그 안에서 10분 이하 구간을 골라 채보해요).`);
      return;
    }
    // 화면에 악보가 나오는 동영상이면 AI 가 그대로 옮길지 먼저 묻는다 (3-9). 영상은 아직 올라가지 않는다
    setFile({ file: f, duration });
    setWizard((w) => w ?? { startAt: "trim" });   // 단계별로 고르기 (자르기부터)
    setLooking(true);
    const onScreen = await showsScore(f);
    setLooking(false);
    if (onScreen) setFile((cur) => (cur?.file === f ? { ...cur, onScreen } : cur));
    textRef.current?.focus();
  }

  /** 탭 소리 녹음 시작: 화면 공유 창에서 소리를 낼 탭(유튜브 등)을 고르게 하고, 그 탭의 소리만 10분까지 녹음한다 */
  async function startRecording() {
    setError(null);
    if (recRef.current) return;
    if (window.localStorage.getItem(LINK_NOTICE_KEY) !== "1") {
      setLinkNotice({ kind: "record" });
      return;
    }
    let stream: MediaStream;
    try {
      // 크롬·엣지: "Chrome 탭"을 고르고 "탭 오디오 공유"가 켜져 있어야 소리가 온다. video 는 필수(소리만 요청은 안 됨)
      stream = await navigator.mediaDevices.getDisplayMedia({
        video: true,
        audio: true,
        // 크롬 전용 힌트: 이 사이트 탭은 목록에서 빼고, 시스템 소리도 허용
        ...({ selfBrowserSurface: "exclude", systemAudio: "include", preferCurrentTab: false } as object),
      });
    } catch (e) {
      if (!(e instanceof DOMException && e.name === "NotAllowedError")) setError("화면 공유를 시작하지 못했습니다. 크롬·엣지 PC 브라우저에서 다시 시도해 주세요.");
      return;
    }
    const audioTracks = stream.getAudioTracks();
    if (audioTracks.length === 0) {
      stream.getTracks().forEach((t) => t.stop());
      setError("소리가 함께 공유되지 않았습니다. 공유 창에서 'Chrome 탭'을 고르고 '탭 오디오 공유'를 켜 주세요.");
      return;
    }
    const mime = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((m) => MediaRecorder.isTypeSupported(m)) ?? "";
    const recorder = new MediaRecorder(new MediaStream(audioTracks), mime ? { mimeType: mime, audioBitsPerSecond: 128_000 } : undefined);
    const chunks: Blob[] = [];
    recorder.ondataavailable = (e) => {
      if (e.data.size > 0) chunks.push(e.data);
    };
    recorder.onstop = () => {
      const r = recRef.current;
      recRef.current = null;
      const started = r?.started ?? Date.now();
      window.clearInterval(r?.timer);
      stream.getTracks().forEach((t) => t.stop());
      setRec(null);
      const seconds = Math.min(UPLOAD_LIMITS.maxSeconds, Math.round((Date.now() - started) / 1000));
      if (seconds < 3 || chunks.length === 0) {
        setError("녹음이 너무 짧습니다. 공유를 시작한 뒤 그 탭에서 재생해 주세요.");
        return;
      }
      const ext = mime.includes("mp4") ? "m4a" : "webm";
      const stamp = new Date().toISOString().slice(0, 16).replace("T", " ").replace(":", "");
      const f = new File(chunks, `탭 녹음 ${stamp}.${ext}`, { type: mime || "audio/webm" });
      void pick(f, seconds);
    };
    // 사용자가 브라우저의 "공유 중지"를 누르면 녹음도 끝낸다
    for (const t of stream.getTracks()) t.addEventListener("ended", () => stopRecording());
    const started = Date.now();
    const timer = window.setInterval(() => {
      const s = Math.floor((Date.now() - started) / 1000);
      setRec({ seconds: s });
      if (s >= UPLOAD_LIMITS.maxSeconds) stopRecording();
    }, 500);
    recRef.current = { recorder, stream, chunks, timer, started, mime };
    setRec({ seconds: 0 });
    recorder.start(1000);
  }

  function stopRecording() {
    const r = recRef.current;
    if (!r) return;
    if (r.recorder.state !== "inactive") r.recorder.stop();   // onstop 에서 정리·첨부
  }

  const empty = messages.length === 0;
  const hero = empty && !docked;
  const pending = pendingToolUses(messages);
  const lastIndex = messages.length - 1;

  const composer = (
    <div
      className="rounded-3xl border border-line bg-white shadow-sm focus-within:border-accent/60"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        void pickMany(e.dataTransfer.files);
      }}
    >
      {(file || sheets.length > 0) && (
        <div className="flex flex-wrap gap-2 px-4 pt-3">
          {sheets.map((s, i) => (
            <span key={i} className="inline-flex max-w-full items-center gap-2 rounded-xl border border-line bg-paper px-3 py-1.5 text-sm">
              <span aria-hidden>📄</span>
              <span className="truncate">{s.name}</span>
              <span className="shrink-0 text-xs text-muted">{s.kind === "text" ? "코드 악보" : `악보 ${i + 1}`}</span>
              <button
                type="button"
                onClick={() => setSheets((cur) => cur.filter((_, j) => j !== i))}
                aria-label="악보 첨부 취소"
                className="shrink-0 rounded px-1 text-muted hover:text-foreground"
              >
                ✕
              </button>
            </span>
          ))}
        </div>
      )}
      {file && (
        <div className="px-4 pt-3">
          <span className="inline-flex max-w-full items-center gap-2 rounded-xl border border-line bg-paper px-3 py-1.5 text-sm">
            <span aria-hidden>{file.score ? "🎼" : "🎵"}</span>
            <span className="truncate">{file.file.name}</span>
            <span className="shrink-0 text-xs text-muted">
              {file.score && "악보 파일 · "}
              {fmtBytes(file.file.size)}
              {file.duration !== null && ` · ${fmtSec(file.duration)}`}
              {looking && " · 화면 살펴보는 중…"}
              {file.onScreen && " · 악보가 보여요"}
            </span>
            {!file.score && (
              <button
                type="button"
                onClick={() => setWizard({ startAt: "trim" })}
                className="shrink-0 rounded-full border border-accent/50 px-2 py-0.5 text-xs text-accent-ink hover:bg-paper"
              >
                단계별로 고르기
              </button>
            )}
            <button
              type="button"
              onClick={() => setFile(null)}
              aria-label="첨부 취소"
              className="shrink-0 rounded px-1 text-muted hover:text-foreground"
            >
              ✕
            </button>
          </span>
        </div>
      )}
      {linkNotice && (
        <div className="mx-3 mt-3 rounded-2xl border border-accent/40 bg-paper px-4 py-3 text-sm" role="dialog" aria-label="링크 채보 안내">
          <p className="font-medium">{LINK_NOTICE.title}</p>
          <ul className="mt-1.5 list-disc space-y-1 pl-5 text-[13px] text-muted">
            {LINK_NOTICE.items.map((line) => (
              <li key={line}>{line}</li>
            ))}
            {linkNotice.kind === "link" && isYouTubeLink(linkNotice.link) && (
              <li>유튜브는 서버 접근을 막아 실패할 수 있습니다. PC 크롬·엣지에서는 🎙 탭 소리 녹음으로, 휴대폰은 화면 녹화 파일로 올리면 됩니다.</li>
            )}
            {linkNotice.kind === "record" && (
              <li>다음 창에서 &quot;Chrome 탭&quot; → 소리를 낼 탭(유튜브 등)을 고르고 &quot;탭 오디오 공유&quot;를 켠 뒤, 그 탭에서 재생하세요. 최대 10분.</li>
            )}
          </ul>
          <div className="mt-2.5 flex gap-2">
            <button
              type="button"
              onClick={() => {
                window.localStorage.setItem(LINK_NOTICE_KEY, "1");
                const n = linkNotice;
                setLinkNotice(null);
                if (n.kind === "link") send({ text: n.text, linkAccepted: true });
                else void startRecording();
              }}
              className="rounded-full bg-accent px-4 py-1.5 text-sm font-medium text-white transition hover:bg-accent-ink"
            >
              확인했어요
            </button>
            <button
              type="button"
              onClick={() => setLinkNotice(null)}
              className="rounded-full border border-line px-4 py-1.5 text-sm transition hover:border-accent"
            >
              취소
            </button>
          </div>
        </div>
      )}
      <div className="flex items-end gap-2 p-2">
        <input
          ref={inputRef}
          type="file"
          accept={[...UPLOAD_LIMITS.acceptAttr, "image/*", "application/pdf", "text/plain", ...UPLOAD_LIMITS.accept, ...UPLOAD_LIMITS.scoreAccept, ...SHEET_ACCEPT].join(",")}
          multiple
          className="hidden"
          onChange={(e) => {
            void pickMany(e.target.files);
            e.target.value = "";
          }}
        />
        {rec ? (
          <div className="flex h-10 flex-1 items-center gap-3 px-2 text-sm" aria-live="polite">
            <span className="inline-block h-2.5 w-2.5 animate-pulse rounded-full bg-red-500" aria-hidden />
            <span className="font-medium">녹음 중 {fmtSec(rec.seconds)}</span>
            <span className="truncate text-muted">고른 탭에서 재생하세요. 끝나면 정지를 누르거나 브라우저의 공유 중지를 누르세요.</span>
            <button
              type="button"
              onClick={stopRecording}
              className="ml-auto shrink-0 rounded-full bg-red-500 px-4 py-1.5 text-sm font-medium text-white transition hover:bg-red-600"
            >
              정지
            </button>
          </div>
        ) : (
          <>
        {canRecord && !file && (
          <button
            type="button"
            onClick={() => void startRecording()}
            aria-label="탭 소리 녹음"
            title="다른 탭(유튜브 등)에서 나는 소리를 녹음해 변환합니다 (PC 크롬·엣지, 최대 10분)"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-line text-lg text-muted transition hover:border-accent hover:text-accent-ink"
          >
            🎙
          </button>
        )}
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          aria-label="음원·동영상 또는 코드 악보 올리기"
          title="음원·동영상(mp3·wav·m4a·aac·ogg·flac·mp4·mov·webm, 10분·300MB 이하)과 코드 악보(사진·PDF·txt)를 올릴 수 있습니다"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full border border-line text-xl text-muted transition hover:border-accent hover:text-accent-ink"
        >
          +
        </button>
        <textarea
          ref={textRef}
          value={text}
          onChange={(e) => {
            setText(e.target.value);
            e.target.style.height = "auto";
            e.target.style.height = `${Math.min(e.target.scrollHeight, 160)}px`;
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
              e.preventDefault();
              send({ text });
            }
          }}
          rows={1}
          placeholder={file ? "원하는 편성을 적거나 그냥 보내세요" : docked ? "고칠 곳을 말해 주세요" : "음원을 올리거나 링크를 붙여 넣으세요"}
          className="max-h-40 min-h-10 flex-1 resize-none bg-transparent px-2 py-2 text-[15px] outline-none placeholder:text-muted"
        />
        <button
          type="button"
          onClick={() => send({ text })}
          disabled={thinking || looking || working > 0 || (!text.trim() && !file && sheets.length === 0)}
          aria-label="보내기"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-accent text-white transition hover:bg-accent-ink disabled:cursor-not-allowed disabled:opacity-30"
        >
          ↑
        </button>
          </>
        )}
      </div>
    </div>
  );

  return (
    <div className={`mx-auto flex min-h-full w-full flex-col ${hero && !source ? "max-w-5xl px-5 py-8 sm:px-8 lg:justify-center lg:py-12" : `max-w-3xl ${docked ? "px-3 pt-3" : `px-4 ${empty ? "justify-center py-10" : "py-6"}`}`}`}>
      {wizard && (
        <StartWizard
          file={file && !file.score ? file : null}
          looking={looking}
          link={wizard.link}
          focusLink={wizard.focusLink}
          startAt={wizard.startAt}
          error={error}
          canRecord={canRecord}
          plan={{ member: !!currentProfile(), credits: currentProfile()?.credits ?? null }}
          onPickFile={(f) => void pick(f)}
          onRecord={() => {
            setWizard(null);
            void startRecording();
          }}
          onClose={() => setWizard(null)}
          onChat={() => {
            setWizard(null);
            textRef.current?.focus();
          }}
          onStart={startFromWizard}
        />
      )}
      {empty && docked ? (
        <section className="flex-1 space-y-2 break-keep pb-3 text-sm">
          <p className="text-muted">
            악보를 보면서 말로 고치거나 편곡할 수 있어요. 마디를 골라 두면 &ldquo;이 부분&rdquo;이 그 마디입니다
            {viewing?.selection ? (
              <b className="text-foreground">
                {" "}
                (지금 {viewing.selection.bar}
                {viewing.selection.barEnd > viewing.selection.bar ? `~${viewing.selection.barEnd}` : ""}마디)
              </b>
            ) : null}
            .
          </p>
          <div className="flex flex-wrap gap-1.5">
            {["이 부분을 쉽게 해 줘", "피아노 한 대로 편곡해 줘", "부르기 편하게 두 반음 내려 줘"].map((q) => (
              <button
                key={q}
                type="button"
                disabled={thinking}
                onClick={() => send({ text: q })}
                className="rounded-full border border-line px-3 py-1 text-xs transition hover:border-accent hover:text-accent-ink"
              >
                {q}
              </button>
            ))}
          </div>
        </section>
      ) : empty && !source ? (
        <section className="home-intro mb-6 break-keep" aria-label="소리악보 시작하기">
          <div className="home-hero-grid">
            <div className="home-hero-copy">
              <div className="home-kicker"><span aria-hidden="true" /> 음악을 위한 작은 작업실</div>
              <h1>좋아하는 소리,<br /><span>나만의 악보로.</span></h1>
              <p>음원이나 영상에서 악보를 만들고,<br className="hidden sm:block" /> 원하는 악기로 편곡해 보세요.</p>
              <div className="home-actions">
                <button type="button" onClick={() => setWizard({ startAt: "source" })} className="home-primary">
                  악보 만들기 <span aria-hidden="true">↗</span>
                </button>
                <button type="button" onClick={() => inputRef.current?.click()} className="home-secondary">
                  <span aria-hidden="true">＋</span> 파일 바로 올리기
                </button>
                <button type="button" onClick={() => setWizard({ startAt: "source", focusLink: true })} className="home-secondary">
                  <span aria-hidden="true">↗</span> 유튜브 링크로 시작
                </button>
              </div>
              <p className="home-formats">음원 · 동영상 · 악보 사진 · PDF · MusicXML</p>
            </div>
            <div className="home-art" aria-hidden="true">
              <div className="home-art-top"><span>소리에서 악보까지</span><span>♫</span></div>
              <div className="home-wave">
                {[12, 22, 34, 19, 44, 62, 31, 49, 72, 40, 57, 26, 65, 38, 53, 24, 42, 68, 35, 49, 22, 39, 16].map((h, i) => <i key={i} style={{ height: `${h}%` }} />)}
              </div>
              <div className="home-art-line"><span>들리는 순간을</span><span>연주할 수 있도록</span></div>
              <div className="home-staff"><span>♪</span><span>♩</span><span>♫</span><span>♪</span></div>
              <div className="home-art-bottom"><span>듣고</span><span>다듬고</span><span>연주하기</span></div>
            </div>
          </div>
          <div className="home-features" aria-label="소리악보로 할 수 있는 일">
            <div><span>01</span><p><strong>소리를 악보로</strong><small>좋아하는 곡을 올려 시작해요</small></p></div>
            <div><span>02</span><p><strong>원하는 편성으로</strong><small>혼자서도, 함께 연주할 때도</small></p></div>
            <div><span>03</span><p><strong>듣고 직접 다듬기</strong><small>마디를 비교하고 편집해요</small></p></div>
          </div>
          <div className="home-chat-label"><span>무엇을 만들고 싶으세요?</span><span>파일이나 링크를 보내거나 편하게 물어보세요</span></div>
        </section>
      ) : empty ? (
        <section className="mb-6 break-keep text-center">
          <h1 className="text-2xl font-bold tracking-tight md:text-3xl">
            {source ? `「${source.title}」를 어떤 악기로 바꿀까요?` : site.tagline}
          </h1>
          <p className="mx-auto mt-3 max-w-md text-sm leading-relaxed text-muted">
            {source
              ? "예: \"피아노로 칠 거예요\", \"바이올린 둘이서\", \"선율은 플루트, 반주는 기타\" — 편곡은 제가 정해 드리고, 몇 초면 새 악보가 나옵니다."
              : "+ 버튼으로 음원·동영상을 올리면 악보로 만들고, 원하는 악기 편성으로 편곡해 드립니다. 음원이 없으면 악보 사진·PDF·MusicXML 을 올려도 돼요. 편곡을 몰라도 됩니다 — \"피아노로 칠 거예요\", \"플루트랑 첼로로\"처럼 연주할 악기만 말씀하시면 돼요."}
          </p>
          {!source && (
            <button
              type="button"
              onClick={() => setWizard({ startAt: "source" })}
              className="mt-5 rounded-full bg-accent px-5 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-accent-ink"
            >
              단계별로 악보 만들기
            </button>
          )}
        </section>
      ) : (
        <div className="flex-1 space-y-4 pb-4">
          {messages.map((m, i) => {
            const blocks = m.content;
            if (m.role === "user") {
              const texts = blocks.filter((b): b is { type: "text"; text: string } => b.type === "text");
              if (texts.length === 0) return null; // 도구 결과만 있는 메시지는 화면에 보이지 않음
              return (
                <div key={i} className="flex flex-col items-end gap-1.5">
                  {texts.map((b, j) =>
                    b.text.startsWith(SOURCE_PREFIX) ? (
                      <span key={j} className="inline-flex items-center gap-2 rounded-xl border border-line bg-paper px-3 py-1.5 text-sm">
                        <span aria-hidden>🎼</span>
                        {source?.title ?? b.text.slice(SOURCE_PREFIX.length)}
                      </span>
                    ) : b.text.startsWith(SHEET_PREFIX) ? (
                      <span key={j} className="inline-flex items-center gap-2 rounded-xl border border-line bg-paper px-3 py-1.5 text-sm">
                        <span aria-hidden>📄</span>
                        악보 · {b.text.slice(SHEET_PREFIX.length)}
                      </span>
                    ) : b.text.startsWith("[코드 악보 내용") ? null : b.text.startsWith(ATTACH_PREFIX) || b.text.startsWith(SCORE_PREFIX) ? (
                      <span key={j} className="inline-flex items-center gap-2 rounded-xl border border-line bg-paper px-3 py-1.5 text-sm">
                        <span aria-hidden>{b.text.startsWith(SCORE_PREFIX) ? "🎼" : "🎵"}</span>
                        {b.text.slice(b.text.startsWith(SCORE_PREFIX) ? SCORE_PREFIX.length : ATTACH_PREFIX.length)}
                      </span>
                    ) : (
                      <div key={j} className="max-w-[85%] whitespace-pre-wrap rounded-2xl bg-paper px-4 py-2.5 text-[15px]">
                        {b.text}
                      </div>
                    ),
                  )}
                </div>
              );
            }
            return (
              <div key={i} className="space-y-3">
                {(blocks as unknown as AssistantBlock[]).map((b, j) => {
                  if (b.type === "text" && b.text.trim()) {
                    return (
                      <p key={j} className="whitespace-pre-wrap text-[15px] leading-relaxed">
                        {b.text}
                      </p>
                    );
                  }
                  if (b.type === "tool_use" && b.name === "ask_choices") {
                    const input = b.input as ChoicesInput;
                    const active = i === lastIndex && pending.some((p) => p.id === b.id) && !thinking;
                    return (
                      <div key={j}>
                        {input.question && <p className="mb-2 text-[15px] font-medium">{input.question}</p>}
                        <div className="flex flex-wrap gap-2">
                          {input.options?.map((o) => (
                            <button
                              key={o.value}
                              type="button"
                              disabled={!active}
                              onClick={() => send({ choice: o })}
                              className="rounded-full border border-line px-4 py-1.5 text-sm transition enabled:hover:border-accent enabled:hover:bg-paper enabled:hover:text-accent-ink disabled:opacity-50"
                            >
                              {o.label}
                            </button>
                          ))}
                        </div>
                      </div>
                    );
                  }
                  if (b.type === "tool_use" && TOOL_NAMES.has(b.name)) {
                    const run = runs[b.id];
                    if (!run) return null;
                    if (run.state === "failed") {
                      return (
                        <p key={j} className="text-sm text-red-600">
                          {b.name === "relisten_bars" ? "원음을 다시 듣지 못했습니다" : b.name === "edit_score" || b.name === "arrange_bars" ? "수정을 적용하지 못했습니다" : `${b.name === "rearrange" ? "편곡을" : "변환을"} 시작하지 못했습니다`}: {run.error}
                        </p>
                      );
                    }
                    if (run.state === "waiting") {
                      return (
                        <p key={j} className="text-sm text-muted" role="status">
                          앞의 수정이 끝나면 이어서 적용합니다…
                        </p>
                      );
                    }
                    if (run.state === "edited") {
                      return (
                        <div key={j} className="rounded-xl border border-line bg-white px-3 py-2 text-xs text-muted shadow-sm">
                          <span className="font-medium text-foreground">악보 수정</span>
                          {run.summary.length ? (
                            <ul className="mt-1 list-disc space-y-0.5 pl-4">
                              {run.summary.map((s, k) => (
                                <li key={k}>{s}</li>
                              ))}
                            </ul>
                          ) : (
                            <span className="ml-2">수정 전으로 되돌림</span>
                          )}
                        </div>
                      );
                    }
                    if (run.state === "uploading") {
                      const input = b.input as StartInput;
                      return (
                        <JobCard
                          key={j}
                          apiUrl=""
                          uploadRatio={run.ratio}
                          item={{
                            jobId: b.id,
                            title: run.title,
                            arrangement: input.arrangement,
                            level: input.level,
                            description: labelOf(input.arrangement, input.arrangement === "custom" ? input.parts : []),
                            createdAt: new Date().toISOString(),
                            status: "running",
                          }}
                        />
                      );
                    }
                    const item = items.find((h) => h.jobId === run.jobId);
                    if (!item?.apiUrl) return null;
                    return (
                      <JobCard
                        key={run.jobId}
                        item={item}
                        apiUrl={item.apiUrl}
                        compact
                        onOpen={onOpenJob ? () => onOpenJob(item.jobId) : undefined}
                        onStatus={(s) => {
                          if (s.status === "done" || s.status === "error") history.update(item.jobId, { status: s.status });
                          // 링크 채보는 서버가 받은 뒤에야 제목(영상 제목)을 안다
                          if (s.title && s.title !== item.title && item.title === "링크 곡") history.update(item.jobId, { title: s.title });
                        }}
                      />
                    );
                  }
                  return null;
                })}
              </div>
            );
          })}
          {thinking && (
            <div className="flex gap-1 py-2" aria-label="답변 쓰는 중">
              <span className="h-2 w-2 animate-bounce rounded-full bg-muted/60 [animation-delay:-0.3s]" />
              <span className="h-2 w-2 animate-bounce rounded-full bg-muted/60 [animation-delay:-0.15s]" />
              <span className="h-2 w-2 animate-bounce rounded-full bg-muted/60" />
            </div>
          )}
          <div ref={bottomRef} />
        </div>
      )}

      <div className={hero ? "" : "sticky bottom-0 bg-background/90 pb-2 pt-2 backdrop-blur"}>
        {error && <p className="mb-2 px-2 text-sm text-red-600">{error}</p>}
        {composer}
      </div>
    </div>
  );
}
