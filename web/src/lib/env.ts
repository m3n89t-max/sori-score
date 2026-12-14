import "server-only";

/**
 * 서버 전용 환경변수. 브라우저 번들에 절대 들어가지 않는다 ("server-only" import 가 보장).
 * 값은 web/.env.local (로컬) 또는 Vercel 환경변수에서 읽는다. 키 목록은 저장소 루트 .env.example.
 */
function required(name: string): string {
  const v = process.env[name];
  if (!v) throw new Error(`환경변수 ${name} 가 설정되지 않았습니다 (web/.env.local 또는 Vercel 환경변수)`);
  return v;
}

export const serverEnv = {
  /** Modal 변환 서버 주소 (예: https://xxx--sori-score-api.us-east.modal.run) */
  get transcribeApiUrl() {
    return required("TRANSCRIBE_API_URL").replace(/\/$/, "");
  },
  /** 변환 서버 Bearer 토큰 — Route Handler 에서만 붙인다 */
  get transcribeApiToken() {
    return required("TRANSCRIBE_API_TOKEN");
  },
};
