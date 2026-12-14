"use client";

import type { ApiBlock } from "./chat";

/**
 * 코드 악보 첨부 (2-3b): 사진·PDF·글 파일을 Claude 가 읽을 수 있는 메시지 블록으로 바꾼다.
 * 사진은 브라우저에서 줄여(긴 변 1800px, JPEG) 보낸다. 파일은 대화 요청에만 실리고 서버에 저장하지 않는다.
 */

export const SHEET_ACCEPT = [".jpg", ".jpeg", ".png", ".webp", ".pdf", ".txt"] as const;
export const SHEET_MAX_FILES = 4;
const MAX_PDF = 3 * 1024 * 1024;
const MAX_TEXT = 20_000;
const MAX_SIDE = 1800;

export type SheetAttachment = { name: string; blocks: ApiBlock[]; approxBytes: number };

export function isSheetFile(name: string): boolean {
  const ext = `.${name.split(".").pop()?.toLowerCase() ?? ""}`;
  return (SHEET_ACCEPT as readonly string[]).includes(ext);
}

function toBase64(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

async function shrinkImage(f: File): Promise<string> {
  const bmp = await createImageBitmap(f);
  const scale = Math.min(1, MAX_SIDE / Math.max(bmp.width, bmp.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(bmp.width * scale);
  canvas.height = Math.round(bmp.height * scale);
  const g = canvas.getContext("2d");
  if (!g) throw new Error("사진을 읽지 못했습니다");
  g.fillStyle = "#fff";
  g.fillRect(0, 0, canvas.width, canvas.height);
  g.drawImage(bmp, 0, 0, canvas.width, canvas.height);
  bmp.close();
  return canvas.toDataURL("image/jpeg", 0.85).split(",")[1];
}

export async function readSheet(f: File): Promise<SheetAttachment> {
  const ext = f.name.split(".").pop()?.toLowerCase() ?? "";
  if (ext === "txt") {
    const text = (await f.text()).slice(0, MAX_TEXT);
    return { name: f.name, blocks: [{ type: "text", text: `[코드 악보 내용: ${f.name}]\n${text}` }], approxBytes: text.length };
  }
  if (ext === "pdf") {
    if (f.size > MAX_PDF) throw new Error(`PDF 가 ${(f.size / 1048576).toFixed(1)}MB 입니다. 3MB 이하 또는 사진으로 올려 주세요.`);
    const data = toBase64(await f.arrayBuffer());
    return {
      name: f.name,
      blocks: [{ type: "document", source: { type: "base64", media_type: "application/pdf", data } }],
      approxBytes: data.length,
    };
  }
  const data = await shrinkImage(f);
  return {
    name: f.name,
    blocks: [{ type: "image", source: { type: "base64", media_type: "image/jpeg", data } }],
    approxBytes: data.length,
  };
}
