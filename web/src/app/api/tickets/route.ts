import { NextResponse } from "next/server";
import { serverEnv } from "@/lib/env";
import { getQuotaId } from "@/lib/quota";

/**
 * 업로드 티켓 발급. 브라우저는 이 티켓으로 변환 서버에 파일을 직접 올린다
 * (Vercel Route Handler 는 본문 4.5MB 제한이 있어 50MB 음원을 중계할 수 없다).
 * 서버 토큰은 여기서만 쓰이고 브라우저에는 가지 않는다. 하루 사용량은 quota_id 로 변환 서버가 검사한다.
 */
export async function POST() {
  const quotaId = await getQuotaId();
  let upstream: Response;
  try {
    upstream = await fetch(`${serverEnv.transcribeApiUrl}/tickets?quota_id=${quotaId}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${serverEnv.transcribeApiToken}` },
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ error: "변환 서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요." }, { status: 502 });
  }
  if (upstream.status === 429) {
    const body = (await upstream.json().catch(() => ({}))) as { detail?: string };
    return NextResponse.json({ error: body.detail ?? "오늘 사용량을 모두 썼습니다. 내일 다시 시도해 주세요." }, { status: 429 });
  }
  if (!upstream.ok) {
    return NextResponse.json({ error: `변환 서버 오류 (${upstream.status})` }, { status: 502 });
  }
  const { ticket, expires_in, quota } = (await upstream.json()) as {
    ticket: string;
    expires_in: number;
    quota: { remaining: number; limit: number } | null;
  };
  return NextResponse.json({ ticket, expiresIn: expires_in, apiUrl: serverEnv.transcribeApiUrl, quota });
}
