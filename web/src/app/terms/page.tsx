import type { Metadata } from "next";
import Link from "next/link";
import { LegalPage } from "@/components/LegalPage";
import { operator, site } from "@/lib/site";

export const metadata: Metadata = {
  title: "이용약관",
  description: `${site.name} 이용 조건 — 회원과 곡 수, 올린 파일과 저작권, 결과의 정확도, 금지 행위.`,
  alternates: { canonical: "/terms" },
};

export default function TermsPage() {
  return (
    <LegalPage
      title="이용약관"
      intro={
        <p>
          이 약관은 {operator.name}(대표 {operator.representative}, 이하 &ldquo;운영자&rdquo;)가 제공하는 {site.name}(이하 &ldquo;서비스&rdquo;)를 이용하는 조건과
          절차를 정합니다. 서비스를 이용하면 이 약관에 동의한 것으로 봅니다.
        </p>
      }
      sections={[
        {
          h: "서비스 내용",
          body: (
            <p>
              서비스는 이용자가 올린 음원·동영상·악보 파일이나 붙인 링크의 소리를 자동으로 분석해 악보로 채보하고, 대화로 편곡·수정한
              악보를 MusicXML·MIDI·PDF·TAB 등으로 내려받게 해 줍니다.
            </p>
          ),
        },
        {
          h: "회원과 이용 범위",
          body: (
            <ul>
              <li>회원 가입은 구글·카카오 계정으로 합니다. 만 14세 미만은 가입할 수 없습니다.</li>
              <li>비회원은 하루 1곡을 맛보기(악보 앞부분 보기)로 이용할 수 있습니다.</li>
              <li>회원에게는 운영자가 정한 곡 수가 주어지며, 변환 1곡마다 1곡씩 차감됩니다. 곡 수와 이용 범위는 바뀔 수 있습니다.</li>
              <li>회원은 언제든 탈퇴를 요청할 수 있습니다. 남은 곡 수는 돈으로 돌려받을 수 없습니다.</li>
            </ul>
          ),
        },
        {
          h: "올린 파일과 저작권",
          body: (
            <ul>
              <li>
                이용자는 본인이 권리를 가졌거나 권리자에게 이용 허락을 받은 파일·링크만 올려야 합니다. 올린 내용에 대한 책임은 이용자에게
                있습니다.
              </li>
              <li>
                만든 악보는 개인 연습·학습 용도로 쓰는 것을 전제로 합니다. 판매·배포하거나 공개 게시하려면 원곡 권리자의 허락이 필요합니다.
              </li>
              <li>권리자가 요청하면 운영자는 해당 결과를 즉시 지울 수 있습니다.</li>
              <li>
                올린 파일과 결과는 30일 뒤 자동으로 지워집니다. 자세한 내용은{" "}
                <Link href="/privacy" className="text-accent-ink underline">
                  개인정보처리방침
                </Link>
                을 따릅니다.
              </li>
            </ul>
          ),
        },
        {
          h: "결과의 정확도",
          body: (
            <p>
              채보·편곡은 인공지능이 자동으로 하므로 틀린 음, 박자, 코드가 섞일 수 있습니다. 운영자는 결과가 원곡과 같거나 특정 목적에
              맞는다고 보장하지 않으며, 이용자는 결과를 확인하고 필요하면 고쳐서 써야 합니다.
            </p>
          ),
        },
        {
          h: "금지 행위",
          body: (
            <ul>
              <li>남의 저작물을 권리 없이 올리거나, 만든 악보로 남의 권리를 침해하는 행위</li>
              <li>자동화 도구로 대량 요청을 보내거나, 이용 제한을 우회하는 행위</li>
              <li>서비스나 서버의 정상적인 운영을 방해하는 행위</li>
              <li>남의 계정을 쓰거나 개인정보를 도용하는 행위</li>
            </ul>
          ),
        },
        {
          h: "서비스 변경과 중단",
          body: (
            <p>
              운영자는 서비스의 내용을 바꾸거나, 점검·장애·운영상 이유로 서비스를 잠시 또는 영구히 중단할 수 있습니다. 중요한 변경은
              미리 이 사이트에 알립니다. 금지 행위를 한 이용자는 이용을 제한할 수 있습니다.
            </p>
          ),
        },
        {
          h: "책임의 제한",
          body: (
            <p>
              운영자는 무료로 제공하는 범위에서 고의 또는 중대한 과실이 없는 한, 서비스 이용이나 결과물 사용으로 생긴 손해에 책임을 지지
              않습니다. 천재지변, 외부 업체(호스팅·인증·AI 서비스 등)의 장애로 생긴 손해도 같습니다.
            </p>
          ),
        },
        {
          h: "약관의 변경과 문의",
          body: (
            <p>
              약관이 바뀌면 시행 7일 전부터 이 페이지에 알립니다. 이 약관은 대한민국 법을 따릅니다. 문의:{" "}
              <a href={`mailto:${operator.email}`} className="text-accent-ink underline">
                {operator.email}
              </a>
            </p>
          ),
        },
      ]}
    />
  );
}
