"use client";

import { useEffect, useRef, useState } from "react";
import JobCard from "./JobCard";
import { arrangeJob, attachJob, createTicket, readMediaDuration, refundTicket, uploadJob, uploadJobFromLink } from "@/lib/api";
import { refreshProfile } from "@/lib/auth";
import type { ApiBlock, ApiMessage, AssistantBlock, ChatResponse, ChoicesInput, RearrangeInput, StartInput } from "@/lib/chat";
import { history, useHistory } from "@/lib/history";
import { isSheetFile, readSheet, SHEET_ACCEPT, SHEET_MAX_FILES, type SheetAttachment } from "@/lib/sheet";
import { ARRANGEMENTS, describeParts, findMediaLink, isYouTubeLink, LINK_NOTICE, site, UPLOAD_LIMITS } from "@/lib/site";

type Props = {
  /** 사용자가 처음 말을 걸었을 때 (새로 고침 복원 기능이 대화를 가리지 않도록 페이지에 알림) */
  onFirstMessage?: () => void;
  /** 지난 변환을 다른 편성으로 바꾸려고 연 대화 (사이드바의 "다른 악기로 편곡") */
  source?: { jobId: string; title: string };
};

/** start_transcription 도구 하나의 실행 상태 (tool_use id 별) */
type Run = { state: "uploading"; ratio: number; title: string } | { state: "started"; jobId: string } | { state: "failed"; error: string };

type ToolUse = Extract<AssistantBlock, { type: "tool_use" }>;

function fmtBytes(n: number) {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)}MB` : `${Math.round(n / 1024)}KB`;
}
function fmtSec(s: number) {
  return `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초`;
}
const ATTACH_PREFIX = "[첨부 파일] ";
const SOURCE_PREFIX = "[편곡할 곡] ";
const SHEET_PREFIX = "[코드 악보] ";
const LINK_PREFIX = "[링크] ";
const LINK_NOTICE_KEY = "sori.link.notice.v1"; // 링크 채보 안내 문구를 확인한 브라우저
const TOOL_NAMES = new Set(["start_transcription", "rearrange"]);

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
export default function Chat({ onFirstMessage, source }: Props) {
  const items = useHistory();
  const [messages, setMessages] = useState<ApiMessage[]>([]);
  const [runs, setRuns] = useState<Record<string, Run>>({});
  const [file, setFile] = useState<{ file: File; duration: number | null } | null>(null);
  const [sheets, setSheets] = useState<SheetAttachment[]>([]);
  const [text, setText] = useState("");
  // 링크 채보 안내 문구: 처음 링크를 붙이면 보여 주고 "확인했어요"를 눌러야 보낸다 (보내려던 글을 들고 있는다)
  const [linkNotice, setLinkNotice] = useState<{ text: string; link: string } | null>(null);
  const [thinking, setThinking] = useState(false);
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
        body: JSON.stringify({ messages: next }),
      });
      const body = (await res.json()) as ChatResponse;
      if (!res.ok || "error" in body) throw new Error("error" in body ? body.error : `오류 (${res.status})`);
      const withReply: ApiMessage[] = [...next, { role: "assistant", content: body.content as unknown as ApiBlock[] }];
      setMessages(withReply);
      const action = body.content.find((b): b is ToolUse => b.type === "tool_use" && TOOL_NAMES.has(b.name));
      if (action) void (action.name === "rearrange" ? runRearrange(action, withReply) : runStart(action, withReply));
    } catch (e) {
      setError(e instanceof Error ? e.message : "AI 응답을 받지 못했습니다");
    } finally {
      setThinking(false);
    }
  }

  /** AI 가 변환을 시작하라고 하면: 업로드 → 작업 카드 → 결과를 AI 에게 알려 마무리 한 마디를 받는다 */
  async function runStart(tool: ToolUse, current: ApiMessage[]) {
    if (startedRef.current.has(tool.id)) return;
    startedRef.current.add(tool.id);
    const input = tool.input as StartInput;
    // 링크 채보 (2-4): 파일이 없고 AI 가 source_url 을 줬으면(대화에 [링크] 가 있었을 때) 서버가 링크에서 소리를 받는다
    const link = !file ? findMediaLink(input.source_url?.trim() ?? "") : null;
    let result: { content: string; is_error?: boolean };
    if (!file && !link) {
      setRuns((r) => ({ ...r, [tool.id]: { state: "failed", error: "첨부된 파일이 없습니다" } }));
      result = { content: "첨부된 파일도 링크도 없어 시작하지 못했습니다. 사용자에게 + 버튼으로 파일을 올리거나 링크를 붙여 달라고 안내하세요.", is_error: true };
    } else {
      const title = input.title?.trim() || (file ? file.file.name.replace(/\.[^.]+$/, "") : "링크 곡");
      setRuns((r) => ({ ...r, [tool.id]: { state: "uploading", ratio: 0, title } }));
      let pending: Awaited<ReturnType<typeof createTicket>> | null = null;
      try {
        const t = await createTicket({ title, arrangement: input.arrangement });
        pending = t;
        const { ticket, apiUrl, plan } = t;
        const parts = input.arrangement === "custom" ? input.parts : undefined;
        const chordSheet = input.chord_sheet?.length ? input.chord_sheet : undefined;
        const opts = { arrangement: input.arrangement, instrument: input.instrument, level: input.level, title, parts, chordSheet };
        const { job_id, access_key } = file
          ? await uploadJob(apiUrl, ticket, file.file, opts, (ratio) =>
              setRuns((r) => ({ ...r, [tool.id]: { state: "uploading", ratio, title } })),
            )
          : await uploadJobFromLink(apiUrl, ticket, link!, opts);
        pending = null;
        if (plan === "member") void attachJob(job_id);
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
        result = {
          content:
            plan === "preview"
              ? `변환을 시작했습니다 (작업 ${job_id}). 비회원 맛보기라 결과는 악보 앞부분만 보입니다 — 회원가입(구글·카카오)하면 2곡을 전체 악보·재생·내려받기로 쓸 수 있다고 한 줄로 알려 주세요.`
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
    await ask([
      ...current,
      { role: "user", content: [{ type: "tool_result", tool_use_id: tool.id, content: result.content, is_error: result.is_error }] },
    ]);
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
        const { job_id, access_key } = await arrangeJob(src.apiUrl, src.jobId, src.accessKey, {
          arrangement: input.arrangement,
          instrument: input.instrument,
          level: input.level,
          parts,
          title: src.title,
          chord_sheet: input.chord_sheet?.length ? input.chord_sheet : undefined,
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
        setRuns((r) => ({ ...r, [tool.id]: { state: "started", jobId: job_id } }));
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

  /** 사용자 입력(글 또는 버튼 선택)을 보낸다. 대기 중인 도구 호출에는 결과를 붙여 대화 형식을 맞춘다. */
  function send(opts: { text?: string; choice?: { label: string; value: string }; linkAccepted?: boolean }) {
    if (thinking) return;
    const typed = opts.text?.trim() ?? "";
    // 링크 채보 (2-4): 글에 변환할 수 있는 링크가 있으면 [링크] 로 표시해 AI 에게 알린다. 처음엔 안내 문구부터.
    const link = !file && typed ? findMediaLink(typed) : null;
    if (link && !opts.linkAccepted && typeof window !== "undefined" && window.localStorage.getItem(LINK_NOTICE_KEY) !== "1") {
      setLinkNotice({ text: typed, link });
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
    const isNewAttachment = file && !messages.some((m) => JSON.stringify(m.content).includes(`${ATTACH_PREFIX}${file.file.name}`));
    if (isNewAttachment && file) {
      content.push({
        type: "text",
        text: `${ATTACH_PREFIX}${file.file.name} (${fmtBytes(file.file.size)}${file.duration !== null ? `, ${fmtSec(file.duration)}` : ""})`,
      });
    }
    if (sheets.length) {
      content.push({ type: "text", text: `${SHEET_PREFIX}${sheets.map((s) => s.name).join(", ")}` });
      for (const s of sheets) content.push(...s.blocks);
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

  async function pick(f: File | undefined) {
    setError(null);
    if (!f) return;
    const ext = `.${f.name.split(".").pop()?.toLowerCase() ?? ""}`;
    if (isSheetFile(f.name)) {
      if (sheets.length >= SHEET_MAX_FILES) {
        setError(`코드 악보는 한 번에 ${SHEET_MAX_FILES}장까지 올릴 수 있습니다.`);
        return;
      }
      try {
        const s = await readSheet(f);
        setSheets((cur) => [...cur, s].slice(0, SHEET_MAX_FILES));
        textRef.current?.focus();
      } catch (e) {
        setError(e instanceof Error ? e.message : "코드 악보를 읽지 못했습니다");
      }
      return;
    }
    if (!(UPLOAD_LIMITS.accept as readonly string[]).includes(ext)) {
      setError(`지원하지 않는 형식입니다. 음원 ${UPLOAD_LIMITS.accept.join(", ")} 또는 코드 악보 ${SHEET_ACCEPT.join(", ")} 파일을 올려 주세요.`);
      return;
    }
    if (f.size > UPLOAD_LIMITS.maxBytes) {
      setError(`파일이 ${fmtBytes(f.size)} 입니다. 50MB 이하만 올릴 수 있습니다.`);
      return;
    }
    const duration = await readMediaDuration(f);
    if (duration !== null && duration > UPLOAD_LIMITS.maxSeconds) {
      setError(`길이가 ${fmtSec(duration)} 입니다. 10분 이하 음원만 올릴 수 있습니다.`);
      return;
    }
    setFile({ file: f, duration });
    textRef.current?.focus();
  }

  const empty = messages.length === 0;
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
              <span className="shrink-0 text-xs text-muted">코드 악보</span>
              <button
                type="button"
                onClick={() => setSheets((cur) => cur.filter((_, j) => j !== i))}
                aria-label="코드 악보 첨부 취소"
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
            <span aria-hidden>🎵</span>
            <span className="truncate">{file.file.name}</span>
            <span className="shrink-0 text-xs text-muted">
              {fmtBytes(file.file.size)}
              {file.duration !== null && ` · ${fmtSec(file.duration)}`}
            </span>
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
            {isYouTubeLink(linkNotice.link) && (
              <li>유튜브는 서버 접근을 막아 실패할 수 있습니다. 본인 영상이면 유튜브 스튜디오에서 내려받아 파일로 올리는 쪽이 확실합니다.</li>
            )}
          </ul>
          <div className="mt-2.5 flex gap-2">
            <button
              type="button"
              onClick={() => {
                window.localStorage.setItem(LINK_NOTICE_KEY, "1");
                const pending = linkNotice.text;
                setLinkNotice(null);
                send({ text: pending, linkAccepted: true });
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
          accept={[...UPLOAD_LIMITS.acceptAttr, "image/*", "application/pdf", "text/plain", ...UPLOAD_LIMITS.accept, ...SHEET_ACCEPT].join(",")}
          multiple
          className="hidden"
          onChange={(e) => {
            void pickMany(e.target.files);
            e.target.value = "";
          }}
        />
        <button
          type="button"
          onClick={() => inputRef.current?.click()}
          aria-label="음원·동영상 또는 코드 악보 올리기"
          title="음원·동영상(mp3·wav·m4a·aac·ogg·flac·mp4·mov·webm, 10분·50MB 이하)과 코드 악보(사진·PDF·txt)를 올릴 수 있습니다"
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
          placeholder={file ? "원하는 편성을 적거나 그냥 보내세요" : "음원을 올리거나 링크를 붙여 넣으세요"}
          className="max-h-40 min-h-10 flex-1 resize-none bg-transparent px-2 py-2 text-[15px] outline-none placeholder:text-muted"
        />
        <button
          type="button"
          onClick={() => send({ text })}
          disabled={thinking || (!text.trim() && !file && sheets.length === 0)}
          aria-label="보내기"
          className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-accent text-white transition hover:bg-accent-ink disabled:cursor-not-allowed disabled:opacity-30"
        >
          ↑
        </button>
      </div>
    </div>
  );

  return (
    <div className={`mx-auto flex min-h-full w-full max-w-3xl flex-col px-4 ${empty ? "justify-center py-10" : "py-6"}`}>
      {empty ? (
        <section className="mb-6 break-keep text-center">
          <h1 className="text-2xl font-bold tracking-tight md:text-3xl">
            {source ? `「${source.title}」를 어떤 악기로 바꿀까요?` : site.tagline}
          </h1>
          <p className="mx-auto mt-3 max-w-md text-sm leading-relaxed text-muted">
            {source
              ? "예: 멜로디는 플루트, 반주는 피아노, 베이스는 첼로 — 몇 초면 새 악보가 나옵니다."
              : "+ 버튼으로 음원·동영상을 올리면, 몇 가지를 여쭤본 뒤 악보로 만들어 드립니다. 코드가 적힌 악보 사진이나 PDF 를 같이 올리면 그 코드로 맞춰 드려요."}
          </p>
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
                        코드 악보 · {b.text.slice(SHEET_PREFIX.length)}
                      </span>
                    ) : b.text.startsWith("[코드 악보 내용") ? null : b.text.startsWith(ATTACH_PREFIX) ? (
                      <span key={j} className="inline-flex items-center gap-2 rounded-xl border border-line bg-paper px-3 py-1.5 text-sm">
                        <span aria-hidden>🎵</span>
                        {b.text.slice(ATTACH_PREFIX.length)}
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
                          {b.name === "rearrange" ? "편곡을" : "변환을"} 시작하지 못했습니다: {run.error}
                        </p>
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

      <div className={empty ? "" : "sticky bottom-0 bg-background/90 pb-2 pt-2 backdrop-blur"}>
        {error && <p className="mb-2 px-2 text-sm text-red-600">{error}</p>}
        {composer}
        <p className="mt-2 break-keep text-center text-[11px] text-muted">
          본인에게 권리가 있거나 허락받은 음원만 올려 주세요. 결과 파일은 30일 뒤 삭제됩니다.
        </p>
      </div>
    </div>
  );
}
