"use client";

import { MARKS, TECHS, type Mark } from "@/lib/api";
import { useState } from "react";
import type { ScoreEdit } from "@/lib/api";
import {
  describeEdit, eventsInBar, isDrums, isPlucked, koName, LENGTHS, lengthLabel, noteName, partKey, type NoteRef, type PartInfo, type Selection,
} from "@/lib/studio";
import type { PartsJson } from "@/lib/score-text";

type Props = {
  data: PartsJson;
  infos: PartInfo[];
  starts: number[];
  selection: Selection | null;
  picked: NoteRef | null;
  busy: boolean;
  asWritten: boolean; // 올린 악보 그대로: 음 더하기·길이·단순하게는 안 됨
  onSelect: (s: Selection | null) => void;
  onPick: (n: NoteRef | null) => void;
  onEdit: (e: ScoreEdit, next?: NoteRef | null) => void;
  onMovePitch: (n: NoteRef, semitones: number) => void;
};

const DRUM: Record<number, string> = { 35: "킥", 36: "킥", 38: "스네어", 40: "스네어", 42: "하이햇", 46: "하이햇", 49: "크래시", 51: "라이드" };
const CHORD_RE = /^[A-G][#b]?[A-Za-z0-9#b+\-()]*(\/[A-G][#b]?)?$/;

/** 고른 마디의 음을 보고 고친다. 고친 것은 바로 들을 수 있고, "악보에 적용"을 눌러야 악보가 다시 그려진다. */
export default function BarEditor(p: Props) {
  const { data, infos, starts, selection, picked, busy, asWritten, onSelect, onPick, onEdit } = p;
  const [adding, setAdding] = useState<string | null>(null);
  const last = starts.length - 1;

  if (!selection) {
    return (
      <div className="space-y-2">
        <p className="text-sm text-muted">
          위 그림에서 <b className="text-foreground">마디를 누르면</b> 그 마디의 음과 코드가 글로 나옵니다.
        </p>
        <Btn onClick={() => onSelect({ bar: 1, barEnd: 1 })}>1마디부터 보기</Btn>
      </div>
    );
  }
  const { bar, barEnd } = selection;
  const many = barEnd > bar;
  const lo = starts[bar - 1];
  const hi = starts[bar];
  const beatOf = (t: number) => Math.round(((t - lo) / data.tpb + 1) * 100) / 100;
  const roles = infos.map((i) => i.role);

  // 이 마디에서 울리는 코드: 앞 마디에서 이어진 것은 1박으로
  const chords = data.chords
    .filter(([t, l]) => t < hi && t + l > lo)
    .map(([t, , name]) => ({ beat: Math.max(1, Math.floor(beatOf(Math.max(t, lo)))), name }))
    .filter((c, i, a) => a.findIndex((x) => x.beat === c.beat) === i);
  if (!chords.some((c) => c.beat === 1)) chords.unshift({ beat: 1, name: "" });

  function setChord(beat: number, old: string, text: string) {
    const name = text.trim();
    if (!name || name === old || !CHORD_RE.test(name)) return;
    onEdit({ op: "set_chord", bar, beat, chord: name });
  }

  const note = picked && picked.bar >= bar && picked.bar <= barEnd ? picked : null;

  return (
    <div className="space-y-2.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <BarNav selection={selection} last={last} onSelect={onSelect} />
        <div className="flex flex-wrap items-center gap-1.5 text-xs text-muted">
          <span>{many ? `${bar}마디 코드` : "코드"}</span>
          {chords.map((c) => (
            <label key={`${bar}:${c.beat}:${c.name}`} className="flex items-center gap-1">
              {chords.length > 1 && <span>{c.beat}박</span>}
              <input
                defaultValue={c.name}
                disabled={busy}
                placeholder="없음"
                aria-label={`${bar}마디 ${c.beat}박 코드`}
                onBlur={(e) => setChord(c.beat, c.name, e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                className="w-20 rounded border border-line bg-white px-1.5 py-1 text-sm text-foreground outline-none focus:border-accent"
              />
            </label>
          ))}
        </div>
      </div>

      {/* 고른 음 */}
      <NoteBox {...p} note={note} />

      {/* 파트별 음 */}
      <div className="space-y-1.5">
        {infos.map((i) => {
          const drum = isDrums(i.role);
          const list = eventsInBar(data.parts[i.role] ?? [], starts, bar);
          const key = partKey(i.role, roles);
          const range = { part: key, bar, bar_end: barEnd };
          return (
            <div key={i.role} className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-line pt-1.5">
              <span className="flex min-w-0 flex-1 items-center gap-1.5 truncate text-xs sm:w-24 sm:flex-none" title={i.label}>
                <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: i.color }} />
                <span className="truncate">{i.label}</span>
              </span>
              <div className="order-last flex w-full min-w-0 flex-wrap items-center gap-1 sm:order-none sm:w-auto sm:flex-1">
                {list.length === 0 && <span className="text-xs text-muted">쉼</span>}
                {list.map(({ e }, k) => (
                  <span key={`${e[0]}:${k}`} className="inline-flex items-center overflow-hidden rounded border border-line bg-white text-xs">
                    <span className="bg-paper px-1 py-1 text-[10px] tabular-nums text-muted" title={`${beatOf(e[0])}박`}>
                      {beatOf(e[0])}
                    </span>
                    {[...new Set(e[2])].map((q) =>
                      drum ? (
                        <span key={q} className="px-1">{DRUM[q] ?? "타악"}</span>
                      ) : (
                        <button
                          key={q}
                          type="button"
                          onClick={() => onPick({ role: i.role, bar, index: k + 1, note: q })}
                          aria-pressed={note?.role === i.role && note.bar === bar && note.index === k + 1 && note.note === q}
                          title={`${noteName(q)} · ${lengthLabel(e[1] / data.tpb)}`}
                          className={`px-1.5 py-1 transition ${
                            note?.role === i.role && note.bar === bar && note.index === k + 1 && note.note === q ? "bg-accent text-white" : "hover:bg-accent/10"
                          }`}
                        >
                          {koName(q)}
                        </button>
                      ),
                    )}
                  </span>
                ))}
                {!drum && !asWritten && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => setAdding(adding === i.role ? null : i.role)}
                    aria-expanded={adding === i.role}
                    className="rounded border border-dashed border-line px-1.5 py-1 text-xs text-muted hover:border-accent hover:text-accent-ink"
                  >
                    ＋ 음
                  </button>
                )}
              </div>
              <div className="flex shrink-0 gap-1">
                {!drum && (
                  <>
                    <Btn disabled={busy} onClick={() => onEdit({ op: "transpose", ...range, semitones: 12 }, null)} label={`${i.label} 한 옥타브 위로`}>
                      8↑
                    </Btn>
                    <Btn disabled={busy} onClick={() => onEdit({ op: "transpose", ...range, semitones: -12 }, null)} label={`${i.label} 한 옥타브 아래로`}>
                      8↓
                    </Btn>
                  </>
                )}
                {!asWritten && (
                  <Btn disabled={busy} onClick={() => onEdit({ op: "simplify", ...range }, null)} label={`${i.label} 단순하게`}>
                    쉽게
                  </Btn>
                )}
                <Btn disabled={busy} onClick={() => onEdit({ op: "clear", ...range }, null)} label={`${i.label} 비우기`}>
                  비우기
                </Btn>
              </div>
              {adding === i.role && (
                <AddNote
                  beats={(hi - lo) / data.tpb}
                  near={list[0] ? Math.max(...list[0].e[2]) : 67}
                  onAdd={(beat, pitch, length) => {
                    onEdit({ op: "add_note", part: key, bar, beat, pitch, length }, null);
                    setAdding(null);
                  }}
                />
              )}
            </div>
          );
        })}
      </div>
      {many && <p className="text-xs text-muted">음은 {bar}마디 것이 보입니다. 8↑·쉽게·비우기는 {bar}~{barEnd}마디 전체에 적용됩니다.</p>}
    </div>
  );
}

/** 고른 마디 옮기기·넓히기 */
export function BarNav({ selection: { bar, barEnd }, last, onSelect }: { selection: Selection; last: number; onSelect: (s: Selection | null) => void }) {
  const many = barEnd > bar;
  const go = (b: number) => onSelect({ bar: Math.min(last, Math.max(1, b)), barEnd: Math.min(last, Math.max(1, b)) });
  return (
    <div className="flex items-center gap-1">
      <Btn onClick={() => go(bar - 1)} disabled={bar <= 1} label="앞 마디">
        ◀
      </Btn>
      <span className="min-w-20 text-center text-sm font-semibold tabular-nums">{many ? `${bar}~${barEnd}마디` : `${bar}마디`}</span>
      <Btn onClick={() => go(barEnd + 1)} disabled={barEnd >= last} label="다음 마디">
        ▶
      </Btn>
      <Btn onClick={() => onSelect({ bar, barEnd: Math.min(last, barEnd + 1) })} disabled={barEnd >= last}>
        ＋ 마디
      </Btn>
      {many && <Btn onClick={() => onSelect({ bar, barEnd: barEnd - 1 })}>− 마디</Btn>}
      <Btn onClick={() => onSelect(null)} label="고르기 취소">
        ✕
      </Btn>
    </div>
  );
}

/** 고른 음 하나 고치기 */
export function NoteBox({
  note, data, infos, starts, busy, asWritten, onEdit, onMovePitch,
}: Pick<Props, "data" | "infos" | "starts" | "busy" | "asWritten" | "onEdit" | "onMovePitch"> & { note: NoteRef | null }) {
  const noteEv = note ? eventsInBar(data.parts[note.role] ?? [], starts, note.bar)[note.index - 1]?.e : null;
  if (!note || !noteEv) return null;
  const part = partKey(note.role, infos.map((i) => i.role));
  const plucked = isPlucked(infos.find((i) => i.role === note.role));
  return (
    <div className="flex flex-wrap items-center gap-1.5 rounded-lg border border-accent/40 bg-accent/5 px-2 py-1.5">
      <span className="mr-1 text-sm font-semibold">
        {koName(note.note)} <span className="font-normal text-muted">({noteName(note.note)} · {lengthLabel(noteEv[1] / data.tpb)})</span>
      </span>
      <Btn disabled={busy} onClick={() => onMovePitch(note, 1)}>반음 ↑</Btn>
      <Btn disabled={busy} onClick={() => onMovePitch(note, -1)}>반음 ↓</Btn>
      <Btn disabled={busy} onClick={() => onMovePitch(note, 12)}>옥타브 ↑</Btn>
      <Btn disabled={busy} onClick={() => onMovePitch(note, -12)}>옥타브 ↓</Btn>
      {!asWritten && (
        <select
          disabled={busy}
          aria-label="음 길이"
          value={LENGTHS.find((l) => Math.abs(l.value - noteEv[1] / data.tpb) < 0.01)?.value ?? ""}
          onChange={(e) => onEdit({ op: "set_length", part, bar: note.bar, index: note.index, length: Number(e.target.value) }, note)}
          className="rounded border border-line bg-white px-1.5 py-1 text-xs"
        >
          <option value="" disabled>
            {lengthLabel(noteEv[1] / data.tpb)}
          </option>
          {LENGTHS.map((l) => (
            <option key={l.value} value={l.value}>
              {l.label}
            </option>
          ))}
        </select>
      )}
      <Btn disabled={busy} danger onClick={() => onEdit({ op: "delete_note", part, bar: note.bar, index: note.index, note: note.note }, null)}>
        지우기
      </Btn>
      {!asWritten && !isDrums(note.role) && (
        <span className="flex flex-wrap items-center gap-1" role="group" aria-label="표시">
          <span className="ml-1 text-xs text-muted">표시</span>
          {MARKS.map((m) => (
            <Btn key={m.value} disabled={busy} label={`${m.name} (다시 누르면 지움)`} onClick={() => onEdit({ op: "set_mark", part, bar: note.bar, index: note.index, note: note.note, mark: m.value }, note)}>
              {m.label}
            </Btn>
          ))}
          {plucked && <span className="ml-1 text-xs text-muted">주법</span>}
          {plucked && TECHS.map((m) => (
            <Btn key={m.value} disabled={busy} label={`${m.name} (다시 누르면 지움)`} onClick={() => onEdit({ op: "set_mark", part, bar: note.bar, index: note.index, note: note.note, mark: m.value }, note)}>
              {m.label}
            </Btn>
          ))}
          <span className="ml-1 text-xs text-muted">손가락</span>
          {[1, 2, 3, 4, 5].map((f) => (
            <Btn key={f} disabled={busy} label={`손가락 번호 ${f}`} onClick={() => onEdit({ op: "set_mark", part, bar: note.bar, index: note.index, note: note.note, mark: `finger${f}` as Mark }, note)}>
              {f}
            </Btn>
          ))}
          <Btn disabled={busy} label="이 음의 표시 모두 지우기" onClick={() => onEdit({ op: "set_mark", part, bar: note.bar, index: note.index, note: note.note, mark: "clear" }, note)}>
            표시 지움
          </Btn>
        </span>
      )}
      <span className="hidden text-xs text-muted xl:inline">키보드: ↑↓ 반음 · Shift+↑↓ 옥타브 · ←→ 옆 음 · Del 지우기</span>
    </div>
  );
}

export function Pending({ pending, busy, onApply, onDiscard }: { pending: ScoreEdit[]; busy: boolean; onApply: () => void; onDiscard: () => void }) {
  if (!pending.length) return null;
  return (
    <div className="flex shrink-0 flex-wrap items-center gap-2 border-t-2 border-accent bg-white px-3 py-2">
      <span className="min-w-0 flex-1 text-xs text-muted">
        <b className="text-foreground">고친 곳 {pending.length}개</b> — {pending.slice(-3).map(describeEdit).join(", ")}
        {pending.length > 3 ? " 등" : ""}. 지금 채보음에는 이미 들립니다.
      </span>
      <Btn onClick={onDiscard} disabled={busy}>
        취소
      </Btn>
      <button
        type="button"
        onClick={onApply}
        disabled={busy}
        className="rounded-lg bg-accent px-3 py-1.5 text-sm font-medium text-white transition hover:bg-accent-ink disabled:opacity-60"
      >
        {busy ? "적용 중…" : "악보에 적용"}
      </button>
    </div>
  );
}

function AddNote({ beats, near, onAdd }: { beats: number; near: number; onAdd: (beat: number, pitch: string, length: number) => void }) {
  const [beat, setBeat] = useState(1);
  const [pc, setPc] = useState(((near % 12) + 12) % 12);
  const [oct, setOct] = useState(Math.floor(near / 12) - 1);
  const [len, setLen] = useState(1);
  const cls = "rounded border border-line bg-white px-1.5 py-1 text-xs";
  return (
    <div className="order-last flex w-full flex-wrap items-center gap-1.5 rounded bg-paper px-2 py-1.5">
      <select aria-label="박" className={cls} value={beat} onChange={(e) => setBeat(Number(e.target.value))}>
        {Array.from({ length: Math.round(beats * 4) }, (_, i) => 1 + i / 4).map((b) => (
          <option key={b} value={b}>
            {b}박
          </option>
        ))}
      </select>
      <select aria-label="음" className={cls} value={pc} onChange={(e) => setPc(Number(e.target.value))}>
        {Array.from({ length: 12 }, (_, i) => (
          <option key={i} value={i}>
            {koName(i + 60).replace(/-?\d+$/, "")}
          </option>
        ))}
      </select>
      <select aria-label="옥타브" className={cls} value={oct} onChange={(e) => setOct(Number(e.target.value))}>
        {[1, 2, 3, 4, 5, 6, 7].map((o) => (
          <option key={o} value={o}>
            {o}옥타브
          </option>
        ))}
      </select>
      <select aria-label="길이" className={cls} value={len} onChange={(e) => setLen(Number(e.target.value))}>
        {LENGTHS.map((l) => (
          <option key={l.value} value={l.value}>
            {l.label}
          </option>
        ))}
      </select>
      <Btn onClick={() => onAdd(beat, noteName((oct + 1) * 12 + pc), len)}>더하기</Btn>
    </div>
  );
}

export function Btn({
  children, onClick, disabled, label, danger,
}: {
  children: React.ReactNode;
  onClick: () => void;
  disabled?: boolean;
  label?: string;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      disabled={disabled}
      aria-label={label}
      title={label}
      className={`whitespace-nowrap rounded border border-line bg-white px-2 py-1 text-xs transition enabled:hover:border-accent enabled:hover:text-accent-ink disabled:opacity-40 ${
        danger ? "text-red-600" : ""
      }`}
    >
      {children}
    </button>
  );
}
