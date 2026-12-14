# 회원 기능 켜기 (Supabase · 카카오 · 구글)

코드는 다 들어가 있다. 아래 값을 넣기 전까지 사이트는 **예전처럼**(로그인 없이, 하루 횟수 제한) 동작한다.
넣으면: 비회원 = 맛보기(악보 앞 8마디, 재생·내려받기 없음, 기기·IP당 하루 1곡) / 회원 = 가입 시 2곡 전체 악보.

## 1. Supabase 프로젝트 (5분)
1. https://supabase.com 가입 → **New project** (이름 `sori-score`, 지역 **Northeast Asia (Seoul)**, 무료 등급).
2. **SQL Editor** → `supabase/migrations/20261214000000_accounts.sql` 내용을 붙여 넣고 Run.
3. 같은 곳에서 관리자 이메일 등록 (구글·카카오 로그인에 쓰는 이메일):
   ```sql
   insert into public.admin_emails values ('내이메일@gmail.com');
   ```
4. **Project Settings → API Keys**: `Project URL` 과 **Publishable key** (`sb_publishable_…`) 를 복사.
   비밀 키(secret / service_role)는 필요 없다.

## 2. Vercel 환경 변수
Vercel → sori-score → Settings → Environment Variables (Production·Preview 모두):
```
NEXT_PUBLIC_SUPABASE_URL=https://<프로젝트>.supabase.co
NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY=sb_publishable_…
```
넣은 뒤 다시 배포해야 반영된다 (`NEXT_PUBLIC_` 값은 빌드 때 들어감).

## 3. 로그인 주소 허용 (Supabase → Authentication → URL Configuration)
- Site URL: `https://soriscore.com`
- Redirect URLs: `https://soriscore.com/**`, `https://sori-score-sooty.vercel.app/**`, `http://localhost:3000/**`

## 4. 구글 로그인
1. https://console.cloud.google.com → 프로젝트 만들기 → **APIs & Services → OAuth consent screen**
   (External, 앱 이름 "소리악보", 지원 이메일) → **Credentials → Create OAuth client ID** (Web application).
2. Authorized redirect URI: `https://<프로젝트>.supabase.co/auth/v1/callback`
3. 나온 Client ID / Secret 을 Supabase → Authentication → Sign In / Providers → **Google** 에 넣고 켜기.

## 5. 카카오 로그인
1. https://developers.kakao.com → 내 애플리케이션 → 앱 만들기 ("소리악보").
2. **앱 키 → REST API 키** = Client ID. **보안 → Client Secret** 생성·사용함 = Client Secret.
3. **카카오 로그인** 켜기 → Redirect URI: `https://<프로젝트>.supabase.co/auth/v1/callback`
4. **동의항목**: 닉네임·프로필 사진(필수), 카카오계정(이메일)(선택 — 이메일은 비즈 앱 전환 후 필수 가능).
5. **플랫폼 → Web** 사이트 도메인: `https://soriscore.com`
6. Supabase → Providers → **Kakao** 에 REST API 키 / Client Secret 넣고 켜기.

## 확인
- soriscore.com 왼쪽 아래 "카카오로 시작하기" → 가입 → "남은 변환 2곡"
- 관리자 이메일로 로그인하면 사이드바에 "관리 화면" 링크 → `/admin` 에서 회원 수·가입 추이·변환 수, 회원별 곡 수 ±1

## 로컬 개발
Docker Desktop 실행 후 저장소 루트에서 `npx supabase start` → 출력된 URL·Publishable key 를 `web/.env.local` 에.
로컬에서는 구글·카카오 대신 이메일 가입으로 시험한다 (`scratchpad` 시험 스크립트 참고).
