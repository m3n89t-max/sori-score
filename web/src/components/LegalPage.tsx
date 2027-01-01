import Link from "next/link";
import type { ReactNode } from "react";
import { operator, site } from "@/lib/site";

/** 개인정보처리방침·이용약관 공통 틀 — 제목, 조항 목록, 시행일 */
export function LegalPage({ title, intro, sections }: { title: string; intro: ReactNode; sections: { h: string; body: ReactNode }[] }) {
  return (
    <main className="mx-auto max-w-3xl px-5 py-8 md:py-14">
      <nav className="mb-8 flex flex-wrap gap-x-4 gap-y-2 border-b border-line pb-5 text-sm text-muted">
        <Link href="/" className="hover:text-accent-ink">
          ← {site.name}로 돌아가기
        </Link>
        <Link href="/privacy" className="sm:ml-auto hover:text-accent-ink">
          개인정보처리방침
        </Link>
        <Link href="/terms" className="hover:text-accent-ink">
          이용약관
        </Link>
      </nav>

      <p className="mb-3 text-xs font-medium text-accent-ink">소리악보 이용 안내</p>
      <h1 className="text-3xl font-bold tracking-tight">{title}</h1>
      <div className="mt-4 leading-relaxed text-muted">{intro}</div>

      {sections.map((s, i) => (
        <section key={s.h} className="mt-8">
          <h2 className="text-lg font-bold">
            제{i + 1}조 {s.h}
          </h2>
          <div className="mt-2 space-y-2 leading-relaxed [&_li]:ml-5 [&_li]:list-disc">{s.body}</div>
        </section>
      ))}

      <p className="mt-12 text-sm text-muted">시행일: {operator.effectiveDate}</p>
    </main>
  );
}
