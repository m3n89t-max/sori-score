"use client";

/**
 * 단계별로 악보 만들기 (2026-12-22): 곡 고르기(파일·링크·녹음) → 오디오 자르기 → 악기 → 방식 → 확인.
 * AI 대화 없이 버튼으로 정해 바로 변환을 시작한다. 편성 규칙은 lib/wizard.ts.
 */
import LevelSlider from "@/components/LevelSlider";
import { useEffect, useMemo, useRef, useState } from "react";
import type { StartInput } from "@/lib/chat";
import { LINK_NOTICE, UPLOAD_LIMITS, findMediaLink, isYouTubeLink } from "@/lib/site";
import {
  INSTRUMENTS, cardOf, choiceLabel, etaText, fitClip, fmtTime, hasCount, instrumentOf, methodText, parseTime, toStart,
  type Choice, type Method,
} from "@/lib/wizard";

type Step = "source" | "trim" | "instrument" | "method" | "confirm";
const STEP_TITLE: Record<Step, string> = {
  source: "곡 고르기",
  trim: "오디오 자르기",
  instrument: "악기 선택",
  method: "어떤 방식으로 악보를 만들까요?",
  confirm: "채보 준비 완료",
};

export type WizardFile = { file: File; duration: number | null; onScreen?: boolean };
export type WizardStart = { input: StartInput; clip: [number, number] | null; link: string | null; summary: string };

type Props = {
  file: WizardFile | null;
  looking: boolean; // 동영상 화면에 악보가 있는지 살피는 중
  link?: string;
  focusLink?: boolean;
  startAt: "source" | "trim" | "instrument";
  error: string | null;
  canRecord: boolean;
  plan: { member: boolean; credits: number | null };
  onPickFile: (f: File) => void;
  onRecord: () => void;
  onClose: () => void;
  onChat: () => void; // 대화로 정하기
  onStart: (r: WizardStart) => void;
};

const isVideo = (name: string) => /\.(mp4|mov|webm)$/i.test(name);

export default function StartWizard(p: Props) {
  const [use, setUse] = useState<"file" | "link">(p.link && !p.file ? "link" : "file");
  const [linkText, setLinkText] = useState(p.link ?? "");
  const link = use === "link" ? findMediaLink(linkText) : null;
  const src = use === "file" && p.file ? p.file : null;
  const steps: Step[] = ["source", ...(src ? (["trim"] as Step[]) : []), "instrument", "method", "confirm"];
  const [step, setStep] = useState<Step>(p.startAt === "trim" && !p.file ? "source" : p.startAt);
  const [duration, setDuration] = useState<number | null>(p.file?.duration ?? null);
  const [clip, setClip] = useState<[number, number] | null>(null);
  const [choice, setChoice] = useState<Choice>({ kind: "score" });
  const [method, setMethod] = useState<Method | null>(null);
  const [guitarSolo, setGuitarSolo] = useState(false);
  const [withPiano, setWithPiano] = useState(false);
  const [more, setMore] = useState(false);
  const [title, setTitle] = useState("");
  const [rights, setRights] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const headRef = useRef<HTMLHeadingElement>(null);
  const linkRef = useRef<HTMLInputElement>(null);

  // 파일이 바뀌면 길이·구간·제목을 새로 (렌더 중에 맞춘다)
  const [seen, setSeen] = useState<File | null>(null);
  if (p.file && p.file.file !== seen) {
    setSeen(p.file.file);
    setDuration(p.file.duration);
    setClip(p.file.duration ? fitClip(0, UPLOAD_LIMITS.maxSeconds, p.file.duration, UPLOAD_LIMITS.maxSeconds) : null);
    setTitle(p.file.file.name.replace(/\.[^.]+$/, "").slice(0, 80));
    setUse("file");
  }

  useEffect(() => {
    if (step === "source" && p.focusLink) linkRef.current?.focus();
    else headRef.current?.focus();
  }, [step, p.focusLink]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && p.onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [p]);

  const videoOk = !!src && isVideo(src.file.name) && !!src.onScreen;
  const m: Method | null = method === "video" && !videoOk ? null : method;
  const tooLong = !!src && duration !== null && duration > UPLOAD_LIMITS.maxSeconds;
  const i = Math.max(0, steps.indexOf(step));

  function canNext(): boolean {
    if (step === "source") return !!src || !!link;
    if (step === "trim") return !tooLong || !!clip;
    if (step === "method") return !!m;
    return true;
  }
  function go(d: 1 | -1) {
    const next = steps[i + d];
    if (next) setStep(next);
  }
  function start() {
    if (!m) return;
    const name = title.trim() || (src ? src.file.name.replace(/\.[^.]+$/, "") : "");
    const input = toStart(choice, m, { title: name, link: link ?? undefined, guitarSolo, withPiano });
    const whole = !clip || !duration || (clip[0] < 0.05 && clip[1] > duration - 0.05);
    const cut = src && m !== "video" && !whole ? clip : null;
    const summary = [
      choiceLabel(choice, withPiano),
      methodText(choice, m).title,
      ...(cut ? [`${fmtTime(cut[0])}~${fmtTime(cut[1])}`] : []),
      ...(guitarSolo && input.sources.length ? ["기타 혼자 치는 녹음"] : []),
    ].join(" · ");
    p.onStart({ input, clip: cut, link, summary });
  }

  return (
    <div className="fixed inset-0 z-50 overflow-y-auto bg-paper" role="dialog" aria-modal="true" aria-label="단계별로 악보 만들기">
      <div className="mx-auto flex min-h-full w-full max-w-3xl flex-col bg-white px-5 pb-6 pt-5 shadow-sm sm:px-8 md:my-8 md:min-h-[calc(100%-4rem)] md:rounded-3xl md:pt-8">
        <div className="flex items-center gap-1.5" aria-hidden>
          {steps.map((s, k) => (
            <span key={s} className={`h-1 flex-1 rounded-full ${k <= i ? "bg-accent" : "bg-line"}`} />
          ))}
        </div>
        <div className="mt-3 flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-medium text-accent-ink">소리악보 · {i + 1} / {steps.length}단계</p>
            <h2 ref={headRef} tabIndex={-1} className="mt-0.5 text-2xl font-bold tracking-tight outline-none md:text-3xl">
              {STEP_TITLE[step]}
            </h2>
          </div>
          <div className="flex shrink-0 items-center gap-1">
            <button type="button" onClick={p.onChat} className="rounded-full px-3 py-1.5 text-xs text-muted transition hover:text-accent-ink">
              대화로 정하기
            </button>
            <button type="button" onClick={p.onClose} aria-label="닫기" className="rounded-full px-2.5 py-1 text-lg text-muted hover:text-foreground">
              ✕
            </button>
          </div>
        </div>

        <div className="mt-6 flex-1 break-keep">
          {p.error && <p className="mb-3 text-sm text-red-600">{p.error}</p>}

          {step === "source" && (
            <div className="space-y-3">
              <button
                type="button"
                onClick={() => fileRef.current?.click()}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  e.preventDefault();
                  const f = e.dataTransfer.files[0];
                  if (f) p.onPickFile(f);
                }}
                className={`flex w-full flex-col items-center justify-center rounded-2xl border-2 border-dashed px-4 py-8 text-center transition hover:border-accent ${use === "file" && src ? "border-accent bg-paper" : "border-line bg-paper/40"}`}
              >
                {p.file ? (
                  <>
                    <span className="text-2xl" aria-hidden>🎵</span>
                    <span className="mt-2 max-w-full truncate font-medium">{p.file.file.name}</span>
                    <span className="mt-1 text-xs text-muted">
                      {(p.file.file.size / 1024 / 1024).toFixed(1)}MB{p.file.duration ? ` · ${fmtTime(p.file.duration)}` : ""} · 눌러서 다른 파일 고르기
                    </span>
                  </>
                ) : (
                  <>
                    <span className="text-2xl" aria-hidden>⬆</span>
                    <span className="mt-2 font-medium">음원·동영상 파일 고르기</span>
                    <span className="mt-1 text-xs text-muted">끌어 놓아도 돼요 · mp3·m4a·wav·mp4 등, 300MB·30분까지 (10분 이하 구간을 골라요)</span>
                  </>
                )}
              </button>
              <input
                ref={fileRef}
                type="file"
                className="hidden"
                accept={[...UPLOAD_LIMITS.acceptAttr, ...UPLOAD_LIMITS.accept].join(",")}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) p.onPickFile(f);
                  e.target.value = "";
                }}
              />
              <label className={`flex items-center gap-2 rounded-2xl border px-4 py-3 ${use === "link" && link ? "border-accent bg-paper" : "border-line"}`}>
                <span aria-hidden>🔗</span>
                <input
                  ref={linkRef}
                  value={linkText}
                  onChange={(e) => {
                    setLinkText(e.target.value);
                    setUse(e.target.value.trim() ? "link" : "file");
                  }}
                  onFocus={() => linkText.trim() && setUse("link")}
                  placeholder="링크 붙여 넣기 (유튜브·SoundCloud·Vimeo·구글 드라이브·Dropbox)"
                  aria-label="링크 붙여 넣기"
                  className="min-w-0 flex-1 bg-transparent text-[15px] outline-none placeholder:text-muted"
                />
              </label>
              {use === "link" && linkText.trim() && !link && <p className="px-1 text-xs text-red-600">변환할 수 있는 링크가 아니에요.</p>}
              {link && isYouTubeLink(link) && (
                <p className="px-1 text-xs text-muted">
                  유튜브는 서버 접근을 막아 실패할 수 있어요. PC 크롬·엣지는 🎙 탭 소리 녹음으로, 휴대폰은 화면 녹화 파일로 올리면 돼요.
                </p>
              )}
              {p.canRecord && (
                <button
                  type="button"
                  onClick={p.onRecord}
                  className="flex w-full items-center gap-3 rounded-2xl border border-line px-4 py-3 text-left transition hover:border-accent"
                >
                  <span className="text-xl" aria-hidden>🎙</span>
                  <span>
                    <span className="block font-medium">탭 소리 녹음</span>
                    <span className="block text-xs text-muted">다른 탭(유튜브 등)에서 나는 소리를 녹음해요 · 최대 10분</span>
                  </span>
                </button>
              )}
            </div>
          )}

          {step === "trim" && src && (
            <TrimBar
              key={`${src.file.name}:${src.file.size}`}
              file={src.file}
              duration={duration}
              onDuration={(d) => {
                setDuration(d);
                setClip((c) => c ?? fitClip(0, UPLOAD_LIMITS.maxSeconds, d, UPLOAD_LIMITS.maxSeconds));
              }}
              value={clip}
              onChange={setClip}
            />
          )}

          {step === "instrument" && (
            <div className="space-y-5">
              <button
                type="button"
                aria-pressed={choice.kind === "score"}
                onClick={() => setChoice({ kind: "score" })}
                className={card(choice.kind === "score")}
              >
                <span className="flex items-center gap-2 font-medium">
                  <span aria-hidden>🎼</span> 들리는 악기 모두 (총보) <span className="rounded-full bg-accent/15 px-2 py-0.5 text-[11px] text-accent-ink">추천</span>
                </span>
                <span className="mt-1 block text-sm text-muted">노래·피아노·기타·베이스·드럼 중 들리는 악기를 파트마다 따로, 위에 코드 이름. 결과를 보고 다른 악기로 바꿔도 돼요(몇 초, 곡 수 안 씀).</span>
              </button>
              <div>
                <p className="mb-2 text-sm font-medium">한 악기로 연주</p>
                <div className="grid grid-cols-3 gap-2 sm:grid-cols-4">
                  {INSTRUMENTS.filter((x) => x.main || more || (choice.kind === "solo" && choice.instrument === x.id)).map((x) => {
                    const on = choice.kind === "solo" && choice.instrument === x.id;
                    return (
                      <button
                        key={x.id}
                        type="button"
                        aria-pressed={on}
                        onClick={() => setChoice({ kind: "solo", instrument: x.id, count: on ? choice.count : 1 })}
                        className={`flex flex-col items-center gap-1 rounded-2xl border px-2 py-3 text-sm transition ${on ? "border-accent bg-accent/10 font-medium" : "border-line hover:border-accent"}`}
                      >
                        <span className="text-xl" aria-hidden>{x.icon}</span>
                        {x.label}
                      </button>
                    );
                  })}
                </div>
                {!more && (
                  <button type="button" onClick={() => setMore(true)} className="mt-2 text-xs text-muted underline-offset-2 hover:text-accent-ink hover:underline">
                    다른 악기 더 보기
                  </button>
                )}
              </div>
              {choice.kind === "solo" && hasCount(choice.instrument) && (
                <div className="space-y-3 rounded-2xl bg-paper px-4 py-3">
                  <div>
                    <p className="text-sm font-medium">몇 대로 칠까요?</p>
                    <div className="mt-2 flex gap-2">
                      {[1, 2, 3, 4].map((n) => (
                        <button
                          key={n}
                          type="button"
                          aria-pressed={choice.count === n}
                          onClick={() => setChoice({ ...choice, count: n })}
                          className={`rounded-full border px-4 py-1.5 text-sm ${choice.count === n ? "border-accent bg-accent/10 font-medium" : "border-line bg-white"}`}
                        >
                          {n === 1 ? "혼자" : `${n}대`}
                        </button>
                      ))}
                    </div>
                  </div>
                  <label className="flex items-start gap-2 text-sm">
                    <input type="checkbox" checked={guitarSolo} onChange={(e) => setGuitarSolo(e.target.checked)} className="mt-1" />
                    <span>
                      녹음이 기타 혼자 치는 곡이에요
                      <span className="block text-xs text-muted">노래·다른 악기 없이 기타만 있으면, 악기를 나누지 않고 들어 더 정확해요.</span>
                    </span>
                  </label>
                </div>
              )}
              {choice.kind === "solo" && instrumentOf(choice.instrument).family === "melodic" && (
                <label className="flex items-start gap-2 rounded-2xl bg-paper px-4 py-3 text-sm">
                  <input type="checkbox" checked={withPiano} onChange={(e) => setWithPiano(e.target.checked)} className="mt-1" />
                  <span>
                    피아노 반주도 붙이기
                    <span className="block text-xs text-muted">선율은 {instrumentOf(choice.instrument).label}, 아래에 피아노 반주 악보가 함께 나와요.</span>
                  </span>
                </label>
              )}
              <button type="button" onClick={p.onChat} className="text-sm text-muted underline-offset-2 hover:text-accent-ink hover:underline">
                다른 편성(예: 플루트 + 첼로, 현악 4중주)은 대화로 말해 주세요 →
              </button>
            </div>
          )}

          {step === "method" && (
            <div className="space-y-3">
              {(["faithful", "easy", ...(videoOk ? (["video"] as Method[]) : [])] as Method[]).map((k) => {
                const t = methodText(choice, k);
                return (
                  <button key={k} type="button" aria-pressed={!!m && cardOf(m) === k} onClick={() => setMethod(k)} className={card(!!m && cardOf(m) === k)}>
                    <span className="block font-medium">{t.title}</span>
                    <span className="mt-1 block text-sm">{t.body}</span>
                    <span className="mt-1 block text-xs text-muted">{t.hint}</span>
                  </button>
                );
              })}
              {m && m !== "video" && (
                <div className="rounded-2xl border border-line bg-white px-4 py-3">
                  <p className="mb-1 text-sm font-medium">세부 난이도 <span className="font-normal text-muted">(그대로 두어도 돼요)</span></p>
                  <LevelSlider value={m} onChange={(l) => setMethod(l)} />
                </div>
              )}
              {src && isVideo(src.file.name) && p.looking && <p className="px-1 text-xs text-muted">영상 화면에 악보가 있는지 살피는 중…</p>}
              {m === "video" && clip && duration && (clip[0] > 0.05 || clip[1] < duration - 0.05) && (
                <p className="px-1 text-xs text-muted">영상 속 악보는 영상 전체를 읽어요(고른 구간은 쓰지 않아요).</p>
              )}
            </div>
          )}

          {step === "confirm" && m && (
            <div className="space-y-5">
              <div className="divide-y divide-line rounded-2xl bg-paper">
                <Row
                  icon="🎵"
                  label={link ? "링크" : "녹음"}
                  value={link ?? src?.file.name ?? ""}
                  sub={src && clip && m !== "video" ? `${fmtTime(clip[0])}~${fmtTime(clip[1])}` : undefined}
                  onEdit={() => setStep(src ? "trim" : "source")}
                />
                <Row icon="🎻" label="악기" value={choiceLabel(choice, withPiano)} sub={guitarSolo && choice.kind === "solo" && hasCount(choice.instrument) ? "기타 혼자 치는 녹음" : undefined} onEdit={() => setStep("instrument")} />
                <Row icon="✎" label="방식" value={methodText(choice, m).title} onEdit={() => setStep("method")} />
              </div>
              <label className="block">
                <span className="text-sm font-medium">곡 제목</span>
                <input
                  value={title}
                  onChange={(e) => setTitle(e.target.value.slice(0, 80))}
                  placeholder={link ? "비워 두면 링크의 제목을 써요" : "곡 제목"}
                  className="mt-1.5 w-full rounded-xl border border-line bg-white px-3 py-2 text-[15px] outline-none focus:border-accent"
                />
              </label>
              {link && (
                <ul className="list-disc space-y-1 pl-5 text-xs text-muted">
                  {LINK_NOTICE.items.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              )}
              <label className="flex items-start gap-2 text-sm">
                <input type="checkbox" checked={rights} onChange={(e) => setRights(e.target.checked)} className="mt-1" />
                <span>
                  이 음원을 악보로 옮길 권리가 있거나 권리자의 허락을 받았어요.
                  <span className="block text-xs text-muted">
                    계속하면 소리악보의 <a href="/terms" target="_blank" className="underline">이용약관</a>과{" "}
                    <a href="/privacy" target="_blank" className="underline">개인정보처리방침</a>에 동의하게 돼요.
                  </span>
                </span>
              </label>
              <p className="text-xs text-muted">
                {p.plan.member
                  ? `회원 · 이 곡에 1곡을 써요${p.plan.credits !== null ? ` (남은 ${p.plan.credits}곡)` : ""}. 결과를 다른 악기로 바꾸는 건 곡 수를 쓰지 않아요.`
                  : "비회원 맛보기 · 악보 앞부분만 보여요. 구글·카카오로 가입하면 2곡을 전체 악보로 쓸 수 있어요."}
              </p>
            </div>
          )}
        </div>

        <div className="sticky bottom-0 mt-6 flex items-center justify-between gap-3 bg-background py-3">
          <button
            type="button"
            onClick={() => (i === 0 ? p.onClose() : go(-1))}
            className="rounded-xl border border-line px-4 py-2 text-sm transition hover:border-accent"
          >
            {i === 0 ? "닫기" : "이전 단계"}
          </button>
          {step === "confirm" ? (
            <div className="flex items-center gap-3">
              <span className="text-xs text-muted">{etaText(src && clip && m !== "video" ? clip[1] - clip[0] : duration)}</span>
              <button
                type="button"
                disabled={!rights || !m}
                onClick={start}
                className="rounded-xl bg-accent px-5 py-2 text-sm font-medium text-white transition hover:bg-accent-ink disabled:cursor-not-allowed disabled:opacity-40"
              >
                악보 만들기 시작
              </button>
            </div>
          ) : (
            <button
              type="button"
              disabled={!canNext()}
              onClick={() => go(1)}
              className="rounded-xl bg-accent px-5 py-2 text-sm font-medium text-white transition hover:bg-accent-ink disabled:cursor-not-allowed disabled:opacity-40"
            >
              다음 단계
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

function card(on: boolean) {
  return `block w-full rounded-2xl border px-4 py-3 text-left transition ${on ? "border-accent bg-accent/10" : "border-line hover:border-accent"}`;
}

function Row({ icon, label, value, sub, onEdit }: { icon: string; label: string; value: string; sub?: string; onEdit: () => void }) {
  return (
    <div className="flex items-center gap-3 px-4 py-3">
      <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-white text-lg" aria-hidden>
        {icon}
      </span>
      <div className="min-w-0 flex-1">
        <p className="text-xs text-muted">{label}</p>
        <p className="truncate text-sm font-medium">{value}</p>
        {sub && <p className="text-xs text-muted">{sub}</p>}
      </div>
      <button type="button" onClick={onEdit} className="shrink-0 text-sm text-accent-ink hover:underline">
        수정
      </button>
    </div>
  );
}

const BARS = 120;
const MAX_DECODE = 150 * 1024 * 1024; // 이보다 큰 파일은 파형 없이 (휴대폰 메모리)

/** 파형 위에서 두 손잡이를 끌어 구간을 고른다. ▶ 는 고른 구간만 들려준다 */
function TrimBar({
  file, duration, onDuration, value, onChange,
}: {
  file: File;
  duration: number | null;
  onDuration: (d: number) => void;
  value: [number, number] | null;
  onChange: (v: [number, number]) => void;
}) {
  const url = useMemo(() => URL.createObjectURL(file), [file]);
  useEffect(() => () => URL.revokeObjectURL(url), [url]);
  const [peaks, setPeaks] = useState<number[] | null>(() => (file.size > MAX_DECODE ? [] : null));
  const [playing, setPlaying] = useState(false);
  const [at, setAt] = useState<number | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const bar = useRef<HTMLDivElement>(null);
  const drag = useRef<0 | 1 | null>(null);
  const max = UPLOAD_LIMITS.maxSeconds;

  useEffect(() => {
    let off = false;
    if (file.size > MAX_DECODE) return;
    (async () => {
      try {
        const buf = await file.arrayBuffer();
        const ctx = new OfflineAudioContext(1, 1, 8000);
        const data = (await ctx.decodeAudioData(buf)).getChannelData(0);
        const step = Math.max(1, Math.floor(data.length / BARS));
        const out: number[] = [];
        for (let b = 0; b < BARS; b++) {
          let m = 0;
          for (let k = b * step; k < Math.min(data.length, (b + 1) * step); k += 4) m = Math.max(m, Math.abs(data[k]));
          out.push(m);
        }
        const top = Math.max(...out, 1e-6);
        if (!off) setPeaks(out.map((v) => v / top));
      } catch {
        if (!off) setPeaks([]);
      }
    })();
    return () => {
      off = true;
    };
  }, [file]);

  const d = duration ?? 0;
  const v = value ?? [0, d];
  const pct = (t: number) => (d ? (t / d) * 100 : 0);

  function timeAt(clientX: number) {
    const r = bar.current!.getBoundingClientRect();
    return Math.min(d, Math.max(0, ((clientX - r.left) / r.width) * d));
  }
  function move(which: 0 | 1, t: number) {
    if (which === 0) onChange([Math.min(Math.max(t, v[1] - max), v[1] - 3), v[1]].map((x) => Math.max(0, x)) as [number, number]);
    else onChange([v[0], Math.min(d, Math.max(v[0] + 3, Math.min(t, v[0] + max)))]);
  }
  function play() {
    const a = audio.current;
    if (!a) return;
    if (playing) {
      a.pause();
      return;
    }
    a.currentTime = at !== null && at >= v[0] && at < v[1] ? at : v[0];
    void a.play();
  }

  if (!duration) {
    return (
      <div className="space-y-2 text-sm text-muted">
        <audio ref={audio} src={url} preload="metadata" onLoadedMetadata={(e) => Number.isFinite(e.currentTarget.duration) && onDuration(e.currentTarget.duration)} />
        <p>소리 길이를 읽는 중이에요… 길이를 읽지 못하는 파일은 자르지 않고 전체를 써요.</p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <p className="text-sm text-muted">손잡이를 끌어 채보할 구간을 고르세요. 말소리·박수처럼 필요 없는 앞뒤를 빼면 더 정확해요.</p>
      <audio
        ref={audio}
        src={url}
        preload="metadata"
        onPlay={() => setPlaying(true)}
        onPause={() => setPlaying(false)}
        onTimeUpdate={(e) => {
          const t = e.currentTarget.currentTime;
          setAt(t);
          if (t >= v[1]) e.currentTarget.pause();
        }}
      />
      <div className="flex items-center gap-3">
        <button
          type="button"
          onClick={play}
          aria-label={playing ? "멈춤" : "고른 구간 듣기"}
          className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-foreground text-white"
        >
          {playing ? "❚❚" : "▶"}
        </button>
        <div
          ref={bar}
          className="relative h-16 flex-1 touch-none select-none rounded-xl border border-line bg-paper"
          onPointerDown={(e) => {
            const t = timeAt(e.clientX);
            const which: 0 | 1 = Math.abs(t - v[0]) <= Math.abs(t - v[1]) ? 0 : 1;
            drag.current = which;
            e.currentTarget.setPointerCapture(e.pointerId);
            move(which, t);
          }}
          onPointerMove={(e) => drag.current !== null && move(drag.current, timeAt(e.clientX))}
          onPointerUp={() => (drag.current = null)}
        >
          <div className="absolute inset-x-1 inset-y-2 flex items-center gap-px" aria-hidden>
            {(peaks?.length ? peaks : Array.from({ length: BARS }, () => 0.35)).map((h, k) => {
              const t = ((k + 0.5) / BARS) * d;
              const inside = t >= v[0] && t <= v[1];
              return <span key={k} className={`flex-1 rounded-full ${inside ? "bg-accent" : "bg-line"}`} style={{ height: `${Math.max(8, h * 100)}%` }} />;
            })}
          </div>
          <div className="absolute inset-y-0 rounded-xl border-2 border-accent" style={{ left: `${pct(v[0])}%`, width: `${pct(v[1]) - pct(v[0])}%` }} aria-hidden />
          {[0, 1].map((w) => (
            <span
              key={w}
              role="slider"
              tabIndex={0}
              aria-label={w === 0 ? "시작" : "끝"}
              aria-valuemin={0}
              aria-valuemax={Math.round(d)}
              aria-valuenow={Math.round(v[w])}
              aria-valuetext={fmtTime(v[w])}
              onKeyDown={(e) => {
                const step = e.shiftKey ? 10 : 1;
                if (e.key === "ArrowLeft") move(w as 0 | 1, v[w] - step);
                if (e.key === "ArrowRight") move(w as 0 | 1, v[w] + step);
              }}
              className="absolute top-1/2 h-10 w-3 -translate-x-1/2 -translate-y-1/2 cursor-ew-resize rounded-full border-2 border-white bg-accent shadow"
              style={{ left: `${pct(v[w])}%` }}
            />
          ))}
          {at !== null && playing && <span className="absolute inset-y-1 w-0.5 bg-foreground" style={{ left: `${pct(at)}%` }} aria-hidden />}
        </div>
      </div>
      <div className="flex items-end justify-between gap-3 text-sm">
        <TimeBox label="시작" value={v[0]} onSet={(t) => move(0, t)} />
        <span className="pb-2 text-muted">
          선택 구간 길이 <b className="text-foreground">{fmtTime(v[1] - v[0])}</b>
        </span>
        <TimeBox label="끝" value={v[1]} onSet={(t) => move(1, t)} />
      </div>
      {d > max && <p className="text-xs text-accent-ink">한 번에 10분까지 채보해요. 이 파일은 {fmtTime(d)}라 10분 이하로 골라 주세요.</p>}
    </div>
  );
}

function TimeBox({ label, value, onSet }: { label: string; value: number; onSet: (t: number) => void }) {
  const [text, setText] = useState<string | null>(null);
  return (
    <label className="flex flex-col items-center gap-1">
      <span className="text-xs text-muted">{label}</span>
      <input
        value={text ?? fmtTime(value)}
        onChange={(e) => setText(e.target.value)}
        onBlur={() => {
          const t = text === null ? null : parseTime(text);
          if (t !== null) onSet(t);
          setText(null);
        }}
        onKeyDown={(e) => e.key === "Enter" && (e.currentTarget as HTMLInputElement).blur()}
        inputMode="numeric"
        aria-label={`${label} 시각`}
        className="w-20 rounded-lg bg-paper px-2 py-1.5 text-center font-medium outline-none focus:ring-2 focus:ring-accent"
      />
    </label>
  );
}
