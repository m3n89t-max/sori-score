"use client";

import type { Arrangement, Instrument, Level, PartSpec } from "./site";

/** 변환 서버와 주고받는 작업 상태 (engine/modal_app.py 의 get_job 응답) */
export type JobStatus = {
  job_id: string;
  status: "queued" | "extracting" | "separating" | "transcribing" | "arranging" | "rendering" | "done" | "error";
  progress: number;
  message: string | null;
  eta_seconds: number | null;
  error: string | null;
  title: string;
  arrangement: Arrangement;
  instrument: Instrument;
  level: Level;
  duration: number;
  files: Record<string, string> | null;
  summary: Record<string, unknown> | null;
  timings: Record<string, number> | null;
  seconds: number | null;
  queue_position?: number;
  parts?: PartSpec[] | null;
  source_job?: string | null;
};

export type FileKind = "musicxml" | "midi" | "pdf" | "tab_pdf" | "gp5" | "analysis";

export type UploadOptions = {
  arrangement: Arrangement;
  instrument: Instrument;
  level: Level;
  title: string;
  request?: string; // 요청 문장 — 지금은 저장만 (3단계에서 Claude API 로 해석)
  parts?: PartSpec[]; // arrangement === "custom" 일 때 역할별 악기
  chordSheet?: string[]; // 코드 악보에서 읽은 코드 (연주 순서)
};

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

async function readError(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.json()) as { detail?: string; error?: string };
    return body.detail ?? body.error ?? fallback;
  } catch {
    return fallback;
  }
}

export type Quota = { used: number; limit: number; remaining: number; resets_at: number | null };

/** 1) Next.js 서버에서 업로드 티켓을 받는다 (여기서 사용량 제한이 걸린다 — 초과면 429). */
export async function createTicket(): Promise<{ ticket: string; apiUrl: string; quota: Quota | null }> {
  const res = await fetch("/api/tickets", { method: "POST" });
  if (!res.ok) throw new ApiError(await readError(res, "티켓을 받지 못했습니다"), res.status);
  return res.json();
}

/** 오늘 남은 사용량 */
export async function getQuota(): Promise<Quota> {
  const res = await fetch("/api/quota", { cache: "no-store" });
  if (!res.ok) throw new ApiError("사용량을 읽지 못했습니다", res.status);
  return res.json();
}

/** 2) 티켓으로 변환 서버에 파일을 직접 올린다. 진행률 콜백은 0~1. */
export function uploadJob(
  apiUrl: string,
  ticket: string,
  file: File,
  opts: UploadOptions,
  onProgress?: (ratio: number) => void,
): Promise<{ job_id: string; access_key: string; quota: Quota | null }> {
  const form = new FormData();
  form.append("file", file, file.name);
  form.append("arrangement", opts.arrangement);
  form.append("instrument", opts.instrument);
  form.append("level", opts.level);
  form.append("title", opts.title);
  if (opts.parts) form.append("parts", JSON.stringify(opts.parts));
  if (opts.chordSheet?.length) form.append("chord_sheet", JSON.stringify(opts.chordSheet));
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${apiUrl}/jobs`);
    xhr.setRequestHeader("X-Upload-Ticket", ticket);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total);
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(JSON.parse(xhr.responseText));
      } else {
        let msg = `업로드 실패 (${xhr.status})`;
        try {
          msg = (JSON.parse(xhr.responseText) as { detail?: string }).detail ?? msg;
        } catch {
          /* 본문이 JSON 이 아니면 기본 문구 */
        }
        reject(new ApiError(msg, xhr.status));
      }
    };
    xhr.onerror = () => reject(new ApiError("네트워크 오류로 업로드하지 못했습니다", 0));
    xhr.send(form);
  });
}

/** 끝난 곡을 다른 편성으로 다시 편곡 (2-3) — 악기 분리·채보 없이 몇 초. 하루 사용량을 쓰지 않는다. */
export async function arrangeJob(
  apiUrl: string,
  jobId: string,
  accessKey: string,
  body: { arrangement: Arrangement; instrument: Instrument; level: Level; parts?: PartSpec[]; title?: string; chord_sheet?: string[] },
): Promise<{ job_id: string; access_key: string }> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}/arrange`, {
    method: "POST",
    headers: { "X-Access-Key": accessKey, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new ApiError(await readError(res, "다시 편곡하지 못했습니다"), res.status);
  return res.json();
}

/** 3) 작업 상태 조회 — access_key 로 그 작업만 읽는다. */
export async function getJob(apiUrl: string, jobId: string, accessKey: string): Promise<JobStatus> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}`, { headers: { "X-Access-Key": accessKey }, cache: "no-store" });
  if (!res.ok) throw new ApiError(await readError(res, "작업 상태를 읽지 못했습니다"), res.status);
  return res.json();
}

/** 실패한 작업을 같은 입력으로 다시 돌린다 (입력 파일은 서버에 남아 있다). */
export async function retryJob(apiUrl: string, jobId: string, accessKey: string): Promise<void> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}/retry`, { method: "POST", headers: { "X-Access-Key": accessKey } });
  if (!res.ok) throw new ApiError(await readError(res, "다시 시도하지 못했습니다"), res.status);
}

/** 4) 결과 파일 주소 — <a href> 로 바로 내려받을 수 있게 key 를 쿼리로 붙인다. */
export function fileUrl(apiUrl: string, jobId: string, accessKey: string, kind: FileKind): string {
  return `${apiUrl}/jobs/${jobId}/files/${kind}?key=${encodeURIComponent(accessKey)}`;
}

/** 브라우저에서 음원·동영상 길이(초)를 읽는다. 못 읽으면 null (서버가 다시 검사한다). */
export function readMediaDuration(file: File): Promise<number | null> {
  return new Promise((resolve) => {
    const url = URL.createObjectURL(file);
    const el = document.createElement(file.type.startsWith("video/") || /\.(mp4|mov)$/i.test(file.name) ? "video" : "audio");
    const done = (v: number | null) => {
      URL.revokeObjectURL(url);
      resolve(v);
    };
    el.preload = "metadata";
    el.onloadedmetadata = () => done(Number.isFinite(el.duration) ? el.duration : null);
    el.onerror = () => done(null);
    el.src = url;
  });
}
