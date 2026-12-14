"use client";

import { useState } from "react";
import AppShell from "@/components/AppShell";
import { site } from "@/lib/site";

export default function Home() {
  const [activeJobId, setActiveJobId] = useState<string | null>(null);

  return (
    <AppShell activeJobId={activeJobId} onNew={() => setActiveJobId(null)} onSelect={setActiveJobId}>
      <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col px-4 py-8 md:py-12">
        {/* 대화 영역: 진행 카드·결과 카드가 여기에 쌓인다 (1-5, 1-6) */}
        <div className="flex-1">
          <section className="mb-8 text-center">
            <h1 className="text-2xl font-bold tracking-tight md:text-3xl">{site.tagline}</h1>
            <p className="mx-auto mt-3 max-w-xl text-sm leading-relaxed text-muted md:text-base">
              음원이나 동영상을 올리면 보컬·기타·베이스·드럼 <b className="font-medium text-foreground">총보</b>로
              채보하고, 원하면 <b className="font-medium text-foreground">기타 2·3·4중주</b>로 편곡합니다. 결과는
              MusicXML·MIDI·PDF·TAB으로 내려받습니다.
            </p>
          </section>

          {activeJobId && (
            <div className="rounded-xl border border-line bg-paper p-6 text-sm text-muted">
              작업 <code className="rounded bg-white px-1">{activeJobId}</code> 의 결과 카드는 다음 단계(1-5·1-6)에서
              표시됩니다.
            </div>
          )}
        </div>

        {/* 입력부 자리 (1-4 에서 업로드·편성·난이도 선택으로 채운다) */}
        <div className="sticky bottom-0 mt-8 rounded-2xl border border-dashed border-line bg-white/90 p-6 text-center text-sm text-muted backdrop-blur">
          파일 끌어놓기 · 편성 선택 · 난이도 선택 입력부가 여기에 들어갑니다.
        </div>
      </div>
    </AppShell>
  );
}
