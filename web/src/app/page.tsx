"use client";

import { useCallback, useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import Chat from "@/components/Chat";
import JobCard from "@/components/JobCard";
import Studio from "@/components/studio/Studio";
import { history, useHistory, type HistoryItem } from "@/lib/history";
import { ARRANGEMENTS, LEVELS } from "@/lib/site";
import type { Viewing } from "@/lib/chat";

/**
 * 메인 화면 (3-3): 왼쪽 대화 + 오른쪽 악보 패널 (클로드 채팅의 작업물 패널처럼).
 * 변환이 시작되면 오른쪽에 그 곡의 카드·악보가 열리고, 보면서 대화로 부분 수정한다.
 * 좁은 화면(1024px 미만)은 "대화 | 악보" 탭으로 하나씩 본다.
 * 끝난 곡을 고르면 악보 작업실(3-14)이 화면 전체로 열리고 대화창은 옆(휴대폰은 아래)에 함께 남는다.
 */
export default function Home() {
  const items = useHistory();
  // 오른쪽 패널에 연 곡. undefined = 아직 모름(새로 고침 복원 전), null = 닫힘
  const [chosen, setChosen] = useState<string | null | undefined>(undefined);
  const [chatKey, setChatKey] = useState(0); // 바뀌면 새 대화
  const [chatEmpty, setChatEmpty] = useState(true);
  // 지난 곡을 다른 편성으로 바꾸려고 연 대화 (2-3)
  const [source, setSource] = useState<{ jobId: string; title: string } | null>(null);
  // 좁은 화면에서 보고 있는 쪽
  const [mobileTab, setMobileTab] = useState<"chat" | "score">("chat");
  // 작업실: 연 곡(수정하는 동안에도 닫히지 않게 기억), 대화창 펼침, 고른 마디
  const [opened, setOpened] = useState<string | null>(null);
  const [chatOpen, setChatOpen] = useState(true);
  const [bars, setBars] = useState<{ bar: number; barEnd: number } | null>(null);
  const [partNames, setPartNames] = useState<string[]>([]);
  const onSelection = useCallback((s: { bar: number; barEnd: number } | null, parts: string[]) => {
    setBars(s);
    setPartNames(parts);
  }, []);

  // 새로 고침하면 대화는 사라지므로, 진행 중이던 작업이 있으면 그 패널을 연다
  useEffect(() => {
    if (chosen !== undefined) return;
    const running = items.find((h) => h.status === "running" && h.apiUrl && h.accessKey);
    if (!running) return; // 회원 기록이 계정에서 늦게 들어와도 진행 중인 곡을 복원한다
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 외부 저장소(localStorage) 복원
    setChosen(running.jobId);
    setMobileTab("score");
  }, [items, chosen]);

  const active = chosen ? items.find((h) => h.jobId === chosen) : null;

  function openJob(jobId: string) {
    setChosen(jobId);
    setMobileTab("score");
  }
  function newChat(src: { jobId: string; title: string } | null) {
    setSource(src);
    setChatKey((k) => k + 1);
    setChatEmpty(true);
    setMobileTab("chat");
  }

  const viewing: Viewing | null = active
    ? {
        jobId: active.jobId,
        title: active.title,
        description: active.description ?? ARRANGEMENTS.find((a) => a.value === active.arrangement)?.label ?? active.arrangement,
        level: LEVELS.find((l) => l.value === active.level)?.label ?? active.level,
        status: active.status,
        selection: bars,
        parts: partNames,
      }
    : null;

  const split = !!(active && active.apiUrl);
  // 맛보기가 아닌 완성된 곡(또는 거기서 다시 편곡 중인 곡)은 작업실로
  const studio = split && !!active!.accessKey && active!.plan !== "preview"
    && (active!.status === "done" || opened === active!.jobId || !!active!.sourceJob);
  if (studio && opened !== active!.jobId) setOpened(active!.jobId);

  return (
    <AppShell
      activeJobId={chosen ?? null}
      wide={studio}
      onNew={() => {
        setChosen(null);
        newChat(null);
      }}
      onSelect={(id) => {
        openJob(id);
        // 대화를 아직 시작하지 않았으면 이 곡을 편곡 대상으로 삼는다
        if (chatEmpty) {
          const it = items.find((h) => h.jobId === id);
          if (it) setSource({ jobId: it.jobId, title: it.title });
        }
      }}
      onDeleted={(id) => {
        if (id === chosen) setChosen(null);
        if (id === source?.jobId) setSource(null);
      }}
    >
      {(openMenu) => (
        <>
      {/* 좁은 화면: 대화 | 악보 전환 탭 */}
      {split && !studio && (
        <div className="flex shrink-0 border-b border-line text-sm lg:hidden">
          <MobileTab active={mobileTab === "chat"} onClick={() => setMobileTab("chat")}>
            💬 대화
          </MobileTab>
          <MobileTab active={mobileTab === "score"} onClick={() => setMobileTab("score")}>
            🎼 악보 · {active!.title}
          </MobileTab>
        </div>
      )}

      <div className={`flex min-h-0 flex-1 ${studio ? "flex-col lg:flex-row" : ""}`}>
        {/* 왼쪽: 대화 (작업실에서는 오른쪽, 휴대폰은 아래). 대화 내용이 이 안에 있으므로 늘 같은 자리에 둔다 */}
        <section
          aria-label="대화"
          className={
            studio
              ? `order-last min-h-0 shrink-0 overflow-y-auto border-line bg-white max-lg:h-[36dvh] max-lg:border-t lg:w-[340px] lg:border-l xl:w-[380px] ${chatOpen ? "" : "hidden"}`
              : `min-h-0 min-w-0 flex-1 overflow-y-auto ${split && mobileTab !== "chat" ? "hidden lg:block" : ""}`
          }
        >
          <Chat
            key={chatKey}
            source={source ?? undefined}
            viewing={viewing}
            docked={studio}
            onOpenJob={openJob}
            onFirstMessage={() => {
              setChatEmpty(false);
              setChosen((c) => (c === undefined ? null : c));
            }}
          />
        </section>

        {studio && (
          <Studio
            key={active!.jobId}
            item={active!}
            chatOpen={chatOpen}
            onChatOpen={setChatOpen}
            onMenu={openMenu}
            onClose={() => {
              setChosen(null);
              setMobileTab("chat");
            }}
            onOpenJob={openJob}
            onSelection={onSelection}
          />
        )}

        {/* 오른쪽: 악보 패널 (변환 중·맛보기) */}
        {split && !studio && (
          <ScorePanel
            key={active!.jobId}
            item={active!}
            className={mobileTab === "score" ? "flex" : "hidden lg:flex"}
            onClose={() => {
              setChosen(null);
              setMobileTab("chat");
            }}
            onRearrange={() => newChat({ jobId: active!.jobId, title: active!.title })}
            onNew={() => {
              setChosen(null);
              newChat(null);
            }}
          />
        )}
      </div>
        </>
      )}
    </AppShell>
  );
}

function MobileTab({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`min-w-0 flex-1 truncate border-b-2 px-3 py-2 ${active ? "border-accent font-medium text-accent-ink" : "border-transparent text-muted"}`}
    >
      {children}
    </button>
  );
}

/** 오른쪽 악보 패널: 작업 카드(진행·악보·내려받기) + 다음 행동 */
function ScorePanel({
  item,
  className,
  onClose,
  onRearrange,
  onNew,
}: {
  item: HistoryItem;
  className: string;
  onClose: () => void;
  onRearrange: () => void;
  onNew: () => void;
}) {
  return (
    <aside className={`${className} min-h-0 w-full flex-col border-line bg-paper/60 lg:w-[56%] lg:max-w-4xl lg:border-l xl:w-[60%]`}>
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-line bg-white/70 px-3 py-1.5 text-xs text-muted backdrop-blur">
        <span className="truncate">
          🎼 보면서 왼쪽에 말하면 고쳐 드려요 — &quot;이 부분 쉽게&quot;, &quot;3마디 둘째 음을 솔로&quot;, &quot;반주를 피아노로&quot;
        </span>
        <button type="button" onClick={onClose} aria-label="악보 패널 닫기" className="hidden shrink-0 rounded px-2 py-1 hover:bg-line lg:block">
          ✕
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <div className="mx-auto w-full max-w-3xl space-y-4 px-4 py-5">
          <JobCard
            item={item}
            apiUrl={item.apiUrl!}
            onStatus={(s) => {
              if (s.status === "done" || s.status === "error") history.update(item.jobId, { status: s.status });
              if (s.title && s.title !== item.title && item.title === "링크 곡") history.update(item.jobId, { title: s.title });
            }}
          />
          <div className="grid gap-2 sm:grid-cols-2">
            {item.status === "done" && item.plan !== "preview" && (
              <button
                type="button"
                onClick={onRearrange}
                className="w-full rounded-2xl border border-accent bg-accent px-4 py-3 text-sm font-medium text-white shadow-sm transition hover:opacity-90"
              >
                🎻 다른 악기로 편곡하기
              </button>
            )}
            <button
              type="button"
              onClick={onNew}
              className="w-full rounded-2xl border border-line bg-white px-4 py-3 text-sm text-muted shadow-sm transition hover:border-accent hover:text-accent-ink"
            >
              ＋ 새 곡 변환하기
            </button>
          </div>
        </div>
      </div>
    </aside>
  );
}
