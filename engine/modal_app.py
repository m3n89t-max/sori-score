"""소리악보 변환 서버 — Modal (GPU) 배포 정의.

구성
- image            : Python 3.11 + ffmpeg + MuseScore 3 + 엔진 의존성 + 모델 가중치(빌드 때 미리 받음)
- process_job      : GPU 함수. Volume의 입력 파일을 끝까지 처리해 결과 파일을 Volume에 쓴다
- api              : FastAPI 웹 엔드포인트(CPU). 업로드 → 작업 생성 → 상태 조회 → 결과 내려받기
- cleanup          : 매일 새벽, 30일 지난 맛보기(비회원) 작업 삭제 + 끝난 작업의 원본(올린 음원·영상·사진) 삭제.
                     회원이 올린 곡의 소리(sound.m4a, 3-10)는 편곡 참고용으로 곡을 지울 때까지 남긴다
                     회원 악보는 사용자가 지울 때까지 계속 보관한다
- transcribe_local : `modal run` 으로 로컬 파일 하나를 돌려보는 진입점 (개발용)

명령
    modal run    engine/modal_app.py --audio 곡.mp3 --arrangement score --level easy   # 개발: 결과를 ./out/ 에 저장
    modal serve  engine/modal_app.py                                                  # 개발: 임시 주소로 API 띄움
    modal deploy engine/modal_app.py                                                  # 배포: 고정 주소

GPU는 비용이 낮은 T4로 시작한다. 더 빠른 GPU가 필요하면 환경변수 SORI_GPU=A10G 또는 L4.
Modal에 결제수단이 없으면 GPU를 못 쓰므로 SORI_GPU=cpu 로 돌릴 수 있다 (느리지만 파이프라인 확인용).
브라우저 직접 업로드를 허용할 사이트는 ALLOWED_ORIGINS (쉼표 구분). 기본값은 soriscore.com·Vercel 주소·localhost:3000.

인증 (두 층)
- 서버 토큰  : `Authorization: Bearer <TRANSCRIBE_API_TOKEN>` — Next.js 서버(Route Handler)만 가진다. 모든 요청 허용.
               modal secret create sori-score TRANSCRIBE_API_TOKEN=<긴 무작위 문자열>
- 업로드 티켓: 브라우저는 Vercel 의 4.5MB 본문 제한 때문에 파일을 이 서버로 직접 올린다.
               Next.js 서버가 POST /tickets (서버 토큰, 여기서 사용량 제한 검사) 로 1회용 티켓을 받아 브라우저에 주고,
               브라우저는 `X-Upload-Ticket` 헤더로 POST /jobs. 응답의 access_key 로 그 작업의 상태·파일만 읽을 수 있다
               (`X-Access-Key` 헤더 또는 ?key= 쿼리).
- 링크 채보  : POST /jobs/link (url 폼, 인증은 /jobs 와 같음) → 변환 컨테이너가 yt-dlp 로 소리만 받아(status=downloading)
               같은 파이프라인을 돈다. 받은 소리는 변환이 끝나면 지운다. 유튜브는 서버 IP 를 막는 경우가 많아 실패 이유를 그대로 알린다.
"""
# 주의: `from __future__ import annotations` 를 쓰지 않는다 — FastAPI 가 중첩 함수 안의 UploadFile 타입을 못 찾아 500 이 난다.
import os
import threading
from pathlib import Path

import modal

APP_NAME = "sori-score"
_gpu_env = os.environ.get("SORI_GPU", "T4")          # 로컬(modal run / deploy 시점)에서만 읽힌다
# 브라우저가 Modal에 직접 올리므로 허용할 사이트 주소(CORS). 배포 시점에 ALLOWED_ORIGINS 로 바꿀 수 있다.
_origins_env = os.environ.get(
    "ALLOWED_ORIGINS",
    "https://soriscore.com,https://www.soriscore.com,https://sori-score-sooty.vercel.app,http://localhost:3000",
)
GPU = None if _gpu_env.lower() in ("cpu", "none", "") else _gpu_env
ENGINE_DIR = Path(__file__).parent          # engine/ (이 파일이 있는 폴더)
REMOTE_ENGINE = "/root/engine"
TIMEOUT = 20 * 60                           # 곡 하나 최대 20분

MAX_BYTES = 300 * 1024 * 1024               # 업로드 제한: 300MB
MAX_SECONDS = 10 * 60                       # 업로드 제한: 10분 (자르면 고른 구간이 10분)
MAX_FILE_SECONDS = 30 * 60                  # 오디오 자르기로 고른 구간이 10분 이하면 파일은 30분까지 (web/src/lib/site.ts 와 같게)
MIN_CLIP = 3.0                              # 고른 구간은 3초 이상
VIDEO_EXT = {".mp4", ".mov", ".webm"}                    # 영상 속 악보 읽기(3-9) — pipeline.VIDEO_EXT 안의 것만
ALLOWED_EXT = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".opus", ".flac", ".mp4", ".mov", ".webm", ".3gp"}  # web/src/lib/site.ts 와 같게
# 악보 입력 (3-4): 악보 파일은 바로, PDF·사진은 Audiveris 가 읽는다 (pipeline.SHEET_EXT / IMAGE_EXT 와 같게)
SHEET_EXT = {".musicxml", ".xml", ".mxl", ".mid", ".midi", ".gp5"}
IMAGE_EXT = {".pdf", ".png", ".jpg", ".jpeg", ".webp"}
MAX_PAGES = 8                                # 사진 악보 한 곡당 장수
AUDIVERIS_DEB = "https://github.com/Audiveris/audiveris/releases/download/5.11.0/Audiveris-5.11.0-ubuntu22.04-x86_64.deb"
TESSDATA_ENG = "https://github.com/tesseract-ocr/tessdata/raw/main/eng.traineddata"   # Audiveris 는 legacy 모델이 든 tessdata 필요
# 링크 채보(2-4): 서버가 링크에서 소리만 받는다 (yt-dlp — 유튜브·비메오·사운드클라우드·구글드라이브·드롭박스·직접 파일 주소).
# 유튜브는 서버(클라우드) IP 를 '로봇 확인'으로 자주 막는다. 막히면 그대로 사용자에게 알린다 (우회하지 않음).
LINK_HOSTS = ("youtube.com", "youtu.be", "youtube-nocookie.com", "vimeo.com", "soundcloud.com",
              "drive.google.com", "dropbox.com", "dl.dropboxusercontent.com")
LINK_TIMEOUT = 240                          # 링크에서 소리 받기 제한 시간(초)
ARRANGEMENTS = ("score", "duet", "trio", "quartet", "custom")
SOURCES = ("vocals", "guitar", "bass", "drums", "piano")   # 곡에 있는 파트. 보통은 비워 두고 엔진이 자동 감지
MAX_RELISTEN = 100                          # 한 곡에서 마디를 다시 듣고 고칠 수 있는 횟수 (3-17)
MAX_REARRANGE = 30                          # 한 곡에서 다시 편곡할 수 있는 횟수 (남용 방지)
STAGE_PROGRESS_ARRANGING = 80               # pipeline.STAGE_PROGRESS["arranging"]
INSTRUMENTS = ("guitar", "classical")
LEVELS = ("faithful", "medium", "easy", "beginner")   # engine/levels.py
RETENTION_DAYS = 30                         # 맛보기(비회원) 작업만 이 기간 뒤 삭제. 회원 악보는 계속 보관
SOUND_FILE = "sound.m4a"                    # 편곡 참고용 원곡 소리 (3-10). 영상·사진은 남기지 않는다. 곡을 지우면 함께 지워짐
KEEP_SOUND_FROM = 1797400937                # 2026-12-16 — 이때부터 올린 곡만 (그 전에 올린 곡은 지운다고 안내했음). 안내: web/src/app/privacy
ORIGINAL_GRACE = 86400                      # 끝난(또는 실패한) 작업의 원본은 하루 뒤 정리에서 지운다
TICKET_SECONDS = 15 * 60                    # 업로드 티켓 유효 시간
DAILY_LIMIT_DEFAULT = 3                     # (예전 화면용) 로그인 없는 하루 변환 횟수 (secret 의 DAILY_LIMIT)
PREVIEW_DAILY = 1                           # 비회원 맛보기: 기기·IP 당 하루 1곡
PREVIEW_MEASURES = 8                        # 맛보기 악보는 앞 8마디(첫 쪽 정도)만 내려준다
PLANS = ("full", "member", "preview")       # full = 예전 방식(하루 횟수), member = 회원(곡 수는 Supabase), preview = 비회원
KST_OFFSET = 9 * 3600                       # 하루 기준: 한국 시간 자정
# 곡 길이 대비 처리 시간 비율 (예상 시간 계산용). CPU 4코어 실측 1.14, GPU는 추정치 — 실측 후 갱신
SPEED_RATIO = {"cpu": 1.2, "gpu": 0.4}


def keeps_sound(st: dict) -> bool:
    """이 작업의 원곡 소리를 남겨도 되나: 시행일 뒤에 회원이 직접 올린 곡만 (비회원 맛보기·링크로 받은 소리는 아님)."""
    return (st.get("plan") == "member" and not st.get("source_url")
            and float(st.get("created_at") or 0) >= KEEP_SOUND_FROM)


def video_score_eta(duration: float) -> int:
    """영상 속 악보 읽기(3-9) 예상 시간. 실측: 93초 영상 165초."""
    return int(40 + duration * 1.4)


FILE_NAMES = {"musicxml": "score.musicxml", "midi": "score.mid", "pdf": "score.pdf", "tab_pdf": "tab.pdf", "gp5": "tab.gp5",
              "analysis": "analysis.json", "parts": "parts.json"}
FILE_TYPES = {"musicxml": "application/vnd.recordare.musicxml+xml", "midi": "audio/midi", "pdf": "application/pdf",
              "tab_pdf": "application/pdf", "gp5": "application/octet-stream", "analysis": "application/json",
              "parts": "application/json"}

app = modal.App(APP_NAME)


# ---------- 이미지 ---------------------------------------------------------------------------------------------
def _download_weights() -> None:
    """빌드 때 모델 가중치를 받아 이미지에 굽는다 (첫 요청이 느려지지 않도록)."""
    # Demucs htdemucs_6s (dl.fbaipublicfiles.com)
    from demucs.pretrained import get_model
    get_model("htdemucs_6s")

    # Guitab 채보 모델 + Beat This! ONNX (huggingface.co/danmor/guitab) → guitab 이 쓰는 weights/ 폴더
    from huggingface_hub import snapshot_download
    from guitab import paths as gp
    gp.WEIGHTS.mkdir(parents=True, exist_ok=True)
    snapshot_download("danmor/guitab", local_dir=str(gp.WEIGHTS),
                      allow_patterns=["guitab_e25.safetensors", "tablm.safetensors", "beat_this_*.onnx",
                                      "chord_model.safetensors", "config.json"])

    # GAPS 역할 모델 (huggingface.co/xavriley/midi-transcription-models) — 2단계(합의 채보)용.
    # 패키지의 from_pretrained 가 최신 huggingface_hub 와 안 맞아서 가중치 파일만 HF 캐시에 미리 받아 둔다.
    try:
        from huggingface_hub import hf_hub_download
        hf_hub_download("xavriley/midi-transcription-models", "guitar-gaps.pth")  # GAPS 데이터로 학습한 기타 모델
    except Exception as e:  # noqa: BLE001
        print(f"[build] GAPS weights not cached, pipeline will skip GAPS: {e!r}")

    # Basic Pitch 는 가중치가 패키지에 들어 있다. import 만 확인.
    import basic_pitch  # noqa: F401


image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "git", "musescore3", "fonts-noto-cjk", "libsndfile1")
    .pip_install_from_requirements(str(ENGINE_DIR / "requirements.txt"))
    # resampy 핀 충돌(basic-pitch vs piano-transcription-inference) 때문에 GAPS 쪽은 의존성 검사 없이 설치
    .pip_install_from_requirements(str(ENGINE_DIR / "requirements-gaps.txt"), extra_options="--no-deps")
    .env({"QT_QPA_PLATFORM": "offscreen", "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONUNBUFFERED": "1"})
    .run_function(_download_weights, gpu=None)
    # 유튜브 링크 채보(2-4): 소리만 받는 yt-dlp. 유튜브가 자주 바뀌므로 따로 얇은 층에 두어 갱신이 싸다
    .pip_install("yt-dlp>=2025.10.22")
    # 가사 자동 인입: Whisper (OpenAI, MIT) large-v3-turbo. 가중치(약 1.5GB)는 빌드 때 받아 둔다 (lyrics.py)
    .pip_install("openai-whisper==20250625")
    .run_commands("python -c \"import whisper; whisper.load_model('turbo', device='cpu')\"")
    # 악보 인식 (3-4): Audiveris (JRE 포함 .deb, /opt/audiveris/bin/Audiveris) + 테서랙트 영어 데이터. 사진 → PDF 합치기용 Pillow
    .apt_install("wget", "fontconfig", "libfreetype6", "libasound2", "libxi6", "libxtst6", "libxrender1", "libxext6", "libx11-6")
    .run_commands(
        # apt-get install 은 설치 뒤 스크립트가 바탕화면 메뉴(xdg-desktop-menu)를 만들다 실패한다(exit 3) → 파일만 풀어 놓는다
        f"wget -qO /tmp/audiveris.deb {AUDIVERIS_DEB} && dpkg -x /tmp/audiveris.deb / && rm /tmp/audiveris.deb"
        " && test -x /opt/audiveris/bin/Audiveris",
        f"mkdir -p /opt/tessdata && wget -qO /opt/tessdata/eng.traineddata {TESSDATA_ENG}",
    )
    .pip_install("pillow>=10")
    # 악보 소리 MP3 (카톡·문자로 보내기): MIDI → FluidSynth(General MIDI 음색) → ffmpeg MP3
    .apt_install("fluidsynth", "fluid-soundfont-gm")
    .env({"TESSDATA_PREFIX": "/opt/tessdata", "AUDIVERIS_BIN": "/opt/audiveris/bin/Audiveris",
          "JAVA_TOOL_OPTIONS": "-Djava.awt.headless=true"})
    # 배포 시점의 GPU 설정·허용 사이트를 컨테이너에도 전달 (/health 표기, 예상 시간 계산, CORS)
    .env({"SORI_GPU": _gpu_env, "ALLOWED_ORIGINS": _origins_env})
    # PDF 악보를 쪽마다 그림으로 (sheet_import.pdf_pages)
    .pip_install("pypdfium2==4.30.0")
    .pip_install("anthropic==2.22.0")
    .add_local_dir(str(ENGINE_DIR), remote_path=REMOTE_ENGINE,
                   ignore=["__pycache__", "**/__pycache__/**", "*.pyc", "**/*.pyc", "tests", "weights", "*.wav", "*.mp3"])
)

# 합주곡 채보(3-8): 다악기 모델 YourMT3+ (Apache-2.0, 허깅페이스 스페이스). 의존성이 달라 이미지를 따로 둔다.
# 남의 코드·가중치를 그대로 실행하므로 판(revision)을 고정하고, 이 함수에는 사용자 파일 Volume·Secret 을 주지 않는다
# (파인튜닝 모델만 담은 sori-score-models 만 붙인다, 3-14).
YMT3_REV = "5e66c1ea173a8186e0d20432b841d3180cc015b5"
YMT3_CK = "mc13_256_g4_all_v7_mt3f_sqr_rms_moe_wf4_n8k2_silu_rope_rp_b36_nops"
YMT3_ROOT = "/opt/yourmt3"


def _download_ymt3() -> None:
    from huggingface_hub import snapshot_download
    snapshot_download("mimbres/YourMT3", repo_type="space", revision=YMT3_REV, local_dir=YMT3_ROOT,
                      allow_patterns=["model_helper.py", "html_helper.py", "amt/src/**", f"amt/logs/2024/{YMT3_CK}/**"])


multi_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "libsndfile1", "git")
    .pip_install("torch==2.5.1", "torchaudio==2.5.1", "numpy==1.26.4", "transformers==4.45.1", "lightning==2.4.0",
                 "einops", "deprecated", "librosa==0.10.2", "soundfile", "mido", "mir_eval", "pretty_midi",
                 "python-dotenv", "wandb", "smart-open", "huggingface_hub<1", "matplotlib", "setuptools<80")
    .run_function(_download_ymt3)
    .env({"SORI_GPU": _gpu_env})
)

# 작업 파일(입력·결과)은 Volume, 작업 상태는 Dict(빠른 조회) + Volume 의 jobs/<id>/status.json(영구 보관).
# Modal Dict 항목은 7일 동안 읽기·쓰기가 없으면 사라지므로, Dict 에 없으면 status.json 에서 되살린다.
jobs_volume = modal.Volume.from_name("sori-score-jobs", create_if_missing=True)
models_volume = modal.Volume.from_name("sori-models", create_if_missing=True)   # 우리가 다듬은 가중치 (crnn.py), 읽기만
ft_volume = modal.Volume.from_name("sori-score-models", create_if_missing=True)   # YourMT3+ 파인튜닝 모델 (finetune.py), 다악기 채보가 읽기만
status_dict = modal.Dict.from_name("sori-score-status", create_if_missing=True)
api_secret = modal.Secret.from_name("sori-score")   # TRANSCRIBE_API_TOKEN
JOBS_ROOT = Path("/data/jobs")


_volume_lock = threading.RLock()


def _reload() -> None:
    """API 컨테이너에서 Volume 새로 읽기: 읽는 순간 파일들이 잠깐 안 보이므로 파일을 읽는 요청(_fresh)과 겹치지 않게."""
    with _volume_lock:
        jobs_volume.reload()


def _exists(path: Path) -> bool:
    """Volume 을 새로 읽고 파일이 있는지 (다른 요청의 reload 와 겹치지 않게)."""
    with _volume_lock:
        jobs_volume.reload()
        return path.exists()


def _fresh(path: Path) -> Path | None:
    """Volume 을 새로 읽고 파일을 컨테이너 안 임시 자리로 복사해 그 경로를 (보낸 뒤 지울 것). 없으면 None.
    Volume 의 파일을 바로 보내면, 동시에 온 다른 요청의 reload 사이에 파일이 사라져 500 이 난다 (2026-12-20)."""
    import shutil
    import tempfile
    import time
    for wait in (0, 0.3, 0.7):
        time.sleep(wait)
        with _volume_lock:
            try:
                jobs_volume.reload()
            except Exception as e:  # noqa: BLE001 — 올리는 중인 파일이 있으면 reload 가 안 된다: 지금 보이는 것으로
                print(f"[api] volume reload skipped: {e!r}")
            try:
                fd, tmp = tempfile.mkstemp(suffix=path.suffix)
                os.close(fd)
                shutil.copyfile(path, tmp)
                return Path(tmp)
            except FileNotFoundError:
                Path(tmp).unlink(missing_ok=True)
    return None


def _device() -> str:
    """컨테이너 안에서 실제 GPU 유무로 결정 (모듈 변수는 컨테이너에서 다시 import되며 환경변수가 없다)."""
    import torch
    return "cuda" if torch.cuda.is_available() else "cpu"


def _now() -> float:
    import time
    return time.time()


_PROGRESS_ONLY = {"status", "progress", "message", "eta_seconds", "device", "queue_position"}


def _status_file(job_id: str) -> Path:
    return JOBS_ROOT / job_id / "status.json"


def _job_status(job_id: str) -> dict | None:
    """작업 상태: Dict 에 없으면(7일 만료) Volume 의 status.json 에서 읽어 Dict 에 다시 넣는다."""
    import json
    st = status_dict.get(job_id)
    if st is not None or not JOBS_ROOT.exists():
        return st
    f = _status_file(job_id)
    if not f.exists():
        try:
            _reload()
        except Exception:  # noqa: BLE001 — 열린 파일이 있으면 reload 가 실패할 수 있다
            pass
    if not f.exists():
        return None
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None
    status_dict[job_id] = st
    return st


def _persist_status(job_id: str, st: dict) -> None:
    """상태를 Volume 에 남긴다 (진행률만 바뀐 중간 상태는 생략). Volume 이 없는 함수에서는 건너뛴다."""
    import json
    job_dir = JOBS_ROOT / job_id
    if not job_dir.is_dir():
        return
    try:
        tmp = job_dir / "status.json.tmp"
        tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
        tmp.replace(_status_file(job_id))
        jobs_volume.commit()
    except Exception as e:  # noqa: BLE001
        print(f"[status] {job_id} 저장 실패: {e}")


def _set_status(job_id: str, **fields) -> dict:
    cur = _job_status(job_id) or {}
    cur.update(fields, updated_at=_now())
    status_dict[job_id] = cur
    if not set(fields) <= _PROGRESS_ONLY or fields.get("status") in ("done", "error", "queued"):
        _persist_status(job_id, cur)
    return cur


# ---------- 하루 사용량 (quota_id = Next.js 서버가 만든 익명 ID 또는 로그인 사용자 ID) -------------------------
def _kst_day() -> str:
    import datetime as dt
    return (dt.datetime.utcfromtimestamp(_now() + KST_OFFSET)).strftime("%Y-%m-%d")


def _daily_limit() -> int:
    try:
        return int(os.environ.get("DAILY_LIMIT", DAILY_LIMIT_DEFAULT))
    except ValueError:
        return DAILY_LIMIT_DEFAULT


def quota_state(quota_id: str, limit: int | None = None) -> dict:
    key = f"quota:{quota_id}:{_kst_day()}"
    used = int(status_dict.get(key) or 0)
    limit = _daily_limit() if limit is None else limit
    import calendar
    import datetime as dt
    tomorrow = dt.datetime.utcfromtimestamp(_now() + KST_OFFSET).date() + dt.timedelta(days=1)
    resets_at = calendar.timegm(tomorrow.timetuple()) - KST_OFFSET   # 다음 KST 자정 (UTC epoch)
    return {"used": used, "limit": limit, "remaining": max(0, limit - used), "resets_at": resets_at, "day": _kst_day()}


def quota_consume(quota_id: str) -> None:
    key = f"quota:{quota_id}:{_kst_day()}"
    status_dict[key] = int(status_dict.get(key) or 0) + 1


# ---------- 링크에서 소리 받기 (2-4) -----------------------------------------------------------------------------
def link_host_ok(url: str) -> bool:
    """허용 링크: LINK_HOSTS 의 사이트, 또는 음원·동영상 파일로 끝나는 직접 주소 (https 만)."""
    from urllib.parse import urlparse
    try:
        u = urlparse(url)
    except ValueError:
        return False
    if u.scheme != "https" or not u.netloc:
        return False
    host = u.netloc.lower().split("@")[-1].split(":")[0]
    if any(host == h or host.endswith("." + h) for h in LINK_HOSTS):
        return True
    return Path(u.path).suffix.lower() in ALLOWED_EXT


def link_error_message(stderr: str) -> str:
    """yt-dlp 오류를 사용자에게 보여 줄 한 문장으로."""
    s = stderr or ""
    if "Sign in to confirm" in s or "not a bot" in s:
        return ("유튜브가 변환 서버의 접근을 막았습니다(로봇 확인). PC 크롬·엣지에서는 입력창의 🎙 탭 소리 녹음으로 유튜브 탭의 소리를 "
                "녹음해 변환할 수 있고, 휴대폰은 화면 녹화 파일을 올리면 됩니다. 구글드라이브·드롭박스 링크나 직접 파일 주소도 됩니다")
    if "Private video" in s or "Sign in" in s or "login" in s.lower():
        return "비공개 영상이거나 로그인이 필요한 링크입니다. 공개 링크(또는 공유 링크)로 다시 주세요"
    if "Video unavailable" in s or "404" in s or "not found" in s.lower():
        return "링크의 영상·음원을 찾지 못했습니다. 주소를 확인해 주세요"
    if "max-filesize" in s or "File is larger" in s:
        return "링크의 음원이 300MB 를 넘습니다"
    if "Unsupported URL" in s:
        return "지원하지 않는 링크입니다. 유튜브·비메오·사운드클라우드·구글드라이브·드롭박스 또는 음원 파일 주소를 주세요"
    tail = s.strip().splitlines()[-1] if s.strip() else ""
    return f"링크에서 소리를 받지 못했습니다{(': ' + tail[-160:]) if tail else ''}"


def fetch_link_audio(url: str, dst_dir: Path) -> dict:
    """링크에서 소리만 받아 dst_dir/input.m4a 로 저장. {"path", "title", "duration"} 을 돌려준다.
    먼저 메타데이터로 길이를 확인(10분 제한)하고, 그다음 bestaudio 를 m4a 로 받는다."""
    import json
    import subprocess

    base = ["yt-dlp", "--no-playlist", "--no-warnings", "--socket-timeout", "30"]
    meta = subprocess.run(base + ["--dump-json", "--skip-download", url], capture_output=True, text=True,
                          timeout=LINK_TIMEOUT)
    if meta.returncode != 0:
        raise RuntimeError(link_error_message(meta.stderr))
    try:
        info = json.loads(meta.stdout.splitlines()[0])
    except (ValueError, IndexError) as e:
        raise RuntimeError("링크 정보를 읽지 못했습니다") from e
    duration = float(info.get("duration") or 0)
    if duration > MAX_SECONDS:
        raise RuntimeError(f"10분 이하 음원만 변환할 수 있습니다 (링크의 길이 {int(duration // 60)}분 {int(duration % 60)}초)")
    title = str(info.get("title") or "").strip()

    dst_dir.mkdir(parents=True, exist_ok=True)
    out_tpl = str(dst_dir / "input.%(ext)s")
    dl = subprocess.run(base + ["-f", "bestaudio/best", "-x", "--audio-format", "m4a", "--audio-quality", "0",
                                "--max-filesize", str(MAX_BYTES), "-o", out_tpl, url],
                        capture_output=True, text=True, timeout=LINK_TIMEOUT)
    path = next(dst_dir.glob("input.*"), None)
    if dl.returncode != 0 or path is None or path.stat().st_size == 0:
        raise RuntimeError(link_error_message(dl.stderr))
    if path.stat().st_size > MAX_BYTES:
        path.unlink(missing_ok=True)
        raise RuntimeError("링크의 음원이 300MB 를 넘습니다")
    if duration <= 0:   # 직접 파일 주소는 메타데이터에 길이가 없을 수 있다 → 받은 뒤 ffprobe 로
        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=60)
        try:
            duration = float(p.stdout.strip())
        except ValueError:
            path.unlink(missing_ok=True)
            raise RuntimeError("링크의 파일을 음원으로 읽을 수 없습니다") from None
        if duration > MAX_SECONDS:
            path.unlink(missing_ok=True)
            raise RuntimeError(f"10분 이하 음원만 변환할 수 있습니다 (링크의 길이 {int(duration // 60)}분 {int(duration % 60)}초)")
    return {"path": path, "title": title, "duration": duration}


# ---------- 합주곡 다악기 채보 (3-8) ----------------------------------------------------------------------------
@app.function(image=multi_image, gpu=GPU, cpu=2.0, memory=12288, timeout=900, volumes={"/models": ft_volume.read_only()})
def transcribe_multi(flac: bytes) -> list:
    """16 kHz 모노 소리(FLAC) → [[시작 초, 끝 초, 음, GM program(드럼 128)], ...]."""
    import json
    import os
    import sys
    import tempfile

    import pretty_midi
    import soundfile as sf
    import torch
    import torchaudio

    sys.path[:0] = [f"{YMT3_ROOT}/amt/src", YMT3_ROOT]
    os.chdir(YMT3_ROOT)

    def load(uri, **_):                       # torchaudio 에 디코더가 없어 soundfile 로 읽는다
        data, sr = sf.read(uri, dtype="float32", always_2d=True)
        return torch.from_numpy(data.T.copy()), sr

    torchaudio.load = load
    from model_helper import load_model_checkpoint, transcribe as ymt3
    device = "cuda" if torch.cuda.is_available() else "cpu"
    ckpt_name = "last.ckpt"                   # 파인튜닝 모델이 지정돼 있으면 그것 (finetune.py promote/rollback, 3-14)
    try:
        cur = json.loads(Path("/models/current.json").read_text())
        if Path(cur["ckpt"]).exists():
            dst = Path(YMT3_ROOT) / "amt" / "logs" / "2024" / YMT3_CK / "checkpoints" / "sori_ft.ckpt"
            dst.unlink(missing_ok=True)
            dst.symlink_to(cur["ckpt"])
            ckpt_name = "sori_ft.ckpt"
            print(f"[transcribe_multi] fine-tuned model {cur.get('exp')}")
    except (OSError, ValueError, KeyError):
        pass
    model = load_model_checkpoint(args=[
        f"{YMT3_CK}@{ckpt_name}", "-p", "2024", "-tk", "mc13_full_plus_256", "-dec", "multi-t5", "-nl", "26",
        "-enc", "perceiver-tf", "-sqr", "1", "-ff", "moe", "-wf", "4", "-nmoe", "8", "-kmoe", "2", "-act", "silu",
        "-epe", "rope", "-rp", "1", "-ac", "spec", "-hop", "300", "-atc", "1",
        "-pr", "16" if device == "cuda" else "32"], device=device).to(device)
    src = Path(tempfile.mkdtemp()) / "in.flac"
    src.write_bytes(flac)
    pm = pretty_midi.PrettyMIDI(str(ymt3(model, {"filepath": str(src), "track_name": src.parent.name})))
    return sorted([float(n.start), float(n.end), int(n.pitch), 128 if i.is_drum else int(i.program)]
                  for i in pm.instruments for n in i.notes)


# 관리자 시험 엔진: MuScriptor (Kyutai·Mirelo, 코드 MIT, 가중치 CC BY-NC 4.0 = 비상업, 권리 있는 음원만).
# 가중치는 사용 조건에 동의한 계정으로 PC 에서 받아 Volume sori-muscriptor/<크기>/ 에 올려 둔다 (커밋·공개 금지, Modal 에 토큰 없음).
# 관리자 티켓으로 engine=muscriptor 를 보낸 곡만. 피아노 독주는 들은 음만 받아 우리 박자 위에 적고(짐노페디 1번: 박 자리까지
# 맞은 음 26% → 95%), 나머지도 들은 음만 파트별로 받아(multi.parts) 박자·마디·코드는 우리 것으로.
MUSCRIPTOR_VERSION = "0.4.0"
muscriptor_volume = modal.Volume.from_name("sori-muscriptor", create_if_missing=True)
muscriptor_image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg", "libsndfile1")
    .pip_install(f"muscriptor=={MUSCRIPTOR_VERSION}")
)


@app.function(image=muscriptor_image, gpu=GPU, cpu=2.0, memory=16384, timeout=1200,
              volumes={"/weights": muscriptor_volume})
def transcribe_muscriptor(flac: bytes, variant: str = "medium") -> dict:
    """16 kHz 모노 소리(FLAC) → {"midi": 박자표·마디선이 든 MIDI (음표는 박자 격자에 맞춤), "raw": 들은 시각 그대로의 MIDI}."""
    import tempfile

    import torch
    from muscriptor import TranscriptionModel
    from muscriptor.utils.midi import ExportOptions

    src = Path(tempfile.mkdtemp()) / "in.flac"
    src.write_bytes(flac)
    model = TranscriptionModel.load_model(f"/weights/{variant}/model.safetensors",
                                          device="cuda" if torch.cuda.is_available() else "cpu")
    beats = model.detect_beat_grid_for(str(src))
    events = list(model.transcribe(str(src)))
    return {"midi": model.events_to_midi_bytes(iter(events), beat_grid=beats, export=ExportOptions(quantize=True)),
            "raw": model.events_to_midi_bytes(iter(events), export=ExportOptions())}


PIANO_ONLY = 0.95       # MuScriptor 음표 가운데 피아노가 이만큼이면 피아노 독주


def _muscriptor_input(src: Path, work: Path) -> dict:
    """원음 → pipeline.run 에 더 줄 것: 피아노 독주면 piano_heard, 그 밖은 heard_all (들은 음 그대로, 초 단위).
    예전에는 그 모델이 박자까지 맞춘 MIDI 를 악보 입력처럼 썼는데, '아모르 파티'에서 박이 중간에 미끄러져 전주 마디선이 한 박
    밀리고 여러 악기가 6음 덩어리로 겹쳤다. 음만 받고 박자·마디·코드·정리는 우리 것으로 한다."""
    import subprocess
    work.mkdir(parents=True, exist_ok=True)
    flac = work / "muscriptor_in.flac"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", str(flac)],
                   check=True, timeout=300)
    got = transcribe_muscriptor.remote(flac.read_bytes())
    raw = work / "raw.mid"
    raw.write_bytes(got["raw"])
    import pretty_midi
    notes = sorted([float(n.start), float(n.end), int(n.pitch), 128 if i.is_drum else int(i.program)]
                   for i in pretty_midi.PrettyMIDI(str(raw)).instruments for n in i.notes)
    piano = [n for n in notes if n[3] < 8]
    if piano and len(piano) >= PIANO_ONLY * len(notes):
        return {"piano_heard": piano}
    return {"heard_all": notes}


def _multi_model(wav) -> list:
    """pipeline.run 에 넘기는 다악기 모델: 원음을 작게 줄여 위 함수로 보낸다."""
    import subprocess
    flac = Path(wav).with_name("multi.flac")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-ac", "1", "-ar", "16000", str(flac)],
                   check=True, timeout=300)
    return transcribe_multi.remote(flac.read_bytes())


def _multi_many(files) -> list:
    """여러 소리를 한꺼번에(컨테이너마다 하나씩) 듣는다 — 재검증용 (verify.py). 실패한 것은 None."""
    out = []
    for got in transcribe_multi.map([Path(f).read_bytes() for f in files], return_exceptions=True):
        if isinstance(got, BaseException):
            print(f"[transcribe_multi] one listen failed: {got!r}", flush=True)
            got = None
        out.append(got)
    return out


_multi_model.many = _multi_many


# ---------- 변환 작업 (GPU) -------------------------------------------------------------------------------------
# ANTHROPIC_API_KEY: 애매한 코드 AI 검토 (review.py). Modal secret sori-score-claude 를 만든 뒤 SORI_CLAUDE=1 로 배포하면 켜진다
_claude = [modal.Secret.from_name("sori-score-claude")] if os.environ.get("SORI_CLAUDE") == "1" else []


@app.function(image=image, gpu=GPU, cpu=4.0, memory=12288, timeout=TIMEOUT,
              volumes={"/data": jobs_volume, "/models": models_volume.read_only()}, secrets=_claude)
def process_job(job_id: str) -> dict:
    """Volume의 jobs/<id>/input.* 을 처리해 jobs/<id>/out/ 에 결과를 쓰고 상태를 갱신한다."""
    import shutil
    import sys
    import traceback

    sys.path.insert(0, REMOTE_ENGINE)
    import pipeline

    jobs_volume.reload()
    job_dir = JOBS_ROOT / job_id
    st = _job_status(job_id) or {}
    device = _device()
    started = _now()
    src = next(job_dir.glob("input.*"), None)
    if src is None and (job_dir / SOUND_FILE).exists():       # 다시 채보: 원본은 지웠어도 남겨 둔 소리로 (3-10)
        src = job_dir / SOUND_FILE
    link = st.get("source_url")
    if src is None and link:
        # 링크 채보: 서버가 소리만 받는다 (다시 시도할 때도 입력을 지웠으면 다시 받는다)
        _set_status(job_id, status="downloading", progress=2, message="링크에서 소리 받는 중", device=device)
        try:
            got = fetch_link_audio(link, job_dir)
        except Exception as e:  # noqa: BLE001
            return _set_status(job_id, status="error", error=str(e)[-600:], seconds=round(_now() - started, 1))
        src = got["path"]
        jobs_volume.commit()
        fields = {"duration": got["duration"], "size": src.stat().st_size, "filename": src.name,
                  "eta_seconds": int(got["duration"] * SPEED_RATIO["gpu" if device == "cuda" else "cpu"])}
        if got["title"] and st.get("title") in (None, "", "링크 곡", "소리악보"):   # 사용자가 곡 이름을 안 줬으면 링크의 제목
            fields["title"] = got["title"][:80]
        st = _set_status(job_id, **fields)
    if src is None:
        return _set_status(job_id, status="error", error="입력 파일이 없습니다")
    clip = st.get("clip")
    if clip and not st.get("clipped") and src != job_dir / SOUND_FILE:   # 오디오 자르기: 고른 구간만 남긴다 (다시 시도하면 이미 잘렸음)
        try:
            src = _clip_input(src, job_dir, float(clip[0]), float(clip[1]))
        except Exception as e:  # noqa: BLE001
            return _set_status(job_id, status="error", error=f"고른 구간을 자르지 못했습니다: {e}"[-600:])
        st = _set_status(job_id, clipped=True)

    total_est = float(st.get("duration") or 240) * SPEED_RATIO["gpu" if device == "cuda" else "cpu"]
    if st.get("video_score"):
        total_est = video_score_eta(float(st.get("duration") or 120))

    def progress(stage: str, pct: int, msg: str):
        if stage == "done":   # 파일 목록까지 갖춘 뒤 아래에서 한 번에 done 으로 바꾼다 (중간 상태 노출 방지)
            return
        remaining = max(0.0, total_est * (1 - pct / 100))
        _set_status(job_id, status=stage, progress=pct, message=msg, eta_seconds=int(remaining), device=device)

    try:
        work = Path("/tmp") / f"job_{job_id}"
        heard = {}
        if st.get("engine") == "muscriptor":              # 관리자 시험 엔진
            progress("transcribing", 10, "MuScriptor 로 채보 중 (관리자 시험)")
            heard = _muscriptor_input(src, work / "muscriptor")
        res = pipeline.run(src, work, st.get("arrangement", "score"), st.get("instrument", "guitar"),
                           st.get("level", "easy"), st.get("title", "소리악보"), device=device, progress=progress,
                           parts=st.get("parts"), chord_sheet=st.get("chord_sheet"), sources=st.get("sources"),
                           lyrics_sheet=st.get("lyrics_sheet"), multi_model=_multi_model, **heard,
                           video_score=bool(st.get("video_score")), pages=sorted(job_dir.glob("page_*")))
        out = job_dir / "out"
        out.mkdir(exist_ok=True)
        files = {}
        for key, path in res["files"].items():
            dst = out / FILE_NAMES[key]
            shutil.copy(path, dst)
            files[key] = dst.name
        # 올린 원본(음원·동영상·악보 사진, 링크로 받은 소리)은 지운다. 회원이 올린 곡은 편곡에 참고할 소리만 작게 남긴다 (3-10)
        kept = job_dir / SOUND_FILE
        if src != kept:
            if keeps_sound(st) and src.suffix.lower() not in pipeline.SHEET_EXT | pipeline.IMAGE_EXT:
                pipeline.keep_sound(src, kept)
            src.unlink(missing_ok=True)
        for page in job_dir.glob("page_*"):
            page.unlink(missing_ok=True)
        jobs_volume.commit()
        shutil.rmtree(work, ignore_errors=True)
        return _set_status(job_id, status="done", progress=100, message="완료", eta_seconds=0, files=files, sound=kept.exists(),
                           origin=res["summary"].get("origin", st.get("origin", "audio")),
                           summary=res["summary"], timings=res["timings"], seconds=round(_now() - started, 1))
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        msg = str(e)
        if "No notes were transcribed" in msg:   # Guitab 이 기타 음표를 하나도 못 찾음 (기타 솔로로 고른 곡에 기타가 없음)
            msg = "기타 소리를 찾지 못해 악보를 만들지 못했습니다. 기타 솔로가 아니면 악기를 고르지 말고 다시 올려 주세요(들리는 악기를 자동으로 찾습니다)"
        elif "만들 음표가 없습니다" in msg:
            msg = "악보로 옮길 음을 찾지 못했습니다. 노래나 악기 소리가 또렷한 음원인지 확인해 주세요"
        elif not any("가" <= c <= "힣" for c in msg):     # 프로그램 안의 오류 글("37")은 사용자에게 뜻이 없다 — 기록에만
            print(f"[job] {job_id} failed: {type(e).__name__}: {msg[-500:]}", flush=True)
            msg = "악보를 만드는 중에 프로그램 오류가 났습니다. 다시 시도해도 같으면 알려 주세요"
        return _set_status(job_id, status="error", error=msg[-1500:], seconds=round(_now() - started, 1))


SOUNDFONT = "/usr/share/sounds/sf2/FluidR3_GM.sf2"


@app.function(image=image, cpu=2.0, memory=4096, timeout=300, volumes={"/data": jobs_volume})
def render_audio(job_id: str) -> str:
    """악보(score.mid)를 소리로 → out/score.mp3. 부분 수정으로 악보가 바뀌면(version) 다시 만든다.
    처음 요청할 때만 만든다 (모든 곡에 미리 만들지 않음)."""
    import subprocess
    import tempfile

    jobs_volume.reload()
    st = _job_status(job_id) or {}
    out = JOBS_ROOT / job_id / "out"
    mid = out / FILE_NAMES["midi"]
    if not mid.exists():
        raise FileNotFoundError("악보 MIDI 가 없습니다")
    tmp = Path(tempfile.mkdtemp())
    wav = tmp / "score.wav"
    subprocess.run(["fluidsynth", "-ni", "-g", "0.6", "-F", str(wav), "-r", "44100", SOUNDFONT, str(mid)],
                   check=True, capture_output=True, timeout=240)
    part = out / "score.mp3.part"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(wav), "-af", "loudnorm=I=-16:TP=-1.5",
                    "-codec:a", "libmp3lame", "-b:a", "128k", "-f", "mp3", str(part)],
                   check=True, capture_output=True, timeout=240)
    part.replace(out / "score.mp3")
    jobs_volume.commit()
    _set_status(job_id, mp3_version=int(st.get("version", 0)))
    return "score.mp3"


@app.function(image=image, cpu=2.0, memory=4096, timeout=300, volumes={"/data": jobs_volume})
def process_arrange(job_id: str) -> dict:
    """다시 편곡 (2-3): 원본 작업의 analysis.json 으로 새 편성 악보만 만든다 (악기 분리·채보 없이 몇 초)."""
    import shutil
    import sys
    import traceback

    sys.path.insert(0, REMOTE_ENGINE)
    import pipeline

    jobs_volume.reload()
    st = _job_status(job_id) or {}
    src_dir = JOBS_ROOT / (st.get("source_job") or job_id)   # 부분 수정(3-3)은 원본 작업 자신을 제자리에서 다시 만든다
    if not (src_dir / "out" / FILE_NAMES["analysis"]).exists():   # 원본 곡을 사용자가 지웠으면 이 곡에 복사된 분석 파일로
        src_dir = JOBS_ROOT / job_id
    started = _now()
    old_files = dict(st.get("files") or {})

    def progress(stage: str, pct: int, msg: str):
        _set_status(job_id, status=stage, progress=pct, message=msg, eta_seconds=10, device="cpu")

    try:
        work = Path("/tmp") / f"arr_{job_id}"
        res = pipeline.rearrange(src_dir / "out" / FILE_NAMES["analysis"], work, st.get("arrangement", "custom"),
                                 st.get("instrument", "guitar"), st.get("level", "easy"), st.get("title", "소리악보"),
                                 progress=progress, parts=st.get("parts"), chord_sheet=st.get("chord_sheet"),
                                 edits=st.get("edits"), lyrics_sheet=st.get("lyrics_sheet"), sung=bool(st.get("sung")))
        out = JOBS_ROOT / job_id / "out"
        out.mkdir(parents=True, exist_ok=True)
        prev_parts = None                          # 고치기 전 악보 (학습용 묶음의 "전", 3-13)
        if st.get("train_ok") and (out / FILE_NAMES["parts"]).exists():
            prev_parts = work / "prev_parts.json"
            shutil.copy(out / FILE_NAMES["parts"], prev_parts)
        files = {}
        for key, path in res["files"].items():
            shutil.copy(path, out / FILE_NAMES[key])
            files[key] = FILE_NAMES[key]
        for key in ("tab_pdf", "gp5", "analysis"):   # 새 편성에 TAB 이 없으면 원본의 기타 TAB·분석 파일
            f = src_dir / "out" / FILE_NAMES[key]
            if key not in files and f.exists():
                if f.resolve() != (out / FILE_NAMES[key]).resolve():
                    shutil.copy(f, out / FILE_NAMES[key])
                files[key] = FILE_NAMES[key]
        for key, name in old_files.items():        # 제자리 수정: 이번에 안 만든 파일(원본의 분석 파일 등)은 그대로
            if key not in files and (out / name).exists():
                files[key] = name
        train_saved = {}
        if prev_parts and "parts" in files:        # 학습 동의한 회원이 마디를 고쳤으면 원음 구간과 함께 남긴다 (3-13)
            try:
                import trainset
                n = trainset.collect(job_id, st, src_dir / "out" / FILE_NAMES["analysis"], prev_parts,
                                     out / FILE_NAMES["parts"],
                                     next((d / SOUND_FILE for d in (JOBS_ROOT / job_id, src_dir) if (d / SOUND_FILE).exists()),
                                          JOBS_ROOT / job_id / SOUND_FILE))
                train_saved = {"train_saved": len(st.get("edits") or []), "train_bundles": int(st.get("train_bundles") or 0) + n}
            except Exception:  # noqa: BLE001 — 학습 자료 모으기가 실패해도 수정은 끝낸다
                traceback.print_exc()
        jobs_volume.commit()
        shutil.rmtree(work, ignore_errors=True)
        summary = {**(st.get("summary") or {}), **res["summary"]} if st.get("edits") and not st.get("source_job") else res["summary"]
        return _set_status(job_id, status="done", progress=100, message="완료", eta_seconds=0, files=files,
                           summary=summary, timings=res["timings"], seconds=round(_now() - started, 1),
                           version=int(st.get("version", 0)) + 1, edits_before=None, **train_saved)
    except Exception as e:  # noqa: BLE001
        traceback.print_exc()
        if st.get("edits_before") is not None and old_files:       # 제자리 수정이 안 되면 악보를 잃지 않게 수정 전으로
            return _set_status(job_id, status="done", progress=100, message="완료", eta_seconds=0, edits=st["edits_before"],
                               edits_before=None, edit_error=str(e)[-300:] or "수정을 적용하지 못했습니다")
        return _set_status(job_id, status="error", error=str(e)[-1500:], seconds=round(_now() - started, 1))


def _clip_input(src: Path, job_dir: Path, start: float, end: float) -> Path:
    """오디오 자르기: 올린 파일에서 고른 구간만 소리(input.flac)로 남긴다. 이 뒤로 채보·박자·남겨 두는 소리(sound.m4a)·
    작업실 파형이 모두 이 구간 기준이다. 원본은 지운다."""
    import subprocess
    tmp = job_dir / "clip_tmp.flac"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}", "-i", str(src),
                    "-vn", "-ac", "2", "-ar", "44100", str(tmp)], check=True, capture_output=True, text=True, timeout=600)
    src.unlink(missing_ok=True)
    dst = job_dir / "input.flac"
    tmp.replace(dst)
    jobs_volume.commit()
    return dst


# ---------- 마디 다시 듣고 고치기 (3-17, relisten.py) ------------------------------------------------------------
def _relisten(job_id: str, device: str, multi_model) -> dict | None:
    """고른 마디를 남겨 둔 원곡 소리에서 다시 듣고 수정 하나를 돌려준다. 악기를 나눠야 하는 곡인데 GPU 가 아니면 None."""
    import sys
    import tempfile
    sys.path.insert(0, REMOTE_ENGINE)
    import analysis as A
    import relisten as RL
    jobs_volume.reload()
    st = _job_status(job_id) or {}
    ids = [j for j in (st.get("source_job"), job_id) if j]
    src = next((p for j in ids if (p := JOBS_ROOT / j / "out" / FILE_NAMES["analysis"]).exists()), None)
    sound = next((p for j in ids if (p := JOBS_ROOT / j / SOUND_FILE).exists()), None)
    if src is None or sound is None:
        raise RL.NotHeard("보관 중인 원곡 소리가 없어 다시 들을 수 없습니다")
    an, _ = RL.apply(A.load(src), st.get("edits"))
    if device == "cpu" and not RL.whole_mix(an):
        return None
    ask = st["relisten"]
    return RL.run(sound, an, ask["bar"], ask["bar_end"], Path(tempfile.mkdtemp()), device, multi_model)


@app.function(image=image, gpu=GPU, cpu=4.0, memory=12288, timeout=900,
              volumes={"/data": jobs_volume, "/models": models_volume.read_only()})
def relisten_stems(job_id: str) -> dict:
    """노래·밴드 곡: 그 부분의 악기를 나눈 뒤 파트마다 다시 듣는다."""
    import sys
    sys.path.insert(0, REMOTE_ENGINE)
    import relisten as RL
    try:
        return {"edit": _relisten(job_id, _device(), _multi_model)}
    except RL.NotHeard as e:
        return {"error": str(e)}


@app.function(image=image, cpu=2.0, memory=4096, timeout=1500, volumes={"/data": jobs_volume})
def process_relisten(job_id: str) -> dict:
    """고른 마디를 다시 듣고(status "relisten": bar·bar_end) 수정으로 더한 뒤 악보를 다시 그린다. 안 되면 악보는 그대로."""
    import sys
    import traceback
    sys.path.insert(0, REMOTE_ENGINE)
    import relisten as RL
    before = list((_job_status(job_id) or {}).get("edits") or [])
    try:
        op = _relisten(job_id, "cpu", _multi_model)
        if op is None:
            got = relisten_stems.remote(job_id)
            if got.get("error"):
                raise RL.NotHeard(got["error"])
            op = got["edit"]
    except Exception as e:  # noqa: BLE001
        if not isinstance(e, RL.NotHeard):
            traceback.print_exc()
        why = str(e) if isinstance(e, RL.NotHeard) else "원음을 다시 듣지 못했습니다. 잠시 뒤 다시 해 주세요"
        if ((_job_status(job_id) or {}).get("relisten") or {}).get("redraw"):      # 함께 보낸 다른 수정은 적용한다
            _set_status(job_id, edit_error=why)
            return process_arrange.local(job_id)
        return _set_status(job_id, status="done", progress=100, message="완료", eta_seconds=0, edit_error=why)
    _set_status(job_id, edits=before + [op], edits_before=before, status="arranging", progress=STAGE_PROGRESS_ARRANGING,
                message="다시 들은 음으로 악보 그리는 중", eta_seconds=10)
    return process_arrange.local(job_id)


def preview_xml(xml: str, measures: int) -> str:
    """MusicXML 의 각 파트에서 앞 `measures` 마디만 남긴다 (비회원 맛보기)."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml.encode("utf-8"))
    for part in root.findall("part"):
        for m in part.findall("measure")[measures:]:
            part.remove(m)
    return '<?xml version="1.0" encoding="utf-8"?>\n' + ET.tostring(root, encoding="unicode")


# ---------- HTTP API -------------------------------------------------------------------------------------------
@app.function(image=image, cpu=1.0, memory=2048, timeout=300, volumes={"/data": jobs_volume}, secrets=[api_secret],
              min_containers=0)
@modal.concurrent(max_inputs=20)
@modal.asgi_app()
def api():
    import re
    import secrets
    import shutil
    import subprocess
    import tempfile

    from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, Request, UploadFile
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import FileResponse, JSONResponse
    from starlette.background import BackgroundTask

    web = FastAPI(title="소리악보 변환 API", version="0.2")
    # 브라우저가 파일을 직접 올리므로 CORS 허용. 허용 주소는 배포 시 ALLOWED_ORIGINS (쉼표 구분, * 는 전체).
    origins = [o.strip() for o in os.environ.get("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
    web.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "DELETE"],
                       allow_headers=["Authorization", "X-Upload-Ticket", "X-Access-Key", "Content-Type"])
    token_expected = os.environ.get("TRANSCRIBE_API_TOKEN", "")

    def is_server(authorization: str | None) -> bool:
        if not token_expected:
            raise HTTPException(503, "서버에 TRANSCRIBE_API_TOKEN 이 설정되지 않았습니다")
        return bool(authorization and authorization.startswith("Bearer ")
                    and secrets.compare_digest(authorization[7:], token_expected))

    def auth(authorization: str | None = Header(default=None)):
        """서버 토큰만 허용 (티켓 발급 등 관리 요청)."""
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "Authorization: Bearer <token> 이 필요합니다")
        if not is_server(authorization):
            raise HTTPException(403, "토큰이 올바르지 않습니다")

    def consume_ticket(ticket: str) -> dict:
        info = status_dict.pop(f"ticket:{ticket}", None)
        if not info or info.get("failed") or _now() - info.get("created_at", 0) > TICKET_SECONDS:
            raise HTTPException(403, "업로드 티켓이 없거나 만료되었습니다. 다시 시도해 주세요")
        return info

    def job_auth(job_id: str, authorization: str | None, x_access_key: str | None, key: str | None) -> dict:
        """서버 토큰이거나, 그 작업의 access_key 를 가진 요청만 상태·파일을 읽는다."""
        st = _job_status(job_id)
        if st is None:
            raise HTTPException(404, "작업을 찾을 수 없습니다")
        if authorization and is_server(authorization):
            return st
        provided = x_access_key or key or ""
        if not provided or not secrets.compare_digest(provided, st.get("access_key", "")):
            raise HTTPException(403, "이 작업을 볼 권한이 없습니다")
        return st

    def check_edits(edits, song_only: bool = False) -> list[dict]:
        """부분 수정 목록 검사 (engine/edits.py). song_only: 곡 전체에 걸리는 수정(조옮김·빠르기·코드·반주법)만 남긴다."""
        import sys
        sys.path.insert(0, REMOTE_ENGINE)
        import edits as E
        try:
            value = E.validate(edits or [])
        except (ValueError, TypeError, KeyError) as e:
            raise HTTPException(400, f"수정 내용이 올바르지 않습니다: {e}") from e
        return [e for e in value if e["op"] in E.SONG_OPS] if song_only else value

    def check_parts(arrangement: str, parts) -> list | None:
        """자유 편성(custom)이면 [{"role", "instrument"}] 목록을 검사한다 (문자열 JSON 또는 목록)."""
        if arrangement != "custom":
            return None
        import json
        import sys
        sys.path.insert(0, REMOTE_ENGINE)
        import orchestrate
        try:
            value = json.loads(parts) if isinstance(parts, str) else parts
            return orchestrate.validate(value or [])
        except (ValueError, TypeError) as e:
            raise HTTPException(400, f"편성(parts)이 올바르지 않습니다: {e}") from e

    def check_sheet(value) -> list | None:
        """코드 악보(2-3b): 연주 순서의 코드 이름 목록 (문자열 JSON 또는 목록). 없으면 None."""
        if value in (None, "", []):
            return None
        import json
        try:
            names = json.loads(value) if isinstance(value, str) else value
        except ValueError as e:
            raise HTTPException(400, "chord_sheet 는 코드 이름 목록(JSON)이어야 합니다") from e
        if not isinstance(names, list) or len(names) > 600 or not all(isinstance(n, str) and 0 < len(n) <= 16 for n in names):
            raise HTTPException(400, "chord_sheet: 코드 이름(16자 이하) 600개까지")
        return names or None

    def check_lyrics(value) -> str | None:
        """가사 악보: 사진·PDF 에서 읽은 가사 글 (부르는 순서). 6000자까지."""
        if value in (None, ""):
            return None
        if not isinstance(value, str) or len(value) > 6000:
            raise HTTPException(400, "lyrics_sheet: 가사 글 6000자까지")
        return value.strip() or None

    def check_clip(start, end, duration: float, on_screen: bool) -> list | None:
        """오디오 자르기: 고른 구간 [시작 초, 끝 초]. 안 골랐거나 곡 전체면 None. 영상 속 악보 읽기는 영상 전체를 본다."""
        if (start is None and end is None) or on_screen:
            return None
        s = max(0.0, float(start or 0))
        e = min(duration, float(duration if end is None else end))
        if not e - s >= MIN_CLIP:   # NaN 도 여기서 걸린다
            raise HTTPException(400, f"고른 구간이 너무 짧습니다 ({MIN_CLIP:.0f}초 이상 골라 주세요)")
        if e - s > MAX_SECONDS + 0.5:
            raise HTTPException(400, "고른 구간이 10분을 넘습니다. 10분 이하로 골라 주세요")
        if s < 0.05 and e > duration - 0.05:
            return None
        return [round(s, 2), round(e, 2)]

    def check_sources(value) -> list | None:
        """곡에 있는 파트: SOURCES 의 부분집합 (문자열 JSON 또는 목록). 없으면 엔진이 들리는 악기를 자동 감지.
        ["guitar"] 는 기타 솔로(악기 분리 생략)."""
        if value in (None, "", []):
            return None
        import json
        try:
            names = json.loads(value) if isinstance(value, str) else value
        except ValueError as e:
            raise HTTPException(400, "sources 는 파트 이름 목록(JSON)이어야 합니다") from e
        if not isinstance(names, list) or not all(n in SOURCES for n in names):
            raise HTTPException(400, f"sources 는 {SOURCES} 중에서 고릅니다")
        return sorted(set(names)) or None

    def probe_duration(path: Path) -> float:
        p = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                           capture_output=True, text=True, timeout=60)
        try:
            return float(p.stdout.strip())
        except ValueError:
            pass
        # 브라우저 녹음(MediaRecorder webm)은 길이 메타데이터가 없다 → 끝까지 해독해 마지막 time= 으로 잰다
        d = subprocess.run(["ffmpeg", "-v", "info", "-i", str(path), "-vn", "-f", "null", "-"],
                           capture_output=True, text=True, timeout=120)
        m = re.findall(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)", d.stderr)
        if m:
            h, mi, s = m[-1]
            return int(h) * 3600 + int(mi) * 60 + float(s)
        raise HTTPException(400, "음원·동영상 파일을 읽을 수 없습니다")

    def safe_title(name: str) -> str:
        stem = re.sub(r"\s*\[[\w-]{11}\]$", "", Path(name).stem)      # 내려받은 영상 이름 끝의 영상 번호 [Zo7a0bZ_Ugg]
        stem = re.sub(r"[\\/:*?\"<>|\x00-\x1f]", " ", stem).strip()
        return stem[:80] or "소리악보"

    def queue_position(job_id: str) -> int:
        """내 앞에 대기 중인 작업 수 (아직 처리 시작 전인 작업만)."""
        me = status_dict.get(job_id) or {}
        n = 0
        for other_id, s in status_dict.items():
            if not isinstance(s, dict):          # 사용량 카운터(quota:…)는 숫자
                continue
            if other_id != job_id and s.get("status") == "queued" and s.get("created_at", 0) < me.get("created_at", 0):
                n += 1
        return n

    @web.get("/health")
    def health():
        import sys
        sys.path.insert(0, REMOTE_ENGINE)
        from engine_version import ENGINE_VERSION
        return {"ok": True, "gpu": GPU or "cpu", "origins": origins, "engine_version": ENGINE_VERSION}

    @web.get("/quota/{quota_id}", dependencies=[Depends(auth)])
    def get_quota(quota_id: str):
        return quota_state(quota_id)

    @web.post("/tickets", dependencies=[Depends(auth)])
    def create_ticket(quota_id: str | None = Query(default=None), plan: str = Query(default="full"),
                      user: str | None = Query(default=None), admin: bool = Query(default=False)):
        """브라우저 직접 업로드용 1회용 티켓 (Next.js 서버만 발급 요청).
        plan=member: 회원 — 곡 수는 Next.js 가 Supabase 에서 이미 차감했으므로 여기선 검사하지 않는다.
        plan=preview: 비회원 맛보기 — 기기·IP(quota_id) 당 하루 PREVIEW_DAILY 곡, 결과는 앞부분 악보만.
        plan=full: 예전 화면 — quota_id 당 하루 DAILY_LIMIT 회."""
        if plan not in PLANS:
            raise HTTPException(400, f"plan 은 {PLANS} 중 하나")
        limit = PREVIEW_DAILY if plan == "preview" else None
        quota = quota_state(quota_id, limit) if quota_id and plan != "member" else None
        if quota and quota["remaining"] <= 0:
            msg = ("오늘 맛보기를 이미 썼습니다. 회원가입하면 2곡을 전체 악보로 변환할 수 있어요" if plan == "preview"
                   else f"오늘 사용량({quota['limit']}회)을 모두 썼습니다. 내일 다시 시도해 주세요")
            raise HTTPException(429, msg, headers={"X-Quota-Resets-At": str(quota["resets_at"])})
        ticket = secrets.token_urlsafe(24)
        status_dict[f"ticket:{ticket}"] = {"created_at": _now(), "quota_id": quota_id, "plan": plan, "user": user,
                                           "limit": limit, "admin": admin}   # admin: Next.js 가 관리자 계정에만 붙인다
        return {"ticket": ticket, "expires_in": TICKET_SECONDS, "quota": quota}

    @web.post("/jobs")
    async def create_job(file: UploadFile = File(...), arrangement: str = Form("score"),
                         instrument: str = Form("guitar"), level: str = Form("easy"), title: str | None = Form(None),
                         parts: str | None = Form(None), chord_sheet: str | None = Form(None),
                         sources: str | None = Form(None), pages: list[UploadFile] = File(default=[]),
                         lyrics_sheet: str | None = Form(None), video_score: bool = Form(False),
                         engine: str | None = Form(None),
                         start: float | None = Form(None), end: float | None = Form(None),
                         authorization: str | None = Header(default=None),
                         x_upload_ticket: str | None = Header(default=None)):
        if authorization and is_server(authorization):
            ticket_info = {"admin": True}
        elif x_upload_ticket:
            ticket_info = consume_ticket(x_upload_ticket)
            ticket_info["ticket"] = x_upload_ticket
        else:
            raise HTTPException(401, "Authorization: Bearer <token> 또는 X-Upload-Ticket 이 필요합니다")
        try:
            if engine not in (None, "", "default", "muscriptor"):
                raise HTTPException(400, "engine 은 default 또는 muscriptor")
            if engine == "muscriptor" and not ticket_info.get("admin"):
                raise HTTPException(403, "MuScriptor 는 관리자 시험용입니다")
            return await _create_job(file, arrangement, instrument, level, title, parts, chord_sheet, ticket_info,
                                     sources, pages, lyrics_sheet, video_score, engine, (start, end))
        except HTTPException:
            if ticket_info.get("plan") == "member":   # 회원 곡을 되돌릴 수 있게 실패한 티켓으로 남긴다
                status_dict[f"ticket:{ticket_info['ticket']}"] = {**ticket_info, "failed": True, "created_at": _now()}
            raise

    @web.post("/jobs/link")
    def create_job_from_link(url: str = Form(...), arrangement: str = Form("score"),
                             instrument: str = Form("guitar"), level: str = Form("easy"), title: str | None = Form(None),
                             parts: str | None = Form(None), chord_sheet: str | None = Form(None),
                             sources: str | None = Form(None), lyrics_sheet: str | None = Form(None),
                             authorization: str | None = Header(default=None),
                             x_upload_ticket: str | None = Header(default=None)):
        """링크 채보 (2-4): 파일 대신 링크를 받아 변환 컨테이너가 소리만 내려받은 뒤 같은 파이프라인을 돈다.
        인증·사용량 계산은 /jobs 와 같다. 받기는 작업 안에서 하므로 실패하면 status=error 로 알린다."""
        if authorization and is_server(authorization):
            ticket_info = {}
        elif x_upload_ticket:
            ticket_info = consume_ticket(x_upload_ticket)
            ticket_info["ticket"] = x_upload_ticket
        else:
            raise HTTPException(401, "Authorization: Bearer <token> 또는 X-Upload-Ticket 이 필요합니다")
        try:
            url = (url or "").strip()
            if len(url) > 2000 or not link_host_ok(url):
                raise HTTPException(400, "유튜브·비메오·사운드클라우드·구글드라이브·드롭박스 링크 또는 음원 파일 주소(https)만 됩니다")
            qid = ticket_info.get("quota_id") if ticket_info.get("plan") != "member" else None
            if qid and quota_state(qid, ticket_info.get("limit"))["remaining"] <= 0:
                raise HTTPException(429, "오늘 사용량을 모두 썼습니다. 내일 다시 시도해 주세요")
            if arrangement not in ARRANGEMENTS or instrument not in INSTRUMENTS or level not in LEVELS:
                raise HTTPException(400, "arrangement / instrument / level 값이 올바르지 않습니다")
            part_list = check_parts(arrangement, parts)
            sheet = check_sheet(chord_sheet)
            srcs = check_sources(sources)
            lyr = check_lyrics(lyrics_sheet)
        except HTTPException:
            if ticket_info.get("plan") == "member":
                status_dict[f"ticket:{ticket_info['ticket']}"] = {**ticket_info, "failed": True, "created_at": _now()}
            raise

        job_id = secrets.token_urlsafe(12)
        access_key = secrets.token_urlsafe(24)
        (JOBS_ROOT / job_id).mkdir(parents=True, exist_ok=True)
        jobs_volume.commit()
        _set_status(job_id, status="queued", progress=0, message="대기 중", created_at=_now(), duration=0,
                    size=0, filename=None, source_url=url, title=safe_title(title) if title else "링크 곡",
                    arrangement=arrangement, instrument=instrument, level=level, access_key=access_key,
                    parts=part_list, chord_sheet=sheet, sources=srcs, lyrics_sheet=lyr, quota_id=ticket_info.get("quota_id"),
                    plan=ticket_info.get("plan", "full"), user=ticket_info.get("user"),
                    eta_seconds=int(240 * SPEED_RATIO["gpu" if GPU else "cpu"]))
        counted = ticket_info.get("quota_id") and ticket_info.get("plan") != "member"
        if counted:
            quota_consume(ticket_info["quota_id"])
        call = process_job.spawn(job_id)
        _set_status(job_id, call_id=call.object_id)
        quota = quota_state(ticket_info["quota_id"], ticket_info.get("limit")) if counted else None
        return JSONResponse({"job_id": job_id, "access_key": access_key, "quota": quota}, status_code=202)

    @web.delete("/tickets/{ticket}", dependencies=[Depends(auth)])
    def revoke_ticket(ticket: str):
        """아직 안 쓴(또는 업로드가 실패한) 티켓을 없앤다. revoked=True 일 때만 Next.js 가 회원 곡을 되돌린다."""
        return {"revoked": status_dict.pop(f"ticket:{ticket}", None) is not None}

    async def _save_upload(file, ext: str, dst: Path) -> int:
        """300MB 제한: 스트리밍으로 받으며 넘으면 바로 중단"""
        size = 0
        with dst.open("wb") as f:
            while chunk := await file.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_BYTES:
                    raise HTTPException(400, "파일은 300MB 이하만 올릴 수 있습니다")
                f.write(chunk)
        return size

    async def _create_job(file, arrangement, instrument, level, title, parts, chord_sheet, ticket_info, sources=None,
                          pages=None, lyrics_sheet=None, video_score=False, engine=None, clip=(None, None)):
        qid = ticket_info.get("quota_id") if ticket_info.get("plan") != "member" else None
        if qid and quota_state(qid, ticket_info.get("limit"))["remaining"] <= 0:   # 티켓을 여러 장 받아 두고 쓰는 경우
            raise HTTPException(429, "오늘 사용량을 모두 썼습니다. 내일 다시 시도해 주세요")
        if arrangement not in ARRANGEMENTS:
            raise HTTPException(400, f"arrangement 는 {ARRANGEMENTS} 중 하나")
        if instrument not in INSTRUMENTS:
            raise HTTPException(400, f"instrument 는 {INSTRUMENTS} 중 하나")
        if level not in LEVELS:
            raise HTTPException(400, f"level 은 {LEVELS} 중 하나")
        part_list = check_parts(arrangement, parts)
        sheet = check_sheet(chord_sheet)
        srcs = check_sources(sources)
        lyr = check_lyrics(lyrics_sheet)
        ext = Path(file.filename or "").suffix.lower()
        is_sheet = ext in SHEET_EXT or ext in IMAGE_EXT          # 악보 입력 (3-4)
        if ext not in ALLOWED_EXT and not is_sheet:
            raise HTTPException(400, f"지원 형식: {', '.join(sorted(ALLOWED_EXT | SHEET_EXT | IMAGE_EXT))}")
        on_screen = bool(video_score) and ext in VIDEO_EXT        # 영상 속 악보 그대로 (3-9)
        engine = "muscriptor" if engine == "muscriptor" and not is_sheet and not on_screen else None
        pages = [p for p in (pages or []) if p.filename]
        if pages and ext not in IMAGE_EXT:
            raise HTTPException(400, "여러 장은 악보 사진일 때만 올릴 수 있습니다")
        if len(pages) + 1 > MAX_PAGES:
            raise HTTPException(400, f"악보 사진은 한 곡에 {MAX_PAGES}장까지입니다")

        tmp_dir = Path(tempfile.mkdtemp())
        tmp = tmp_dir / f"input{ext}"
        size = await _save_upload(file, ext, tmp)
        page_files = []
        for i, pg in enumerate(pages, start=2):
            pext = Path(pg.filename or "").suffix.lower()
            if pext not in IMAGE_EXT or pext == ".pdf":
                raise HTTPException(400, "추가 장은 사진(png·jpg·webp)만 됩니다")
            dst = tmp_dir / f"page_{i:02d}{pext}"
            size += await _save_upload(pg, pext, dst)
            page_files.append(dst)
        cut, whole = None, None
        if is_sheet:
            duration = 0.0
        else:
            duration = probe_duration(tmp)
            cut = check_clip(*clip, duration, on_screen)
            if duration > (MAX_FILE_SECONDS if cut else MAX_SECONDS):
                raise HTTPException(400, f"10분 이하 음원만 올릴 수 있습니다 (지금 {int(duration // 60)}분 {int(duration % 60)}초). "
                                         + ("긴 파일은 올릴 때 10분 이하 구간을 골라 주세요 (30분 파일까지)" if duration <= MAX_FILE_SECONDS else ""))
            if cut:
                whole, duration = duration, cut[1] - cut[0]

        job_id = secrets.token_urlsafe(12)
        access_key = secrets.token_urlsafe(24)
        job_dir = JOBS_ROOT / job_id
        job_dir.mkdir(parents=True, exist_ok=True)
        shutil.move(str(tmp), job_dir / f"input{ext}")   # /tmp → Volume 은 장치가 달라 rename 불가
        for pf in page_files:
            shutil.move(str(pf), job_dir / pf.name)
        shutil.rmtree(tmp_dir, ignore_errors=True)
        jobs_volume.commit()

        _set_status(job_id, status="queued", progress=0, message="대기 중", created_at=_now(), duration=duration,
                    size=size, filename=file.filename, title=safe_title(title or file.filename or ""),
                    arrangement=arrangement, instrument=instrument, level=level, access_key=access_key,
                    parts=part_list, chord_sheet=sheet, sources=srcs, lyrics_sheet=lyr, quota_id=ticket_info.get("quota_id"),
                    plan=ticket_info.get("plan", "full"), user=ticket_info.get("user"),
                    origin="sheet" if is_sheet or on_screen else "audio", video_score=on_screen, pages=len(page_files) + 1,
                    engine=engine, clip=cut, file_duration=whole,
                    eta_seconds=video_score_eta(duration) if on_screen else (90 if ext in IMAGE_EXT else 30) if is_sheet else int(duration * SPEED_RATIO["gpu" if GPU else "cpu"]))
        counted = ticket_info.get("quota_id") and ticket_info.get("plan") != "member"
        if counted:
            quota_consume(ticket_info["quota_id"])
        call = process_job.spawn(job_id)
        _set_status(job_id, call_id=call.object_id)
        quota = quota_state(ticket_info["quota_id"], ticket_info.get("limit")) if counted else None
        return JSONResponse({"job_id": job_id, "access_key": access_key, "quota": quota}, status_code=202)

    @web.get("/jobs/{job_id}")
    def get_job(job_id: str, authorization: str | None = Header(default=None),
                x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        st = job_auth(job_id, authorization, x_access_key, key)
        public = {k: st.get(k) for k in ("status", "progress", "message", "eta_seconds", "error", "title", "arrangement",
                                          "instrument", "level", "duration", "files", "summary", "timings", "seconds",
                                          "created_at", "updated_at", "parts", "source_job", "plan", "sources", "edits", "version", "origin", "sound", "engine", "edit_error")}
        if st.get("plan") == "preview":
            public["preview_measures"] = PREVIEW_MEASURES
        public["job_id"] = job_id
        if st.get("status") == "queued":
            public["queue_position"] = queue_position(job_id)
            # 앞에 기다리는 곡이 없는데 15초 넘게 대기면 GPU 서버를 새로 켜는 중 (한동안 안 썼거나 배포 직후: 1~4분)
            if not public["queue_position"] and _now() - float(st.get("created_at") or _now()) > 15:
                public["message"] = "변환 서버를 켜는 중 (한동안 쓰지 않았으면 1~3분 걸려요)"
        return public

    @web.post("/jobs/{job_id}/retry")
    def retry_job(job_id: str, authorization: str | None = Header(default=None),
                  x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """실패한 작업을 같은 입력 파일로 다시 돌린다 (입력은 Volume 에 남아 있다)."""
        st = job_auth(job_id, authorization, x_access_key, key)
        if st.get("status") not in ("error", "done"):
            raise HTTPException(409, "아직 처리 중인 작업입니다")
        _set_status(job_id, status="queued", progress=0, message="대기 중", error=None, files=None, summary=None,
                    eta_seconds=int(float(st.get("duration", 240)) * SPEED_RATIO["gpu" if GPU else "cpu"]))
        call = (process_arrange if st.get("source_job") else process_job).spawn(job_id)
        _set_status(job_id, call_id=call.object_id)
        return {"job_id": job_id, "status": "queued"}

    @web.post("/jobs/{job_id}/arrange")
    async def arrange_job(job_id: str, request: Request, authorization: str | None = Header(default=None),
                          x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """끝난 작업을 다른 편성으로 다시 편곡 (2-3). 본문 JSON: {arrangement, instrument, level, parts, title}.
        원본 작업의 access_key 로 요청하고, 새 작업의 job_id·access_key 를 돌려준다. 하루 사용량은 쓰지 않는다."""
        st = job_auth(job_id, authorization, x_access_key, key)
        if st.get("plan") == "preview":
            raise HTTPException(403, "맛보기 악보는 다시 편곡할 수 없습니다. 회원가입 후 전체 악보로 열어 주세요")
        if st.get("source_job") and _job_status(st["source_job"]):   # 다시 편곡한 작업에서 또 편곡하면 원본을 기준으로 (원본을 지웠으면 이 곡으로)
            job_id, st = st["source_job"], _job_status(st["source_job"]) or {}
        if st.get("status") != "done":
            raise HTTPException(409, "원본 변환이 아직 끝나지 않았습니다")
        if not _exists(JOBS_ROOT / job_id / "out" / FILE_NAMES["analysis"]):
            raise HTTPException(410, "이 곡은 다시 편곡할 수 없습니다 (예전 방식으로 변환된 곡). 새로 변환해 주세요")
        if int(st.get("rearranged", 0)) >= MAX_REARRANGE:
            raise HTTPException(429, f"한 곡은 {MAX_REARRANGE}번까지 다시 편곡할 수 있습니다")
        try:
            body = await request.json()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, "JSON 본문이 필요합니다") from e
        arrangement = body.get("arrangement", "custom")
        instrument = body.get("instrument", "guitar")
        level = body.get("level", st.get("level", "easy"))
        if arrangement not in ARRANGEMENTS or instrument not in INSTRUMENTS or level not in LEVELS:
            raise HTTPException(400, "arrangement / instrument / level 값이 올바르지 않습니다")
        part_list = check_parts(arrangement, body.get("parts"))
        sheet = check_sheet(body.get("chord_sheet"))
        lyr = check_lyrics(body.get("lyrics_sheet"))
        carried = check_edits(body.get("edits"), song_only=True)     # 조옮김·빠르기·코드는 새 편성에도 이어진다
        new_id = secrets.token_urlsafe(12)
        access = secrets.token_urlsafe(24)
        _set_status(job_id, rearranged=int(st.get("rearranged", 0)) + 1)
        _set_status(new_id, status="queued", progress=0, message="대기 중", created_at=_now(),
                    duration=st.get("duration"), title=safe_title(body.get("title") or st.get("title", "")),
                    arrangement=arrangement, instrument=instrument, level=level, parts=part_list,
                    chord_sheet=sheet, lyrics_sheet=lyr, access_key=access, source_job=job_id, eta_seconds=15,
                    plan=st.get("plan", "full"), user=st.get("user"), edits=carried or None, sung=True)
        call = process_arrange.spawn(new_id)
        _set_status(new_id, call_id=call.object_id)
        return JSONResponse({"job_id": new_id, "access_key": access}, status_code=202)

    @web.post("/jobs/{job_id}/edit")
    async def edit_job(job_id: str, request: Request, authorization: str | None = Header(default=None),
                       x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """악보 부분 수정 (3-3). 본문 JSON: {"edits": [{op, part, bar, ...}]} 또는 {"edits": [], "reset": true}.
        편집은 이 작업에 누적되고, 같은 편성으로 제자리에서 다시 만든다 (몇 초, 사용량 안 씀). 끝나면 version 이 1 오른다."""
        st = job_auth(job_id, authorization, x_access_key, key)
        if st.get("plan") == "preview":
            raise HTTPException(403, "맛보기 악보는 수정할 수 없습니다. 회원가입 후 전체 악보로 열어 주세요")
        if st.get("status") != "done":
            raise HTTPException(409, "변환이 아직 끝나지 않았습니다")
        try:
            body = await request.json()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, "JSON 본문이 필요합니다") from e
        new = check_edits(body.get("edits"))
        import edits as E
        before = list(st.get("edits") or [])
        current = ([] if body.get("reset") else list(before)) + new
        if len(current) > E.MAX_EDITS:
            raise HTTPException(429, f"한 곡에 수정은 {E.MAX_EDITS}개까지입니다")
        src = JOBS_ROOT / (st.get("source_job") or job_id) / "out" / FILE_NAMES["analysis"]
        if not _exists(src):
            raise HTTPException(410, "이 곡은 수정할 수 없습니다 (예전 방식으로 변환된 곡). 새로 변환해 주세요")
        train_ok = bool(body.get("train_ok")) and st.get("plan") == "member"   # 학습 동의 (trainset.py)
        if st.get("train_ok") and not train_ok:   # 동의를 거두면 이 곡에서 모은 묶음도 지운다
            import trainset
            trainset.forget(job_id, JOBS_ROOT.parent / "train")
            jobs_volume.commit()
        _set_status(job_id, edits=current, edits_before=before, edit_error=None, status="arranging",
                    progress=STAGE_PROGRESS_ARRANGING, message="수정 적용 중", eta_seconds=10, train_ok=train_ok)
        call = process_arrange.spawn(job_id)
        _set_status(job_id, call_id=call.object_id)
        return JSONResponse({"job_id": job_id, "edits": E.describe(current), "count": len(current)}, status_code=202)

    @web.post("/jobs/{job_id}/relisten")
    async def relisten_job(job_id: str, request: Request, authorization: str | None = Header(default=None),
                           x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """고른 마디를 원음에서 다시 듣고 고친다 (3-17). 본문 JSON: {"bar", "bar_end", "edits": 먼저 적용할 수정(선택)}.
        1~2분 뒤 version 이 오르거나, 고칠 것이 없으면 악보는 그대로 두고 edit_error 에 까닭이 적힌다."""
        import sys
        sys.path.insert(0, REMOTE_ENGINE)
        import edits as E
        import relisten as RL
        st = job_auth(job_id, authorization, x_access_key, key)
        if st.get("plan") == "preview":
            raise HTTPException(403, "맛보기 악보는 수정할 수 없습니다. 회원가입 후 전체 악보로 열어 주세요")
        if st.get("status") != "done":
            raise HTTPException(409, "변환이 아직 끝나지 않았습니다")
        try:
            body = await request.json()
            bar = int(body.get("bar") or 0)
            bar_end = max(bar, int(body.get("bar_end") or bar))
            RL.check({"origin": st.get("origin")}, bar, bar_end)
        except RL.NotHeard as e:
            raise HTTPException(400, str(e)) from e
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, "bar·bar_end 가 든 JSON 본문이 필요합니다") from e
        new = check_edits(body.get("edits"))
        current = list(st.get("edits") or []) + new
        if len(current) >= E.MAX_EDITS:
            raise HTTPException(429, f"한 곡에 수정은 {E.MAX_EDITS}개까지입니다")
        if int(st.get("relistened", 0)) >= MAX_RELISTEN:
            raise HTTPException(429, f"한 곡에서 {MAX_RELISTEN}번까지 다시 들을 수 있습니다")
        _reload()
        if sound_file(job_id, st) is None:
            raise HTTPException(410, "보관 중인 원곡 소리가 없어 다시 들을 수 없습니다. 음원을 다시 올려 주세요")
        _set_status(job_id, edits=current, edits_before=None, edit_error=None, relisten={"bar": bar, "bar_end": bar_end, "redraw": bool(new)},
                    relistened=int(st.get("relistened", 0)) + 1, status="transcribing", progress=30,
                    message=f"{bar}{f'~{bar_end}' if bar_end > bar else ''}마디 원음을 다시 듣는 중 (1~2분)", eta_seconds=90)
        call = process_relisten.spawn(job_id)
        _set_status(job_id, call_id=call.object_id)
        return JSONResponse({"job_id": job_id, "bar": bar, "bar_end": bar_end}, status_code=202)

    @web.post("/jobs/{job_id}/unlock", dependencies=[Depends(auth)])
    def unlock_job(job_id: str, user: str | None = Query(default=None)):
        """맛보기 → 전체 악보 (Next.js 서버가 회원의 곡 1개를 차감한 뒤 부른다)."""
        st = _job_status(job_id)
        if st is None:
            raise HTTPException(404, "작업을 찾을 수 없습니다")
        _set_status(job_id, plan="member", user=user or st.get("user"), unlocked_at=_now())
        return {"job_id": job_id, "plan": "member"}

    @web.delete("/jobs/{job_id}")
    def delete_job(job_id: str, authorization: str | None = Header(default=None),
                   x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """변환 기록 삭제: 올린 음원과 결과 파일을 지운다 (진행 중이면 먼저 멈춘다)."""
        st = job_auth(job_id, authorization, x_access_key, key)
        if st.get("status") not in ("done", "error") and st.get("call_id"):
            try:
                modal.FunctionCall.from_id(st["call_id"]).cancel()
            except Exception:  # noqa: BLE001
                pass
        _reload()
        shutil.rmtree(JOBS_ROOT / job_id, ignore_errors=True)
        shutil.rmtree(JOBS_ROOT.parent / "train" / job_id, ignore_errors=True)   # 학습용 묶음도 (3-13)
        jobs_volume.commit()
        status_dict.pop(job_id, None)
        return {"job_id": job_id, "deleted": True}

    @web.delete("/jobs/{job_id}/train")
    def forget_train(job_id: str, authorization: str | None = Header(default=None),
                     x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """학습 참여를 끄면 화면이 회원의 곡마다 부른다: 그 곡에서 모은 학습 묶음을 지우고 더는 모으지 않는다 (3-13)."""
        st = job_auth(job_id, authorization, x_access_key, key)
        jobs_volume.reload()
        shutil.rmtree(JOBS_ROOT.parent / "train" / job_id, ignore_errors=True)
        jobs_volume.commit()
        if st.get("train_ok"):
            _set_status(job_id, train_ok=False)
        return {"job_id": job_id, "train": False}

    @web.delete("/jobs/{job_id}/sound")
    def delete_sound(job_id: str, authorization: str | None = Header(default=None),
                     x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """악보는 두고 남겨 둔 원곡 소리만 지운다 (3-10)."""
        st = job_auth(job_id, authorization, x_access_key, key)
        if st.get("status") not in ("done", "error"):
            raise HTTPException(409, "아직 처리 중인 작업입니다")
        _reload()
        (JOBS_ROOT / job_id / SOUND_FILE).unlink(missing_ok=True)
        shutil.rmtree(JOBS_ROOT.parent / "train" / job_id, ignore_errors=True)   # 소리를 지우면 그 소리로 만든 학습 묶음도 (3-13)
        jobs_volume.commit()
        _set_status(job_id, sound=False, train_ok=False)
        return {"job_id": job_id, "sound": False}

    def sound_file(job_id: str, st: dict) -> Path | None:
        """남겨 둔 원곡 소리: 다시 편곡한 곡이면 원본 작업의 것."""
        for jid in (job_id, st.get("source_job")):
            if jid and _exists(JOBS_ROOT / jid / SOUND_FILE):
                return JOBS_ROOT / jid / SOUND_FILE
        return None

    @web.get("/jobs/{job_id}/timeline")
    def get_timeline(job_id: str, authorization: str | None = Header(default=None),
                     x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """원음과 악보 견주어 듣기 (3-14): {"beats": [[악보 틱, 원음 초], …], "sound": 원음을 내려 줄 수 있는지}."""
        import json
        import sys
        st = job_auth(job_id, authorization, x_access_key, key)
        if st.get("plan") == "preview":
            raise HTTPException(403, "맛보기 악보에서는 쓸 수 없습니다")
        path = None
        for jid in (st.get("source_job"), job_id):
            path = path or (_fresh(JOBS_ROOT / jid / "out" / FILE_NAMES["analysis"]) if jid else None)
        beats: list = []
        if path is not None:
            sys.path.insert(0, REMOTE_ENGINE)
            import edits as E
            import rhythm
            try:
                an = json.loads(path.read_text(encoding="utf-8"))
                rhythm.fix_tempo(an)                       # analysis.load 와 같은 격자
                import relisten
                beats = E.timeline(relisten.apply(an, st.get("edits"))[0])     # 다시 들은 마디는 박 자리도 다시 잡았다
            except Exception as e:  # noqa: BLE001 — 예전 형식의 분석 파일: 파형 없이 악보만
                print(f"[api] timeline {job_id}: {e!r}")
            finally:
                path.unlink(missing_ok=True)
        return {"beats": beats, "sound": sound_file(job_id, st) is not None}

    @web.get("/jobs/{job_id}/sound")
    def get_sound(job_id: str, authorization: str | None = Header(default=None),
                  x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        """남겨 둔 원곡 소리 (3-10) — 올린 회원이 자기 악보와 견주어 들을 때만 쓴다."""
        st = job_auth(job_id, authorization, x_access_key, key)
        if st.get("plan") == "preview":
            raise HTTPException(403, "맛보기 악보에서는 쓸 수 없습니다")
        src = sound_file(job_id, st)
        got = _fresh(src) if src else None
        if got is None:
            raise HTTPException(404, "보관 중인 원곡 소리가 없습니다")
        return FileResponse(str(got), media_type="audio/mp4", background=BackgroundTask(got.unlink, missing_ok=True))

    @web.get("/jobs/{job_id}/files/{name}")
    def get_file(job_id: str, name: str, authorization: str | None = Header(default=None),
                 x_access_key: str | None = Header(default=None), key: str | None = Query(default=None)):
        st = job_auth(job_id, authorization, x_access_key, key)
        if name == "mp3":                              # 악보 소리: 처음 요청할 때 만든다 (30초 안팎)
            if st.get("status") != "done" or "midi" not in (st.get("files") or {}):
                raise HTTPException(409, "아직 결과가 없습니다")
            if st.get("plan") == "preview":
                raise HTTPException(403, "맛보기는 악보 앞부분 보기만 됩니다. 회원가입하면 전체 악보와 파일을 받을 수 있어요")
            mp3 = JOBS_ROOT / job_id / "out" / "score.mp3"
            if not _exists(mp3) or st.get("mp3_version") != int(st.get("version", 0)):
                try:
                    render_audio.remote(job_id)
                except Exception as e:  # noqa: BLE001
                    raise HTTPException(500, "소리 파일을 만들지 못했습니다. 잠시 뒤 다시 시도해 주세요") from e
            got = _fresh(mp3)
            if got is None:
                raise HTTPException(500, "소리 파일을 만들지 못했습니다. 잠시 뒤 다시 시도해 주세요")
            return FileResponse(str(got), media_type="audio/mpeg", background=BackgroundTask(got.unlink, missing_ok=True),
                                filename=f"{st.get('title', '소리악보')}_{st.get('arrangement')}_{st.get('level')}.mp3")
        if name not in FILE_NAMES:
            raise HTTPException(404, f"name 은 {tuple(FILE_NAMES)} 중 하나")
        if st.get("status") != "done" or name not in (st.get("files") or {}):
            raise HTTPException(409, "아직 결과가 없습니다")
        if st.get("plan") == "preview" and name != "musicxml":
            raise HTTPException(403, "맛보기는 악보 앞부분 보기만 됩니다. 회원가입하면 전체 악보와 파일을 받을 수 있어요")
        path = _fresh(JOBS_ROOT / job_id / "out" / FILE_NAMES[name])
        if path is None:
            raise HTTPException(410, "결과 파일이 없습니다 (삭제된 곡이거나 맛보기 보관 기간 30일이 지났습니다)")
        if st.get("plan") == "preview":                # 앞 PREVIEW_MEASURES 마디만
            from fastapi.responses import Response
            text = path.read_text(encoding="utf-8")
            path.unlink(missing_ok=True)
            return Response(preview_xml(text, PREVIEW_MEASURES), media_type=FILE_TYPES["musicxml"])
        suffix = {"tab_pdf": "_tab.pdf"}.get(name, Path(FILE_NAMES[name]).suffix)
        download_name = f"{st.get('title', '소리악보')}_{st.get('arrangement')}_{st.get('level')}{suffix}"
        return FileResponse(str(path), media_type=FILE_TYPES[name], filename=download_name,
                            background=BackgroundTask(path.unlink, missing_ok=True))

    return web


# ---------- 정리: 맛보기 30일, 원본 파일 -------------------------------------------------------------------------
@app.function(image=image, volumes={"/data": jobs_volume}, schedule=modal.Cron("0 18 * * *"), timeout=900)  # 매일 03:00 KST
def cleanup():
    """회원 악보는 지우지 않는다(사용자가 휴지통으로 지울 때까지 보관).
    - 맛보기(비회원) 작업: 30일 뒤 폴더째 삭제
    - 끝났거나 실패한 작업의 원본(input.*, page_*): 하루 뒤 삭제 (결과 악보·analysis.json 은 남김)
    - 상태가 Volume 에 아직 없는 작업은 status.json 으로 남긴다 (Dict 7일 만료 대비)"""
    import shutil
    import time

    jobs_volume.reload()
    now = time.time()
    cutoff = now - RETENTION_DAYS * 86400
    removed = originals = saved = 0
    for job_dir in JOBS_ROOT.glob("*"):
        if not job_dir.is_dir():
            continue
        st = _job_status(job_dir.name)
        if st is None:      # 상태를 잃은 폴더(열쇠가 없어 아무도 열 수 없음) — 오래됐으면 정리
            if job_dir.stat().st_mtime < cutoff:
                shutil.rmtree(job_dir, ignore_errors=True)
                removed += 1
            continue
        created = st.get("created_at") or job_dir.stat().st_mtime
        if st.get("plan") == "preview" and created < cutoff:
            shutil.rmtree(job_dir, ignore_errors=True)
            status_dict.pop(job_dir.name, None)
            removed += 1
            continue
        if not _status_file(job_dir.name).exists():
            _persist_status(job_dir.name, st)
            saved += 1
        if st.get("status") in ("done", "error") and (st.get("updated_at") or created) < now - ORIGINAL_GRACE:
            for f in [*job_dir.glob("input.*"), *job_dir.glob("page_*")]:
                f.unlink(missing_ok=True)
                originals += 1
    jobs_volume.commit()
    # 안 쓰고 만료된 업로드 티켓, 지난 날짜의 사용량 카운터도 정리
    today = _kst_day()
    stale = [k for k, v in status_dict.items()
             if (k.startswith("ticket:") and isinstance(v, dict) and time.time() - v.get("created_at", 0) > TICKET_SECONDS)
             or (k.startswith("quota:") and not k.endswith(today))]
    for k in stale:
        status_dict.pop(k, None)
    print(f"[cleanup] removed {removed} jobs (preview > {RETENTION_DAYS}d / orphan), {originals} original files, "
          f"saved {saved} statuses, {len(stale)} stale tickets/quotas")
    return {"removed": removed, "originals": originals, "saved": saved}


# ---------- 개발용: 로컬 파일 하나 돌려보기 ----------------------------------------------------------------------
@app.function(image=image, gpu=GPU, cpu=4.0, memory=12288, timeout=3600,
              volumes={"/models": models_volume.read_only()})   # modal run 시험용: 영상 악보(TAB) 긴 영상
def transcribe(audio: bytes, filename: str, arrangement: str = "score", instrument: str = "guitar",
               level: str = "easy", title: str | None = None, parts: list | None = None, video_score: bool = False,
               sources: list | None = None, force_tab: bool = False, engine: str = "") -> dict:
    """파일 바이트를 받아 끝까지 처리하고 결과 파일을 바이트로 돌려준다 (modal run 용).
    force_tab: 영상 악보를 TAB(줄·프렛)으로 읽는다 — 학습 정답 만들기용 (video_sheet.read)."""
    import os
    import sys
    import tempfile

    if force_tab:
        os.environ["SORI_FORCE_TAB"] = "1"

    sys.path.insert(0, REMOTE_ENGINE)
    import pipeline

    work = Path(tempfile.mkdtemp(prefix="sori_"))
    src = work / filename
    src.write_bytes(audio)
    heard = {}
    if engine == "muscriptor":
        heard = _muscriptor_input(src, work / "muscriptor")
    res = pipeline.run(src, work, arrangement, instrument, level, title or Path(filename).stem, device=_device(),
                       progress=lambda s, p, m: print(f"[{p:3d}%] {s}: {m}", flush=True), parts=parts,
                       multi_model=_multi_model, video_score=video_score, sources=sources, **heard)
    return {"summary": res["summary"], "timings": res["timings"],
            "files": {name: Path(p).read_bytes() for name, p in res["files"].items()}}


@app.local_entrypoint()
def transcribe_local(audio: str, arrangement: str = "score", instrument: str = "guitar", level: str = "easy",
                     out: str = "out", parts: str = "", video_score: bool = False, sources: str = "",
                     force_tab: bool = False, engine: str = ""):
    """로컬 음원 하나를 Modal에서 돌리고 결과를 ./out/<곡 이름>/ 에 저장."""
    import json
    import time

    src = Path(audio)
    t0 = time.time()
    res = transcribe.remote(src.read_bytes(), src.name, arrangement, instrument, level, src.stem,
                            json.loads(parts) if parts else None, video_score,
                            sources.split(",") if sources else None, force_tab, engine)
    dst = Path(out) / src.stem
    dst.mkdir(parents=True, exist_ok=True)
    ext = {"musicxml": ".musicxml", "midi": ".mid", "pdf": ".pdf", "tab_pdf": "_tab.pdf", "gp5": ".gp5",
           "analysis": "_analysis.json", "parts": "_parts.json"}
    for name, data in res["files"].items():
        (dst / f"{arrangement}_{level}{ext[name]}").write_bytes(data)
    print(json.dumps({"summary": res["summary"], "timings": res["timings"]}, ensure_ascii=False, indent=1))
    print(f"저장: {dst}  (총 {time.time() - t0:.0f}초)")


# ---------- 기타 채보 모델 비교 (시험용) ----------------------------------------------------------------------------
@app.function(image=image, gpu=GPU, cpu=4.0, memory=12288, timeout=TIMEOUT)
def guitar_models(audio: bytes, filename: str) -> dict:
    """한 곡을 여러 기타 채보 방법으로 받아 적어 {이름: [[시작 초, 끝 초, 음], ...]} 로 돌려준다."""
    import subprocess
    import sys
    import tempfile

    sys.path.insert(0, REMOTE_ENGINE)
    import multi
    import pipeline
    import pretty_midi

    dev = _device()
    work = Path(tempfile.mkdtemp(prefix="gm_"))
    src = work / filename
    src.write_bytes(audio)
    wav = pipeline.extract_audio(src, work / "audio.wav")
    stems = pipeline.separate(wav, work / "stems", dev)
    gtr = stems / "guitar.wav"
    out = {}

    def bp(path):
        return [n[:3] for n in multi.basic_pitch_notes(str(path))]

    def gaps(path, name):
        mid = pipeline.transcribe_guitar_gaps(path, work / f"{name}.mid", dev)
        if mid and Path(mid).exists():
            pm = pretty_midi.PrettyMIDI(str(mid))
            out[name] = sorted([float(n.start), float(n.end), int(n.pitch)] for i in pm.instruments for n in i.notes)

    try:
        from guitab.inference import transcribe_file
        from guitab.paths import DEFAULT_CHECKPOINT
        r = transcribe_file(str(DEFAULT_CHECKPOINT), str(gtr), dev, {}, None)
        r = r[0] if isinstance(r, tuple) else r
        out["guitab_stem"] = sorted([float(n["onset"]), float(n["offset"]), int(n["pitch"])] for n in r)
    except Exception as e:  # noqa: BLE001
        print("guitab failed", e)
    gaps(gtr, "gaps_stem")
    gaps(wav, "gaps_mix")
    out["bp_stem"] = bp(gtr)
    try:
        flac = work / "m.flac"
        for name, path in (("ymt3_mix", wav), ("ymt3_stem", gtr)):
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(path), "-ac", "1", "-ar", "16000", str(flac)],
                           check=True)
            out[name] = transcribe_multi.remote(flac.read_bytes())
    except Exception as e:  # noqa: BLE001
        print("ymt3 failed", e)
    return out


@app.local_entrypoint()
def guitar_models_local(audio: str, out: str = "models.json"):
    import json
    src = Path(audio)
    res = guitar_models.remote(src.read_bytes(), src.name)
    Path(out).write_text(json.dumps(res), encoding="utf-8")
    print({k: len(v) for k, v in res.items()})


# ---------- 학습 자료: GuitarSet 기타 + 노래 섞기 → Demucs 기타 스템 (실제 입력과 같은 소리) -----------------------------
train_volume = modal.Volume.from_name("sori-train", create_if_missing=True)


@app.function(image=image, gpu=GPU, cpu=8.0, memory=32768, timeout=6 * 3600, volumes={"/train": train_volume})
def stem_set(vocals: dict, test_vocals: list, seed: int = 0, demucs_only_share: float = 0.2) -> dict:
    """GuitarSet 모든 곡에 노래(다른 곡에서 Demucs 로 뽑은 목소리)를 섞고 다시 Demucs 로 기타만 뽑아
    /train/data/custom/ 에 Guitab 사용자 자료 형식(22.05 kHz flac + [시작, 끝, 줄(1=높은 E), 프렛])으로 저장.
    test_vocals 에 든 목소리는 평가(선수 05)에만, 나머지는 학습·검증에만 쓴다."""
    import csv
    import json
    import random
    import sys

    import numpy as np
    import soundfile as sf
    import librosa

    sys.path.insert(0, REMOTE_ENGINE)
    import pipeline
    from guitab.guitarset import string_notes
    from guitab.guitar import STRINGS

    dev = _device()
    rng = random.Random(seed)
    work = Path("/tmp/stemset")
    work.mkdir(exist_ok=True)
    sr = 44100
    # 1) 노래 목소리 뽑기
    voice = {}
    for name, data in vocals.items():
        src = work / name
        src.write_bytes(data)
        wav = pipeline.extract_audio(src, work / f"{Path(name).stem}_in.wav")
        st = pipeline.separate(wav, work / f"{Path(name).stem}_stems", dev)
        v, _ = librosa.load(str(st / "vocals.wav"), sr=sr, mono=True)
        # 노래하는 부분만 이어 붙임 (0.5초 칸 에너지)
        hop = sr // 2
        frames = [v[i:i + hop] for i in range(0, len(v) - hop, hop)]
        e = np.array([np.sqrt((f ** 2).mean()) for f in frames])
        keep = [f for f, x in zip(frames, e) if x > 0.25 * np.percentile(e, 90)]
        voice[name] = np.concatenate(keep) if keep else v
        print(name, "voice seconds", round(len(voice[name]) / sr), flush=True)
    train_v = [n for n in voice if n not in test_vocals] or list(voice)
    test_v = [n for n in voice if n in test_vocals] or list(voice)

    rows = list(csv.DictReader(open("/train/data/guitarset.csv")))
    mixdir = work / "mix"
    mixdir.mkdir(exist_ok=True)
    meta = {}
    for r in rows:
        sid = r["sample_id"]
        g, _ = librosa.load(f"/train/data/guitarset/audio_mic/{sid}_mic.wav", sr=sr, mono=True)
        test = r["split"] == "test"
        pool = test_v if test else train_v
        v = voice[rng.choice(pool)]
        off = rng.randrange(0, max(1, len(v) - len(g)))
        seg = v[off:off + len(g)]
        seg = np.pad(seg, (0, len(g) - len(seg)))
        only = (not test) and rng.random() < demucs_only_share
        ratio = 0.0 if only else rng.uniform(0.6, 2.0)            # 노래 RMS / 기타 RMS
        gr = np.sqrt((g ** 2).mean()) + 1e-9
        vr = np.sqrt((seg ** 2).mean()) + 1e-9
        mix = g + seg * (ratio * gr / vr)
        mix = mix / max(1e-9, np.abs(mix).max()) * 0.9
        sf.write(mixdir / f"{sid}.wav", mix, sr)
        meta[sid] = {"split": r["split"], "ratio": round(ratio, 2)}
    # 2) 한꺼번에 Demucs
    files = sorted(mixdir.glob("*.wav"))
    out = work / "sep"
    for i in range(0, len(files), 40):
        pipeline._sh([sys.executable, "-m", "demucs", "-n", "htdemucs_6s", "-d", dev, "-o", str(out),
                      *[str(f) for f in files[i:i + 40]]])
        print("demucs", min(i + 40, len(files)), "/", len(files), flush=True)
    # 3) Guitab 사용자 자료 형식으로 저장
    cd = Path("/train/data/custom")
    (cd / "audio").mkdir(parents=True, exist_ok=True)
    (cd / "labels").mkdir(parents=True, exist_ok=True)
    (cd / "test_audio").mkdir(parents=True, exist_ok=True)
    sel, summ = [], []
    for sid, m in meta.items():
        stem = out / "htdemucs_6s" / sid / "guitar.wav"
        y, _ = librosa.load(str(stem), sr=22050, mono=True)
        song = f"gsv_{sid}"
        notes = [[on, off, STRINGS[col], fret] for on, off, col, fret in string_notes(f"/train/data/guitarset/annotation/{sid}.jams")
                 if 0 <= fret <= 24]
        (cd / "labels" / f"{song}.json").write_text(json.dumps({"notes": notes}))
        if m["split"] == "test":
            sf.write(cd / "test_audio" / f"{song}.flac", y, 22050)
            continue
        sf.write(cd / "audio" / f"{song}.flac", y, 22050)
        sel.append({"songId": song, "split": "ss_validation" if m["split"] == "validation" else "ss_train"})
        summ.append({"songId": song, "status": "ok"})
    with open(cd / "selection.csv", "w", newline="") as h:
        w = csv.DictWriter(h, fieldnames=["songId", "split"]); w.writeheader(); w.writerows(sel)
    with open(cd / "labels_summary.csv", "w", newline="") as h:
        w = csv.DictWriter(h, fieldnames=["songId", "status"]); w.writeheader(); w.writerows(summ)
    (cd / "stemset_meta.json").write_text(json.dumps(meta))
    train_volume.commit()
    return {"tracks": len(meta), "train": sum(1 for s in sel if s["split"] == "ss_train")}


@app.local_entrypoint()
def stem_set_local(vocals: str, test: str = ""):
    """--vocals a.wav,b.mp3,...  --test b.mp3 (평가에만 쓸 목소리)"""
    files = {Path(p).name: Path(p).read_bytes() for p in vocals.split(",")}
    print(stem_set.remote(files, [Path(p).name for p in test.split(",") if p]))


@app.function(image=image, gpu=GPU, cpu=4.0, memory=16384, timeout=3600, volumes={"/train": train_volume})
def real_prep(name: str, audio: bytes, filename: str) -> list:
    """실제 곡 채점용 소리: 원음과 Demucs 기타 스템을 /train/data/real/<이름>_{mix,stem}.flac (22.05 kHz 모노)."""
    import sys
    import tempfile

    import librosa
    import soundfile as sf

    sys.path.insert(0, REMOTE_ENGINE)
    import pipeline
    work = Path(tempfile.mkdtemp())
    src = work / filename
    src.write_bytes(audio)
    wav = pipeline.extract_audio(src, work / "a.wav")
    stems = pipeline.separate(wav, work / "stems", _device())
    out = Path("/train/data/real")
    out.mkdir(parents=True, exist_ok=True)
    for kind, p in (("mix", wav), ("stem", stems / "guitar.wav")):
        y, _ = librosa.load(str(p), sr=22050, mono=True)
        sf.write(out / f"{name}_{kind}.flac", y, 22050)
    train_volume.commit()
    return sorted(x.name for x in out.iterdir())


@app.local_entrypoint()
def real_prep_local(name: str, audio: str):
    print(real_prep.remote(name, Path(audio).read_bytes(), Path(audio).name))
