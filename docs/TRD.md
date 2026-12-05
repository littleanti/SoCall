# TRD — SoCall 아키텍처 · 모듈 계약 · 구성값

> **현재 구현 기준 문서**다. 요구사항은 [`PRD.md`](./PRD.md), 변경 이력은 [`LOG.md`](./LOG.md).
> 최종 정정: 2026-12-05 (LOG D21). 절 번호(§1~§12)는 코드 주석이 참조하므로 **바꾸지 않는다**. 시그니처·구성값을 바꾸는 작업은 이 문서를 먼저 고친다(GR-1 ①).

## 1. 아키텍처 개요

```
┌──────────────── 브라우저 (모바일 React SPA, frontend/) ────────────────┐
│ main.tsx → App.tsx (헤더 + 라우트)                                      │
│   ├ routes/SetupPage.tsx  사진·음성·이름·대화 내역·[Gemini 키] → 세션    │
│   └ routes/CallPage.tsx   영상 상태머신 + 텍스트/음성 입력               │
│ lib/api.ts · lib/ws.ts · lib/speech.ts · lib/chatFile.ts · lib/keyStore │
└──────────────┬───────────────────────────────────────────────────────┘
               │ same-origin: REST(JSON/multipart) + WebSocket + /media
               ▼
┌──────────── FastAPI 단일 프로세스 (backend/, stateful, 단일 GPU) ───────┐
│ server.py       REST · /media · WS · React dist 서빙(SPA 폴백)          │
│ session_manager Session/Job in-memory, ThreadPoolExecutor(1)=GPU 큐     │
│ pipeline.py     generate_response(하이브리드 LLM) → synthesize_voice     │
│                 (XTTS v2) → animate_avatar(SadTalker) · 페르소나 분석    │
│ config.py       경로·모델·서버 구성값 단일 출처                          │
└──────┬───────────────────────────────┬────────────────────────────────┘
       │ HTTPS (세션에 키가 있을 때)     │ HTTP loopback (폴백)
       ▼                               ▼
 Gemini API (gemini-3.1-flash-lite)    로컬 Ollama (gemma4)
```
- 연산: TTS·SadTalker는 서버 GPU 전용, LLM도 서버 호출(한 턴 = 한 작업).
- 데이터: 세션·대화·키는 프로세스 메모리, 미디어는 `output/sessions/<sid>/`.
- 서빙: FastAPI가 API·WS·`frontend/dist`를 같은 출처로 제공.

## 2. 기술 스택

| 구분 | 사용 기술 |
|---|---|
| 백엔드 | FastAPI + Uvicorn (Python 3.10) |
| 세션/작업 | `SessionManager` + `ThreadPoolExecutor(max_workers=1)` |
| LLM | `langchain-google-genai`(기본) + `langchain-ollama`(폴백), `ChatPromptTemplate \| llm \| StrOutputParser` |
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
| `GEMINI_MODEL` | `"gemini-3.1-flash-lite"` | |
| `OLLAMA_MODEL` (= `LLM_MODEL`) | `"gemma4"` | |
| `LLM_TEMPERATURE` | `0.7` | |
| `GEMINI_THINKING_BUDGET` | `0` | gemini-* 에만 |
| `OLLAMA_BASE_URL` | `_resolve_ollama_base_url()` | 0.0.0.0/:: → 127.0.0.1, 기본 `http://127.0.0.1:11434` |
| `PERSONA_ANALYSIS_MAX_CHARS` | `6000` | 프론트 `MAX_CHAT_CHARS`와 동일 |
| `DIST_DIR` | `frontend/dist` | |
| `TTS_MODEL` / `TTS_LANGUAGE` | `…/xtts_v2` / `"ko"` | |
| `IDLE_VIDEO_COUNT` / `IDLE_DURATION_SEC` / `NOISE_AMPLITUDE` | `3` / `3.0` / `0.002` | |

### 3.2 `backend/pipeline.py`
```python
get_tts_model() -> TTS | None                       # cuda 우선 싱글턴
get_speaker_latents(path) -> (gpt_cond_latent, speaker_embedding)   # 단일 항목 캐시, gpt_cond_len=30
get_sadtalker_models() -> dict | None               # size 256
get_ollama_llm() / build_gemini_llm(api_key)        # Gemini는 호출마다 생성(키 교차유출 방지)
generate_response(user_text, persona_prompt, conversation_history=None, api_key=None) -> (text, provider)
synthesize_voice(text, speaker_wav, out) -> str | None   # temperature 0.3, repetition_penalty 10, top_k 30, top_p 0.85
generate_idle_videos(source_image, out_dir, count=3) -> list[str]   # 저진폭 노이즈 wav(seed=i*42)로 구동
animate_avatar(source_image, driven_audio, output_path=None) -> str # still, pose_style 0, batch 1, enhancer None
    # 소스 3DMM 전처리 단일 항목 캐시 → _transcode_to_h264(libx264·yuv420p·+faststart), 실패 시 원본 이동
class LLMError, AvatarError
# 페르소나 심볼은 §12
```

### 3.3 `backend/session_manager.py`
```python
Job(job_id, status="pending"→"processing"→"done"|"error", response_text, video_filename,
    audio_filename, error, llm_provider)
Session(session_id=uuid4.hex[:12], session_dir, persona, source_image="source.jpg",
        ref_audio="ref_audio.wav", idle_videos, conversation_history=[{role, content}], jobs,
        created_at, api_key(in-memory), name, my_name, persona_fields, my_persona_fields,
        persona_provider, persona_analyzed)
SessionManager.create_session(photo, audio, chat_history, api_key=None, name="", my_name="")
SessionManager.generate_idle(sid)          # 동기(server가 executor로 호출)
SessionManager.submit_message(sid, text)   # history에 user 추가 → GPU 큐에 _run_pipeline
SessionManager.cleanup_expired(ttl=3600)   # created_at 기준
```

### 3.4 `backend/server.py` — HTTP/WS 계약

| 경로 | 요청 | 응답 |
|---|---|---|
| `POST /api/session` | multipart `photo`, `audio`, `chat_history`, `name?`, `my_name?`, `api_key?` | `{session_id, persona_analyzed, persona_provider}` — 분석 + idle 생성 완료 후 응답 |
| `GET /api/idle/{sid}` | — | `{idle_videos: ["/media/<sid>/idle_0.mp4", …]}` |
| `POST /api/message` | JSON `{session_id, text}` | `{job_id}` (400 누락, 404 세션 없음) |
| `GET /api/status/{sid}/{job}` | — | `{status}` + done `video_url, audio_url, response_text, llm_provider?` / error `error` |
| `GET /api/history/{sid}` | — | `{messages: [{role, content}]}` |
| `GET /media/{sid}/{file}` | — | mp4 / wav |
| `WS /ws/{sid}` | 클라이언트 `ping` | `{type:"job_complete", job_id, status, video_url?, audio_url?, response_text?, llm_provider?, error?}` |
| `GET /{path}` | — | dist 실제 파일 또는 `index.html`, 미빌드 시 503 |
- 완료 푸시는 `_monitor_job`이 1초 간격으로 Job을 확인해 보낸다. lifespan이 600초마다 `cleanup_expired`.

## 4. LLM 하이브리드 라우팅
```
api_key 없음 → Ollama → (text, "ollama"), 실패 시 LLMError
api_key 있음 → Gemini → 성공 (text, "gemini")
              실패 → _classify_llm_error(auth|quota|timeout|server|network|unknown) → Ollama 폴백
              폴백 실패 → LLMError(분류만 포함)
```
- 메시지: `system(persona)` + 최근 history 10개 + `human({input})`.
- 알려진 한계: history가 템플릿 문자열로 들어가 대화 속 `{}`가 변수로 해석될 수 있고, history 마지막 항목(현재 사용자 메시지)이 `{input}`과 중복된다.

## 5. 프론트엔드 모듈

### 5.1 디렉터리
```
frontend/src/
├── main.tsx · App.tsx · index.css
├── lib/ api.ts · ws.ts · speech.ts · chatFile.ts · keyStore.ts · config.ts
├── components/ Toast.tsx · KeyInput.tsx
├── routes/ SetupPage.tsx · CallPage.tsx
└── types/ speech.d.ts
```

### 5.2 `lib/api.ts`
`createSession(FormData)`, `sendMessage(sid, text)`, `getStatus(sid, job)`, `getIdle(sid)`, `getHistory(sid)` — 오류 응답의 `{error}`를 Error 메시지로 던진다. FormData Content-Type 수동 지정 금지.

### 5.2b `lib/keyStore.ts`
`getApiKey()` / `setApiKey(key)` / `clearApiKey()` — localStorage `socall_gemini_key`(불가 시 메모리 폴백).

### 5.3 변환 원칙 (call.js → React)
| 원칙 | 구현 |
|---|---|
| DOM 조회·전역 버퍼 | `useRef`(렌더 비유발) |
| WS + keepalive | `lib/ws.ts` idempotent 핸들 + 단일 cleanup |
| AudioContext unlock | 전송·음성 진입 제스처 안에서 동기(useEffect 금지 — iOS) |
| 세션 ID / 종료 | `useParams()` / `navigate('/')` + cleanup |

### 5.4 CallPage 상태머신
- `LOADING → IDLE ⇄ WAITING → PLAYING → IDLE` (음성: `LISTENING → WAITING → PLAYING → LISTENING`).
- 비디오 3개(idle-a/idle-b/response), idle은 blob objectURL 무작위 순환·`display` 토글 스왑.
- 응답 영상 muted + Web Audio(`decodeAudioData`), `canplay`에서 동시 시작. 콜백은 ref 미러.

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
사전: CUDA GPU, ffmpeg(imageio-ffmpeg 번들 우선), `SadTalker/` + `checkpoints/`, XTTS v2(최초 다운로드), 폴백용 `ollama serve` + `gemma4`.

## 8. 의존성
- M0(2026-06-09) dry-run: `langchain-google-genai==4.2.4` 추가 시 numpy·transformers 핀 유지, `langchain-core 1.2.23→1.4.1` 호환 → 채택.
- 핀: `numpy>=1.24.3,<2.0.0`, `networkx<3.0`, `scipy<1.13.0`, `transformers==4.36.2`, `opencv-python<4.9.0`, `scikit-image<0.22.0`, `langchain-google-genai==4.2.4`, `langchain-core==1.4.1`. PyTorch는 CUDA 인덱스로 먼저 설치.

## 9. 보안
- 키는 in-memory `Session.api_key`만(DR-3), 브라우저는 localStorage 편의 보관. Gemini 사용 시 Google 전송(DR-1).
- XSS: React 텍스트 렌더링. 로그: 키·대화·프롬프트 금지, 페르소나 로그는 bool/enum(DR-7).
- 알려진 한계: `/media/{sid}/{file}` 형식 미검증, 업로드 크기 제한 없음, `/api/session`이 분석 LLM 호출을 이벤트 루프에서 동기 실행.

## 10. 테스트 전략
- 자동 테스트 없음. 정적 게이트: `npm run build`, `python -m py_compile backend/*.py`. 변경마다 적대적 리뷰.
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
- isFinal → `abort()` 후 `submitText`(중복 POST 방지). `FATAL_SPEECH_ERRORS`(not-allowed·service-not-allowed·network·audio-capture·language-not-supported) → `fallbackToText` + 원인 안내(B2). `no-speech`/`aborted`는 onEnd 재청취에 위임.
- recognizer는 마운트 시 1회 생성, 콜백은 `speechCbRef` 위임, cleanup에서 `abort()`.

### 11.4 리스크 / 제약
- 보안 컨텍스트: 비보안 origin은 마이크 차단 → HTTPS·localhost만, 비보안이면 안내 문구.
- 온라인 의존: Chrome 인식은 Google 경유 → 오프라인에서 `network` 오류.
- 에코는 half-duplex, iOS 편차는 미지원 감지 폴백. 잔여: getUserMedia 프리플라이트(B4-ⓑ), 오프라인 STT(P3). 트리아지: `VOICE_TROUBLESHOOTING.md`, RUNBOOK §6g.

## 12. 페르소나 분석 계약 (대화 내역 → 통화 프롬프트)

> 구현 LOG D15. 상세: `PERSONA.md`.

### 12.0 설계 결정
- 분석 실행기는 `generate_response` 재사용(라우팅·폴백 단일화). 분석 프롬프트는 `{input}` 값으로 바인딩되어 JSON 중괄호가 변수로 오인되지 않는다.
- 분석 입력 컷은 서버 단일 출처(`PERSONA_ANALYSIS_MAX_CHARS=6000`), 서버가 항상 재슬라이스.
- `name`은 `Form("")` — 빈 값이면 분석 생략·정적 폴백(422 회귀 방지), 프론트가 필수 검증.

### 12.1 구성값
`PERSONA_ANALYSIS_MAX_CHARS = 6000` (§3.1).

### 12.2 심볼 (`pipeline.py`)
```python
PERSONA_FIELDS   # summary, communication_style, speech_level, vocabulary_examples, sentence_style,
                 # emoji_symbol_usage, texting_habits, emotional_tendencies, what_they_value,
                 # how_they_seek_response, relationship_dynamics
ANALYSIS_SYSTEM  # JSON만 출력, <think>·코드블록 금지
parse_kakao_chat_tail(raw, max_chars) / build_persona_analysis_prompt(conv, name, my_name=None)
extract_json(text)   # <think> 제거 → 펜스 제거 → 문자열 인식 균형 {…} → 전체 파싱 → {"raw": …}
speech_summary(p) / analyze_persona(conv, name, my_name=None, api_key=None) / build_call_persona_prompt(a)
PersonaAnalysis(other_persona, my_persona, name, my_name, raw=None, provider=None)
build_persona(chat_history)   # 정적 폴백
```

### 12.3 `create_session` 본문 계약
```python
cleaned = parse_kakao_chat_tail(chat_history, PERSONA_ANALYSIS_MAX_CHARS)
persona = build_persona(cleaned)                       # 기본 = 정적 폴백
if cleaned and name:
    try:
        analysis = analyze_persona(cleaned, name, my_name or None, api_key)
        other = _extract_other_fields(analysis)        # raw/dict 아님/핵심 필드 전무 → None
        if other is not None: persona = build_call_persona_prompt(analysis); persona_analyzed = True
    except Exception: pass                             # 어떤 예외도 세션 생성을 막지 않는다
logger.info("session %s persona analyzed=%s provider=%s", …)   # bool/enum만
```

### 12.4 `/api/session` 계약
§3.4 표. 응답에 페르소나 요약·어휘·대화 원문 미포함(DR-6/7).

### 12.5 프론트 계약
- `lib/chatFile.ts`: `MAX_CHAT_CHARS = 6000`, `parseKakaoChatTail(raw, max?)`.
- FormData: `photo`, `audio`, `chat_history`(제출 시 1회 정규화), `name`(필수), `my_name`(선택, 빈 값 생략), `api_key`(선택). 파일은 `readAsText(file, 'utf-8')`.

### 12.6 프라이버시 체크리스트
api_key·대화 원문·persona_fields·raw는 in-memory만, `/api/history`는 messages만, 로그는 bool/enum만.
