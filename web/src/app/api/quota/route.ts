import { NextResponse } from "next/server";
import { fetchQuota, getQuotaId } from "@/lib/quota";
import { DAILY_FREE_QUOTA } from "@/lib/site";

/** 사이드바 "오늘 남은 사용량" */
export async function GET() {
  const quotaId = await getQuotaId();
  const q = await fetchQuota(quotaId);
  return NextResponse.json(
    q ?? { used: 0, limit: DAILY_FREE_QUOTA, remaining: DAILY_FREE_QUOTA, resets_at: null, day: null, unavailable: true },
  );
}
