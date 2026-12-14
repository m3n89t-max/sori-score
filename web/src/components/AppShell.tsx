"use client";

import { useEffect, useState } from "react";
import Sidebar from "./Sidebar";
import { getQuota, type Quota } from "@/lib/api";
import { site } from "@/lib/site";

type Props = {
  activeJobId?: string | null;
  onNew: () => void;
  onSelect: (jobId: string) => void;
  /** 바뀔 때마다 사용량을 다시 읽는다 (변환을 시작한 뒤 등) */
  quotaVersion?: number;
  children: React.ReactNode;
};

/** 왼쪽 사이드바 + 가운데 대화창. 768px 미만에서는 사이드바가 햄버거 메뉴(드로어)로 바뀐다. */
export default function AppShell({ activeJobId, onNew, onSelect, quotaVersion = 0, children }: Props) {
  const [open, setOpen] = useState(false);
  const [quota, setQuota] = useState<Quota | null>(null);
  const close = () => setOpen(false);

  useEffect(() => {
    let alive = true;
    getQuota()
      .then((q) => alive && setQuota(q))
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [quotaVersion]);

  return (
    <div className="flex h-full">
      {/* 데스크톱 사이드바 */}
      <div className="hidden md:block">
        <Sidebar activeJobId={activeJobId} onNew={onNew} onSelect={onSelect} quota={quota} />
      </div>

      {/* 모바일 드로어 */}
      {open && (
        <div className="fixed inset-0 z-40 md:hidden">
          <div className="absolute inset-0 bg-black/30" onClick={close} />
          <div className="absolute inset-y-0 left-0 shadow-xl">
            <Sidebar
              activeJobId={activeJobId}
              quota={quota}
              onNew={() => {
                onNew();
                close();
              }}
              onSelect={(id) => {
                onSelect(id);
                close();
              }}
              onClose={close}
            />
          </div>
        </div>
      )}

      <div className="flex min-w-0 flex-1 flex-col">
        {/* 모바일 상단 바 */}
        <header className="flex items-center gap-3 border-b border-line px-3 py-2 md:hidden">
          <button onClick={() => setOpen(true)} aria-label="메뉴 열기" className="rounded p-2 hover:bg-line">
            <span className="block h-0.5 w-5 bg-foreground" />
            <span className="mt-1 block h-0.5 w-5 bg-foreground" />
            <span className="mt-1 block h-0.5 w-5 bg-foreground" />
          </button>
          <div className="font-bold">{site.name}</div>
        </header>
        <main className="flex-1 overflow-y-auto">{children}</main>
      </div>
    </div>
  );
}
