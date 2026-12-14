# 단계별 개발 프롬프트 초안

`docs/PRD.md`의 "단계별 계획과 완료 기준"을 Claude Code에 한 번에 한 단계씩 넣을 수 있는 프롬프트로 쪼갠 초안입니다.
각 프롬프트는 그대로 복사해 쓰되, 앞 단계 결과에 따라 문구를 고쳐 쓰면 됩니다.

## 쓰는 법

- 한 프롬프트 = 한 번의 작업. 끝나면 "완료 기준"을 직접 확인한 뒤 다음 프롬프트로 넘어갑니다.
- 모든 프롬프트에 공통으로 적용되는 규칙은 `CLAUDE.md`에 있으므로 다시 쓰지 않습니다. (민감정보는 `.env`만, `sample/`·모델 가중치 커밋 금지, 한국어 소통)
- 프롬프트 안의 `[ ]`는 실행 전에 채워 넣을 값입니다.

---

## 1단계 — 공개 배포 (12/14)

목표: 공개 주소에서 샘플 곡을 올려 총보 PDF를 내려받을 수 있음.

### 1-1. 엔진 패키징과 Modal 이미지

```
engine/ 를 Modal에 올릴 준비를 해줘.

- engine/requirements.txt 작성: demucs, basic-pitch, guitab, GAPS(hf_midi_transcription), music21, mir_eval, ffmpeg-python 등 현재 engine/*.py 가 import 하는 패키지를 실제 코드에서 추출해 정리
- engine/modal_app.py 작성: Modal 이미지 정의
  - 시스템 패키지: ffmpeg, musescore3 (QT_QPA_PLATFORM=offscreen)
  - 모델 가중치(Demucs htdemucs_6s, Guitab, GAPS, Basic Pitch)는 이미지 빌드 때 huggingface.co / dl.fbaipublicfiles.com 에서 내려받아 캐시
  - GPU 종류는 비용이 낮은 것(T4 또는 A10G)으로 시작, 주석으로 바꾸는 방법 표기
- 아직 API는 만들지 말고, 로컬 파일 하나로 실행하는 함수 `transcribe_local(path)` 만 넣어 `modal run` 으로 sample/ 곡 1개가 끝까지 돌아가는지 확인
- 완료 후 CLAUDE.md "엔진 파이프라인" 아래에 Modal 실행 명령 한 줄 추가
```

완료 기준: `modal run engine/modal_app.py` 로 샘플 곡 1개의 총보 MusicXML·PDF가 생성된다.

### 1-2. 변환 API (작업 생성 → 상태 → 결과)

```
1-1에서 만든 engine/modal_app.py 에 웹 화면이 호출할 HTTP API를 붙여줘. Modal web endpoint(FastAPI)로 만든다.

엔드포인트:
- POST /jobs : 음원·동영상 파일(mp3, wav, m4a, mp4, mov) + 옵션
  - arrangement: "score"(총보) | "duet" | "trio" | "quartet"
  - instrument: "guitar" | "classical"  (편곡일 때만)
  - level: "faithful" | "easy"
  - 10분·50MB 초과는 400으로 거절
  - 응답: { job_id }
- GET /jobs/{job_id} : { status: "uploaded"|"separating"|"transcribing"|"arranging"|"rendering"|"done"|"error", progress(0~100), eta_seconds, error }
- GET /jobs/{job_id}/files/{name} : musicxml, midi, pdf, tab_pdf, gp5 내려받기

처리 순서는 PRD "처리 흐름" 2~9번을 그대로 따르고, 단계가 바뀔 때마다 status를 갱신한다.
작업과 결과 파일은 Modal Volume에 두고, 30일 지난 파일은 지우는 정리 함수를 cron으로 등록한다.
인증은 헤더 `Authorization: Bearer ${TRANSCRIBE_API_TOKEN}` 하나로 하고 토큰은 Modal secret에서 읽는다.
배포(`modal deploy`) 후 curl 예시로 샘플 곡 1개를 끝까지 돌려서 PDF 내려받기까지 확인해줘.
```

완료 기준: curl로 업로드 → 상태 폴링 → PDF 내려받기가 된다. 처리 시간을 기록해 둔다(GPU 목표: 곡당 1분 이내).

### 1-3. Next.js 프로젝트와 기본 레이아웃

```
web/ 에 Next.js(App Router) + TypeScript + Tailwind 프로젝트를 만들어줘.

- 레이아웃: 왼쪽 사이드바 + 가운데 대화창 (Claude/ChatGPT와 같은 방식)
  - 사이드바: "새 변환" 버튼, 변환 기록 목록 자리(지금은 로컬 저장 기반, 빈 상태 문구), 하단에 "오늘 남은 사용량 N회"
  - 대화창: 입력부와 결과 카드가 세로로 쌓이는 구조
  - 모바일(768px 미만)에서는 사이드바가 햄버거 메뉴로 접힘
- 사이트 이름은 "소리악보", 영문 Sori Score. 색·글꼴은 악보 사이트답게 차분하게(흰 바탕, 검정 글자, 포인트 색 하나).
- .env.example 의 NEXT_PUBLIC_* 와 TRANSCRIBE_API_URL/TOKEN 을 읽는 설정만 넣고 아직 API는 호출하지 않는다.
- `npm run dev` 로 화면이 뜨는 것까지 확인.
```

완료 기준: 데스크톱·모바일에서 레이아웃이 깨지지 않고 뜬다.

### 1-4. 업로드 입력부

```
web/ 대화창 입력부를 만들어줘.

- 파일 끌어놓기 + 클릭 선택. 허용: mp3, wav, m4a, mp4, mov. 50MB 초과 또는 10분 초과(브라우저에서 길이 확인)는 올리기 전에 안내 문구로 거절
- 편성 선택: 총보 / 기타 2중주 / 3중주 / 4중주 (라디오 또는 세그먼트 버튼)
- 악기 선택(편곡일 때만 노출): 기타 / 클래식기타
- 난이도: 원곡 충실 / 쉬운 버전
- 요청 문장 입력칸(지금은 저장만, 2·3단계에서 Claude API로 해석)
- "변환 시작" 버튼 → Next.js Route Handler(/api/jobs)를 거쳐 1-2의 POST /jobs 호출. 토큰은 서버에서만 붙인다(브라우저에 노출 금지).
- 성공하면 job_id 를 받아 대화창에 진행 카드를 추가한다(진행 표시는 다음 단계).
```

완료 기준: 샘플 곡을 올리면 job_id가 돌아오고 네트워크 탭에 토큰이 보이지 않는다.

### 1-5. 진행 표시

```
업로드 → 분리 → 음표 변환 → 파트 나누기 → 악보 만들기 5단계 진행 막대를 만들어줘.

- /api/jobs/[id] 를 3초마다 폴링해 status/progress/eta 를 반영
- 단계 이름은 한국어로, 현재 단계는 강조, 예상 남은 시간 표시
- error 면 원인 문구와 "다시 시도" 버튼
- 변환 대기열이 있으면 "앞에 N건 대기 중" 표시(API에 queue_position 이 있으면 사용, 없으면 숨김)
- 새로 고침해도 진행 중인 작업이 사라지지 않도록 job_id 목록을 localStorage에 저장
```

완료 기준: 변환 중 새로 고침해도 진행 카드가 복원되고, 완료 시 결과 카드로 바뀐다.

### 1-6. 결과 카드 — 악보 미리보기와 내려받기

```
변환이 끝났을 때 보여줄 결과 카드를 만들어줘.

- Verovio(verovio npm 패키지, WASM)로 MusicXML을 브라우저에 악보로 그린다. 총보는 전체, 편곡은 파트별 탭(기타1·기타2·…)
- 페이지 넘기기(이전/다음), 폭에 맞춰 다시 그리기
- 내려받기 버튼 4개: MusicXML, MIDI, PDF, TAB PDF (1-2의 /files/{name} 를 Route Handler로 프록시)
- 곡 이름(파일명)과 선택한 편성·난이도를 카드 머리에 표시
- 카드 아래에 후속 요청 입력칸 자리만 만들어 두고 "준비 중" 안내 (3단계)
- 재생기는 2단계이므로 자리만 비워 둔다
```

완료 기준: 샘플 곡 결과가 악보로 보이고 4개 형식 모두 내려받기가 된다.

### 1-7. 로그인 없는 하루 사용량 제한

```
로그인 없이 쓰는 1단계용 하루 사용량 제한을 넣어줘.

- 기준: IP + 브라우저 쿠키(익명 ID) 조합, 하루 [3]회
- 저장은 Vercel KV 또는 Upstash Redis 중 무료 범위가 넉넉한 쪽. 키는 날짜별로 만료
- 초과 시 /api/jobs 가 429와 "내일 다시 시도" 문구를 돌려주고, 사이드바 "오늘 남은 사용량"에 반영
- 3단계에서 구글 로그인 사용자 기준으로 바꿀 수 있게 제한 로직은 lib/quota.ts 한 곳에 모아 둔다
```

완료 기준: 4번째 변환이 거절되고, 다음 날(또는 키 삭제 후) 다시 된다.

### 1-8. 검색 노출 기본 설정

```
PRD "배포·검색 노출" 체크리스트를 web/ 에 구현해줘.

- 메타: 제목 "소리악보 — 음원 악보 변환, 기타 채보·3중주 편곡", 설명 문장, 키워드(음원 악보 변환, 기타 채보, 기타 3중주 편곡, 클래식기타 편곡)
- Open Graph·트위터 카드 이미지(1200×630, 사이트 이름과 한 줄 설명을 넣은 정적 PNG를 생성)
- app/sitemap.ts, app/robots.ts
- 소개 페이지 /about: 사용법 3단계, 지원 악기·형식, 자주 묻는 질문 5개(저작권 안내 포함: "권리가 있는 음원만", 결과 파일 30일 후 삭제)
- JSON-LD(WebApplication) 를 루트 레이아웃에 삽입
- 메타 데이터는 lib/site.ts 한 곳에서 관리
```

완료 기준: `/sitemap.xml`, `/robots.txt`, `/about` 이 열리고 OG 미리보기가 정상으로 보인다.

### 1-9. 배포

```
Vercel과 Modal에 배포하고 서로 연결해줘.

- Modal: `modal deploy` 후 web endpoint 주소 확인, secret에 TRANSCRIBE_API_TOKEN 등록
- Vercel: web/ 를 프로젝트 루트로 연결, 환경변수 TRANSCRIBE_API_URL/TOKEN, KV 설정 등록. 값은 내가 직접 넣을 테니 키 이름과 넣는 위치만 정리해줘
- 배포 주소에서 샘플 곡 1개를 올려 총보 PDF를 내려받는 것까지 확인
- README.md 에 "사용법"과 배포 주소 추가. .env.example 에 새로 생긴 키가 있으면 반영
```

완료 기준(1단계 전체): 공개 주소에서 샘플 곡을 올려 총보 PDF를 내려받을 수 있다.

### 1-10. 검색엔진 등록 (수동)

코드 작업이 아니라 직접 하는 일입니다. 프롬프트 대신 체크리스트로 둡니다.

- [ ] 구글 서치 콘솔에 사이트 등록, 사이트맵 제출
- [ ] 네이버 서치어드바이저에 사이트 등록, 사이트맵 제출
- [ ] 도메인 구입 후 Vercel 연결 (미정)

---

## 2단계 — 정확도·재생

목표: 악보가 있는 곡 3곡에서 기타 일치율(note F1) 80% 이상.

### 2-1. 정확도 측정 도구

```
engine/evaluate.py 를 만들어줘.

- 입력: 채보 결과(MIDI 또는 MusicXML)와 정답 악보(MusicXML 또는 MIDI)
- mir_eval.transcription 으로 note F1(onset 50ms, pitch 반음 허용) 계산, 파트별·전체 출력
- 3곡 세트를 sample/eval/ 에 두고 `python engine/evaluate.py --all` 로 표를 출력(마크다운)
- compare_models.py 와 중복되는 부분은 공통 함수로 뽑아 재사용
```

완료 기준: 현재 파이프라인의 기타 F1 기준값이 3곡 모두 숫자로 나온다.

### 2-2. Guitab + GAPS 합의 채보

```
engine/consensus.py 를 만들어 기타 채보를 두 모델 합의 방식으로 바꿔줘.

- Guitab 결과(.gp5→음표)와 GAPS 결과(MIDI)를 같은 시간 격자에 맞춘다
- 둘 다 잡은 음(피치 같고 onset 차 50ms 이내)은 확정
- 한쪽만 잡은 음은 그 시점 기타 스템의 소리 크기(RMS)와 피치 에너지로 재검증해 통과한 것만 남긴다. 임계값은 인자로
- score.py / ensemble.py 가 합의 결과를 받도록 연결하고, 2-1 evaluate.py 로 전후 F1을 비교해 표로 보여줘
```

완료 기준: 3곡 평균 F1이 합의 전보다 오르고, 80%에 못 미치면 임계값 조정안을 제시한다.

### 2-3. 박자·조성 정리 점검

```
현재 파이프라인에서 Beat This! 박자 결과가 모든 파트(보컬·베이스·드럼)에 공통으로 쓰이는지 확인하고, 아니면 고쳐줘.

- 모든 파트를 같은 박 격자(16분음표)에 퀀타이즈
- 조표·박자표 자동 판단(music21 analyze) 결과를 MusicXML에 반영
- 기타 파트는 실음보다 한 옥타브 높게 기보(높은음자리표 아래 8) 되어 있는지 확인
- 결과 JSON(meta.json)에 tempo, time_signature, key 를 넣어 API 응답에도 포함
```

완료 기준: 3곡의 템포·박자표·조표가 정답과 일치하거나 결과 화면에서 고칠 수 있는 값으로 노출된다.

### 2-4. 파트별 재생기

```
결과 카드에 파트별 재생기를 만들어줘.

- Tone.js + 나일론 기타 SoundFont(보컬·베이스는 적절한 음색). MIDI 파일을 파트별 트랙으로 읽는다(@tonejs/midi)
- 재생·정지, 현재 위치 표시, 파트마다 음소거(M)·단독(S)·음량 슬라이더
- 재생 위치에 맞춰 Verovio 악보의 해당 음표를 강조(verovio의 timemap 사용)
- 모바일에서도 버튼이 눌리는 크기로
```

완료 기준: 3중주 결과에서 기타2만 단독 재생이 되고 악보 강조가 따라간다.

### 2-5. 템포·박자표·조표 수정 후 다시 내보내기

```
결과 카드에 템포·박자표·조표를 바로 고치고 다시 내보내는 기능을 만들어줘.

- 2-3의 meta.json 값을 초기값으로 보여주고 수정 가능
- 수정 후 "다시 내보내기" → API POST /jobs/{id}/rerender (분리·채보는 다시 하지 않고 score/ensemble 단계부터)
- 완료되면 미리보기·내려받기·재생기가 새 파일로 갈아타기
```

완료 기준: 조표를 바꾸면 PDF와 미리보기에 즉시 반영된다.

---

## 3단계 — 계정·편곡 품질

목표: 지인 5명 이상이 설명 없이 변환·내려받기까지 마침.

### 3-1. 구글 로그인 (Supabase)

```
Supabase 구글 로그인을 붙여줘.

- @supabase/ssr 로 서버·클라이언트 세션 처리, 사이드바 하단에 로그인 버튼 / 프로필·로그아웃
- 로그인 없이도 기존 1단계 흐름은 그대로 쓸 수 있어야 한다(익명 제한 유지)
- 로그인 사용자는 하루 [10]회로 제한. lib/quota.ts 에서 익명/로그인 기준을 나눈다
- .env.example 의 Supabase 키 3개 사용. RLS는 기본 켜 둔다
```

### 3-2. 변환 기록과 파일 보관

```
변환 기록을 Supabase에 저장하고 사이드바에 보여줘.

- 테이블 jobs(id, user_id, title, arrangement, instrument, level, status, created_at, files jsonb)
- 결과 파일은 Modal Volume에서 Supabase Storage로 복사(또는 서명 URL로 직접 접근) — 비용이 낮은 쪽을 선택하고 이유를 설명
- 사이드바: 곡 이름·날짜 목록, 클릭하면 결과 카드 복원, 이름 바꾸기·삭제
- 30일 지난 파일 자동 삭제(Supabase cron 또는 Modal cron 중 한 곳으로 통일)
- 익명 사용자의 localStorage 기록은 로그인 시 계정으로 이어 붙이기
```

### 3-3. Claude API — 요청 문장 해석

```
결과 카드 아래 후속 요청 입력칸을 Claude API로 연결해줘.

- Route Handler /api/interpret: 사용자 문장 + 현재 악보 요약(마디 수, 파트 목록, 조·박자)을 보내 작업 명령 JSON으로 변환
  - 예: "9~12마디 기타2를 대선율로 바꿔줘" → { action: "countermelody", part: "guitar2", measures: [9,12] }
  - 지원 action: countermelody, move_notes, change_key, change_tempo, explain. 그 외는 "지원하지 않는 요청"으로 응답
- 도구 호출(tool use)로 JSON 스키마를 강제하고, 모델은 비용이 낮은 모델로 시작
- API 키는 서버 환경변수만. 사용자별 하루 호출 횟수 제한(lib/quota.ts 에 항목 추가)
- MusicXML 전체를 보내지 않고 마디별 음표 목록(JSON)으로 줄여 보낸다. 변환 함수는 engine/ 또는 web/lib 에 두고 토큰 수를 로그로 남긴다
```

### 3-4. Claude API — 대선율 후보 생성

```
3-3의 countermelody 명령을 실제로 처리해줘.

- 해당 마디의 멜로디·화성(마디별 음표 JSON)을 보내 4마디 단위로 대선율 2~3안을 받는다
- 받은 안을 engine/playability.py 규칙(음역, 프렛 폭, 동시 발음 수)으로 검사해 통과한 것만 남긴다
- 화면: 후보 카드 2~3개를 미리보기+재생으로 비교, 하나를 고르면 해당 마디를 교체하고 2-5의 rerender 로 다시 내보내기
- 통과한 안이 없으면 "조건에 맞는 안을 찾지 못했습니다"와 다시 시도 버튼
```

### 3-5. 음표 파트 이동

```
결과 카드에서 음표를 다른 파트로 옮기는 기능을 만들어줘.

- Verovio 악보에서 음표 클릭(복수 선택 가능) → 팝업 "기타1로 이동 / 기타2로 이동 / …"
- 선택한 음표 id를 서버로 보내 MusicXML을 수정(music21)하고 rerender
- 되돌리기 1단계 지원
- 3-3의 move_notes 명령("5마디 가장 높은 음을 기타1로")도 같은 처리 함수를 쓰도록 연결
```

### 3-6. 결과 설명

```
변환이 끝나면 결과 카드 상단에 Claude API로 만든 짧은 설명을 붙여줘.

- 내용: 편곡 의도(멜로디·반주·베이스 배치), 어려운 운지 구간(playability.py 결과 기반) 안내, 2~4문장
- 입력은 playability 결과와 마디별 요약 JSON만. 음표 전체는 보내지 않는다
- 실패하거나 한도 초과면 설명 없이 결과만 보여준다(막히지 않게)
```

### 3-7. 사용자 테스트

코드가 아니라 직접 하는 일입니다.

- [ ] 지인 5명에게 주소만 보내고 설명 없이 변환·내려받기 요청
- [ ] 막힌 지점·질문을 기록해 `docs/feedback.md` 에 정리
- [ ] 정리된 내용으로 다음 단계 프롬프트 수정

---

## 4단계 이후 (초안만)

- 분석 기록: 악기·기능·내려받기 형식별 사용량 집계(Vercel Analytics 또는 Supabase 테이블)
- 유튜브 링크 입력, 마이크 녹음, 템포 조절·구간 반복, 기타 외 악기 편곡, 유료화
