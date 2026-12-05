# TRD — SoCall (하이브리드 LLM + 모바일 React 아키텍처)

> 문서 버전: 1.0 · 작성일: 2026-06-08 · 기준: PRD 1.0

## 1. 아키텍처 개요

persora를 "복제"하지 않고, 검증된 **하이브리드 단일 인스턴스** 구조를 채택한다. 백엔드 FastAPI는 stateful 그대로 유지하고, **LLM 제공자(Gemini/Ollama)와 UI 계층**만 교체한다.

```
┌──────────────── 사용자 브라우저 (모바일 React SPA) ────────────────┐
│  index.html (#root)                                                 │
│     └ src/main.tsx → src/App.tsx (React Router, 앱 셸)             │
│        ├ routes/SetupPage.tsx   (사진·음성·대화·[Gemini 키] 업로드) │
│        └ routes/CallPage.tsx    (영상 상태머신 + 메시지 전송)       │
│        └ lib/api.ts (fetch 래퍼), lib/ws.ts, components/* (Toast 등)│
└───────────────┬──────────────────────────────────────────────────┘
                │ same-origin: REST(JSON/multipart) + WebSocket
                ▼
┌──────────── FastAPI 서버 backend/ (stateful, 단일 GPU) ────────────┐
│  backend/server.py                                                  │
│   ├ StaticFiles(dist/, html=True)  ← React 빌드 산출물 서빙(prod)  │
│   ├ POST /api/session  (photo, audio, chat_history, api_key)        │
│   ├ POST /api/message  · GET /api/status · /api/idle · /api/history │
│   ├ GET  /media/{sid}/{file}  (mp4/wav)                             │
│   └ WS   /ws/{sid}     (작업완료 알림)                              │
│                                                                     │
│  backend/session_manager.py — SessionManager (싱글톤)               │
│   ├ Session{ ..., api_key(in-memory only) }                         │
│   ├ ThreadPoolExecutor(max_workers=1)  ← GPU 직렬화                 │
│   └ _run_pipeline: generate_response → synthesize_voice → animate   │
│                                                                     │
│  backend/pipeline.py — UI/제공자 독립 파이프라인                    │
│   ├ generate_response(text, persona, history, api_key)              │
│   │    └ LLM 라우팅: api_key 有→Gemini, 실패/無→Ollama 폴백        │
│   ├ synthesize_voice (XTTS v2, GPU)   ← 무변경                      │
│   └ animate_avatar   (SadTalker, GPU) ← 무변경                      │
└───────────────┬──────────────────────────────────────────────────┘
                │ HTTPS (Gemini 사용 시, 사용자 키)
                ▼
        generativelanguage.googleapis.com (Gemini)
                  ↑ 폴백 ↓
        로컬 Ollama (qwen3:4b) — 망 단절·키 미입력 시
```

- **연산 평면**: TTS·SadTalker는 서버 GPU 전용(브라우저 이동 불가). LLM도 서버사이드 호출(파이프라인 원자성 보존).
- **데이터 평면**: 세션·대화 기록·미디어는 서버(in-memory + 디스크). persora의 IndexedDB 모델은 채택 불가.
- **서버 평면**: FastAPI가 API/WS + React `dist/` 정적 서빙을 모두 담당(동일 출처 → CORS 불필요).

## 2. 기술 스택

| 구분 | 현재 | 변경 후 |
|------|------|---------|
| 백엔드 | FastAPI + Uvicorn | **유지** |
| 세션/작업 | SessionManager + ThreadPoolExecutor(1) | **유지** (+ api_key 필드) |
| LLM | langchain-ollama (qwen3:4b) | **Gemini 기본 + Ollama 폴백** (서버사이드) |
| LLM SDK | langchain-ollama, langchain-core | `langchain-google-genai`(체인 재사용) + langchain-ollama(폴백) |
| TTS | Coqui TTS xtts_v2 | **유지** |
| 토킹헤드 | SadTalker | **유지** |
| 프론트 | Jinja2 + 바닐라 JS | **React 18 + TS + Vite + Tailwind** |
| 프론트 상태 | DOM 전역 변수 | React hooks(useRef/useState/useEffect) |
| 서빙 | Jinja TemplateResponse | FastAPI StaticFiles(dist/) + SPA 폴백 |

> 핀 고정 제약: `numpy<2.0.0`, `transformers==4.36.2`. 새 LLM 의존성은 이를 건드리면 안 된다(§8 참조).

## 3. 백엔드 변경 설계 (인터페이스 계약)

> 아래 시그니처가 작업 계약이다. 변경 시 본 문서를 먼저 갱신한다.

### 3.1 `backend/config.py`

> 백엔드 소스는 `backend/`에 있다. `BASE_DIR`는 `backend/`, `REPO_ROOT`는 그 상위(repo 루트)다. vendored/생성 자원과 `frontend/dist`는 `REPO_ROOT` 기준, 소스 옆 자원(`templates`/`static`)은 `BASE_DIR` 기준으로 해석한다.

```python
import os
BASE_DIR = os.path.dirname(os.path.abspath(__file__))   # .../SoCall/backend
REPO_ROOT = os.path.dirname(BASE_DIR)                    # .../SoCall

# vendored/생성 자원은 루트 유지 (물리 이동 없음)
SADTALKER_DIR = os.path.join(REPO_ROOT, "SadTalker")
SADTALKER_CHECKPOINT_DIR = os.path.join(SADTALKER_DIR, "checkpoints")
OUTPUT_DIR = os.path.join(REPO_ROOT, "output")
SESSION_DIR = os.path.join(OUTPUT_DIR, "sessions")
SADTALKER_RESULT_DIR = os.path.join(OUTPUT_DIR, "results")
# 소스 옆 자원(React 안정화 후 retire)
TEMPLATES_DIR = os.path.join(BASE_DIR, "templates")
STATIC_DIR = os.path.join(BASE_DIR, "static")

# === LLM 설정 (하이브리드) ===
GEMINI_MODEL = "gemini-3.1-flash-lite" # 기본 제공자 (확정, persora와 동일)
OLLAMA_MODEL = "qwen3:4b"              # 폴백 제공자 (기존 LLM_MODEL)
LLM_TEMPERATURE = 0.7                  # 기존 유지
GEMINI_API_KEY_HELP_URL = "https://aistudio.google.com/app/apikey"
GEMINI_THINKING_BUDGET = 0             # gemini-* 지연 단축 (라이브러리 지원 확인 후)
# 프론트 빌드 산출물 (REPO_ROOT 기준 — frontend는 backend의 형제)
DIST_DIR = os.path.join(REPO_ROOT, "frontend", "dist")
```
- 기존 `LLM_MODEL = "qwen3:4b"` 는 `OLLAMA_MODEL` 로 의미를 명확히 한다.

### 3.2 `backend/pipeline.py`
```python
# 제거: 전역 _llm 싱글톤 (pipeline.py:113-121) — 키 교차 유출 방지
# 변경: get_llm 을 제공자별로 분리

def get_ollama_llm():
    """폴백 LLM. 키가 없으므로 무키 싱글톤 캐시 가능."""
    # 기존 ChatOllama 싱글톤 로직 유지 (OLLAMA_MODEL 사용)

def build_gemini_llm(api_key: str):
    """세션 키로 Gemini 클라이언트 생성 (호출마다 생성, 싱글톤 금지)."""
    # 확정 어댑터: langchain-google-genai
    #   ChatGoogleGenerativeAI(
    #       model=GEMINI_MODEL,                    # "gemini-3.1-flash-lite"
    #       google_api_key=api_key,
    #       temperature=LLM_TEMPERATURE,
    #       # thinking_budget 파라미터명·지원 여부는 라이브러리 문서로 확인 후 적용
    #   )
    # 이 객체를 기존 ChatPromptTemplate | llm | StrOutputParser 체인에 그대로 끼움.

def generate_response(
    user_text: str,
    persona_prompt: str,
    conversation_history: list[dict] | None = None,
    api_key: str | None = None,          # ← 신규 파라미터
) -> tuple[str, str]:                     # (응답텍스트, 사용제공자 "gemini"|"ollama")
    """
    LLM 라우팅:
      - api_key 있음 → Gemini 시도
          - 인증/네트워크/타임아웃/할당량 오류 → Ollama 폴백(가능 시)
      - api_key 없음 → Ollama
    기존 ChatPromptTemplate | llm | StrOutputParser 체인은 제공자 객체만 교체해 재사용.
    """
```
- `build_persona`(pipeline.py:160-171)는 정적 f-string이므로 **무변경**.
- 에러 분류기(persora `gemini.ts:124-176` 이식): auth(400/403)/network/timeout/429/5xx 판별 → 폴백 트리거 또는 친절 메시지.
- 키·프롬프트·응답을 로그에 남기지 않는다.

### 3.3 `backend/session_manager.py`
```python
@dataclass
class Session:
    # ... 기존 필드 ...
    api_key: str | None = None           # ← 신규, in-memory 전용 (디스크/로그 금지)

@dataclass
class Job:
    # ... 기존 필드 ...
    llm_provider: str | None = None      # ← "gemini" | "ollama" (상태 표시용, 선택)

def create_session(self, source_image_data, ref_audio_data, chat_history,
                   api_key: str | None = None) -> Session:   # ← api_key 추가
    # 파일 저장 시 api_key 는 절대 디스크에 기록하지 않음

def _run_pipeline(self, session, job, user_text):
    # generate_response(..., api_key=session.api_key) 호출
    # 반환된 provider 를 job.llm_provider 에 기록
```
- `ThreadPoolExecutor(max_workers=1)`(session_manager.py:55) **유지** — Gemini는 블로킹 HTTP 호출이라 이 스레드 안에서 그대로 동작.
- `conversation_history`는 서버사이드 Session에 그대로 유지(브라우저로 이동 금지).
- TTL 정리(`cleanup_expired`) 시 api_key 도 함께 폐기(Session pop으로 자동).

### 3.4 `backend/server.py`
```python
@app.post("/api/session")
async def create_session(
    photo: UploadFile = File(...),
    audio: UploadFile = File(...),
    chat_history: str = Form(...),
    api_key: str | None = Form(None),    # ← 신규 (선택 입력)
):
    session = manager.create_session(photo_data, audio_data, chat_history, api_key=api_key)
    ...

# 정적 서빙 (prod): React dist
# 주의: /api, /media, /ws 라우트를 SPA 폴백보다 먼저 등록
app.mount("/assets", StaticFiles(directory=os.path.join(DIST_DIR, "assets")), name="assets")

@app.get("/{full_path:path}")            # SPA 폴백 (맨 마지막)
async def spa_fallback(full_path: str):
    return FileResponse(os.path.join(DIST_DIR, "index.html"))
```
- 기존 Jinja `TemplateResponse` 라우트(`/`, `/call/{session_id}`)는 React SPA 라우팅으로 대체되므로 retire.
- `/api/status` 응답에 `llm_provider` 를 선택적으로 포함(상태 표시).
- **CORS 미들웨어**: 프로덕션 동일 출처면 불필요. 개발 시 Vite proxy 사용 시에도 불필요(§6).

## 4. LLM 하이브리드 라우팅 상세

```
generate_response(text, persona, history, api_key)
│
├─ api_key 존재?
│   ├─ 예 → build_gemini_llm(api_key) 로 호출
│   │        ├─ 성공 → (응답, "gemini")
│   │        └─ 실패 분류:
│   │             ├─ 인증(400/403)        → 폴백 가능하면 Ollama, 아니면 친절 오류
│   │             ├─ 네트워크/타임아웃     → Ollama 폴백
│   │             ├─ 할당량(429)          → Ollama 폴백
│   │             └─ 기타 5xx             → Ollama 폴백
│   └─ 아니오 → get_ollama_llm() 로 호출 → (응답, "ollama")
│
└─ Ollama 도 불가(미설치/미기동)하고 Gemini 도 실패 → AvatarError 유사 LLMError 발생
     → _run_pipeline 이 job.error 로 기록 → /api/status 로 친절 메시지 전달
```
- 폴백 여부·발생 시점을 `job.llm_provider`(또는 별도 플래그)로 표시해 프론트가 "로컬 모드로 전환됨"을 안내.
- thinking budget: gemini-* 모델만 `thinking_budget=0` 적용(라이브러리 파라미터명 문서 확인 후). gemma 계열은 적용 금지(400).

## 5. 프론트엔드(React) 모듈 설계

> 기준 외형은 persora의 React/Tailwind 셸. SoCall 고유 화면(2개)만 별도 구현.

### 5.1 디렉터리 (신규 `frontend/`)
```
frontend/
├── index.html              # #root + 모바일 viewport/web-app meta
├── package.json            # react, react-dom, react-router-dom, vite, @vitejs/plugin-react, tailwindcss, postcss, autoprefixer
├── vite.config.ts          # base:'/', dev server.proxy(/api,/media,/ws → :8000), build.outDir 'dist'
├── tsconfig.json
├── tailwind.config.js      # content: ./src/**/*.{ts,tsx}
├── postcss.config.js
└── src/
    ├── main.tsx            # BrowserRouter + App
    ├── App.tsx             # 앱 셸(헤더 + 라우트), 4탭 네비 미채택
    ├── index.css           # Tailwind base + persora 공용 유틸
    ├── lib/
    │   ├── api.ts          # fetch 래퍼: createSession/sendMessage/getStatus/getIdle/getHistory
    │   ├── ws.ts           # WebSocket 연결(ws/wss 스위치, keepalive, 재연결)
    │   ├── keyStore.ts     # Gemini 키 localStorage 저장/읽기/삭제 (persora settingsRepo 패턴)
    │   └── config.ts       # GEMINI_API_KEY_HELP_URL, API_KEY_STORAGE_KEY 등 프론트 상수
    ├── components/
    │   ├── Toast.tsx       # persora 토스트 패턴
    │   └── KeyInput.tsx    # Gemini 키 입력(선택 입력 + 안내, 게이트 아님). 마운트 시 localStorage 값 prefill
    └── routes/
        ├── SetupPage.tsx   # upload.html 이식: FormData multipart POST(+ api_key)
        └── CallPage.tsx    # call.js 상태머신 이식
```

### 5.2 `lib/api.ts` 계약
```ts
export async function createSession(form: FormData): Promise<{ session_id: string }>;
export async function sendMessage(sessionId: string, text: string): Promise<{ job_id: string }>;
export async function getStatus(sessionId: string, jobId: string): Promise<JobStatus>;
export async function getIdle(sessionId: string): Promise<{ idle_videos: string[] }>;
export async function getHistory(sessionId: string): Promise<{ messages: Msg[] }>;
// FormData 전송 시 Content-Type 수동 지정 금지(브라우저가 multipart boundary 설정)
```

### 5.2b `lib/keyStore.ts` 계약 (Gemini 키 localStorage 영속화)
```ts
// persora settingsRepo 패턴 차용. 키는 클라이언트 편의용으로 localStorage에 보관하고,
// 세션 생성 시 /api/session 으로 전송한다(서버는 in-memory로만 보관: DR-3).
export function getApiKey(): string | null;     // localStorage.getItem(API_KEY_STORAGE_KEY)
export function setApiKey(key: string): void;    // localStorage 저장
export function clearApiKey(): void;             // localStorage 삭제
```
- `API_KEY_STORAGE_KEY`는 `lib/config.ts`에 정의(예: `'socall_gemini_key'`).
- `KeyInput.tsx`는 마운트 시 `getApiKey()`로 prefill, 변경 시 `setApiKey()` 저장, 비우면 `clearApiKey()`.
- 재방문 시 저장된 키가 자동으로 채워져 재입력 불필요(결정 사항).
- ⚠️ localStorage는 JS 접근 가능하므로 XSS 시 노출 위험 → 사용자/LLM 출력은 React 텍스트 렌더링 유지(§9), Google Cloud에서 API 키 제한 권장 안내.

### 5.3 핵심 변환 규칙 (기존 → React)
| 기존 (call.js / upload.html) | React |
|---|---|
| `document.getElementById('video-...')` | `useRef<HTMLVideoElement>` |
| 전역 `idleBlobs/activeBuf/standbyBuf` | `useRef`로 보관(렌더 비유발) |
| `connectWebSocket()` + `keepaliveId` | `lib/ws.ts` + 단일 `useEffect` + cleanup |
| `ensureAudioContext()` (제스처 내) | 전송 핸들러 onClick/onSubmit 안에서 동기 호출(useEffect 금지) |
| `fetch('/api/session', {body: FormData})` | `api.createSession(formData)` → `navigate('/call/'+id)` |
| `SESSION_ID = "{{ session_id }}"` (Jinja 주입) | `useParams()` 의 `:sessionId` |
| `window.location.href='/'` (종료) | `navigate('/')` + cleanup |

### 5.4 CallPage 상태머신 이식 주의
- 비디오 3개(idle-a, idle-b, response)는 `useRef`로 관리, 더블 버퍼 스왑은 명령형 로직을 ref 기반으로 이식.
- idle mp4를 blob으로 받아 object URL 생성 → cleanup에서 `URL.revokeObjectURL`.
- AudioContext는 **전송 제스처 안에서 동기 unlock**(call.js:157 패턴 보존). useEffect mount에서 만들면 iOS 차단.
- WS 연결은 idempotent하게(StrictMode 이중 마운트 시 중복 연결 방지), cleanup에서 `ws.close()` + `clearInterval`.
- 폴링 폴백(WS 미연결 시) 유지.

## 6. 배포 / 서버 / CORS
- **프로덕션**: `npm run build` → `frontend/dist/` 를 FastAPI가 StaticFiles로 서빙. 동일 출처이므로 **CORS 미들웨어 불필요**.
- **개발**: Vite dev server(HMR) + `server.proxy`로 `/api`,`/media`,`/ws` → `http://localhost:8000` 포워딩 → 동일 출처 유지 → CORS 불필요.
- 라우트 등록 순서: StaticFiles(/assets, /media) + 모든 /api·/ws 라우트 → **그 다음** SPA catch-all. catch-all이 API/WS/미디어를 가로채지 않도록 prefix 제외.
- 딥링크: `/call/<id>` 새로고침 시 SPA 폴백이 index.html을 반환하고 클라이언트 라우터가 처리.
- **단일 인스턴스 전제**: `_ws_connections`(server.py:48)·`_sessions`(session_manager.py:52)·`max_workers=1`이 모두 in-memory/프로세스 로컬 → 다중 워커·로드밸런서 미도입.
- **HTTPS**: 키 입력 활성화의 전제조건. 평문 LAN 배포 시 키 입력 비활성화 또는 명확한 경고(NFR-5).

## 7. 빌드 & 실행
```
# 프론트 (frontend/)
npm install
npm run build          # tsc --noEmit + vite build → frontend/dist/
npm run dev            # Vite HMR (proxy로 :8000 백엔드 연동)

# 백엔드 (repo root에서 실행)
pip install -r backend/requirements.txt
python backend/server.py   # FastAPI + frontend/dist/ 서빙 (prod)
```
- 사전: CUDA GPU, `ollama serve`(폴백용 qwen3:4b pull), ffmpeg, SadTalker clone+checkpoints, Coqui TTS 설치.
- Node(프론트)와 Python venv(백엔드) 툴체인을 **완전 분리**한다.

## 8. 의존성 사전 검증 (착수 전 필수)

> 검증 워크플로우가 지목한 **최우선 리스크**. transformers/numpy뿐 아니라 langchain-core·protobuf·grpcio·pydantic 충돌을 확인.

1. 별도 임시 venv에서 현재 `requirements.txt` 설치 후 동작 확인(baseline).
2. **확정 어댑터**: `langchain-google-genai` (기존 `ChatPromptTemplate|llm|StrOutputParser` 체인 재사용). 설치 후 `langchain-core` 버전 상승이 기존 체인을 깨지 않는지 집중 확인.
3. 설치 후 `pip check` 및 다음 확인:
   - `numpy < 2.0.0` 유지? `transformers == 4.36.2` 유지?
   - `langchain-core` 상승분이 `langchain-ollama`(폴백)·기존 체인과 호환되는가?
   - `protobuf`·`grpcio` 버전이 SadTalker/TTS native 의존성과 충돌하지 않는가?
   - 기존 TTS 모델 로드 + SadTalker import가 여전히 성공하는가?
4. 충돌이 해소 불가하면 **차선책**: raw `google-genai` SDK로 전환(langchain-core 압력 회피, 메시지 포맷팅 직접 구현) 또는 Gemini 호출을 별도 프로세스/HTTP로 격리. (기본 방침은 langchain-google-genai 유지)

## 9. 보안 고려
- 키 저장: in-memory Session 한정. 디스크(SESSION_DIR)·로그·API 응답 금지(DR-3).
- 데이터 전송: Gemini 사용 시 대화 원문이 Google로 전송됨을 고지(DR-1). Ollama 폴백은 완전 로컬(DR-2).
- 전송 구간: HTTPS 전제(NFR-5).
- XSS: 사용자/LLM 출력은 React 텍스트 렌더링(자동 이스케이프). HTML 렌더링 추가 시 sanitizer 필요.
- 로깅 가드: 키·대화·프롬프트 콘솔/서버 로그 출력 금지.

## 10. 테스트 전략
- 의존성 게이트(§8): 핀-테스트 통과가 모든 코드 작업의 선행 조건.
- 백엔드: 키 있음→Gemini / 키 없음→Ollama / Gemini 실패→폴백 / 잘못된 키→친절 오류 4경로 수동 검증(assets/ 입력 사용).
- 프론트: `tsc --noEmit` 무에러 + `vite build` 성공.
- 통합: 모바일 자동재생·오디오 unlock, 딥링크, WS 중복 연결 없음, dist↔서버 동작.
- 회귀: 자동 테스트 스위트 부재(AGENTS.md) → end-to-end 수동 검증.

## 11. 음성 인식 화상 대화 모드 (Phase 6 — 구현 완료, 방식 A)

> 텍스트 입력을 음성으로 대체하여 실제 통화처럼 핸즈프리 대화. **구현 완료 — 커밋 `28c4b91`(2026-06-10), 결정 A(브라우저 Web Speech API).** 기존 파이프라인(LLM→TTS→SadTalker)을 재사용하고 **입력단(STT)과 통화 루프**만 추가했다. STT 가 브라우저에서 일어나므로 **백엔드는 무변경** — 인식 텍스트는 기존 `POST /api/message` 로 전송된다. 핀 고정 스택(`numpy<2.0.0`/`transformers==4.36.2`)·단일 GPU(`max_workers=1`)는 그대로 보존된다.

### 11.1 대화 루프
```
[듣기] 사용자 발화 → STT(텍스트) → VAD로 발화 종료 감지
   → POST /api/message (text)  ← 기존 경로 재사용
   → LLM→TTS→SadTalker (기존 파이프라인)
   → 응답 영상 재생
   → 재생 종료 시 자동 [듣기]로 복귀  (연속 통화)
```

### 11.2 STT 방식 — **결정 A 확정 (2026-06-10)**
| 방식 | 장점 | 단점 |
|------|------|------|
| **A. 브라우저 Web Speech API** (`SpeechRecognition`) ✅ **채택** | 서버 부하 0, 추가 의존성 없음, 저지연, 백엔드 무변경 | iOS Safari 지원 불안정(→ 텍스트 모드 폴백), 인식 결과가 Google 등 브라우저 엔진 경유(프라이버시 고지), 한국어 정확도 편차 |
| B. 서버사이드 Whisper (faster-whisper 등) — 미래 옵션 | 플랫폼 독립·일관, 한국어 양호, 오프라인 가능 | 추가 GPU 모델(메모리·`max_workers=1` 직렬화 경합), 오디오 업로드 지연 |
| C. 클라우드 STT (Google/OpenAI) — 비채택 | 정확·간단 | 추가 키·비용·외부 전송, 복지 도메인 프라이버시 부담 |

- **채택 근거(A)**: 핀 고정 스택·단일 GPU 직렬화(`max_workers=1`, TTS+SadTalker 경합) 보존, 신규 Python 의존성 0, 백엔드 무변경. 미지원 브라우저는 `isSpeechSupported()` 감지로 텍스트 모드 폴백. 서버 Whisper(B)는 GPU 경합·의존성 위험으로 비채택하되 미래 옵션으로 본 표에 보존한다.

### 11.3 구현 인터페이스 (방식 A — 프론트엔드 전용, 백엔드 무변경)

**`frontend/src/lib/speech.ts`** — Web Speech API 캡슐화 (`lib/ws.ts` 의 connect 패턴 미러링):
```ts
export function isSpeechSupported(): boolean;   // SpeechRecognition || webkitSpeechRecognition 존재 여부

export interface SpeechHandle {
  start(): void;        // idempotent — 이미 실행 중이면 무시
  stop(): void;         // 정상 종료(모은 결과는 onresult 로 flush). idempotent
  abort(): void;        // 즉시 중단(결과 버림). idempotent
  isListening(): boolean;
}

export function createRecognizer(opts: {
  lang?: string;              // 기본 'ko-KR'
  interimResults?: boolean;   // 기본 true (라이브 자막)
  onResult(text: string, isFinal: boolean): void;
  onError(err: string): void; // onerror.error 코드 그대로 ('not-allowed'|'no-speech'|'audio-capture'|'network'…)
  onEnd(): void;              // 침묵 자동 종료 포함, 세션 종료 시 1회
}): SpeechHandle;
```
- `continuous=false` 가 핵심 — 사용자가 말을 멈추면 인식이 자동 종료되어 **턴 테이킹 VAD** 처럼 동작(별도 `MediaRecorder`/`webrtcvad` 불필요).
- ambient 타입은 `frontend/src/types/speech.d.ts` (Web Speech API 최소 선언).

**`CallPage` 통합 (상태머신 확장 `IDLE→LISTENING→WAITING→PLAYING→LISTENING` 연속 루프):**
- 음성/텍스트 모드 토글. 미지원 브라우저(`isSpeechSupported()=false`)는 토글 숨김·텍스트 고정.
- 음성 모드 진입(사용자 제스처) 안에서 AudioContext 동기 unlock — 텍스트 모드의 onSubmit unlock 과 동일 패턴.
- 최종 인식 결과(isFinal)는 `abort()` 후 기존 `submitText` 경로로 제출 — buffer flush 로 인한 2차 isFinal 중복 POST 창을 닫는다.
- half-duplex: 작업 진행 중(`currentJobIdRef`)·응답 재생 중에는 청취 금지, 응답 영상 `ended` 시 자동 재청취(FR-28).
- 재청취 간 `RELISTEN_MS=400ms` 지연(타이트 루프 방지). 연속 무발화 `MAX_SILENT_CYCLES=8` 도달 시 텍스트 모드 폴백(마이크 무한 점유 방지, 토스트 안내).
- `not-allowed`/`service-not-allowed`(권한 거부) → 토스트 안내 후 텍스트 모드 전환. `no-speech`/`aborted` 는 onEnd 의 재청취 로직에 위임.
- recognizer 는 마운트 시 1회 생성, 콜백은 ref 미러로 최신본 위임(StrictMode-safe), cleanup 에서 `abort()` + 타이머 정리.

**방식 B(서버 STT) 미래 스케치 (비채택, 보존):**
```
POST /api/transcribe   (audio chunk/blob) → { text }   # 또는 WS 스트리밍
  - SessionManager에 STT 단계 추가(GPU 직렬화 정책 재검토: STT는 LLM 큐와 분리 고려)
```

### 11.4 리스크 / 고려 (구현 후 상태)
- iOS Safari `webkitSpeechRecognition` 편차 → `isSpeechSupported()` 폴백 구현, 실기기 live 검증은 RUNBOOK §6.
- 에코/하울링: 스피커 출력이 마이크로 재유입 → **half-duplex 구현됨**(작업 진행·응답 재생 중 마이크 OFF).
- GPU 경합: 방식 A 는 STT 가 브라우저에서 일어나 **해당 없음** (방식 B 전환 시 재검토).
- 프라이버시: 인식 오디오가 브라우저 엔진(예: Chrome→Google) 경유 가능 → UI 고지. 음성 원본은 서버로 전송·저장되지 않으며 `/api/message` 페이로드는 텍스트뿐(DR 원칙 유지, RUNBOOK §6 17번 항목으로 검증).
- **(제약·중요) 보안 컨텍스트**: 브라우저는 비보안 origin(`http://<LAN IP>:8000` 등)에서 마이크를 원천 차단한다 — 음성 모드는 **HTTPS 또는 localhost 접속에서만** 동작한다(NFR-5 와 동일 전제). `getSpeechSupport()` 가 `isSecureContext` 를 검사해 비보안 시 토글 대신 안내 문구를 표시한다(2026-06-12 수정 완료).
- **(제약·중요) 온라인 의존**: Chrome 의 `webkitSpeechRecognition` 은 오디오를 Google 음성 서버로 보내 인식한다 — **오프라인(완전 로컬 Ollama 모드)에서는 음성 인식이 `network` 오류로 실패**한다. 오프라인 STT 는 Chrome 온디바이스 인식 검토 또는 방식 B(서버 Whisper)로만 가능.
- **미작동 트러블슈팅·결함 수정**: `docs/VOICE_TROUBLESHOOTING.md`. 결함 B1(낙관적 listening 플래그 → onstart 기반 + 워치독)·B2(오류 분류 폴백)·B3(보안 컨텍스트 게이트)·B4-ⓐ(무음 힌트)·B5(onnomatch)는 **2026-06-12 수정 완료**. 잔여: B4-ⓑ getUserMedia 프리플라이트, P3 오프라인 STT.

## 12. Phase 7 — 페르소나 분석 인터페이스 계약 (대화 내역 → 통화 프롬프트)

> persora 탭 1 방법론 이식. 신규 심볼은 모두 `backend/pipeline.py` 에 추가하고, `session_manager.create_session` 에서 분석→통화 프롬프트 빌드를 거쳐 기존 `Session.persona`(문자열) 의미를 **불변**으로 유지한다(생성 방법만 정적→동적 교체). `_run_pipeline → generate_response(session.persona, …)` 통화 경로는 **무수정**. 단일 참조: `docs/PERSONA.md`.

### 12.0 설계 결정 (적대적 검토 후 확정)
- **분석 실행기는 기존 `generate_response` 를 재사용한다(별도 `_invoke_single` 미도입).** 이유: Gemini→Ollama 라우팅·에러 분류·폴백 로직을 한 곳에 유지(중복 포크 제거). 분석 프롬프트는 `user_text` 자리에 들어가 `ChatPromptTemplate.invoke({"input": ...})` 의 **값**으로 바인딩되므로, 대화/JSON 안의 `{`,`}` 문자가 템플릿 변수로 오인되지 않음을 검증함.
- **분석 입력 컷은 서버 단일 출처.** `PERSONA_ANALYSIS_MAX_CHARS = 6000` 을 `config.py` 에 둔다. 프론트 `MAX_CHAT_CHARS`(=6000, UX 미리보기용)와 값을 일치시켜 이중 컷 혼란을 제거한다. 서버는 방어적으로 항상 재슬라이스(`parse_kakao_chat_tail(chat_history, PERSONA_ANALYSIS_MAX_CHARS)`).
- **`name` 은 `Form("")`(선택) 으로 둔다.** 필수(`Form(...)`)로 하면 점진 배포 시 422 회귀. 빈 `name` 이면 분석을 건너뛰고 정적 폴백(`if cleaned and name:` 게이트). 프론트는 클라이언트단에서 `name` 을 필수 검증.

### 12.1 `backend/config.py` 추가
```python
PERSONA_ANALYSIS_MAX_CHARS = 6000   # 분석 입력 상한(단일 출처). 프론트 MAX_CHAT_CHARS 와 동일.
```

### 12.2 `backend/pipeline.py` — 신규 심볼 (시그니처 계약)
```python
PERSONA_FIELDS: list[str]            # persora 11개 키 (JSON 계약 보존)

ANALYSIS_SYSTEM: str                 # JSON 스키마로만 출력, JSON 외 텍스트/코드블록/<think> 금지.
                                     # generate_response 의 persona_prompt(system) 자리에 주입

def parse_kakao_chat_tail(raw_text: str, max_chars: int = PERSONA_ANALYSIS_MAX_CHARS) -> str
    # CRLF→LF 정규화 → 카카오 export 머리말 제거 → 말미 max_chars 컷(줄 중간 절단 회피) → trim.

def build_persona_analysis_prompt(conversation: str, name: str, my_name: str | None = None) -> str
    # my_name 有 → 이중({other_persona, my_persona}), 無 → 단일(평면 {필드들}).

def extract_json(text: str) -> dict
    # <think> 선제거 → ```json 펜스 제거 → 첫 균형 {...} 블록(문자열-인식) → 전체 파싱 → {"raw": text}

def speech_summary(p: dict) -> str
    # 페르소나 dict → 시스템 프롬프트 삽입용 말투 요약(경어/어미·vocab[:8]·문장 스타일·이모지·습관·감정·관계)

def analyze_persona(conversation, name, my_name=None, api_key=None) -> PersonaAnalysis
    # generate_response(user_text=prompt, persona_prompt=ANALYSIS_SYSTEM, conversation_history=None, api_key)
    # → extract_json → _normalize_persona_payload. LLMError 는 전파(호출부가 정적 폴백).

def build_call_persona_prompt(analysis: PersonaAnalysis) -> str
    # other_persona + speech_summary + 도메인 규칙(2문장·TTS친화·my_name 호명·AI 비공개·지어내기 금지)

@dataclass
class PersonaAnalysis:
    other_persona: dict; my_persona: dict | None; name: str; my_name: str | None
    raw: str | None = None; provider: str | None = None

def _normalize_persona_payload(data: dict, has_my: bool) -> tuple[dict, dict | None]
```
유지(무변경): `build_persona`(정적, 폴백 경로 보존), `generate_response`, `_invoke_chain`, `_build_chain_messages`, `_classify_llm_error`.

### 12.3 `backend/session_manager.py` 계약 변경
```python
@dataclass
class Session:
    # …기존 필드 유지… api_key
    name: str = ""
    my_name: str = ""
    persona_fields: dict | None = None        # other_persona
    my_persona_fields: dict | None = None
    persona_provider: str | None = None        # "gemini"|"ollama"|None(정적 폴백)
    persona_analyzed: bool = False

def create_session(self, source_image_data, ref_audio_data, chat_history,
                   api_key=None, name="", my_name="") -> Session
```
**create_session 본문 계약(graceful degrade, 절대 세션 실패 금지):**
```python
cleaned = parse_kakao_chat_tail(chat_history, PERSONA_ANALYSIS_MAX_CHARS)
persona = build_persona(cleaned)        # 기본값 = 정적 폴백
if cleaned and name:                    # name 빈값이면 분석 생략(422 회귀 방지)
    try:
        analysis = analyze_persona(cleaned, name=name, my_name=my_name or None, api_key=api_key)
        other = _extract_other_fields(analysis)   # raw/dict아님/핵심필드 전무 → None
        if other is not None:
            persona = build_call_persona_prompt(analysis)
            persona_fields = other; my_persona_fields = analysis.my_persona
            persona_provider = analysis.provider; persona_analyzed = True
    except LLMError:
        pass        # 정적 폴백(메시지 로깅 안 함)
    except Exception:
        pass        # 어떤 예외도 세션 생성을 막지 못함
# 관찰 로그: persona_analyzed(bool)·persona_provider(enum)만
```
순서 보장: 분석은 `create_session` 내부 동기 완료 → server.py 가 반환 후 `generate_idle`(GPU) 실행하므로 자연히 idle 영상 이전에 끝난다. `_run_pipeline` 무변경.

### 12.4 `backend/server.py` — `/api/session` 계약
```python
@app.post("/api/session")
async def create_session(photo=File(...), audio=File(...), chat_history=Form(...),
                         name: str = Form(""), my_name: str = Form(""),
                         api_key: str | None = Form(None)):
    session = manager.create_session(photo_data, audio_data, chat_history,
                                     api_key=api_key, name=name.strip(), my_name=my_name.strip())
    await loop.run_in_executor(None, manager.generate_idle, session.session_id)
    return JSONResponse({"session_id": session.session_id,
                         "persona_analyzed": session.persona_analyzed,
                         "persona_provider": session.persona_provider})
```
- 응답에 페르소나 요약/어휘 인용/대화 원문 **미포함**(DR-6/7). 분석 실패는 session_manager 가 흡수 → 항상 200 + session_id(무회귀).

### 12.5 프론트엔드 인터페이스 계약
- **신규 `frontend/src/lib/chatFile.ts`** — persora `parseKakaoChatTail` TS 이식.
  ```ts
  export const MAX_CHAT_CHARS = 6000;   // ★ 서버 PERSONA_ANALYSIS_MAX_CHARS 와 일치(단일 출처)
  export function parseKakaoChatTail(rawText: string, maxChars?: number): string
  ```
- **`lib/api.ts` `createSession(form: FormData)`** — 시그니처 무변경(FormData 그대로, Content-Type 수동 금지). 응답 타입만 확장:
  ```ts
  Promise<{ session_id: string; persona_analyzed?: boolean; persona_provider?: 'gemini'|'ollama'|null }>
  ```
- **FormData 계약(최종):** `photo`, `audio`, `chat_history`(제출 시 `parseKakaoChatTail` 1회 정규화), `name`(필수·trim), `my_name`(선택·빈값이면 append 생략), `api_key`(선택).
- **파일 인코딩:** `readAsText(file, 'utf-8')` 고정(카카오 안드로이드 export). CP949 저장본은 1차 범위 외 — 깨짐 시 "다른 파일로 재첨부" 안내.

### 12.6 프라이버시(DR) 체크리스트 (Phase 7)
- api_key: in-memory(Session.api_key)만. 분류 메시지·로그·응답 미포함.
- 대화 원문(chat_history/cleaned): 디스크 미기록. persona_fields/my_persona_fields/raw: in-memory Session 필드만. `/api/history` 는 messages 만 반환(자동 제외).
- 로그: persona_analyzed(bool)·persona_provider(enum)만.
