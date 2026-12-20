"use client";

import { useState } from "react";
import { forgetTraining } from "@/lib/api";
import { authEnabled, kakaoEnabled, setTrainConsent, signIn, signOut, useAuth } from "@/lib/auth";
import { history } from "@/lib/history";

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
      {profile && TRAIN_CONSENT_OPEN && <TrainConsent on={!!profile.train_consent} />}
      {profile?.is_admin && (
        <>
          <a href="/admin" className="block text-accent-ink hover:underline">
            관리 화면 (회원·사용 현황) →
          </a>
        </>
      )}
    </div>
  );
}

/** 학습 동의 스위치는 약관·개인정보처리방침에 학습 항목을 넣은 뒤에 연다 (docs/TRAINING.md, Vercel 환경변수 NEXT_PUBLIC_TRAIN_CONSENT=1) */
const TRAIN_CONSENT_OPEN = process.env.NEXT_PUBLIC_TRAIN_CONSENT === "1";

/** 채보 품질 개선 참여 (3-13): 기본 꺼짐. 켜면 고친 마디의 원곡 소리 일부와 고치기 전·후 음표를 학습에 쓴다 */
function TrainConsent({ on }: { on: boolean }) {
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(false);
  const [err, setErr] = useState("");
  const toggle = async () => {
    setBusy(true);
    setErr("");
    try {
      await setTrainConsent(!on);
      if (on) {
        // 끄면 내 악보함의 곡마다 모아 둔 학습 자료를 바로 지운다 (5곡씩)
        const jobs = history.all().filter((h) => h.accessKey && h.apiUrl);
        let failed = 0;
        for (let i = 0; i < jobs.length; i += 5) {
          const rs = await Promise.allSettled(jobs.slice(i, i + 5).map((h) => forgetTraining(h.apiUrl!, h.jobId, h.accessKey!)));
          failed += rs.filter((r) => r.status === "rejected").length;
        }
        if (failed) setErr(`${failed}곡의 학습 자료를 지우지 못했습니다. 잠시 뒤 다시 켰다 꺼 주세요`);
      }
    } catch (e) {
      setErr(e instanceof Error ? e.message : "설정을 바꾸지 못했습니다");
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="space-y-1 pt-1">
      <label className="flex cursor-pointer items-center justify-between gap-2">
        <span className="text-muted">
          채보 품질 개선 참여{" "}
          <button type="button" onClick={() => setOpen((v) => !v)} className="text-accent-ink hover:underline" aria-expanded={open}>
            {open ? "접기" : "자세히"}
          </button>
        </span>
        <input
          type="checkbox"
          role="switch"
          checked={on}
          disabled={busy}
          onChange={() => void toggle()}
          className="h-4 w-4 accent-[var(--accent,#2563eb)]"
          aria-label="채보 품질 개선 참여"
        />
      </label>
      {open && (
        <p className="leading-relaxed text-muted">
          켜 두면 악보를 <b className="text-foreground">직접 고친 마디</b>의 원곡 소리 일부(앞뒤 1초 포함)와 고치기 전·후 음표를 채보
          모델을 좋아지게 하는 데에만 씁니다. 공개하거나 팔지 않습니다. 언제든 끌 수 있고, 끄거나 곡·소리를 지우면 그 곡에서 모은 자료를
          지웁니다. 이미 학습을 마친 모델에서는 되돌릴 수 없습니다. 참여하지 않아도 이용에 제한은 없습니다.
        </p>
      )}
      {err && <p className="text-red-600">{err}</p>}
    </div>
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
