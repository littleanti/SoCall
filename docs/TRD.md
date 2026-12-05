# TRD — SoCall 아키텍처 · 모듈 계약 · 구성값

> **현재 구현 기준 문서**다. 요구사항은 [`PRD.md`](./PRD.md), 변경 이력은 [`LOG.md`](./LOG.md).
> 최종 정정: 2026-12-05 (LOG D23). 절 번호(§1~§12)는 코드 주석이 참조하므로 **바꾸지 않는다**. 시그니처·구성값을 바꾸는 작업은 이 문서를 먼저 고친다(GR-1 ①).

## 1. 아키텍처 개요

```
┌──────────────── 브라우저 (모바일 React SPA, frontend/) ────────────────┐
│ main.tsx → App.tsx (헤더 + 라우트)                                      │
│   ├ routes/SetupPage.tsx  사진·음성·이름·대화 내역 → 세션                │
│   └ routes/CallPage.tsx   통화 화면 조립 (VideoStage·ChatLog·VoicePanel) │
│ hooks/ useJobRunner · useVoiceInput · useWebAudio                      │
│ lib/api.ts · lib/ws.ts · lib/speech.ts · lib/chatFile.ts                │
└──────────────┬───────────────────────────────────────────────────────┘
               │ same-origin: REST(JSON/multipart) + WebSocket + /media
               ▼
┌──────────── FastAPI 단일 프로세스 (backend/, stateful, 단일 GPU) ───────┐
│ server.py       REST · /media · WS 푸시 · 입력 검증 · dist 서빙          │
│ session_manager Session/Job in-memory, GPU 큐(1) + 작업 리스너 · 만료     │
│ pipeline.py     run_turn: llm → tts → avatar (한 턴 오케스트레이터)       │
│ llm.py          Gemini REST 클라이언트 + GeminiKeyPool(로테이션)         │
│ persona.py      대화 파싱 · 페르소나 분석 · 통화 프롬프트 (torch 무의존)   │
│ tts.py · avatar.py · media.py · compat.py   XTTS v2 · SadTalker · ffmpeg │
│ config.py       구성값 단일 출처 (+ backend/.env: GEMINI_API_KEYS)       │
└──────────────┬───────────────────────────────────────────────────────┘
               │ HTTPS, x-goog-api-key = 키 풀의 현재 키 (실패 시 다음 키)
               ▼
 Gemini API generateContent (gemini-3.1-flash-lite)
```
- 연산: TTS·SadTalker는 서버 GPU 전용, LLM도 서버 호출(한 턴 = 한 작업).
- 데이터: 세션·대화·키는 프로세스 메모리, 미디어는 `output/sessions/<sid>/`.
- 동시성: 이벤트 루프에서는 블로킹 작업을 하지 않는다 — 페르소나 분석은 스레드풀, GPU 일(idle·응답 턴)은 단일 GPU 큐. 작업 완료는 GPU 워커가 리스너로 알리고 서버가 루프에 넘겨 WS로 푸시한다(LOG D23).
- 서빙: FastAPI가 API·WS·`frontend/dist`를 같은 출처로 제공.

## 2. 기술 스택

| 구분 | 사용 기술 |
|---|---|
| 백엔드 | FastAPI + Uvicorn (Python 3.10) |
| 세션/작업 | `SessionManager` + `ThreadPoolExecutor(max_workers=1)` |
| LLM | Gemini REST(`generateContent`)를 `requests`로 직접 호출 + 서버 키 풀 로테이션 (`backend/llm.py`) |
| TTS | Coqui TTS 0.22.0 `xtts_v2` (저수준 `inference`, 화자 임베딩 캐시) |
| 토킹헤드 | SadTalker(직접 import, `full` 전처리) + ffmpeg H.264 재인코딩 |
| GPU | PyTorch 2.11 + CUDA 12.8 (`torch.load`/`torchaudio.load` 호환 패치) |
| 프론트 | React 18 + TypeScript + Vite 5 + Tailwind 3 + react-router 6 |
| STT | 브라우저 Web Speech API |

> 핀 고정: `numpy<2.0.0`, `transformers==4.36.2`, `scipy<1.13`, `opencv-python<4.9` (§8).

## 3. 백엔드 모듈 계약

### 3.1 `backend/config.py` — 구성값

| 이름 | 값 | 비고 |
|---|---|---|
| `BASE_DIR` / `REPO_ROOT` | `backend/` / repo 루트 | vendored·생성 자원은 `REPO_ROOT` 기준 |
| `OUTPUT_DIR` / `SESSION_DIR` | `output/` / `output/sessions/` | import 시 생성 |
| `SADTALKER_DIR` / `…_CHECKPOINT_DIR` / `…_RESULT_DIR` | `SadTalker/` / `SadTalker/checkpoints/` / `output/results/` | |
| `SADTALKER_PREPROCESS` | `"full"` | `mapping_00109` 체크포인트 |
| `FASTAPI_HOST` / `FASTAPI_PORT` | `"0.0.0.0"` / `8000` | |
| `GEMINI_API_KEYS` | `.env` `GEMINI_API_KEYS`(쉼표·공백·`;` 구분, 중복 제거) | `backend/.env`(gitignore), `python-dotenv`로 로드 |
| `GEMINI_MODEL` | env 또는 `"gemini-3.1-flash-lite"` | |
| `GEMINI_TIMEOUT_S` | env 또는 `30.0` | 키 1회 시도의 읽기 타임아웃(연결은 ≤10s) |
| `GEMINI_KEY_COOLDOWN_S` | env 또는 `60.0` | 429 받은 키의 최소 쿨다운 |
| `GEMINI_THINKING_BUDGET` | `0` | 추론 끔 |
| `LLM_TEMPERATURE` | `0.7` | 통화 응답(분석은 0.3) |
| `PERSONA_ANALYSIS_MAX_CHARS` | `6000` | 프론트 `MAX_CHAT_CHARS`와 동일 |
| `DIST_DIR` | `frontend/dist` | |
| `TTS_MODEL` / `TTS_LANGUAGE` | `…/xtts_v2` / `"ko"` | |
| `IDLE_VIDEO_COUNT` / `IDLE_DURATION_SEC` / `NOISE_AMPLITUDE` | `3` / `3.0` / `0.002` | |
| `SESSION_TTL_S` / `SESSION_CLEANUP_INTERVAL_S` | `3600` / `600` | 마지막 활동 기준 만료 / 검사 주기 (D23) |
| `MAX_PHOTO_BYTES` / `MAX_AUDIO_BYTES` | `15MB` / `30MB` | 업로드 상한 → 413 (D23) |
| `MAX_MESSAGE_CHARS` | `500` | `/api/message` 상한 → 400, 프론트 `maxLength` 동일 (D23) |

### 3.2 백엔드 모듈 (`pipeline.py` + 단계 모듈, LOG D23 분리)
| 모듈 | 책임 | torch import |
|---|---|---|
| `pipeline.py` | 한 턴 오케스트레이터 | 없음 |
| `llm.py` | Gemini 클라이언트·키 풀 (§4) | 없음 |
| `persona.py` | 대화 파싱·분석·통화 프롬프트 (§12) | 없음 |
| `tts.py` | XTTS v2 | 첫 `get_tts_model()` 때 |
| `avatar.py` | SadTalker·idle | 첫 사용 때 |
| `media.py` | ffmpeg | 없음 |
| `compat.py` | `torch.load(weights_only=False)`·`torchaudio.load`→soundfile 패치, `apply()` 1회 | `apply()` 때 |
```python
# pipeline.py
HISTORY_TURNS = 10;  STAGE_LLM, STAGE_TTS, STAGE_VIDEO = "llm", "tts", "video"
generate_response(persona_prompt, conversation_history) -> str   # history 마지막 = 이번 user 메시지, 최근 10개
run_turn(*, persona_prompt, history, ref_audio, source_image, out_dir, turn_id, on_stage=None) -> TurnResult
    # on_stage("llm", None) → generate_response → on_stage("tts", text) → synthesize_voice
    # → on_stage("video", text) → animate_avatar.  산출물 response_<turn_id>.wav/.mp4
TurnResult(response_text, audio_filename, video_filename)
# tts.py
get_tts_model() -> TTS | None        # compat.apply() 후 지연 import, cuda 우선 싱글턴
get_speaker_latents(path)            # 단일 항목 캐시, gpt_cond_len=30
synthesize_voice(text, speaker_wav, out) -> str   # temperature 0.3, repetition_penalty 10, top_k 30, top_p 0.85
class TTSError                       # 모델·화자 임베딩 준비 실패 (예전엔 None 반환 후 진행 → SadTalker 엉뚱한 오류)
# avatar.py
get_sadtalker_models() -> dict | None   # SadTalker 모듈 지연 import, size 256
animate_avatar(source_image, driven_audio, output_path=None) -> str  # still, pose_style 0, batch 1, enhancer None
    # 소스 3DMM 전처리 단일 항목 캐시 → media.transcode_to_h264(libx264·yuv420p·+faststart), 실패 시 원본 이동
generate_idle_videos(source_image, out_dir, count=3) -> list[str]   # 저진폭 노이즈 wav(seed=i*42)로 구동
class AvatarError;  class FaceNotFoundError(AvatarError)            # 얼굴 미검출 = 사용자 조치 필요
```

### 3.3 `backend/session_manager.py`
```python
Job(job_id, status="pending"→"processing"→"done"|"error", stage=None|"llm"|"tts"|"video",
    response_text, video_filename, audio_filename, error)          # .active = pending|processing
Session(session_id=uuid4.hex[:12], session_dir, persona, source_image="source.jpg",
        ref_audio="ref_audio.wav", idle_videos, conversation_history=[{role, content}], jobs,
        created_at, last_active, name, my_name, persona_fields, my_persona_fields, persona_analyzed)
SessionManager.create_session(photo, audio, chat_history, name="", my_name="")   # 블로킹(분석 LLM) — 스레드에서 호출
SessionManager.get_session(sid, touch=True)   # 조회 = 활동, last_active 갱신
SessionManager.submit_idle(sid) -> Future     # GPU 큐 (예전엔 기본 executor → 응답 작업과 SadTalker 동시 실행 위험)
SessionManager.submit_message(sid, text)      # history에 user 추가 → GPU 큐에 run_turn
SessionManager.set_job_listener(fn(sid, job)) # 단계 진입·완료·오류 때 GPU 워커 스레드에서 호출
SessionManager.discard_session(sid)           # idle 실패 시 즉시 삭제
SessionManager.cleanup_expired(ttl=SESSION_TTL_S)   # now - last_active > ttl 이고 활성 작업 없음
```
- 응답 텍스트는 `on_stage("tts")` 시점에 history에 넣는다(이후 TTS·영상이 실패해도 맥락 유지 — 기존 동작).
- `job.error`: `LLMError`·`TTSError`·`AvatarError`는 메시지 그대로, 그 밖의 예외는 고정 문구 + 서버 로그(`logger.exception`).

### 3.4 `backend/server.py` — HTTP/WS 계약

| 경로 | 요청 | 응답 |
|---|---|---|
| `POST /api/session` | multipart `photo`(≤15MB), `audio`(≤30MB), `chat_history`, `name?`, `my_name?` | `{session_id, persona_analyzed}` — 분석 + idle 생성 완료 후 응답. 413 크기 초과, 400 빈 파일, 422 얼굴 미검출, 503 SadTalker 불가 |
| `GET /api/idle/{sid}` | — | `{idle_videos: ["/media/<sid>/idle_0.mp4", …]}` |
| `POST /api/message` | JSON `{session_id, text}` (text ≤ 500자) | `{job_id}` (400 형식·빈 값·길이, 404 세션 없음) |
| `GET /api/status/{sid}/{job}` | — | `{status}` + done `video_url, audio_url, response_text` / error `error` |
| `GET /api/history/{sid}` | — | `{messages: [{role, content}]}` |
| `GET /media/{sid}/{file}` | sid `[0-9a-f]{12}`, file `[A-Za-z0-9_.-]+\.(mp4\|wav\|jpg)` (fullmatch) | mp4 / wav / jpg, 형식 위반·없음 404 |
| `WS /ws/{sid}` | 클라이언트 `ping`(30s) — 받을 때마다 세션 touch | `{type:"job_complete", job_id, status, video_url?, audio_url?, response_text?, error?}` |
| `GET /{path}` | — | dist 실제 파일 또는 `index.html`, 미빌드 시 503 |
- 오류 본문은 항상 `{error: "<사용자용 문구>"}`(프론트 `jsonOrThrow`가 그대로 토스트).
- `/api/session`: 업로드를 1MB씩 읽어 상한 초과 시 중단하고, 순수 ASGI 미들웨어가 `Content-Length > 사진+목소리+2MB`면 본문을 읽기 전에 413. 분석은 `run_in_threadpool`, idle은 `asyncio.wrap_future(manager.submit_idle(...))` — 이벤트 루프를 막지 않는다(실측: 세션 생성 42.7초 동안 다른 요청 84건 최대 34ms).
- 완료 푸시: lifespan이 루프를 잡고 `set_job_listener(_on_job_update)` — GPU 워커가 완료 메시지를 스냅샷으로 만들어 `run_coroutine_threadsafe`로 루프에 넘긴다(작업당 1초 폴링 모니터 폐지). lifespan이 `SESSION_CLEANUP_INTERVAL_S`마다 `cleanup_expired`를 스레드에서 돌린다.
- 로그: `logging.basicConfig(INFO)` — 앱 로거(`session_manager`·`llm`)의 INFO가 보인다.

## 4. LLM — Gemini 단일 + 서버 키 풀 로테이션 (`backend/llm.py`, LOG D22)

```
GeminiClient.generate(system, messages, json_mode=False, max_output_tokens=512, temperature, timeout)
  for key in pool.candidates():          # 현재(최근 성공) 키부터 링 순서, 쿨다운 중인 키는 뒤로
      POST {base}/models/{model}:generateContent   (헤더 x-goog-api-key — URL에 키 금지)
      200 → extract_text → pool.report_success(key) → 반환
      실패 분류(classify_http_error / 예외):
        429 rate_limit   → 쿨다운 max(retryDelay, GEMINI_KEY_COOLDOWN_S) → 다음 키
        timeout          → 쿨다운 10s → 다음 키
        5xx server / 망 network → 쿨다운 5s → 다음 키
        빈 응답 empty    → 쿨다운 2s → 다음 키
        401/403·API_KEY_INVALID auth → 키 비활성화 → 다음 키
        400 bad_request · 404 not_found · 안전 차단 blocked → 즉시 LLMError (다른 키도 같은 결과)
  모두 실패 → LLMError(마지막 분류의 사용자용 메시지, 키 전부 비활성이면 auth 메시지)
```
- 요청: `systemInstruction`(페르소나) + `contents`(최근 history 10개, user/model 매핑, 연속 같은 역할 병합, 선행 model 제거) + `generationConfig{temperature, maxOutputTokens, thinkingConfig.thinkingBudget=0, responseMimeType?}`.
- 응답: `thought=true` 파트 제외, `<think>` 흔적 제거, `promptFeedback.blockReason`·`finishReason=SAFETY` 등은 `blocked`.
- 풀은 스레드 안전(락) — GPU 워커(통화)와 요청 스레드(페르소나 분석)가 함께 쓴다. 프로세스 싱글턴 `get_client()`.
- 로그는 `gemini key #n <분류>`만 — 키·프롬프트·응답 금지. 사용자 메시지는 `_USER_MESSAGES`의 고정 문구.
- 해소된 한계: LangChain 템플릿의 `{}` 오해석, 현재 사용자 메시지의 프롬프트 중복(D21 §4 기록 → D22 수정).
- 테스트: `backend/tests/test_llm.py`(unittest, HTTP 목 — 로테이션·쿨다운·비활성·즉시 중단·파싱 12건).

## 5. 프론트엔드 모듈

### 5.1 디렉터리
```
frontend/src/
├── main.tsx · App.tsx · index.css
├── lib/ api.ts · ws.ts · speech.ts · chatFile.ts
├── hooks/ useJobRunner.ts · useVoiceInput.ts · useWebAudio.ts
├── components/ VideoStage.tsx · ChatLog.tsx · VoicePanel.tsx · TextInputBar.tsx · Toast.tsx
├── routes/ SetupPage.tsx · CallPage.tsx
└── types/ speech.d.ts
```

### 5.2 `lib/api.ts`
`createSession(FormData)`, `sendMessage(sid, text)`, `getStatus(sid, job)`, `getIdle(sid)`, `getHistory(sid)` — 오류 응답의 `{error}`를 Error 메시지로 던진다. FormData Content-Type 수동 지정 금지.

### 5.2b (D22에서 폐지) `lib/keyStore.ts`
사용자 키 입력(BYOK)을 없애면서 `keyStore.ts`·`KeyInput.tsx`·`lib/config.ts`를 삭제했다.

### 5.3 변환 원칙 (call.js → React)
| 원칙 | 구현 |
|---|---|
| DOM 조회·전역 버퍼 | `useRef`(렌더 비유발) |
| WS + keepalive | `lib/ws.ts` idempotent 핸들 + 단일 cleanup |
| AudioContext unlock | 전송·음성 진입 제스처 안에서 동기(useEffect 금지 — iOS) |
| 세션 ID / 종료 | `useParams()` / `navigate('/')` + cleanup |

### 5.4 CallPage 상태머신 (LOG D23 분해)
- `LOADING → IDLE ⇄ WAITING → PLAYING → IDLE` (음성: `LISTENING → WAITING → PLAYING → LISTENING`).
- `CallPage`는 화면 상태(status·loading·sending·messages·input)와 조각 연결만 맡는다:

| 조각 | 책임 |
|---|---|
| `components/VideoStage` (forwardRef) | 비디오 3개(idle-a/idle-b/response), idle blob objectURL 무작위 순환·`display` 토글 스왑. 핸들 `loadIdle(urls, signal)` · `playResponse(url, onReady)` · `endResponse()` |
| `hooks/useWebAudio` | 응답 음성 `decodeAudioData` 재생, AudioContext는 제스처 안 동기 unlock |
| `hooks/useJobRunner` | `submit`→`POST /api/message`→WS `job_complete`. `busy`는 전송부터 재생 종료 `finish()`까지(job_id 받기 전 구간 포함 — 이중 전송 창 제거). WS 미연결 1.5s 폴링, 연결 중에도 5s 안전 폴링(재연결 사이 유실 대비). job_id보다 먼저 온 완료 메시지는 보관 후 매칭(즉시 실패 경합) |
| `hooks/useVoiceInput` | §11 반-이중 루프·B1~B5, `resume()`은 응답 종료·작업 오류 뒤 음성 모드면 다시 청취 |
| `ChatLog` · `VoicePanel`(+`ModeToggle`·`InsecureContextNotice`) · `TextInputBar`(`maxLength=500`) | 표시 전용 |
- 응답 영상 muted + Web Audio, `canplay`에서 영상·소리 동시 시작. 콜백은 ref 미러(재연결·재생성 없음).

## 6. 배포 / 서버 / CORS
- 프로덕션은 FastAPI가 `frontend/dist`를 서빙(CORS 없음), 개발은 Vite proxy.
- 라우트 순서: `/api`·`/media`·`/ws` → `/assets` → SPA 폴백(`commonpath` 탈출 차단).
- 단일 인스턴스 전제(`_ws_connections`·`_sessions`·`max_workers=1` 프로세스 로컬). HTTPS는 키·음성의 전제(NFR-5).

## 7. 빌드 & 실행
```bash
cd frontend && npm install && npm run build     # tsc --noEmit + vite build
pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
pip install -r backend/requirements.txt
python backend/server.py                        # repo 루트에서, :8000
```
사전: CUDA GPU, ffmpeg(imageio-ffmpeg 번들 우선), `SadTalker/` + `checkpoints/`, XTTS v2(최초 다운로드), `backend/.env`에 `GEMINI_API_KEYS`(`backend/.env.example` 참고).

## 8. 의존성
- D22에서 LangChain 계열(`langchain`, `langchain-core`, `langchain-ollama`, `langchain-google-genai`)을 모두 뺐다 — LLM은 `requests` + `python-dotenv`만 쓴다.
- 핀: `numpy>=1.24.3,<2.0.0`, `networkx<3.0`, `scipy<1.13.0`, `transformers==4.36.2`, `opencv-python<4.9.0`, `scikit-image<0.22.0`. PyTorch는 CUDA 인덱스로 먼저 설치.

## 9. 보안
- 키는 `backend/.env`(gitignore)에만, `x-goog-api-key` 헤더로 전송, 로그엔 순번만(DR-3). 대화는 Google로 전송(DR-1).
- XSS: React 텍스트 렌더링. 로그: 키·대화·프롬프트 금지, 페르소나 로그는 bool/enum(DR-7).
- 입력 경계(D23): `/media` sid·파일명 fullmatch 검증, 업로드 15MB/30MB·본문 Content-Length 상한, 메시지 500자, `/api/message` 본문 타입 검증. 내부 예외 문자열은 사용자에게 보내지 않는다(고정 문구 + 서버 로그).
- 해소된 한계(D21 기록 → D23): `/media` 형식 미검증, 업로드 크기 무제한, `/api/session` 이벤트 루프 블로킹.

## 10. 테스트 전략
- 단위 테스트(unittest, GPU·네트워크 불필요): `.venv/Scripts/python.exe -m unittest discover -s backend/tests` — `test_llm.py`(키 풀 12), `test_persona.py`(파서·폴백 10), `test_server.py`(미디어 검증·업로드 제한·메시지 검증·얼굴 미검출·WS 푸시·만료 12). 서버 import가 torch를 끌어오지 않아 약 1초.
- 정적 게이트: `npm run build`, `python -m py_compile backend/*.py`. 변경마다 적대적 리뷰.
- live(GPU·브라우저 필요)는 `RUNBOOK.md` — 5a LLM 경로, 5b 모바일 재생, 5c 딥링크·WS, 6 음성, 6g 트리아지.

## 11. 음성 대화 모드 (방식 A — 브라우저 Web Speech API)

> 구현 LOG D16, 강건화 LOG D20. 인식 텍스트만 기존 `POST /api/message`로 보낸다(백엔드 변경 없음).

### 11.1 대화 루프
```
[듣기] 발화 → STT(interim 자막) → 침묵으로 자동 종료(continuous=false) → POST /api/message
  → LLM→TTS→SadTalker → 응답 재생 → 종료 시 자동 [듣기]   (half-duplex: 작업·재생 중 마이크 OFF)
```

### 11.2 STT 방식 — 결정 A (2026-06-10)
| 방식 | 장점 | 단점 |
|---|---|---|
| **A. 브라우저 Web Speech API** ✅ | 서버 부하·의존성 0, 저지연 | iOS 편차, 브라우저 엔진(Google) 경유, 온라인 필수 |
| B. 서버 Whisper — 미래 옵션 | 플랫폼 독립, 오프라인 | 추가 GPU 모델(`max_workers=1` 경합) |
| C. 클라우드 STT — 비채택 | 정확 | 추가 키·비용·외부 전송 |

### 11.3 구현 인터페이스
```ts
// lib/speech.ts
type SpeechSupport = 'ok' | 'insecure-context' | 'no-api';
getSpeechSupport(); isSpeechSupported();             // 생성자 존재 + window.isSecureContext
interface SpeechHandle { start(); stop(); abort(); isListening(); }   // idempotent
createRecognizer({ lang='ko-KR', interimResults=true, onResult(text,isFinal), onError(code), onEnd(),
                   onStart?(), onNoMatch?() })
// listening 은 onstart 로만 true(B1). 오류는 코드만 console.warn(NFR-3).
```
| CallPage 상수 | 값 | 의미 |
|---|---|---|
| `RELISTEN_MS` | 400 | 침묵 종료 후 재청취 지연 |
| `MAX_SILENT_CYCLES` | 8 | 연속 무발화 상한 → 텍스트 폴백 |
| `SILENT_HINT_CYCLES` | 3 | 마이크 점검 힌트(B4) |
| `START_WATCHDOG_MS` | 1000 | onstart 미도착 감지(B1) |
| `MAX_START_RETRIES` | 3 | 무성 시작 실패 재시도 상한 |
- 구현 위치: `hooks/useVoiceInput.ts`(D23에서 CallPage에서 분리, 상수·동작 동일). isFinal → `abort()` 후 `onFinal`(=CallPage `submitText`, 중복 POST 방지). `FATAL_SPEECH_ERRORS`(not-allowed·service-not-allowed·network·audio-capture·language-not-supported) → `fallbackToText` + 원인 안내(B2). `no-speech`/`aborted`는 onEnd 재청취에 위임.
- recognizer는 마운트 시 1회 생성, 콜백은 `speechCbRef` 위임, cleanup에서 `abort()`.

### 11.4 리스크 / 제약
- 보안 컨텍스트: 비보안 origin은 마이크 차단 → HTTPS·localhost만, 비보안이면 안내 문구.
- 온라인 의존: Chrome 인식은 Google 경유 → 오프라인에서 `network` 오류.
- 에코는 half-duplex, iOS 편차는 미지원 감지 폴백. 잔여: getUserMedia 프리플라이트(B4-ⓑ), 오프라인 STT(P3). 트리아지: `VOICE_TROUBLESHOOTING.md`, RUNBOOK §6g.

## 12. 페르소나 분석 계약 (대화 내역 → 통화 프롬프트)

> 구현 LOG D15. 상세: `PERSONA.md`.

### 12.0 설계 결정
- 분석은 `llm.get_client().generate(ANALYSIS_SYSTEM, [prompt], json_mode=True, max_output_tokens=4096, temperature=0.3, timeout=60)` — 키 풀 로테이션을 통화와 공유한다(D22).
- 분석 입력 컷은 서버 단일 출처(`PERSONA_ANALYSIS_MAX_CHARS=6000`), 서버가 항상 재슬라이스.
- `name`은 `Form("")` — 빈 값이면 분석 생략·정적 폴백(422 회귀 방지), 프론트가 필수 검증.

### 12.1 구성값
`PERSONA_ANALYSIS_MAX_CHARS = 6000` (§3.1).

### 12.2 심볼 (`persona.py`, D23에서 `pipeline.py`에서 분리)
```python
PERSONA_FIELDS   # summary, communication_style, speech_level, vocabulary_examples, sentence_style,
                 # emoji_symbol_usage, texting_habits, emotional_tendencies, what_they_value,
                 # how_they_seek_response, relationship_dynamics
ANALYSIS_SYSTEM  # JSON만 출력, <think>·코드블록 금지
parse_kakao_chat_tail(raw, max_chars) / build_persona_analysis_prompt(conv, name, my_name=None)
extract_json(text)   # <think> 제거 → 펜스 제거 → 문자열 인식 균형 {…} → 전체 파싱 → {"raw": …}
speech_summary(p) / analyze_persona(conv, name, my_name=None) / build_call_persona_prompt(a)
PersonaAnalysis(other_persona, my_persona, name, my_name, raw=None)
build_persona(chat_history)   # 정적 폴백
extract_other_fields(a)       # raw/dict 아님/핵심 필드 전무 → None
PersonaResult(prompt, fields, my_fields, analyzed) / resolve_persona(chat_history, name, my_name)
```

### 12.3 `resolve_persona` 계약 (`create_session`이 호출)
```python
cleaned = parse_kakao_chat_tail(chat_history, PERSONA_ANALYSIS_MAX_CHARS)
result = PersonaResult(prompt=build_persona(cleaned))       # 기본 = 정적 폴백
if cleaned and name:
    try:
        analysis = analyze_persona(cleaned, name, my_name or None)
        other = extract_other_fields(analysis)
    except Exception: return result                           # 어떤 예외도 세션 생성을 막지 않는다
    if other is not None: return PersonaResult(build_call_persona_prompt(analysis), other, analysis.my_persona, True)
return result
# create_session: logger.info("session %s persona analyzed=%s", …)   # bool만
```
- 카카오톡 머리말: 실제 PC export 첫 줄은 `"OOO 님과 카카오톡 대화"`(`assets/sample_chat.txt`) — D23 전까지 패턴이 `님과의`만 잡아 머리말이 하나도 걷히지 않았다 → `님과의?`(서버·프론트 `chatFile.ts` 동일).

### 12.4 `/api/session` 계약
§3.4 표. 응답에 페르소나 요약·어휘·대화 원문 미포함(DR-6/7).

### 12.5 프론트 계약
- `lib/chatFile.ts`: `MAX_CHAT_CHARS = 6000`, `parseKakaoChatTail(raw, max?)`.
- FormData: `photo`, `audio`, `chat_history`(제출 시 1회 정규화), `name`(필수), `my_name`(선택, 빈 값 생략). 파일은 `readAsText(file, 'utf-8')`.

### 12.6 프라이버시 체크리스트
대화 원문·persona_fields·raw는 in-memory만, `/api/history`는 messages만, 로그는 bool/enum만.
