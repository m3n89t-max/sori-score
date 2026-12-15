import { NextResponse } from "next/server";
import { caller } from "@/lib/server-auth";

/**
 * 편곡 기록 모으기 (생태계 1단계). 브라우저가 편곡 시작·다시 편곡·부분 수정·내려받기·👍👎 때 보낸다.
 * 회원이면 로그인 토큰이 같이 와서 "회원 여부"만 남는다(아이디·IP 는 남기지 않음). 실패해도 사용자 흐름은 막지 않는다.
 */
const KINDS = new Set(["start", "rearrange", "edit", "download", "feedback"]);
const JOB = /^[\w-]{6,40}$/;

export async function POST(req: Request) {
  const who = await caller(req);
  if (!who) return NextResponse.json({ ok: false, reason: "disabled" });
  const raw = await req.text();
  if (raw.length > 20000) return NextResponse.json({ error: "too large" }, { status: 413 });
  let p: Record<string, unknown>;
  try {
    p = JSON.parse(raw) as Record<string, unknown>;
  } catch {
    return NextResponse.json({ error: "bad json" }, { status: 400 });
  }
  if (typeof p.kind !== "string" || !KINDS.has(p.kind)) return NextResponse.json({ error: "bad kind" }, { status: 400 });
  for (const k of ["job", "source_job"]) {
    if (p[k] != null && (typeof p[k] !== "string" || !JOB.test(p[k] as string))) delete p[k];
  }
  const { error } = await who.db.rpc("log_arrangement", { p });
  if (error) return NextResponse.json({ error: "log failed" }, { status: 500 });
  return NextResponse.json({ ok: true });
}
