"use client";

import { useEffect, useState } from "react";
import AppShell from "@/components/AppShell";
import Composer from "@/components/Composer";
import JobCard from "@/components/JobCard";
import { createTicket, uploadJob, type UploadOptions } from "@/lib/api";
import { history, useHistory } from "@/lib/history";
import { site } from "@/lib/site";

export default function Home() {
  const items = useHistory();
  // undefined = 아직 고르지 않음(자동: 가장 최근 '변환 중' 작업), null = '새 변환'으로 비움, 문자열 = 사용자가 고른 작업
  const [chosen, setChosen] = useState<string | null | undefined>(undefined);
  const [uploading, setUploading] = useState<{ tempId: string; ratio: number; title: string; opts: UploadOptions } | null>(
    null,
  );
  // 새로 고침해도 진행 중이던 작업 카드가 돌아온다 (localStorage 는 마운트 뒤에만 읽을 수 있어 effect 에서 한 번 고른다)
  useEffect(() => {
    if (chosen !== undefined) return;
    const running = items.find((h) => h.status === "running");
    // eslint-disable-next-line react-hooks/set-state-in-effect -- 외부 저장소(localStorage) 복원
    if (running) setChosen(running.jobId);
  }, [items, chosen]);
  const activeJobId = chosen ?? null;
  const setActiveJobId = (id: string | null) => setChosen(id);
  const [quotaVersion, setQuotaVersion] = useState(0);

  async function start(file: File, opts: UploadOptions) {
    const tempId = `upload-${Date.now()}`;
    setUploading({ tempId, ratio: 0, title: opts.title, opts });
    try {
      const { ticket, apiUrl } = await createTicket();
      const { job_id, access_key } = await uploadJob(apiUrl, ticket, file, opts, (r) =>
        setUploading((u) => (u ? { ...u, ratio: r } : u)),
      );
      history.add({
        jobId: job_id,
        accessKey: access_key,
        apiUrl,
        title: opts.title,
        arrangement: opts.arrangement,
        level: opts.level,
        createdAt: new Date().toISOString(),
        status: "running",
      });
      setActiveJobId(job_id);
    } finally {
      setUploading(null);
      setQuotaVersion((v) => v + 1); // 성공·실패(429 포함) 모두 사이드바 사용량 갱신
    }
  }

  const active = activeJobId ? items.find((h) => h.jobId === activeJobId) : null;

  return (
    <AppShell activeJobId={activeJobId} onNew={() => setActiveJobId(null)} onSelect={setActiveJobId} quotaVersion={quotaVersion}>
      <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col px-4 py-8 md:py-12">
        <div className="flex-1 space-y-4">
          {!active && !uploading && (
            <section className="mb-8 text-center">
              <h1 className="text-2xl font-bold tracking-tight md:text-3xl">{site.tagline}</h1>
              <p className="mx-auto mt-3 max-w-xl text-sm leading-relaxed text-muted md:text-base">
                음원이나 동영상을 올리면 보컬·기타·베이스·드럼{" "}
                <b className="font-medium text-foreground">총보</b>로 채보하고, 원하면{" "}
                <b className="font-medium text-foreground">기타 2·3·4중주</b>로 편곡합니다. 결과는
                MusicXML·MIDI·PDF·TAB으로 내려받습니다.
              </p>
            </section>
          )}

          {uploading && (
            <JobCard
              apiUrl=""
              uploadRatio={uploading.ratio}
              item={{
                jobId: uploading.tempId,
                title: uploading.title,
                arrangement: uploading.opts.arrangement,
                level: uploading.opts.level,
                createdAt: new Date().toISOString(),
                status: "running",
              }}
            />
          )}

          {active && active.apiUrl && (
            <JobCard
              key={active.jobId}
              item={active}
              apiUrl={active.apiUrl}
              onStatus={(s) => {
                if (s.status === "done" || s.status === "error") history.update(active.jobId, { status: s.status });
              }}
            />
          )}
        </div>

        <div className="sticky bottom-0 mt-8 bg-background/90 pb-2 pt-3 backdrop-blur">
          <Composer disabled={!!uploading} collapsible={!!active || !!uploading} onSubmit={start} />
        </div>
      </div>
    </AppShell>
  );
}
