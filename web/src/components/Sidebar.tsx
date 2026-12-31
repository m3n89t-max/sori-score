"use client";

import { useState } from "react";
import { ARRANGEMENTS, site } from "@/lib/site";
import { history, useHistory, type HistoryItem } from "@/lib/history";
import { deleteJob } from "@/lib/api";
import AccountBox from "./AccountBox";
import { authEnabled, useAuth } from "@/lib/auth";

type Props = {
  activeJobId?: string | null;
  onNew: () => void;
  onSelect: (jobId: string) => void;
  onDeleted?: (jobId: string) => void;
  onClose?: () => void; // 모바일 드로어 닫기
};

function formatDate(iso: string) {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export default function Sidebar({ activeJobId, onNew, onSelect, onDeleted, onClose }: Props) {
  const items = useHistory();
  const label = (v: string) => ARRANGEMENTS.find((a) => a.value === v)?.label ?? v;
  const [confirming, setConfirming] = useState<string | null>(null); // 한 번 더 누르면 삭제
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [renaming, setRenaming] = useState<{ jobId: string; title: string } | null>(null);
  const { session } = useAuth();

  function saveRename() {
    if (renaming?.title.trim()) history.rename(renaming.jobId, renaming.title);
    setRenaming(null);
  }

  async function remove(h: HistoryItem) {
    setBusy(h.jobId);
    setError(null);
    try {
      if (h.apiUrl && h.accessKey) await deleteJob(h.apiUrl, h.jobId, h.accessKey);
      history.remove(h.jobId);
      onDeleted?.(h.jobId);
    } catch (e) {
      setError(e instanceof Error ? e.message : "삭제하지 못했습니다");
    } finally {
      setBusy(null);
      setConfirming(null);
    }
  }

  return (
    <aside className="flex h-full w-72 flex-col border-r border-line bg-paper">
      <div className="flex items-center justify-between px-4 pt-5 pb-4">
        <div className="flex items-center gap-3">
          <span aria-hidden="true" className="flex h-10 w-10 items-center justify-center rounded-xl bg-accent text-xl text-white">♫</span>
          <div>
            <div className="text-lg font-bold tracking-tight">{site.name}</div>
            <div className="text-xs text-muted">{site.nameEn}</div>
          </div>
        </div>
        {onClose && (
          <button onClick={onClose} aria-label="메뉴 닫기" className="rounded p-1 text-muted hover:bg-line">
            ✕
          </button>
        )}
      </div>

      <div className="px-3 pb-2">
        <button
          onClick={onNew}
          className="w-full rounded-xl border border-accent bg-white px-3 py-2.5 text-sm font-medium text-accent-ink transition hover:bg-accent hover:text-white"
        >
          ＋ 새 변환
        </button>
      </div>

      <div className="flex items-baseline justify-between px-4 pt-3 pb-1 text-xs">
        <span className="font-medium text-muted">{session ? "내 악보함" : "변환 기록"}</span>
        {session ? null : authEnabled ? (
          <span className="text-muted">이 브라우저에만 저장</span>
        ) : null}
      </div>
      <nav className="flex-1 overflow-y-auto px-2">
        {error && <p className="px-2 py-1 text-xs text-red-600">{error}</p>}
        {items.length === 0 ? (
          <p className="px-2 py-6 text-center text-sm leading-relaxed text-muted">
            아직 변환한 곡이 없습니다.
            <br />
            음원을 올리면 여기에 쌓입니다.
          </p>
        ) : (
          <ul className="space-y-0.5">
            {items.map((h) => (
              <li key={h.jobId} className="group relative">
                {renaming?.jobId === h.jobId ? (
                  <form
                    className="flex items-center gap-1 py-1 pl-1"
                    onSubmit={(e) => {
                      e.preventDefault();
                      saveRename();
                    }}
                  >
                    <input
                      autoFocus
                      value={renaming.title}
                      maxLength={120}
                      onChange={(e) => setRenaming({ jobId: h.jobId, title: e.target.value })}
                      onKeyDown={(e) => e.key === "Escape" && setRenaming(null)}
                      aria-label="악보 이름"
                      className="min-w-0 flex-1 rounded border border-accent bg-white px-2 py-1 text-sm"
                    />
                    <button type="submit" className="rounded px-2 py-1 text-xs font-medium text-accent-ink hover:bg-line">
                      저장
                    </button>
                    <button type="button" onClick={() => setRenaming(null)} className="rounded px-1.5 py-1 text-xs text-muted hover:bg-line">
                      취소
                    </button>
                  </form>
                ) : (
                <button
                  onClick={() => onSelect(h.jobId)}
                  className={`w-full rounded-md py-2 pr-16 pl-2 text-left transition hover:bg-line/60 ${
                    h.jobId === activeJobId ? "bg-line/80" : ""
                  }`}
                >
                  <div className="truncate text-sm">{h.title}</div>
                  <div className="mt-0.5 flex items-center gap-2 text-xs text-muted">
                    <span>{formatDate(h.createdAt)}</span>
                    <span>·</span>
                    <span className="truncate">{label(h.arrangement)}</span>
                    {h.plan === "preview" && <span className="shrink-0 text-amber-700">맛보기</span>}
                    {h.status === "running" && <span className="shrink-0 text-accent">변환 중</span>}
                    {h.status === "error" && <span className="shrink-0 text-red-600">실패</span>}
                  </div>
                </button>
                )}
                {renaming?.jobId === h.jobId ? null : confirming === h.jobId ? (
                  <div className="absolute inset-y-1 right-1 flex items-center gap-1 rounded-md bg-white px-1 shadow-sm">
                    <button
                      onClick={() => void remove(h)}
                      disabled={busy === h.jobId}
                      className="rounded px-2 py-1 text-xs font-medium text-red-600 hover:bg-red-50 disabled:opacity-50"
                    >
                      {busy === h.jobId ? "삭제 중…" : "삭제"}
                    </button>
                    <button onClick={() => setConfirming(null)} className="rounded px-2 py-1 text-xs text-muted hover:bg-line">
                      취소
                    </button>
                  </div>
                ) : (
                  <div className="absolute top-1/2 right-1 flex -translate-y-1/2 opacity-60 transition group-hover:opacity-100 md:opacity-0">
                    <button
                      onClick={() => setRenaming({ jobId: h.jobId, title: h.title })}
                      aria-label={`${h.title} 이름 바꾸기`}
                      title="이름 바꾸기"
                      className="rounded p-1.5 text-muted hover:bg-line hover:text-accent-ink"
                    >
                      ✎
                    </button>
                    <button
                      onClick={() => setConfirming(h.jobId)}
                      aria-label={`${h.title} 기록 삭제`}
                      title="기록과 파일 삭제"
                      className="rounded p-1.5 text-muted hover:bg-line hover:text-red-600"
                    >
                      🗑
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </nav>

      <div className="border-t border-line px-4 py-2 text-xs">
        <a href="/about" className="text-muted hover:text-accent-ink">
          소개 · 사용법 · 자주 묻는 질문
        </a>
        <div className="mt-1 flex gap-3 text-muted">
          <a href="/privacy" className="hover:text-accent-ink">
            개인정보처리방침
          </a>
          <a href="/terms" className="hover:text-accent-ink">
            이용약관
          </a>
        </div>
      </div>
      <AccountBox />
    </aside>
  );
}
