"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { VerovioToolkit } from "verovio/esm";
import { parseMidi, Player } from "@/lib/playback";
import { drawTaps } from "@/lib/tab";

/** 악보에서 누른 자리: 마디 번호(1부터), 음표를 눌렀으면 그 음의 시작(4분음표 단위)과 높이 */
export type ScorePick = { bar: number; onset?: number; pitch?: number; extend: boolean };
export type ScoreViewerProps = {
  xml: string;
  /** false 면 듣기 막대·음표 눌러 듣기를 숨긴다 (비회원 맛보기) */
  playable?: boolean;
  /** 작업실(3-14): 고른 마디 표시 */
  selection?: { bar: number; barEnd: number } | null;
  /** 작업실: 지금 들리는 마디 */
  playingBar?: number | null;
  /** 작업실: 악보를 누르면 듣는 대신 그 마디(음)를 고른다. 듣기 막대는 작업실 것을 쓴다 */
  onPick?: (p: ScorePick) => void;
};

/** Verovio 는 WASM(수 MB)이라 처음 필요할 때 한 번만 읽는다. 악보마다 자기 toolkit 을 쓴다(재생 위치가 섞이지 않게). */
let modulePromise: Promise<{ mod: unknown; Toolkit: typeof VerovioToolkit }> | null = null;
async function newToolkit(): Promise<VerovioToolkit> {
  if (!modulePromise) {
    modulePromise = (async () => {
      const [{ default: createModule }, { VerovioToolkit }] = await Promise.all([
        import("verovio/wasm"),
        import("verovio/esm"),
      ]);
      return { mod: await createModule(), Toolkit: VerovioToolkit };
    })();
  }
  const { mod, Toolkit } = await modulePromise;
  return new Toolkit(mod as ConstructorParameters<typeof VerovioToolkit>[0]);
}

/** 한 번에 하나의 악보만 소리 내도록 */
let stopOthers: (() => void) | null = null;

const SCALE = 38; // Verovio 배율(%). 화면 폭에 맞춰 pageWidth 를 계산한다
const RATES = [0.5, 0.75, 1] as const;
const HL = "score-playing";

type Rendered = { xml: string; width: number; page: number; svg: string; pages: number; error: string | null; bars: string[] };
type Box = { left: number; top: number; width: number; height: number };

/** 가장 가까운 스크롤 상자 안에서 el 이 안 보이면 가운데로 */
function reveal(el: Element) {
  let host = el.parentElement;
  while (host && !/(auto|scroll)/.test(getComputedStyle(host).overflowY)) host = host.parentElement;
  if (!host) return;
  const r = el.getBoundingClientRect();
  const h = host.getBoundingClientRect();
  if (r.top >= h.top + 8 && r.bottom <= h.bottom - 8) return;
  host.scrollTo({ top: host.scrollTop + r.top - h.top - Math.max(12, (h.height - r.height) / 2), behavior: "smooth" });
}
/** Verovio 시각표 → [ms, 4분음표 자리] (getTimesForElement 의 qfracOn 은 이 판에서 값이 틀려 쓰지 않는다) */
export const scoreClock = (map: { tstamp: number; qstamp?: number }[]) =>
  map.flatMap((m): [number, number][] => (m.qstamp === undefined ? [] : [[m.tstamp, m.qstamp]]));
export function quarterAt(times: [number, number][], ms: number): number {
  if (!times.length) return NaN;
  let k = times.findIndex(([t]) => t > ms);
  if (k < 0) k = times.length;
  const a = times[Math.max(0, k - 1)];
  const b = times[Math.min(times.length - 1, k)];
  // 시각은 ms 로 반올림돼 있으므로 바로 옆 자리면 그 자리로
  if (Math.abs(b[0] - ms) <= 3) return b[1];
  if (Math.abs(a[0] - ms) <= 3 || b[0] === a[0]) return a[1];
  return a[1] + ((ms - a[0]) / (b[0] - a[0])) * (b[1] - a[1]);
}
type PlayState = "idle" | "loading" | "playing" | "paused";

const pct = (b: Box) => ({ left: `${b.left}%`, top: `${b.top}%`, width: `${b.width}%`, height: `${b.height}%` });
const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** MusicXML → 악보 SVG (페이지 넘기기, 폭이 바뀌면 다시 그리기) + 재생(지금 나는 음표 표시, 음표를 누르면 거기서부터). */
export default function ScoreViewer({ xml, playable = true, selection, playingBar, onPick }: ScoreViewerProps) {
  const box = useRef<HTMLDivElement>(null);
  const svgBox = useRef<HTMLDivElement>(null);
  const tkRef = useRef<VerovioToolkit | null>(null);
  const [width, setWidth] = useState(0);
  const [shown, setShown] = useState(0); // 가려졌다 다시 보인 횟수
  const [page, setPage] = useState(1);
  const [rendered, setRendered] = useState<Rendered | null>(null);

  // 재생
  const player = useRef<Player | null>(null);
  const song = useRef<{ xml: string; duration: number } | null>(null);
  const raf = useRef(0);
  const lit = useRef<Element[]>([]);
  const lastScroll = useRef(0);
  const [play, setPlay] = useState<PlayState>("idle");
  const [pos, setPos] = useState(0);
  const [duration, setDuration] = useState(0);
  const [rate, setRate] = useState<(typeof RATES)[number]>(1);
  const [loadRatio, setLoadRatio] = useState(0);
  const [playErr, setPlayErr] = useState<string | null>(null);
  // 작업실: 고른 마디·들리는 마디를 악보 위에 덧그릴 자리 (그림 크기에 대한 비율)
  const [marks, setMarks] = useState<{ sel: Box[]; play: Box[] }>({ sel: [], play: [] });
  const barIds = useRef<string[]>([]);
  const clock = useRef<{ xml: string; times: [number, number][] } | null>(null); // 재생 시각(ms) → 악보 자리(4분음표)
  const markBox = useRef<HTMLDivElement>(null);

  // 컨테이너 폭 추적 (debounce)
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let t: ReturnType<typeof setTimeout>;
    let hidden = false;
    const ro = new ResizeObserver(([e]) => {
      clearTimeout(t);
      const w = Math.round(e.contentRect.width);
      if (hidden && w) setShown((n) => n + 1);
      hidden = !w;
      if (w) t = setTimeout(() => setWidth(w), 150);
    });
    ro.observe(el);
    return () => {
      ro.disconnect();
      clearTimeout(t);
    };
  }, []);

  // 사라질 때 소리·toolkit 정리
  useEffect(() => {
    return () => {
      cancelAnimationFrame(raf.current);
      player.current?.dispose();
      tkRef.current?.destroy();
      tkRef.current = null;
    };
  }, []);

  // 악보가 화면에서 사라지면(휴대폰에서 "대화" 탭으로 바꾸거나 패널을 닫음) 소리도 멈춘다 — 멈출 버튼이 안 보이는데 계속 울리지 않게
  const playRef = useRef<PlayState>("idle");
  playRef.current = play;
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => {
      if (!e.isIntersecting && playRef.current === "playing") stopPlayback();
    });
    io.observe(el);
    const onHide = () => document.hidden && playRef.current === "playing" && stopPlayback();
    document.addEventListener("visibilitychange", onHide);
    return () => {
      io.disconnect();
      document.removeEventListener("visibilitychange", onHide);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 악보가 바뀌면(파트 탭) 재생을 멈추고 처음으로
  useEffect(() => {
    stopPlayback(0);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [xml]);

  // 데이터·폭·페이지가 바뀌면 그린다. 데이터나 폭이 바뀌었을 때만 레이아웃을 다시 계산한다.
  useEffect(() => {
    if (!xml || width === 0) return;
    let alive = true;
    (async () => {
      try {
        tkRef.current ??= await newToolkit();
        const tk = tkRef.current;
        if (!alive) return;
        const relayout = !rendered || rendered.xml !== xml || rendered.width !== width;
        if (relayout) {
          tk.setOptions({
            scale: SCALE,
            pageWidth: Math.max(600, Math.round((width * 100) / SCALE)),
            pageHeight: 60000, // 한 페이지에 가능한 한 많이 — 세로 스크롤로 본다
            adjustPageHeight: true,
            breaks: "auto",
            svgViewBox: true,
            footer: "none",
            header: "auto",
            pageMarginTop: 40,
            pageMarginBottom: 40,
            pageMarginLeft: 50,
            pageMarginRight: 50,
            staffLineWidth: 0.15,
            justifyVertically: false,
            spacingStaff: 10,
            spacingSystem: 14,
          });
          if (!tk.loadData(xml)) throw new Error("악보 데이터를 읽지 못했습니다");
          // 마디 순서(1, 2, 3 …) → 그림 속 마디 요소 id. 여러 쪽이어도 번호가 이어지게 악보 전체에서 읽는다
          barIds.current = onPick ? [...tk.getMEI().matchAll(/<measure\b[^>]*?xml:id="([^"]+)"/g)].map((m) => m[1]) : [];
          if (song.current?.xml === xml) tk.renderToMIDI(); // 재생 중 폭이 바뀌어도 시간표를 다시 만든다
        }
        const pages = tk.getPageCount();
        const p = Math.min(Math.max(1, page), Math.max(1, pages));
        const svg = drawTaps(tk.renderToSVG(p));
        if (alive) setRendered({ xml, width, page: p, svg, pages, error: null, bars: barIds.current });
      } catch (e) {
        if (alive) setRendered({ xml, width, page, svg: "", pages: 0, bars: [], error: e instanceof Error ? e.message : "악보를 그리지 못했습니다" });
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [xml, width, page]);

  // 고른 마디가 다른 쪽에 있으면 그 쪽으로
  const focusBar = playingBar ?? selection?.bar ?? null;
  useEffect(() => {
    const id = focusBar ? rendered?.bars[focusBar - 1] : undefined;
    if (!id || !tkRef.current || (rendered?.pages ?? 0) < 2) return;
    const p = tkRef.current.getPageWithElement(id);
    if (p && p !== page) setPage(p);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusBar, rendered?.bars]);

  // 고른 마디·들리는 마디 위치 재기 (줄마다 상자 하나)
  useLayoutEffect(() => {
    const host = svgBox.current;
    if (!host || !rendered?.bars.length) return;
    const all = host.getBoundingClientRect();
    if (!all.width) return; // 다른 탭에 가려 있음
    const boxesOf = (from: number, to: number): Box[] => {
      const out: Box[] = [];
      for (let b = from; b <= Math.min(to, rendered.bars.length); b++) {
        const staves = host.querySelectorAll(`[id="${CSS.escape(rendered.bars[b - 1])}"] > g.staff`);
        if (!staves.length) continue;
        const a = staves[0].getBoundingClientRect();
        const z = staves[staves.length - 1].getBoundingClientRect();
        const box = {
          left: ((a.left - all.left) / all.width) * 100,
          width: (a.width / all.width) * 100,
          top: ((a.top - all.top - 6) / all.height) * 100,
          height: ((z.bottom - a.top + 12) / all.height) * 100,
        };
        const prev = out[out.length - 1];
        if (prev && box.left > prev.left && Math.abs(prev.top - box.top) < prev.height / 2) {
          const bottom = Math.max(prev.top + prev.height, box.top + box.height);
          prev.width = box.left + box.width - prev.left;
          prev.top = Math.min(prev.top, box.top);
          prev.height = bottom - prev.top;
        } else out.push(box);
      }
      return out;
    };
    setMarks({
      sel: selection ? boxesOf(selection.bar, selection.barEnd) : [],
      play: playingBar ? boxesOf(playingBar, playingBar) : [],
    });
  }, [rendered, selection, playingBar, shown]);

  // 고르거나 들리는 마디가 화면 밖이면 보이게
  useEffect(() => {
    const el = markBox.current?.firstElementChild;
    if (el?.getClientRects().length) reveal(el);
  }, [marks]);

  function clearLit() {
    lit.current.forEach((el) => el.classList.remove(HL));
    lit.current = [];
  }

  function stopPlayback(at?: number) {
    cancelAnimationFrame(raf.current);
    const p = player.current;
    const where = at ?? p?.position() ?? 0;
    p?.stop();
    clearLit();
    setPos(where);
    setPlay(at === 0 ? "idle" : "paused");
  }

  /** 재생 위치에 맞춰 음표 색 표시, 필요하면 쪽 넘기기·스크롤 */
  function follow() {
    const tk = tkRef.current;
    const p = player.current;
    if (!tk || !p?.playing) return;
    const t = p.position();
    const total = song.current?.duration ?? 0;
    if (t >= total + 0.3) {
      stopPlayback(0);
      return;
    }
    setPos(t);
    const at = tk.getElementsAtTime(Math.round(t * 1000));
    if (at.page && at.page !== page) setPage(at.page);
    const host = svgBox.current;
    if (host && at.notes?.length) {
      const els = at.notes.map((id) => host.querySelector(`[id="${CSS.escape(id)}"]`)).filter((e): e is Element => !!e);
      const same = els.length === lit.current.length && els.every((e, i) => e === lit.current[i]);
      if (!same) {
        clearLit();
        els.forEach((e) => e.classList.add(HL));
        lit.current = els;
        const r = els[0]?.getBoundingClientRect();
        const now = performance.now();
        if (r && (r.top < 90 || r.bottom > window.innerHeight - 90) && now - lastScroll.current > 800) {
          lastScroll.current = now;
          els[0].scrollIntoView({ block: "center", behavior: "smooth" });
        }
      }
    }
    raf.current = requestAnimationFrame(follow);
  }

  async function startAt(from: number, r = rate) {
    const tk = tkRef.current;
    if (!tk) return;
    setPlayErr(null);
    stopOthers?.();
    stopOthers = () => stopPlayback();
    try {
      player.current ??= new Player();
      if (song.current?.xml !== xml) {
        const parsed = parseMidi(tk.renderToMIDI());
        player.current.setSong(parsed.tracks);
        song.current = { xml, duration: parsed.duration };
        setDuration(parsed.duration);
      }
      setPlay("loading");
      await player.current.prepare(setLoadRatio);
      cancelAnimationFrame(raf.current);
      player.current.play(Math.max(0, Math.min(from, song.current.duration)), r);
      setPlay("playing");
      raf.current = requestAnimationFrame(follow);
    } catch (e) {
      setPlay("idle");
      setPlayErr(e instanceof Error ? `소리를 불러오지 못했습니다: ${e.message}` : "소리를 불러오지 못했습니다");
    }
  }

  // follow() 는 최신 page 를 봐야 하므로 page 가 바뀌면 이어서 다시 건다
  useEffect(() => {
    if (play !== "playing") return;
    cancelAnimationFrame(raf.current);
    raf.current = requestAnimationFrame(follow);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page, rendered]);

  /** 음표를 누르면 거기서부터 재생 */
  function onScoreClick(e: React.MouseEvent) {
    if (onPick) {
      pickAt(e);
      return;
    }
    if (!playable) return;
    const tk = tkRef.current;
    const g = (e.target as Element).closest("g.note, g.chord, g.rest");
    if (!tk || !g?.id) return;
    if (song.current?.xml !== xml) tk.renderToMIDI();
    const ms = tk.getTimeForElement(g.id);
    if (Number.isFinite(ms)) void startAt(ms / 1000);
  }

  /** 작업실: 누른 자리의 마디와 음표 */
  function pickAt(e: React.MouseEvent) {
    const tk = tkRef.current;
    const host = svgBox.current;
    if (!tk || !host || !onPick) return;
    const target = e.target as Element;
    let g = target.closest("g.measure");
    if (!g) {
      // 보표 사이 빈 곳: 그 자리를 품은 마디
      g = [...host.querySelectorAll("g.measure")].find((m) => {
        const r = m.getBoundingClientRect();
        return e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom;
      }) ?? null;
    }
    const bar = g ? barIds.current.indexOf(g.id) + 1 : 0;
    if (!bar) return;
    const note = target.closest("g.note");
    if (note?.id) {
      if (clock.current?.xml !== xml) {
        tk.renderToMIDI(); // 음표 시각표를 만든다
        clock.current = { xml, times: scoreClock(tk.renderToTimemap({ includeRests: true })) };
      }
      const midi = tk.getMIDIValuesForElement(note.id);
      const onset = midi ? quarterAt(clock.current.times, midi.time) : NaN;
      if (Number.isFinite(onset) && Number.isFinite(midi?.pitch)) {
        onPick({ bar, onset, pitch: midi.pitch, extend: e.shiftKey });
        return;
      }
    }
    onPick({ bar, extend: e.shiftKey });
  }

  const current = rendered && rendered.xml === xml ? rendered : null;
  const loading = !current || current.width !== width || current.page !== page;
  const pages = current?.pages ?? 0;

  return (
    <div ref={box} className="w-full">
      {playable && !onPick && current && !current.error && (
        // 듣기 막대는 악보를 따라 내려가도 위에 붙어 있다 (재생 중 일시정지·정지를 늘 누를 수 있게)
        <div className="sticky top-0 z-20 mb-2 flex flex-wrap items-center gap-2 rounded-lg border border-line bg-paper px-2 py-1.5 text-xs shadow-sm">
          <button
            type="button"
            onClick={() => (play === "playing" ? stopPlayback() : void startAt(play === "paused" ? pos : 0))}
            disabled={play === "loading"}
            aria-label={play === "playing" ? "일시정지" : "재생"}
            className="flex h-8 w-8 items-center justify-center rounded-full bg-accent text-white transition hover:opacity-90 disabled:opacity-60"
          >
            {play === "playing" ? "❚❚" : "▶"}
          </button>
          {(play === "paused" || play === "playing") && (
            <button
              type="button"
              onClick={() => stopPlayback(0)}
              aria-label="정지"
              className="flex h-8 w-8 items-center justify-center rounded-full border border-line bg-white transition hover:border-accent"
            >
              ■
            </button>
          )}
          <span className="tabular-nums text-muted">
            {play === "loading"
              ? `악기 소리 불러오는 중… ${Math.round(loadRatio * 100)}%`
              : duration
                ? `${fmt(pos)} / ${fmt(duration)}`
                : "악보 듣기 — 음표를 누르면 그 자리부터"}
          </span>
          <span className="ml-auto flex items-center gap-1">
            <span className="text-muted">빠르기</span>
            {RATES.map((r) => (
              <button
                key={r}
                type="button"
                onClick={() => {
                  setRate(r);
                  if (play === "playing") void startAt(player.current?.position() ?? pos, r);
                }}
                className={`rounded-full border px-2 py-0.5 transition ${
                  rate === r ? "border-accent bg-accent text-white" : "border-line bg-white hover:border-accent"
                }`}
              >
                {Math.round(r * 100)}%
              </button>
            ))}
          </span>
        </div>
      )}
      {playErr && <p className="mb-2 text-xs text-red-600">{playErr}</p>}
      {pages > 1 && (
        <div className="mb-2 flex items-center justify-end gap-2 text-xs text-muted">
          <button
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            disabled={page <= 1}
            className="rounded border border-line px-2 py-1 hover:bg-paper disabled:opacity-40"
          >
            ← 이전
          </button>
          <span>
            {current?.page ?? page} / {pages} 쪽
          </span>
          <button
            onClick={() => setPage((p) => Math.min(pages, p + 1))}
            disabled={page >= pages}
            className="rounded border border-line px-2 py-1 hover:bg-paper disabled:opacity-40"
          >
            다음 →
          </button>
        </div>
      )}
      {current?.error ? (
        <p className="py-6 text-center text-sm text-red-600">{current.error}</p>
      ) : !current ? (
        <p className="py-10 text-center text-sm text-muted">악보를 그리는 중… (처음에는 악보 엔진을 읽느라 몇 초 걸립니다)</p>
      ) : (
        <div className="relative">
          <div
            ref={svgBox}
            onClick={onScoreClick}
            className={`score-svg overflow-hidden rounded-lg border border-line bg-white transition-opacity [&_svg]:h-auto [&_svg]:w-full ${
              loading ? "opacity-60" : ""
            } ${onPick ? "score-pick" : ""}`}
            // Verovio 가 만든 SVG(신뢰할 수 있는 자체 출력)
            dangerouslySetInnerHTML={{ __html: current.svg }}
          />
          {onPick && (
            <div ref={markBox} className="pointer-events-none absolute inset-0" aria-hidden>
              {marks.play.map((b, i) => (
                <div key={`p${i}`} className="absolute rounded bg-sky-500/15" style={pct(b)} />
              ))}
              {marks.sel.map((b, i) => (
                <div key={`s${i}`} className="absolute rounded border-2 border-accent/70 bg-accent/10" style={pct(b)} />
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
