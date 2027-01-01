"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError, getJob, retryJob, type JobStatus } from "./api";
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
    const accessKey = item.accessKey;
    if (!accessKey || paused) return;
    let finished = false;
    let request: AbortController | null = null;
    let timer: ReturnType<typeof setTimeout>;
    const canPoll = () => !document.hidden && navigator.onLine;
    const tick = async () => {
      if (finished || request || !canPoll()) return;
      clearTimeout(timer);
      const controller = new AbortController();
      request = controller;
      const timeout = setTimeout(() => controller.abort(), 12_000);
      let delay = POLL_MS;
      try {
        const s = await getJob(apiUrl, item.jobId, accessKey, controller.signal);
        if (request !== controller) return;
        setErr(null);
        setStatus(s);
        finished = s.status === "done" || s.status === "error";
        delay = s.status === "arranging" || s.status === "rendering" ? POLL_EDIT_MS : POLL_MS;
        onStatus?.(s);
      } catch (e) {
        if (request !== controller) return;
        setErr(e instanceof ApiError && [401, 403, 404, 410].includes(e.status)
          ? e.message
          : "연결이 돌아오면 채보 상태를 다시 확인합니다.");
        delay = POLL_MS * 3;
      } finally {
        clearTimeout(timeout);
        if (request === controller) {
          request = null;
          if (!finished && canPoll()) timer = setTimeout(tick, delay);
        }
      }
    };
    const pause = () => {
      clearTimeout(timer);
      const pending = request;
      request = null;
      pending?.abort();
    };
    const onVisibility = () => {
      if (document.hidden) pause();
      else void tick();
    };
    const refresh = () => void tick();
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("online", refresh);
    window.addEventListener("offline", pause);
    window.addEventListener("pageshow", refresh);
    void tick();
    return () => {
      pause();
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("online", refresh);
      window.removeEventListener("offline", pause);
      window.removeEventListener("pageshow", refresh);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 상태 콜백 변경만으로 폴링을 재시작하지 않는다
  }, [apiUrl, item.jobId, item.accessKey, paused, pollKey, item.updatedAt]);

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
