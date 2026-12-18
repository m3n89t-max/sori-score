import { NextResponse } from "next/server";
import { serverEnv } from "@/lib/env";
import { getIpQuotaId, getQuotaId } from "@/lib/quota";
import { caller, creditError } from "@/lib/server-auth";

/**
 * 업로드 티켓 발급. 브라우저는 이 티켓으로 변환 서버에 파일을 직접 올린다
 * (Vercel Route Handler 는 본문 4.5MB 제한이 있어 300MB 음원을 중계할 수 없다).
 * 서버 토큰은 여기서만 쓰이고 브라우저에는 가지 않는다.
 *
 * - 회원(로그인 토큰): Supabase 에서 남은 곡 1개를 먼저 차감(use_credit) → plan=member 티켓. 업로드가 실패하면
 *   브라우저가 /api/account {action:"refund"} 로 되돌린다.
 * - 비회원: plan=preview 티켓 — 변환 서버가 기기·IP 당 하루 1곡, 결과는 악보 앞부분만 내려준다.
 * - Supabase 설정 전(환경 변수 없음): 예전처럼 plan=full (하루 횟수 제한은 변환 서버가 검사).
 */
export async function POST(req: Request) {
  const body = (await req.json().catch(() => ({}))) as { title?: string; arrangement?: string };
  const who = await caller(req);
  let plan: "full" | "member" | "preview" = "full";
  let credits: number | null = null;
  let isAdmin = false;

  if (who?.userId) {
    const { data, error } = await who.db.rpc("use_credit", {
      p_kind: "member",
      p_title: body.title?.slice(0, 200) ?? null,
      p_arrangement: body.arrangement?.slice(0, 40) ?? null,
    });
    if (error) {
      const e = creditError(error.message);
      return NextResponse.json({ error: e.error, code: error.message.includes("no_credits") ? "no_credits" : undefined }, { status: e.status });
    }
    plan = "member";
    const { data: admin } = await who.db.rpc("is_admin");
    isAdmin = Boolean(admin);
    credits = admin ? null : (data as number);   // 관리자는 곡 수를 쓰지 않는다 (무제한)
  } else if (who) {
    plan = "preview";
  }

  const quotaId = plan === "preview" ? await getIpQuotaId() : await getQuotaId();
  const refund = async () => {
    if (plan === "member" && who) await who.db.rpc("refund_credit");
  };
  const qs = new URLSearchParams({ quota_id: quotaId, plan });
  if (who?.userId) qs.set("user", who.userId);
  if (isAdmin) qs.set("admin", "true");   // 관리자 시험 기능(MuScriptor 엔진)을 쓸 수 있는 티켓
  let upstream: Response;
  try {
    upstream = await fetch(`${serverEnv.transcribeApiUrl}/tickets?${qs}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${serverEnv.transcribeApiToken}` },
      cache: "no-store",
    });
  } catch {
    await refund();
    return NextResponse.json({ error: "변환 서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요." }, { status: 502 });
  }
  if (upstream.status === 429) {
    const b = (await upstream.json().catch(() => ({}))) as { detail?: string };
    return NextResponse.json({ error: b.detail ?? "오늘 사용량을 모두 썼습니다.", code: plan === "preview" ? "preview_used" : undefined }, { status: 429 });
  }
  if (!upstream.ok) {
    await refund();
    return NextResponse.json({ error: `변환 서버 오류 (${upstream.status})` }, { status: 502 });
  }
  const { ticket, expires_in } = (await upstream.json()) as { ticket: string; expires_in: number };
  if (plan === "preview" && who) await who.db.rpc("log_preview", { p_title: body.title?.slice(0, 200) ?? null });
  return NextResponse.json({ ticket, expiresIn: expires_in, apiUrl: serverEnv.transcribeApiUrl, plan, credits });
}
