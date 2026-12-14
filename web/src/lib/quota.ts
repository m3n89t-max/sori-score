import "server-only";

import { createHash, randomUUID } from "node:crypto";
import { cookies, headers } from "next/headers";
import { serverEnv } from "./env";

/**
 * 하루 사용량 제한 — 1단계(로그인 없음).
 * 사용자 식별: 브라우저 쿠키(익명 ID) + IP 를 합쳐 해시한 quota_id. 카운트는 변환 서버(modal.Dict)가 들고 있어
 * 별도 저장소(KV·Redis)가 필요 없다. 3-1 에서 로그인 사용자는 quota_id 를 사용자 ID 로 바꾸면 된다.
 */
const COOKIE = "sori_uid";
const COOKIE_DAYS = 365;

export type Quota = { used: number; limit: number; remaining: number; resets_at: number; day: string };

/** 쿠키가 없으면 새로 만든다. Route Handler 안에서만 호출 (쿠키 쓰기 때문). */
export async function getQuotaId(): Promise<string> {
  const jar = await cookies();
  let uid = jar.get(COOKIE)?.value;
  if (!uid || !/^[0-9a-f-]{36}$/.test(uid)) {
    uid = randomUUID();
    jar.set(COOKIE, uid, {
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
      maxAge: COOKIE_DAYS * 86400,
      path: "/",
    });
  }
  const h = await headers();
  const ip = (h.get("x-forwarded-for") ?? h.get("x-real-ip") ?? "").split(",")[0].trim();
  return createHash("sha256").update(`${uid}|${ip}`).digest("hex").slice(0, 32);
}

export async function fetchQuota(quotaId: string): Promise<Quota | null> {
  try {
    const res = await fetch(`${serverEnv.transcribeApiUrl}/quota/${quotaId}`, {
      headers: { Authorization: `Bearer ${serverEnv.transcribeApiToken}` },
      cache: "no-store",
    });
    return res.ok ? ((await res.json()) as Quota) : null;
  } catch {
    return null;
  }
}
