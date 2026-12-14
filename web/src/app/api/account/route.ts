import { NextResponse } from "next/server";
import { serverEnv } from "@/lib/env";
import { caller, creditError } from "@/lib/server-auth";

/**
 * 회원 곡 수 정리.
 * - refund: 곡을 차감한 뒤 업로드가 실패했을 때 되돌린다. 그 티켓을 변환 서버에서 먼저 없애(아직 안 썼거나 업로드가
 *   실패한 티켓만 없어짐) 성공한 변환을 되돌리는 일을 막는다. DB 함수도 작업 번호 없음·15분 안인지 확인한다.
 * - attach: 업로드가 끝나면 작업 번호를 기록한다 (이후 되돌리기 불가).
 */
export async function POST(req: Request) {
  const who = await caller(req);
  if (!who?.userId) return NextResponse.json({ error: "로그인이 필요합니다." }, { status: 401 });
  const body = (await req.json().catch(() => ({}))) as { action?: string; job?: string; ticket?: string };
  if (body.action === "refund") {
    if (typeof body.ticket !== "string" || !/^[\w-]{16,64}$/.test(body.ticket))
      return NextResponse.json({ error: "티켓이 필요합니다." }, { status: 400 });
    const res = await fetch(`${serverEnv.transcribeApiUrl}/tickets/${body.ticket}`, {
      method: "DELETE",
      headers: { Authorization: `Bearer ${serverEnv.transcribeApiToken}` },
      cache: "no-store",
    }).catch(() => null);
    const revoked = res?.ok && ((await res.json()) as { revoked?: boolean }).revoked;
    if (!revoked) return NextResponse.json({ error: "이미 시작된 변환은 되돌릴 수 없습니다." }, { status: 409 });
    const { data, error } = await who.db.rpc("refund_credit");
    if (error) return NextResponse.json({ error: "되돌릴 곡이 없습니다." }, { status: 409 });
    return NextResponse.json({ credits: data });
  }
  if (body.action === "attach" && typeof body.job === "string" && /^[\w-]{6,40}$/.test(body.job)) {
    const { error } = await who.db.rpc("attach_job", { p_job: body.job });
    if (error) return NextResponse.json(creditError(error.message), { status: 500 });
    return NextResponse.json({ ok: true });
  }
  return NextResponse.json({ error: "action 은 refund 또는 attach" }, { status: 400 });
}
