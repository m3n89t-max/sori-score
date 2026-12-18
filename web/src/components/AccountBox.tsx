"use client";

import { useState } from "react";
import { TEST_ENGINE_KEY, testEngine } from "@/lib/api";
import { authEnabled, kakaoEnabled, signIn, signOut, useAuth } from "@/lib/auth";

/** 사이드바 아래 회원 영역: 비회원이면 구글·카카오 가입 버튼, 회원이면 남은 곡 수 */
export default function AccountBox() {
  const { ready, profile, session } = useAuth();
  if (!authEnabled) {
    return <div className="border-t border-line px-4 py-3 text-xs text-muted">완성된 악보는 직접 지울 때까지 보관됩니다</div>;
  }
  if (!ready) return <div className="h-[92px] border-t border-line" />;

  if (!session) {
    return (
      <div className="space-y-2 border-t border-line px-4 py-3 text-xs">
        <p className="leading-relaxed text-muted">
          지금은 <b className="text-foreground">맛보기</b>(악보 앞부분)만 볼 수 있어요.
          <br />
          가입하면 <b className="text-foreground">2곡</b>을 전체 악보·재생·내려받기로!
        </p>
        <LoginButtons />
      </div>
    );
  }

  const name = profile?.name || profile?.email || "회원";
  return (
    <div className="space-y-1.5 border-t border-line px-4 py-3 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-medium text-foreground">{name}</span>
        <button onClick={() => void signOut()} className="shrink-0 text-muted hover:text-accent-ink">
          로그아웃
        </button>
      </div>
      <div className="flex items-center justify-between">
        <span className="text-muted">남은 변환</span>
        <span className={`font-medium ${profile?.credits === 0 && !profile.is_admin ? "text-red-600" : "text-foreground"}`}>
          {profile ? (profile.is_admin ? "무제한 (관리자)" : `${profile.credits}곡`) : "…"}
        </span>
      </div>
      {profile?.is_admin && (
        <>
          <a href="/admin" className="block text-accent-ink hover:underline">
            관리 화면 (회원·사용 현황) →
          </a>
          <TestEngineSwitch />
        </>
      )}
    </div>
  );
}

/** 관리자 시험: 다음 변환부터 MuScriptor(비상업 모델)로 채보. 이 브라우저에만 저장된다. */
function TestEngineSwitch() {
  // 계정 정보를 받은 뒤(브라우저)에만 그려지므로 처음 값을 바로 읽어도 된다
  const [on, setOn] = useState(() => testEngine() === "muscriptor");
  const flip = (v: boolean) => {
    setOn(v);
    try {
      if (v) localStorage.setItem(TEST_ENGINE_KEY, "muscriptor");
      else localStorage.removeItem(TEST_ENGINE_KEY);
    } catch {
      /* 무시 */
    }
  };
  return (
    <label className="flex cursor-pointer items-start gap-2 pt-1 text-muted">
      <input type="checkbox" checked={on} onChange={(e) => flip(e.target.checked)} className="mt-0.5" />
      <span>
        시험: <b className="text-foreground">MuScriptor</b> 로 채보
        <br />
        <span className="text-[11px]">비상업 모델 · 권리 있는 음원만</span>
      </span>
    </label>
  );
}

export function LoginButtons({ compact = false }: { compact?: boolean }) {
  const cls = `flex w-full items-center justify-center gap-2 rounded-lg px-3 ${compact ? "py-1.5" : "py-2"} text-sm font-medium transition`;
  return (
    <div className="space-y-1.5">
      {kakaoEnabled && (
        <button onClick={() => void signIn("kakao")} className={`${cls} bg-[#FEE500] text-[#191919] hover:brightness-95`}>
          카카오로 시작하기
        </button>
      )}
      <button onClick={() => void signIn("google")} className={`${cls} border border-line bg-white text-foreground hover:bg-line/40`}>
        구글로 시작하기
      </button>
    </div>
  );
}
