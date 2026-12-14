"use client";

import { useCallback, useEffect, useState } from "react";
import ResultPanel from "./ResultPanel";
import { getJob, retryJob, type JobStatus } from "@/lib/api";
import { ARRANGEMENTS, LEVELS } from "@/lib/site";
import type { HistoryItem } from "@/lib/history";

type Props = {
  item: HistoryItem;
  apiUrl: string;
  uploadRatio?: number | null; // 업로드 중이면 0~1
  onStatus?: (s: JobStatus) => void;
  /** 대화 안의 작은 카드: 악보는 그리지 않고 "악보 보기" 버튼으로 오른쪽 패널을 연다 (3-3) */
  compact?: boolean;
  onOpen?: () => void;
};

/** 화면에 보여 주는 5단계. 서버 status → 단계 번호 */
const STEPS = ["업로드", "악기 분리", "음표 변환", "악보 만들기", "PDF"] as const;
const STEPS_SHEET = ["업로드", "악보 읽기", "음표 정리", "악보 만들기", "PDF"] as const;   // 악보 입력 (3-4)
const STEP_OF: Record<JobStatus["status"], number> = {
  queued: 0,
  downloading: 0, // 링크 채보: 서버가 소리를 받는 중 (업로드 칸에 표시)
  extracting: 0,
  separating: 1,
  transcribing: 2,
  arranging: 3,
  rendering: 4,
  done: 5,
  error: -1,
};

const POLL_MS = 3000;

/**
 * 작업 카드: 업로드 진행 → 3초마다 상태 폴링 → 5단계 진행 표시 → 완료/실패(다시 시도).
 * 악보 미리보기·내려받기는 1-6 에서 이 카드 아래에 붙는다.
 */
export default function JobCard({ item, apiUrl, uploadRatio, onStatus, compact, onOpen }: Props) {
  const [status, setStatus] = useState<JobStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [pollKey, setPollKey] = useState(0); // 바뀌면 폴링을 다시 시작

  useEffect(() => {
    if (!item.accessKey || uploadRatio != null) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const s = await getJob(apiUrl, item.jobId, item.accessKey!);
        if (!alive) return;
        setErr(null);
        setStatus(s);
        onStatus?.(s);
        if (s.status !== "done" && s.status !== "error") timer = setTimeout(tick, POLL_MS);
      } catch (e) {
        if (!alive) return;
        setErr(e instanceof Error ? e.message : "상태를 읽지 못했습니다");
        timer = setTimeout(tick, POLL_MS * 3); // 네트워크 문제면 느리게 재시도
      }
    };
    void tick();
    return () => {
      alive = false;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [item.jobId, item.accessKey, uploadRatio, pollKey, item.updatedAt]);   // updatedAt: 부분 수정 뒤 다시 폴링

  const retry = useCallback(async () => {
    if (!item.accessKey) return;
    setRetrying(true);
    try {
      await retryJob(apiUrl, item.jobId, item.accessKey);
      setStatus(null);
      setPollKey((k) => k + 1);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "다시 시도하지 못했습니다");
    } finally {
      setRetrying(false);
    }
  }, [apiUrl, item.jobId, item.accessKey]);

  const arrangement = item.description ?? ARRANGEMENTS.find((a) => a.value === item.arrangement)?.label ?? item.arrangement;
  const level = LEVELS.find((l) => l.value === item.level)?.label ?? item.level;
  const sheet = status?.origin === "sheet";
  const steps = sheet ? STEPS_SHEET : STEPS;
  // 악보 입력은 악기 분리가 없다: 읽기(extracting)→1, 정리(transcribing)→2
  const step = uploadRatio != null ? 0 : status ? (sheet && status.status === "extracting" ? 1 : STEP_OF[status.status]) : 0;

  return (
    <article className="rounded-xl border border-line bg-white p-4 shadow-sm">
      <header className="flex items-baseline justify-between gap-3">
        <h2 className="truncate font-medium">{status?.title || item.title}</h2>
        <span className="shrink-0 text-xs text-muted">
          {arrangement} · {level}
        </span>
      </header>

      {/* 단계 표시 */}
      <ol className="mt-4 grid grid-cols-5 gap-1 text-[11px] sm:text-xs">
        {steps.map((label, i) => {
          const state = step === 5 || i < step ? "done" : i === step && step >= 0 ? "now" : "todo";
          return (
            <li key={label} className="flex flex-col items-center gap-1">
              <span
                className={`h-1.5 w-full rounded-full ${
                  state === "done" ? "bg-accent" : state === "now" ? "animate-pulse bg-accent/60" : "bg-line"
                }`}
              />
              <span className={state === "todo" ? "text-muted" : "text-foreground"}>{label}</span>
            </li>
          );
        })}
      </ol>

      <div className="mt-4 text-sm">
        {uploadRatio != null ? (
          <Bar label={`파일 올리는 중 ${Math.round(uploadRatio * 100)}%`} ratio={uploadRatio} />
        ) : !status ? (
          <p className="text-muted">{err ?? "상태 확인 중…"}</p>
        ) : status.status === "error" ? (
          <div className="flex flex-wrap items-start justify-between gap-3">
            <p className="text-red-600">
              변환에 실패했습니다.
              <span className="mt-1 block break-all text-xs text-muted">{status.error}</span>
            </p>
            <button
              onClick={() => void retry()}
              disabled={retrying}
              className="shrink-0 rounded-lg border border-line px-3 py-1.5 text-sm hover:bg-paper disabled:opacity-50"
            >
              {retrying ? "다시 보내는 중…" : "다시 시도"}
            </button>
          </div>
        ) : status.status === "done" ? (
          compact ? (
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-accent-ink">변환 완료{status.version && status.version > 1 ? ` · 수정 ${status.version - 1}회` : ""}</p>
              {onOpen && (
                <button
                  type="button"
                  onClick={onOpen}
                  className="rounded-lg border border-accent bg-accent px-3 py-1.5 text-sm font-medium text-white transition hover:opacity-90"
                >
                  악보 보기 →
                </button>
              )}
            </div>
          ) : item.accessKey ? (
            <ResultPanel apiUrl={apiUrl} jobId={item.jobId} accessKey={item.accessKey} status={status} />
          ) : (
            <p className="text-accent-ink">변환 완료</p>
          )
        ) : (
          <Bar
            label={[
              status.message ?? status.status,
              status.queue_position ? `앞에 ${status.queue_position}건 대기 중` : null,
              status.eta_seconds ? `약 ${Math.max(1, Math.ceil(status.eta_seconds / 60))}분 남음` : null,
            ]
              .filter(Boolean)
              .join(" · ")}
            ratio={status.progress / 100}
          />
        )}
        {err && status && <p className="mt-2 text-xs text-muted">연결이 불안정합니다: {err}</p>}
      </div>
    </article>
  );
}

function Bar({ label, ratio }: { label: string; ratio: number }) {
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs text-muted">
        <span>{label}</span>
        <span>{Math.round(ratio * 100)}%</span>
      </div>
      <div className="h-1.5 overflow-hidden rounded-full bg-line">
        <div className="h-full bg-accent transition-all" style={{ width: `${Math.max(2, ratio * 100)}%` }} />
      </div>
    </div>
  );
}
