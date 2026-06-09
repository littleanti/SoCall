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
OLLAMA_MODEL = "gemma4"                # 폴백 제공자 (기존 LLM_MODEL)
LLM_MODEL = OLLAMA_MODEL                  # 하위호환 별칭 (기존 임포트 보존)
LLM_TEMPERATURE = 0.7
GEMINI_API_KEY_HELP_URL = "https://aistudio.google.com/app/apikey"
GEMINI_THINKING_BUDGET = 0                # gemini-* 지연 단축 (라이브러리 지원 확인 후)


def _resolve_ollama_base_url():
    """Ollama 접속용 base_url 을 환경변수에서 안전하게 정규화한다.

    WHY: 서버 리슨용으로 OLLAMA_HOST=0.0.0.0 이 설정돼 있으면, langchain_ollama /
    ollama 파이썬 클라이언트가 이를 '접속 대상' 주소로 사용한다. 0.0.0.0(또는 ::)은
    바인드(리슨) 주소로는 유효하지만 접속 대상으로는 유효하지 않아 Windows 에서
    ConnectError [WinError 10049] "requested address is not valid in its context" 가
    발생한다. 따라서 와일드카드 호스트를 루프백(127.0.0.1)으로 치환하고, 스킴/포트가
    없으면 보충해 항상 완전한 접속 URL 을 돌려준다.
    """
    raw = os.environ.get("OLLAMA_HOST", "").strip()
    if not raw:
        return "http://127.0.0.1:11434"

    # 스킴이 없으면 http:// 를 붙여 urlsplit 이 host/port 를 제대로 파싱하도록 한다.
    if "://" not in raw:
        raw = "http://" + raw

    from urllib.parse import urlsplit, urlunsplit

    parts = urlsplit(raw)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or 11434

    # 와일드카드 바인드 주소 → 루프백으로 치환 (접속 대상으로 유효하지 않음).
    if host in ("0.0.0.0", "::", "[::]"):
        host = "127.0.0.1"

    netloc = f"{host}:{port}"
    return urlunsplit((parts.scheme or "http", netloc, "", "", ""))


# Ollama 접속 base_url (OLLAMA_HOST 환경변수와 무관하게 항상 유효한 접속 대상).
OLLAMA_BASE_URL = _resolve_ollama_base_url()

# 페르소나 분석 입력 상한(단일 출처). 프론트 MAX_CHAT_CHARS 와 동일하게 유지한다(TRD §12).
PERSONA_ANALYSIS_MAX_CHARS = 6000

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
