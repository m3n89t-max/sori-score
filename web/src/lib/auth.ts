"use client";

import { createClient, type Session, type SupabaseClient } from "@supabase/supabase-js";
import { useSyncExternalStore } from "react";

/**
 * 회원 (Supabase Auth: 구글·카카오). 가입하면 변환 2곡, 비회원은 맛보기(악보 앞부분)만.
 * 공개 키만 쓴다. 남은 곡 수 차감 같은 일은 서버(Next.js API)가 사용자 토큰으로 DB 함수를 불러 처리한다.
 * 환경 변수가 없으면(설정 전) 로그인 기능은 숨고 예전처럼 동작한다.
 */

const URL_ = process.env.NEXT_PUBLIC_SUPABASE_URL ?? "";
const KEY = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ?? "";
export const authEnabled = Boolean(URL_ && KEY);
/** 카카오 로그인 — 카카오 앱(비즈 앱 이메일 동의)과 Supabase Kakao 설정을 마친 뒤 NEXT_PUBLIC_KAKAO_LOGIN=1 로 켠다 */
export const kakaoEnabled = process.env.NEXT_PUBLIC_KAKAO_LOGIN === "1";
export const providersLabel = kakaoEnabled ? "구글·카카오" : "구글";

export type Profile = {
  email: string | null;
  name: string | null;
  provider: string | null;
  credits: number;
  used: number;
  is_admin: boolean;
  created_at: string;
  train_consent?: boolean; // 채보 품질 개선 참여 (3-13). 기본 false
};
export type AuthState = { ready: boolean; session: Session | null; profile: Profile | null };

let client: SupabaseClient | null = null;
export function supabase(): SupabaseClient | null {
  if (!authEnabled || typeof window === "undefined") return null;
  client ??= createClient(URL_, KEY, { auth: { flowType: "pkce", detectSessionInUrl: true, persistSession: true } });
  return client;
}

// ---- 작은 전역 저장소 (useSyncExternalStore) ----
let state: AuthState = { ready: !authEnabled, session: null, profile: null };
const listeners = new Set<() => void>();
const emit = (next: Partial<AuthState>) => {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
};
let started = false;

async function loadProfile(session: Session | null) {
  const sb = supabase();
  if (!sb || !session) return emit({ ready: true, session, profile: null });
  const { data, error } = await sb.rpc("me");
  emit({ ready: true, session, profile: error ? null : (data as Profile | null) });
}

function start() {
  if (started) return;
  started = true;
  const sb = supabase();
  if (!sb) return emit({ ready: true });
  sb.auth.getSession().then(({ data }) => loadProfile(data.session));
  sb.auth.onAuthStateChange((event, session) => {
    if (event === "TOKEN_REFRESHED") return emit({ session });
    void loadProfile(session);
  });
}

export function useAuth(): AuthState {
  return useSyncExternalStore(
    (l) => {
      start();
      listeners.add(l);
      return () => listeners.delete(l);
    },
    () => state,
    () => SERVER_STATE,
  );
}
const SERVER_STATE: AuthState = { ready: false, session: null, profile: null };

/** 남은 곡 수 등을 다시 읽는다 (변환·전체 열기 뒤) */
export async function refreshProfile() {
  const sb = supabase();
  if (!sb) return;
  const { data } = await sb.auth.getSession();
  await loadProfile(data.session);
}

/** 지금 로그인한 회원 정보 (React 밖, 예: 수정 요청에 동의 여부를 실을 때) */
export function currentProfile(): Profile | null {
  return state.profile;
}

/** 채보 품질 개선 참여 켜기·끄기 (3-13). 끄면 이후 수정부터 모으지 않고, 곡마다 다음 수정 때 그 곡의 자료를 지운다 */
export async function setTrainConsent(ok: boolean): Promise<void> {
  const sb = supabase();
  if (!sb) return;
  const { error } = await sb.rpc("set_train_consent", { p_ok: ok });
  if (error) throw new Error("설정을 바꾸지 못했습니다");
  await refreshProfile();
}

/** 서버 API 에 붙일 로그인 토큰 헤더 (비회원이면 빈 객체) */
export async function authHeader(): Promise<Record<string, string>> {
  const sb = supabase();
  if (!sb) return {};
  const { data } = await sb.auth.getSession();
  return data.session ? { Authorization: `Bearer ${data.session.access_token}` } : {};
}

export async function signIn(provider: "google" | "kakao") {
  const sb = supabase();
  if (!sb) return;
  await sb.auth.signInWithOAuth({
    provider,
    options: {
      redirectTo: `${window.location.origin}${window.location.pathname}`,
      // 카카오: 이메일 동의를 받지 못한 앱도 가입되도록 프로필만 요청
      ...(provider === "kakao" ? { scopes: "profile_nickname profile_image account_email" } : {}),
    },
  });
}

export async function signOut() {
  await supabase()?.auth.signOut();
}
