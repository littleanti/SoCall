# SoCall

**AI 영상통화 말벗 서비스 for 사회복지**

돌아가신 가족이나 지인을 그리워하는 노인분들을 위한 AI 말벗 도우미입니다.
업로드한 사진, 목소리, 대화 내역을 바탕으로 고인의 모습과 말투를 재현하여 영상통화처럼 대화할 수 있습니다.

---

## 프로젝트 구조

```
SoCall/
├── backend/            # Python 백엔드 소스
│   ├── server.py           # FastAPI 서버 진입점
│   ├── config.py           # 경로 및 모델 설정값
│   ├── pipeline.py         # AI 파이프라인 (LLM + TTS + SadTalker)
│   ├── session_manager.py  # 세션 및 백그라운드 작업 관리
│   ├── requirements.txt    # Python 의존성
│   ├── templates/          # Jinja2 HTML 템플릿
│   │   ├── upload.html     # 업로드/설정 페이지
│   │   └── call.html       # 영상통화 페이지
│   └── static/             # 정적 파일 (CSS, JS)
│       ├── style.css       # 모바일 다크 테마 스타일
│       └── call.js         # 통화 화면 상태 머신 + WebSocket
├── assets/             # 샘플 데이터
│   ├── sample_photo.png
│   ├── sample_voice.wav
│   └── sample_chat.txt
├── output/             # 생성된 파일 (gitignored)
│   ├── sessions/       # 세션별 미디어 (idle/response 영상, 음성)
│   └── results/        # SadTalker 임시 출력
├── SadTalker/          # 토킹헤드 엔진 (별도 clone)
└── .venv/              # Python 가상환경
```

## 핵심 파일 설명

| 파일 | 역할 |
|------|------|
| `backend/server.py` | FastAPI 웹 서버. 업로드 페이지, 통화 페이지, REST API, WebSocket 실시간 알림 제공 |
| `backend/config.py` | 모든 경로(`SESSION_DIR`, `SADTALKER_DIR` 등)와 모델/서버 설정 집중 관리 |
| `backend/pipeline.py` | UI에 의존하지 않는 순수 AI 파이프라인. LLM 응답 생성, TTS 음성 합성, SadTalker 영상 생성, idle 영상 생성 담당. 모든 모델을 싱글턴으로 캐싱 |
| `backend/session_manager.py` | 세션 생명주기 관리. ThreadPoolExecutor(max_workers=1)로 GPU 작업 직렬화, 만료 세션 자동 정리 |

## 기술 스택

| 구성 요소 | 기술 |
|-----------|------|
| 서버 | FastAPI + Uvicorn |
| 프론트엔드 | HTML5 + Vanilla JS (Jinja2 템플릿) |
| 실시간 통신 | WebSocket (폴링 fallback) |
| LLM | Ollama (`qwen3:4b`) via LangChain |
| TTS | Coqui TTS (`xtts_v2` multilingual, 음성 클로닝) |
| 토킹헤드 | SadTalker (사진 + 음성 → 입 움직이는 영상) |
| GPU | CUDA 12.8+ (PyTorch 2.11+) |

---

## 상세 작동 순서도

```
┌─────────────────────────────────────────────────────────────┐
│                  backend/server.py (FastAPI)                 │
│                                                             │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  1. 업로드 페이지 (GET /)                            │   │
│  │     backend/templates/upload.html                    │   │
│  │                                                      │   │
│  │  - 인물 사진 업로드 (jpg/png)                        │   │
│  │  - 목소리 샘플 업로드 (wav/mp3)                      │   │
│  │  - 대화 내역 입력 (텍스트)                           │   │
│  │  - [통화 시작] 클릭                                  │   │
│  └──────────┬───────────────────────────────────────────┘   │
│             │ POST /api/session                              │
│             ▼                                               │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  2. 세션 생성 (backend/session_manager.py)           │   │
│  │                                                      │   │
│  │  - 세션 디렉토리 생성, 파일 저장                     │   │
│  │  - build_persona() → 페르소나 시스템 프롬프트 생성   │   │
│  │  - generate_idle_videos() → idle 영상 3개 생성       │   │
│  │    (저진폭 화이트노이즈 WAV + SadTalker)             │   │
│  └──────────┬───────────────────────────────────────────┘   │
│             │ Redirect → /call/{session_id}                  │
│             ▼                                               │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  3. 통화 페이지 (GET /call/{session_id})             │   │
│  │     backend/templates/call.html + backend/static/call.js │
│  │                                                      │   │
│  │  ┌─ 초기화 ──────────────────────────┐               │   │
│  │  │ - idle 영상 프리로드 (Blob URL)   │               │   │
│  │  │ - WebSocket 연결                  │               │   │
│  │  │ - idle 영상 순환 재생 시작        │               │   │
│  │  └───────────────────────────────────┘               │   │
│  │                                                      │   │
│  │  상태 머신: IDLE ⇄ WAITING → PLAYING → IDLE          │   │
│  └──────────────────────────────────────────────────────┘   │
│                                                             │
│  ═══════════════════════════════════════════                 │
│         사용자가 메시지 입력 시                               │
│  ═══════════════════════════════════════════                 │
│                                                             │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  POST /api/message → 백그라운드 파이프라인 시작      │   │
│  │                                                      │   │
│  │  Step 1: LLM 텍스트 생성 (pipeline.py)               │   │
│  │  - 페르소나 시스템 프롬프트 + 최근 10턴 대화         │   │
│  │  - ChatOllama (qwen3:4b) → 응답 텍스트               │   │
│  │           │                                          │   │
│  │           ▼                                          │   │
│  │  Step 2: TTS 음성 합성 (pipeline.py)                 │   │
│  │  - XTTS v2 음성 클로닝                               │   │
│  │  - 응답 텍스트 + ref_audio.wav → response.wav        │   │
│  │           │                                          │   │
│  │           ▼                                          │   │
│  │  Step 3: SadTalker 영상 생성 (pipeline.py)           │   │
│  │  - source.jpg + response.wav → response.mp4          │   │
│  │  - 소스 이미지 3DMM 캐싱 (동일 이미지 재처리 생략)   │   │
│  └──────────┬───────────────────────────────────────────┘   │
│             │                                               │
│             ▼                                               │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  4. 결과 전달                                        │   │
│  │                                                      │   │
│  │  WebSocket 알림 (우선) 또는 폴링 fallback            │   │
│  │  → 응답 영상 재생 (video + audio 분리)               │   │
│  │  → 재생 완료 시 idle 영상으로 자동 복귀              │   │
│  └──────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

### 모델 싱글턴 로딩 및 캐싱

`pipeline.py`는 모든 AI 모델과 전처리 결과를 전역 싱글턴으로 캐싱하여 응답 속도를 최적화합니다:

- `get_tts_model()` — XTTS v2를 CUDA/CPU 디바이스에 한 번만 로드
- `get_llm()` — ChatOllama 인스턴스를 한 번만 생성
- `get_sadtalker_models()` — SadTalker 3개 모델(CropAndExtract, Audio2Coeff, AnimateFromCoeff)을 한 번만 로드 (직접 import, subprocess 미사용)
- `_source_image_cache` — 소스 이미지의 3DMM 전처리 결과를 영구 캐시 디렉토리에 저장하여 동일 이미지에 대해 얼굴 검출 생략

### 호환성 패치

`pipeline.py`는 PyTorch 2.11+ 환경에서의 호환성을 위해 두 가지 패치를 적용합니다:

- `torch.load` — TTS 0.22.0이 `weights_only=True`를 지원하지 않아 `weights_only=False`로 강제
- `torchaudio.load` — torchaudio 2.11+의 TorchCodec 의존성 대신 `soundfile` 기반으로 대체

---

## API 엔드포인트

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `GET` | `/` | 업로드/설정 페이지 |
| `GET` | `/call/{session_id}` | 영상통화 페이지 |
| `POST` | `/api/session` | 세션 생성 (사진, 음성, 대화내역 업로드) |
| `GET` | `/api/idle/{session_id}` | idle 영상 URL 목록 |
| `POST` | `/api/message` | 사용자 메시지 전송 → 파이프라인 시작 |
| `GET` | `/api/status/{session_id}/{job_id}` | 작업 상태 폴링 |
| `GET` | `/api/history/{session_id}` | 대화 기록 조회 |
| `GET` | `/media/{session_id}/{filename}` | 미디어 파일 서빙 (mp4, wav) |
| `WS` | `/ws/{session_id}` | WebSocket 실시간 작업 완료 알림 |

---

## 설치 및 실행

### 사전 요구사항

- Python 3.10+
- CUDA 지원 GPU (필수, NVIDIA)
- Ollama 실행 중 (`ollama serve` & `ollama pull qwen3:4b`)
- ffmpeg 설치

### 1. 프로젝트 클론

```bash
git clone <repo-url> SoCall
cd SoCall
```

### 2. SadTalker 설치

```bash
git clone https://github.com/OpenTalker/SadTalker.git
# SadTalker/checkpoints/ 에 모델 가중치 다운로드 필요
```

### 3. 의존성 설치

```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

# PyTorch CUDA 버전 설치 (반드시 먼저 실행)
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128

# 나머지 의존성 설치
pip install -r requirements.txt
pip install TTS  # Coqui TTS 별도 설치
```

> **주의:**
> - `numpy<2.0.0`, `transformers==4.36.2` 버전 고정 필수 (TTS 호환성)
> - Windows에서 `dlib` 소스 빌드 에러 발생 시 `dlib-bin` 사용 (requirements.txt에 이미 반영됨)
> - PyTorch는 `--index-url`로 CUDA 버전을 지정해야 하므로 requirements.txt와 별도로 설치

### 4. 실행

```bash
python backend/server.py
```

서버가 `http://localhost:8000` 에서 시작됩니다.

---

## 설정값 (backend/config.py)

| 설정 | 기본값 | 설명 |
|------|--------|------|
| `FASTAPI_HOST` | `0.0.0.0` | 서버 바인드 주소 |
| `FASTAPI_PORT` | `8000` | 서버 포트 |
| `LLM_MODEL` | `qwen3:4b` | Ollama LLM 모델명 |
| `LLM_TEMPERATURE` | `0.7` | 응답 창의성 (0~1) |
| `TTS_MODEL` | `xtts_v2` | Coqui TTS 모델 |
| `TTS_LANGUAGE` | `ko` | TTS 언어 (한국어) |
| `SADTALKER_DIR` | `./SadTalker` | SadTalker 경로 |
| `IDLE_VIDEO_COUNT` | `3` | 생성할 idle 영상 수 |
| `IDLE_DURATION_SEC` | `3.0` | idle 영상 길이 (초) |
| `NOISE_AMPLITUDE` | `0.002` | idle용 화이트노이즈 진폭 |

## 라이선스

[LICENSE](LICENSE) 파일 참조
