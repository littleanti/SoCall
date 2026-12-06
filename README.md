# SoCall

**AI 영상통화 말벗 서비스 for 사회복지**

돌아가신 가족이나 지인을 그리워하는 노인분들을 위한 AI 말벗 도우미입니다.
업로드한 사진, 목소리, 대화 내역을 바탕으로 고인의 모습과 말투를 재현하여 영상통화처럼 대화할 수 있습니다.

---

## 프로젝트 구조

```
SoCall/
├── backend/            # Python 백엔드 소스 (FastAPI)
│   ├── server.py           # FastAPI 서버 진입점 (REST/WS + React dist 서빙, 입력 검증)
│   ├── session_manager.py  # 연락처 준비·통화 세션·작업 상태, GPU 단일 큐, 완료 이벤트, 만료 정리
│   ├── guest_store.py      # 게스트 계정·연락처 디스크 저장 (output/guests/)
│   ├── pipeline.py         # 한 턴 오케스트레이터 run_turn (LLM → 문장 조각마다 TTS → 영상)
│   ├── llm.py              # Gemini REST 클라이언트 + 키 풀 로테이션
│   ├── persona.py          # 대화 내역 파싱·페르소나 분석·통화 프롬프트 (torch 무의존)
│   ├── tts.py              # XTTS v2 목소리 복제 (첫 사용 시 로드)
│   ├── avatar.py           # SadTalker 토킹헤드·idle 영상 (첫 사용 시 로드)
│   ├── render.py           # 고속 렌더 경로 (fp16·GPU 붙여넣기·ffmpeg 1회 인코딩, 실패 시 SadTalker 경로)
│   ├── media.py            # ffmpeg 재인코딩
│   ├── compat.py           # PyTorch 2.11+ 호환 패치
│   ├── config.py           # 경로·모델·한도 설정값 (+ backend/.env)
│   ├── tests/              # unittest (llm·persona·media·tts·guest_store·server·pipeline·render·avatar, GPU 불필요)
│   └── requirements.txt    # Python 의존성
├── frontend/           # React 18 + TS + Vite + Tailwind SPA
│   ├── index.html
│   ├── package.json
│   ├── vite.config.ts      # base:'/', dev proxy(/api·/media·/ws → :8000)
│   ├── public/defaults/    # 기본으로 바로 만들기용 기본 인물 사진 girl·boy·female·male.jpg(AI가 만든 가상 인물) + voices/{girl,boy,female,male}-{1,2}.mp3(합성 음성, 어린이만 음높이 변조)
│   ├── src/
│   │   ├── routes/         # Welcome(게스트 시작)·Home(연락처)·NewContact(선택 화면 + 기본·내 자료 두 경로, newContact/)·Contact(프로필)·Settings·CallPage
│   │   ├── hooks/          # useGuest(게스트 게이트), useCallContact, useJobRunner(WS+폴링), useVoiceInput(음성 루프), useVoiceRecorder(목소리 바로 녹음), usePhotoCamera(사진 바로 찍기), useWebAudio
│   │   ├── lib/            # api.ts, ws.ts, speech.ts(음성 인식), chatFile.ts, fontScale.ts(글자 크기), format.ts
│   │   ├── components/     # PageHeader, ContactAvatar, CallStatusScreen, VideoStage, CallCaptions, CallControls, HistorySheet, ChatLog, TextInputBar, Toast
│   │   └── types/          # speech.d.ts (Web Speech API ambient 타입)
│   └── dist/               # 빌드 산출물 — FastAPI가 서빙 (gitignored, 항상 빌드)
├── scripts/            # make_default_voices.py — 기본 목소리 8개 재생성(XTTS v2 내장 화자)
├── assets/             # 샘플 데이터
│   ├── sample_photo.png
│   ├── sample_voice.wav
│   └── sample_chat.txt
├── output/             # 생성된 파일 (gitignored)
│   ├── guests/         # 게스트별 연락처 (정리한 사진·목소리, 말투 분석, 대기 영상) — 30일 미사용 시 삭제
│   ├── sessions/       # 통화별 응답 영상·음성 (1시간 뒤 삭제)
│   └── results/        # SadTalker 임시 출력
├── SadTalker/          # 토킹헤드 엔진 (별도 clone)
└── .venv/              # Python 가상환경
```

## 핵심 파일 설명

| 파일 | 역할 |
|------|------|
| `backend/server.py` | FastAPI 웹 서버. REST API, WebSocket 완료 푸시, 미디어 서빙(sid·파일명 검증), 업로드 크기 제한, React `dist/` 정적 서빙 + SPA 딥링크 폴백. 블로킹 작업은 이벤트 루프 밖에서 실행 |
| `backend/session_manager.py` | 연락처 준비(말투 분석 ∥ 대기 영상, 한 번만)와 통화 세션 생명주기. GPU 단일 큐(`max_workers=1`)로 idle 생성·응답 턴 직렬화, 상태가 바뀌면 리스너(WS 푸시) 호출, 통화 끊기(`end_call` — 진행 중 작업 취소), 세션 1시간·게스트 30일 만료 |
| `backend/guest_store.py` | 게스트 계정·연락처 저장(`output/guests/<gid>/`, 원자적 쓰기 + 메모리 캐시). 대화 원문은 쓰지 않는다 |
| `backend/pipeline.py` | 한 턴 오케스트레이터 `run_turn(on_stage, on_segment)` — `llm` → 문장 조각(`split_segments`)마다 `tts` → `avatar`, 조각이 준비되는 대로 먼저 내보냄(다음 조각 TTS는 별 스레드에서 선행). 조각은 첫 말 시간과 조각 사이 틈을 함께 줄이도록 낱말 사이에서 나눔(첫 조각 ≤ 24자, 조각 12~40자, 문장 끝은 닫는 따옴표·괄호 뒤와 전각 부호도 인식). 통화를 끊으면(`should_stop`) 남은 조각을 만들지 않음. UI 무의존, 첫 조각 전 실패는 예외 |
| `backend/llm.py` | Gemini REST 호출 + 서버 키 풀 로테이션(429·타임아웃·5xx 시 다음 키) |
| `backend/persona.py` | 카카오톡 대화 파싱, 페르소나 분석(`analyze_persona`), 통화 프롬프트(`build_call_persona_prompt`), 진입점 `resolve_persona`(실패 시 정적 폴백) |
| `backend/tts.py` · `avatar.py` · `media.py` · `compat.py` | XTTS v2 합성 / SadTalker 영상·idle(8초 주기 루프 1개 — 무음 표정 + 깜빡임 + 작은 머리 흔들림, 고속 경로를 못 쓰면 예전 잡음·팰린드롬 방식) / ffmpeg H.264 / PyTorch 호환 패치. 무거운 라이브러리는 첫 사용 때 import |
| `backend/render.py` | 고속 렌더 경로 — 소스 계산물 캐시·fp16·세 프레임마다 하나 생성(`RENDER_FRAME_STEP` 3, 사이는 보간)·GPU 붙여넣기·ffmpeg 1회 인코딩. `avatar.animate_avatar`가 먼저 쓰고 실패하면 SadTalker 원래 경로로 폴백(`SOCALL_FAST_RENDER=0`이면 끔) |
| `backend/config.py` | 모든 경로(`SESSION_DIR`, `GUEST_DIR`, `SADTALKER_DIR`, `DIST_DIR` 등)와 모델·서버·한도 설정 집중 관리 |
| `frontend/` | React 18 + TS + Vite + Tailwind 모바일 SPA. `npm run build` 산출물(`frontend/dist/`)을 FastAPI가 서빙 |

## 기술 스택

| 구성 요소 | 기술 |
|-----------|------|
| 서버 | FastAPI + Uvicorn (React `dist/` 정적 서빙 포함) |
| 프론트엔드 | React 18 + TypeScript + Vite + Tailwind (모바일 SPA) |
| 실시간 통신 | WebSocket (폴링 fallback) |
| LLM | **Google Gemini `gemini-3.1-flash-lite`** — 서버 `backend/.env`의 키 풀을 429·타임아웃·5xx 시 로테이션 (`backend/llm.py`, REST 직접 호출) |
| STT (음성 입력) | 브라우저 Web Speech API (`webkitSpeechRecognition`, ko-KR) — 통화 중 음성/텍스트 토글, 백엔드 무변경·미지원 시 텍스트 폴백 |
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
│  │  0. 시작 (/welcome → "게스트로 시작하기")           │   │
│  │     POST /api/guest → httpOnly 쿠키 socall_guest     │   │
│  │  1. 홈 (/ → 연락처 목록) · 새 연락처 4단계 마법사     │   │
│  │     frontend/src/routes/NewContactPage.tsx           │   │
│  │  - 이름 → 사진(jpg/png) → 목소리 → 대화 내역(선택)    │   │
│  │  - (키 입력 없음 — 서버 키 풀 사용)                   │   │
│  │  - [저장하고 전화 걸기]                               │   │
│  └──────────┬───────────────────────────────────────────┘   │
│             │ POST /api/contacts → POST /api/contacts/{id}/call │
│             ▼                                               │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  2. 연락처 준비 (session_manager.py, 연락처당 한 번)  │   │
│  │  - 사진·목소리 정규화 → output/guests/<gid>/contacts/ │   │
│  │  - 아래 두 작업을 백그라운드 병렬 실행(WS session_state)│   │
│  │  - analyze_persona() → 대화 내역 분석 후 동적 시스템 │   │
│  │    프롬프트 (대화가 없거나 실패하면 기본·정적 폴백)   │   │
│  │  - generate_idle_videos() → idle 루프 1개 생성       │   │
│  │  - 준비된 연락처에 다시 걸면 바로 ready (0.06초)     │   │
│  └──────────┬───────────────────────────────────────────┘   │
│             │ navigate → /call/{session_id} (클라이언트 라우팅)│
│             ▼                                               │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  3. 통화 화면 (React SPA: /call/:sessionId)          │   │
│  │     frontend/src/routes/CallPage.tsx                 │   │
│  │  - 준비 중엔 "○○에게 전화 거는 중...", ready면 idle │   │
│  │                                                      │   │
│  │  ┌─ 초기화 ──────────────────────────┐               │   │
│  │  │ - idle 영상 프리로드 (Blob URL)   │               │   │
│  │  │ - WebSocket 연결                  │               │   │
│  │  │ - idle 루프 하나 반복 재생        │               │   │
│  │  └───────────────────────────────────┘               │   │
│  │                                                      │   │
│  │  상태 머신: IDLE ⇄ WAITING → PLAYING → IDLE          │   │
│  │  (음성 모드) IDLE→LISTENING→WAITING→PLAYING→LISTENING │   │
│  │  - 음성/텍스트 모드 토글 (Phase 6, Web Speech API)   │   │
│  │  - 브라우저 `webkitSpeechRecognition` ko-KR 인식     │   │
│  │  - 인식 텍스트는 기존 /api/message 로 전송 (백엔드   │   │
│  │    무변경), 미지원 브라우저는 텍스트 모드로 폴백      │   │
│  └──────────────────────────────────────────────────────┘   │
│                                                             │
│  ═══════════════════════════════════════════                 │
│         사용자가 메시지 입력 시                               │
│  ═══════════════════════════════════════════                 │
│                                                             │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  POST /api/message → 백그라운드 파이프라인 시작      │   │
│  │                                                      │   │
│  │  Step 1: LLM 텍스트 생성 (llm.py)                    │   │
│  │  - 페르소나 시스템 프롬프트 + 최근 10턴 대화         │   │
│  │  - Gemini(키 풀 로테이션) → 응답                     │   │
│  │           │                                          │   │
│  │           ▼                                          │   │
│  │  Step 2: 문장 조각마다 TTS (tts.py, D30)             │   │
│  │  - XTTS v2 음성 클로닝                               │   │
│  │  - 조각 + ref_audio.wav → response_<id>_<nn>.wav     │   │
│  │  - 다음 조각 TTS는 앞 조각 영상과 겹쳐 돎            │   │
│  │           │                                          │   │
│  │           ▼                                          │   │
│  │  Step 3: 조각마다 영상 (avatar.py · render.py)       │   │
│  │  - source.jpg + 조각 wav → response_<id>_<nn>.mp4    │   │
│  │  - 고속 경로(fp16·GPU 붙여넣기), 실패 시 SadTalker   │   │
│  │  - 소스 이미지 3DMM 캐싱 (동일 이미지 재처리 생략)   │   │
│  └──────────┬───────────────────────────────────────────┘   │
│             │                                               │
│             ▼                                               │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  4. 결과 전달                                        │   │
│  │                                                      │   │
│  │  조각마다 WS job_segment (우선) 또는 폴링 fallback   │   │
│  │  → 도착하는 대로 이어 재생 (video + audio 분리)      │   │
│  │  → 재생 완료 시 idle 영상으로 자동 복귀              │   │
│  └──────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────┘
```

### 모델 싱글턴 로딩 및 캐싱

모델과 전처리 결과는 모듈별 싱글턴으로 캐싱합니다(첫 사용 시 로드 — 서버 import 는 torch 없이 약 1초):

- `tts.get_tts_model()` — XTTS v2를 CUDA/CPU 디바이스에 한 번만 로드
- `llm.get_client()` — Gemini 키 풀 클라이언트를 한 번만 생성(스레드 안전)
- `avatar.get_sadtalker_models()` — SadTalker 3개 모델(CropAndExtract, Audio2Coeff, AnimateFromCoeff)을 한 번만 로드 (직접 import, subprocess 미사용)
- `_source_image_cache` — 소스 이미지의 3DMM 전처리 결과를 영구 캐시 디렉토리에 저장하여 동일 이미지에 대해 얼굴 검출 생략

### 호환성 패치

`compat.apply()`는 TTS·SadTalker를 import 하기 직전에 PyTorch 2.11+ 호환 패치 두 가지를 적용합니다:

- `torch.load` — TTS 0.22.0이 `weights_only=True`를 지원하지 않아 `weights_only=False`로 강제
- `torchaudio.load` — torchaudio 2.11+의 TorchCodec 의존성 대신 `soundfile` 기반으로 대체

---

## API 엔드포인트

| 메서드 | 경로 | 설명 |
|--------|------|------|
| `POST` / `GET` / `DELETE` | `/api/guest` | 게스트 계정 만들기(httpOnly 쿠키 `socall_guest`, 30일) / 정보 `{created_at, contact_count}`(없으면 401) / 모든 데이터 지우기 |
| `GET` / `POST` | `/api/contacts` | 내 연락처 목록 / 연락처 만들기(사진, 목소리, 선택 대화 내역, `name`, 선택 `my_name`) — 저장 후 즉시 `{contact}`, 준비는 백그라운드. 사진 15MB·목소리 30MB(413), 20명까지(409) |
| `GET` / `DELETE` | `/api/contacts/{contact_id}` | 연락처 조회 / 삭제(열린 통화도 끊김) |
| `GET` | `/api/contacts/{contact_id}/photo` | 연락처 사진 |
| `POST` | `/api/contacts/{contact_id}/call` | 전화 걸기 → `{session_id, state}` — 준비된 연락처면 `ready` |
| `GET` | `/api/session/{session_id}` | 준비 상태 `{state: preparing\|ready\|error, persona_done, persona_analyzed, idle_done, idle_total, contact_name, error?}` (없거나 남의 세션이면 404) |
| `POST` | `/api/session/{session_id}/end` | 통화 끊기(본문 없음) — 진행 중인 응답의 남은 조각 생성을 멈춤(렌더 중이던 조각은 전달). 세션·파일은 그대로. 200 `{"ok": true}`(다시 불러도 200), 없거나 남의 세션이면 404 |
| `GET` | `/api/idle/{session_id}` | idle 영상 URL 목록 |
| `POST` | `/api/message` | 사용자 메시지 전송(최대 500자) → GPU 큐에 응답 턴 등록. 준비 중이면 409 |
| `GET` | `/api/status/{session_id}/{job_id}` | 작업 상태 폴링(진행 중엔 `stage`·`response_text`·지금까지 준비된 `segments`, 완료면 전달된 `segments`·`response_text`) |
| `GET` | `/api/history/{session_id}` | 대화 기록 조회 |
| `GET` | `/media/{session_id}/{filename}` | 미디어 파일 서빙 — `idle_N.mp4`·`response_<id>_<nn>.mp4/wav`(응답 조각)·`source.jpg`만(원본 목소리는 비공개) |
| `WS` | `/ws/{session_id}` | 실시간 알림 — `session_state`(준비 진행) · `job_stage`(llm/tts/video) · `job_segment`(응답 조각이 준비될 때마다) · `job_complete`(전달된 조각 목록). 없는·남의 세션은 close 4404 |

> 세션 경로(`/api/session`·`/api/idle`·`/api/message`·`/api/status`·`/api/history`·`/media`·`/ws`)는 그 세션을 만든 게스트의 쿠키로만 열린다.
| `GET` | `/{full_path:path}` | React SPA 서빙 + 딥링크 폴백 (`frontend/dist/index.html`) |

---

## 설치 및 실행

### 사전 요구사항

- Python 3.10+
- **Node.js (프론트엔드 빌드에 필요)** — `frontend/dist`는 gitignore되어 있어 항상 빌드해야 함
- CUDA 지원 GPU (필수, NVIDIA)
- Gemini API 키(1개 이상) — `backend/.env.example`을 `backend/.env`로 복사해 `GEMINI_API_KEYS=키1,키2`를 채운다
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
pip install -r backend/requirements.txt
pip install TTS  # Coqui TTS 별도 설치
```

> **주의:**
> - `numpy<2.0.0`, `transformers==4.36.2` 버전 고정 필수 (TTS 호환성)
> - Windows에서 `dlib` 소스 빌드 에러 발생 시 `dlib-bin` 사용 (requirements.txt에 이미 반영됨)
> - PyTorch는 `--index-url`로 CUDA 버전을 지정해야 하므로 requirements.txt와 별도로 설치

### 4. 프론트엔드 빌드 + 실행 (2-step)

프론트엔드를 빌드한 뒤 백엔드가 빌드 산출물(`frontend/dist`)을 서빙합니다.

```bash
# 1) 프론트엔드 빌드 (frontend/dist 생성)
cd frontend
npm install
npm run build
cd ..

# 2) 백엔드 실행 (frontend/dist 서빙)
python backend/server.py
```

서버가 `http://localhost:8000` 에서 시작됩니다.

> `frontend/dist`는 gitignore 대상이므로 클론/배포 시 반드시 `npm run build`를 먼저 실행해야 합니다.

### 개발 모드 (HMR)

프론트엔드 변경을 실시간 반영하려면 Vite dev server를 사용합니다. `/api`·`/media`·`/ws`는
proxy를 통해 `:8000` 백엔드로 포워딩되므로 동일 출처가 유지됩니다 (CORS 불필요).

```bash
# 터미널 1: 백엔드
python backend/server.py

# 터미널 2: 프론트엔드 dev server (http://localhost:5173)
cd frontend
npm run dev
```

---

## 설정값 (backend/config.py)

| 설정 | 기본값 | 설명 |
|------|--------|------|
| `FASTAPI_HOST` | `0.0.0.0` | 서버 바인드 주소 |
| `FASTAPI_PORT` | `8000` | 서버 포트 |
| `GEMINI_API_KEYS` | (`.env`) | Gemini 키 풀, 쉼표 구분 |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite` | LLM 모델명 (`.env`로 변경 가능) |
| `GEMINI_TIMEOUT_S` / `GEMINI_KEY_COOLDOWN_S` | `30` / `60` | 키 1회 시도 타임아웃 / 429 키 쿨다운(초) |
| `LLM_TEMPERATURE` | `0.7` | 응답 창의성 (0~1) |
| `DIST_DIR` | `frontend/dist` | FastAPI가 서빙할 React 빌드 산출물 경로 |
| `TTS_MODEL` | `xtts_v2` | Coqui TTS 모델 |
| `TTS_LANGUAGE` | `ko` | TTS 언어 (한국어) |
| `SADTALKER_DIR` | `./SadTalker` | SadTalker 경로 |
| `IDLE_VIDEO_COUNT` | `1` | 생성할 idle 영상 수 (주기 루프 한 개를 `<video loop>`로 재생) |
| `IDLE_DURATION_SEC` | `8.0` | idle 루프 길이 (초) |
| `IDLE_SWAY_YAW` / `_PITCH` / `_ROLL` | `0.04` / `0.02` / `0.01` | idle 머리 흔들림 진폭 (rad, `.env`로 변경 가능) |
| `IDLE_VERSION` | `2` | idle 만드는 방식의 판 — 연락처의 판이 낮으면 다음 통화 때 한 번 다시 만듦 |
| `NOISE_AMPLITUDE` | `0.002` | 예전 방식 idle(고속 경로를 못 쓸 때의 폴백)용 화이트노이즈 진폭 |
| `SESSION_TTL_S` | `3600` | 마지막 활동 후 세션 보관 시간(작업 중이면 보류) |
| `MAX_PHOTO_BYTES` / `MAX_AUDIO_BYTES` | `15MB` / `30MB` | 업로드 상한 |
| `MAX_MESSAGE_CHARS` | `500` | 통화 메시지 1건 상한 |
| `GUEST_TTL_S` | `30일` | 게스트 계정·연락처 보관 기간(마지막 사용 기준) |
| `MAX_CONTACTS_PER_GUEST` / `MAX_NAME_CHARS` | `20` / `30` | 게스트당 연락처 수 / 이름 길이 상한 |

## 라이선스

[LICENSE](LICENSE) 파일 참조
