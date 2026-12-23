"use client";

import { MARKS, TECHS } from "@/lib/api";
import { useState } from "react";
import type { ScoreEdit } from "@/lib/api";
import { copyBars, GRIDS, pasteBars, pattern, patternsFor, transform, TRANSFORMS, type Clip } from "@/lib/edit-tools";
import type { PartsJson } from "@/lib/score-text";
import { isDrums, isPlucked, LENGTHS, partKey, type NoteRef, type PartInfo, type Selection } from "@/lib/studio";
import BarEditor, { BarNav, Btn, NoteBox } from "./BarEditor";

export type PenTool = "select" | "draw" | "erase";
const TOOLS: { value: PenTool; label: string; hint: string }[] = [
  { value: "select", label: "✋ 고르기", hint: "음을 끌면 높이와 자리가, 오른쪽 끝을 끌면 길이가 바뀝니다" },
  { value: "draw", label: "✏️ 찍기", hint: "빈 곳을 누르면 음이 생깁니다. 누른 채 오른쪽으로 끌면 길어집니다" },
  { value: "erase", label: "🧽 지우개", hint: "음을 누르면 지워집니다" },
];

/** 편집 도구 묶음. 한 번에 한 묶음만 보인다 */
export type EditTab = "note" | "bars" | "shape" | "pattern" | "list";
const TABS: { value: EditTab; label: string }[] = [
  { value: "note", label: "음" },
  { value: "bars", label: "마디" },
  { value: "shape", label: "화음·박자" },
  { value: "pattern", label: "반주 모양" },
  { value: "list", label: "음 목록" },
];

type Props = {
  tab: EditTab;
  onTab: (t: EditTab) => void;
  picked: NoteRef | null;
  data: PartsJson;
  infos: PartInfo[];
  starts: number[];
  selection: Selection | null;
  active: PartInfo; // 편집할 파트
  tool: PenTool;
  grid: number; // 박
  length: number; // 박
  clip: Clip | null;
  busy: boolean;
  asWritten: boolean;
  canUndo: boolean;
  canRedo: boolean;
  onActive: (role: string) => void;
  onTool: (t: PenTool) => void;
  onGrid: (v: number) => void;
  onLength: (v: number) => void;
  onClip: (c: Clip) => void;
  onEdits: (e: ScoreEdit[], select?: Selection) => void;
  onEdit: (e: ScoreEdit, next?: NoteRef | null) => void;
  onMovePitch: (n: NoteRef, semitones: number) => void;
  onSelect: (s: Selection | null) => void;
  onPick: (n: NoteRef | null) => void;
  onUndo: () => void;
  onRedo: () => void;
};

/** 직접 편집 도구: 위 그림에서 음을 끌고·찍고·지우고, 고른 마디를 복사하거나 화음·박자·반주 모양을 바꾼다 */
export default function EditPanel(p: Props) {
  const { data, infos, starts, selection, picked, active, tool, grid, clip, busy, asWritten, onEdits } = p;
  const [every, setEvery] = useState(false);
  const drum = isDrums(active.role);
  const roles = infos.map((i) => i.role);
  const targets = every ? infos : [active];
  const last = starts.length - 1;
  const bars = selection ? (selection.barEnd > selection.bar ? `${selection.bar}~${selection.barEnd}마디` : `${selection.bar}마디`) : "";
  const range = selection ? { bar: selection.bar, bar_end: selection.barEnd } : {};
  const key = (i: PartInfo) => partKey(i.role, roles);
  const clear = (): ScoreEdit[] => targets.map((i) => ({ op: "clear", part: key(i), ...range }));
  const shift = (n: number) => onEdits(targets.filter((i) => !isDrums(i.role)).map((i) => ({ op: "transpose", part: key(i), ...range, semitones: n })));
  const copy = () => copyBars(data, starts, targets.map((i) => i.role), selection!);
  const paste = (c: Clip, bar: number) => {
    const r = pasteBars(data, starts, c, bar, active.role);
    onEdits(r.edits, r.selection);
  };
  const cls = "rounded border border-line bg-white px-1.5 py-1 text-xs";
  // 올린 악보 그대로인 곡은 음 높이 바꾸기와 지우기만 된다
  const tabs = TABS.filter((t) => !asWritten || t.value === "note" || t.value === "list");
  const tab = tabs.some((t) => t.value === p.tab) ? p.tab : "note";
  const label = (t: EditTab) => (t !== "pattern" ? TABS.find((x) => x.value === t)!.label : drum ? "리듬 모양" : active.role.startsWith("bass") ? "베이스 모양" : "반주 모양");
  const gridPick = (
    <label className="flex items-center gap-1 text-xs text-muted">
      격자
      <select value={grid} onChange={(e) => p.onGrid(Number(e.target.value))} className={`${cls} text-foreground`}>
        {GRIDS.map((g) => (
          <option key={g.value} value={g.value}>
            {g.label}
          </option>
        ))}
      </select>
    </label>
  );

  return (
    <div>
      {/* 늘 쓰는 것: 어느 파트를 무엇으로 */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 px-3 py-2">
        <select aria-label="편집할 파트" value={active.role} onChange={(e) => p.onActive(e.target.value)} className={cls}>
          {infos.map((i) => (
            <option key={i.role} value={i.role}>
              {i.label}
            </option>
          ))}
        </select>
        <div className="inline-flex overflow-hidden rounded-lg border border-line" role="group" aria-label="편집 도구">
          {TOOLS.map((t) => (
            <button
              key={t.value}
              type="button"
              title={t.hint}
              aria-pressed={tool === t.value}
              disabled={t.value === "draw" && (asWritten || drum)}
              onClick={() => p.onTool(t.value)}
              className={`whitespace-nowrap px-2.5 py-1.5 text-xs transition disabled:opacity-35 ${tool === t.value ? "bg-accent text-white" : "bg-white enabled:hover:bg-paper"}`}
            >
              {t.label}
            </button>
          ))}
        </div>
        <span className="flex gap-1">
          <Btn onClick={p.onUndo} disabled={busy || !p.canUndo} label="방금 편집 취소 (Ctrl+Z)">↶</Btn>
          <Btn onClick={p.onRedo} disabled={busy || !p.canRedo} label="다시 하기 (Ctrl+Y)">↷</Btn>
        </span>
      </div>

      <nav aria-label="편집 도구 묶음" className="flex gap-1 overflow-x-auto border-y border-line bg-paper/60 px-2 py-1.5">
        {tabs.map((t) => (
          <button
            key={t.value}
            type="button"
            aria-current={tab === t.value}
            onClick={() => p.onTab(t.value)}
            className={`whitespace-nowrap rounded-full px-3 py-1 text-xs transition ${tab === t.value ? "bg-foreground text-white" : "text-muted hover:bg-white hover:text-foreground"}`}
          >
            {label(t.value)}
          </button>
        ))}
      </nav>

      <div className="space-y-2.5 px-3 py-3">
        {tab === "list" ? (
          <BarEditor {...p} />
        ) : tab === "note" ? (
          <>
            <p className="text-xs text-muted">
              {TOOLS.find((t) => t.value === tool)!.hint}.{drum ? " 드럼은 “리듬 모양”이나 “마디”의 복사로 바꿉니다." : ""}
            </p>
            {!asWritten && !drum && (
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5">
                {gridPick}
                <label className="flex items-center gap-1 text-xs text-muted">
                  찍을 길이
                  <select value={p.length} onChange={(e) => p.onLength(Number(e.target.value))} className={`${cls} text-foreground`}>
                    {LENGTHS.map((l) => (
                      <option key={l.value} value={l.value}>
                        {l.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            )}
            <NoteBox {...p} note={picked} />
            {asWritten && (
              <p className="text-xs text-muted">
                올린 악보를 그대로 옮긴 곡은 음 높이 바꾸기와 지우기만 됩니다. &ldquo;편곡&rdquo;에서 다른 편성으로 만들면 모든 도구를 쓸 수 있습니다.
              </p>
            )}
          </>
        ) : !selection ? (
          <p className="text-xs text-muted">위 그림에서 마디를 누르거나 여러 마디를 끌어 고르세요. 고른 마디에 쓸 도구가 여기 나옵니다.</p>
        ) : tab === "bars" ? (
          <>
            <BarNav selection={selection} last={last} onSelect={p.onSelect} />
            <Row label={bars}>
              <Btn disabled={busy} onClick={() => p.onClip(copy())} label="복사 (Ctrl+C)">복사</Btn>
              <Btn disabled={busy} onClick={() => { p.onClip(copy()); onEdits(clear()); }} label="잘라내기 (Ctrl+X)">잘라내기</Btn>
              <Btn disabled={busy || !clip} onClick={() => paste(clip!, selection.bar)} label="고른 마디부터 붙여넣기 (Ctrl+V)">
                붙여넣기{clip ? ` (${clip.bars}마디)` : ""}
              </Btn>
              <Btn disabled={busy || selection.barEnd >= last} onClick={() => paste(copy(), selection.barEnd + 1)} label="바로 뒤 마디에 똑같이 (Ctrl+D)">뒤에 되풀이</Btn>
              <Btn disabled={busy} danger onClick={() => onEdits(clear())}>비우기</Btn>
            </Row>
            {(!drum || every) && (
              <Row label="높이">
                <Btn disabled={busy} onClick={() => shift(1)}>반음 ↑</Btn>
                <Btn disabled={busy} onClick={() => shift(-1)}>반음 ↓</Btn>
                <Btn disabled={busy} onClick={() => shift(12)}>옥타브 ↑</Btn>
                <Btn disabled={busy} onClick={() => shift(-12)}>옥타브 ↓</Btn>
              </Row>
            )}
            {infos.length > 1 && (
              <label className="flex w-fit items-center gap-1 text-xs">
                <input type="checkbox" checked={every} onChange={(e) => setEvery(e.target.checked)} className="accent-(--accent)" />
                모든 파트 함께
              </label>
            )}
          </>
        ) : tab === "shape" ? (
          drum ? (
            <p className="text-xs text-muted">드럼에는 화음·박자 도구가 없습니다. &ldquo;리듬 모양&rdquo;을 쓰거나 다른 파트를 고르세요.</p>
          ) : (
            <>
              <Row label="화음">
                {TRANSFORMS.filter((t) => t.group === "harmony").map((t) => (
                  <Btn
                    key={t.value}
                    disabled={busy || (t.chords && active.single)}
                    label={t.chords && active.single ? "한 번에 한 음만 내는 파트입니다" : t.hint}
                    onClick={() => onEdits([transform(data, starts, active.role, selection, t.value, grid * data.tpb)])}
                  >
                    {t.label}
                  </Btn>
                ))}
              </Row>
              <Row label="박자">
                {gridPick}
                {TRANSFORMS.filter((t) => t.group === "rhythm").map((t) => (
                  <Btn key={t.value} disabled={busy} label={t.hint} onClick={() => onEdits([transform(data, starts, active.role, selection, t.value, grid * data.tpb)])}>
                    {t.label}
                  </Btn>
                ))}
                <Btn disabled={busy} label="4분음표 중심으로 단순하게" onClick={() => onEdits([{ op: "simplify", part: key(active), ...range }])}>
                  단순하게
                </Btn>
              </Row>
              {!asWritten && (
                <Row label="표시">
                  {[...MARKS, ...(isPlucked(active) ? TECHS.filter((t) => t.range) : [])].map((m) => (
                    <Btn key={m.value} disabled={busy} label={`${bars}의 모든 음에 ${m.name} (다시 누르면 지움)`} onClick={() => onEdits([{ op: "set_mark", part: key(active), ...range, index: 0, mark: m.value }])}>
                      {m.label} {m.name}
                    </Btn>
                  ))}
                  <Btn disabled={busy} label={`${bars}의 표시를 모두 지움`} onClick={() => onEdits([{ op: "set_mark", part: key(active), ...range, index: 0, mark: "clear" }])}>
                    표시 지움
                  </Btn>
                </Row>
              )}
              <p className="text-xs text-muted">{bars}의 {active.label}에 적용됩니다. 손가락 번호는 &ldquo;음&rdquo;에서 음 하나를 골라 붙입니다.</p>
            </>
          )
        ) : (
          <>
            <Row label={bars}>
              {patternsFor(active).map((x) => (
                <Btn key={x.value} disabled={busy} label={x.hint} onClick={() => onEdits([pattern(data, starts, active, selection, x.value)])}>
                  {x.label}
                </Btn>
              ))}
            </Row>
            <p className="text-xs text-muted">
              {active.label}의 {bars}를 {drum ? "이 리듬으로" : "코드대로 이 모양으로"} 새로 씁니다.
            </p>
          </>
        )}
      </div>
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label={label}>
      <span className="w-16 shrink-0 text-xs font-medium tabular-nums">{label}</span>
      {children}
    </div>
  );
}
