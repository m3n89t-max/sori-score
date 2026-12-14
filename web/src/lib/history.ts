"use client";

import { useSyncExternalStore } from "react";
import type { Arrangement, Level } from "./site";

/**
 * 변환 기록 — 브라우저 localStorage 에 둔다 (작업 열쇠가 여기에만 있다). 삭제하면 변환 서버의 파일도 지운다.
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
  cache = items;
  window.localStorage.setItem(KEY, JSON.stringify(items));
  listeners.forEach((l) => l());
}

export const history = {
  all: read,
  add(item: HistoryItem) {
    write([item, ...read().filter((h) => h.jobId !== item.jobId)].slice(0, 100));
  },
  update(jobId: string, patch: Partial<HistoryItem>) {
    write(read().map((h) => (h.jobId === jobId ? { ...h, ...patch } : h)));
  },
  remove(jobId: string) {
    write(read().filter((h) => h.jobId !== jobId));
  },
  /** 서버에서 다시 만들기 시작했으니(부분 수정) 카드가 다시 폴링하게 */
  touch(jobId: string) {
    write(read().map((h) => (h.jobId === jobId ? { ...h, status: "running" as const, updatedAt: new Date().toISOString() } : h)));
  },
};

/** React 에서 기록 목록을 구독한다 (서버 렌더링 때는 빈 배열). */
export function useHistory(): HistoryItem[] {
  return useSyncExternalStore(
    (cb) => {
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
