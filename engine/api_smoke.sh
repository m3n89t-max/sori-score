#!/usr/bin/env bash
# 변환 API 끝까지 점검: 업로드 → 상태 폴링 → 결과 파일 내려받기
#   bash engine/api_smoke.sh "sample/곡.wav" [score|duet|trio|quartet] [easy|faithful]
# .env 의 TRANSCRIBE_API_URL / TRANSCRIBE_API_TOKEN 을 쓴다.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; source .env; set +a

SRC="${1:?음원 파일 경로}"; ARR="${2:-score}"; LEVEL="${3:-easy}"
AUTH="Authorization: Bearer $TRANSCRIBE_API_TOKEN"
URL="${TRANSCRIBE_API_URL%/}"

echo "== health"; curl -sS "$URL/health"; echo
echo "== POST /jobs"
RESP=$(curl -sS -X POST "$URL/jobs" -H "$AUTH" -F "file=@$SRC" -F "arrangement=$ARR" -F "level=$LEVEL")
echo "$RESP"
JOB=$(echo "$RESP" | sed -n 's/.*"job_id":"\([^"]*\)".*/\1/p')
[ -n "$JOB" ] || { echo "job_id 없음"; exit 1; }

echo "== GET /jobs/$JOB (폴링)"
while :; do
  ST=$(curl -sS "$URL/jobs/$JOB" -H "$AUTH")
  STATUS=$(echo "$ST" | sed -n 's/.*"status":"\([^"]*\)".*/\1/p')
  PROG=$(echo "$ST" | sed -n 's/.*"progress":\([0-9]*\).*/\1/p')
  ETA=$(echo "$ST" | sed -n 's/.*"eta_seconds":\([0-9]*\).*/\1/p')
  printf '\r  %-14s %3s%%  남은 예상 %4ss   ' "$STATUS" "${PROG:-0}" "${ETA:-?}"
  case "$STATUS" in done|error) echo; break;; esac
  sleep 3
done
echo "$ST" | head -c 1500; echo
[ "$STATUS" = done ] || exit 1

OUT="out/api_$JOB"; mkdir -p "$OUT"
echo "== 내려받기 → $OUT"
for NAME in musicxml midi pdf tab_pdf gp5; do
  CODE=$(curl -sS -o "$OUT/$NAME.bin" -w '%{http_code}' "$URL/jobs/$JOB/files/$NAME" -H "$AUTH")
  echo "  $NAME: HTTP $CODE, $(wc -c < "$OUT/$NAME.bin") bytes"
done
head -c 8 "$OUT/pdf.bin"; echo
