"use client";

import { useEffect, useRef, useState } from "react";
import type { VerovioToolkit } from "verovio/esm";
import { parseMidi, Player } from "@/lib/playback";

type Props = { xml: string; /** false 면 듣기 막대·음표 눌러 듣기를 숨긴다 (비회원 맛보기) */ playable?: boolean };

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

type Rendered = { xml: string; width: number; page: number; svg: string; pages: number; error: string | null };
type PlayState = "idle" | "loading" | "playing" | "paused";

const fmt = (s: number) => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, "0")}`;

/** MusicXML → 악보 SVG (페이지 넘기기, 폭이 바뀌면 다시 그리기) + 재생(지금 나는 음표 표시, 음표를 누르면 거기서부터). */
export default function ScoreViewer({ xml, playable = true }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const svgBox = useRef<HTMLDivElement>(null);
  const tkRef = useRef<VerovioToolkit | null>(null);
  const [width, setWidth] = useState(0);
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

  // 컨테이너 폭 추적 (debounce)
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let t: ReturnType<typeof setTimeout>;
    const ro = new ResizeObserver(([e]) => {
      clearTimeout(t);
      t = setTimeout(() => setWidth(Math.round(e.contentRect.width)), 150);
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
          if (song.current?.xml === xml) tk.renderToMIDI(); // 재생 중 폭이 바뀌어도 시간표를 다시 만든다
        }
        const pages = tk.getPageCount();
        const p = Math.min(Math.max(1, page), Math.max(1, pages));
        const svg = tk.renderToSVG(p);
        if (alive) setRendered({ xml, width, page: p, svg, pages, error: null });
      } catch (e) {
        if (alive) setRendered({ xml, width, page, svg: "", pages: 0, error: e instanceof Error ? e.message : "악보를 그리지 못했습니다" });
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [xml, width, page]);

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
    if (!playable) return;
    const tk = tkRef.current;
    const g = (e.target as Element).closest("g.note, g.chord, g.rest");
    if (!tk || !g?.id) return;
    if (song.current?.xml !== xml) tk.renderToMIDI();
    const ms = tk.getTimeForElement(g.id);
    if (Number.isFinite(ms)) void startAt(ms / 1000);
  }

  const current = rendered && rendered.xml === xml ? rendered : null;
  const loading = !current || current.width !== width || current.page !== page;
  const pages = current?.pages ?? 0;

  return (
    <div ref={box} className="w-full">
      {playable && current && !current.error && (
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
        <div
          ref={svgBox}
          onClick={onScoreClick}
          className={`score-svg overflow-hidden rounded-lg border border-line bg-white transition-opacity [&_svg]:h-auto [&_svg]:w-full ${
            loading ? "opacity-60" : ""
          }`}
          // Verovio 가 만든 SVG(신뢰할 수 있는 자체 출력)
          dangerouslySetInnerHTML={{ __html: current.svg }}
        />
      )}
    </div>
  );
}
