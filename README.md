# 소리악보 (Sori Score)

음원·동영상을 올리면 악보로 채보하고, 기타·클래식기타 2·3·4중주로 편곡해 주는 공개 웹사이트입니다.

- 사이트: https://soriscore.com (도메인 연결 전까지는 https://sori-score-sooty.vercel.app)
- 결과물: 총보(보컬·기타·베이스·드럼) 또는 기타 중주 편곡 → MusicXML · MIDI · PDF · TAB PDF · GP5
- 하루 3곡까지 무료(로그인 없음). 파일은 30일 뒤 삭제됩니다.
- 기획 문서: [docs/PRD.md](docs/PRD.md) · 단계별 작업 프롬프트: [docs/PROMPTS.md](docs/PROMPTS.md)

## 구성

```
브라우저 ──(업로드 티켓)──▶ Modal API (engine/modal_app.py, CPU/GPU)
   │                           ffmpeg → Demucs → Guitab/Basic Pitch → 운지 보정 → 악보 → MuseScore PDF
   └──▶ Vercel (web/, Next.js) : 화면, 티켓 발급, 하루 사용량, 검색 노출(메타·사이트맵)
```

- `engine/` — Python 채보 엔진과 Modal 배포 정의 (Linux, Python 3.11)
- `web/` — Next.js 화면 (Vercel)
- `docs/` — 기획·작업 문서

## 사용법

1. 사이트를 열고 음원(mp3·wav·m4a 등)이나 동영상(mp4·mov 등, 300MB·10분 이하)을 끌어다 놓습니다.
2. 편성(총보 / 2·3·4중주), 악기(기타·클래식기타), 난이도(원곡 그대로 / 쉽게)를 고르고 **변환 시작**을 누릅니다.
3. 진행 5단계가 끝나면 악보 미리보기와 내려받기 단추가 나타납니다. 변환 기록은 브라우저(사이드바)에 남습니다.

## 개발·배포

```
# 엔진 (Modal)
modal secret create sori-score TRANSCRIBE_API_TOKEN=<긴 무작위 문자열>
modal deploy engine/modal_app.py                 # GPU(T4). 결제수단 없으면: SORI_GPU=cpu modal deploy ...
modal run engine/modal_app.py --audio 곡.mp3 --arrangement trio --level easy   # 한 곡만 돌려 ./out/ 에 저장
bash engine/api_smoke.sh 곡.mp3                   # 배포된 API 끝-끝 점검 (.env 의 주소·토큰 사용)

# 화면 (web/)
cd web && npm install && npm run dev             # http://localhost:3000, 환경변수는 web/.env.local
npm run build                                    # 타입·린트·빌드 확인
npx vercel --prod                                # Vercel 정식 배포 (프로젝트 sori-score)
node scripts/e2e.mjs https://soriscore.com 곡.mp3   # 배포된 사이트에 실제 브라우저로 올려 완료까지 확인
```

환경변수 목록은 [.env.example](.env.example)을 참고하세요. `.env`, `web/.env.local`, `sample/`, `out/`은 커밋하지 않습니다.
