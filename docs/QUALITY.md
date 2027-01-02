# 품질 목표와 모자란 곳 기록

목표 (사용자 지시 2026-12-22): **같은 곡에서 송스크립션 품질의 90% 이상, 그보다 위가 목표.** 음만이 아니라 화음(코드, 반주가 코드를 채우는지)과 곡의 분위기(사람이 적는 빠르기·마디 수, 음 밀도·음역·음 길이)까지.

## 재는 법

1. **정답이 있는 곡 (기준)**: `sample/bench/<곡>/` 에 송스크립션에서 받은 악보(`songscription.mxl` 등)를 두고 meta.json 에 `"rivals": {"songscription": "songscription.mxl"}`.
   `python engine/bench.py` 가 우리 총보(원곡 충실)와 그 악보를 **같은 길**로 채점한다: 악보 → `sheet_import.build` → 원음 크로마에 박 짝짓기(`bench.sheet_rival`, merge.warp) → 같은 정답 채점. 항목마다 `우리/송스크립션 = %`, 90% 미만은 ✗. history.jsonl 에 `rivals`·`short` 로 남는다.
   - 자기 시험: 우리 총보를 견줄 악보로 넣으면 애심 코드 98.0/98.0·마디선 94.9/94.9 (100%) — 박 맞춤이 공정하다는 확인.
   - 송스크립션에 bench 곡을 넣는 일은 사용자 계정·크레딧이 필요하다 (사용자가 받아 올려 줌).
2. **정답이 없는 곡 (진단)**: `python engine/score_compare.py 우리.musicxml 송스크립션.mxl [--json 결과.json]`.
   빠르기·마디 수(두 배로 적었는지), 끝까지(구간마다 음 수, 절반 아래 구간), 음 일치(구간마다 시각 다시 맞춘 F1·정밀·재현), 코드 일치, 화음 채움, 분위기.
   견줄 악보는 정답이 아니다 — 많이 닮았다고 맞는 것은 아니고, 저쪽에 있는데 우리에게 없는 것을 찾는 데 쓴다.

## 지켜야 할 것

- 송스크립션 결과물을 **모델 학습·정답 자료로 쓰지 않는다** (약관: 결과물은 개인·비상업 사용, AI 모델 학습·개발 금지로 보임 — playanything.com/terms 2026-06-18판 8.5(d)·10.9). 견주기는 우리 엔진이 어디가 모자란지 보는 데만.
- 고칠 때는 CLAUDE.md "음악으로 해석" 규칙대로: 소리·음표·되풀이 근거가 있을 때만, 없는 음을 지어내지 않는다.
- 고친 뒤 bench 로 확인하고, 아래 기록에 전후 숫자를 적는다.

## 기록

### 2026-12-22 '살아있다는 느낌' (어쿠스틱, 기타 한 대) — 정답 없음, score_compare

| 항목 | 우리 | 송스크립션 | 메모 |
|---|---|---|---|
| 빠르기·마디 | ♩=134, 148마디 | ♩=65, 72마디 | **두 배로 적음** — 드럼 없는 느린 곡 |
| 마지막 음 | 259.7초 | 257.6초 | 끝까지 채보함 |
| 음 수 | 1201 | 1886 | 반주 음을 덜 적음 |
| 음 일치 F1 | 47.9 (정밀 61.6, 재현 39.2) | — | 음이름 F1 57.0 |
| 코드 일치 | 81.7% | — | |
| 화음 채움 | 88.3% | — | 저쪽이 울린 코드 구성음 대비 |
| 분위기 닮음 | 84.7 | — | 초당 음 4.65 vs 7.32 (밀도가 낮음) |

음이 절반도 안 되는 구간: 135초~, 195초~, 225초~ (노래가 크게 들어온 뒤 기타 반주를 놓침).
화면: '기타 한 대'가 두 보표(멜로디·반주 기타)로 나옴 → 9b672f7 에서 한 보표 두 성부로 고침.

**할 일 (중요한 순서)**
1. ~~드럼 없는 느린 곡을 두 배 빠르기로 적는 것~~ → 고침 (2026-12-22, `rhythm.sung_slow`·`RETRIGGER_SEC`): ♩=67·74마디(송스크립션 65·72), 음 일치 F1 50.4→53.4, 음이름 57.6→60.4, 분위기 75.9→79.2 (같은 '기타 한 대' 편곡으로 견줌). 정답 bench 그대로, 완성 총보 기타(adeline·maria) 그대로.
2. 노래와 겹치는 구간의 기타 반주 놓침 (재현 39%) — 밀도 4.65 → 7 가까이.
3. 끝 25초 음 부족.

(DTW 로 두 악보를 맞추는 새 방식으로 다시 재면 고친 뒤: 음 일치 F1 45.8, 맨 위 선율 30.0, 베이스 31.3, 코드 73.7%, 박자표 100% 같음. 위 숫자들은 옛 방식 — 방식이 달라 서로 견주지 말 것.)

**낮은 소리 고침 (2026-12-23, `low_string.py`)** — 같은 음원, 서버에서 처음부터 채보. 정답 악보가 없어 모두 추정치.

| | 고치기 전 | 고친 뒤 | 송스크립션 |
|---|---|---|---|
| 원음과 음 성분 닮음 | 0.759 | 0.801 | 0.770 |
| 원음 음 시작 중 악보에 있음 (직접 잼, ±70ms) | 74.3 | 77.0 | — |
| 원음의 낮은 음(D3 아래, Basic Pitch)이 악보에서 울림 | 57.6 | 69.8 | — |
| 코드 첫 박의 맨 아래 음 = 코드 베이스 | 74/108 | 94/113 | — |
| 코드 일치 (송스크립션 대비) | 79.6 | 82.3 | — |
| 파트 | 보컬·기타 | 보컬·기타·베이스 | 기타 |

- score_compare 의 음 시작 F1 은 49.0→44.0 으로 떨어져 보이지만 DTW 로 시각을 옮긴 탓 — 박 시각으로 바로 재면 올랐다.
- **남은 것**: E2 아래 음은 절반만 적힘(Basic Pitch 가 원음에서 들은 73음 중 52%), 노래 음높이 80~88%, 2마디 뒤쪽 코드 C(F 로 보임), '기타 한 대' 편성은 칠 수 있음 93.8%.

### 2026-12-26 'Sevilla' 다시 — 음 빠짐·못갖춘마디·박자표 (engine/solo.py)

기준: 기타 편곡판 공개 MIDI(classicalmidi.co.uk 110.mid, 3/4, 채점에만 씀)를 원음에 맞춤. 연주자의 편곡이 조금 달라 100% 는 나올 수 없다.

| 완성 악보 (±0.15초) | 전 | 후 |
|---|---|---|
| 음 수 | 1838 | 2081 |
| 재현 | 71.1 | **81.7** |
| 정밀 | 79.8 | 80.7 |
| 박자표 | 4/4 (3/4 와 7번 오감), 못갖춘마디 | 3/4, 첫 박부터 |

다른 기타 독주 재현(±0.1초): O Holy Night 70.7→71.3, 아드린느 92.0→92.2, Maria 77.4 그대로. bench 떨어진 항목 없음.
- 원인: 악기 분리로 샌 음, 레로 내린 6번 줄(D2)을 통째로 버림, 표준 조율로 못 잡는 화음에서 음을 덜어 냄, 굴려 친 화음이 흩어짐.
- 방법: 기타 한 대뿐인 곡은 원음 그대로 듣기(문턱 0.5), 굴려 친 화음 모으기, 조율 알아내기, 3박·4박으로 읽어 보고 마디선 고르기.
  다섯 번 듣기·문턱 더 낮추기는 헛음이 더 늘어 안 씀.
- **남은 것**: 느린 가운데 부분(2:20~4:00, 자유로운 빠르기)은 마디선이 절반쯤만 맞음, 빈 마디 몇 개가 끼고 B♭ 을 A♯ 으로 적은 곳이 있음.

### 2026-12-22 'Sevilla' (Albéniz, 클래식기타 독주, Adam del Monte) — 정답 없음, score_compare (원음 없이 두 악보만)

사용자 판단: 송스크립션 악보가 원곡의 90% 이상.

| 항목 | 우리 | 송스크립션 | 메모 |
|---|---|---|---|
| 박자표 | 4/4 시작, 4/4↔3/4 를 자주 오감 | 2/4 시작, 29마디부터 거의 3/4 | 세비야나스 = 3/4. **우리 박자 판단이 틀림** |
| 빠르기 | ♩=117 하나 | ♩=120 + 곡 중간 빠르기 바뀜 12곳(240·143 등) | 루바토·빠르기 바뀜을 못 적음 |
| 마디 수 | 147 | 203 | |
| 음 수 | 1825 | 2075 | 우리 음 길이 중앙값 0.13초 대 0.25초 (짧게 끊어 적음) |
| 음 일치 F1 | 24.7 | — | 45초 이후 시각이 점점 어긋나 믿기 어려움 (원음에 맞춰 다시 잴 것) |
| 코드 일치 | 49.5% | — | |
| 화음 채움 | 67.9% | — | |

**다시 잼 (score_compare 를 두 악보끼리 DTW 로 맞추게 고친 뒤, 원음 없이)**: 시각이 어긋나던 탓에 F1 24.7 로 보였던 것이 실제로는
음 일치 F1 68.0 (정밀 72.8, 재현 63.8), 음이름 70.2, 맨 위 선율 56.5, 베이스(맨 아래 음) 43.0, 코드 65.0%, 화음 채움 96.4%, 박자표 같은 시간 42%.
- 송스크립션도 2/4·3/4·4/4 를 오간다 — 어느 쪽 박자표가 맞는지는 정답 악보가 있어야 판단할 수 있다.
- **음 길이**: 구간 대부분에서 우리 음 길이 중앙값 0.13초 대 0.25초. 음 밀도는 비슷한데(초당 약 10음) 송스크립션은 베이스·선율을
  따로 울리게 적고(성부), 우리는 다음 음이 나오면 모두 끊는다(`rhythm.clean_strums` 가 한 순간 음을 한 덩어리로 보고 다음 덩어리까지만 울림).
  클래식기타 악보는 베이스를 길게 잡고 위 성부가 움직이게 적는다 → 베이스 F1 43 이 가장 낮은 것과 이어진다.

**원음에 맞춰 다시 잼 (`--audio`, 두 악보를 각각 원음 시각에 DTW 로 맞춤)**

| | 우리 | 송스크립션 |
|---|---|---|
| 원음과 음 성분 닮음 | 0.723 | **0.787** |
| 원음 음 시작과 맞음 F1 | **73.5** (정밀 68.9, 재현 78.8) | 67.7 (64.2, 71.7) |

두 악보끼리: 음 일치 F1 68.5, 맨 위 선율 65.8, 베이스 55.5, 코드 67.4%.
- 음 시작 시각은 우리가 원음에 더 잘 맞는다. 송스크립션이 나은 것은 **어떤 음이 울리고 있는지**(음 성분).
- 시험: 우리 베이스(같은 순간 맨 아래 음, E3 아래)를 다음 베이스 음까지 울리게(2초까지)만 해도 원음 닮음 0.723 → 0.763, 모든 음 최소 0.25초면 0.770.
  → 원인은 음을 못 들은 것보다 **적는 방식**(다음 음이 나오면 다 끊음)이 크다.

**할 일**: ① ~~기타 독주의 성부 나누기~~ → 고침 (2026-12-22, `rhythm.fretted_voices`: 노래 없는 기타 독주 '기타 한 대'·총보 기타 보표를 위 = 선율+안쪽 음, 아래 = 다음 베이스까지 울리는 베이스). 정답 곡 완성 악보의 원음 닮음 adeline 0.783→0.824(총보 0.786→0.844), maria 0.848→0.859, 정답 음 점수는 그대로(85.9→85.6, 72.4=). Sevilla 는 사용자가 다시 채보한 뒤 잴 것 ② 박자표(정답 악보가 있어야 판단)(bench.sheet_rival 방식) → 3/4 판단(`rhythm.detect_meters`·박 추적), 빠르기 바뀜, 음 길이.

### 2026-12-22 '꿈꾸던 어른이 되었나요' (파바로티 AI 커버, 이탈리아어, 노래 + 관현악 반주) — 정답 없음, score_compare --audio

| | 소리악보 | 송스크립션 |
|---|---|---|
| 빠르기 / 마디 | ♩=72, 60마디 | ♩=144, 115마디 |
| 파트 | 보컬·피아노(큰보표)·베이스 | 합창·첼로·현악 둘·어쿠스틱기타·피아노·신스·베이스기타 |
| 원음과 음 성분 닮음 | 0.813 | 0.808 |
| 원음 음 시작 F1 (정밀/재현) | 43.1 (41.3/45.1) | 47.3 (49.7/45.1) |

- 두 악보끼리: 코드 88.7%, 화음 채움 100%, 분위기 81.9, 베이스 파트끼리 36/38(높이/음이름) — 화음·베이스는 가깝다.
- 빠르기 72 대 144 는 `rhythm.sung_slow` 규칙대로(노래가 박 안 네 자리에 고르게) 72 가 발라드의 관례 — 그대로 둠.
- **보컬이 한 옥타브 높게 적혀 소리 났다**: 남자 노래를 높은음자리표에 맞추려고 `melody_shift` 가 +12 올린 높이를 그대로 MusicXML·MIDI 에 씀 (평균 D5, 송스크립션 합창 C#4 — 같은 높이 F1 0.4, 한 옥타브 내리면 48.9).
  → 고침: `score.sound_octave_lower` — 보표를 높은음자리표 아래 8(Treble8vb, 테너 적는 법)로 바꾸고 음은 실음. 악보에 보이는 자리는 그대로. 편집 좌표(parts.json)는 적힌 높이 그대로 두고 `sounding: {"melody": -12}` 로 화면 비교 듣기만 내림. 다시 잰 보컬 vs 합창 같은 높이 F1 0.4 → 22.5 ('살아있다는 느낌' 보컬도 평균 67→55).
- 송스크립션이 나은 곳: 반주를 악기별(현악·합창·기타·신스)로 나눔. 우리는 노래 아래 소리를 피아노 한 파트로 모음 → **할 일**: 노래 곡의 관현악 반주 악기 나누기 (YourMT3+ 의 악기 표시를 그대로 살리는 쪽부터).

## 2026-12-23 '가을의 전설' — 26마디부터 마디선이 어긋남 (사용자 지적)

- 원인: 곡이 3/4(0~92초) → 4/4(94~210초) → 3/4 → 4/4 → 3/4 로 길게 바뀌는데, `detect_meters` 는 원래 4/4 마디선으로 정확히 돌아오는 구간만 찾아 37.6초부터 마디선이 화음과 어긋났다. 175~200초는 4박인데 3/4 로 적힘. 박 추적도 악구 끝에서 박을 더 넣거나 하나 놓침.
- 고침: `engine/barlines.py`(화음·베이스로 마디 나눔), 편곡기들이 바뀌는 마디를 따르게(`R.per_meter`, GP5), 새 코드 음이 마디선 16분 앞에 적힌 것 정리(`cleanup.onto_barline`), 끝 쉼표가 마지막 음과 겹쳐 마디가 넘치던 것(`score.build_part`).
- 처음부터 다시 채보, 전 → 후. 코드 바뀜이 마디 첫 박: 37~92초 96→100%, 92~175초 81→82%, 175~200초 70→100%, 200초~ 90→98%. 긴 베이스가 첫 박: 60→83, 47→85, 33→100, 60→83%.
- 편성 7 × 난이도 4 모든 마디 길이 맞음. 합주 정답 5곡은 헛바꿈 없음 (3곡의 가짜 2/4 구간 중 2곡 사라짐, 베토벤은 남음).
- 남은 것: 130~166초는 화음이 드물어 마디선 근거가 약함. 정답 악보가 없어 첫 박은 화음·베이스로만 확인.

### 2026-12-23 '가을의 전설' — 악기가 뭉뚱그려짐 (사용자 지적)

- 사용자: 22마디까지 피아노 독주, 23마디부터 오케스트라. 바이올린과 다른 악기 채보가 잘 안 됨.
- 모델은 이미 알고 있었다: 0~40초는 전부 피아노(183음), 40초부터 현악기, 280초부터 피아노가 다시 함께, 목관 140·210~250·270초. 엔진이 악기 표시를 버리고 '멜로디(현악기) + 합주'로 적었다 → `orchestra.py` 로 악기대로 보표를 나눔.
- 남은 것: ① 모델은 현악기 안의 악기를 못 가린다 ② 오케스트라 구간에서 들은 음 자체가 적다(한 번 들으면 1692음, 다섯 번 중 세 번 이상 들린 음 1256, 악보 1093). **할 일**: 현악 구간의 음을 더 듣는 방법(정답 있는 합주 5곡으로 재기).

## 2026-12-24 '꿈꾸던 어른' 6카포 반주 영상 — 베이스·드럼만 적히고 재생이 거의 안 들림 (사용자 지적)

- 원인: 소리 에너지의 91%가 250Hz 아래(베이스). 기타 3%·other 6% 로 재어 '안 들림' → 노래·기타 0음. 46~92Hz 베이스는 휴대폰 스피커에서 거의 안 들린다.
- 고침: `pipeline.hear_past_bass`(150Hz 위로 다시 잼), 박은 원음 전체에서, `rhythm.has_backbeat` 완화. 결과: 멜로디 269·기타 1555·베이스 257·드럼 470음, ♩=71.
- 영상 악보(C키로 적힘, 6반음 차)와 견줌: 코드 눈으로 읽은 17마디 중 15 같음(E7 을 Em 으로 2번), 기타 음이름 재현 70%, 멜로디 41%(0.3박 안; 견준 악보도 자동으로 읽은 것이라 틀린 박이 섞임).
- 영상 속 악보 그대로: 음 길이 오류로 통째로 버리던 것, 같은 줄이 세 번 들어가던 것, 카포로 조가 달라 드럼·베이스를 못 합치던 것 고침.
- **할 일**: 멜로디 정확도, 영상 악보의 16분 셋잇단 박자(63마디 중 46마디 어긋남), 딸림화음 3음(E7/Em).

### 2026-12-24 'O Holy Night' (핑거스타일 기타 독주, 카포 2) — 정답: 영상 속 TAB 을 옮긴 321음 (`sample/holy/`)

| 항목 | 고치기 전 | 고친 뒤 |
|---|---|---|
| 박자표·빠르기 (영상 12/8 ♩.=70) | 4/4 ♩=140 | 6/8 ♩.=70 |
| 음 F1 (재현·정확) | 94.2 (94.4·94.1) | 94.9 (95.0·94.7) |
| 영상 마디 첫 박이 우리 첫 박 | 29/29 | 29/29 |
| 이음줄 (영상 6곳) | 맞음 0·잘못 5 | 맞음 1·잘못 2 |

- 이음줄 규칙(`legato.decide`)을 조여 '살아있다는 느낌' 3마디(사용자가 확인한 맞는 자리)가 빠지게 됐다 — 잘못 찾은 것과 구분할 근거가 없음.
- **남은 것**: 이음줄·주법 자동 찾기(지금은 손으로 넣기), 코드 정답과 견주기는 아직 안 함.

### 2026-12-24 '말할 수 없는 비밀 Secret' (피아노 튜토리얼 영상) — 정답: 떨어지는 막대에서 읽은 913음 (`sample/secret2/`)

| 완성 악보 | 고치기 전 | 고친 뒤 |
|---|---|---|
| 음 F1 (재현·정확) | 91.7 (94.3·89.2) | 94.5 (97.4·91.8) |
| 코드에 맞춰 바꿔 적은 음 | 37 (맞게 고친 것 0) | 0 |
| 39~42마디 박자표 (영상 3/4) | 4/4 | 3/4 |
| 마디 수 (영상 45) | 45 (끝에 빈 마디 하나) | 45 |

- "더한 음"의 대부분은 70~76초의 되풀이 화음: 막대가 붙어 정답 읽기가 한 음으로 센 것이라 실제 정확도는 더 높다.
- **남은 것**: 18마디 지나가는 코드 이름(Cm/D#), 일부 화음의 굴려 치기 표시(없는 낮은 음 하나가 더해진 곳).

### 2026-12-24 '벼랑 위의 포뇨' (관현악) — 송스크립션 비교, 정답 있는 관현악 12곡 새로 만듦 (`sample/ponyo/`)

정답 악보가 없는 곡이라 Lakh MIDI 의 관현악 편성 12곡을 소리로 내어(정답 음을 앎) 단계마다 쟀다. **완성 총보** 음 F1:

| | 고치기 전 | 고친 뒤 |
|---|---|---|
| 큰 관현악 12곡 (재현·정확) | 49.8 (36.6·80.9) | 66.7 (59.1·77.2) |
| 작은 합주 5곡 | 78.3 (71.3·87.4) | 86.5 (85.1·88.1) |
| 포뇨: 송스크립션과 음 일치 F1 | 45.0 | 51.8 |
| 포뇨: 빠르기 (원음 118) | 117 | 118 (송스크립션 120) |

- 여러 악기가 함께 낸 같은 음은 다섯 번 듣기의 표가 둘로 갈려 통째로 빠졌다(버그) → `verify._once`, 두 표부터 남김.
- −1·−2 반음 낮춰 듣기는 음을 적게 듣는다 → 1초 밀어 듣기·¼반음 올려 듣기 (`verify.ENSEMBLE`, 합주곡만).
- 정리 단계가 진짜 음을 지웠다: 겹침이라 지운 음의 87~94%, 합친 되풀이 음의 78%가 진짜. 코드에 맞춰 옮긴 음도 틀림 → 합주곡 원곡 충실은 들은 그대로.
- 같은 음을 함께 낸 악기는 보표마다 적고, 타악기 보표를 만든다(시작 78%·종류 67% 맞음, 드럼 없는 4곡 헛타격 0~3).
- **재는 법 주의**: 원음에 그 높이 소리가 있는지(CQT)만 보면 틀린 음도 배음 때문에 77%가 맞다고 나온다. 정답 곡에서는 35%였다.
- **남은 것**: 악기 구분은 무리 넷까지(송스크립션은 13파트), 선율·베이스 일치 낮음, 합주 피아노 보표의 칠 수 있는 자리 98→94%.

### 2026-12-24 'Hotel California' 어쿠스틱 라이브 — 송스크립션 비교 (`sample/hotel/`, 운영 판 악보)

악기를 나눈 소리에서 모델 없이 잰 높이(pYIN)와 비교, 우리 / 송스크립션: 노래 63 / 55%(노래가 합창·색소폰·호른으로 흩어짐), 베이스 79 / 57%,
기타 음 시작 F1 64.8 / 59.9, 기타 음 성분 0.715 / 0.651, 빠르기(원음 75·150) 75 / 144(첫 부분 96·160·72·131·240), 드럼 435 / 1964타(소리의 타격 1057).
- 2026-12-25 고침: 드럼 435 → 2177타(정답 있는 밴드 16곡 F 62.9 → 84.2: 킥 74→95, 스네어 73→77, 하이햇 42→80), 헛보컬 525음 중 45음 뺌.
- **남은 것**: 끝 환호(7분 10초~)에 헛타격 40개쯤.

### 2026-12-25 '현악 4중주 캐롤 메들리' (악보가 보이는 영상) — 정답: 영상 악보에서 옮긴 145마디 × 4성부 (`sample/carol/`)

| 완성 악보 | 고치기 전 | 고친 뒤 | 영상 |
|---|---|---|---|
| 보표 | 선율·화음·저음 + 없는 피아노 | 바이올린 1·2·비올라·첼로 | 같음 |
| 조표 | 사장조만 | 라 → 바 → 사장조 | 같음 (25~27마디 잠깐 바장조는 안 적음) |
| 박자표 | 엉뚱한 3/4, 박이 한 박씩 밀림 | 4/4 → 3/4 → 4/4 → 3/4 | 앞 22마디는 2/4 로 적음 |
| 끝부분 빠르기 | 75 | 150 | 150 |
| 음 F1 (±0.2초) | 87.1 | 86.4 | |

- 음은 이미 잘 들었고, 문제는 적는 단계였다. 음 점수는 거의 그대로(잘못 들린 음까지 네 성부에 넣어 조금 내려감). 정답 합주 5곡 86.5 → 86.5, 관현악 12곡 66.7 → 66.7, bench 떨어진 항목 없음.
- **남은 것**: 성부 배정 77%(바이올린 1·2 가 엇갈리는 곳), 맨 끝 느려지는 몇 마디에서 한 마디 더 셈, 현악 스타카토·피치카토 표시 없음.

### 2026-12-25 '아름다운 나라' 피아노 (악보·건반이 보이는 영상) — 정답: 영상의 건반 색에서 읽은 3146음, 마디 79개 (`sample/nara/`)

| 완성 악보 | 고치기 전 | 고친 뒤 | 영상 |
|---|---|---|---|
| 박자표·빠르기 | 3/4 ♩=184, 376마디 | 6/8 ♩.=61, 159마디 | 12/8 80마디 |
| 박자표 바뀜 | 엉뚱한 2/4 구간 7개 | 없음 | 6/8 한 마디짜리 두셋 |
| 마디 첫 박(큰 박 둘에 하나)에 놓인 정답 마디 | 55/79 (추적한 박 그대로 6/8 로 읽었을 때) | 78/79 | |
| 코드 | 마디 가운데 바뀜을 놓침 (117개) | 큰 박마다 (215개) | 왼손 근음과 맞음 |
| 굴려 치는 화음 | 16분으로 흩어짐 | 물결표 8개(모두 맞는 자리) | |
| 음 재현 | 96.9 | 96.7 | |

- 음은 이미 잘 들었다. 정확도 86% 의 '남는 음' 대부분(477 중 424)은 건반 색이 이어져 정답이 한 음으로 센 되풀이 음이고, 진짜 틀린 음은 50개쯤(1.5%).
- 32분·셋잇단 줄(같은 날 이어서): 16분 칸에 밀려 뭉친 순간 142 → 26곳, 적힌 자리와 들은 시각의 차이 평균 9.7 → 7.3ms. 128~130마디가 영상 64~65마디와 같은 모양. 다른 피아노 곡은 그대로(짐노페디·썸머 0칸, 비밀 2칸).
- **남은 것**: 12/8 대신 6/8 로 적음, 7잇단 같은 드문 나눔은 셋잇단·32분으로 나눠 적음, 71~73마디(늘임표가 이어지는 곳) 한 마디가 반 마디 밀림.

### 2026-12-25 기타 독주의 32분음표·셋잇단 16분 — 정답: 영상 TAB (`sample/nara/gtr2.py`·`gtr5.py`)

- 판정: 32분이 없는 곡(마리아 루이사·Canon Rock·살아있다는 느낌) 헛 분할 0칸, '아드린느'(♩=68 로 놓음) 정답 32분 16칸 중 15칸.
- 완성 악보, '아드린느' 32분이 든 정답 마디 3개: 제자리 음 재현 54.3 → 92.4%, 정밀 58.8 → 97.7%. 32분이 없는 녹음 5곡은 악보·TAB 파일이 예전과 똑같음.
- 같이 고친 버그: 올린 악보·영상 악보의 8분 셋잇단에서 가운데 음이 짧아지고 쉼표가 끼던 것(9b949d3 에서 생김). 자리·길이까지 맞은 음 '그 겨울의 찻집' 8 → 12/12, 'Canon Rock' TAB 3 → 29/34.
- 빠르기(같은 날 이어서): 박 추적은 68 로 맞게 들었는데 16분 자리 34% 라 우리 규칙이 136 으로 늘렸다. 화음이 한 마디에 한 번 바뀌면 늘리지 않는다. 처음부터 다시 채보: 마디 87 → 47(정답 길이 3.52초, 우리 3.53초), 정답 구간 안 우리 마디선이 정답 자리에 있는 것 42/87 → 41/44, TAB 음 93.2 → 94.4. '썸머' 154·'Canon Rock' 190 그대로.
- **남은 것**: 이 기준으로 바뀐 것을 확인한 곡은 '아드린느'(곡 전체)와 '꿈꾸던 어른' 기타 독주(중간 구간)뿐. 반 마디마다 화음이 바뀌는 느린 기타 독주는 아직 두 배로 적힐 수 있다. 합주·노래는 16분 격자.

### 2026-12-27 피아노 곡을 기타 중주로 — 들린 음이 얼마나 남나 (`sample/nara/q4/measure.py`)

원곡 충실 클래식기타 4중주. 총보(채보 그대로)의 음이 중주에 같은 때 같은 음이름으로 남은 비율이고, 정답 악보와 견준 값이 아니다.

| 곡 | 고치기 전 | 고친 뒤 | 칠 수 있음 |
|---|---|---|---|
| 아름다운 나라 (피아노) | 46.1% | 98.8% | 95.0 → 97.4 |
| 숙녀에게 (노래 + 피아노) | 39.5% | 99.1% | 98.8 → 99.4 |
| 썸머 / 비밀 / 짐노페디 | 62.7 / 52.1 / 54.7% | 100 / 100 / 100% | 99.1·95.2·100 → 99.6·98.5·100 |
| 가을의 전설 / 포뇨 (합주) | 52.8 / 39.2% | 100 / 98.4% | 98.2·94.7 → 99.0·97.7 |

- 원인: '들리는 그대로 나누기'가 기타 음이 있는 곡에서만 켜졌다. 기타 곡(Canon Rock·마리아 루이사)은 결과가 그대로.
- '아름다운 나라' 3중주 98.7%(칠 수 있음 96.3), 2중주 97.3%(93.4).
- **남은 것**: 높은 음은 기타 음역에 맞춰 옥타브를 내리므로 같은 높이로 남는 것은 63%. 현악 등 기타가 아닌 중주는 아직 코드로 새로 쓴 반주다.

### 2026-12-27 기타 중주가 자연스럽게 이어지나 — '아름다운 나라' 4중주 (`sample/nara/q5/frag.py`)

| | 고치기 전 | 고친 뒤 |
|---|---|---|
| 이어지는 줄이 다른 기타로 끊긴 곳 | 162/788 | 38/822 |
| 8분 이하 짧은 쉼표 | 344 | 46 |
| 선율이 한 옥타브 넘게 뛰는 곳(한 박 안) | 99 | 58 |
| 원래 음계인데 옥타브가 꺾인 곳 | 7 | 5 ('비밀' 9 → 3) |
| 가장 낮은 음을 베이스가 맡음 | 951/1154 | 1086/1160 |
| 원곡 음 남음 / 칠 수 있음 | 98.8 / 97.4% | 98.8 / 97.5% |

- '숙녀에게'(노래 + 피아노)는 짧은 쉼표 73 → 18, 원곡 음 남음은 99.1 → 97.7로 조금 내려감. 기타 곡은 그대로.
- **남은 것**: 굴려 치는 빠른 음(96·99·103·128~129마디)은 여전히 두세 대에 흩어진 32분·셋잇단 조각. 한 대가 한 번에 3음까지 잡는 자리가 227 → 357로 늘었다.

### 2026-12-29 노래 21곡(`data/`) — 정답 악보 없음, 분리한 노래 소리의 높이와 견줌 (`sample/data21/`)

노래 곡은 bench 에 없어 이 묶음으로 본다. 멜로디 = 노래하는 시각 가운데 악보 음이 실제 높이(pYIN) 반음 안인 비율.

- 멜로디 박자: 20곡 모두 오름, 평균 82.6 → 86.7 (`newmel.py`, 노래 없는 합주곡 1곡 제외). 긴 음을 8분 자리로 옮기던 규칙이 원인.
- 반주가 통째로 빠진 4곡에 기타: 0 → 232·715·243·541음. 기타 스템 모델이 다악기 모델보다 원음과 닮음 네 곡 모두 높음(0.71~0.84 대 0.69~0.79).
- 베이스가 빠진 3곡: 0 → 293·386·183음 (스템의 또렷한 음 98~100% 가 E2 아래).
- 후렴만 두 배 빠르기로 적힌 2곡: '사랑 참' 101 → 79마디, '사랑은' 77 → 63마디. '사랑 참' 멜로디는 86.9 → 86.0 (두 배로 적으면 칸이 촘촘해 유리한 잣대).
- 다시 채보한 9곡의 칠 수 있음 96.2~100%.
- **남은 것**: '침묵보다 잔인한' 3/4 구간 셋은 진짜인지 가리지 못함(킥이 없거나 박마다 침). '심장이 무너진다' 코드가 반주 소리와 덜 닮음(0.52).

### 2027-01-02 — 1월 1일 업로드 11건 재검증

회원의 기존 Modal 보관 음원·분석·악보 11건(중복 업로드와 재편곡 제외 원음 7종), 사용자가 이 채팅에 제공한
`Piano Man` 피아노 커버 악보 영상과 가사 영상을 사용했다. 외부에서 음원·악보를 받거나 모델을 학습하지 않았다.
원본 작업과 편집 기록은 바꾸지 않고 별도 검증 결과를 생성했다.

아래는 `score_compare.audio_frames/warp_frames/onset_fit`으로 저장 악보를 원음에 맞춘 진단값이다.
음 성분 유사도는 0~1의 크로마 유사도이며, 음 시작 F1은 신호의 시작점과 악보 시작점의 일치도다.
**정답 악보 기준 음표 정확도(%)가 아니다.** 편곡 악기·반주법을 바꾼 결과는 원음과 다를 수 있다.

| 원음 / 저장 결과 | 음 성분 유사도 | 음 시작 F1 | 확인한 상태 |
|---|---:|---:|---|
| 아름다운 나라 피아노 → 중급 기타 4중주 | 0.8452 | 64.9 | 원음은 피아노, 결과는 기타 편곡이므로 원 악기 재현과 구분 |
| 아름다운 나라 노래·오케스트라 → 총보 | 0.8488 | 40.1 | 음 성분은 가깝지만 음 시작·성부 검토 필요 |
| 살아있다는 느낌 → 12:51 총보 | 0.8002 | 50.5 | 4/4, 67 BPM |
| 살아있다는 느낌 → 반주법 수정 총보 | 0.7884 | 37.5 | 명시적 set_style 편집이 있어 무편집 결과와 직접 회귀 비교 불가 |
| 꿈꾸던 어른이 되었나요 → 총보 | 0.7470 | 51.4 | 추가 검토가 필요한 수준, 정답 악보 미제공 |
| 7.7초 음성 녹음 → 피아노 편성 | 0.7393 | 31.6 | 선율 6음, 반주·베이스 없음. 조성 요약 G와 출력 조표 Ab가 불일치 |
| Piano Man 피아노 커버 → 총보 | 0.8284 | 72.1 | 제공 영상은 6/8인데 자동 채보는 3/4·334마디 |
| Piano Man 가사 영상 → 총보 | 0.7733 | 54.3 | 음원·가사 영상 제공. 악보가 없어 음표 정답 정확도는 산출하지 않음 |

**재현한 결함과 수정**

- MusicXML·영상 악보 입력은 6/8을 4분음표 3개로 저장하면서 분모와 복합박 정보를 버렸다.
  인쇄된 박자표를 전달하고 6/8·12/8을 보존한다. 기존 분석에 복합박 표시를 강제로 추가하지 않는다.
- 큰 악보 그림을 Audiveris가 `Voice` 한 보표로 오인했다. 실제 보표 수가 다르면 60% 크기로 재인식하고,
  원래 보표 수가 복구된 후보만 채택한다. 재인식에도 손을 잃은 결과는 유효한 악보 줄로 취급하지 않는다.
- 빽빽한 왼손 화음이 오선 검출을 가려, 72초 화면에서 아래 보표 전체가 사라졌다. 이미 검출된 오선과
  줄 간격·좌우 폭이 일치하는 후보에 한해 더 낮은 문턱으로 재검출한다. 같은 실제 화면에서 1→2보표를 확인했다.
- 원음 충실 플래그가 있는 새 분석의 자유 편성·기타 중주·피아노 재료에서도 코드 강제 보정과 코드만의 빈 곳 채움을
  생략한다. 플래그 없는 기존 분석, 악보 입력, 쉬운 버전과 명시적 반주법 편집은 기존 동작을 유지한다.
- 조성 요약은 실제 첫 조표와 일치하게 하고, 코드 추출 조성은 `chord_key`로 별도 보관한다.

**실제 자료 검증**

- 저장 분석 11건을 같은 편성·난이도·편집으로 모두 다시 생성했다. 10건은 `parts.json`의 파트별 음표 데이터가
  그대로였고, 새 원음 충실 자유 편성 1건만 코드 보정을 생략한 음으로 달라졌다. 이 곡의 음 성분 유사도는
  0.7700→0.7706이었다. 음표가 같다는 사실이 그 음표의 정답 정확도를 뜻하지는 않는다.
- 제공된 피아노 영상의 앞 50초에서 인쇄된 21마디를 화면과 대조했다. 기존 영상 인식은 16마디·양손 보표 8/10개,
  수정 후 21마디·10/10개를 읽었다. 출력 음 수는 313→401이었다.
- 같은 50초의 영상 인식 결과는 원음 유사도 0.7370→0.7716, 음 시작 F1 54.6→57.0이었다.
  음원 기반 채보 자체는 해당 구간 0.8244·80.0으로 더 높았다. 따라서 OMR을 모든 음의 정답으로 간주하거나
  기존 음원 기반 악보를 OMR 결과로 자동 덮어쓰지 않는다. 잘못 읽힌 음 길이·셋잇단·반복 기호는 추가 검토 대상이다.
- 합성한 기본 화음·보표만 사용하는 회귀 검사 10개: 박자 보존, 보표 누락 재시도, 잘못 읽힌 박자 전파 차단,
  음높이 보존, 반주 자동 생성 방지, 명시적 스타일·이전 분석 호환을 점검한다.

검증 원본과 개별 결과는 작업 환경 `/workspace/sori-recheck/jan1/`에 있다. 저작권 음악·악보·영상은 저장소에 넣지 않는다.

## 2027-01-02 · Uploaded piano-cover rhythm fidelity (engine 2027-01-02.1)

The user repeated a Piano Man piano-cover transcription after v108 and obtained byte-identical analysis/part events: 3/4, 334 bars. PR7 preserved harmony and printed sheet meters but did not resolve this audio path. The cover's uploaded video visibly prints 6/8; it is a different arrangement from the original studio recording and must not be used as its note-level reference.

- New faithful video uploads inspect only the opening 12 seconds for a printed compound signature. Two agreeing OMR readings and corroborating low-note pulse evidence are required. No title/song-specific rule is used. The fast 3/4 tracker can be following eighths: its tick resolution, hand/voice decisions, note lengths and exact quarter tempo must all be scaled together. Requantizing at the old 16th-note unit merges attacks and clips held chord tones.
- This cover now renders as 6/8, quarter=82.5 (dotted quarter=55), 167 bars. The complete 3,338 MusicXML pitch/onset pairs are preserved. The exported MIDI uses the performed piano event timeline to avoid extra attacks introduced by notation tie boundaries; all 3,338 attacks match that timeline. This is a meter/notation/export correction, not evidence of improved note recognition or 100% note accuracy.
- Faithful video-score copies retain recognized MusicXML voices, tuplets, ties and individual lengths. Small digits are retained: a tuplet number cannot safely be erased as fingering by its size alone. Audio alignment no longer overwrites recognized bars, adds unprinted parts/chords or changes the printed key on this path. Old saved analyses retain their former rules.
- A missing staff, incomplete notation join, or rhythm-length mismatch in more than 25% of bars rejects a literal copy. Existing audio fallback remains, with an explicit warning and `origin=audio`. In the actual uploaded first-50-second sample, 11/21 bars fail this structural check. **Literal OMR fidelity therefore remains unverified for this video; do not present that result as a successful exact copy.** Waiting for the in-flight audio pass before fallback also prevents competing GPU passes in one container.
- Comparison tooling now joins ties before measuring sustained notes and tolerates floating-point noise at frame boundaries. The same performance must not receive a different alignment merely because it was re-barred. Both baseline and final candidate were recomputed using the corrected tool: first-50-second chroma similarity 0.8336 for both, audio-onset alignment F1 79.9 for both. These are alignment diagnostics, not note accuracy against a human MIDI reference.

Validation: 20 regression tests; Python compilation; TypeScript checking; `engine/bench.py --no-arrange` with a user-video-derived printed-signature reference (old signature fails, new passes). All 11 existing Jan1 arrangements regenerate successfully with identical part events compared with PR7. A real 50-second Modal run confirms automatic printed-meter detection and the audio path. Full-song transcription was run, then final notation/export was verified from its cached, multi-pass-verified model notes. No stored jobs or edit history were overwritten. Runtime health and new summaries expose `engine_version` so future deployments can be checked directly.

Remaining limits: OMR still misses/incorrectly reads notes and rhythms, especially the rubato opening and tuplets. The new visible 6/8 guidance is currently limited to solo piano with matching pulse evidence; audio without a readable signature keeps the existing inference. Existing pitch, key/chord and voicing errors are not claimed solved. Do not infer a perfect transcription from passing these targeted checks.

## 2027-01-02 · Corroborated piano rubato and held voices (engine 2027-01-02.2)

The user's new job `mOl9Ug5UTd7f7ti7` correctly used 6/8 but still spread the two printed opening bars across 3.5 bars. The first steady C bass landed halfway through bar 4, distinct fast attacks collapsed, and the top C of a held left-hand Dm7 was reassigned/shortened. The uploaded cover video supplies the reference; no external score or title-specific rules are used.

- Two agreeing opening-system bar counts, a non-overlapping system transition, matching low-note pulse evidence and exactly that many long heard low-chord attacks jointly permit a rubato opening grid. Unsupported pickups, different counts or missing corroboration leave the existing grid unchanged. The heard starts at 0.7551, 3.9396 and 8.4283 seconds now delimit the two opening bars and the first steady bar.
- Only new faithful solo-piano analyses carrying this evidence use the new event/staff path. Preserve distinct heard attacks, per-pitch holds and compact left-hand chords; allocate overlapping holds to voices rather than clipping them. No pitches are generated from chord labels. Complete sustained opening chords can supply labels (here Dm7 and Ddim7) without rewriting notes. Playback retains local rubato tempos while print shows Rubato and A tempo.
- Full-song checks from the uploaded video: first C bass at bar 3 offset 0; opening left-hand D3/F3/A3/C4 all held for 3 quarter units; distinct C5/E5 attacks; first two sustained chord labels. All four targeted checks failed before and pass after. These are individual assertions, **not 100% transcription accuracy**. The verified model/performed MIDI still contains 3,338 attacks, now arranged over 165 bars.
- Full-song audio diagnostics, recomputed with the same corrected comparison tool: chroma similarity 0.8302 → 0.8619; onset alignment F1 73.0 → 73.6 (precision 69.6 → 68.6, recall 76.7 → 79.4). These describe audio alignment, not note accuracy against a complete human reference.

Validation: 24 unit/regression tests, compilation, `bench.py` with before/after targeted references and full faithful/easy arrangement checks. A complete Modal pipeline run reused the latest job's cached multi-pass-verified raw model notes (model weights/inference unchanged), re-extracted video evidence and rebuilt analysis/score/PDF. The final engraving was rendered again on Modal. Three representative saved piano, orchestral and band/voice analyses regenerate identical part events. Stored jobs/edit history are not overwritten. Detailed artifacts remain in `/workspace/sori-recheck/rubato/`; copyrighted references/results stay outside tracked files.

Limits: this corrects demonstrated opening timing/voice/export failures. It does not solve every pitch/chord error, infer exact printed tuplets from audio, or make literal OMR copying reliable. The strict video-score rejection/fallback from .1 remains in place. Dense expressive runs can still produce overly fine notation and need further reference-based work.
