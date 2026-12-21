# 소리악보 (Sori Score)

음원·동영상을 올리면 악보로 채보하는 공개 웹사이트. 기획은 `docs/PRD.md`가 기준이다.

## 구조

- `engine/` — Python 채보 엔진 (이미 동작함, 샘플 곡으로 검증)
  - `fingering.py` 운지 보정 (faithful / easy)
  - `melody.py` 보컬 잡음 정리·옥타브 보정·멜로디 옥타브 자동 올림
  - 저음 보강 (3-6, `score.bass_events`): 베이스 스템은 Basic Pitch(문턱 낮춤, 25Hz 바닥) + pYIN f0 로 옥타브 확인(기본음을 못 잡아 한 옥타브 위로 적힌 음을 내림), pYIN 이 확실히 듣는데 Basic Pitch 가 놓친 구간은 음표로 채움. 범위 C1~C4. 피아노(`poly_events`)는 낮은 음에 가중치를 주고 화음의 가장 낮은 음은 늘 남김. 비교 스크립트 `engine/bass_compare.py --bass stems/bass.wav --analysis analysis.json`
  - `chords.py` 코드 추출(박마다 크로마 → 장·단3화음 + Viterbi) → 악보 위 코드 이름, 코드·조에 안 맞는 짧은 음 정리 (2-2)
    - 코드 바뀜은 마디 첫 박·3박에서 쉽게, 2·4박에서는 거의 안 바뀜(`_viterbi`, STAY_BAR/HALF/WEAK). 베이스 스템이 조용하면(독주) 근음 힌트는 그 악기의 낮은 음역에서. 이름은 3화음을 정한 뒤 넓힘(`extended_name`): 딸림화음→으뜸화음은 V7(코드 악보 관례), 7음이 크게 들리면 7·maj7·m7·m7b5. 베이스가 3음·5음이면 `slash_name`('A/C#'). 근음·5음 모두 조 밖이고 5음이 안 들리면 감점(OUT_OF_KEY, '비밀' D#m→B7). 임시표는 코드 이름 넣기 전에 마디마다(score.py) 이름은 Segment.name 에 들어가고 quality 는 maj/min 그대로(반주 운지는 3화음). `clean_chords`: 3음 이상 화음에서 코드 밖 음은 온음 안 코드 음으로 옮김(맨 위 선율 음은 그대로). 실측 영상 악보 반마디 코드(이름까지): '고향의 봄' 56%→100%, '그 겨울의 찻집' 61%→84%
  - `analysis.py` 채보 결과(박자·멜로디·기타 두 난이도·베이스·드럼·코드)를 `analysis.json` 하나로 저장 → 편곡은 이 파일만으로 다시 만듦. `sources`(곡에 있는 파트)로 없는 파트는 비움
  - `rhythm.py` 박자 정리 (3-1): 템포 절반·두 배 검사(`fix_tempo`, 저장·불러올 때 한 번), 틈 메우기·같은 음 합치기·난이도별 격자 양자화, 쉬운 버전 반주·베이스를 코드 진행으로 새로 씀(`strum_pattern`·`root_bass`), 음표 거의 없는 파트 제외(`parts_present`). 총보·중주·자유 편성은 모두 `melody_line`·`guitar_events`·`bass_line`·`drum_events`로 재료를 받는다
  - `balance.py` 멜로디 또렷하게 (3-7): 파트별 MIDI 세기(`LEVELS`, 화면 재생용 같은 규칙이 `web/src/lib/playback.ts` 에도 있음 — 같이 고칠 것), 새로 쓴 반주를 멜로디 아래로(`keep_under`). MIDI 는 `write_midi` 로 코드 이름을 넣기 **전에** 저장(넣은 뒤면 music21 이 코드 이름을 화음으로 소리 냄)
  - `cleanup.py` 다악기 채보 뒤 군더더기 음 정리 (2026-12-21): `pipeline.run` 이 합주·멜로디 악기 곡(`multi_by` yourmt3·basic_pitch·yourmt3-lead)일 때만 `clean_analysis(an)` — 피아노 독주는 진짜 되풀이 음을 합쳐 '비밀' 94.5→94.0 이라 뺌, 반주 음원 멜로디 '그 겨울의 찻집' 55.3→56.1. ① 틈 없이 이어진 같은 음(16분 이하 3개+, 8분 이하 5개+)을 한 음으로 ② 2박보다 짧고 앞뒤보다 10반음 넘게 높은 멜로디 음은 같은 순간 피아노에 한 옥타브 아래 음이 있을 때만 내림(진짜 옥타브 도약 보호) ③ 피아노 화음 맨 윗소리가 멜로디와 동음·옥타브거나 더 높으면 지움(안쪽 화음·베이스는 남김). 결과 an["cleanup"]. 실측 '가을의 전설': 피아노 1223→1031음, 쪼개진 음 98→41, 멜로디 겹침 249→114, 멜로디 바뀐 음 10개(95→83·96→84 등)
  - `trainset.py` 학습용 자료 모으기 (2026-12-21, 계획 `docs/TRAINING.md`): 학습 동의 회원(`profiles.train_consent` → 수정 요청 `train_ok`, status `train_ok`)이 마디를 짚어 고치면 `process_arrange` 가 고치기 전·후 parts.json 과 원음(sound.m4a) 구간을 `/data/train/<job_id>/<n>.json`+`.flac`(16kHz 모노, ±1초)로 남김. 조옮김·파트 삭제·빠르기·코드 이름·마디 다시 듣기(`heard`, 모델 결과라 정답 아님)는 뺌. 작업실 "악보에 적용"(`Studio.tsx`)도 동의를 실음. 곡·소리 삭제·동의 철회 때 `forget`. 정답 MIDI `to_midi`, 모인 양 `stats()`. 실패해도 수정은 끝냄. 화면: 사이드바 `AccountBox` 의 "채보 품질 개선 참여" 스위치(2026-12-21 공개: 약관·개인정보처리방침에 학습 항목, 운영 DB 에 `20261221000000_train_consent.sql` 적용, Vercel `NEXT_PUBLIC_TRAIN_CONSENT=1` — 끄면 숨김, 기본 꺼짐, `auth.setTrainConsent` → DB `set_train_consent`, `me()` 가 `train_consent` 돌려줌) → `Chat.tsx` 가 `editJob(..., trainOk)` 로 실음. 끄면 내 악보함 곡마다 `DELETE /jobs/{id}/train`(`api.forgetTraining`)으로 모은 자료를 바로 지움
  - `video_train.py` 악보 영상 폴더 → 학습 묶음 (2026-12-21): `scan <폴더>`(채점 곡은 소리 음 성분으로 걸러냄: 0.95 이상 같은 곡, 0.85~0.95 확인 필요로 뺌 — 왕좌의 게임↔Canon 0.89) → 영상마다 `transcribe_local --video-score`(기타 TAB 영상은 `--force-tab` 도, 결과 work/out·out_tab) → `stems`(Demucs 기타 스템, `real_prep`) → `label`(악보 음을 time_map 으로 놓고 마디마다 같은 때 치는 음 묶음을 소리 어택에 짝지음 `train_labels.align`; 모두 짝지은 마디 + 음 성분 닮음 0.8 이상 + check_bars·repaired_bars 아님만, 4~20초 묶음) → `upload`(Volume sori-score-jobs `train_video/`). 묶음 모양은 trainset 과 같고 기타 스템 조각 `<n>_guitar.flac` 도. `complete`(원음 음 성분 80% 이상이 악보 음이름)만 `finetune.prepare` 가 다악기 모델에 씀. 직선 시각 그대로면 엘리제 어택 50ms 안 54% → 짝지은 뒤 100%. 실측 다운로드 6곡(채점 곡 13개 뺌): 49초(엘리제 29·뉴에이지 16·보헤미안 4), complete 0초 — 레슨 영상은 말소리·천천히 치기 되풀이로 박 짝이 어긋남. 기타 모델(crnn) 학습 코드는 아직 실제 소리 묶음을 안 읽음
  - `multi.py` 합주곡 채보 (3-8): 보컬 없이 현·관악기(Demucs other)가 35% 이상이면(`wanted`) 원음 전체를 YourMT3+(`modal_app.transcribe_multi`, 별도 이미지·판 고정, 실패하면 Basic Pitch)로 채보 → `melody`(맨 위 선율) + `piano`(나머지, 총보 이름 "합주"). analysis.json `sources` 는 `lead`·`piano`, `lead` 는 멜로디 악기 무리
  - 반주 음원(MR) 멜로디 (`multi.lead_in_other`): 노래 없이 other 가 음 있는 스템 중 가장 크면(비율 10%·활동 25% 이상) 베이스·드럼은 스템 그대로 두고 멜로디만 YourMT3+ 음표에서 기타·베이스·드럼을 뺀 맨 위 선율(`lead_line`, 안 되면 other 스템 Basic Pitch). analysis `lead`="melody", 총보 이름 "멜로디", 템포 판단에서 제외. 코드 크로마는 베이스를 빼고 만든다(베이스는 근음 힌트만). 실측 '그 겨울의 찻집' MR vs 영상 악보: 코드 41%→81%, 멜로디 0→54%
  - 노래인지 악기 선율인지: Demucs 는 색소폰·하모니카도 보컬 스템에 넣는다. `lyrics.listen` 이 확신하는 음절 수로 `multi.is_sung` 판단(노래 100~305, 악기 2~6), 노래가 아니면 vocals 를 빼고 `lead` 로. `lead_line` 은 관악기·목소리 무리(SINGING)를 먼저, 2초 넘게 쉬는 곳만 나머지 맨 윗음
  - 피아노 독주 (`multi.solo_piano`: 들린 악기가 피아노뿐, 노래 없음): 피아노 스템 Basic Pitch 대신 원음 전체 YourMT3+ → `piano_events`(큰보표). 실측 '썸머' 피아노 영상 악보와 페이지별 음 비교 F1 76%→85%. 템포: 80 이하로 잡히고 16분 자리 30% 이상이면 두 배(`tempo_scale`)
  - `sheet_import.py` 악보 입력 (3-4): MusicXML·MIDI·GP5 → analysis.json(보표 역할 자동 배정, 코드 이름 없으면 `chords.from_notes`). 두 손으로 친 피아노 파트는 `piano` 역할(`piano_parts`; 이름만 Piano 인 한 줄 멜로디 악보는 아님). PDF·사진은 `recognize()` 가 Audiveris(`/opt/audiveris/bin/Audiveris -batch -transcribe -export`, Modal 이미지에 .deb 설치, `TESSDATA_PREFIX=/opt/tessdata`)로 MusicXML 을 만든 뒤 같은 길. 사진 여러 장은 Pillow 로 PDF 한 권. `pipeline.run` 이 확장자로 `run_sheet` 분기. 로컬 시험: `python engine/sheet_import.py 악보.musicxml --out an.json` 뒤 편곡 단계
  - `video_sheet.py` 영상 속 악보 그대로 옮기기 (3-9): 영상을 2fps 로 보며 악보 한 줄(system)씩 추적 → 중간값으로 재생 막대·손·색 강조 제거 → 줄마다 PNG → Audiveris(`sheet_import.recognize_each`) → 마디를 이어 `sheet_import.build_sheet`. `POST /jobs` 폼 `video_score=true`, `pipeline.run(video_score=True)`. 못 읽으면 소리 채보로 넘어가고 summary `video_score_failed`. 박자가 안 맞는 마디는 `sheet.check_bars`(화면에 "영상과 비교해 볼 마디"). 피아노는 원본 보표대로 손을 나눔(analysis `piano_left`, `rhythm.written_hands`), 원곡 충실이면 음을 코드에 맞춰 고치지 않음. 화면은 `web/src/lib/video-sheet.ts` 가 올리기 전에 브라우저에서 오선을 찾아 AI 가 "그대로 옮길지 / 소리로 채보할지" 묻게 함(시험 `web/scripts/diag-video-score.mjs`). 로컬 시험: `modal run engine/modal_app.py::transcribe_local --audio 영상.mp4 --level faithful --video-score`. 오선이 없고 기타 TAB 만 있으면 `tab_read.py`(6줄 위 숫자를 글꼴 모양과 견줘 읽음, 아래 기둥·꼬리로 길이, 마디 위 작은 번호로 제자리, TAB 줄 그림은 줄이지 않음)→`video_sheet.tab_join`(sheet `tab`, 역할 guitar). 짧은 따로 떨어진 기둥 = 2분음표, 숫자 없는 기둥(벤드 되돌림)도 시간 차지, 꼬리 아래 '3' = 셋잇단, 숫자 구멍 수로 5·6·0·1 가름. 영상 줄 자르기는 촘촘한 꼬리 줄을 종이 밖으로 보지 않음(`_paper_end`). 합치기는 평균 닮음이 낮아도 줄 60% 이상이 맞으면 합침(`merge.strips_ok`). 시험: 'Canon Rock' TAB 두 줄 58음 모두, 102마디 중 박자 안 맞는 마디 69→2, 소리와 합침(베이스·드럼·코드). bench `canon`(meta `guitar` = TAB 에서 읽은 음, 소리 채보 기타 점수). 한계: 마디 중간 음자리표 바뀜, 색 글자 코드 이름, 중간 박자표 바뀜, 도돌이표 펼치기, TAB 의 붙임줄·셋잇단·벤드
  - `fill.py` 빠진 곳 채우기 (3-13): 들린 음은 그대로, 그 악기 소리가 울리는데(`activity` 박별 세기, 95 백분위 대비 0.2 이상) 음표가 안 걸친 박이 2박 넘게 이어지면 채운다. ① 곡 안 되풀이(원곡 박별 음 성분 `beat_chroma` 닮음 + 코드 같음, 멜로디는 앞뒤 마디 멜로디도 같아야) ② 없으면 앞(뒤) 마디 리듬·주법을 지금 코드로 옮김(베이스·반주·드럼만, 멜로디는 지어내지 않음). `analysis.build` 끝에서 `measure`→`apply`, 기록 an `filled`, summary `filled`. 시험 `sample/fill/sim.py`(일부러 지운 마디 되살림: 드럼 73·베이스 61·기타 56·피아노 70~79%)
  - `voices.py` 들리는 그대로 N 성부 (같은 악기 여러 대): 원곡 충실 + 파트가 모두 기타·클래식기타(기타 2·3·4중주, 자유 편성)면 화음 선율·반주를 짓지 않고 들린 기타 음을 높이 순서로 나눔(`wanted`→`heard_parts`). 1성부 = `melody_line`(노래가 있으면 노래), 나머지는 `split`(성부 교차 금지·가까운 음·제 음역·병행 5·8도 비용). `enrich`: 기타 소리가 울리는데(activity) 한 성부만 2박 넘게 비고 다른 성부가 연주 중이면 코드 음으로 받침(멜로디 성부엔 안 함, 2중주는 안 함). summary `as_heard`(voices·added). **노래가 있는 곡**(`_band`, 2026-12-21 사용자 요청 "화성에 맞게 채워야"): 노래가 1.5마디 넘게 쉬는 전주·간주·후주는 1번이 들린 기타 맨 윗소리(`solo`, 쉬운 버전·자유 편성 기타도 — 안 그러면 후주 내내 비어 잘린 것처럼 보임), 맨 아래는 베이스 스템 음(전에는 버리고 기타 음만 나눔), 1.5박 넘게 비고 곡은 울리는 곳은 그 코드의 반주·근음(`fill_gaps`). 고른 반주법(style·set_style)은 들리는 그대로에서도 지킨다. '꿈꾸던 어른' 3중주 빈 마디 1번 22→2·2번 6→1·3번 13→2 (비교 `sample/dream_trio/arr.py`). 노래 없는 기타 곡은 예전 그대로. 실측 왕좌의 게임 4대: 받침 62음, '살아있다는 느낌' 51음
  - `piano_heard.py` 피아노 편곡을 들린 연주에서 (2026-12-19): 자유 편성에서 피아노 한 대(멜로디+반주[+베이스])는 코드로 반주를 짓지 않고 채보한 피아노(없으면 기타) 음을 두 손으로 나눈다(`solo`: melody 오른손 선율·accomp 오른손 아래 음·bass 왼손). 쉬운 버전은 선율 + 들린 왼손을 성긴 격자·두 음으로. 다른 악기가 선율이면 원곡 충실 피아노 반주도 들린 음(`accomp`). 피아노·기타가 없거나 반주법(style)을 정한 곡만 코드로 쓴 반주를 왼손에. 전에는 들린 음을 버려 정답 대비 '비밀' 54·'썸머' 61% → 93·87%(총보와 같음). bench "피아노 편곡", 시험 `sample/piano_heard/measure.py`·`variants.py`. `rhythm.drop_stray_harmonics` 혼자 튄 배음 빼기. 빠르기표는 `score.add_tempo`(마디로 나뉜 파트에 바로 넣으면 MusicXML 에서 사라져 화면이 120 으로 재생함)
  - `review.py` 애매한 코드 AI 검토: `chords._decode` 가 구간마다 후보 3개·소리 점수를 남김(analysis `chord_alts`). 1·2등 차가 `MARGIN`(0.05) 미만인 구간만(최대 40) 조·앞뒤 진행·멜로디·베이스와 함께 Claude(`claude-opus-5-5`, effort medium, 거절 시 서버 fallback)에 보내 **후보 중에서만** 고름. `pipeline.run` 에서 코드 악보가 없고 `ANTHROPIC_API_KEY` 가 있을 때만, 실패하면 그대로. 기록 an/summary `ai_review`(asked·changed[bar,from,to,why]·tokens). Modal 은 secret `sori-score-claude` + `SORI_CLAUDE=1` 로 배포해야 켜짐. 시험 `sample/bench/review_try.py`: 고향의 봄 0곳 바꿈(100% 유지), 겨울의 찻집 2곳(코드 =, 이름 −0.9 — 정답 Bm7-5 인데 후보가 3화음뿐). 로컬: `python engine/review.py an.json --dry`
  - 엔진 고르기 (3-19, 2026-12-20 사용자 지시 "원음을 먼저 듣고 결정"): 사람이 고르지 않는다(계정 상자의 "시험" 체크 없앰). 악기를 나눠 들은 결과로 정하고 무엇을 썼는지 summary `engines`(`pipeline.engines_used`)에 남겨 화면에 보여 준다. 여러 모델로 채보해 원음에 가장 잘 맞는 것을 고르는 방법은 안 쓴다: 정답 TAB 5곡에서 62.0→53.7 (음을 많이 적는 모델이 닮아 보인다, `sample/alive2/choose_lab.py`)
  - MuScriptor(`/jobs` engine=muscriptor, 서버 토큰·관리자 티켓만, 비상업 가중치라 회원에게 쓸 수 없음)는 시험용 길만 남김: 정답 기타 5곡 39~52 vs 우리 62.0, 피아노 3곡 93.3 vs 92.6. 로컬 시험: `transcribe_local --engine muscriptor`. 예전 곡 결과가 이상하면 status.json 의 `engine` 을 볼 것
  - `taps.py` 기타의 "탁" 소리 → x 표 (3-19): 드럼 없는 기타 곡이면 드럼 칸의 또렷한 타격(잡음 같은 소리만, `NOISY` — 영상에 깔린 메트로놈 "삐"는 뺌)을 analysis `taps` [[틱, 세기]] 로. 음표 목록·parts.json 에는 안 넣고(마디 속 음 번호가 안 흔들리게) 악보를 쓸 때만 기타 보표에 얹는다(원곡 충실의 총보 기타, 자유 편성의 첫 반주 기타). GP5 는 dead note, PDF 의 TAB 은 `pipeline._tab_crosses`(.mscx 의 ghost), 화면 TAB 은 프렛 99 → "×"(`lib/tab.ts drawTaps`), 재생은 세기 1 → 사이드 스틱(`playback.ts`)
  - 첫 박보다 앞선 전주: `analysis.lead_in` 이 박을 첫 음까지 앞으로 잇는다. 첫 마디선(틱 0) 앞의 음은 음수 틱 그대로 둘 것 — rhythm.py 의 양자화가 0 으로 밀어 전주 5마디가 한 화음으로 뭉쳤었다
  - `merge.py` 영상 악보 + 소리 채보 합치기 (3-11): 영상 악보 모드에서 `pipeline.run_sheet` 가 소리 채보(`run(..., analysis_only=True)`)를 함께 돌린 뒤 `merge.merge(악보, 소리)`. 박 맞추기는 박마다 12음 성분 코사인 — 곡 전체 한 자리(`align`, scale 1·2·½) 다음 박마다 짝짓기(`warp`, DTW; 영상 악보 줄이 화면에 나온 시각 `sheet.times` ±4초 안에서만 → 되풀이 진행·루바토에도 맞음). 악보에 없는 베이스·드럼·코드 이름(피아노 악보 아닐 때)·빠르기를 소리에서 더하고, 피아노 독주는 박자가 안 맞는 마디(check_bars)·소리와 음 성분이 딴판인 마디(<0.5)를 소리 채보로 바꿈(`_repair_bars`, 손은 `split_hands`). summary `merged`(ok·added·repaired_bars). 영상 악보는 OMR 전에 손가락 번호를 지움(`video_sheet.erase_digits`, 셋잇단음표로 잘못 읽힘: '비밀' 마디 길이 맞음 70.7→82.6%). 실측 '뉴에이지 피아노' 영상: 악보·소리 마디 닮음 평균 0.52→0.86
  - `written.py`·`sheet_pages.py` 올린 악보 그대로 (3-12): 악보(MusicXML·PDF·사진)를 올리고 "그대로"면 새로 편곡하지 않고 원본 파트·음·박자를 그대로 쓴다. `sheet_import.build` 가 analysis.json 에 `written_xml`·`written_parts` 저장 → `pipeline.arrange` 가 `written.wanted`(faithful + score, 또는 중주 파트 수 = 원본 파트 수)면 `written.build`. 부분 수정은 set_pitch·delete_note·transpose·clear·set_chord·remove_part·set_tempo 만. summary `written`·`check_bars`. 다른 편성·쉬운 버전은 예전처럼 편곡. 인식(`sheet_pages.read`): 쪽을 바로 세우고(`_level`) 한 줄씩 잘라 여러 방식(TRIES)으로 Audiveris → 보표·마디마다 박자 맞는 후보 다수결, 조표(`_fix_keys`·`_mid_keys`)·셋잇단 바로잡아 `joined.musicxml`. 보표를 못 찾으면 책 전체 읽기. 박자 넘친 마디·반쪽 셋잇단은 `_squeeze`·`_mend_tuplets`(그냥 두면 MuseScore 가 손상된 파일로 봄). 실측(적힌 음·박자·길이): 4중주 PDF 96~100%, 피아노(쇼팽) PDF 92/100%. 안 옮김: 가사·손가락 번호, 코드 이름은 일부 빠짐
  - `edits.py` 악보 부분 수정 (3-3): 대화에서 온 수정 목록(set_pitch·delete_note·transpose·clear·simplify·set_chord·remove_part·set_tempo, 파트는 역할 이름, 마디는 악보에 보이는 번호)을 `score.py`·`ensemble.py`·`orchestrate.py` 가 만들기 직전에 적용. `bar_offset`(rhythm.py)로 편성마다 마디 번호를 맞춤. 결과에 `<out>_parts.json`(역할별 음표·코드)을 써서 화면이 AI 에게 악보를 글로 읽어 줌(`web/src/lib/score-text.ts`)
  - `accomp.py` 반주법 (3-5): strum·arpeggio·block·boomchick, auto 는 원곡 기타 주법(한 번에 1~2음 비율)·박자·빠르기로 고름(`choose`). 자유 편성 parts 의 반주 `style`, 편집 `set_style`(마디 범위), 총보 쉬운 버전 기타 반주. 기타 중주(ensemble.py)에는 적용 안 됨
  - `fretted.py` 자유 편성의 기타·우쿨렐레 TAB(GP5, 우쿨렐레 코드 운지표)
  - `orchestrate.py` 자유 편성 (2-3): 역할(melody/harmony/accomp/bass) × 악기 19종, `--parts` JSON. 가야금은 25현(다장조 E2~A5, 7음 조율): 반주의 조 밖 음은 근음만 남기고 조 안 코드 음으로(`on_strings`), 낮은 파트는 낮은음자리표, 소리는 고토(GM 107, 화면은 playback.ts)
  - `score.py` 총보 생성 (곡에 있는 파트만: 보컬·기타·베이스·드럼 → MusicXML·MIDI, 정리된 기타 파트의 TAB GP5)
  - 인쇄용 PDF (`score.print_version`): 총보는 화면용 MusicXML 과 따로 `<이름>_print.musicxml` 을 써서 PDF 를 만든다(`pipeline.render_pdf` 가 있으면 그것으로) — 기타 파트 아래 TAB 보표(`tab_part`, 줄·프렛은 `fretted.fret_events`, music21 이 화음 음마다 못 써서 `_tab_numbers` 가 XML 에 <string>·<fret>·staff-tuning 을 넣음), 가장 바쁜 파트가 마디당 8음 넘으면 한 줄 4마디. 기타 악보는 울리던 같은 음을 16분 안에 또 잡은 음을 뺀다(`rhythm.drop_retriggers`)
  - `ensemble.py` 기타/클래식기타 2·3·4중주 편곡 (`--parts`, `--instrument`, `--level`)
  - 멜로디·반주 구분: 피아노 곡 멜로디는 `rhythm.piano_melody`(MEL_GAP·MEL_HOLD·MEL_FLOOR) — 편곡 멜로디 악기(`melody_line`)와 총보 오른손 두 성부(`score.two_voice_part`, 멜로디 꼬리 위·반주 꼬리 아래, 반주 쉼표 숨김)에 같은 규칙. bench `melody_pages`(악보 오른손 맨 윗음)로 채점
  - 피아노 표기: `rhythm.split_hands` 가운데 도(60)로 손을 나누되 C4·C#4 는 1박 안 앞선 왼손 음에서 장6도 안이면 왼손, G4 아래 멜로디 아닌 음이 같은 순간 왼손 음에서 한 옥타브 안이면 왼손(왼손 화음), 피아노는 길게 울린 음도 16분 격자(`clean_strums(coarse_long=False)`), `rhythm.piano_events` 는 손마다 따로 박자 정리, `score.add_ottava` 덧줄 많은 2박 넘는 구간에 8va(음은 실음, transposing=False), `chords.respell(score, key, segs, TPB)` 조 밖 음은 코드 음 이름 → CHROMATIC(#1 ♭3 #4 #5 ♭7)
  - 곡 중간 빠르기 바뀜: 박자 추적은 곡 내내 한 빠르기로 잡기 쉽다(보헤미안 랩소디 록 부분이 ♩=77). `rhythm.fix_sections`(build 에서 fix_tempo 다음)가 16분 자리 시작이 8마디 넘게 40% 이상이고 나머지 곡은 30% 미만인 구간만 두 배로 적고(박 사이에 박, 겹친 박자표 바뀜은 없앰) grid `tempos` [[tick, bpm]] → 세 편곡기가 `R.tempo_marks` 로 빠르기표. Songscription 대비 록 부분 마디 1:1 24→66%, 음 일치 67→70%
  - 곡 중간 조 바뀜: `chords.key_sections`(마디마다 앞뒤 2마디 음이 12 조표 음계에 드는 비율 + 으뜸화음 덤 + 곡의 조 덤 → 비터비). 8마디 넘게 0.12 넘게 낫거나, 4마디 넘게 0.2 넘게 나은 구간만. 새 조의 으뜸화음이 그 구간의 20% 넘게 울려야 함(KEY_HOME_CHORD, 임시표만 많은 선법 구간에 조표를 넣지 않게), 이웃조(조표 하나 차이)는 16마디 넘게(KEY_NEAR_BARS). 세 편곡기가 조표를 넣고(`build_part` ks 에 [(틱, 조)]) `respell`·`add_symbols` 가 그 자리 조로 음·코드 이름 철자(`spell_name`: G#maj7→Abmaj7). 악보에서 옮긴 곡은 안 함. summary `key_changes`
  - 곡 중간 박자표 바뀜: `score.make_grid` 가 Beat This! 의 박마다 '마디 첫 박' 확률을 꺼내(guitab 은 곡 전체에 박자 하나) `rhythm.detect_meters` → grid `meters` [[시작 박, 박 수, 마디 수]]. 4/4 속 3/4 처럼 원래 마디선 자리로 돌아오는 구간만(METER_GAIN), 뒤에 원래 박자 마디가 2개는 남아야(METER_AFTER, 느려지는 끝부분 오탐). 편곡기는 `measure = R.bars(an, off)`(int 로 쓰이는 `Bars`: `time_signatures()`·`start(n)`·`number(t)`·`beat_in_bar`), 편집 마디 번호는 `R.bar_start`/`R.bar_number`, parts.json `bars`(화면 score-text.ts)
  - 기타 채보는 GAPS (2026-12-19): `pipeline.guitar_notes` → `score.guitar_tab`(Guitab 의 TAB 쓰기만 씀). 영상 TAB 정답 5곡 모두 Guitab 보다 나음(평균 69.3→72.4%). 못 쓰면 예전처럼 Guitab
  - `compound.py` 셋으로 나뉘는 박: 추적기가 슬로우락(♩.=72)을 ♩=108 3/4 로 잡으면 드럼·베이스가 1.5박마다 치는지 재서 큰 박을 새로 따라가 6/8 로. 마디 틱은 2880(3박) 그대로, grid `compound`, `R.Bars.name`="6/8", 빠르기표는 ♩.(`score._mark`), 반주는 아르페지오
  - `steady.py` 박 추적이 중간에 미끄러진 곡(드럼 있고 빠르기 고름, 박 간격이 15% 넘게 튄 곳이 있을 때만): 드럼·베이스 시작을 고른 간격으로 새로 따라가고 첫 박은 화음 바뀜 + 옛 마디선 다수결. 쿵짝이 이어지는 가짜 3/4 구간도 뺌. '파이프라인' 마디선이 정답 첫 박에 50/86→86/86 기계 박자로 만든 곡(댄스·반주기)은 한 간격·한 시작점으로 곡 전체를 맞춘다(`metronome`, 맞으면 정수 빠르기로 떨어짐: '아모르 파티' 132.5·미끄럼 4번 → ♩=134). 그 뒤 화음 바뀜과 베이스 바뀜이 둘 다 다른 박을 1.25배 넘게 가리키면 마디선을 옮긴다(`rebar`). 박 간격이 들쭉날쭉한 곡(고른 박 85% 미만)도 새 박이 소리 시작에 1.5배(FAR) 넘게 잘 맞으면 다시 따라간다('꿈꾸던 어른': 드럼이 들어온 뒤 박 간격 0.62~1.02초로 튀고 3/4 가짜 구간 → 72 고른 박, 소리 맞음 6.95→11.4). 드럼 없는 앞뒤는 추적한 박을 살려 잇는다(`keep_ends`; 안 그러면 기타 전주가 어긋나고 끝 20초가 빠짐). grid `backbeat`(마디마다 스네어·킥 세기)로 `rhythm.has_backbeat` 가 스네어 2·4박 / 1·3박, 킥 1·3박 / 2·4박이 둘 다 1.2배 이상인지 보고, 그러면 16분이 많아도 두 배로 안 늘린다(곡 전체 `tempo_scale`, 구간 `fast_sections` 둘 다 — 느린 록 발라드 72 를 144 로 적던 것)
  - 음악적 해석 (3-18, 2026-12-20 사용자 지시): 코드는 소리의 음 성분 + 채보한 반주 음표(`chords.add_notes`, 절반씩; 반주가 두 음 넘게 적힌 박은 N.C. 아님) + 되풀이되는 구간끼리 나눠 보기(`share_repeats`, 앞뒤 8박 닮음 0.8) → 비터비. 베이스가 3화음의 6도면 그 음이 근음(`by_bass`: Bm+G# = G#m7b5). 채보한 베이스 음표까지 섞으면 오히려 떨어졌다
    - 노래하는 곡인데 기타·피아노가 안 잡히고 나머지 소리가 12% 넘으면(신스 반주) YourMT3+ 로 들어 한 파트로(`multi.backing`). 겹친 옥타브·베이스와 같은 음은 빼고 한 번에 4음까지(`multi.thin`). 다악기 모델이 들은 파트는 analysis `heard`
    - 드럼 음 길이는 다음 타까지(박은 안 넘음, `rhythm.clean_drums`) — 16분음표+16분쉼표로 쪼개지 않는다
  - 코드·조: 코드 진행으로 조를 다시 봄(`chords.key_from_chords`), 단조의 딸림화음은 장3화음·V7 우대. 반주 음원에서 베이스·드럼만 감지되면 가장 큰 음 있는 악기를 넣음(`pipeline.LEAD_FLOOR`)
  - `bench.py` 정답 묶음 자동 채점: `sample/bench/<곡>/`(meta.json 정답 = 영상 악보에서 옮긴 코드·멜로디·피아노 음·박 위치, audio, stems, analysis.json — 커밋 금지). `python engine/bench.py`(빠른, 12곡 ~5분: 지금 chords.py 로 코드 다시 뽑기 + 편곡 오류 검사) / `--full`(Modal 에서 처음부터 채보) / `--song` / `-v`(틀린 코드). 결과는 `sample/bench/history.jsonl`, 지난번보다 2점 넘게 떨어지면 ▼·경고·종료 코드 1. **엔진을 고친 뒤 배포 전에 돌릴 것.** 새 곡 추가: 폴더 + meta.json. 정답 종류: `timed`(빠르기 일정한 반주 음원, 박 시각 t0+i*beat 로 코드·마디선을 엄격히 채점 — t0·beat 는 원음 화음 성분에 맞춰 구할 것, 우리 박에 맞추면 틀림), `tab`(영상 TAB 음)
  - `hands.py`·`playable.py` 사람이 칠 수 있게 (2026-12-19): `playable.py 악보.musicxml` 은 완성 악보를 실제 초로 펼쳐 악기별(피아노 손 폭·이동, 프렛 손 폭, 관악기 숨, 빠르기, 음역) 무리인 자리를 센다. `hands.fit_hands` 한 손(장9도)에 안 닿는 피아노 음을 다른 손으로, 그래도 넓으면 `score.build_part` 가 굴려 치는 표시, `hands.breathe` 관악기 8초마다 숨 자리. 음은 빼지 않음. 12곡 × 편성 6 × 난이도 2 시험 `sample/play_all.py`: 편성별 평균 99.1~100%
  - `crnn.py` 우리가 다듬은 채보 모델 (2026-12-20): 반주 음원 멜로디(`lead`, 베이스·드럼 뺀 스템 합)와 기타(`guitar`, 기타 스템). 가중치는 Modal Volume `sori-models`(`/models/<kind>.pth`, 무엇인지는 같은 이름 .json) — `train_lead_app.publish` 로만 올림, 저장소에 안 넣음. 없거나 실패하면 예전 방식(YourMT3+·GAPS). 학습한 가중치를 첫 가중치와 섞어야(멜로디 7:3, 기타 5:5) 실제 곡에서 좋다: 학습한 것만 쓰면 기타는 오히려 떨어짐
  - Demucs 는 씨앗을 고정(`pipeline.separate`): 전에는 같은 곡도 돌릴 때마다 분리가 조금 달라 박자 추적까지 바뀜('이루어질 수 없는 사랑' 마디선 100↔29%). 6/8 판정(`compound.by_section`)은 48박 구간마다 재서 가운데값
  - `train_lead_app.py` 모델 학습 (별도 Modal 앱 `sori-train-lead`, Volume `sori-train`, 운영과 무관): Lakh MIDI 를 합성한 소리로 반주 음원 멜로디(task lead)·기타(guitar) 모델을 다듬음. 채점 곡은 학습에 절대 넣지 않음. 실제 곡 채점에서 지금 엔진보다 나을 때만 연결
  - `playability.py` 연주 난이도 점검, `compare_models.py` 채보 모델 비교, `run_yourmt3.py`
  - `pipeline.py` 한 곡 처리 전체(ffmpeg→Demucs→Guitab→운지→악보→PDF; `--sources guitar`면 분리 생략), `modal_app.py` Modal 배포 정의
  - 악기 자동 감지: sources 를 비우면 Demucs 뒤 `stem_levels`(0.5초 칸별 에너지 비율) → `detect_sources`(ACTIVE_SHARE·PRESENT_FRACTION)로 들리는 악기(보컬·기타·베이스·드럼·피아노)만 채보. 기타가 없으면 Guitab 을 건너뛰고 박자는 원음 전체에서(`make_grid(..., guitar=False)`). 피아노는 Basic Pitch 다성(`score.poly_events`) → 총보 큰보표, 편집 역할 이름 `piano`. 결과 summary 의 `stem_levels` 로 판정 근거 확인
  - `lyrics.py` 가사: 가사 악보(사진·PDF → AI 가 읽은 글, `lyrics_sheet`)가 있을 때만 총보 보컬 음표에 싣는다. 음원에서 받아 적은 글자(Whisper turbo, analysis.json `lyrics`/`lyrics_heard`)는 틀려서 싣지 않고 부른 위치 맞추기(`apply_sheet`)에만 쓴다 (사용자 결정 2026-12-15)
  - 링크 채보(2-4): `POST /jobs/link`(url 폼) → 변환 컨테이너가 yt-dlp 로 소리만 받아 같은 파이프라인. 받은 소리는 변환 뒤 지움. 유튜브는 Modal IP 를 "로봇 확인"으로 막아 실패함(우회하지 않기로 함, 사용자에게 이유 표시). `yt_probe.py` 는 그 실측 스크립트. 유튜브 대안은 화면의 🎙 탭 소리 녹음(Chat.tsx, PC 크롬·엣지 화면 공유 + MediaRecorder) — `web/scripts/diag-record.mjs` 로 시험
  - `requirements.txt` 엔진 의존성 (Python 3.11, Linux)
- `web/` — Next.js 화면 (Vercel 프로젝트 `sori-score`, 팀 saerons-projects-5494f259). 메인(`app/page.tsx`)은 왼쪽 대화(`Chat.tsx`) + 오른쪽 악보 패널(1024px 미만은 "대화 | 악보" 탭). 대화 도구는 `api/chat/route.ts`(ask_choices·start_transcription·rearrange·read_score·edit_score), 수정은 `POST /jobs/{id}/edit`(Modal)로 제자리 재생성 → `status.version` 이 오르면 `ResultPanel` 이 악보를 다시 받음. 배포 주소 https://soriscore.com (Vercel에서 구입, www→대표 주소 308), 예비 주소 https://sori-score-sooty.vercel.app
  - 악보 보기 오선보 / TAB / 오선+TAB (`lib/tab.ts`, ResultPanel "보기"): 기타·베이스·우쿨렐레 파트에 화면에서 줄·프렛을 매김(서버 MusicXML 엔 운지 없음, 예전 곡도 됨). 오선+TAB 의 복사 보표 이름은 "TAB" 이고 재생에서 뺀다(`playback.ts parseMidi`)
  - 대화 기록에서 도구 호출 결과가 빠지면 API 가 400 → `route.ts repairToolPairs` 가 채움 ("대화를 이어가지 못했습니다" 원인, 2026-12-16)
  - `src/app/api/tickets`(회원이면 곡 1개 차감 후 plan=member, 비회원 plan=preview)·`api/account`(되돌리기)·`api/jobs/[id]/unlock` 서버 토큰은 여기서만 사용. `scripts/e2e.mjs` 배포 사이트 끝-끝 시험
  - 회원: `src/lib/auth.ts`(브라우저, 구글·카카오) · `server-auth.ts`(사용자 토큰으로 DB 함수 호출, 비밀 키 안 씀) · `app/admin` 관리 화면
- `supabase/migrations/` — 회원 DB(profiles·conversions·DB 함수). 운영 설정 절차는 `docs/SUPABASE_SETUP.md`. 로컬은 Docker + `npx supabase start`
- 보관: 완성 악보는 사용자가 지울 때까지 보관, 원본(input.*·page_*)은 변환 직후 + 매일 cleanup 에서 삭제, 비회원 맛보기만 30일. 회원이 직접 올린 곡은 편곡 참고용 소리만 `jobs/<id>/sound.m4a` 로 남김(3-10, `keeps_sound`·`KEEP_SOUND_FROM` = 2026-12-16 부터, 사용자 결정으로 7일 공지 없이 시작; `DELETE /jobs/{id}/sound`). 작업 상태는 Modal Dict(7일 미사용 시 만료) + Volume `jobs/<id>/status.json`(영구) — `_job_status()` 로 읽을 것
  - 악보 작업실 (3-14, `components/studio/`): 끝난 곡을 고르면 화면 전체로 열리고 대화창은 옆(휴대폰은 아래)에 함께 있다(`page.tsx` 의 `studio`). `CompareStrip`(원음 파형 + 마디 눈금 + 채보 음) · `Transport`(번갈아·원음·채보·같이, 느리게, 반복, 파트 켜고 끄기) · `BarEditor`("음 목록": 음·코드 고치기) · `ArrangePanel`(조옮김·빠르기·반주법·파트 빼기·편성 바꾸기). 셈은 `lib/studio.ts`(`applyEdits` = 서버 edits.py 의 화면판, 같이 고칠 것), 소리는 `lib/compare-player.ts`(느리게는 음높이 유지 WSOLA). 고친 것은 화면에서 바로 들리고 "악보에 적용"을 눌러야 서버로 간다
    - 서버: `GET /jobs/{id}/timeline`(악보 틱 ↔ 원음 초, `edits.timeline`), `GET /jobs/{id}/sound`(남긴 원곡 소리, 작업 열쇠 필요·맛보기 불가). 소리가 없는 곡(2026-12-16 전·링크·비회원)은 파일을 골라 그 브라우저에서만 연다
    - 수정 추가: `add_note`·`set_length`·`transpose_song`(채보 결과를 옮긴 뒤 새 조로 편곡, parts.json `transpose`), 화음 속 한 음은 `note`(MIDI), 같은 역할이 둘이면 "accomp 2". 곡 전체 수정(`SONG_OPS`)은 새 편성에도 이어진다. 수정이 실패하면 악보는 그대로 두고 status `edit_error`
    - 탭 (3-16, 사용자 요청 "한 페이지에 다 넣지 말고 구분"): `Studio.tsx` 의 `Tab` = 악보(보고 듣기, 마디를 누르면 거기부터) · 비교 듣기(파형 + 견주어 듣기 + 악보) · 편집(음 그림 + `EditPanel` 하위 묶음 음/마디/화음·박자/반주 모양/음 목록) · 편곡 · 내려받기. **새 기능은 맞는 탭에 넣고 첫 탭(악보)은 비워 둘 것.** 적용 줄(`Pending`)은 맨 아래 한 곳. 다른 탭에서도 악보(ScoreBlock)는 가려만 두므로 `ScoreViewer` 는 폭 0 이면 재지 않는다. 휴대폰은 악보가 아닌 탭에서 대화창을 접었다가 악보로 오면 다시 연다. 작은 화면 시험 `sample/studio/small.mjs`
    - 마디 다시 듣고 고치기 (3-17, `engine/relisten.py`): 고른 마디(16마디까지)를 남겨 둔 원곡 소리에서 앞뒤 5초와 함께 잘라, 높이를 −2~+2 반음 바꾼 다섯 벌을 한 줄로 이어(`tape`) 모델에 한 번 들려주고 세 번 이상 들린 음만 남긴다(`vote`). 박자는 그 안에서 박 시각을 ±0.3박까지 다시 잡는다(`refit`, 드럼 있는 곡은 안 함). 정답 곡 실측: 음 짐노페디 96.0→98.8·'비밀' 94.5→95.3·'썸머' 87.3→87.7, 합주 5곡 평균 0.87→0.90, 기타 canon 78.2→80.9, 일부러 흔든 박 85.5→95.5. 반주 음원 멜로디(lead)만 합의가 오히려 낮아 한 번 듣기
      - 결과는 수정 하나 `heard`(채보 결과 좌표, `SONG_OPS` 라 다른 편성에도 이어짐) — `pipeline.arrange` 맨 앞 `relisten.apply` 가 채보 결과에 적용하고, 그 전에 그 마디에 한 음 수정은 뺀다. 마디 번호는 `an["bar_offset"]` 로 고정
      - 서버 `POST /jobs/{id}/relisten` {bar, bar_end, edits} → `process_relisten`(CPU; 피아노·합주는 transcribe_multi) / `relisten_stems`(GPU; 악기를 나누는 곡). 안 되거나 바뀔 것이 없으면 `edit_error` 에 까닭. 화면은 "비교 듣기" 탭의 "다시 듣고 고치기", 대화 도구는 `relisten_bars`. 악보에서 옮긴 곡·소리를 안 남긴 곡은 안 됨
      - 시험: `sample/relisten/local_test.py`(정답 곡을 마디마다), `ui.mjs`(화면·대화, web/ 에서), `live.py 파일 제목 마디…`(배포된 서버)
    - 직접 편집 (3-15, `EditPanel` + `CompareStrip` 의 `edit`): 음 그림을 크게 펼쳐 끌기(높이·자리·길이)·찍기·지우개, 고른 마디 복사·잘라내기·붙여넣기·되풀이, 화음(3도·옥타브·코드 채우기)·박자(맞추기·이어서·끊기)·반주/베이스/드럼 모양. 계산은 `lib/edit-tools.ts` 가 하고 서버에는 결과만 `write_bars`(part·bar·bar_end·notes) 한 가지로 보낸다. 겹쳐 울리지 않는 파트는 앞뒤 음을 자른다(`edits._write` = `studio.ts writeBars`, 같이 고칠 것). 노래·관악기는 `PartInfo.single` 이라 화음 도구가 꺼진다. 올린 악보 그대로(written)면 높이·지우기만
    - 편집 도구 시험: web/ 에서 `node ../sample/studio/tools_gen.mjs` 뒤 `python sample/studio/tools_check.py`(모든 도구 × 편성의 화면 결과 = 엔진 결과), 화면은 `edit_test.mjs`
    - Verovio `getTimesForElement().qfracOn` 은 값이 틀린다 → 음표 자리는 `renderToTimemap` 으로(`ScoreViewer.quarterAt`)
    - 시험: `npx next dev -p 3100` 뒤 web/ 에서 `node ../sample/studio/ui_test.mjs`(진짜 엔진을 쓰는 가짜 서버 mock.py 를 스스로 띄움), 대화는 `chat_test.mjs`
- `docs/PRD.md` — 기획 문서

## 파인튜닝 (2026-12-21, `engine/finetune.py`, 계획·약관 초안 `docs/TRAINING.md`)

YourMT3+ 를 원래 체크포인트에서 출발해 사용자가 고친 마디(`trainset.py` 묶음)로 더 훈련한다. 서비스와 따로 배포하는 Modal 앱 `sori-score-train`.

- 볼륨 (crnn 가중치 `sori-models` 와 다름, modal_app 에서는 `ft_volume`): `sori-score-jobs`(묶음 `/jobs/train/<job>/<n>.json·.flac`, 읽기만) · `sori-score-models`(`data/` YourMT3+ 형식 자료, `runs/<exp>/` 체크포인트·`train.log`·`eval.json`, `current.json` 서비스 모델)
- 서비스 `transcribe_multi` 는 `sori-score-models` 만 붙인다(사용자 파일 볼륨은 여전히 안 붙임). `current.json` 이 있으면 그 체크포인트를 `amt/logs/2024/<YMT3_CK>/checkpoints/sori_ft.ckpt` 로 링크해 읽고, 없으면 원래 모델
- 절차 (PC, `modal` CLI):
  ```
  modal deploy engine/finetune.py
  modal run engine/finetune.py::stats                         # 모인 양 (곡·묶음·분)
  modal run engine/finetune.py::prepare                       # 묶음 50개 미만이면 거절 (--force)
  modal run engine/finetune.py::train --exp ft-YYYYMMDD --steps 2000 --lr 5e-5 --bsz 4   # L4(bf16), 6시간 한도
  modal run engine/finetune.py::evaluate --exp ft-YYYYMMDD    # 검증 곡에서 원래 vs 파인튜닝 F1 (고친 구간 따로)
  modal run engine/finetune.py::promote --exp ft-YYYYMMDD     # +1점 미만이면 거절 → 그다음 bench --full 로 확인
  modal run engine/finetune.py::rollback                      # 한 단계 앞 모델 (없으면 원래 모델)
  ```
- 자료: 정답은 묶음의 `after`(잘라 낸 소리 전체, 고친 구간은 `edited`), 악기는 `programs`(역할 → GM 번호, 멜로디는 `an["lead"]` 악기 무리). 학습/검증은 **곡 단위**로 나눔(`split_of`, 10%). 2초(32000 샘플) 이하 소리는 YourMT3+ 가 못 받아 묶음은 최소 2.5초
- `train.py` 는 스페이스 판을 고쳐 쓴다(`train_script`, 바뀌면 assert 로 멈춤). 시험에서 찾은 함정:
  - 이 판의 데이터 모듈은 `-bsz` 를 무시하고 전역 `shared_cfg["BSZ"]` 를 쓴다 → 트레이너 만들기 **전에** 전역 설정을 바꾼다(`PRESET`). 캐시가 4×배치 파일을 채워야 해서 `-se` ≥ 8×bsz²
  - 학습률 일정 기본값은 10만 걸음용 → `LR_SCHEDULE` 을 걸음 수에 맞춤(예열 10%)
  - 로거가 없으면 체크포인트가 `lightning_logs/` 로 감 → `CHECKPOINT.dirpath` 를 실험 폴더로, 가중치만 저장(386MB)
  - 원래 모델은 `runs/<exp>/checkpoints/base.ckpt` 를 `exp@base.ckpt` 로 읽음. 못 찾으면 YourMT3+ 는 조용히 **처음부터** 학습 → 미리 확인하고, 로그에 "Starting from scratch" 가 있으면 결과를 버림. 옛 링크는 `_link` 가 바꿈
  - 체크포인트는 `map_location="cpu"` 로 읽음 (GPU 없는 곳·메모리)
- GPU 없이 경로 시험: `python engine/finetune_smoke.py --ymt3 <스페이스 받은 폴더>` (Python 3.11, 8GB 면 `SORI_WORKERS=0`, ~1분 15초). 배음 있는 합성음 묶음으로 prepare→train 3걸음→evaluate→promote/rollback. 순수 사인파는 모델이 못 들어 점수 0 이 나온다. 2026-12-21 결과: 원래 88.7 → 3걸음 90.0 (경로 확인용일 뿐)
- 동의 화면은 2026-12-21 추가·공개(위 `trainset.py`), 약관·개인정보처리방침에 학습 항목 게시. 문구를 바꾸면 두 페이지와 `AccountBox` 설명을 같이 고칠 것. 공개 자료(Slakh·MAESTRO 등)를 섞는 설정은 아직 없음 — 우리 자료만으로 오래 학습하면 원래 실력을 잊을 수 있으니 걸음 수를 작게, 평가·bench 로 막는다

## 엔진 파이프라인

ffmpeg(동영상→소리) → Demucs htdemucs_6s(악기 분리) → GAPS(기타 음표, 안 되면 Guitab) → 박자 위에 TAB(.gp5)
→ Basic Pitch(보컬·베이스·피아노) → Whisper(가사) → Beat This!(박자, Guitab 내부) → compound.py·steady.py(박자 바로잡기) → fingering.py → chords.py(코드 추출·정리) → rhythm.py(박자 정리) → score.py / ensemble.py
→ MuseScore 3 CLI(`mscore3 -o out.pdf in.musicxml`, 화면 없는 서버는 `QT_QPA_PLATFORM=offscreen`)

수동 실행 예:
```
python engine/fingering.py guitar.gp5 fix_easy.gp5 --mode easy
python engine/score.py --stems stems/ --guitar_gp5 fix_easy.gp5 --out 총보
python engine/analysis.py --stems stems/ --guitar_gp5 guitar.gp5 --tab_dir tab/ --out analysis.json   # 채보 결과 한 파일로
python engine/ensemble.py --analysis analysis.json --parts 4 --instrument classical --level easy --out 4중주
python engine/pipeline.py 기타솔로.mp3 --out work/ --sources guitar   # 기타 솔로: 악기 분리 생략
python engine/orchestrate.py --analysis analysis.json --parts '[{"role":"melody","instrument":"flute"},{"role":"accomp","instrument":"piano"}]' --out 편곡
python engine/pipeline.py 곡.mp3 --out work/ --arrangement trio --level easy   # 한 곡 전체 (로컬, GPU 없으면 --device cpu)
modal run engine/modal_app.py --audio 곡.mp3 --arrangement score --level easy   # Modal GPU에서 전체 실행 → out/
```

이 PC(Windows)의 Python 3.11은 PATH에 없다(`%LOCALAPPDATA%\Programs\Python\Python311\python.exe`, `modal`은 같은 곳의 `Scripts`). 엔진은 Linux(Modal)에서 돌리고, 로컬에서는 `modal` CLI만 쓴다. 다만 편곡 단계(analysis.json → 악보)는 로컬 Python 3.11에 music21·pyguitarpro·librosa가 있어 돌릴 수 있고, PDF·PNG는 `C:/Program Files/MuseScore 4/bin/MuseScore4.exe -o out.pdf in.musicxml`로 만든다. 시험용 analysis.json은 `modal volume get sori-score-jobs jobs/<id>/out/analysis.json`으로 받는다(`sample/analysis/`).
Modal은 2026-12-15 카드 등록 후 T4 GPU로 배포 중(`modal deploy engine/modal_app.py`, 100초 곡: CPU 121초 → GPU 51초, 컨테이너 첫 실행은 약 94초). `SORI_GPU=cpu`는 시험용.
`modal deploy` 뒤에도 요청을 계속 받는 기존 API 컨테이너는 새 코드로 바뀌지 않는다. 확인 전에 2~3분 요청을 멈춰 컨테이너가 내려가게 둘 것(`/health`의 origins 로 새 버전 판별). Windows 셸에서는 `PYTHONIOENCODING=utf-8` 없이 `modal` 출력이 cp949 오류로 끊길 수 있다.

## 규칙

- **들은 음을 그대로 받아 적지 않고 음악으로 해석해서 채보한다** (사용자 지시 2026-12-20). 사람이 채보할 때처럼 조·코드·마디 구조·되풀이를 보고 판단한다. 채보 결과를 고치거나 새 채보 기능을 넣을 때는 먼저 그 악보에서 어디가 음악적으로 어색한지(마디선이 화음 바뀌는 자리와 맞는지, 코드 진행이 말이 되는지, 되풀이되는 곳끼리 같은지, 리듬이 읽히는지, 한 악기가 칠 수 있는지) 보고 나서 고친다. 다만 근거(소리·음표·되풀이)가 있을 때만 바로잡고, 없는 음을 지어내지 않는다.
- 민감정보는 `.env`에만. `.env`는 커밋 금지(`.gitignore` 등록됨). 키 목록은 `.env.example`.
- `sample/`(저작권 시험 음원과 결과물)은 커밋 금지.
- 모델 가중치(.pth, .safetensors, .onnx)는 커밋하지 않고 첫 실행 때 내려받는다 (huggingface.co, dl.fbaipublicfiles.com).
- 배포: 화면은 Vercel, 엔진은 Modal(GPU). 검색 노출 체크리스트는 PRD "배포·검색 노출" 섹션.
- 사용자는 한국어로 소통하며, 한 번에 한 단계씩 진행하는 것을 선호한다.
