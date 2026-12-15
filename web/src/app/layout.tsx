import type { Metadata } from "next";
import { Noto_Sans_KR } from "next/font/google";
import "./globals.css";
import { site } from "@/lib/site";

const notoSansKr = Noto_Sans_KR({
  variable: "--font-noto-sans-kr",
  subsets: ["latin"],
  weight: ["400", "500", "700"],
  display: "swap",
});

const title = `${site.name} — 음원 악보 변환, 원하는 악기로 편곡`;

export const metadata: Metadata = {
  metadataBase: new URL(site.url),
  title: { default: title, template: `%s · ${site.name}` },
  description: site.description,
  keywords: [...site.keywords],
  applicationName: site.name,
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    locale: site.locale,
    url: "/",
    siteName: site.name,
    title,
    description: site.description,
    images: [{ url: "/og.png", width: 1200, height: 630, alt: `${site.name} — ${site.tagline}` }],
  },
  twitter: { card: "summary_large_image", title, description: site.description, images: ["/og.png"] },
  robots: { index: true, follow: true },
  icons: { icon: "/favicon.ico" },
  // 구글은 DNS TXT 레코드로 소유 확인됨. 네이버 서치어드바이저는 메타 태그로 확인.
  verification: { other: { "naver-site-verification": "0b24e73998217dca37a4cf07d2f26887c3fc88f1" } },
};

/** 구조화 데이터 — 검색엔진이 "무료 웹 앱"으로 이해하도록 */
const jsonLd = {
  "@context": "https://schema.org",
  "@type": "WebApplication",
  name: site.name,
  alternateName: site.nameEn,
  url: site.url,
  description: site.description,
  applicationCategory: "MultimediaApplication",
  operatingSystem: "Web",
  inLanguage: "ko",
  offers: { "@type": "Offer", price: "0", priceCurrency: "KRW" },
  featureList: [
    "음원·동영상 → 들리는 악기 그대로 총보 채보 (보컬·피아노·기타·베이스·드럼, 가사 포함)",
    "원하는 악기로 자동 편곡 — 피아노·현악·관악·기타 등 18가지 (원곡 충실 / 쉬운 버전)",
    "MusicXML·MIDI·PDF·TAB 내려받기",
  ],
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="ko" className={`${notoSansKr.variable} h-full`}>
      <body className="h-full">
        {children}
        <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      </body>
    </html>
  );
}
