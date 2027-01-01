"use client";

import { authHeader } from "./auth";
import type { Arrangement, Instrument, Level, PartSpec } from "./site";

/** 변환 서버와 주고받는 작업 상태 (engine/modal_app.py 의 get_job 응답) */
export type JobStatus = {
  job_id: string;
  status: "queued" | "downloading" | "extracting" | "separating" | "transcribing" | "arranging" | "rendering" | "done" | "error";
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
  plan?: "full" | "member" | "preview";
  preview_measures?: number; // 맛보기면 내려주는 악보 마디 수
  version?: number; // 부분 수정(3-3)으로 다시 만들 때마다 1씩 오름
  origin?: "audio" | "sheet"; // sheet = 악보 파일·사진에서 (3-4)
  edits?: ScoreEdit[] | null; // 지금까지 누적된 수정
  engine?: string | null; // "muscriptor" = 관리자 시험 엔진으로 채보한 곡
  sound?: boolean | null; // 편곡 참고용 원곡 소리를 보관 중 (3-10)
  edit_error?: string | null; // 마지막 수정을 적용하지 못한 까닭 (악보는 수정 전 그대로)
};

/** 음에 붙이는 표시 (engine/marks.py MARKS) — 같은 표시를 다시 고르면 지워진다 */
export const MARKS = [
  { value: "accent", label: ">", name: "악센트" },
  { value: "staccato", label: "·", name: "스타카토" },
  { value: "tenuto", label: "−", name: "테누토" },
  { value: "marcato", label: "^", name: "마르카토" },
  { value: "fermata", label: "𝄐", name: "늘임표" },
  { value: "harmonic", label: "◇", name: "하모닉" }, // 기타·현악기: 마름모 음머리, TAB 은 손을 대는 프렛
  { value: "slide", label: "↗", name: "슬라이드(다음 음까지)" },
  { value: "slur", label: "⌒", name: "이음줄(다음 음까지)" },
] as const;
/** 기타·베이스·우쿨렐레 주법: 악보 위에 글자로 적힌다 (H·P 는 다음 음까지 이음줄도). range = 고른 마디의 모든 음에도 붙일 수 있음 */
export const TECHS = [
  { value: "hammer", label: "H", name: "해머링(다음 음까지)", range: false },
  { value: "pull", label: "P", name: "풀링(다음 음까지)", range: false },
  { value: "bend", label: "↑full", name: "벤딩 온음", range: false },
  { value: "bend_half", label: "↑½", name: "벤딩 반음", range: false },
  { value: "vibrato", label: "vib.", name: "비브라토", range: true },
  { value: "palm_mute", label: "P.M.", name: "팜뮤트", range: true },
] as const;
export type Mark = (typeof MARKS)[number]["value"] | (typeof TECHS)[number]["value"] | "finger1" | "finger2" | "finger3" | "finger4" | "finger5" | "clear";

/** 악보 부분 수정 한 건 (3-3). 쓰지 않는 값은 비워 둔다. engine/edits.py 와 같은 뜻 */
export type ScoreEdit = {
  op: "set_pitch" | "delete_note" | "transpose" | "clear" | "simplify" | "set_chord" | "remove_part" | "set_tempo" | "set_style"
    | "add_note" | "set_length" | "write_bars" | "transpose_song" | "heard" | "set_tuning" | "set_mark";
  part?: string; // melody·accomp·piano·bass·harmony·drums. 같은 역할이 둘이면 "accomp 1"·"accomp 2" 로 하나만
  bar?: number;
  bar_end?: number;
  index?: number;
  pitch?: string;
  semitones?: number;
  chord?: string;
  beat?: number;
  tempo?: number;
  style?: "auto" | "strum" | "arpeggio" | "block" | "boomchick";
  tuning?: string; // set_tuning: 기타 조율 (lib/tab.ts TUNINGS)
  mark?: Mark; // set_mark: 음에 붙이는 표시 (engine/marks.py). index 0 이면 bar~bar_end 의 모든 음
  note?: number; // set_pitch·delete_note: 화음 안에서 고칠 음 (MIDI 번호). 없으면 맨 윗음
  length?: number; // add_note·set_length: 길이(박)
  notes?: [number, number, number[]][]; // write_bars: [bar 첫 박부터 틱, 길이 틱, 음들]
  // heard (3-17): 원음을 다시 듣고 고친 마디. 서버(engine/relisten.py)가 만들고 화면은 되돌려보내기만 한다
  added?: number;
  removed?: number;
  moved?: number;
  parts?: Record<string, unknown>;
  drop?: Record<string, unknown>;
  beats?: unknown[];
};

/** 다른 편성으로 다시 편곡할 때도 따라가는 수정 (engine/edits.py SONG_OPS) */
export const SONG_OPS: ScoreEdit["op"][] = ["heard", "transpose_song", "set_tempo", "set_chord", "set_style", "set_tuning"];
export const songEdits = (edits?: ScoreEdit[] | null) => (edits ?? []).filter((e) => SONG_OPS.includes(e.op));

export type FileKind = "musicxml" | "midi" | "pdf" | "tab_pdf" | "gp5" | "analysis" | "parts" | "mp3";

export type UploadOptions = {
  arrangement: Arrangement;
  instrument: Instrument;
  level: Level;
  title: string;
  request?: string; // 요청 문장 — 지금은 저장만 (3단계에서 Claude API 로 해석)
  parts?: PartSpec[]; // arrangement === "custom" 일 때 역할별 악기
  chordSheet?: string[]; // 코드 악보에서 읽은 코드 (연주 순서)
  lyricsSheet?: string; // 가사 악보에서 읽은 가사 (부르는 순서)
  sources?: Source[]; // 비우면 엔진이 들리는 악기를 자동 감지, ["guitar"] = 기타 솔로
  pages?: File[]; // 악보 사진이 여러 장일 때 2장째부터 (3-4)
  videoScore?: boolean; // 동영상 화면에 보이는 악보를 그대로 옮김 (3-9)
  clip?: [number, number] | null; // 오디오 자르기: 채보할 구간 [시작 초, 끝 초] (단계별 화면)
};

/** 곡에 들어 있는 파트. 기타는 항상 채보한다(박자 격자의 기준) */
export type Source = "vocals" | "guitar" | "bass" | "drums" | "piano";

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
  code?: string;
}

/** 읽기 요청: 연결이 잠깐 끊기거나 서버가 막 켜지는 중이면(502~504) 두 번 더 해 본다 */
export async function fetchAgain(url: string, init?: RequestInit): Promise<Response> {
  for (let k = 0; ; k++) {
    try {
      const res = await fetch(url, init);
      if (k >= 2 || ![502, 503, 504].includes(res.status)) return res;
    } catch (e) {
      if (k >= 2) throw e;
    }
    await new Promise((r) => setTimeout(r, 700 * (k + 1) ** 2));
  }
}

async function readError(res: Response, fallback: string): Promise<string> {
  try {
    const body = (await res.clone().json()) as { detail?: string; error?: string };
    return body.detail ?? body.error ?? fallback;
  } catch {
    return fallback;
  }
}

export type Quota = { used: number; limit: number; remaining: number; resets_at: number | null };

export type Ticket = { ticket: string; apiUrl: string; plan: "full" | "member" | "preview"; credits: number | null };

/** 1) 업로드 티켓. 회원이면 서버가 남은 곡 1개를 먼저 쓴다 (업로드 실패 시 refundTicket). */
export async function createTicket(info: { title: string; arrangement: string }): Promise<Ticket> {
  const res = await fetch("/api/tickets", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(await authHeader()) },
    body: JSON.stringify(info),
  });
  if (!res.ok) {
    const err = new ApiError(await readError(res, "티켓을 받지 못했습니다"), res.status);
    err.code = ((await res.json().catch(() => ({}))) as { code?: string }).code;
    throw err;
  }
  return res.json();
}

/** 업로드가 실패하면 쓴 곡을 되돌린다 (아직 안 쓴 티켓일 때만 서버가 받아 준다) */
export async function refundTicket(ticket: string): Promise<void> {
  await fetch("/api/account", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(await authHeader()) },
    body: JSON.stringify({ action: "refund", ticket }),
  }).catch(() => {});
}

/** 업로드가 끝난 회원 변환에 작업 번호를 남긴다 (관리 화면 기록) */
/** 편곡 기록 (생태계 1단계): 무엇을 요청했고 어떻게 고쳤고 좋았는지. 실패해도 조용히 넘어간다. */
export type ArrangementLog = {
  kind: "start" | "rearrange" | "edit" | "download" | "feedback";
  job?: string;
  source_job?: string;
  origin?: "audio" | "link" | "sheet" | "score";
  request?: string;
  arrangement?: string;
  instrument?: string;
  level?: string;
  sources?: string[];
  parts?: PartSpec[];
  edits?: ScoreEdit[];
  detail?: string;
  rating?: 1 | -1;
};

export function logArrangement(entry: ArrangementLog): void {
  void (async () => {
    await fetch("/api/log", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(await authHeader()) },
      body: JSON.stringify(entry),
      keepalive: true,
    });
  })().catch(() => {});
}

export async function attachJob(jobId: string): Promise<void> {
  await fetch("/api/account", {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(await authHeader()) },
    body: JSON.stringify({ action: "attach", job: jobId }),
  }).catch(() => {});
}

/** 맛보기 악보를 전체 악보로 (회원 곡 1개) */
export async function unlockJob(jobId: string, title: string): Promise<{ credits: number }> {
  const res = await fetch(`/api/jobs/${jobId}/unlock`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(await authHeader()) },
    body: JSON.stringify({ title }),
  });
  if (!res.ok) throw new ApiError(await readError(res, "전체 악보를 열지 못했습니다"), res.status);
  return res.json();
}

/** 변환 기록 삭제: 변환 서버의 음원·결과 파일까지 지운다 (이미 지워졌으면 그냥 넘어감) */
export async function deleteJob(apiUrl: string, jobId: string, accessKey: string): Promise<void> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}`, { method: "DELETE", headers: { "X-Access-Key": accessKey } });
  if (!res.ok && res.status !== 404) throw new ApiError(await readError(res, "삭제하지 못했습니다"), res.status);
}


/** 악보는 두고 보관 중인 원곡 소리만 지운다 (3-10) */
export async function deleteSound(apiUrl: string, jobId: string, accessKey: string): Promise<void> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}/sound`, { method: "DELETE", headers: { "X-Access-Key": accessKey } });
  if (!res.ok && res.status !== 404) throw new ApiError(await readError(res, "원곡 소리를 지우지 못했습니다"), res.status);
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
  if (opts.lyricsSheet) form.append("lyrics_sheet", opts.lyricsSheet);
  if (opts.sources?.length) form.append("sources", JSON.stringify(opts.sources));
  if (opts.videoScore) form.append("video_score", "true");
  if (opts.clip) {
    form.append("start", opts.clip[0].toFixed(2));
    form.append("end", opts.clip[1].toFixed(2));
  }
  for (const p of opts.pages ?? []) form.append("pages", p, p.name);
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

/** 2) 링크 채보 (2-4): 파일 대신 링크를 보내면 변환 서버가 소리만 받아 같은 파이프라인을 돈다. */
export async function uploadJobFromLink(
  apiUrl: string,
  ticket: string,
  url: string,
  opts: UploadOptions,
): Promise<{ job_id: string; access_key: string; quota: Quota | null }> {
  const form = new FormData();
  form.append("url", url);
  form.append("arrangement", opts.arrangement);
  form.append("instrument", opts.instrument);
  form.append("level", opts.level);
  form.append("title", opts.title);
  if (opts.parts) form.append("parts", JSON.stringify(opts.parts));
  if (opts.chordSheet?.length) form.append("chord_sheet", JSON.stringify(opts.chordSheet));
  if (opts.lyricsSheet) form.append("lyrics_sheet", opts.lyricsSheet);
  if (opts.sources?.length) form.append("sources", JSON.stringify(opts.sources));
  const res = await fetch(`${apiUrl}/jobs/link`, { method: "POST", headers: { "X-Upload-Ticket": ticket }, body: form });
  if (!res.ok) throw new ApiError(await readError(res, `링크 변환 요청 실패 (${res.status})`), res.status);
  return res.json();
}

/** 끝난 곡을 다른 편성으로 다시 편곡 (2-3) — 악기 분리·채보 없이 몇 초. 회원 곡 수를 쓰지 않는다. */
export async function arrangeJob(
  apiUrl: string,
  jobId: string,
  accessKey: string,
  body: { arrangement: Arrangement; instrument: Instrument; level: Level; parts?: PartSpec[]; title?: string; chord_sheet?: string[]; lyrics_sheet?: string; edits?: ScoreEdit[] },
): Promise<{ job_id: string; access_key: string }> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}/arrange`, {
    method: "POST",
    headers: { "X-Access-Key": accessKey, "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new ApiError(await readError(res, "다시 편곡하지 못했습니다"), res.status);
  return res.json();
}

/** 악보 부분 수정 (3-3): 수정 목록을 보내면 같은 편성으로 제자리에서 다시 만든다 (몇 초). 끝나면 status.version 이 오른다. */
export async function editJob(
  apiUrl: string,
  jobId: string,
  accessKey: string,
  edits: ScoreEdit[],
  reset = false,
  trainOk = false, // 채보 품질 개선 참여 (3-13): 동의한 회원이면 고친 마디를 학습 자료로 남긴다
): Promise<{ job_id: string; edits: string[]; count: number }> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}/edit`, {
    method: "POST",
    headers: { "X-Access-Key": accessKey, "Content-Type": "application/json" },
    body: JSON.stringify({ edits, reset, train_ok: trainOk }),
  });
  if (!res.ok) throw new ApiError(await readError(res, "수정을 적용하지 못했습니다"), res.status);
  return res.json();
}

export const MAX_RELISTEN_BARS = 16; // engine/relisten.py MAX_BARS

/** 앞서 보낸 수정·다시 듣기가 끝날 때까지 기다린다. 서버는 한 번에 하나만 받는다 (그 사이에 보내면 409). 첫 채보 중인 곡은 기다리지 않는다. */
export async function waitReady(apiUrl: string, jobId: string, accessKey: string, limitMs = 180_000): Promise<void> {
  const until = Date.now() + limitMs;
  for (;;) {
    const s = await getJob(apiUrl, jobId, accessKey);
    if (s.status === "done") return;
    if (s.status === "error") throw new ApiError("변환에 실패한 곡이라 고칠 수 없습니다", 409);
    if (s.status !== "arranging" && !Object.keys(s.files ?? {}).length) throw new ApiError("아직 채보하는 중입니다. 악보가 나온 뒤에 고칠 수 있습니다", 409);
    if (Date.now() > until) throw new ApiError("앞의 수정이 아직 끝나지 않았습니다. 잠시 뒤 다시 말해 주세요", 409);
    await new Promise((r) => setTimeout(r, 1500));
  }
}

/** 곡이 준비되면 보내고, 그 사이 다른 수정이 끼어들었으면(409) 한 번 더 기다렸다 보낸다. */
export async function whenReady<T>(apiUrl: string, jobId: string, accessKey: string, post: () => Promise<T>): Promise<T> {
  await waitReady(apiUrl, jobId, accessKey);
  try {
    return await post();
  } catch (e) {
    if (!(e instanceof ApiError) || e.status !== 409) throw e;
    await waitReady(apiUrl, jobId, accessKey);
    return post();
  }
}

/** 고른 마디를 원음에서 다시 듣고 고치기 (3-17). 1~2분 뒤 version 이 오르거나, 고칠 것이 없으면 edit_error 에 까닭. */
export async function relistenJob(apiUrl: string, jobId: string, accessKey: string, bar: number, barEnd: number, edits: ScoreEdit[] = []): Promise<void> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}/relisten`, {
    method: "POST",
    headers: { "X-Access-Key": accessKey, "Content-Type": "application/json" },
    body: JSON.stringify({ bar, bar_end: barEnd, edits }),
  });
  if (!res.ok) throw new ApiError(await readError(res, "원음을 다시 듣지 못했습니다"), res.status);
}

/** 학습 참여를 껐을 때: 이 곡에서 모은 학습 자료를 지운다 (3-13) */
export async function forgetTraining(apiUrl: string, jobId: string, accessKey: string): Promise<void> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}/train`, { method: "DELETE", headers: { "X-Access-Key": accessKey } });
  if (!res.ok && res.status !== 404 && res.status !== 410) throw new ApiError(await readError(res, "학습 자료를 지우지 못했습니다"), res.status);
}

/** 역할별 음표 목록 (parts.json) — 대화에서 악보를 읽을 때 */
export async function fetchParts<T>(apiUrl: string, jobId: string, accessKey: string, version?: number): Promise<T> {
  const res = await fetchAgain(fileUrl(apiUrl, jobId, accessKey, "parts", version), { cache: "no-store" });
  if (!res.ok) throw new ApiError(await readError(res, "악보 음표 목록을 받지 못했습니다"), res.status);
  return res.json();
}

/** 악보 박 ↔ 원음 시각표와, 보관 중인 원음이 있는지 (작업실 3-14) */
export async function fetchTimeline(apiUrl: string, jobId: string, accessKey: string): Promise<{ beats: [number, number][]; sound: boolean }> {
  const res = await fetchAgain(`${apiUrl}/jobs/${jobId}/timeline`, { headers: { "X-Access-Key": accessKey } });
  if (!res.ok) throw new ApiError(await readError(res, "원음 시각표를 받지 못했습니다"), res.status);
  return res.json();
}

/** 보관 중인 원곡 소리 (올린 사람만) */
export async function fetchSound(apiUrl: string, jobId: string, accessKey: string): Promise<ArrayBuffer> {
  const res = await fetchAgain(`${apiUrl}/jobs/${jobId}/sound`, { headers: { "X-Access-Key": accessKey } });
  if (!res.ok) throw new ApiError(await readError(res, "원음을 받지 못했습니다"), res.status);
  return res.arrayBuffer();
}

/** 3) 작업 상태 조회 — access_key 로 그 작업만 읽는다. */
export async function getJob(apiUrl: string, jobId: string, accessKey: string, signal?: AbortSignal): Promise<JobStatus> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}`, { headers: { "X-Access-Key": accessKey }, cache: "no-store", signal });
  if (!res.ok) throw new ApiError(await readError(res, "작업 상태를 읽지 못했습니다"), res.status);
  return res.json();
}

/** 실패한 작업을 같은 입력으로 다시 돌린다 (입력 파일은 서버에 남아 있다). */
export async function retryJob(apiUrl: string, jobId: string, accessKey: string): Promise<void> {
  const res = await fetch(`${apiUrl}/jobs/${jobId}/retry`, { method: "POST", headers: { "X-Access-Key": accessKey } });
  if (!res.ok) throw new ApiError(await readError(res, "다시 시도하지 못했습니다"), res.status);
}

/** 4) 결과 파일 주소 — <a href> 로 바로 내려받을 수 있게 key 를 쿼리로 붙인다. */
export function fileUrl(apiUrl: string, jobId: string, accessKey: string, kind: FileKind, version?: number): string {
  return `${apiUrl}/jobs/${jobId}/files/${kind}?key=${encodeURIComponent(accessKey)}${version ? `&v=${version}` : ""}`;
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
