import { NextResponse } from "next/server";
import { serverEnv } from "@/lib/env";

/**
 * 업로드 티켓 발급. 브라우저는 이 티켓으로 변환 서버에 파일을 직접 올린다
 * (Vercel Route Handler 는 본문 4.5MB 제한이 있어 50MB 음원을 중계할 수 없다).
 * 서버 토큰은 여기서만 쓰이고 브라우저에는 가지 않는다. 1-7 에서 사용량 제한 검사가 이 앞에 붙는다.
 */
export async function POST() {
  let upstream: Response;
  try {
    upstream = await fetch(`${serverEnv.transcribeApiUrl}/tickets`, {
      method: "POST",
      headers: { Authorization: `Bearer ${serverEnv.transcribeApiToken}` },
      cache: "no-store",
    });
  } catch {
    return NextResponse.json({ error: "변환 서버에 연결할 수 없습니다. 잠시 후 다시 시도해 주세요." }, { status: 502 });
  }
  if (!upstream.ok) {
    return NextResponse.json({ error: `변환 서버 오류 (${upstream.status})` }, { status: 502 });
  }
  const { ticket, expires_in } = (await upstream.json()) as { ticket: string; expires_in: number };
  return NextResponse.json({ ticket, expiresIn: expires_in, apiUrl: serverEnv.transcribeApiUrl });
}
