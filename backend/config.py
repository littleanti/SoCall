import os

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

# === LLM 설정 (하이브리드: Gemini 기본 + Ollama 폴백) ===
GEMINI_MODEL = "gemini-3.1-flash-lite"   # 기본 제공자 (확정, persora와 동일)
OLLAMA_MODEL = "qwen3:4b"                # 폴백 제공자 (기존 LLM_MODEL)
LLM_MODEL = OLLAMA_MODEL                  # 하위호환 별칭 (기존 임포트 보존)
LLM_TEMPERATURE = 0.7
GEMINI_API_KEY_HELP_URL = "https://aistudio.google.com/app/apikey"
GEMINI_THINKING_BUDGET = 0                # gemini-* 지연 단축 (라이브러리 지원 확인 후)

# 프론트 빌드 산출물 (REPO_ROOT 기준 — frontend는 backend의 형제)
# 주의: 디렉터리는 Phase 2에서 생성됨. 여기서는 상수만 정의.
DIST_DIR = os.path.join(REPO_ROOT, "frontend", "dist")

# === TTS 설정 ===
TTS_MODEL = "tts_models/multilingual/multi-dataset/xtts_v2"
TTS_LANGUAGE = "ko"

# === Idle 영상 설정 ===
IDLE_VIDEO_COUNT = 3
IDLE_DURATION_SEC = 3.0
NOISE_AMPLITUDE = 0.002

# === 디렉토리 자동 생성 ===
os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(SESSION_DIR, exist_ok=True)
os.makedirs(SADTALKER_RESULT_DIR, exist_ok=True)
