"use client";

import { LEVELS, type Level } from "@/lib/site";

/** 난이도 네 단계 (engine/levels.py): 원곡 충실 → 중급 → 쉬운 버전 → 입문. 끌거나 이름을 눌러 고른다 */
export default function LevelSlider({ value, onChange, disabled }: { value: Level; onChange: (l: Level) => void; disabled?: boolean }) {
  const i = Math.max(0, LEVELS.findIndex((l) => l.value === value));
  return (
    <div className="w-full">
      <input
        type="range" min={0} max={LEVELS.length - 1} step={1} value={i} disabled={disabled}
        aria-label="난이도" aria-valuetext={LEVELS[i].label}
        onChange={(e) => onChange(LEVELS[Number(e.target.value)].value)}
        className="w-full accent-[var(--accent)]"
      />
      <div className="mt-0.5 grid grid-cols-4 text-center text-xs">
        {LEVELS.map((l, k) => (
          <button
            key={l.value} type="button" disabled={disabled} aria-pressed={k === i} onClick={() => onChange(l.value)}
            className={`rounded px-1 py-0.5 ${k === i ? "font-semibold text-accent-ink" : "text-muted hover:text-accent-ink"}`}
          >
            {l.label}
          </button>
        ))}
      </div>
      <p className="mt-1 text-xs text-muted">{LEVELS[i].hint}</p>
    </div>
  );
}
