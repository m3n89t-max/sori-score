"use client";

import { useEffect, useMemo, useState } from "react";
import ScoreViewer, { type ScoreViewerProps } from "./ScoreViewer";
import { deleteSound, fetchAgain, fileUrl, logArrangement, unlockJob, type FileKind, type JobStatus } from "@/lib/api";
import { refreshProfile, useAuth } from "@/lib/auth";
import { history } from "@/lib/history";
import { LoginButtons } from "./AccountBox";
import { extractPart, listParts, prepareForVerovio } from "@/lib/musicxml";
import { applyTabMode, fretted, tuningOf, type TabMode, type Tuning } from "@/lib/tab";

const VIEW_KEY = "sori.scoreView";
const VIEWS: { value: TabMode; label: string }[] = [
  { value: "staff", label: "오선보" },
  { value: "tab", label: "TAB" },
  { value: "both", label: "오선+TAB" },
];

type Props = { apiUrl: string; jobId: string; accessKey: string; status: JobStatus };

const DOWNLOADS: { kind: FileKind; label: string; hint: string }[] = [
  { kind: "musicxml", label: "MusicXML", hint: "MuseScore·Guitar Pro·Finale 에서 열기" },
  { kind: "midi", label: "MIDI", hint: "DAW·재생용" },
  { kind: "pdf", label: "PDF", hint: "인쇄용 악보" },
  { kind: "tab_pdf", label: "TAB PDF", hint: "기타·우쿨렐레 타브 악보 (우쿨렐레는 코드 운지표 포함)" },
  { kind: "gp5", label: "GP5", hint: "Guitar Pro 5 (운지 포함)" },
  { kind: "analysis", label: "분석 JSON", hint: "박자·멜로디·코드 등 채보 결과 (개발자용)" },
];

/** 결과 카드 본문: 요약 → 파트 탭 + 악보 미리보기 → 내려받기. 작업실(Studio)은 아래 조각들을 따로 쓴다. */
export default function ResultPanel({ apiUrl, jobId, accessKey, status }: Props) {
  const [unlocked, setUnlocked] = useState(false);
  const preview = status.plan === "preview" && !unlocked;
  return (
    <div className="mt-4 space-y-4">
      <ResultNotes status={status} />
      <ScoreBlock apiUrl={apiUrl} jobId={jobId} accessKey={accessKey} version={status.version ?? 0} reloadKey={unlocked} playable={!preview} tuning={tuningOf(status.edits, status.summary?.tuning)} />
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
      {!preview && <Downloads apiUrl={apiUrl} jobId={jobId} accessKey={accessKey} status={status} />}
    </div>
  );
}

/** 파트 탭 + 보기(오선보·TAB) + 악보. 작업실에서는 고른 마디 표시·마디 누르기가 더해진다. */
export function ScoreBlock({
  apiUrl, jobId, accessKey, version, reloadKey, playable = true, viewer, tuning = "standard", onPart,
}: {
  tuning?: Tuning; // 기타 조율 (TAB 보기의 줄·프렛)
  /** 파트 탭을 고르면 ("all" = 전체) 악보와 함께 알린다 — 작업실이 그 파트만 소리 낸다 */
  onPart?: (id: string, xml: string | null) => void;
  apiUrl: string;
  jobId: string;
  accessKey: string;
  version: number; // 부분 수정(3-3)으로 다시 만들면 오름 → 악보를 다시 받는다
  reloadKey?: unknown;
  playable?: boolean;
  viewer?: Pick<ScoreViewerProps, "selection" | "playingBar" | "onPick">;
}) {
  const [xml, setXml] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [part, setPart] = useState<string>("all");
  // 오선보 ↔ TAB (기타·베이스·우쿨렐레 파트). 고른 보기는 이 브라우저에 기억한다
  const [view, setView] = useState<TabMode>(() => {
    if (typeof window === "undefined") return "staff";
    const v = window.localStorage.getItem(VIEW_KEY);
    return v === "tab" || v === "both" ? v : "staff";
  });

  useEffect(() => {
    let alive = true;
    fetchAgain(fileUrl(apiUrl, jobId, accessKey, "musicxml", version), { cache: "no-store" })
      .then((r) => (r.ok ? r.text() : Promise.reject(new Error(`악보 파일을 받지 못했습니다 (${r.status})`))))
      .then((t) => {
        if (!alive) return;
        setErr(null);
        setXml(t);
      })
      .catch((e) => alive && setErr(e instanceof Error ? e.message : "악보 파일을 받지 못했습니다"));
    return () => {
      alive = false;
    };
  }, [apiUrl, jobId, accessKey, reloadKey, version]);

  const parts = useMemo(() => (xml ? listParts(xml) : []), [xml]);
  const chosen = parts.some((p) => p.id === part) ? part : "all"; // 파트를 빼서 없어졌으면 전체로
  // 보이는 파트 중 줄 악기가 있을 때만 TAB 전환을 보여 준다
  const canTab = parts.some((p) => (chosen === "all" || p.id === chosen) && fretted(p.name));
  const mode: TabMode = canTab ? view : "staff";
  useEffect(() => {
    onPart?.(chosen, xml);
  }, [onPart, chosen, xml]);
  const shown = useMemo(
    () => (xml ? prepareForVerovio(applyTabMode(chosen !== "all" ? extractPart(xml, chosen) : xml, mode, tuning)) : null),
    [xml, chosen, mode, tuning],
  );
  function chooseView(v: TabMode) {
    setView(v);
    window.localStorage.setItem(VIEW_KEY, v);
  }

  return (
    <div className="space-y-3">
      {(parts.length > 1 || canTab) && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          {/* 파트 탭 (총보는 전체 + 각 파트, 편곡은 각 파트) */}
          {parts.length > 1 && (
            <div className="flex flex-wrap gap-1.5">
              <Tab active={chosen === "all"} onClick={() => setPart("all")}>
                전체
              </Tab>
              {parts.map((p) => (
                <Tab key={p.id} active={chosen === p.id} onClick={() => setPart(p.id)}>
                  {p.name}
                </Tab>
              ))}
            </div>
          )}
          {canTab && (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs text-muted">보기</span>
              <div className="inline-flex overflow-hidden rounded-full border border-line" role="group" aria-label="악보 보기 방식">
                {VIEWS.map((v) => (
                  <button
                    key={v.value}
                    type="button"
                    onClick={() => chooseView(v.value)}
                    aria-pressed={view === v.value}
                    className={`px-3 py-1 text-xs transition ${view === v.value ? "bg-accent text-white" : "hover:bg-paper"}`}
                  >
                    {v.label}
                  </button>
                ))}
              </div>
              {mode !== "staff" && <span className="text-xs text-muted">줄·프렛은 화면에서 자동으로 정한 운지입니다</span>}
            </div>
          )}
        </div>
      )}
      {err ? (
        <p className="text-sm text-red-600">{err}</p>
      ) : shown ? (
        <ScoreViewer xml={shown} playable={playable} {...viewer} />
      ) : (
        <p className="py-6 text-center text-sm text-muted">악보 파일을 받는 중…</p>
      )}
    </div>
  );
}

/** 조·빠르기·마디 수 요약과 알려 둘 점 */
export function ResultNotes({ status }: { status: JobStatus }) {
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

  // 영상 속 악보 그대로 옮기기(3-9): 못 읽어 소리로 채보했거나, 박자가 안 맞아 원본과 견줘 볼 마디가 있으면 알린다
  const sheet = (s.sheet ?? {}) as { video?: boolean; check_bars?: number[] };
  // 올린 악보 그대로 옮긴 결과(3-12)
  const pageBars = s.written && Array.isArray(s.check_bars) ? (s.check_bars as number[]) : [];
  const checkBars = sheet.video && Array.isArray(sheet.check_bars) ? sheet.check_bars : [];
  const videoNote = s.video_score_failed
    ? "영상 속 악보를 읽지 못해 소리로 채보했습니다."
    : checkBars.length
      ? `영상과 비교해 볼 마디: ${checkBars.slice(0, 20).join(", ")}${checkBars.length > 20 ? ` 외 ${checkBars.length - 20}개` : ""} (박자가 딱 맞지 않게 읽혔습니다)`
      : pageBars.length
        ? `원본 악보와 비교해 볼 마디: ${pageBars.slice(0, 20).join(", ")}${pageBars.length > 20 ? ` 외 ${pageBars.length - 20}개` : ""} (또렷이 읽지 못했습니다)`
        : null;
  // 악보 + 소리 합치기(3-11): 영상 악보에 없던 것을 같은 영상의 소리에서 더했으면 알린다
  const merged = (s.merged ?? null) as { ok?: boolean; added?: string[] } | null;
  const ADDED_KO: Record<string, string> = { bass: "베이스", drums: "드럼", chords: "코드", tempo: "빠르기" };
  const addedKo = merged?.ok ? (merged.added ?? []).map((a) => ADDED_KO[a]).filter(Boolean) : [];
  const mergeNote = addedKo.length ? `악보에 없어 영상의 소리에서 채보해 더한 것: ${addedKo.join("·")}` : null;
  // 원음을 나눠 듣고 악기마다 고른 채보 모델 (엔진 pipeline.engines_used)
  const PART_KO: Record<string, string> = { vocals: "노래", guitar: "기타", bass: "베이스", drums: "드럼", piano: "피아노", lead: "멜로디" };
  const ENGINE_KO: Record<string, string> = { "ours-guitar": "기타 전용 모델", guitab: "Guitab", yourmt3: "다악기 모델", "ours-lead": "멜로디 전용 모델", basic_pitch: "Basic Pitch", drums: "타격 분석" };
  const engines = Object.entries((s.engines ?? {}) as Record<string, string>).filter(([p, e]) => PART_KO[p] && ENGINE_KO[e]);
  const engineNote = engines.length ? `원음을 듣고 고른 엔진: ${engines.map(([p, e]) => `${PART_KO[p]} → ${ENGINE_KO[e]}`).join(" · ")}` : null;
  // 재검증(engine/verify.py): 원음을 다섯 번 다시 듣고 채보와 대조한 결과
  const checked = (s.verify ?? null) as { passes?: number; added?: number; removed?: number; bars?: number[] } | null;
  const verifyNote = checked?.passes
    ? `원음을 ${checked.passes}번 다시 듣고 대조했습니다: 빠진 음 ${checked.added ?? 0}개를 더하고 잘못 들은 음 ${checked.removed ?? 0}개를 뺐습니다.${checked.bars?.length ? ` 들을 때마다 달라 확인해 볼 마디: ${checked.bars.join(", ")}` : ""}`
    : null;
  const meterChanges = Array.isArray(s.meter_changes) ? s.meter_changes.length : 0;
  const meterNote = meterChanges ? `곡 중간에 박자표가 바뀌는 곳 ${meterChanges}군데를 찾아 표시했습니다.` : null;
  return (
    <div className="space-y-1.5 empty:hidden">
      {summaryLine && <p className="text-xs text-muted">{summaryLine}</p>}
      {status.engine === "muscriptor" && (
        <p className="text-xs text-accent-ink">
          예전 시험 엔진(MuScriptor)으로 채보한 악보입니다. 다시 올리면 원음을 듣고 악기에 맞는 엔진을 골라 채보합니다.
        </p>
      )}
      {engineNote && <p className="text-xs text-muted">{engineNote}</p>}
      {Number(s.taps) > 0 && <p className="text-xs text-muted">× 표는 줄을 막거나 몸통을 쳐서 내는 기타의 &ldquo;탁&rdquo; 소리입니다 ({Number(s.taps)}번).</p>}
      {verifyNote && <p className="text-xs text-muted">{verifyNote}</p>}
      {videoNote && <p className="text-xs text-muted">{videoNote}</p>}
      {mergeNote && <p className="text-xs text-muted">{mergeNote}</p>}
      {meterNote && <p className="text-xs text-muted">{meterNote}</p>}
      {s.lyrics_heard === true && (
        <p className="text-xs text-muted">
          가사는 노래에서 들리는 대로 받아 적어 틀린 글자가 있을 수 있습니다. 대화에 바른 가사를 붙여 넣으면 그 글자로 바꿉니다.
        </p>
      )}
    </div>
  );
}

/** MP3·악보 파일 내려받기, 원곡 소리 지우기, 의견 */
export function Downloads({ apiUrl, jobId, accessKey, status }: Props) {
  const version = status.version ?? 0;
  const files = status.files ?? {};
  return (
    <div className="space-y-4">
      <div>
        <Mp3Box key={`${jobId}:${version}`} url={fileUrl(apiUrl, jobId, accessKey, "mp3", version)} title={status.title}
          onUse={(how) => logArrangement({ kind: "download", job: jobId, arrangement: status.arrangement, level: status.level, detail: `mp3:${how}` })} />
        <div className="mb-1.5 mt-3 text-xs font-medium text-muted">악보 파일</div>
        <div className="flex flex-wrap gap-2">
          {DOWNLOADS.filter((d) => d.kind in files).map((d) => (
            <a
              key={d.kind}
              href={fileUrl(apiUrl, jobId, accessKey, d.kind, version)}
              download
              onClick={() => logArrangement({ kind: "download", job: jobId, arrangement: status.arrangement, level: status.level, detail: d.kind })}
              title={d.hint}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm transition hover:border-accent hover:text-accent-ink"
            >
              {d.label}
            </a>
          ))}
        </div>
        <p className="mt-1.5 text-xs text-muted">Guitar Pro 는 MusicXML 또는 GP5 로 열 수 있습니다. 악보는 직접 지울 때까지 보관됩니다.</p>
      </div>
      {status.sound && <SoundBox key={jobId} onDelete={() => deleteSound(apiUrl, jobId, accessKey)} />}
      <FeedbackBox key={`${jobId}:${version}`} jobId={jobId} status={status} />
    </div>
  );
}

/** 편곡 참고용으로 남겨 둔 원곡 소리 안내 + 소리만 지우기 (3-10). 한 번 더 눌러야 지운다 */
function SoundBox({ onDelete }: { onDelete: () => Promise<void> }) {
  const [state, setState] = useState<"kept" | "confirm" | "busy" | "gone">("kept");
  const [err, setErr] = useState<string | null>(null);

  async function remove() {
    setState("busy");
    setErr(null);
    try {
      await onDelete();
      setState("gone");
    } catch (e) {
      setErr(e instanceof Error ? e.message : "원곡 소리를 지우지 못했습니다");
      setState("kept");
    }
  }

  if (state === "gone") return <p className="text-xs text-muted">원곡 소리를 지웠습니다. 악보는 그대로 있습니다.</p>;
  return (
    <p className="text-xs text-muted">
      편곡에 참고하려고 원곡 소리만 보관하고 있습니다(영상은 지웠습니다).{" "}
      <button
        type="button"
        disabled={state === "busy"}
        onClick={() => (state === "confirm" ? void remove() : setState("confirm"))}
        className="underline hover:text-foreground disabled:opacity-60"
      >
        {state === "busy" ? "지우는 중…" : state === "confirm" ? "한 번 더 누르면 지웁니다" : "소리만 지우기"}
      </button>
      {err && <span className="ml-2 text-red-600">{err}</span>}
    </p>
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
      ) : profile && (profile.credits > 0 || profile.is_admin) ? (
        <button
          onClick={() => void unlock()}
          disabled={busy}
          className="rounded-lg bg-accent px-4 py-2 text-sm font-medium text-white transition hover:opacity-90 disabled:opacity-60"
        >
          {busy ? "여는 중…" : profile.is_admin ? "전체 악보 열기 (관리자)" : `전체 악보 열기 (1곡 사용 · 남은 ${profile.credits}곡)`}
        </button>
      ) : (
        <p className="text-xs text-muted">남은 변환 곡이 없습니다. 더 필요하시면 소개 페이지의 문의처로 연락해 주세요.</p>
      )}
      {err && <p className="text-xs text-red-600">{err}</p>}
    </div>
  );
}

/**
 * 이 악보가 마음에 드는지 (생태계 1단계). 좋았던 편곡·고친 방법이 다음 사용자에게 쓰일 수 있도록 모은다.
 * 수정할 때마다(version) 다시 물을 수 있게 key 로 새로 그린다. 같은 판에 두 번 보내지 않도록 브라우저에 기억한다.
 */
function FeedbackBox({ jobId, status }: { jobId: string; status: JobStatus }) {
  const storeKey = `sori.fb.${jobId}.${status.version ?? 0}`;
  // 이미 보낸 판이면 처음부터 고맙다는 말만
  const [done, setDone] = useState(() => typeof window !== "undefined" && !!window.localStorage.getItem(storeKey));
  const [rating, setRating] = useState<1 | -1 | null>(null);
  const [note, setNote] = useState("");

  function send(r: 1 | -1, detail?: string) {
    logArrangement({
      kind: "feedback", job: jobId, rating: r, detail, arrangement: status.arrangement, instrument: status.instrument,
      level: status.level, parts: status.parts ?? undefined, edits: status.edits ?? undefined,
    });
    window.localStorage.setItem(storeKey, String(r));
    setDone(true);
  }

  if (done) return <p className="text-xs text-muted">의견 고맙습니다. 더 좋은 편곡을 만드는 데 쓰겠습니다.</p>;

  return (
    <div className="rounded-lg border border-line bg-white/60 px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="text-muted">이 악보, 연주하기 괜찮나요?</span>
        <button
          type="button"
          onClick={() => send(1)}
          className={`rounded-md border px-2.5 py-1 transition hover:border-accent border-line`}
        >
          👍 좋아요
        </button>
        <button
          type="button"
          onClick={() => setRating(-1)}
          className={`rounded-md border px-2.5 py-1 transition hover:border-accent ${rating === -1 ? "border-accent bg-accent/10" : "border-line"}`}
        >
          👎 아쉬워요
        </button>
      </div>
      {rating === -1 && (
        <form
          className="mt-2 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            send(-1, note.trim() || undefined);
          }}
        >
          <input
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={300}
            placeholder="어디가 아쉬웠나요? (예: 박자가 너무 어려워요, 베이스가 안 맞아요)"
            className="min-w-0 flex-1 rounded-md border border-line px-2 py-1 text-sm"
          />
          <button type="submit" className="shrink-0 rounded-md bg-accent px-3 py-1 text-white">의견 보내기</button>
        </form>
      )}
      <p className="mt-1.5 text-xs text-muted">편곡 방식(편성·수정한 곳·평가)만 모아 더 나은 편곡에 씁니다. 악보·음원·개인정보는 모으지 않습니다.</p>
    </div>
  );
}

/** 악보 소리 MP3: 처음 누르면 서버가 만들고(30초 안팎), 그다음 내려받기·카톡·문자로 보내기 (휴대폰 공유 창) */
function Mp3Box({ url, title, onUse }: { url: string; title: string; onUse: (how: "save" | "share") => void }) {
  const [state, setState] = useState<"idle" | "making" | "ready" | "error">("idle");
  const [file, setFile] = useState<File | null>(null);
  const [objUrl, setObjUrl] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const name = `${(title || "소리악보").replace(/[\\/:*?"<>|]/g, "_")}.mp3`;

  useEffect(() => () => {
    if (objUrl) URL.revokeObjectURL(objUrl);
  }, [objUrl]);

  async function make() {
    setState("making");
    setMsg(null);
    try {
      const r = await fetch(url, { cache: "no-store" });
      if (!r.ok) {
        const d = (await r.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(d?.detail ?? `소리 파일을 만들지 못했습니다 (${r.status})`);
      }
      const blob = await r.blob();
      const f = new File([blob], name, { type: "audio/mpeg" });
      setFile(f);
      setObjUrl(URL.createObjectURL(f));
      setState("ready");
    } catch (e) {
      setMsg(e instanceof Error ? e.message : "소리 파일을 만들지 못했습니다");
      setState("error");
    }
  }

  const canShare = typeof navigator !== "undefined" && !!file && !!navigator.canShare?.({ files: [file] });

  async function share() {
    if (!file) return;
    try {
      await navigator.share({ files: [file], title: name });
      onUse("share");
    } catch (e) {
      if ((e as DOMException)?.name !== "AbortError") setMsg("공유 창을 열지 못했습니다. 내려받은 뒤 카톡·문자에서 파일로 보내 주세요.");
    }
  }

  return (
    <div className="rounded-lg border border-line bg-paper p-3">
      <div className="text-sm font-medium">🎧 악보 소리 MP3</div>
      <p className="mt-0.5 text-xs text-muted">악보대로 연주한 소리입니다. 카톡·문자로 보내 연습용으로 들려줄 수 있어요.</p>
      <div className="mt-2 flex flex-wrap items-center gap-2">
        {state === "ready" && objUrl ? (
          <>
            <a href={objUrl} download={name} onClick={() => onUse("save")}
              className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm transition hover:border-accent hover:text-accent-ink">
              MP3 내려받기
            </a>
            {canShare && (
              <button onClick={() => void share()}
                className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white transition hover:opacity-90">
                카톡·문자로 보내기
              </button>
            )}
            <audio src={objUrl} controls preload="none" className="h-8 max-w-full" />
          </>
        ) : (
          <button onClick={() => void make()} disabled={state === "making"}
            className="rounded-lg border border-line bg-white px-3 py-1.5 text-sm transition hover:border-accent hover:text-accent-ink disabled:opacity-60">
            {state === "making" ? "소리 만드는 중… (30초 안팎)" : state === "error" ? "다시 시도" : "MP3 만들기"}
          </button>
        )}
      </div>
      {msg && <p className="mt-1.5 text-xs text-red-600">{msg}</p>}
      {state === "ready" && !canShare && (
        <p className="mt-1.5 text-xs text-muted">PC 에서는 내려받은 파일을 카톡 PC 버전 대화방에 끌어다 놓으면 보낼 수 있어요.</p>
      )}
    </div>
  );
}
