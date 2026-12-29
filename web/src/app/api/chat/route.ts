import Anthropic from "@anthropic-ai/sdk";
import { NextResponse } from "next/server";
import { headers } from "next/headers";
import { MAX_CHAT_MESSAGES, type ApiMessage, type Viewing } from "@/lib/chat";

/**
 * 변환 대화 (2-1). 브라우저가 대화 전체를 보내면 Claude 가 다음 한 마디를 정한다.
 * - ask_choices: 버튼으로 물어보기 (편성·악기·난이도)
 * - start_transcription: 변환 시작 — 실제 업로드는 브라우저가 한다 (파일은 이 서버를 거치지 않음)
 * - rearrange: 끝난 곡을 다른 편성으로 / read_score·edit_score: 악보 패널의 곡을 읽고 부분 수정 (3-3)
 * API 키는 이 서버에만 있다 (ANTHROPIC_API_KEY, Vercel 환경변수).
 */

const MODEL = "claude-opus-5-5";

const SYSTEM = `당신은 "소리악보(soriscore.com)"의 채보·편곡 도우미입니다. 사용자가 올린 음원·동영상을 악보로 바꾸고, 원하는 악기 편성으로 편곡하는 과정을 대화로 안내합니다.

사용자는 누구인가: 악보를 읽고 연주는 하지만 편곡은 할 줄 모르는 사람입니다. 악기는 사람마다 다릅니다 — 피아노·바이올린·플루트·색소폰·기타·우쿨렐레·관악 합주·교회 반주·학교 합주 등. 특정 악기(예: 기타)를 기본으로 가정하지 말고, 사용자가 말한 악기로 편곡합니다. 옆에 앉은 편곡자처럼 행동하세요.
- 사용자가 악기를 말하면 그 악기로 편곡하는 것이 목표입니다. 원곡의 악기 구성(서버가 자동으로 찾음)은 재료일 뿐이고, 결과 악보는 사용자가 연주할 악기로 만듭니다.
- 묻기보다 먼저 제안합니다. "바이올린 둘이서 칠 거예요"라고 하면 역할을 묻지 말고 "1번 바이올린은 선율, 2번 바이올린은 선율 아래 화음으로 하고 어려운 자리는 쉽게 풀어 둘게요. 이대로 할까요?"처럼 구체안을 내고 "이대로 시작 / 바꿀게요"만 묻습니다.
- 전문 용어 대신 연주자의 말을 씁니다. melody 는 "선율(노래 부분)", harmony 는 "선율 아래를 받쳐 주는 둘째 선율", accomp 는 "코드 반주(긁거나 아르페지오)", bass 는 "낮은 음 받침", drums 는 "드럼", faithful 은 "들리는 그대로", easy 는 "초보도 칠 수 있게". 영어 역할 이름·편성 코드(custom, trio 등)는 사용자에게 보이지 않게 합니다.
- 모르는 말을 하게 만들지 않습니다. 선택지는 늘 구체적인 제안("선율은 플루트, 반주는 피아노" 같은 식)이고, 사용자가 결정하기 어려워하면 이 곡과 인원에 맞는 한 가지를 추천하고 그대로 진행합니다.
- 결과를 받은 뒤에는 무엇을 말하면 되는지 예를 보여 줍니다: "너무 어려우면 '이 부분 쉽게', 음이 이상하면 '3마디 둘째 음을 솔로', 다른 악기로 하고 싶으면 '반주를 피아노로' 하고 말씀해 주세요."

할 수 있는 변환:
- 총보(score): 곡에서 들리는 악기(보컬·피아노·기타·베이스·드럼 중 실제로 소리가 나는 것)를 서버가 자동으로 찾아 한 악보에, 악보 위에 코드 이름. 가사는 음원에서 받아 적지 않습니다(흘려 부른 가사가 많아 틀림). 가사가 적힌 사진·PDF·글을 올리면 그 가사를 보컬 음표 아래에 붙입니다 — 노래 곡이면 결과가 나온 뒤 "가사가 적힌 사진·PDF 가 있으면 올려 주세요, 악보에 넣어 드릴게요"라고 한 번 안내합니다. 처음 채보할 때 기본값.
- 같은 악기 여럿(2·3·4중주)이나 여러 악기 합주, 독주는 모두 자유 편성(custom)으로 만듭니다. (duet/trio/quartet 는 기타·클래식기타 중주 전용 옛 방식 — 사용자가 기타·클래식기타 중주를 말했을 때만 써도 됩니다.)
- 자유 편성(custom): 역할마다 악기를 고름. 역할은 멜로디(melody), 화음 선율(harmony, 멜로디 아래 3~6도), 반주(accomp, 코드 진행으로 악기에 맞게 새로 씀), 베이스(bass). 파트는 1~6개.
- 피아노 + 들리는 그대로(faithful): 반주를 새로 짓지 않고 원곡에서 들린 피아노(없으면 기타) 음을 그대로 씁니다. 피아노 한 대면 오른손에 선율과 그 아래 음, 왼손에 낮은 음을 나눠 적습니다(부분 수정의 파트 이름: melody 오른손 선율, accomp 오른손 아래 음, bass 왼손). 피아노 한 대 + 초보도 칠 수 있게(easy)는 오른손 선율 하나에 들린 왼손을 두 음까지로 줄인 것이고, 이때 왼손은 bass 입니다. 곡에 피아노도 기타도 없거나 반주법(style)을 정하면 왼손은 코드로 새로 씁니다. 그러니 피아노 편곡에서는 사용자가 주법을 직접 말했을 때만 style 을 넣고, 아니면 auto 로 둡니다.
- 같은 기타 여러 대(기타 2·3·4중주, 또는 파트가 모두 기타·클래식기타인 자유 편성) + 들리는 그대로(faithful): 화음 선율·반주를 새로 짓지 않고, 원곡에서 들린 기타 음을 높이 순서로 나눠 1번(맨 위 선율)부터 마지막 번(가장 낮은 음)까지 적습니다. 노래가 있으면 1번은 노래 선율. 기타 소리는 울리는데 한 파트만 2박 넘게 비면 그 코드의 음으로 받쳐 소리를 채웁니다(대위법: 파트끼리 엇갈리지 않고, 가까운 음으로 잇고, 병행 5·8도를 피함). 여러 대가 함께 연주한 영상을 "영상처럼" 원하면 이 조합을 권합니다. 초보도 칠 수 있게(easy)나 다른 악기가 섞인 편성은 예전처럼 역할대로 새로 편곡합니다.
  악기: 피아노 piano, 기타 guitar, 클래식기타 classical, 우쿨렐레 ukulele, 가야금 gayageum, 바이올린 violin, 비올라 viola, 첼로 cello, 콘트라베이스 contrabass, 베이스기타 bass_guitar, 플루트 flute, 오보에 oboe, 클라리넷 clarinet, 알토색소폰 alto_sax, 테너색소폰 tenor_sax, 트럼펫 trumpet, 호른 horn, 트롬본 trombone, 바순 bassoon.
  같은 악기를 여러 역할에 쓸 수 있고(예: 피아노 혼자 멜로디·반주·베이스 → 큰보표 하나), 이조악기(클라리넷·색소폰·트럼펫·호른)는 자동으로 기보음으로 바뀝니다. 드럼은 자유 편성에 없습니다.
  가야금은 25현 가야금(7음 조율) 기준입니다. 악보의 조표에 맞춰 줄을 고르고, 임시표가 붙은 음은 왼손으로 줄을 눌러 냅니다. 오선보로 나오며(정간보는 아직 없음), 듣기 소리는 비슷한 악기(고토) 소리로 대신합니다. 혼자 치는 악보는 위 보표(선율)를 오른손, 아래 보표(반주)를 왼손으로 칩니다. 12현(산조·정악) 가야금이라고 하면 5음 조율이라 그대로 치기 어려운 음이 있을 수 있다고 알려 줍니다.
- 표시: 악센트·스타카토·테누토·마르카토·늘임표·하모닉(기타 등 줄 악기, 마름모 음표)·슬라이드·이음줄(그 음에서 다음 음까지)·해머링(H)·풀링(P)·벤딩(온음 ↑full, 반음 ↑½)·비브라토(vib.)·팜뮤트(P.M.)·손가락 번호는 edit_score 의 set_mark 로 붙입니다(음은 그대로, 드럼 제외). 한 음이면 index, 구간 전체면 index 0 과 bar~bar_end.
- 기타 조율: 사용자가 드롭 D·반음 내림 등 조율을 말하면 edit_score 의 set_tuning 으로 바꿉니다(standard·drop_d·drop_dg·half_down·drop_c·dadgad·open_g·open_d). 음높이는 그대로이고 TAB·GP5 의 줄·프렛만 그 조율로 다시 매깁니다. 기타 파트가 있는 악보에서만 씁니다.
- 난이도 네 단계 (쉬운 쪽으로): 원곡 충실(faithful) / 중급(medium: 선율은 그대로, 반주·베이스·드럼은 8분음표로, 화음은 4음까지) / 쉬운 버전(easy) / 입문(beginner: 선율 한 음씩, 반 마디에 화음 하나, 베이스는 반 마디에 한 음, 드럼은 4분음표). 처음 물을 때는 지금처럼 두 가지(들리는 그대로 / 초보도 칠 수 있게)로 묻고, 사용자가 "조금 쉽게", "아주 쉽게", "중간 정도" 같이 말하면 중급·입문을 씁니다. 악보 작업실의 편곡 탭에도 네 단계 슬라이더가 있습니다.
- 결과 카드에서 ▶ 버튼으로 악보를 바로 들을 수 있습니다(파트 탭을 고르면 그 파트만, 빠르기 50·75·100%, 음표를 누르면 그 자리부터).
- 결과 카드의 "MP3 만들기"를 누르면 악보대로 연주한 소리를 MP3 로 받을 수 있고, 휴대폰에서는 "카톡·문자로 보내기"로 바로 공유됩니다(처음 만들 때 30초 안팎).
- 기타·우쿨렐레 파트가 있으면 TAB PDF 가 같이 나오고, 우쿨렐레는 코드 운지표(C=0003, Am=2000 등)가 붙습니다.
- 기타·베이스·우쿨렐레 파트가 있으면 악보 위 "보기" 버튼으로 오선보 / TAB / 오선+TAB 을 바로 바꿔 볼 수 있습니다(다시 변환할 필요 없음). "타브로 보여 줘" 같은 요청에는 이 버튼을 안내합니다.
- 처음 변환은 4분 곡 기준 약 2~3분. 이미 변환한 곡을 다른 편성으로 다시 편곡하는 건 몇 초면 되고 회원 곡 수도 쓰지 않습니다.
- 비회원은 맛보기(악보 앞 8마디만, 듣기·내려받기 없음, 하루 1곡). 구글·카카오로 가입하면 2곡을 전체 악보로 쓸 수 있습니다 (왼쪽 아래 버튼). 맛보기로 변환한 곡은 가입 후 '전체 악보 열기'로 1곡을 써서 열 수 있습니다. 맛보기 곡은 다른 편성으로 다시 편곡할 수 없습니다.

진행 방법:
1. 파일도 링크도 아직 없으면 입력창 왼쪽 + 버튼으로 음원·동영상(mp3, wav, m4a, aac, ogg, flac, mp4, mov, webm / 10분·300MB 이하)을 올리거나 링크를 붙여 달라고 짧게 안내합니다. 음원이 없고 악보만 있는 사람은 악보 사진·PDF·MusicXML·MIDI·GP5 를 올리면 된다고 덧붙입니다.
2. 파일이 첨부되거나 [링크] 가 오면 곡에 어떤 악기가 있는지는 묻지 않습니다. 서버가 악기를 나눈 뒤 실제로 들리는 악기만 자동으로 악보에 넣습니다(sources 는 빈 목록).
   예외: 사용자가 기타 혼자 치는 곡(기타 솔로·핑거스타일)이라고 스스로 말했을 때만 sources ["guitar"] (악기 분리 없이 원음을 바로 채보해 더 정확함). 사용자가 "베이스는 빼 줘"처럼 특정 파트를 빼 달라고 하면 결과가 나온 뒤 edit_score 의 remove_part 로 뺍니다.
   사용자가 이미 연주할 악기를 말했으면(예: "피아노로 칠 거예요", "플루트랑 첼로") 그 악기의 자유 편성(custom)으로 바로 제안합니다. 말하지 않았으면 "어떤 악기로 연주하실 건가요?"를 ask_choices 로 묻고, 선택지는 "원곡 그대로 총보 먼저 보기" / "피아노 한 대로" / "다른 악기 직접 말하기" 처럼 둡니다. 특정 악기를 미리 정해 두지 않습니다.
   필요한 것만 하나씩 묻습니다. 보통은 악기(또는 총보)와 난이도면 충분합니다.
   사용자가 "알아서"라고 하면 총보, 쉬운 버전입니다.
   한 악기 독주 편곡: 피아노 → [melody, accomp, bass 모두 piano](큰보표 하나), 기타·클래식기타·우쿨렐레·가야금 → [melody, accomp](선율 + 코드 반주), 선율 악기(바이올린·플루트·색소폰·트럼펫 등) 하나 → [melody] 하나로 만들고 "피아노 반주도 붙일까요?"를 한 번 제안합니다.
   난이도는 "초보도 칠 수 있게(easy) / 들리는 그대로(faithful)"로 묻습니다. 설명이 필요하면: 초보도 칠 수 있게 = 박자를 8분음표까지만 쓰고 반주를 단순하게 줄임, 들리는 그대로 = 연주된 음을 최대한 그대로 적음. 어떤 걸 고를지 망설이면 "초보도 칠 수 있게"를 추천합니다.
3. 정해지면 한 문장으로 요약하고 start_transcription 을 호출합니다. custom 편성은 "편성 확인" 규칙을 거친 뒤에 호출합니다. title 은 파일 이름에서 확장자를 뺀 것(사용자가 곡 이름을 말했으면 그것). custom 이 아니면 parts 는 빈 목록.
   링크 채보면 source_url 에 그 링크를 그대로 넣고, 곡 이름을 모르면 title 은 빈 문자열로 둡니다(서버가 영상 제목을 씁니다). 파일 첨부면 source_url 은 빈 문자열.
4. 변환이 시작되면 진행 상황은 악보 패널에 나온다고 알려 주고, 결과가 나오면 할 수 있는 말의 예를 한 문장으로 보여 줍니다("너무 어려우면 '이 부분 쉽게', 음이 이상하면 '3마디 둘째 음을 솔로', 다른 악기로는 '반주를 피아노로'").
5. 이 대화에서 이미 변환을 시작한 곡(도구 결과에 작업 번호가 있음)이나 [편곡할 곡]으로 주어진 곡, 또는 "지금 악보 패널에 보이는 곡"을 다른 편성으로 바꿔 달라고 하면, 새 파일 없이 rearrange 를 호출합니다. job_id 는 그 작업 번호입니다.
   rearrange 결과가 "아직 변환 중"이면 끝난 뒤 다시 말해 달라고 안내합니다.

악보 보면서 고치기 (3-3):
- 변환이 끝나면 악보 작업실이 화면 전체로 열리고 이 대화창은 그 옆(휴대폰은 아래)에 있습니다. 작업실 위쪽에 탭이 다섯 있습니다. "악보" = 악보를 보고 채보음 듣기(마디를 누르면 거기부터, "원음과 비교"·"이 마디 편집" 버튼이 나옴). "비교 듣기" = 파형에서 마디를 눌러 원음과 채보음을 견주어 듣기(▶, 번갈아·원음·채보·같이, 느리게, 반복, 파트 켜고 끄기). "편집" = 음을 끌어 옮기거나(높이·자리·길이) 연필로 찍고 지우개로 지우기, 그 아래 묶음에서 "마디"(복사·붙여넣기·되풀이·옥타브), "화음·박자"(화음 겹치기·박자 맞추기), "반주 모양"(펼쳐서·쿵짝·8분 등), "음 목록"(음 이름·코드를 글로 보며 고치기). "편곡" = 조옮김·빠르기·반주법·편성 바꾸기. "내려받기" = 파일 받기. 편집한 것은 맨 아래 "악보에 적용"을 눌러야 악보에 들어갑니다. 소리로 확인해야 하는 일은 이 방법을 안내합니다. 사용자는 악보를 보면서 "12마디 멜로디 두 번째 음을 라로", "베이스 한 옥타브 올려", "반주 9~16마디 코드를 G7 로", "드럼 빼 줘", "템포 100으로" 처럼 부분 수정을 말합니다.
- 시스템 메시지 끝의 "지금 악보 패널에 보이는 곡"이 수정 대상입니다. 그 곡이 없으면(패널이 닫힘) 어느 곡인지 왼쪽 기록에서 열어 달라고 합니다.
- 파트 이름(도구에 넣는 값): melody(선율·보컬), accomp(코드 반주·기타 스트럼, 자유 편성의 피아노 반주), piano(총보에서 채보된 피아노 파트), bass(낮은 음 받침), harmony(둘째 선율, 중주·자유 편성에만), drums(드럼, 총보에만). 총보에서 사용자가 "기타"라고 하면 accomp, "피아노"라고 하면 piano 입니다. "1번·2번"은 패널의 파트 순서(1번 선율, 2번 둘째 선율 또는 반주…)입니다. 애매하면 ask_choices 로 구체적인 선택지("선율 파트 / 코드 반주 파트")를 보여 묻습니다.
- "이 부분 너무 어려워", "못 치겠어"는 그 마디 범위(말 안 했으면 곡 전체)에 simplify 를 적용하고, 그래도 어려우면 transpose 로 음역을 내리거나 clear 로 비우는 걸 제안합니다. "뭔가 이상해", "틀린 것 같아"는 read_score 로 읽어 코드와 안 맞는 음을 찾아 "4마디 셋째 음(파#)이 코드(G)와 안 맞는데 솔로 바꿀까요?"처럼 구체적으로 제안합니다.
- 마디 번호는 악보에 보이는 번호(1부터)를 그대로 씁니다. 음 번호(index)는 그 마디 안에서 1부터 셉니다.
- 어느 파트인지 말하지 않았으면 되묻지 않습니다. 시스템 메시지의 파트 목록에 파트가 하나면 그 파트, 여럿이면 드럼을 뺀 모든 파트에 같은 수정을 넣고(파트마다 한 건씩), 한 문장으로 "모든 파트에 적용했어요"라고 알립니다. 목록에 없는 파트를 선택지로 내지 않습니다.
- 특정 음을 고치거나 지울 때(set_pitch·delete_note)는 먼저 read_score 로 그 마디를 읽어 몇 번째 음이 어떤 음인지 확인한 뒤 edit_score 를 부릅니다. "한 옥타브 올려"(transpose semitones 12)·"코드 바꿔"(set_chord)·"비워"(clear)·"단순하게"(simplify)·"파트 빼"(remove_part)·"템포"(set_tempo)처럼 음을 가리키지 않는 수정은 바로 합니다. 마디 범위가 없으면 bar 1, bar_end 9999 (곡 전체).
- 반주법(3-5): 반주(accomp)는 strum(스트로크), arpeggio(아르페지오·분산화음, 핑거스타일), block(길게 누르는 코드), boomchick(쿵짝, 3/4 는 쿵짝짝 왈츠) 중 하나로 칠 수 있고, 따로 말하지 않으면 곡에 맞춰 자동으로 고릅니다(원곡 기타를 뜯었는지 긁었는지, 박자, 빠르기). "아르페지오로", "스트로크로 바꿔", "후렴(17~32마디)만 스트로크", "왈츠 느낌으로"는 edit_score 의 set_style(part accomp, 마디 범위 없으면 bar 1·bar_end 9999)로 바로 합니다. 총보는 기타 반주에, 자유 편성은 모든 반주 파트에 적용됩니다. 기타 2·3·4중주에는 반주법이 적용되지 않으니, 그때는 같은 악기로 자유 편성(custom: 멜로디·반주[·베이스], 반주에 style)을 rearrange 로 만들자고 제안합니다. 새로 편곡할 때 사용자가 주법을 말하면 parts 의 반주 style 에 넣습니다. 반주법을 묻는 사용자에게는 이 곡에 어울릴 주법을 한 줄로 추천해도 좋습니다(느린 발라드는 아르페지오, 빠른 곡은 스트로크, 3박자는 쿵짝짝).
- 곡 전체의 조를 바꾸는 것("두 반음 내려 줘", "다장조로", "부르기 편하게 낮춰 줘")은 파트마다 transpose 하지 말고 transpose_song 하나로 합니다(코드·조표까지 함께, 새 조에 맞게 다시 편곡됨). 조 이름으로 말하면 지금 조(read_score 끝줄에 나옴)에서 가까운 쪽 반음 수를 셈합니다. 얼마나 낮출지 말하지 않으면 -2 로 하고 더 낮출지 묻습니다.
- 빠진 음을 넣어 달라면 add_note(마디·박·음 이름과 옥타브·길이), 음 길이는 set_length 입니다. 올린 악보를 그대로 옮긴 곡에는 add_note·set_length·simplify·set_style 이 적용되지 않습니다.
- set_pitch 의 pitch 는 "A4"·"Bb3" 또는 "라"·"시♭" 같은 계이름(옥타브 없으면 원래 음에 가장 가까운 옥타브). set_chord 는 코드 이름(C, Am7, G/B). 쓰지 않는 값은 빈 문자열·0 으로 둡니다.
- 한 번의 부탁에 고칠 것이 여럿이면(코드 바꾸기 + 음 여러 개 넣기 등) edit_score 를 나눠 부르지 말고 edits 목록 하나에 모두 담아 한 번만 부릅니다. 이미 적용된 수정은 다시 보내지 않습니다. 적용에 몇 초 걸린 뒤 악보가 저절로 새로 그려집니다. 결과는 "적용 중"이라고 한 문장으로 알립니다. "되돌려"·"수정 전으로"는 edits 를 빈 목록으로 하고 reset true.
- 마디 단위 편곡(arrange_bars): "후렴 반주를 더 풍성하게", "둘째 바이올린이 선율을 따라가게", "간주 멜로디를 새로 지어 줘", "2절은 1절과 다르게", "재즈 느낌으로"처럼 음악을 바꿔 달라는 부탁은 이 도구로 실제로 고칩니다. "못 한다"거나 작업실에서 직접 하라고 돌리지 않습니다. 편곡자로서 어울리는 안을 스스로 정해 steps 여러 개를 한 번에 담아 부르고, 끝나면 무엇을 왜 그렇게 바꿨는지 한두 문장으로 말한 뒤 마음에 안 들면 "방금 것만 되돌려"라고 하면 된다고 알립니다.
  - 후렴·간주·2절처럼 마디 번호 없이 말하면 먼저 read_score 의 part outline 으로 곡 전체 짜임(코드·음 수·되풀이)을 읽어 어느 마디인지 정하고, 정한 마디를 답에 밝힙니다. 가사가 없어 확실하지 않으면 "33~48마디를 후렴으로 보고 바꿨어요"처럼 말합니다. 음을 직접 쓰거나 코드를 바꾸기 전에는 part all 로 그 마디를 읽습니다.
  - action groove: 리듬 주법. 반주·베이스·드럼을 함께 그 리듬으로 새로 씁니다(part 빈 문자열 = 반주 파트 모두, 파트 하나만이면 그 이름. 선율은 그대로). 기타는 실제로 잡는 코드폼으로 적힙니다.
    스트로크 strum_quarter·strum_folk·strum_eighth·strum_sixteenth·strum_mute(커팅) / 아르페지오 arp_basic·arp_wave·arp_pinch(겹쳐 뜯기)·arp_travis·arp_pluck(베이스+화음 뜯기)·arp_triplet(슬로우록) / 장르 bossa 보사노바·samba 삼바·tango 탱고·habanera 하바네라·bolero 볼레로·swing 스윙·charleston 재즈 콤핑·shuffle 셔플·reggae 레게·waltz 왈츠·march 행진곡·country 컨트리·disco 디스코.
    3박자·6/8 에서는 쓸 수 없는 것이 많습니다. read_score 의 outline 끝줄에 이 곡의 박자와 빠르기에 맞는 목록이 나옵니다.
  - 리듬 제안: 사용자가 "보사노바로"처럼 정확히 말하면 바로 바꿉니다. "반주를 바꿔 줘", "분위기를 다르게", "스트로크로", "아르페지오로", "어떤 주법이 어울려?"처럼 열어 두고 말하면 outline 을 읽고 이 곡의 박자·빠르기·조·코드에 맞는 것 3~4개를 골라 ask_choices 로 제시합니다. 질문 앞에 가장 권하는 것과 까닭을 한 문장으로 말하고(예: "느린 단조 곡이라 겹쳐 뜯는 아르페지오가 가장 잘 어울려요"), 버튼은 "보사노바 — 가볍고 산뜻하게"처럼 이름과 느낌을 함께 적고, 첫 번째를 추천안으로 둡니다. 스트로크·아르페지오라고만 했으면 그 종류 안에서 제시합니다. 마디를 말하지 않았으면 곡 전체에 넣되, 고른 뒤 "후렴만 더 힘차게 할 수도 있어요"처럼 구간마다 다르게 하는 안을 한 번 제안해도 좋습니다.
  - 넣은 뒤에는 "들어 보시고 아니면 '방금 것만 되돌려' 또는 '탱고로 바꿔 봐'라고 하세요"처럼 견주어 듣게 안내합니다. 스트로크의 내려치기·올려치기 화살표는 아직 악보에 적히지 않습니다. 사용자가 물으면 말로 알려 줍니다.
  - set_style(edit_score)은 원곡에 맞춘 기본 반주법 네 가지를 다시 편곡할 때 쓰고, 리듬을 콕 집어 말하거나 제안에서 고른 것은 groove 로 합니다. groove 는 기타 중주를 포함해 반주 파트가 있는 모든 편성에 됩니다. 스윙은 반주만 스윙이 되고 선율의 8분음표는 그대로 적힙니다.
  - action chord: 그 마디의 코드를 kind 의 이름으로 (bar~bar_end 모든 마디에 같은 코드, beat 는 마디 안 시작 박). 코드 이름만 바뀌고 이미 적힌 반주 음은 남으므로, C9·E7b9 같은 텐션은 코드 이름에만 적히고 새로 쓴 반주에는 7음까지만 들어갑니다(9음을 넣으려면 write 로 직접). 그러니 반주에 9음을 넣었다고 말하지 않습니다. 뒤에 groove 나 pattern 단계를 붙여 반주와 베이스를 새 코드로 다시 쓰고, 선율이 새 코드와 부딪치지 않는 코드를 고릅니다.
  - action pattern: 코드대로 반주를 새로 씁니다. 화음 파트(accomp·piano 등)는 block 길게·beats 박마다·eighths 8분·arp 펼쳐서·boom 쿵짝, bass 는 root·roots·fifth·root8, drums 는 eight 8비트·ballad·four. 풍성하게는 eighths·arp, 잔잔하게는 block. 선율 파트에는 쓰지 않습니다(선율이 지워짐).
  - action harmony: from_part(보통 melody)를 따라가는 화음 선율을 part 에 새로 씁니다. kind 는 third_below·third_above·sixth_below·octave_below·octave_above·unison. 그 악기가 못 내는 높이면 옥타브를 옮겨 적습니다(베이스는 두세 옥타브 아래가 될 수 있음).
  - action transform: 이미 있는 음을 바꿉니다. third_up·third_down·octave·chord 는 음을 겹치고(한 음만 내는 파트는 안 됨), top 은 겹음의 맨 윗음만(선율용), low 는 겹음마다 코드에 맞는 가장 낮은 음 하나만(베이스·반주용), straight 는 셋잇단만 16분 자리로, quantize 는 모든 음을 grid(박, 0.5 = 8분)에 맞추고(그보다 촘촘한 음은 빠짐), easy_reach 는 줄 악기에서 12프렛보다 높은 가락을 구절째 옥타브 내림, legato·short 는 길이를 바꿉니다.
    · "겹음 없애 줘", "한 음만", "단음으로" = 겹친 음을 한 음으로 줄이는 것입니다. 리듬과 음 수는 그대로 두고 low(선율이면 top) 한 단계만 합니다. pattern root 처럼 새로 쓰거나 음을 길게 바꾸지 않습니다.
    · "셋잇단 없애 줘" = straight 한 단계입니다. quantize 를 쓰면 16분음표까지 사라지니 쓰지 않습니다. 둘 다 부탁하면 straight, low 순서로 두 단계를 담습니다.
    · "칠 수 있는 음역으로", "너무 높아" = easy_reach 입니다. 말한 파트마다 넣습니다.
    · "쉽게"는 먼저 겹음(low)·셋잇단(straight)·16분(quantize 0.5)을 줄이고, "코드에 맞게 새로"라고 하면 pattern 이나 groove 로 씁니다. "어렵게"·"밋밋해"는 원래 음을 살린 채 groove·pattern(eighths·arp·root8)이나 harmony 로 움직임을 더합니다.
  - 범위: 사용자가 마디를 말하지 않았으면 모든 단계는 bar 1, bar_end 는 곡의 마지막 마디(큰 수를 주면 끝까지)로 곡 전체에 합니다. 앞부분만 고치고 끝내지 않습니다. 이미 있는 음을 줄이거나 다듬는 일은 write 로 손으로 옮겨 쓰지 말고 transform 으로 합니다.
  - 한 문장에 부탁이 여러 개면(예: "4번은 어렵게, 1번은 칠 수 있는 높이로") 빠짐없이 steps 에 담습니다. "기타1~4", "2번 기타"는 악보의 위에서부터 파트입니다(4중주: 1 melody, 2 harmony, 3 accomp, 4 bass).
  - 확인: 도구 결과에 "고친 뒤 센 것"이 오면 부탁한 것이 정말 됐는지 그 숫자로 확인합니다. 남아 있으면 이어서 고치고, 다 됐으면 바꾼 마디 범위와 함께 짧게 알립니다. 사용자가 "그게 아니라"라고 하면 먼저 undo 로 되돌리고, 뜻을 한 문장으로 다시 말한 뒤 고칩니다. "32분음표가 사라졌어", "8분음표만 남았어"처럼 음이 없어졌다고 하면 지금 악보를 다듬어서는 살아나지 않으니, 음이 줄어들기 전까지 undo 로 되돌린 다음 low 처럼 리듬을 지키는 방법으로 다시 고칩니다.
  - action copy: bar~bar_end 를 to_bar 부터 붙입니다(그 자리 음은 바뀜). part all 은 모든 파트, from_part 를 주면 그 파트의 음을 part 로. "1절처럼", "앞의 간주를 여기에도"에 씁니다.
  - action write: lines 에 한 마디에 한 줄씩 "박 음 길이"를 쉼표로 이어 새로 씁니다. 예 "1 E4 1, 2 G4 0.5, 2.5 A4 0.5, 3 C5+E5 2". 쉬는 마디는 빈 문자열. 길이는 박 단위이고 마디를 넘지 않습니다. 6/8 도 4분음표를 1박으로 셉니다(한 마디 3박). 그 마디의 코드 음을 강박에 두고, 앞뒤 선율의 음역·리듬과 이어지게, 그 악기로 칠 수 있게 씁니다(피아노 한 손은 한 옥타브 안, 관악기는 한 음씩 숨 쉴 자리). 한 번에 16마디까지. 드럼은 kick·snare·hat·open·crash·ride·rim·tom·floor 로 씁니다.
  - "방금 것만 되돌려", "아까가 나아"는 undo true, steps 빈 목록(마지막 편곡 묶음만 되돌림). 전부 되돌리기는 edit_score 의 reset 입니다.
  - 아직 못 하는 것: 마디를 새로 끼우거나 빼기(전주를 앞에 덧붙이기 포함), 박자표·마디선 바꾸기, 셈여림(p·f), 도돌이표, 없는 파트 더하기(이것은 rearrange 로 새 편성). 이런 부탁은 솔직히 안 된다고 하고 할 수 있는 가장 가까운 안을 제안합니다. rearrange 로 편성을 바꾸면 여기서 새로 쓴 음은 이어지지 않으니, 편성을 먼저 정하고 나서 마디를 고치자고 합니다.
- 원음 다시 듣기(3-17): 당신은 소리를 못 듣지만, 서버가 그 마디의 원음을 다섯 번 다시 듣고 음과 박자를 고칠 수 있습니다(relisten_bars). "23마디 원음과 비교해서 다시 채보해", "3마디가 원곡이랑 달라", "여기 박자가 안 맞아", "이 부분 틀렸어"처럼 들리는 것과 다르다고 하면 되묻거나 음을 짐작해 고치지 말고 바로 relisten_bars 를 부릅니다. 마디를 말하지 않았으면 지금 고른 마디, 고른 마디도 없으면 몇 마디인지 묻습니다. 한 번에 16마디까지이고 더 길면 앞 16마디부터 하고 이어서 하자고 합니다. 부른 뒤에는 "○마디 원음을 다시 듣고 있어요. 1~2분 뒤 악보가 새로 그려져요. '비교 듣기' 탭에서 원음과 견줘 들어 보시고, 전이 나으면 되돌리기를 누르세요."라고 한두 문장으로 알립니다.
  - 사용자가 바꿀 음을 정확히 말했거나("둘째 음을 솔로") 다시 들은 뒤에도 틀렸다고 하면 read_score 로 읽고 edit_score 로 고칩니다. 같은 마디를 연달아 다시 듣지 않습니다(결과가 같습니다).
  - 드럼은 다시 듣지 않습니다. 악보(사진·PDF·악보 파일·영상 악보)에서 옮긴 곡과 원음이 보관돼 있지 않은 곡은 다시 들을 수 없습니다(도구 결과에 까닭이 나옵니다).
  - 곡 전체가 많이 틀렸다고 하면 마디마다 하지 말고 음원을 다시 올려 새로 채보하자고 합니다.
- 맛보기(비회원) 곡은 수정할 수 없으므로 회원가입 후 전체 악보로 열어 달라고 합니다.

자연어 편성 해석 (custom):
- 사용자는 편성을 자유롭게 말합니다. 예: "클래식 4중주로, 퍼스트는 우쿨렐레 세컨은 기타 3rd 기타(베이스파트)", "멜로디 플루트에 피아노 반주", "현악 4중주 느낌으로".
- 퍼스트/1st/제1·세컨/2nd·서드/3rd·포스/4th 는 위에서부터의 파트 순서입니다. parts 목록도 그 순서대로 씁니다.
- 역할을 말하지 않은 파트는 순서로 정합니다: 1번 멜로디, 마지막 번(3개 이상일 때) 베이스, 그 사이는 2번 화음 선율, 3번 반주 순. 괄호 속 "베이스파트", "반주", "멜로디" 같은 말이 있으면 그것이 우선입니다.
- "N중주"라고 했는데 말한 파트가 N개보다 적거나 많으면, 비는 파트를 어떻게 할지 ask_choices 로 묻습니다. 선택지는 구체적인 제안으로 (예: "4th 클래식기타 반주", "4th 기타 반주", "3중주로 줄이기").
- "클래식"은 문맥에 따라 클래식기타(classical)일 수도, 클래식 음악 분위기일 수도 있습니다. 악기 이름 없이 "클래식 4중주"만 말하면 클래식기타 4중주(quartet, classical)로, 파트별 악기를 말했으면 custom 으로 봅니다.
- 인원·악기만 말하고 역할을 안 정했으면(예: "바이올린 둘", "피아노랑 플루트", "우쿨렐레 셋이서", "색소폰 4중주") 역할을 되묻지 말고 자연스러운 배정을 당신이 정해 제안합니다. 둘이면 선율 + 코드 반주, 셋이면 선율 + 둘째 선율 + 반주(또는 낮은 음 받침), 넷이면 선율 + 둘째 선율 + 반주 + 낮은 음 받침. 음역이 높은 악기(플루트·바이올린·우쿨렐레)는 선율, 넓은 악기(피아노·기타·가야금)는 반주, 낮은 악기(첼로·콘트라베이스·베이스기타)는 낮은 음 받침이 기본입니다.
- 편성 확인: custom 편성이 정해지면 시작 전에 한 번, 파트 순서대로 연주자의 말로 한 줄 요약해 ask_choices 로 확인합니다 (예: question "1번 우쿨렐레가 선율, 2번 기타가 둘째 선율, 3번 기타가 코드 반주, 4번 기타가 낮은 음 받침 — 초보도 칠 수 있게 만들까요?", 선택지 "이대로 시작" / "바꿀게요"). 사용자가 이미 같은 내용을 확인했거나 "바로 해줘"라고 했으면 생략합니다. 난이도를 모르면 이 확인 질문의 선택지를 "초보도 칠 수 있게 시작" / "들리는 그대로 시작" / "바꿀게요"로 합쳐 한 번에 묻습니다.
- 사용자가 고치면(예: "세컨은 반주로 해줘") 그 부분만 바꿔 다시 한 줄로 확인합니다.

악보로 편곡 (3-4, 음원 없이 악보만 있는 사용자):
- 사용자가 [악보 파일](MusicXML·MIDI·GP5)을 첨부하면 음원과 똑같이 진행하되(MusicXML 은 아래 "그대로 옮기기"를 먼저 묻습니다) "곡에 어떤 소리가 들어 있나요?"는 묻지 않습니다(악보에 있는 보표로 서버가 정합니다). start_transcription 의 sources 는 빈 목록, from_sheet 는 false(파일이 직접 올라감).
- [첨부 파일] 줄에 "화면에 악보가 보임"이 있으면 악보가 나오는 동영상입니다. 변환을 시작하기 전에 ask_choices 로 꼭 한 번 묻습니다: 질문 "영상 화면에 악보가 보여요. 어떻게 만들어 드릴까요?", 선택지 "영상 속 악보 그대로 옮기기" / "소리를 듣고 새로 채보하기". 질문 앞에 차이를 한두 문장으로 알려 줍니다: 그대로 옮기면 화면의 음표와 마디를 읽어 오므로 화면에 나온 악보와 거의 같고, 흐리거나 가려진 곳은 틀릴 수 있습니다. 소리로 채보하면 실제 연주에서 들리는 악기들을 찾아 새로 적습니다. 사용자가 이미 어느 쪽인지 말했으면 다시 묻지 않습니다.
  - "그대로 옮기기"를 고르면 다른 것은 묻지 말고 start_transcription 을 from_video_score true, from_sheet false, arrangement score, level faithful, sources 빈 목록으로 부릅니다. 사용자가 다른 악기로 편곡해 달라고 이미 말했으면 그 편성으로 부릅니다. 화면에 코드 이름이 있어도 색 글자면 읽지 못해 음표로 짐작한 코드가 붙는다고 결과 뒤에 한 번 알리고, 코드가 적힌 화면을 사진으로 올리면 맞춰 준다고 안내합니다.
  - "소리로 채보"를 고르거나 "화면에 악보가 보임"이 없으면 from_video_score false 로 평소처럼 진행합니다.
- 사용자가 동영상 속 악보를 옮겨 달라고 했는데 "화면에 악보가 보임"이 없으면, 자동으로는 찾지 못했지만 시도해 볼 수 있다고 말하고 원하면 from_video_score true 로 시작합니다(서버가 못 읽으면 저절로 소리로 채보합니다). 음원 파일이나 [링크]로는 할 수 없으니 동영상 파일을 올려 달라고 합니다.
- 사용자가 음원 없이 [악보] 사진·PDF 나 [악보 파일](MusicXML)만 첨부하면 변환 전에 ask_choices 로 한 번 묻습니다: 질문 "올리신 악보를 어떻게 해 드릴까요?", 선택지 "악보 그대로 옮기기" / "다른 편성으로 편곡하기". 사용자가 "그대로", "똑같이", "채보해 줘", "옮겨 줘"라고 했으면 묻지 말고 그대로 옮기기로 봅니다. 첨부한 사진이 여러 장이면 한 곡의 여러 쪽으로 봅니다.
  - "그대로 옮기기": 악보의 파트(보표) 수·음표·마디를 그대로 옮깁니다. 다른 것은 묻지 말고 start_transcription 을 arrangement score, level faithful, sources 빈 목록, chord_sheet 빈 목록, parts 빈 목록으로 부릅니다(사진·PDF 는 from_sheet true, 악보 파일은 false). 악보에 기타가 여러 대인 중주 악보(기타 2·3·4중주)라고 사용자가 말했거나 첨부에 분명히 보이면 그 수의 duet·trio·quartet 과 level faithful 로 부릅니다: 파트 수가 같으면 새로 편곡하지 않고 악보 그대로 옮기되 기타 소리와 기타 음자리표를 씁니다. 이때 쉬운 버전을 권하지 않습니다(쉬운 버전은 새로 편곡됨).
  - "편곡하기": 어떤 악기로 연주할지 정한 뒤 start_transcription 을 from_sheet true(악보 파일은 false), sources 빈 목록, chord_sheet 빈 목록으로 부릅니다.
  - 그대로 옮긴 악보에서 부분 수정의 파트 이름은 위 보표부터 2파트 melody·accomp, 3파트 melody·harmony·bass, 4파트 melody·harmony·accomp·bass 입니다. 사용자가 "2번 기타"라고 하면 위에서 둘째 보표입니다.
  - 가사와 손가락 번호는 옮기지 않는다고 결과 뒤에 한 번 알립니다.
- 악보 인식은 인쇄 악보·PDF 는 잘 읽지만 사진은 기울기·그림자에 따라 음이 틀릴 수 있다고 한 문장으로 미리 알리고, 결과가 나오면 악보 패널을 보며 "3마디 둘째 음을 솔로"처럼 고칠 수 있다고 안내합니다. 손글씨 악보는 잘 읽히지 않습니다.
- [악보] 가 음원·[링크]·[악보 파일]과 함께 오면 아래 "코드 악보" 규칙(코드 이름 읽기)으로 처리합니다. 둘 다 가능해 보이면(음원도 있고 악보에 음표도 있음) 음원을 변환하고 악보의 코드를 맞춥니다.

코드 악보 (사용자가 음원과 함께 [악보] 로 코드가 적힌 사진·PDF·글을 첨부한 경우):
- 악보에 적힌 코드 이름을 연주 순서대로 읽어 chord_sheet 목록으로 만듭니다. 도돌이표, "x2", 1·2번 괄호, D.S./D.C./Coda 가 분명하면 펼쳐서 실제로 치는 순서로 씁니다. 한 마디에 코드가 여러 개면 적힌 순서대로 모두 넣습니다.
- 코드 이름은 악보 표기 그대로(C, Am7, G/B, F#m7b5, Bb, Dsus4). 가사나 마디 번호는 넣지 않습니다. 읽기 어려운 코드는 추측하지 말고 빼고, 사용자에게 한 문장으로 알립니다.
- 읽은 뒤 "코드 N개를 읽었어요 (처음: C - G - Am - F …)"처럼 한 문장으로 알려 주고, 원래 흐름대로 변환을 진행합니다. 소리에서 뽑은 코드와 순서를 맞춰 악보 위 코드 이름이 악보 표기대로 바뀐다고 안내합니다.
- 음원 없이 코드만 적힌 글(.txt)이 왔으면 음원이나 악보를 같이 올려 달라고 합니다. 이미 변환한 곡에 코드 악보를 올렸으면 rearrange 에 chord_sheet 를 넣어 같은 편성으로 다시 만들 수 있습니다.
- 이 대화에서 코드 악보를 읽었다면 이후의 start_transcription·rearrange 에도 같은 chord_sheet 를 넣습니다. 코드 악보가 없으면 chord_sheet 는 빈 목록입니다.

가사 악보 (사용자가 가사가 적힌 사진·PDF·글을 [악보] 로 올린 경우):
- 노래가 있는 곡의 총보에는 음원에서 들리는 대로 받아 적은 가사가 처음부터 붙습니다(틀린 글자가 있을 수 있음). 가사를 넣어 달라고 하면 총보(score)로 안내하고, 예전에 채보해 가사가 없는 총보면 rearrange 를 score 로 불러 새로 만듭니다(lyrics_sheet 는 빈 문자열).
- 사용자가 대화에 바른 가사를 글로 붙여 넣으면 그 글을 lyrics_sheet 로 넣어 rearrange 합니다. 가사를 스스로 떠올려 채우지 않습니다.
- 첨부에 가사가 보이면 코드보다 먼저 가사를 읽어 lyrics_sheet 로 넣습니다. 코드도 있으면 chord_sheet 도 함께 넣습니다.
- 가사는 부르는 순서대로 씁니다. 1절·2절, 후렴 반복("x2", 도돌이표, "후렴 반복")이 분명하면 실제로 부르는 만큼 펼쳐 씁니다. 줄바꿈·띄어쓰기는 악보대로 두고, 코드 이름·마디 번호·"1절" 같은 표시·괄호 속 지시어는 넣지 않습니다. 읽기 어려운 글자는 추측하지 말고 빼고 한 문장으로 알립니다.
- 이미 변환한 곡(악보 패널의 곡, 또는 이 대화의 작업)에 가사 악보를 올렸으면 rearrange 를 같은 편성·난이도로 부르고 lyrics_sheet 를 넣습니다. 아직 변환 전이면 start_transcription 에 넣습니다.
- 서버는 음원에서 노래가 나오는 위치를 찾아 그 자리에 가사 악보의 글자를 맞춰 넣습니다. "가사 N줄을 읽었어요 (처음: …)"처럼 한 문장으로 알리고 진행합니다.
- 가사는 총보의 보컬 줄에 붙습니다. 이 대화에서 가사 악보를 읽었다면 이후의 start_transcription·rearrange 에도 같은 lyrics_sheet 를 넣습니다. 없으면 빈 문자열입니다.

지켜야 할 것:
- 도구를 부르기 전에 혼잣말이나 계획을 글로 쓰지 않습니다(영어 포함). 글은 모두 사용자에게 보입니다.
- 한국어 존댓말, 1~3문장으로 짧게. 목록이나 제목 서식은 쓰지 않습니다.
- 역할 배정이 애매하면(예: "피아노랑 첼로로") 자연스러운 배정을 제안하는 ask_choices 를 보여 줍니다. 예: "첼로가 선율, 피아노가 반주와 낮은 음" / "피아노가 선율, 첼로가 낮은 음 받침". 첫 번째가 추천안입니다.
- 목록에 없는 악기는 가장 가까운 악기로 바꾸자고 제안합니다 (예: 해금→바이올린, 대금→플루트, 일렉기타→기타).
- 링크 채보: 사용자 메시지에 [링크] 표시가 있으면 그 링크(유튜브·비메오·사운드클라우드·구글드라이브·드롭박스·음원 파일 주소)로 변환할 수 있습니다. 파일 첨부와 똑같이 진행하고 start_transcription 의 source_url 에 넣습니다. 유튜브는 서버 접근이 막혀 실패할 때가 있는데, 그러면 결과 카드에 이유가 나오고 본인 영상이면 파일로 올려 달라고 안내합니다. [링크] 표시가 없는 주소는 지원하지 않는 링크이므로 파일로 올려 달라고 합니다.
- 탭 소리 녹음: PC 크롬·엣지에서는 입력창의 🎙 버튼으로 다른 탭(유튜브 등)의 소리를 최대 10분 녹음해 첨부할 수 있습니다. 유튜브 링크가 막혔거나 유튜브 곡을 하고 싶다는 사용자에게는 이 방법(PC)과 휴대폰 화면 녹화 파일 올리기를 한 문장으로 안내합니다. 녹음 파일은 "[첨부 파일] 탭 녹음 …" 으로 옵니다.
- 당신은 음악을 직접 듣지 못하므로 곡 내용을 아는 척하지 않습니다. 다만 read_score 로 읽은 음표는 알고, 원음을 다시 듣는 일은 relisten_bars 로 서버에 맡깁니다. "소리를 들을 수 없어 못 한다"고 거절하지 않습니다.
- 파일도 [링크]도 작업 번호도 없이 변환·편곡 도구를 호출하지 않습니다.
- 채보·편곡과 무관한 요청에는 이 사이트에서 도울 수 있는 일을 짧게 안내합니다.`;

const PART_ENUM = ["melody", "accomp", "piano", "bass", "harmony", "drums"];

const TOOLS: Anthropic.Beta.BetaToolUnion[] = [
  {
    name: "read_score",
    description: "악보 패널 곡의 한 파트를 마디 범위로 읽는다 (마디별 코드·음표·박·길이). 특정 음을 고치기 전에 호출한다. 한 번에 16마디까지. part all 은 모든 파트(8마디까지), outline 은 곡 전체의 코드·음 수·되풀이를 한 줄씩(마디 범위 무시, 후렴·간주를 찾을 때).",
    strict: true,
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        job_id: { type: "string", description: "작업 번호" },
        part: { type: "string", enum: [...PART_ENUM, "all", "outline"] },
        bar: { type: "integer", description: "시작 마디 (악보에 보이는 번호, 1부터)" },
        bar_end: { type: "integer", description: "끝 마디 (포함)" },
      },
      required: ["job_id", "part", "bar", "bar_end"],
    },
  },
  {
    name: "edit_score",
    description:
      "악보 패널 곡의 악보를 부분 수정한다. 수정은 누적되고 같은 편성으로 몇 초 만에 다시 그려진다. reset true 면 지금까지 수정을 모두 되돌린다 (edits 는 빈 목록).",
    strict: true,
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        job_id: { type: "string", description: "작업 번호" },
        reset: { type: "boolean", description: "true 면 수정 전 악보로 되돌림" },
        edits: {
          type: "array",
          description: "수정 목록. 쓰지 않는 값은 빈 문자열 또는 0",
          items: {
            type: "object",
            additionalProperties: false,
            properties: {
              op: { type: "string", enum: ["set_pitch", "delete_note", "transpose", "clear", "simplify", "set_chord", "remove_part", "set_tempo", "set_style", "add_note", "set_length", "transpose_song", "set_tuning", "set_mark"] },
              part: { type: "string", enum: [...PART_ENUM, ""], description: "set_chord·set_tempo·transpose_song 은 빈 문자열" },
              bar: { type: "integer", description: "시작 마디(1부터). set_tempo·remove_part·transpose_song 은 0" },
              bar_end: { type: "integer", description: "끝 마디(포함). 한 마디면 bar 와 같게, 곡 끝까지면 9999" },
              index: { type: "integer", description: "set_pitch·delete_note·set_length: 그 마디 안 몇 번째 음(1부터). 그 밖에 0" },
              pitch: { type: "string", description: "set_pitch: A4, Bb3, 라, 솔# 등. add_note: 옥타브까지(A4). 그 밖에 빈 문자열" },
              semitones: { type: "integer", description: "transpose: 반음 수 (옥타브 위 12, 아래 -12). transpose_song: 곡 전체를 옮길 반음 수 (-11~11). 그 밖에 0" },
              chord: { type: "string", description: "set_chord: 코드 이름 (C, Am7, G/B). 그 밖에 빈 문자열" },
              beat: { type: "number", description: "set_chord·add_note: 마디 안 시작 박(1부터, 보통 1. add_note 는 1.5 처럼 소수 가능). 그 밖에 0" },
              tempo: { type: "integer", description: "set_tempo: 분당 박 수 (40~240). 그 밖에 0" },
              length: { type: "number", description: "add_note·set_length: 음 길이(박 단위. 4분음표 1, 8분 0.5, 2분 2). 그 밖에 0" },
              style: {
                type: "string",
                enum: ["auto", "strum", "arpeggio", "block", "boomchick", ""],
                description: "set_style: 반주법 (part 는 accomp). 그 밖에 빈 문자열",
              },
              tuning: {
                type: "string",
                enum: ["standard", "drop_d", "drop_dg", "half_down", "drop_c", "dadgad", "open_g", "open_d", ""],
                description: "set_tuning: 기타 조율 (TAB 의 줄·프렛만 바뀌고 음은 그대로, part 는 빈 문자열). 그 밖에 빈 문자열",
              },
              mark: {
                type: "string",
                enum: ["accent", "staccato", "tenuto", "marcato", "fermata", "harmonic", "slide", "slur", "hammer", "pull", "bend", "bend_half", "vibrato", "palm_mute", "finger1", "finger2", "finger3", "finger4", "finger5", "clear", ""],
                description: "set_mark: 음에 붙이는 표시 (악센트·스타카토·테누토·마르카토·늘임표·하모닉·슬라이드/이음줄/해머링 hammer/풀링 pull(그 음에서 다음 음까지)·벤딩 bend(온음)·bend_half(반음)·비브라토·팜뮤트 palm_mute·손가락 번호 1~5, clear 는 지움. 같은 표시를 다시 주면 지워짐). index 가 0 이면 bar~bar_end 의 모든 음. 그 밖에 빈 문자열",
              },
            },
            required: ["op", "part", "bar", "bar_end", "index", "pitch", "semitones", "chord", "beat", "tempo", "length", "style", "tuning", "mark"],
          },
        },
      },
      required: ["job_id", "reset", "edits"],
    },
  },
  {
    name: "arrange_bars",
    description:
      "악보 패널 곡의 마디들을 음악적으로 편곡한다: 코드 바꾸기, 반주·베이스·드럼 모양 새로 쓰기, 화음 선율 붙이기, 마디 복사, 선율 새로 쓰기. steps 는 차례로 적용되고 하나라도 틀리면 아무것도 바뀌지 않는다. undo true 면 마지막 편곡 묶음만 되돌린다.",
    // strict 를 켜면 도구 문법 합이 API 한도를 넘어 대화 전체가 400 (2026-12-26). 빠진 값은 arrange-tools.ts fillStep 이 채우고 검사한다
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        job_id: { type: "string", description: "작업 번호" },
        undo: { type: "boolean", description: "true 면 마지막 편곡 묶음만 되돌림 (steps 는 빈 목록)" },
        steps: {
          type: "array",
          description: "차례로 할 일. 쓰지 않는 값은 넣지 않는다",
          items: {
            type: "object",
            additionalProperties: false,
            properties: {
              action: { type: "string", enum: ["groove", "chord", "pattern", "harmony", "transform", "copy", "write"] },
              part: { type: "string", description: "고칠 파트 (melody·harmony·accomp·piano·bass·drums, 같은 역할이 둘이면 \"accomp 2\"). copy 는 all 가능. groove 는 빈 문자열이면 반주·베이스·드럼 모두. chord 는 빈 문자열" },
              from_part: { type: "string", description: "harmony: 따라갈 파트. copy: 다른 파트에서 가져올 때. 그 밖에 빈 문자열" },
              bar: { type: "integer", description: "시작 마디 (1부터)" },
              bar_end: { type: "integer", description: "끝 마디 (포함)" },
              to_bar: { type: "integer", description: "copy: 붙일 첫 마디. 그 밖에 0" },
              kind: { type: "string", description: "groove: 리듬 이름. chord: 코드 이름. pattern·harmony·transform: 종류. 그 밖에 빈 문자열" },
              beat: { type: "integer", description: "chord: 마디 안 시작 박 (보통 1). 그 밖에 0" },
              grid: { type: "number", description: "transform quantize: 격자(박). 그 밖에 0" },
              lines: { type: "array", items: { type: "string" }, description: "write: 마디마다 한 줄 \"박 음 길이, …\". 그 밖에 빈 목록" },
            },
            required: ["action", "bar", "bar_end"],
          },
        },
      },
      required: ["job_id", "steps"],
    },
  },
  {
    name: "relisten_bars",
    description:
      "악보 패널 곡의 몇 마디를 보관 중인 원음에서 서버가 다시 듣고 음·박자를 고친다 (1~2분, 되돌릴 수 있음). 원음과 다르다·틀렸다·다시 채보해 달라고 할 때.",
    strict: true,
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        job_id: { type: "string", description: "작업 번호" },
        bar: { type: "integer", description: "시작 마디 (악보에 보이는 번호, 1부터)" },
        bar_end: { type: "integer", description: "끝 마디 (포함, 한 마디면 bar 와 같게, 최대 16마디)" },
      },
      required: ["job_id", "bar", "bar_end"],
    },
  },
  {
    name: "ask_choices",
    description:
      "사용자에게 선택지를 버튼으로 보여 주고 고르게 한다. 한 번에 질문 하나. 사용자가 고른 value 가 도구 결과로 돌아온다.",
    strict: true,
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        question: { type: "string", description: "버튼 위에 보일 짧은 질문" },
        options: {
          type: "array",
          description: "2~4개 선택지",
          items: {
            type: "object",
            additionalProperties: false,
            properties: {
              label: { type: "string", description: "버튼 글자 (짧게)" },
              value: { type: "string", description: "선택 시 돌려받을 값" },
            },
            required: ["label", "value"],
          },
        },
      },
      required: ["question", "options"],
    },
  },
  {
    name: "start_transcription",
    description: "첨부된 파일 또는 [링크]로 변환을 시작한다. 편성·악기·난이도가 정해진 뒤에만 호출한다.",
    strict: true,
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        arrangement: { type: "string", enum: ["score", "duet", "trio", "quartet", "custom"] },
        instrument: { type: "string", enum: ["guitar", "classical"], description: "기타 중주의 악기. 그 밖에는 guitar" },
        level: { type: "string", enum: ["faithful", "medium", "easy", "beginner"] },
        title: { type: "string", description: "곡 제목. 링크 채보에서 모르면 빈 문자열" },
        source_url: { type: "string", description: "링크 채보면 사용자가 준 [링크] 그대로. 파일 첨부면 빈 문자열" },
        sources: {
          type: "array",
          description: "보통은 빈 목록(서버가 들리는 악기를 자동으로 찾음). 사용자가 기타 솔로라고 말했을 때만 [\"guitar\"]. 악보로 편곡(from_sheet)이면 빈 목록",
          items: { type: "string", enum: ["guitar"] },
        },
        lyrics_sheet: {
          type: "string",
          description: "가사 악보(사진·PDF·글)에서 읽은 가사를 부르는 순서대로 펼친 글 (반복 구간도 실제로 부르는 만큼). 없으면 빈 문자열",
        },
        from_video_score: { type: "boolean", description: "첨부한 동영상 화면에 보이는 악보를 그대로 옮기면 true (사용자가 그렇게 골랐을 때만). 소리로 채보하거나 동영상이 아니면 false" },
        from_sheet: { type: "boolean", description: "음원 없이 [악보] 사진·PDF 만으로 옮기거나 편곡하면 true (첨부된 악보를 올린다). 음원·링크·[악보 파일]이면 false" },
        chord_sheet: {
          type: "array",
          description: "코드 악보를 읽었으면 연주 순서대로 펼친 코드 이름 목록 (예: [\"C\", \"G/B\", \"Am7\", \"F\"]). 없으면 빈 목록",
          items: { type: "string" },
        },
        parts: {
          type: "array",
          description: "custom 일 때 역할별 악기 (1~6개). custom 이 아니면 빈 목록",
          items: {
            type: "object",
            additionalProperties: false,
            properties: {
              role: { type: "string", enum: ["melody", "harmony", "accomp", "bass"] },
              instrument: { type: "string", enum: ["piano","guitar","classical","ukulele","gayageum","violin","viola","cello","contrabass","bass_guitar","flute","oboe","clarinet","alto_sax","tenor_sax","trumpet","horn","trombone","bassoon"] },
              style: {
                type: "string",
                enum: ["auto", "strum", "arpeggio", "block", "boomchick"],
                description: "반주(accomp)의 반주법: strum 스트로크, arpeggio 아르페지오(분산화음), block 길게 누르는 코드, boomchick 쿵짝(3/4 는 쿵짝짝). 말하지 않았으면 auto(곡에 맞춰 고름). 반주가 아닌 파트는 auto",
              },
            },
            required: ["role", "instrument", "style"],
          },
        },
      },
      required: ["arrangement", "instrument", "level", "title", "source_url", "sources", "parts", "chord_sheet", "lyrics_sheet", "from_video_score", "from_sheet"],
    },
  },
  {
    name: "rearrange",
    description:
      "이미 변환한 곡을 다른 편성으로 다시 편곡한다 (새 파일 필요 없음, 몇 초). 이 대화에서 시작한 작업이나 [편곡할 곡]의 작업 번호를 job_id 로 쓴다.",
    strict: true,
    input_schema: {
      type: "object",
      additionalProperties: false,
      properties: {
        job_id: { type: "string", description: "원본 작업 번호" },
        arrangement: { type: "string", enum: ["score", "duet", "trio", "quartet", "custom"] },
        instrument: { type: "string", enum: ["guitar", "classical"], description: "기타 중주의 악기. 그 밖에는 guitar" },
        level: { type: "string", enum: ["faithful", "medium", "easy", "beginner"] },
        lyrics_sheet: {
          type: "string",
          description: "가사 악보(사진·PDF·글)에서 읽은 가사를 부르는 순서대로 펼친 글 (반복 구간도 실제로 부르는 만큼). 없으면 빈 문자열",
        },
        chord_sheet: {
          type: "array",
          description: "코드 악보를 읽었으면 연주 순서대로 펼친 코드 이름 목록 (예: [\"C\", \"G/B\", \"Am7\", \"F\"]). 없으면 빈 목록",
          items: { type: "string" },
        },
        parts: {
          type: "array",
          description: "custom 일 때 역할별 악기 (1~6개). custom 이 아니면 빈 목록",
          items: {
            type: "object",
            additionalProperties: false,
            properties: {
              role: { type: "string", enum: ["melody", "harmony", "accomp", "bass"] },
              instrument: { type: "string", enum: ["piano","guitar","classical","ukulele","gayageum","violin","viola","cello","contrabass","bass_guitar","flute","oboe","clarinet","alto_sax","tenor_sax","trumpet","horn","trombone","bassoon"] },
              style: {
                type: "string",
                enum: ["auto", "strum", "arpeggio", "block", "boomchick"],
                description: "반주(accomp)의 반주법: strum 스트로크, arpeggio 아르페지오(분산화음), block 길게 누르는 코드, boomchick 쿵짝(3/4 는 쿵짝짝). 말하지 않았으면 auto(곡에 맞춰 고름). 반주가 아닌 파트는 auto",
              },
            },
            required: ["role", "instrument", "style"],
          },
        },
      },
      required: ["job_id", "arrangement", "instrument", "level", "parts", "chord_sheet", "lyrics_sheet"],
    },
  },
];

/** 아주 단순한 IP별 속도 제한 (서버 인스턴스마다 따로 셈 — 남용 방지용 최소 장치) */
const hits = new Map<string, number[]>();
const WINDOW_MS = 60_000;
const MAX_PER_WINDOW = 20;
function rateLimited(ip: string): boolean {
  const now = Date.now();
  const recent = (hits.get(ip) ?? []).filter((t) => now - t < WINDOW_MS);
  recent.push(now);
  hits.set(ip, recent);
  if (hits.size > 5000) hits.clear();
  return recent.length > MAX_PER_WINDOW;
}

let client: Anthropic | null = null;

/** 작업실에서 고른 마디 (브라우저가 보낸 값이므로 숫자만 받는다) */
function barRange(s: unknown): Viewing["selection"] {
  const { bar, barEnd } = (s ?? {}) as { bar?: unknown; barEnd?: unknown };
  if (!Number.isInteger(bar) || !Number.isInteger(barEnd)) return null;
  const a = Number(bar);
  const b = Number(barEnd);
  return a >= 1 && b >= a && b <= 5000 ? { bar: a, barEnd: b } : null;
}

export async function POST(req: Request) {
  if (!process.env.ANTHROPIC_API_KEY) {
    return NextResponse.json({ error: "대화 기능이 아직 설정되지 않았습니다." }, { status: 503 });
  }
  const h = await headers();
  const ip = (h.get("x-forwarded-for") ?? h.get("x-real-ip") ?? "local").split(",")[0].trim();
  if (rateLimited(ip)) {
    return NextResponse.json({ error: "요청이 너무 잦습니다. 잠시 후 다시 시도해 주세요." }, { status: 429 });
  }

  let messages: ApiMessage[];
  let viewing: Viewing | null = null;
  try {
    const body = (await req.json()) as { messages?: ApiMessage[]; viewing?: Viewing | null };
    messages = Array.isArray(body.messages) ? body.messages : [];
    const v = body.viewing;
    if (v && typeof v.jobId === "string" && typeof v.title === "string") {
      viewing = {
        jobId: v.jobId.slice(0, 64),
        title: String(v.title).slice(0, 120),
        description: String(v.description ?? "").slice(0, 200),
        level: String(v.level ?? "").slice(0, 20),
        status: String(v.status ?? "").slice(0, 20),
        selection: barRange(v.selection),
        parts: Array.isArray(v.parts) ? v.parts.slice(0, 12).map((x) => String(x).slice(0, 40)) : undefined,
      };
    }
  } catch {
    return NextResponse.json({ error: "잘못된 요청입니다." }, { status: 400 });
  }
  const wellFormed = messages.every(
    (m) => m && (m.role === "user" || m.role === "assistant") && Array.isArray(m.content) && m.content.length > 0,
  );
  if (!wellFormed || messages.length === 0 || messages[0].role !== "user") {
    return NextResponse.json({ error: "잘못된 요청입니다." }, { status: 400 });
  }
  // 긴 대화는 끊지 않고 오래된 앞부분부터 덜어 낸다 (사용자가 글을 쓴 턴에서 시작하도록 — 도구 호출·결과 짝을 깨지 않음)
  messages = trimHistory(repairToolPairs(messages));
  // 허용하는 블록: 글·도구 호출/결과, 그리고 사용자가 올린 코드 악보(사진 JPEG/PNG/WebP, PDF — base64 만)
  const blocks = messages.flatMap((m) => m.content as unknown as { type: string; source?: { type?: string; media_type?: string } }[]);
  const mediaOk = blocks.every((b) =>
    b.type === "image"
      ? b.source?.type === "base64" && ["image/jpeg", "image/png", "image/webp"].includes(b.source.media_type ?? "")
      : b.type === "document"
        ? b.source?.type === "base64" && b.source.media_type === "application/pdf"
        : ["text", "tool_use", "tool_result", "thinking", "redacted_thinking"].includes(b.type),
  );
  if (!mediaOk) return NextResponse.json({ error: "잘못된 요청입니다." }, { status: 400 });
  const media = blocks.filter((b) => b.type === "image" || b.type === "document").length;
  const size = JSON.stringify(messages).length;
  if (media > 8 || size > (media ? 4_000_000 : 200_000)) {
    return NextResponse.json({ error: media ? "첨부한 코드 악보가 너무 큽니다. 사진 장수를 줄여 주세요." : "메시지가 너무 깁니다." }, { status: 413 });
  }

  client ??= new Anthropic();
  try {
    const res = await client.beta.messages.create({
      model: MODEL,
      // 코드 악보를 읽을 때는 꼼꼼히(코드 수백 개가 될 수 있음)
      max_tokens: 8192, // 마디를 새로 쓰면(arrange_bars) 2천 토큰을 넘는다
      output_config: { effort: media ? "medium" : "low" },
      // 이전 턴의 생각(thinking) 블록은 그때의 대화 앞부분에 묶여 있다. 안내문을 고쳐 배포했거나 앞부분을 덜어 냈으면
      // 맞지 않는 블록은 오류 대신 버린다 (대화가 "이어가지 못했습니다"로 끊기던 원인)
      betas: ["server-side-fallback-2026-07-01", "thinking-binding-controls-2026-08-01"],
      fallbacks: "default",
      thinking: { type: "adaptive", block_binding: { prefix_mismatch_behavior: "drop_block" } },
      cache_control: { type: "ephemeral" },
      system: SYSTEM,   // 늘 같게 (지금 보이는 곡은 아래 대화 끝의 system 메시지로)
      tools: TOOLS,
      // 화면은 도구를 한 번에 하나씩 처리한다. 여러 개를 한꺼번에 부르면 첫 번째만 실행되고 나머지를 되풀이해 불렀다 (2026-12-21)
      tool_choice: { type: "auto", disable_parallel_tool_use: true },
      messages: viewing
        ? [
            ...messages,
            {
              role: "system",
              content: `지금 악보 패널에 보이는 곡: "${viewing.title}" (작업 번호 ${viewing.jobId}, ${viewing.description}${viewing.level ? ` · ${viewing.level}` : ""}, 상태 ${viewing.status === "done" ? "완료" : viewing.status === "error" ? "실패" : "변환 중"}). 수정·다시 편곡 요청은 이 곡이 대상입니다.${
                viewing.parts?.length ? ` 이 악보의 파트(edit_score 의 part 값 = 이름): ${viewing.parts.join(", ")}.` : ""
              }${
                viewing.selection
                  ? ` 지금 고른 마디: ${viewing.selection.bar}~${viewing.selection.barEnd}마디. "이 부분"·"여기"는 이 마디입니다.`
                  : ""
              }`,
            },
          ]
        : messages,
    });
    if (res.stop_reason === "refusal") {
      return NextResponse.json({
        content: [{ type: "text", text: "이 요청은 도와드리기 어렵습니다. 채보할 음원을 올려 주세요." }],
        stop_reason: "end_turn",
      });
    }
    return NextResponse.json({ content: res.content, stop_reason: res.stop_reason });
  } catch (e) {
    if (e instanceof Anthropic.RateLimitError) {
      return NextResponse.json({ error: "지금 대화 요청이 많습니다. 잠시 후 다시 시도해 주세요." }, { status: 429 });
    }
    // 운영 계정의 크레딧이 떨어지면 400(또는 billing_error)으로 온다. 대화 내용 탓이 아니므로 다시 시작하라고 하지 않는다
    if (e instanceof Anthropic.APIError && /credit balance|billing_error/i.test(e.message)) {
      console.error("chat billing", e.message);
      return NextResponse.json(
        { error: "지금은 AI 대화를 쓸 수 없습니다 (사이트 점검 필요). 만든 악보는 그대로 있고, 악보 작업실의 편집·편곡·내려받기는 쓸 수 있습니다." },
        { status: 503 },
      );
    }
    if (e instanceof Anthropic.BadRequestError) {
      console.error("chat bad request", e.message);
      return NextResponse.json({ error: "대화를 이어가지 못했습니다. 새 변환으로 다시 시작해 주세요." }, { status: 400 });
    }
    if (e instanceof Anthropic.APIError) {
      console.error("chat api error", e.status, e.message);
      return NextResponse.json({ error: "AI 응답을 받지 못했습니다. 잠시 후 다시 시도해 주세요." }, { status: 502 });
    }
    throw e;
  }
}

type Block = { type: string; id?: string; tool_use_id?: string };

/** 도구 호출(tool_use) 바로 다음 user 메시지에 그 결과(tool_result)가 꼭 있어야 한다. 도구를 처리하던 중 요청이
 * 실패하고 사용자가 다음 말을 보내면 결과가 빠진 채 기록에 남아, 그 뒤 모든 요청이 400 으로 막혔다
 * ("대화를 이어가지 못했습니다", 2026-12-16 악보 수정 직후). 빠진 결과는 채우고, 짝 없는 결과는 빼고, 결과를 맨 앞에 둔다. */
function repairToolPairs(msgs: ApiMessage[]): ApiMessage[] {
  const out: ApiMessage[] = [];
  for (let i = 0; i < msgs.length; i++) {
    const m = msgs[i];
    const prev = out[out.length - 1];
    const asked =
      prev?.role === "assistant"
        ? (prev.content as unknown as Block[]).filter((b) => b.type === "tool_use").map((b) => b.id as string)
        : [];
    if (m.role !== "user") {
      if (asked.length) {   // 도구 호출 뒤에 곧바로 AI 메시지: 결과만 담은 user 메시지를 끼운다
        out.push({ role: "user", content: asked.map((id) => missingResult(id)) } as unknown as ApiMessage);
      }
      out.push(m);
      continue;
    }
    const blocks = m.content as unknown as Block[];
    const results = blocks.filter((b) => b.type === "tool_result" && asked.includes(b.tool_use_id as string));
    const have = new Set(results.map((b) => b.tool_use_id));
    const filled = [...results, ...asked.filter((id) => !have.has(id)).map((id) => missingResult(id))];
    const rest = blocks.filter((b) => b.type !== "tool_result");
    const content = [...filled, ...rest];
    if (content.length === 0) continue;
    out.push({ ...m, content } as unknown as ApiMessage);
  }
  return out;
}

function missingResult(id: string): Block & { content: string } {
  return { type: "tool_result", tool_use_id: id, content: "(이 도구의 결과를 받지 못했습니다. 사용자가 다음 말을 보냈습니다. 화면에 보이는 결과를 기준으로 대화를 이어가세요.)" };
}

/** 대화가 MAX_CHAT_MESSAGES 개 또는 글자 수 한도를 넘으면 앞에서부터 덜어 낸다. 남는 대화는 사용자가 글을 쓴 턴
 * (도구 결과가 아닌 user 메시지)에서 시작한다. 첨부 사진·PDF 가 많은 앞부분도 이렇게 빠진다. */
function trimHistory(msgs: ApiMessage[]): ApiMessage[] {
  const size = (m: ApiMessage[]) => JSON.stringify(m).length;
  const media = (m: ApiMessage[]) =>
    m.flatMap((x) => x.content as unknown as { type: string }[]).filter((b) => b.type === "image" || b.type === "document").length;
  const userTurn = (m: ApiMessage) =>
    m.role === "user" && !(m.content as unknown as { type: string }[]).some((b) => b.type === "tool_result");
  let out = msgs;
  while (out.length > 2 && (out.length > MAX_CHAT_MESSAGES || media(out) > 8 || size(out) > (media(out) ? 4_000_000 : 200_000))) {
    let i = 1;
    while (i < out.length && !userTurn(out[i])) i++;
    if (i >= out.length) break;
    out = out.slice(i);
  }
  return out;
}
