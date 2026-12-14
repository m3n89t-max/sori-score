"use client";

import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import Chat from "@/components/Chat";
import JobCard from "@/components/JobCard";
import { history, useHistory } from "@/lib/history";

/**
 * 메인 화면 (2-1): 가운데 채팅창 하나. 사이드바에서 지난 변환을 고르면 그 작업 카드를 보여 준다.
 */
export default function Home() {
  const items = useHistory();
  // undefined = 아직 고르지 않음(자동: 새로 고침 전 '변환 중'이던 작업), null = 채팅, 문자열 = 사이드바에서 고른 작업
  const [chosen, setChosen] = useState<string | null | undefined>(undefined);
  const [chatKey, setChatKey] = useState(0); // 바뀌면 새 대화
  // 지난 곡을 다른 편성으로 바꾸려고 연 대화 (2-3)
  const [source, setSource] = useState<{ jobId: string; title: string } | null>(null);

  // 새로 고침하면 대화는 사라지므로, 진행 중이던 작업이 있으면 그 카드를 보여 준다
  useEffect(() => {
    if (chosen !== undefined) return;
    const running = items.find((h) => h.status === "running");
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 외부 저장소(localStorage) 복원
    if (running) setChosen(running.jobId);
  }, [items, chosen]);

  const active = chosen ? items.find((h) => h.jobId === chosen) : null;

  return (
    <AppShell
      activeJobId={chosen ?? null}
      onNew={() => {
        setChosen(null);
        setSource(null);
        setChatKey((k) => k + 1);
      }}
      onSelect={setChosen}
      onDeleted={(id) => {
        if (id === chosen) setChosen(null);
        if (id === source?.jobId) setSource(null);
      }}
    >
      {active && active.apiUrl ? (
        <div className="mx-auto w-full max-w-3xl space-y-4 px-4 py-8">
          <JobCard
            key={active.jobId}
            item={active}
            apiUrl={active.apiUrl}
            onStatus={(s) => {
              if (s.status === "done" || s.status === "error") history.update(active.jobId, { status: s.status });
            }}
          />
          <div className="grid gap-2 sm:grid-cols-2">
            {active.status === "done" && active.plan !== "preview" && (
              <button
                type="button"
                onClick={() => {
                  setSource({ jobId: active.jobId, title: active.title });
                  setChosen(null);
                  setChatKey((k) => k + 1);
                }}
                className="w-full rounded-2xl border border-accent bg-accent px-4 py-3 text-sm font-medium text-white shadow-sm transition hover:opacity-90"
              >
                🎻 다른 악기로 편곡하기
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                setChosen(null);
                setSource(null);
                setChatKey((k) => k + 1);
              }}
              className="w-full rounded-2xl border border-line bg-white px-4 py-3 text-sm text-muted shadow-sm transition hover:border-accent hover:text-accent-ink"
            >
              ＋ 새 곡 변환하기
            </button>
          </div>
        </div>
      ) : (
        <Chat
          key={chatKey}
          source={source ?? undefined}
          onFirstMessage={() => setChosen((c) => (c === undefined ? null : c))}
        />
      )}
    </AppShell>
  );
}
