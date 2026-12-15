"use client";

import { useSyncExternalStore } from "react";
import type { Session } from "@supabase/supabase-js";
import { supabase } from "./auth";
import type { Arrangement, Level } from "./site";

/**
 * 변환 기록 = 내 악보함.
 * - 비회원: 브라우저 localStorage 에만 둔다 (작업 열쇠가 여기에만 있다).
 * - 회원: Supabase `scores` 표가 원본이고 localStorage 는 빠른 표시용 사본. 로그인하면 이 브라우저에만 있던 기록을
 *   계정으로 옮기고(합치기), 어느 기기에서든 같은 목록을 본다. 로그아웃하면 이 브라우저의 사본은 지운다(공용 PC 대비).
 * 삭제하면 변환 서버의 파일도 지운다 (Sidebar).
 */
export type HistoryItem = {
  jobId: string;
  accessKey?: string; // 이 작업의 상태·파일을 읽는 열쇠 (변환 서버 발급)
  apiUrl?: string;
  title: string;
  arrangement: Arrangement;
  level: Level;
  createdAt: string; // ISO
  status: "running" | "done" | "error";
  description?: string; // 자유 편성이면 "멜로디 기타 · 반주 피아노"
  sourceJob?: string; // 다시 편곡한 작업이면 원본 작업
  plan?: "full" | "member" | "preview"; // preview = 비회원 맛보기 (악보 앞부분만)
  updatedAt?: string; // 부분 수정(3-3) 뒤 카드가 상태를 다시 읽게 하는 신호
};

const KEY = "sori.history.v1";
const LOCAL_MAX = 100;     // 비회원 브라우저 기록 상한 (회원은 DB 에 전부)
const listeners = new Set<() => void>();
let cache: HistoryItem[] | null = null;
const EMPTY: HistoryItem[] = [];

function read(): HistoryItem[] {
  if (typeof window === "undefined") return EMPTY;
  if (cache) return cache;
  try {
    cache = JSON.parse(window.localStorage.getItem(KEY) ?? "[]") as HistoryItem[];
  } catch {
    cache = [];
  }
  return cache;
}

function write(items: HistoryItem[]) {
  cache = syncedUser ? items : items.slice(0, LOCAL_MAX);
  window.localStorage.setItem(KEY, JSON.stringify(cache));
  listeners.forEach((l) => l());
}

// ---- 계정 동기화 (Supabase scores 표) ----
type Row = {
  user_id: string;
  job_id: string;
  access_key: string;
  api_url: string;
  title: string;
  arrangement: string;
  level: string;
  status: HistoryItem["status"];
  description: string | null;
  source_job: string | null;
  plan: HistoryItem["plan"] | null;
  created_at: string;
  updated_at: string;
};

let syncedUser: string | null = null;   // 지금 동기화 중인 회원 (없으면 브라우저에만)
let syncStarted = false;
let syncState: "off" | "loading" | "ready" = "off";

const toRow = (h: HistoryItem, user: string): Row => ({
  user_id: user,
  job_id: h.jobId,
  access_key: h.accessKey ?? "",
  api_url: h.apiUrl ?? "",
  title: (h.title ?? "").slice(0, 120),
  arrangement: h.arrangement,
  level: h.level,
  status: h.status,
  description: h.description?.slice(0, 200) ?? null,
  source_job: h.sourceJob ?? null,
  plan: h.plan ?? null,
  created_at: h.createdAt,
  updated_at: new Date().toISOString(),
});

const fromRow = (r: Row): HistoryItem => ({
  jobId: r.job_id,
  accessKey: r.access_key,
  apiUrl: r.api_url,
  title: r.title,
  arrangement: r.arrangement as Arrangement,
  level: r.level as Level,
  status: r.status,
  description: r.description ?? undefined,
  sourceJob: r.source_job ?? undefined,
  plan: r.plan ?? undefined,
  createdAt: r.created_at,
});

const syncable = (h: HistoryItem) => Boolean(h.accessKey && h.apiUrl?.startsWith("https://"));
const byNewest = (a: HistoryItem, b: HistoryItem) => b.createdAt.localeCompare(a.createdAt);

/** 계정의 목록을 받아 이 브라우저의 기록과 합친다. 브라우저에만 있던 기록은 계정으로 올린다. */
async function pull(user: string) {
  const sb = supabase();
  if (!sb) return;
  syncState = "loading";
  const { data, error } = await sb.from("scores").select("*").order("created_at", { ascending: false }).limit(2000);
  if (error || syncedUser !== user) {
    if (syncedUser === user) syncedUser = null;   // 표가 아직 없거나 실패하면 예전처럼 브라우저에만
    syncState = "off";
    listeners.forEach((l) => l());
    return;
  }
  const remote = new Map((data as Row[]).map((r) => [r.job_id, fromRow(r)]));
  const local = read();
  const localOnly = local.filter((h) => !remote.has(h.jobId) && syncable(h));
  if (localOnly.length) {
    await sb.from("scores").upsert(localOnly.map((h) => toRow(h, user)), { onConflict: "user_id,job_id", ignoreDuplicates: true });
  }
  // 둘 다 있으면 계정 것을 기준으로, 이 브라우저에서 더 최근에 바뀐 상태(완료 등)·수정 신호는 살린다
  const localById = new Map(local.map((h) => [h.jobId, h]));
  const merged = [...remote.values()].map((r) => {
    const l = localById.get(r.jobId);
    if (!l) return r;
    const status = r.status === "running" && l.status !== "running" ? l.status : r.status;
    if (status !== r.status) void push(user, { ...r, status });
    return { ...r, status, updatedAt: l.updatedAt };
  });
  syncState = "ready";
  write([...merged, ...localOnly].sort(byNewest));
}

async function push(user: string, h: HistoryItem) {
  if (!syncable(h)) return;
  await supabase()?.from("scores").upsert(toRow(h, user), { onConflict: "user_id,job_id" });
}

function onSession(session: Session | null) {
  const user = session?.user.id ?? null;
  if (!user || user === syncedUser) return;
  syncedUser = user;
  void pull(user);
}

function startSync() {
  if (syncStarted || typeof window === "undefined") return;
  syncStarted = true;
  const sb = supabase();
  if (!sb) return;
  void sb.auth.getSession().then(({ data }) => onSession(data.session));
  sb.auth.onAuthStateChange((event, session) => {
    if (event === "SIGNED_OUT") {
      // 공용 PC 대비: 로그아웃하면 이 브라우저의 사본을 지운다 (악보는 계정에 남아 있다)
      syncedUser = null;
      syncState = "off";
      write([]);
      return;
    }
    if (event === "TOKEN_REFRESHED") return;
    onSession(session);
  });
}

/** 계정과 동기화되지 않을 때는 아무것도 하지 않는다 (실패해도 화면 흐름은 막지 않음) */
function mirror(fn: (user: string) => Promise<unknown>) {
  if (!syncedUser) return;
  fn(syncedUser).catch(() => {});
}

export const history = {
  all: read,
  add(item: HistoryItem) {
    write([item, ...read().filter((h) => h.jobId !== item.jobId)]);
    mirror((u) => push(u, item));
  },
  update(jobId: string, patch: Partial<HistoryItem>) {
    write(read().map((h) => (h.jobId === jobId ? { ...h, ...patch } : h)));
    const h = read().find((x) => x.jobId === jobId);
    if (h && (patch.status || patch.title || patch.plan || patch.description)) mirror((u) => push(u, h));
  },
  /** 이름 바꾸기 (내 악보함) */
  rename(jobId: string, title: string) {
    history.update(jobId, { title: title.trim().slice(0, 120) });
  },
  remove(jobId: string) {
    write(read().filter((h) => h.jobId !== jobId));
    mirror(async (u) => {
      await supabase()?.from("scores").delete().eq("user_id", u).eq("job_id", jobId);
    });
  },
  /** 서버에서 다시 만들기 시작했으니(부분 수정) 카드가 다시 폴링하게 */
  touch(jobId: string) {
    write(read().map((h) => (h.jobId === jobId ? { ...h, status: "running" as const, updatedAt: new Date().toISOString() } : h)));
  },
};

/** 계정 동기화 상태: off = 브라우저에만, loading = 계정에서 받는 중, ready = 계정과 같음 */
export function historySyncState() {
  return syncState;
}

/** React 에서 기록 목록을 구독한다 (서버 렌더링 때는 빈 배열). */
export function useHistory(): HistoryItem[] {
  return useSyncExternalStore(
    (cb) => {
      startSync();
      listeners.add(cb);
      const onStorage = (e: StorageEvent) => {
        if (e.key === KEY) {
          cache = null;
          cb();
        }
      };
      window.addEventListener("storage", onStorage);
      return () => {
        listeners.delete(cb);
        window.removeEventListener("storage", onStorage);
      };
    },
    read,
    () => EMPTY,
  );
}
