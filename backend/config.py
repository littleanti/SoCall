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

# 템플릿 / 정적 파일 (소스 옆 자원 — backend/ 기준)
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")

# === FastAPI 설정 ===
FASTAPI_HOST = "0.0.0.0"
FASTAPI_PORT = 8000

# === LLM 설정 ===
LLM_MODEL = "qwen3:4b"
LLM_TEMPERATURE = 0.7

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
os.makedirs(TEMPLATES_DIR, exist_ok=True)
os.makedirs(STATIC_DIR, exist_ok=True)
