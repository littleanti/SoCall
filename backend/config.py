import os
import re

# === 경로 설정 ===
BASE_DIR = os.path.dirname(os.path.abspath(__file__))   # .../SoCall/backend
REPO_ROOT = os.path.dirname(BASE_DIR)                    # .../SoCall

# vendored/생성 자원은 repo 루트 유지 (물리 이동 없음)
OUTPUT_DIR = os.path.join(REPO_ROOT, "output")
SESSION_DIR = os.path.join(OUTPUT_DIR, "sessions")

# SadTalker 경로 (git clone https://github.com/OpenTalker/SadTalker)
SADTALKER_DIR = os.path.join(REPO_ROOT, "SadTalker")
SADTALKER_CHECKPOINT_DIR = os.path.join(SADTALKER_DIR, "checkpoints")
SADTALKER_RESULT_DIR = os.path.join(OUTPUT_DIR, "results")

# SadTalker 전처리 모드: crop / extcrop / resize / full / extfull
# "full" = 원본 이미지 전체 프레임 유지 + 얼굴만 애니메이션 후 pasteback (머리·어깨 구도 보존,
#          얼굴 과확대 방지). "crop" 은 얼굴만 정사각으로 타이트하게 잘라 확대돼 보인다.
# "full" 은 init_path 에서 mapping_00109 체크포인트를 사용한다(checkpoints/ 에 존재해야 함).
SADTALKER_PREPROCESS = "full"

# === FastAPI 설정 ===
FASTAPI_HOST = "0.0.0.0"
FASTAPI_PORT = 8000

# === 세션·입력 한도 (TRD §3.4 / §9, LOG D23) ===
SESSION_TTL_S = 3600                    # 마지막 활동 후 이 시간이 지나면 세션 삭제(작업 중이면 보류)
SESSION_CLEANUP_INTERVAL_S = 600        # 만료 검사 주기
MAX_PHOTO_BYTES = 15 * 1024 * 1024      # 사진 업로드 상한
MAX_SOURCE_SIDE = 1024                  # 저장 사진 긴 변 상한(짝수 해상도로 맞춤) — SadTalker 시간·libx264 호환 (LOG D25)
REF_AUDIO_SR = 22050                    # 참조 음성 정규화 샘플레이트(XTTS 조건 입력)
REF_AUDIO_MAX_S = 30.0                  # 무음 제거 뒤 참조 음성 최대 길이
REF_AUDIO_MIN_VOICED_S = 3.0            # 이보다 짧으면 400 — 목소리 복제가 안 된다
REF_AUDIO_TOP_DB = 35.0                 # 최대 대비 이만큼 작은 프레임은 무음으로 본다
MAX_AUDIO_BYTES = 30 * 1024 * 1024      # 목소리 샘플 업로드 상한
MAX_MESSAGE_CHARS = 500                 # 통화 메시지 1건 상한 (프론트 입력창 maxLength 와 동일)

# === 게스트 계정 · 연락처 (TRD §13, LOG D26) ===
GUEST_DIR = os.path.join(OUTPUT_DIR, "guests")   # <gid>/guest.json, contacts/<cid>/…
GUEST_TTL_S = 30 * 24 * 3600            # 마지막 사용 후 30일이 지나면 게스트 전체 삭제(통화 중이면 보류)
GUEST_COOKIE = "socall_guest"           # httpOnly·SameSite=Lax 쿠키 이름 — 값은 32자리 hex 게스트 id
MAX_CONTACTS_PER_GUEST = 20             # 게스트당 연락처 상한 → 409
MAX_NAME_CHARS = 30                     # 상대방·나의 이름 길이 상한 → 400

# === LLM 설정 (Gemini 단일 + 서버 키 풀 로테이션, TRD §4 / LOG D22) ===
# 비밀값은 backend/.env 에 둔다(.gitignore 대상). 형식은 backend/.env.example 참고.
try:
    from dotenv import load_dotenv
    load_dotenv(os.path.join(BASE_DIR, ".env"))
except ImportError:  # python-dotenv 미설치 — 환경변수만 사용
    pass


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, "").strip() or default)
    except ValueError:
        return default


def _parse_keys(raw: str) -> list[str]:
    """쉼표·줄바꿈·공백으로 구분된 키 목록 → 중복 제거한 리스트(순서 유지)."""
    seen, keys = set(), []
    for k in re.split(r"[,;\s]+", raw):
        k = k.strip().strip('"').strip("'")
        if k and k not in seen:
            seen.add(k)
            keys.append(k)
    return keys


GEMINI_API_KEYS = _parse_keys(os.environ.get("GEMINI_API_KEYS", ""))
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.1-flash-lite"
GEMINI_TIMEOUT_S = _env_float("GEMINI_TIMEOUT_S", 30.0)          # 한 키로 한 번 시도할 때의 읽기 타임아웃
GEMINI_KEY_COOLDOWN_S = _env_float("GEMINI_KEY_COOLDOWN_S", 60.0)  # 429 받은 키를 쉬게 하는 최소 시간
GEMINI_THINKING_BUDGET = 0      # 추론 끔 — 통화 응답 지연 단축
LLM_TEMPERATURE = 0.7

# 페르소나 분석 입력 상한(단일 출처). 프론트 MAX_CHAT_CHARS 와 동일하게 유지한다(TRD §12).
PERSONA_ANALYSIS_MAX_CHARS = 6000

# 프론트 빌드 산출물 (REPO_ROOT 기준 — frontend는 backend의 형제)
# 주의: 디렉터리는 Phase 2에서 생성됨. 여기서는 상수만 정의.
DIST_DIR = os.path.join(REPO_ROOT, "frontend", "dist")

# === TTS 설정 ===
TTS_MODEL = "tts_models/multilingual/multi-dataset/xtts_v2"
TTS_LANGUAGE = "ko"
TTS_SPEED = float(os.getenv("TTS_SPEED", "1.0"))   # XTTS 말 속도(1.0 = 원래 속도). 어르신용 0.95 등은 청취 확인 후 (LOG D25)
SADTALKER_BATCH_SIZE = int(os.getenv("SADTALKER_BATCH_SIZE", "2"))   # facerender 배치 (LOG D25)
SADTALKER_ENHANCER = os.getenv("SADTALKER_ENHANCER") or None   # None | "gfpgan" — 화질↑·시간↑ (LOG D25)
WARMUP_ON_START = os.getenv("SOCALL_WARMUP", "1") != "0"   # 서버 시작 시 TTS·SadTalker 미리 로딩 (LOG D25)

# === 고속 렌더 경로 (TRD §3.2, LOG D30) — 화질보다 속도 ===
FAST_RENDER = os.getenv("SOCALL_FAST_RENDER", "1") != "0"     # 0 이면 기존 SadTalker 경로(seamlessClone·3회 인코딩)
RENDER_BATCH_SIZE = int(os.getenv("RENDER_BATCH_SIZE", "8"))  # 한 번에 만드는 프레임 수
RENDER_FP16 = os.getenv("RENDER_FP16", "1") != "0"            # 생성기 fp16 autocast
# 응답·idle 영상(둘 다 animate_avatar 를 거친다): N프레임마다 하나만 만들고 사이는 섞어 채운다(1 = 전부 생성). 실측(9.55초 음성, step 1 대비 입 주변 PSNR):
# 1 → RTF 1.64 / 2 → 0.84, 41.4dB / 3 → 0.57, 39.5dB / 4 → 0.43, 38.2dB. 음성(RTF 0.66)과 합쳐 재생 속도에 가까워야
# 조각 사이 틈이 짧아지므로 3 을 쓴다(화질보다 속도). 입 모양이 뭉개져 보이면 2 로 낮춘다.
RENDER_FRAME_STEP = max(1, int(os.getenv("RENDER_FRAME_STEP", "3")))
RENDER_ENCODER = os.getenv("RENDER_ENCODER", "libx264")       # libx264 | h264_nvenc
RENDER_CRF = int(os.getenv("RENDER_CRF", "23"))               # 클수록 작고 거칠다(예전 재인코딩은 20)

# === Idle 영상 설정 ===
# 음성 없이 만든 한 개짜리 주기 루프(<video loop>) — 처음과 끝이 같은 자세라 되감아도 이어진다 (LOG D31)
IDLE_VIDEO_COUNT = 1
IDLE_DURATION_SEC = 8.0
# 머리 흔들림 진폭(3DMM 각도, 라디안). 0 이면 깜빡임만. 루프 경계가 어긋나 보이면 줄인다
IDLE_SWAY_YAW = _env_float("IDLE_SWAY_YAW", 0.04)
IDLE_SWAY_PITCH = _env_float("IDLE_SWAY_PITCH", 0.02)
IDLE_SWAY_ROLL = _env_float("IDLE_SWAY_ROLL", 0.01)
IDLE_VERSION = 2       # idle 만드는 방식의 판. 연락처의 idle_version 이 이보다 낮으면 다음 통화 때 다시 만든다
NOISE_AMPLITUDE = 0.002   # 고속 경로가 없거나 실패할 때의 예전 방식(잡음 wav + 팰린드롬)

# === 디렉토리 자동 생성 ===
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(SESSION_DIR, exist_ok=True)
os.makedirs(GUEST_DIR, exist_ok=True)
os.makedirs(SADTALKER_RESULT_DIR, exist_ok=True)
