"use client";

import { useState } from "react";
import Sidebar from "./Sidebar";
import { site } from "@/lib/site";

type Props = {
  activeJobId?: string | null;
  onNew: () => void;
  onSelect: (jobId: string) => void;
  onDeleted?: (jobId: string) => void;
  /** 악보 작업실(3-14): 사이드바를 접고 화면 전체를 쓴다. 메뉴는 children 에 넘긴 openMenu 로 연다 */
  wide?: boolean;
  children: (openMenu: () => void) => React.ReactNode;
};

/** 왼쪽 사이드바 + 가운데 대화창. 768px 미만에서는 사이드바가 햄버거 메뉴(드로어)로 바뀐다. */
export default function AppShell({ activeJobId, onNew, onSelect, onDeleted, wide = false, children }: Props) {
  const [open, setOpen] = useState(false);
  const close = () => setOpen(false);

  return (
    <div className="flex h-full">
      {/* 데스크톱 사이드바 */}
      <div className={wide ? "hidden" : "hidden md:block"}>
        <Sidebar activeJobId={activeJobId} onNew={onNew} onSelect={onSelect} onDeleted={onDeleted} />
      </div>

      {/* 모바일 드로어 */}
      {open && (
        <div className={`fixed inset-0 z-40 ${wide ? "" : "md:hidden"}`}>
          <div className="absolute inset-0 bg-black/30" onClick={close} />
          <div className="absolute inset-y-0 left-0 shadow-xl">
            <Sidebar
              activeJobId={activeJobId}
              onDeleted={onDeleted}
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
        <header className={`items-center gap-3 border-b border-line px-3 py-2 md:hidden ${wide ? "hidden" : "flex"}`}>
          <button onClick={() => setOpen(true)} aria-label="메뉴 열기" className="rounded p-2 hover:bg-line">
            <span className="block h-0.5 w-5 bg-foreground" />
            <span className="mt-1 block h-0.5 w-5 bg-foreground" />
            <span className="mt-1 block h-0.5 w-5 bg-foreground" />
          </button>
          <div className="flex items-center gap-2 font-bold"><span aria-hidden="true" className="flex h-8 w-8 items-center justify-center rounded-lg bg-accent text-white">♫</span>{site.name}</div>
        </header>
        <main className="flex min-h-0 flex-1 flex-col overflow-hidden">{children(() => setOpen(true))}</main>
      </div>
    </div>
  );
}
