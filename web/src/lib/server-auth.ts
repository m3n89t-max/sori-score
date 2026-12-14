import "server-only";

import { createClient, type SupabaseClient } from "@supabase/supabase-js";

/**
 * 서버(Route Handler)에서 요청한 사람의 권한으로 Supabase 를 부른다.
 * 브라우저가 보낸 `Authorization: Bearer <로그인 토큰>` 을 그대로 실어, DB 함수(use_credit 등)가
 * auth.uid() 로 본인을 확인한다. 비밀 키(service role)는 쓰지 않는다.
 */
const URL_ = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const KEY = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ?? "";
export const authEnabled = Boolean(URL_ && KEY);

export type Caller = { db: SupabaseClient; userId: string | null };

export async function caller(req: Request): Promise<Caller | null> {
  if (!authEnabled) return null;
  const header = req.headers.get("authorization") ?? "";
  const token = header.startsWith("Bearer ") ? header.slice(7) : "";
  const db = createClient(URL_, KEY, {
    auth: { persistSession: false, autoRefreshToken: false },
    global: token ? { headers: { Authorization: `Bearer ${token}` } } : undefined,
  });
  if (!token) return { db, userId: null };
  const { data, error } = await db.auth.getUser(token);
  return { db, userId: error ? null : (data.user?.id ?? null) };
}

/** DB 함수 오류(raise exception '...')를 사용자 문장으로 */
export function creditError(message: string | undefined): { status: number; error: string } {
  if (message?.includes("no_credits"))
    return { status: 402, error: "남은 변환 곡이 없습니다. 더 필요하시면 소개 페이지의 문의처로 연락해 주세요." };
  if (message?.includes("not_signed_in")) return { status: 401, error: "로그인이 필요합니다." };
  return { status: 500, error: "회원 정보를 처리하지 못했습니다. 잠시 후 다시 시도해 주세요." };
}
