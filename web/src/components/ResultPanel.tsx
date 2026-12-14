"use client";

import { useEffect, useMemo, useState } from "react";
import ScoreViewer from "./ScoreViewer";
import { fileUrl, type FileKind, type JobStatus } from "@/lib/api";
import { extractPart, listParts, prepareForVerovio } from "@/lib/musicxml";

type Props = { apiUrl: string; jobId: string; accessKey: string; status: JobStatus };

const DOWNLOADS: { kind: FileKind; label: string; hint: string }[] = [
  { kind: "musicxml", label: "MusicXML", hint: "MuseScore·Guitar Pro·Finale 에서 열기" },
  { kind: "midi", label: "MIDI", hint: "DAW·재생용" },
  { kind: "pdf", label: "PDF", hint: "인쇄용 악보" },
  { kind: "tab_pdf", label: "TAB PDF", hint: "기타 타브 악보" },
  { kind: "gp5", label: "GP5", hint: "Guitar Pro 5 (운지 포함)" },
];

/** 결과 카드 본문: 요약 → 파트 탭 + 악보 미리보기 → 내려받기 → 후속 요청(준비 중) */
export default function ResultPanel({ apiUrl, jobId, accessKey, status }: Props) {
  const [xml, setXml] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [part, setPart] = useState<string>("all");

  useEffect(() => {
    let alive = true;
    fetch(fileUrl(apiUrl, jobId, accessKey, "musicxml"))
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`악보 파일을 받지 못했습니다 (${r.status})`))))
      .then((t) => alive && setXml(t))
      .catch((e) => alive && setErr(e instanceof Error ? e.message : "악보 파일을 받지 못했습니다"));
    return () => {
      alive = false;
    };
  }, [apiUrl, jobId, accessKey]);

  const parts = useMemo(() => (xml ? listParts(xml) : []), [xml]);
  const shown = useMemo(
    () => (xml ? prepareForVerovio(part !== "all" ? extractPart(xml, part) : xml) : null),
    [xml, part],
  );
  const files = status.files ?? {};
  const s = (status.summary ?? {}) as Record<string, unknown>;

  const summaryLine = [
    s.key ? `${String(s.key).replace(" major", "장조").replace(" minor", "단조")}` : null,
    s.tempo ? `♩= ${s.tempo}` : null,
    s.time_signature ? `${s.time_signature} 박자` : null,
    s.measures ? `${s.measures}마디` : null,
    status.seconds ? `${Math.round(status.seconds)}초 만에 변환` : null,
  ]
    .filter(Boolean)
    .join(" · ");

  return (
    <div className="mt-4 space-y-4">
      {summaryLine && <p className="text-xs text-muted">{summaryLine}</p>}

      {/* 파트 탭 (총보는 전체 + 각 파트, 편곡은 각 기타 파트) */}
      {parts.length > 1 && (
        <div className="flex flex-wrap gap-1.5">
          <Tab active={part === "all"} onClick={() => setPart("all")}>
            전체
          </Tab>
          {parts.map((p) => (
            <Tab key={p.id} active={part === p.id} onClick={() => setPart(p.id)}>
              {p.name}
            </Tab>
          ))}
        </div>
      )}

      {err ? (
        <p className="text-sm text-red-600">{err}</p>
      ) : shown ? (
        <ScoreViewer xml={shown} />
      ) : (
        <p className="py-6 text-center text-sm text-muted">악보 파일을 받는 중…</p>
      )}

      {/* 재생기 자리 (2단계) */}
      <div className="rounded-lg border border-dashed border-line px-3 py-2 text-xs text-muted">
        파트별 재생(재생·정지·음소거·단독)은 2단계에서 여기에 들어갑니다.
      </div>

      {/* 내려받기 */}
      <div>
        <div className="mb-1.5 text-xs font-medium text-muted">내려받기</div>
        <div className="flex flex-wrap gap-2">
          {DOWNLOADS.filter((d) => d.kind in files).map((d) => (
            <a
              key={d.kind}
              href={fileUrl(apiUrl, jobId, accessKey, d.kind)}
              download
              title={d.hint}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm transition hover:border-accent hover:text-accent-ink"
            >
              {d.label}
            </a>
          ))}
        </div>
        <p className="mt-1.5 text-xs text-muted">Guitar Pro 는 MusicXML 또는 GP5 로 열 수 있습니다. 파일은 30일 뒤 삭제됩니다.</p>
      </div>

      {/* 후속 요청 자리 (3단계) */}
      <div className="flex items-center gap-2">
        <input
          disabled
          placeholder="후속 요청 (준비 중) — 예: 9~12마디 기타2를 대선율로 바꿔줘"
          className="flex-1 rounded-lg border border-line bg-paper px-3 py-2 text-sm text-muted"
        />
        <button disabled className="rounded-lg border border-line px-3 py-2 text-sm text-muted opacity-60">
          보내기
        </button>
      </div>
    </div>
  );
}

function Tab({ active, onClick, children }: { active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      onClick={onClick}
      className={`rounded-full border px-3 py-1 text-xs transition ${
        active ? "border-accent bg-accent text-white" : "border-line hover:bg-paper"
      }`}
    >
      {children}
    </button>
  );
}
