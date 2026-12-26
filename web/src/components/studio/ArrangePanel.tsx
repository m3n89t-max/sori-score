"use client";

import { useState } from "react";
import { arrangeJob, logArrangement, songEdits, type JobStatus, type ScoreEdit } from "@/lib/api";
import { history, type HistoryItem } from "@/lib/history";
import LevelSlider from "@/components/LevelSlider";
import { ACCOMP_STYLES, ARRANGEMENTS, describeParts, LEVELS, ORCH_INSTRUMENTS, ROLES, type AccompStyle, type Arrangement, type Instrument, type Level, type OrchInstrument, type PartSpec, type Role } from "@/lib/site";
import { keyLabel, partKey, type PartInfo } from "@/lib/studio";
import { TUNINGS, tuningOf, type Tuning } from "@/lib/tab";
import { Btn } from "./BarEditor";

type Props = {
  item: HistoryItem;
  status: JobStatus;
  infos: PartInfo[];
  musicKey: string; // 지금 악보의 조 ("D major")
  tempo: number;
  busy: boolean;
  asWritten: boolean;
  onEdit: (edits: ScoreEdit[]) => void; // 바로 서버에 적용
  onOpenJob: (jobId: string) => void;
};

const P = (role: Role, instrument: OrchInstrument): PartSpec => ({ role, instrument });
/** 누르면 바로 만드는 편성 */
const PRESETS: { label: string; arrangement: Arrangement; parts?: PartSpec[] }[] = [
  { label: "원곡 총보", arrangement: "score" },
  { label: "피아노 한 대", arrangement: "custom", parts: [P("melody", "piano"), P("accomp", "piano"), P("bass", "piano")] },
  { label: "플루트 + 피아노", arrangement: "custom", parts: [P("melody", "flute"), P("accomp", "piano"), P("bass", "piano")] },
  { label: "바이올린 + 피아노", arrangement: "custom", parts: [P("melody", "violin"), P("accomp", "piano"), P("bass", "piano")] },
  { label: "현악 4중주", arrangement: "custom", parts: [P("melody", "violin"), P("harmony", "violin"), P("accomp", "viola"), P("bass", "cello")] },
  { label: "기타 한 대", arrangement: "custom", parts: [P("melody", "guitar"), P("accomp", "guitar")] },
  { label: "기타 2중주", arrangement: "duet" },
  { label: "기타 3중주", arrangement: "trio" },
  { label: "기타 4중주", arrangement: "quartet" },
  { label: "우쿨렐레 한 대", arrangement: "custom", parts: [P("melody", "ukulele"), P("accomp", "ukulele")] },
];

/** 기본 편곡: 조옮김·빠르기·반주법·파트 빼기(지금 악보에서 바로) + 편성·난이도 바꾸기(새 악보로) */
export default function ArrangePanel({ item, status, infos, musicKey, tempo, busy, asWritten, onEdit, onOpenJob }: Props) {
  const [shift, setShift] = useState(0);
  const [bpm, setBpm] = useState<string>("");
  const [level, setLevel] = useState<Level>(item.level);
  const [custom, setCustom] = useState<PartSpec[]>(
    status.arrangement === "custom" && status.parts?.length ? status.parts : [P("melody", "flute"), P("accomp", "piano"), P("bass", "cello")],
  );
  const [making, setMaking] = useState<string | null>(null);
  const nowTuning = tuningOf(status.edits, status.summary?.tuning);
  const [tuning, setTuning] = useState<Tuning>(nowTuning);
  const hasGuitar = infos.some((i) => /기타|guitar/i.test(i.label)) || ["duet", "trio", "quartet"].includes(status.arrangement);
  const [err, setErr] = useState<string | null>(null);
  const hasAccomp = infos.some((i) => i.role.startsWith("accomp")) && !asWritten && !["duet", "trio", "quartet"].includes(status.arrangement);
  const roles = infos.map((i) => i.role);
  const carried = songEdits(status.edits);
  const noteEdits = (status.edits?.length ?? 0) - carried.length;

  async function make(label: string, arrangement: Arrangement, parts?: PartSpec[], instrument: Instrument = "guitar") {
    if (!item.apiUrl || !item.accessKey || making) return;
    setMaking(label);
    setErr(null);
    try {
      const { job_id, access_key } = await arrangeJob(item.apiUrl, item.jobId, item.accessKey, {
        arrangement, instrument, level, parts, title: item.title, edits: carried,
      });
      history.add({
        jobId: job_id, accessKey: access_key, apiUrl: item.apiUrl, title: item.title, arrangement, level,
        description: arrangement === "custom" && parts ? describeParts(parts) : ARRANGEMENTS.find((a) => a.value === arrangement)?.label,
        sourceJob: item.sourceJob ?? item.jobId, createdAt: new Date().toISOString(), status: "running", plan: item.plan,
      });
      logArrangement({ kind: "rearrange", job: job_id, source_job: item.sourceJob ?? item.jobId, arrangement, level, parts, detail: "studio" });
      onOpenJob(job_id);
    } catch (e) {
      setErr(e instanceof Error ? e.message : "편곡하지 못했습니다");
    } finally {
      setMaking(null);
    }
  }

  const t = Number(bpm);
  return (
    <div className="grid gap-x-8 gap-y-4 lg:grid-cols-2">
      <section className="space-y-3">
        <h3 className="text-sm font-semibold">지금 악보에서 바꾸기</h3>
        <Row label="조옮김">
          <Btn disabled={busy || shift <= -11} onClick={() => setShift(shift - 1)} label="반음 내리기">−</Btn>
          <span className="min-w-36 text-center text-sm tabular-nums">
            {keyLabel(musicKey, shift)} {shift ? <b className="text-accent-ink">({shift > 0 ? "+" : ""}{shift})</b> : null}
          </span>
          <Btn disabled={busy || shift >= 11} onClick={() => setShift(shift + 1)} label="반음 올리기">＋</Btn>
          <Go disabled={busy || !shift} onClick={() => { onEdit([{ op: "transpose_song", semitones: shift }]); setShift(0); }}>옮기기</Go>
        </Row>
        <Row label="빠르기">
          <label className="flex items-center gap-1 text-sm">
            ♩=
            <input
              type="number" min={30} max={300} inputMode="numeric" value={bpm} placeholder={String(tempo)} aria-label="분당 박 수"
              onChange={(e) => setBpm(e.target.value)}
              className="w-20 rounded border border-line bg-white px-2 py-1 text-sm outline-none focus:border-accent"
            />
          </label>
          <Go disabled={busy || !(t >= 30 && t <= 300) || t === tempo} onClick={() => { onEdit([{ op: "set_tempo", tempo: Math.round(t) }]); setBpm(""); }}>바꾸기</Go>
        </Row>
        {hasAccomp && (
          <Row label="반주법">
            {(Object.keys(ACCOMP_STYLES) as AccompStyle[]).map((s) => (
              <Btn key={s} disabled={busy} onClick={() => onEdit([{ op: "set_style", part: "accomp", style: s }])}>
                {ACCOMP_STYLES[s]}
              </Btn>
            ))}
          </Row>
        )}
        {hasGuitar && !asWritten && (
          <Row label="기타 조율">
            <select
              value={tuning} onChange={(e) => setTuning(e.target.value as Tuning)} aria-label="기타 조율" disabled={busy}
              className="rounded border border-line bg-white px-2 py-1 text-sm outline-none focus:border-accent"
            >
              {(Object.keys(TUNINGS) as Tuning[]).map((k) => <option key={k} value={k}>{TUNINGS[k].label}</option>)}
            </select>
            <Go disabled={busy || tuning === nowTuning} onClick={() => onEdit([{ op: "set_tuning", tuning }])}>바꾸기</Go>
          </Row>
        )}
        {infos.length > 1 && (
          <Row label="파트 빼기">
            {infos.map((i) => (
              <Btn key={i.role} disabled={busy} onClick={() => onEdit([{ op: "remove_part", part: partKey(i.role, roles) }])} label={`${i.label} 파트 빼기`}>
                {i.label} ✕
              </Btn>
            ))}
          </Row>
        )}
        <p className="text-xs text-muted">잘못 바꿨으면 위쪽 &ldquo;되돌리기&rdquo;를 누르세요. 원본은 지워지지 않습니다.</p>
      </section>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold">다른 편성으로 새 악보 만들기</h3>
        <div className="rounded-lg border border-line bg-white px-3 py-2">
          <div className="mb-1 flex items-center justify-between gap-2">
            <span className="text-sm font-medium">난이도</span>
            <span className="text-xs text-muted">지금 악보: {LEVELS.find((l) => l.value === item.level)?.label ?? item.level}</span>
          </div>
          <LevelSlider value={level} onChange={setLevel} disabled={!!making} />
          {!asWritten && (
            <Btn
              disabled={!!making || busy || level === item.level}
              onClick={() => void make("same", status.arrangement as Arrangement, status.arrangement === "custom" ? status.parts ?? undefined : undefined,
                (status.instrument === "classical" ? "classical" : "guitar") as Instrument)}
            >
              {making === "same" ? "만드는 중…" : level === item.level ? "지금 편성 그대로 (다른 난이도를 고르세요)" : `지금 편성 그대로 ${LEVELS.find((l) => l.value === level)?.label}(으)로 새 악보`}
            </Btn>
          )}
          <p className="mt-1 text-xs text-muted">새 악보는 내 악보함에 따로 생기고, 지금 악보는 그대로 남아요. 아래 편성 단추도 이 난이도로 만들어요.</p>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {PRESETS.map((x) => (
            <Btn key={x.label} disabled={!!making || busy} onClick={() => void make(x.label, x.arrangement, x.parts)}>
              {making === x.label ? "만드는 중…" : x.label}
            </Btn>
          ))}
        </div>
        <details className="rounded-lg border border-line bg-white px-3 py-2">
          <summary className="cursor-pointer text-sm">악기 직접 고르기</summary>
          <div className="mt-2 space-y-1.5">
            {custom.map((c, i) => (
              <div key={i} className="flex items-center gap-1.5">
                <span className="w-5 text-xs text-muted">{i + 1}</span>
                <Select label={`${i + 1}번 역할`} value={c.role} options={ROLES} onChange={(v) => setCustom(custom.map((x, k) => (k === i ? { ...x, role: v } : x)))} />
                <Select label={`${i + 1}번 악기`} value={c.instrument} options={ORCH_INSTRUMENTS} onChange={(v) => setCustom(custom.map((x, k) => (k === i ? { ...x, instrument: v } : x)))} />
                <Btn disabled={custom.length <= 1} onClick={() => setCustom(custom.filter((_, k) => k !== i))} label={`${i + 1}번 파트 빼기`}>✕</Btn>
              </div>
            ))}
            <div className="flex gap-1.5 pt-1">
              <Btn disabled={custom.length >= 6} onClick={() => setCustom([...custom, P("harmony", "violin")])}>＋ 파트</Btn>
              <Go disabled={!!making || busy} onClick={() => void make("custom", "custom", custom)}>{making === "custom" ? "만드는 중…" : "이 편성으로 만들기"}</Go>
            </div>
          </div>
        </details>
        {noteEdits > 0 && <p className="text-xs text-muted">조·빠르기·코드는 새 악보에도 이어집니다. 음 하나하나 고친 것({noteEdits}개)은 편성마다 음이 달라 이어지지 않습니다.</p>}
        {err && <p className="text-xs text-red-600">{err}</p>}
      </section>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="w-16 shrink-0 text-xs text-muted">{label}</span>
      {children}
    </div>
  );
}

function Go({ children, onClick, disabled }: { children: React.ReactNode; onClick: () => void; disabled?: boolean }) {
  return (
    <button type="button" onClick={onClick} disabled={disabled} className="rounded bg-accent px-2.5 py-1 text-xs font-medium text-white transition enabled:hover:bg-accent-ink disabled:opacity-40">
      {children}
    </button>
  );
}

function Select<T extends string>({ label, value, options, onChange }: { label: string; value: T; options: Record<T, string>; onChange: (v: T) => void }) {
  return (
    <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value as T)} className="min-w-0 flex-1 rounded border border-line bg-white px-1.5 py-1 text-xs">
      {(Object.keys(options) as T[]).map((k) => (
        <option key={k} value={k}>
          {options[k]}
        </option>
      ))}
    </select>
  );
}
