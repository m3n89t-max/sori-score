"use client";

import type { CompareMode, Where } from "@/lib/compare-player";
import type { PartInfo } from "@/lib/studio";

const MODES: { value: CompareMode; label: string; hint: string }[] = [
  { value: "alt", label: "번갈아", hint: "고른 마디를 원음 한 번, 채보 한 번" },
  { value: "orig", label: "원음", hint: "올린 소리만" },
  { value: "score", label: "채보", hint: "악보의 음만 (원음과 같은 빠르기로)" },
  { value: "both", label: "같이", hint: "원음과 채보를 겹쳐서" },
];
const RATES = [0.5, 0.6, 0.7, 0.75, 0.8, 0.9, 1];

type Props = {
  play: "idle" | "loading" | "playing";
  now: { bar: number; source: Where["source"] } | null;
  ready: boolean;
  hasOriginal: boolean;
  label: string; // 멈춰 있을 때: 어디를 들려줄지
  modes?: CompareMode[]; // 보여 줄 것만 (없으면 모두)
  mode: CompareMode;
  rate: number;
  loop: boolean;
  balance: number;
  infos: PartInfo[]; // 켜고 끌 파트 (비우면 숨김)
  muted: Set<string>;
  onToggle: () => void;
  onMode: (m: CompareMode) => void;
  onRate: (r: number) => void;
  onLoop: (l: boolean) => void;
  onBalance: (v: number) => void;
  onMuted: (s: Set<string>) => void;
  children?: React.ReactNode;
};

/** 듣기 막대: 무엇을(번갈아·원음·채보·같이) 어떤 빠르기로 들을지, 어느 파트를 켤지 */
export default function Transport(p: Props) {
  const { play, now, label, mode, infos, muted, hasOriginal } = p;
  const active = play !== "idle";
  const modes = MODES.filter((m) => !p.modes || p.modes.includes(m.value));
  const SOURCE = { orig: "원음", score: "채보", both: "같이" } as const;
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={p.onToggle}
          disabled={!p.ready}
          aria-label={active ? "멈춤" : "듣기"}
          className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-accent text-white transition hover:bg-accent-ink disabled:opacity-50"
        >
          {play === "loading" ? "…" : active ? "■" : "▶"}
        </button>
        {modes.length > 1 && <div className="inline-flex overflow-hidden rounded-full border border-line" role="group" aria-label="무엇을 들을지">
          {modes.map((m) => {
            const off = !hasOriginal && m.value !== "score";
            const on = hasOriginal ? mode === m.value : m.value === "score";
            return (
              <button
                key={m.value}
                type="button"
                disabled={off}
                title={off ? "원음이 있어야 합니다" : m.hint}
                aria-pressed={on}
                onClick={() => p.onMode(m.value)}
                className={`whitespace-nowrap px-2.5 py-1.5 text-xs transition disabled:opacity-35 ${on ? "bg-accent text-white" : "bg-white enabled:hover:bg-paper"}`}
              >
                {m.label}
              </button>
            );
          })}
        </div>}
      </div>
      <span className="text-xs tabular-nums text-muted">
        {play === "loading" ? (
          "소리 준비 중…"
        ) : now ? (
          <>
            {now.bar}마디
            {modes.length > 1 && (
              <>
                {" · "}
                <b className={now.source === "orig" ? "text-foreground" : "text-accent-ink"}>{SOURCE[now.source]}</b>
              </>
            )}
          </>
        ) : (
          label
        )}
      </span>
      <label className="flex items-center gap-1 text-xs">
        <input type="checkbox" checked={p.loop} onChange={(e) => p.onLoop(e.target.checked)} className="accent-(--accent)" />
        반복
      </label>
      <select
        aria-label="빠르기"
        value={p.rate}
        onChange={(e) => p.onRate(Number(e.target.value))}
        className="rounded border border-line bg-white px-1 py-1 text-xs"
      >
        {RATES.map((r) => (
          <option key={r} value={r}>
            빠르기 {r * 100}%
          </option>
        ))}
      </select>
      {hasOriginal && mode === "both" && (
        <label className="flex items-center gap-1 text-xs text-muted">
          원음
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={p.balance}
            aria-label="원음과 채보 소리 크기"
            onChange={(e) => p.onBalance(Number(e.target.value))}
            className="w-20 accent-(--accent)"
          />
          채보
        </label>
      )}
      {infos.length > 1 && (
        <div className="flex flex-wrap items-center gap-1" role="group" aria-label="들을 파트">
          {infos.map((i) => {
            const on = !muted.has(i.role);
            return (
              <button
                key={i.role}
                type="button"
                aria-pressed={on}
                title={on ? "이 파트 끄기" : "이 파트 켜기"}
                onClick={() => {
                  const next = new Set(muted);
                  if (on) next.add(i.role);
                  else next.delete(i.role);
                  p.onMuted(next);
                }}
                className={`flex items-center gap-1 rounded-full border border-line px-2 py-0.5 text-xs ${on ? "bg-white" : "bg-paper text-muted line-through opacity-60"}`}
              >
                <span className="h-2 w-2 rounded-sm" style={{ background: i.color }} />
                {i.label}
              </button>
            );
          })}
          <button type="button" onClick={() => p.onMuted(new Set())} disabled={muted.size === 0} className="rounded-full border border-line px-2 py-0.5 text-xs disabled:opacity-40">
            모두 듣기
          </button>
          {infos.map((i) => (
            <button
              key={`solo-${i.role}`}
              type="button"
              aria-pressed={infos.every((other) => other.role === i.role ? !muted.has(other.role) : muted.has(other.role))}
              onClick={() => p.onMuted(new Set(infos.filter((other) => other.role !== i.role).map((other) => other.role)))}
              className="rounded-full border border-line bg-white px-2 py-0.5 text-xs hover:bg-paper aria-pressed:border-accent aria-pressed:text-accent-ink"
            >
              {i.label}만
            </button>
          ))}
        </div>
      )}
      {p.children}
    </div>
  );
}
