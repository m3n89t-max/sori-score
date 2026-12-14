"use client";

import { useEffect, useMemo, useState } from "react";
import ScoreViewer from "./ScoreViewer";
import { fileUrl, unlockJob, type FileKind, type JobStatus } from "@/lib/api";
import { refreshProfile, useAuth } from "@/lib/auth";
import { history } from "@/lib/history";
import { LoginButtons } from "./AccountBox";
import { extractPart, listParts, prepareForVerovio } from "@/lib/musicxml";

type Props = { apiUrl: string; jobId: string; accessKey: string; status: JobStatus };

const DOWNLOADS: { kind: FileKind; label: string; hint: string }[] = [
  { kind: "musicxml", label: "MusicXML", hint: "MuseScore·Guitar Pro·Finale 에서 열기" },
  { kind: "midi", label: "MIDI", hint: "DAW·재생용" },
  { kind: "pdf", label: "PDF", hint: "인쇄용 악보" },
  { kind: "tab_pdf", label: "TAB PDF", hint: "기타·우쿨렐레 타브 악보 (우쿨렐레는 코드 운지표 포함)" },
  { kind: "gp5", label: "GP5", hint: "Guitar Pro 5 (운지 포함)" },
  { kind: "analysis", label: "분석 JSON", hint: "박자·멜로디·코드 등 채보 결과 (개발자용)" },
];

/** 결과 카드 본문: 요약 → 파트 탭 + 악보 미리보기 → 내려받기 → 후속 요청(준비 중) */
export default function ResultPanel({ apiUrl, jobId, accessKey, status }: Props) {
  const [xml, setXml] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [part, setPart] = useState<string>("all");
  const [unlocked, setUnlocked] = useState(false);
  const preview = status.plan === "preview" && !unlocked;

  const version = status.version ?? 0;   // 부분 수정(3-3)으로 다시 만들면 오름 → 악보를 다시 받는다
  useEffect(() => {
    let alive = true;
    fetch(fileUrl(apiUrl, jobId, accessKey, "musicxml", version), { cache: "no-store" })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`악보 파일을 받지 못했습니다 (${r.status})`))))
      .then((t) => alive && setXml(t))
      .catch((e) => alive && setErr(e instanceof Error ? e.message : "악보 파일을 받지 못했습니다"));
    return () => {
      alive = false;
    };
  }, [apiUrl, jobId, accessKey, unlocked, version]);

  const parts = useMemo(() => (xml ? listParts(xml) : []), [xml]);
  const shown = useMemo(
    () => (xml ? prepareForVerovio(part !== "all" ? extractPart(xml, part) : xml) : null),
    [xml, part],
  );
  const files = status.files ?? {};
  const s = (status.summary ?? {}) as Record<string, unknown>;

  const edits = Array.isArray(status.edits) ? status.edits.length : 0;
  const summaryLine = [
    edits ? `수정 ${edits}개 적용` : null,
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
        <ScoreViewer xml={shown} playable={!preview} />
      ) : (
        <p className="py-6 text-center text-sm text-muted">악보 파일을 받는 중…</p>
      )}

      {preview && (
        <UnlockBox
          jobId={jobId}
          title={status.title}
          measures={status.preview_measures ?? 8}
          onUnlocked={() => {
            history.update(jobId, { plan: "member" });
            setUnlocked(true);
          }}
        />
      )}

      {/* 내려받기 */}
      {!preview && <div>
        <div className="mb-1.5 text-xs font-medium text-muted">내려받기</div>
        <div className="flex flex-wrap gap-2">
          {DOWNLOADS.filter((d) => d.kind in files).map((d) => (
            <a
              key={d.kind}
              href={fileUrl(apiUrl, jobId, accessKey, d.kind, version)}
              download
              title={d.hint}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm transition hover:border-accent hover:text-accent-ink"
            >
              {d.label}
            </a>
          ))}
        </div>
        <p className="mt-1.5 text-xs text-muted">Guitar Pro 는 MusicXML 또는 GP5 로 열 수 있습니다. 파일은 30일 뒤 삭제됩니다.</p>
      </div>}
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

/** 맛보기 결과 아래: 비회원은 가입 버튼, 회원은 "전체 악보 열기 (1곡 사용)" */
function UnlockBox({ jobId, title, measures, onUnlocked }: { jobId: string; title: string; measures: number; onUnlocked: () => void }) {
  const { session, profile } = useAuth();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  async function unlock() {
    setBusy(true);
    setErr(null);
    try {
      await unlockJob(jobId, title);
      await refreshProfile();
      onUnlocked();
    } catch (e) {
      setErr(e instanceof Error ? e.message : "전체 악보를 열지 못했습니다");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-2 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-sm">
      <p className="font-medium">맛보기 악보입니다 — 앞 {measures}마디만 보여요.</p>
      {!session ? (
        <>
          <p className="text-xs leading-relaxed text-muted">
            회원가입하면 <b className="text-foreground">2곡</b>을 전체 악보로 보고, 들어 보고, PDF·MusicXML·MIDI 로 받을 수 있어요.
            가입 후 이 곡도 바로 전체로 열 수 있습니다.
          </p>
          <div className="max-w-xs">
            <LoginButtons compact />
          </div>
        </>
      ) : profile && profile.credits > 0 ? (
        <button
          onClick={() => void unlock()}
          disabled={busy}
          className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white transition hover:opacity-90 disabled:opacity-60"
        >
          {busy ? "여는 중…" : `전체 악보 열기 (1곡 사용 · 남은 ${profile.credits}곡)`}
        </button>
      ) : (
        <p className="text-xs text-muted">남은 변환 곡이 없습니다. 더 필요하시면 소개 페이지의 문의처로 연락해 주세요.</p>
      )}
      {err && <p className="text-xs text-red-600">{err}</p>}
    </div>
  );
}
