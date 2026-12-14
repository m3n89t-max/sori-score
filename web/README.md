# 소리악보 화면 (web/)

Next.js(App Router) + Tailwind 로 만든 소리악보 화면입니다. 변환은 Modal API가 하고, 이 앱은 화면·업로드 티켓 발급·하루 사용량·검색 노출을 맡습니다.

```
npm install
npm run dev        # http://localhost:3000
npm run build      # 타입·린트·빌드
npx vercel --prod  # 정식 배포 (Vercel 프로젝트 sori-score)
```

환경변수(`.env.local`, Vercel 에는 `vercel env add`):

| 이름 | 용도 |
| --- | --- |
| `TRANSCRIBE_API_URL` | Modal API 주소. 서버(Route Handler)에서만 사용 |
| `TRANSCRIBE_API_TOKEN` | Modal API 서버 토큰. 브라우저에 절대 내려가지 않음 |
| `NEXT_PUBLIC_SITE_URL` | canonical·sitemap·OG 주소 (예: https://soriscore.com) |

주요 파일

- `src/app/page.tsx` 첫 화면(입력부 + 작업 카드), `src/app/about/page.tsx` 소개·FAQ
- `src/app/api/tickets`, `src/app/api/quota` 업로드 티켓 발급·하루 사용량 (서버 토큰은 여기서만 사용)
- `src/components/` Composer(입력부) · JobCard(진행) · ResultPanel(결과) · ScoreViewer(Verovio 악보)
- `src/lib/api.ts` Modal API 호출, `src/lib/history.ts` 브라우저 변환 기록, `src/lib/musicxml.ts` 파트 분리
- `scripts/e2e.mjs` 배포된 사이트 끝-끝 시험, `scripts/screenshot.mjs` 화면 스크린샷, `scripts/og-image.mjs` OG 이미지 생성
