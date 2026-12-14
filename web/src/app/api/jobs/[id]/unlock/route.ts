import { NextResponse } from "next/server";
import { serverEnv } from "@/lib/env";
import { caller, creditError } from "@/lib/server-auth";

/** 맛보기 악보 → 전체 악보. 회원의 남은 곡 1개를 쓰고 변환 서버에 알린다 (실패하면 되돌림). */
export async function POST(req: Request, ctx: RouteContext<"/api/jobs/[id]/unlock">) {
  const { id } = await ctx.params;
  if (!/^[\w-]{6,40}$/.test(id)) return NextResponse.json({ error: "작업 번호가 올바르지 않습니다." }, { status: 400 });
  const who = await caller(req);
  if (!who?.userId) return NextResponse.json({ error: "로그인이 필요합니다." }, { status: 401 });
  const { title } = (await req.json().catch(() => ({}))) as { title?: string };

  const { data, error } = await who.db.rpc("use_credit", { p_kind: "unlock", p_title: title?.slice(0, 200) ?? null });
  if (error) {
    const e = creditError(error.message);
    return NextResponse.json({ error: e.error }, { status: e.status });
  }
  try {
    const res = await fetch(`${serverEnv.transcribeApiUrl}/jobs/${id}/unlock?user=${who.userId}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${serverEnv.transcribeApiToken}` },
      cache: "no-store",
    });
    if (!res.ok) throw new Error(String(res.status));
  } catch {
    await who.db.rpc("refund_credit");
    return NextResponse.json({ error: "전체 악보를 열지 못했습니다. 곡 수는 그대로입니다." }, { status: 502 });
  }
  await who.db.rpc("attach_job", { p_job: id });
  return NextResponse.json({ ok: true, credits: data });
}
