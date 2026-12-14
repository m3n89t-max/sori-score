"use client";

import { ARRANGEMENTS, DAILY_FREE_QUOTA, site } from "@/lib/site";
import { useHistory } from "@/lib/history";

import type { Quota } from "@/lib/api";

type Props = {
  activeJobId?: string | null;
  onNew: () => void;
  onSelect: (jobId: string) => void;
  onClose?: () => void; // 모바일 드로어 닫기
  quota?: Quota | null;
};

function formatDate(iso: string) {
  const d = new Date(iso);
  return `${d.getMonth() + 1}/${d.getDate()} ${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
}

export default function Sidebar({ activeJobId, onNew, onSelect, onClose, quota }: Props) {
  const items = useHistory();
  const label = (v: string) => ARRANGEMENTS.find((a) => a.value === v)?.label ?? v;
  const limit = quota?.limit ?? DAILY_FREE_QUOTA;
  const remaining = quota?.remaining ?? limit;

  return (
    <aside className="flex h-full w-72 flex-col border-r border-line bg-paper">
      <div className="flex items-center justify-between px-4 pt-4 pb-2">
        <div>
          <div className="text-lg font-bold tracking-tight">{site.name}</div>
          <div className="text-xs text-muted">{site.nameEn}</div>
        </div>
        {onClose && (
          <button onClick={onClose} aria-label="메뉴 닫기" className="rounded p-1 text-muted hover:bg-line md:hidden">
            ✕
          </button>
        )}
      </div>

      <div className="px-3 pb-2">
        <button
          onClick={onNew}
          className="w-full rounded-lg border border-accent bg-white px-3 py-2 text-sm font-medium text-accent-ink transition hover:bg-accent hover:text-white"
        >
          ＋ 새 변환
        </button>
      </div>

      <div className="px-4 pt-3 pb-1 text-xs font-medium text-muted">변환 기록</div>
      <nav className="flex-1 overflow-y-auto px-2">
        {items.length === 0 ? (
          <p className="px-2 py-6 text-center text-sm leading-relaxed text-muted">
            아직 변환한 곡이 없습니다.
            <br />
            음원을 올리면 여기에 쌓입니다.
          </p>
        ) : (
          <ul className="space-y-0.5">
            {items.map((h) => (
              <li key={h.jobId}>
                <button
                  onClick={() => onSelect(h.jobId)}
                  className={`w-full rounded-md px-2 py-2 text-left transition hover:bg-line/60 ${
                    h.jobId === activeJobId ? "bg-line/80" : ""
                  }`}
                >
                  <div className="truncate text-sm">{h.title}</div>
                  <div className="mt-0.5 flex items-center gap-2 text-xs text-muted">
                    <span>{formatDate(h.createdAt)}</span>
                    <span>·</span>
                    <span>{label(h.arrangement)}</span>
                    {h.status === "running" && <span className="text-accent">변환 중</span>}
                    {h.status === "error" && <span className="text-red-600">실패</span>}
                  </div>
                </button>
              </li>
            ))}
          </ul>
        )}
      </nav>

      <div className="border-t border-line px-4 py-2 text-xs">
        <a href="/about" className="text-muted hover:text-accent-ink">
          소개 · 사용법 · 자주 묻는 질문
        </a>
      </div>
      <div className="border-t border-line px-4 py-3 text-xs text-muted">
        <div className="flex items-center justify-between">
          <span>오늘 남은 사용량</span>
          <span className={`font-medium ${remaining === 0 ? "text-red-600" : "text-foreground"}`}>
            {remaining}회 / {limit}회
          </span>
        </div>
        <div className="mt-1">{remaining === 0 ? "내일 자정(한국 시간)에 다시 채워집니다" : "로그인 없이 사용 중 · 결과 파일은 30일 뒤 삭제"}</div>
      </div>
    </aside>
  );
}
