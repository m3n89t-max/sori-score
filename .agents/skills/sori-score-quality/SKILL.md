---
name: sori-score-quality
description: Evaluate and improve Sori Score audio transcription and notation quality. Use when diagnosing incorrect pitch, timing, missing notes, transcription regressions, or score generation in this repository.
---

# 소리악보 채보 품질 검증

## 시작하기

- 먼저 저장소의 `CLAUDE.md`, `docs/BENCH.md`, `docs/QUALITY.md`와 관련 엔진 코드를 확인한다. 저장소의 최신 지침과 사용자 요청이 이 문서보다 우선한다.
- 실제 사용할 수 있는 사용자의 음원과 채보 결과, 신뢰할 만한 기준 악보가 있는지 확인한다. 없는 자료나 과거 기록을 이번 실측 결과로 제시하지 않는다.
- 음원, 악보, 모델 가중치, 자격 증명과 작업 접근 키를 Git에 추가하거나 로그에 출력하지 않는다. Modal 데이터는 접근 권한이 확인된 범위에서만 읽고 원본을 보존한다.

## 비교와 수정

1. 문제를 곡과 마디, 파트, 음높이 또는 박자 등 재현 가능한 단위로 좁힌다. 가능하면 사용자가 제공한 원음과 결과를 직접 비교한다.
2. 기준 악보가 있으면 정렬 방법과 채점 기준을 확인하고 음높이·시작 시각·길이·누락/추가 음을 비교한다. 기준이 없으면 원음 비교의 한계를 밝히고 추정치를 확정된 정답이나 정확도로 표현하지 않는다.
3. 원인을 채보, 박자 추정, 성부 분리, 기보와 편곡 중 해당 단계로 좁혀 수정한다. 테스트 자료에만 맞추는 변경을 피한다.
4. 가능한 경우 수정 전후에 같은 자료로 `python engine/bench.py`를 실행한다. 큰 엔진 변경은 접근과 비용이 허용될 때 `--full`도 확인한다. 자료나 서비스가 없어 실행하지 못하면 그 사실을 명시한다.
5. 바뀐 동작, 전후 측정값과 검증 범위, 남은 한계를 보고한다. 검증 없이 운영 배포를 성공한 것으로 말하지 않는다.
