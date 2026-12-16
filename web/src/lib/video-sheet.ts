"use client";

/**
 * 영상 속 악보 찾기 (3-9): 올린 동영상 화면에 악보(오선)가 보이는지 브라우저에서 몇 장면만 보고 판단한다.
 * 보이면 AI 가 "영상 속 악보를 그대로 옮길까요, 소리를 듣고 채보할까요?"를 묻는다. 영상은 이 단계에서 올라가지 않는다.
 * 실제 읽기는 변환 서버(engine/video_sheet.py)가 한다 — 오선 찾는 방법은 그 파일의 _staves 와 같다.
 */

const VIDEO_RE = /\.(mp4|mov|webm)$/i;
const SPOTS = [0.06, 0.18, 0.3, 0.42, 0.54, 0.66, 0.78, 0.9]; // 살펴볼 자리 (곡 길이에 대한 비율)
const NEED = 3; // 이만큼 보이면 악보 영상
const MAX_W = 1280;
const LIMIT_MS = 8000; // 오래 걸리면 포기하고 소리 채보로 (안내만 빠진다)

/** 밝기(0~255) 그림에서 간격이 고른 가는 가로줄 다섯 개(오선) 또는 여섯 개(기타 TAB)를 찾는다 */
export function hasStaff(g: Uint8ClampedArray | Uint8Array, w: number, h: number): boolean {
  const d = Math.max(2, Math.round(w / 640));
  const rows: number[] = [];
  let start = -1;
  for (let y = d; y <= h - d; y++) {
    let n = 0;
    if (y < h - d) {
      for (let x = 0; x < w; x++) {
        const v = g[y * w + x] + 22;
        if (v < g[(y - d) * w + x] && v < g[(y + d) * w + x]) n++;
      }
    }
    if (n >= w * 0.3) {
      if (start < 0) start = y;
    } else if (start >= 0) {
      if (y - start <= 5) rows.push((start + y - 1) / 2);
      start = -1;
    }
  }
  for (let i = 0; i + 4 < rows.length; ) {
    const space = rows[i + 1] - rows[i];
    let j = i + 1;
    while (j + 1 < rows.length && Math.abs(rows[j + 1] - rows[j] - space) <= Math.max(1.3, 0.12 * space)) j++;
    if ((j - i === 4 || j - i === 5) && space >= 4) return true; // TAB 만 있는 영상도 서버가 읽는다 (engine/tab_read.py)
    i = Math.max(j, i + 1);
  }
  return false;
}

function once(el: HTMLVideoElement, name: "loadeddata" | "seeked"): Promise<void> {
  return new Promise((resolve, reject) => {
    el.addEventListener(name, () => resolve(), { once: true });
    el.addEventListener("error", () => reject(new Error("video")), { once: true });
  });
}

async function look(el: HTMLVideoElement, stopped: () => boolean): Promise<boolean> {
  const ready = once(el, "loadeddata");
  el.load();
  await ready;
  if (!el.videoWidth || !Number.isFinite(el.duration)) return false;
  const scale = Math.min(1, MAX_W / el.videoWidth);
  const w = Math.round(el.videoWidth * scale);
  const h = Math.round(el.videoHeight * scale);
  const canvas = document.createElement("canvas");
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) return false;
  let hits = 0;
  for (const spot of SPOTS) {
    if (stopped()) return false;
    const seeked = once(el, "seeked");
    el.currentTime = el.duration * spot;
    await seeked;
    ctx.drawImage(el, 0, 0, w, h);
    const px = ctx.getImageData(0, 0, w, h).data;
    const g = new Uint8Array(w * h);
    for (let i = 0; i < g.length; i++) g[i] = Math.max(px[i * 4], px[i * 4 + 1], px[i * 4 + 2]); // 색 글자는 밝게, 검은 인쇄만 어둡게
    if (hasStaff(g, w, h) && ++hits >= NEED) return true;
  }
  return false;
}

/** 동영상이고 화면에 악보가 보이면 true. 못 읽는 형식·오류·시간 초과는 모두 false (지금처럼 소리 채보) */
export async function showsScore(file: File): Promise<boolean> {
  if (!VIDEO_RE.test(file.name)) return false;
  const url = URL.createObjectURL(file);
  const el = document.createElement("video");
  el.muted = true;
  el.playsInline = true;
  el.preload = "auto";
  el.src = url;
  let over = false;
  let timer = 0;
  try {
    const limit = new Promise<boolean>((resolve) => {
      timer = window.setTimeout(() => {
        over = true;
        resolve(false);
      }, LIMIT_MS);
    });
    return await Promise.race([look(el, () => over).catch(() => false), limit]);
  } finally {
    window.clearTimeout(timer);
    el.removeAttribute("src");
    el.load();
    URL.revokeObjectURL(url);
  }
}
