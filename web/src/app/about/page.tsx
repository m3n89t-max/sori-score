import type { Metadata } from "next";
import Link from "next/link";
import { LINK_NOTICE, site } from "@/lib/site";

export const metadata: Metadata = {
  title: "소개 · 사용법 · 자주 묻는 질문",
  description:
    "소리악보 사용법 3단계, 지원 악기와 파일 형식, 자주 묻는 질문. 음원을 올리면 총보로 채보하고 원하는 악기로 편곡합니다.",
  alternates: { canonical: "/about" },
};

const FAQ = [
  {
    q: "어떤 음원을 올릴 수 있나요?",
    a: "mp3·wav·m4a·aac·ogg·flac 음원(휴대폰 녹음 포함)과 mp4·mov·webm 동영상(소리만 추출)을 올릴 수 있습니다. 한 파일에 10분·300MB 이하입니다. 저작권이 있는 음원은 본인에게 권리가 있거나 허락을 받은 것만 올려 주세요.",
  },
  {
    q: "링크로도 변환할 수 있나요?",
    a: `유튜브·비메오·사운드클라우드·구글드라이브·드롭박스 링크나 음원 파일 주소를 입력창에 붙이면 서버가 소리만 받아 변환합니다. 다만 유튜브는 서버 접근을 자주 막아 실패할 수 있고, 그때는 본인 영상을 유튜브 스튜디오에서 내려받아 파일로 올려 주세요. ${LINK_NOTICE.title} ${LINK_NOTICE.items.join(" ")}`,
  },
  {
    q: "유튜브 영상은 어떻게 변환하나요?",
    a: "유튜브는 변환 서버의 접근을 막는 경우가 많아 링크로는 실패할 수 있습니다. PC 크롬·엣지에서는 입력창의 🎙 버튼(탭 소리 녹음)을 누르고 공유 창에서 'Chrome 탭' → 유튜브 탭을 고른 뒤 '탭 오디오 공유'를 켜고 재생하면 그 소리를 최대 10분 녹음해 바로 변환합니다. 휴대폰은 화면 녹화(내부 소리 켜기)로 저장한 파일을 올리면 됩니다. 본인 영상은 유튜브 스튜디오에서 내려받아 올리는 방법이 가장 확실합니다.",
  },
  {
    q: "채보 정확도는 어느 정도인가요?",
    a: "악기를 나눈 뒤 악기마다 전용 모델로 음표를 받아 적습니다(기타는 Guitab, 보컬·베이스·피아노는 Basic Pitch). 가사는 음원에서 받아 적지 않고, 가사가 적힌 사진·PDF 를 올리면 노래 위치에 맞춰 붙입니다. 화음이 빽빽한 곡이나 왜곡이 심한 음원은 틀린 음이 섞일 수 있어, 악보를 보며 대화로 고치거나 MuseScore 등에서 다듬어 쓰시길 권합니다.",
  },
  {
    q: "총보와 편곡은 무엇이 다른가요?",
    a: "총보는 곡에서 들리는 악기(보컬·피아노·기타·베이스·드럼)를 자동으로 찾아 한 악보에 그대로 채보한 것이고, 가사 사진·PDF 를 올리면 가사도 붙습니다. 편곡은 그 재료(선율·코드·낮은 음)를 연주할 악기에 맞게 다시 나눠 쓴 것입니다 — 예: 피아노 독주, 바이올린 2중주, 플루트 선율 + 기타 반주, 색소폰 4중주. '쉬운 버전'은 박자를 단순하게 하고 반주를 코드로 다시 씁니다.",
  },
  {
    q: "어떤 형식으로 내려받을 수 있나요?",
    a: "MusicXML, MIDI, PDF, TAB PDF, GP5(운지 포함)입니다. Guitar Pro 는 MusicXML 이나 GP5 로, MuseScore·Finale·Sibelius 는 MusicXML 로 열면 됩니다.",
  },
  {
    q: "올린 파일과 결과는 얼마나 보관되나요?",
    a: "완성된 악보는 직접 지우기 전까지 계속 보관되고, 왼쪽 변환 기록의 휴지통 버튼으로 언제든 지울 수 있습니다. 올린 음원·동영상·악보 사진(원본)은 변환이 끝나면 지웁니다. 2026년 12월 16일부터 회원이 올리는 곡은 편곡에 참고하도록 소리만 남기며, 결과 화면에서 소리만 따로 지울 수 있습니다. 비회원 맛보기 악보는 30일 뒤 지워집니다. 가입 없이도 하루 1곡을 맛보기(악보 앞부분)로 볼 수 있고, 구글로 가입하면 2곡을 전체 악보·재생·내려받기로 쓸 수 있습니다. 회원은 '내 악보함'이 계정에 보관되어 어느 기기에서 로그인해도 같은 목록이 보이고, 이름 바꾸기·삭제를 할 수 있습니다. 비회원의 기록은 사용 중인 브라우저에만 저장됩니다.",
  },
];

export default function AboutPage() {
  const faqLd = {
    "@context": "https://schema.org",
    "@type": "FAQPage",
    mainEntity: FAQ.map((f) => ({
      "@type": "Question",
      name: f.q,
      acceptedAnswer: { "@type": "Answer", text: f.a },
    })),
  };

  return (
    <main className="mx-auto max-w-3xl px-5 py-8 md:py-14">
      <nav className="mb-8 border-b border-line pb-5 text-sm text-muted">
        <Link href="/" className="hover:text-accent-ink">
          ← {site.name}로 돌아가기
        </Link>
      </nav>

      <p className="mb-3 text-xs font-medium text-accent-ink">소리악보 사용 안내</p>
      <h1 className="break-keep text-3xl font-bold leading-snug tracking-tight">{site.name}는 음원을 악보로 바꿔 주는 웹사이트입니다</h1>
      <p className="mt-4 leading-relaxed text-muted">
        귀로 따는 채보에 쓰던 시간을 줄이고, 좋아하는 곡을 내 악기·우리 합주단 편성으로 빠르게 편곡하기 위해 만들었습니다.
        악보는 읽지만 편곡은 어려운 연주자, 교회·학교 반주자, 합주단 지도자를 위한 도구입니다.
      </p>

      <section className="mt-10">
        <h2 className="text-xl font-bold">사용법 3단계</h2>
        <ol className="mt-4 space-y-4">
          {[
            ["음원·동영상 올리기", "mp3·wav·m4a·aac·ogg·flac 음원이나 mp4·mov·webm 동영상을 올립니다. 휴대폰 녹음도 됩니다. 동영상은 소리만 추출합니다."],
            ["연주할 악기 말하기", "\"피아노로\", \"바이올린 둘이서\"처럼 대화로 말하면 그 악기로 편곡합니다. 원곡 그대로 총보만 볼 수도 있고, 원곡 충실 / 쉬운 버전을 고릅니다."],
            ["악보 확인하고 내려받기", "악기 분리 → 음표 변환 → 악보 만들기 과정을 지켜본 뒤, 미리보기에서 파트별로 확인하고 MusicXML·MIDI·PDF·TAB 으로 내려받습니다."],
          ].map(([t, d], i) => (
            <li key={t} className="flex gap-4">
              <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-accent text-sm font-bold text-white">
                {i + 1}
              </span>
              <div>
                <div className="font-medium">{t}</div>
                <div className="mt-1 text-sm leading-relaxed text-muted">{d}</div>
              </div>
            </li>
          ))}
        </ol>
      </section>

      <section className="mt-10">
        <h2 className="text-xl font-bold">지원 악기와 형식</h2>
        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          <div className="rounded-xl border border-line bg-paper p-4">
            <div className="text-sm font-medium">채보하는 악기</div>
            <ul className="mt-2 space-y-1 text-sm text-muted">
              <li>들리는 악기를 자동으로 찾아 채보</li>
              <li>보컬(멜로디, 가사 사진을 올리면 가사), 피아노(큰보표)</li>
              <li>기타(TAB·운지 보정), 베이스, 드럼</li>
            </ul>
          </div>
          <div className="rounded-xl border border-line bg-paper p-4">
            <div className="text-sm font-medium">입력 · 출력 형식</div>
            <ul className="mt-2 space-y-1 text-sm text-muted">
              <li>입력: mp3, wav, m4a, mp4, mov (10분·300MB 이하)</li>
              <li>출력: MusicXML, MIDI, PDF, TAB PDF, GP5</li>
              <li>편곡: 피아노·현악·관악·기타 등 18가지 악기, 1~6파트</li>
            </ul>
          </div>
        </div>
      </section>

      <section className="mt-10">
        <h2 className="text-xl font-bold">자주 묻는 질문</h2>
        <dl className="mt-4 divide-y divide-line">
          {FAQ.map((f) => (
            <div key={f.q} className="py-4">
              <dt className="font-medium">{f.q}</dt>
              <dd className="mt-1.5 text-sm leading-relaxed text-muted">{f.a}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section className="mt-10 rounded-xl border border-line p-4 text-sm leading-relaxed text-muted">
        <div className="font-medium text-foreground">이용 안내</div>
        본인에게 권리가 있거나 권리자의 허락을 받은 음원만 올려 주세요. 올린 파일과 결과물의 저작권 책임은 올린 사람에게
        있으며, 원본은 변환 뒤 지우고(2026년 12월 16일부터 회원 곡은 편곡 참고용 소리만 보관) 완성된 악보는 직접 지울 때까지 보관합니다. 서비스는 예고 없이 바뀌거나 중단될 수 있습니다.
      </section>

      <p className="mt-10 text-center">
        <Link
          href="/"
          className="inline-block rounded-lg bg-accent px-5 py-2.5 text-sm font-medium text-white hover:bg-accent-ink"
        >
          지금 음원 올려 보기
        </Link>
      </p>

      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(faqLd) }} />
    </main>
  );
}
