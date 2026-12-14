"use client";

import { useRef, useState } from "react";
import { ARRANGEMENTS, INSTRUMENTS, LEVELS, UPLOAD_LIMITS, type Arrangement, type Instrument, type Level } from "@/lib/site";
import { readMediaDuration, type UploadOptions } from "@/lib/api";

type Props = {
  disabled?: boolean;
  /** 결과를 보는 중에는 접힌 한 줄 버튼으로 두고, 누르면 펼친다 */
  collapsible?: boolean;
  onSubmit: (file: File, opts: UploadOptions) => Promise<void>;
};

function fmtBytes(n: number) {
  return n >= 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)}MB` : `${Math.round(n / 1024)}KB`;
}
function fmtSec(s: number) {
  return `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초`;
}

/** 대화창 입력부: 파일 끌어놓기 + 편성·악기·난이도 선택 + 요청 문장 + 변환 시작 */
export default function Composer({ disabled, collapsible, onSubmit }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [expanded, setExpanded] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [duration, setDuration] = useState<number | null>(null);
  const [arrangement, setArrangement] = useState<Arrangement>("score");
  const [instrument, setInstrument] = useState<Instrument>("guitar");
  const [level, setLevel] = useState<Level>("easy");
  const [request, setRequest] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState(false);

  async function pick(f: File | undefined) {
    setError(null);
    setDuration(null);
    if (!f) return;
    const ext = `.${f.name.split(".").pop()?.toLowerCase() ?? ""}`;
    if (!(UPLOAD_LIMITS.accept as readonly string[]).includes(ext)) {
      setFile(null);
      setError(`지원하지 않는 형식입니다. ${UPLOAD_LIMITS.accept.join(", ")} 파일을 올려 주세요.`);
      return;
    }
    if (f.size > UPLOAD_LIMITS.maxBytes) {
      setFile(null);
      setError(`파일이 ${fmtBytes(f.size)} 입니다. 50MB 이하만 올릴 수 있습니다.`);
      return;
    }
    setFile(f);
    const d = await readMediaDuration(f);
    setDuration(d);
    if (d !== null && d > UPLOAD_LIMITS.maxSeconds) {
      setError(`길이가 ${fmtSec(d)} 입니다. 10분 이하 음원만 올릴 수 있습니다.`);
      setFile(null);
    }
  }

  async function submit() {
    if (!file || busy || disabled) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit(file, {
        arrangement,
        instrument,
        level,
        title: file.name.replace(/\.[^.]+$/, ""),
        request: request.trim() || undefined,
      });
      setFile(null);
      setDuration(null);
      setRequest("");
      setExpanded(false);
      if (inputRef.current) inputRef.current.value = "";
    } catch (e) {
      setError(e instanceof Error ? e.message : "변환을 시작하지 못했습니다");
    } finally {
      setBusy(false);
    }
  }

  const isEnsemble = arrangement !== "score";

  if (collapsible && !expanded) {
    return (
      <button
        type="button"
        onClick={() => setExpanded(true)}
        className="w-full rounded-2xl border border-line bg-white px-4 py-3 text-sm text-muted shadow-sm transition hover:border-accent hover:text-accent-ink"
      >
        ＋ 다른 곡 변환하기
      </button>
    );
  }

  return (
    <div className="rounded-2xl border border-line bg-white shadow-sm">
      {collapsible && (
        <div className="flex justify-end px-3 pt-2">
          <button type="button" onClick={() => setExpanded(false)} className="text-xs text-muted hover:text-foreground">
            접기 ✕
          </button>
        </div>
      )}
      {/* 파일 끌어놓기 */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          void pick(e.dataTransfer.files[0]);
        }}
        onClick={() => inputRef.current?.click()}
        className={`m-3 cursor-pointer rounded-xl border-2 border-dashed px-4 py-6 text-center transition ${
          dragging ? "border-accent bg-paper" : "border-line hover:border-accent/60 hover:bg-paper/60"
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          accept={UPLOAD_LIMITS.accept.join(",")}
          className="hidden"
          onChange={(e) => void pick(e.target.files?.[0])}
        />
        {file ? (
          <div className="text-sm">
            <div className="font-medium">{file.name}</div>
            <div className="mt-1 text-xs text-muted">
              {fmtBytes(file.size)}
              {duration !== null && ` · ${fmtSec(duration)}`}
              <span className="ml-2 text-accent-ink">다른 파일 선택</span>
            </div>
          </div>
        ) : (
          <div className="text-sm text-muted">
            <div className="text-base text-foreground">음원·동영상 파일을 끌어놓거나 눌러서 선택</div>
            <div className="mt-1 text-xs">mp3 · wav · m4a · mp4 · mov — 10분 · 50MB 이하 (동영상은 소리만 씁니다)</div>
          </div>
        )}
      </div>

      {/* 편성 */}
      <div className="px-4 pb-3">
        <div className="mb-1.5 text-xs font-medium text-muted">편성</div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {ARRANGEMENTS.map((a) => (
            <button
              key={a.value}
              type="button"
              onClick={() => setArrangement(a.value)}
              title={a.hint}
              className={`rounded-lg border px-3 py-2 text-sm transition ${
                arrangement === a.value
                  ? "border-accent bg-accent text-white"
                  : "border-line hover:border-accent/60 hover:bg-paper"
              }`}
            >
              {a.label}
            </button>
          ))}
        </div>
      </div>

      {/* 악기(편곡일 때만) + 난이도 */}
      <div className="flex flex-col gap-3 px-4 pb-3 sm:flex-row">
        {isEnsemble && (
          <div className="flex-1">
            <div className="mb-1.5 text-xs font-medium text-muted">악기</div>
            <div className="flex gap-2">
              {INSTRUMENTS.map((i) => (
                <button
                  key={i.value}
                  type="button"
                  onClick={() => setInstrument(i.value)}
                  className={`flex-1 rounded-lg border px-3 py-2 text-sm transition ${
                    instrument === i.value ? "border-accent bg-accent text-white" : "border-line hover:bg-paper"
                  }`}
                >
                  {i.label}
                </button>
              ))}
            </div>
          </div>
        )}
        <div className="flex-1">
          <div className="mb-1.5 text-xs font-medium text-muted">난이도</div>
          <div className="flex gap-2">
            {LEVELS.map((l) => (
              <button
                key={l.value}
                type="button"
                onClick={() => setLevel(l.value)}
                title={l.hint}
                className={`flex-1 rounded-lg border px-3 py-2 text-sm transition ${
                  level === l.value ? "border-accent bg-accent text-white" : "border-line hover:bg-paper"
                }`}
              >
                {l.label}
              </button>
            ))}
          </div>
        </div>
      </div>

      {/* 요청 문장 + 시작 */}
      <div className="flex items-end gap-2 border-t border-line px-3 py-3">
        <textarea
          value={request}
          onChange={(e) => setRequest(e.target.value)}
          rows={1}
          placeholder="요청 사항 (선택) — 예: 기타2는 쉬운 반주로, 9~12마디는 멜로디만"
          className="max-h-32 min-h-10 flex-1 resize-y rounded-lg border border-line px-3 py-2 text-sm outline-none focus:border-accent"
        />
        <button
          type="button"
          onClick={() => void submit()}
          disabled={!file || busy || disabled}
          className="h-10 shrink-0 rounded-lg bg-accent px-4 text-sm font-medium text-white transition hover:bg-accent-ink disabled:cursor-not-allowed disabled:opacity-40"
        >
          {busy ? "올리는 중…" : "변환 시작"}
        </button>
      </div>

      {error && <div className="border-t border-line px-4 py-2 text-sm text-red-600">{error}</div>}
      <div className="border-t border-line px-4 py-1.5 text-[11px] text-muted">
        본인에게 권리가 있거나 허락받은 음원만 올려 주세요. 결과 파일은 30일 뒤 삭제됩니다.
      </div>
    </div>
  );
}
