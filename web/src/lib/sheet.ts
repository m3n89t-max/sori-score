"use client";

import type { ApiBlock } from "./chat";

/**
 * 코드 악보 첨부 (2-3b): 사진·PDF·글 파일을 Claude 가 읽을 수 있는 메시지 블록으로 바꾼다.
 * 사진은 브라우저에서 줄여(긴 변 1800px, JPEG) 보낸다. 파일은 대화 요청에만 실리고 서버에 저장하지 않는다.
 */

export const SHEET_ACCEPT = [".jpg", ".jpeg", ".png", ".webp", ".pdf", ".txt"] as const;
export const SHEET_MAX_FILES = 8; // 변환 서버 MAX_PAGES 와 같게
const MAX_PDF = 3 * 1024 * 1024;
const MAX_TEXT = 20_000;
const MAX_SIDE = 1800;

export type SheetAttachment = {
  name: string;
  blocks: ApiBlock[];
  approxBytes: number;
  file: File; // 원본 — 음원 없이 악보만으로 편곡할 때 변환 서버에 올린다 (3-4)
  kind: "image" | "pdf" | "text";
};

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
    return { name: f.name, blocks: [{ type: "text", text: `[코드 악보 내용: ${f.name}]\n${text}` }], approxBytes: text.length, file: f, kind: "text" };
  }
  if (ext === "pdf") {
    if (f.size > MAX_PDF) {
      // AI 에게 보내기엔 크지만, 악보로 편곡(3-4)할 때는 서버(Audiveris)가 원본을 읽으므로 첨부는 받는다
      return {
        name: f.name,
        blocks: [{ type: "text", text: `[악보 PDF: ${f.name} — ${(f.size / 1048576).toFixed(1)}MB 라 AI 는 내용을 보지 못합니다. 음원 없이 편곡하면 서버가 읽습니다]` }],
        approxBytes: 200,
        file: f,
        kind: "pdf",
      };
    }
    const data = toBase64(await f.arrayBuffer());
    return {
      name: f.name,
      blocks: [{ type: "document", source: { type: "base64", media_type: "application/pdf", data } }],
      approxBytes: data.length,
      file: f,
      kind: "pdf",
    };
  }
  const data = await shrinkImage(f);
  return {
    name: f.name,
    blocks: [{ type: "image", source: { type: "base64", media_type: "image/jpeg", data } }],
    approxBytes: data.length,
    file: f,
    kind: "image",
  };
}
