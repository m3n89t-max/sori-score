"use client";

import { useCallback, useEffect, useState } from "react";
import { getJob, retryJob, type JobStatus } from "./api";
import type { HistoryItem } from "./history";

const POLL_MS = 3000;
const POLL_EDIT_MS = 1200; // 수정·다시 편곡은 몇 초면 끝난다

/** 작업 상태 폴링: 끝날 때까지 되풀이해 읽는다. item.updatedAt 이 바뀌면(부분 수정) 다시 시작한다. */
export function useJob(item: HistoryItem, apiUrl: string, opts: { paused?: boolean; onStatus?: (s: JobStatus) => void } = {}) {
  const { paused = false, onStatus } = opts;
  const [status, setStatus] = useState<JobStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [retrying, setRetrying] = useState(false);
  const [pollKey, setPollKey] = useState(0); // 바뀌면 폴링을 다시 시작

  useEffect(() => {
    if (!item.accessKey || paused) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      try {
        const s = await getJob(apiUrl, item.jobId, item.accessKey!);
        if (!alive) return;
        setErr(null);
        setStatus(s);
        onStatus?.(s);
        if (s.status !== "done" && s.status !== "error")
          timer = setTimeout(tick, s.status === "arranging" || s.status === "rendering" ? POLL_EDIT_MS : POLL_MS);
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
  }, [item.jobId, item.accessKey, paused, pollKey, item.updatedAt]);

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

  return { status, err, retry, retrying };
}
