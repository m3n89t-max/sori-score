"use client";

import { useEffect, useRef, useState } from "react";
import type { VerovioToolkit } from "verovio/esm";

type Props = { xml: string };

/** Verovio 는 WASM(수 MB)이라 처음 필요할 때 한 번만 읽는다. */
let toolkitPromise: Promise<VerovioToolkit> | null = null;
function loadToolkit(): Promise<VerovioToolkit> {
  if (!toolkitPromise) {
    toolkitPromise = (async () => {
      const [{ default: createModule }, { VerovioToolkit }] = await Promise.all([
        import("verovio/wasm"),
        import("verovio/esm"),
      ]);
      const mod = await createModule();
      return new VerovioToolkit(mod);
    })();
  }
  return toolkitPromise;
}

const SCALE = 38; // Verovio 배율(%). 화면 폭에 맞춰 pageWidth 를 계산한다

type Rendered = { xml: string; width: number; page: number; svg: string; pages: number; error: string | null };

/** MusicXML → 악보 SVG. 페이지 넘기기, 폭이 바뀌면 다시 그리기. */
export default function ScoreViewer({ xml }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [page, setPage] = useState(1);
  const [rendered, setRendered] = useState<Rendered | null>(null);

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

  // 데이터·폭·페이지가 바뀌면 그린다. 데이터나 폭이 바뀌었을 때만 레이아웃을 다시 계산한다.
  useEffect(() => {
    if (!xml || width === 0) return;
    let alive = true;
    (async () => {
      try {
        const tk = await loadToolkit();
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
            // 한글 파트 이름("클래식기타 2 (화음 선율)")이 잘리지 않도록 보표 왼쪽 여백을 넉넉히
            staffLineWidth: 0.15,
            justifyVertically: false,
            spacingStaff: 10,
            spacingSystem: 14,
          });
          if (!tk.loadData(xml)) throw new Error("악보 데이터를 읽지 못했습니다");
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

  const current = rendered && rendered.xml === xml ? rendered : null;
  const loading = !current || current.width !== width || current.page !== page;
  const pages = current?.pages ?? 0;

  return (
    <div ref={box} className="w-full">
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
          className={`overflow-hidden rounded-lg border border-line bg-white transition-opacity [&_svg]:h-auto [&_svg]:w-full ${
            loading ? "opacity-60" : ""
          }`}
          // Verovio 가 만든 SVG(신뢰할 수 있는 자체 출력)
          dangerouslySetInnerHTML={{ __html: current.svg }}
        />
      )}
    </div>
  );
}
