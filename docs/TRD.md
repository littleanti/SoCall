# TRD — SoCall 아키텍처 · 모듈 계약 · 구성값

> **현재 구현 기준 문서**다. 요구사항은 [`PRD.md`](./PRD.md), 변경 이력은 [`LOG.md`](./LOG.md).
> 최종 정정: 2026-12-05 (LOG D23). 절 번호(§1~§12)는 코드 주석이 참조하므로 **바꾸지 않는다**. 시그니처·구성값을 바꾸는 작업은 이 문서를 먼저 고친다(GR-1 ①).

## 1. 아키텍처 개요

```
┌──────────────── 브라우저 (모바일 React SPA, frontend/) ────────────────┐
│ main.tsx → GuestProvider → App.tsx (게스트 게이트 + 라우트 6개, D26)     │
│   ├ routes/Welcome · Home(연락처) · NewContact(4단계) · Contact · Settings │
│   └ routes/CallPage.tsx   통화 화면 조립 (VideoStage·CallCaptions·Controls) │
│ hooks/ useGuest · useCallContact · useJobRunner · useVoiceInput · …     │
│ lib/api.ts · lib/ws.ts · lib/speech.ts · lib/chatFile.ts · fontScale    │
└──────────────┬───────────────────────────────────────────────────────┘
               │ same-origin: REST(JSON/multipart) + WebSocket + /media
               ▼
┌──────────── FastAPI 단일 프로세스 (backend/, stateful, 단일 GPU) ───────┐
│ server.py       REST · /media · WS 푸시 · 입력 검증 · 게스트 쿠키 · dist  │
│ session_manager 연락처 준비·통화 세션/Job, GPU 큐(1) + 리스너 · 만료      │
│ guest_store.py  게스트·연락처 디스크 저장(output/guests/) + 캐시 (D26)    │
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
- 데이터: 게스트·연락처(정리한 사진·목소리, 이름, 말투 분석 필드, 대기 영상)는 `output/guests/<gid>/`에 보관(30일 미사용 삭제), 통화 세션·대화·키는 프로세스 메모리, 응답 미디어는 `output/sessions/<sid>/`(TTL 1시간). 대화 원문은 디스크에 쓰지 않는다(§13, LOG D26).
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
| `TTS_SPEED` | env 또는 `1.0` | XTTS `speed` — 어르신용 감속은 청취 확인 후 (D25) |
| `SADTALKER_BATCH_SIZE` / `SADTALKER_ENHANCER` | env 또는 `2` / env 또는 `None`(`gfpgan`) | facerender 배치·화질 보정 (D25) |
| `WARMUP_ON_START` | env `SOCALL_WARMUP` ≠ `0` | 시작 시 GPU 큐에 모델 로딩(실측 34.5s) (D25) |
| `IDLE_VIDEO_COUNT` / `IDLE_DURATION_SEC` / `NOISE_AMPLITUDE` | `2` / `3.0` / `0.002` | idle 1개 = 3초 정방향 + 역방향 ≈ 5.9초 (D25, 예전 3개) |
| `MAX_SOURCE_SIDE` | `1024` | 저장 사진 긴 변·짝수 해상도 (D25) |
| `REF_AUDIO_SR` / `REF_AUDIO_MAX_S` / `REF_AUDIO_MIN_VOICED_S` / `REF_AUDIO_TOP_DB` | `22050` / `30` / `3` / `35` | 참조 음성 정규화 (D25) |
| `SESSION_TTL_S` / `SESSION_CLEANUP_INTERVAL_S` | `3600` / `600` | 마지막 활동 기준 만료 / 검사 주기 (D23) |
| `MAX_PHOTO_BYTES` / `MAX_AUDIO_BYTES` | `15MB` / `30MB` | 업로드 상한 → 413 (D23) |
| `MAX_MESSAGE_CHARS` | `500` | `/api/message` 상한 → 400, 프론트 `maxLength` 동일 (D23) |
| `GUEST_DIR` | `output/guests/` | 게스트·연락처 저장 루트, import 시 생성 (D26) |
| `GUEST_TTL_S` | `30일` | 게스트 마지막 활동 기준 삭제(쿠키 Max-Age도 같음, 조회 때 갱신) (D26) |
| `GUEST_COOKIE` | `"socall_guest"` | httpOnly·SameSite=Lax 쿠키 이름 (D26) |
| `MAX_CONTACTS_PER_GUEST` / `MAX_NAME_CHARS` | `20` / `30` | 연락처 상한 → 409, 이름 길이 → 400, 프론트 `maxLength` 동일 (D26) |

### 3.2 백엔드 모듈 (`pipeline.py` + 단계 모듈, LOG D23 분리)
| 모듈 | 책임 | torch import |
|---|---|---|
| `pipeline.py` | 한 턴 오케스트레이터 | 없음 |
| `llm.py` | Gemini 클라이언트·키 풀 (§4) | 없음 |
| `persona.py` | 대화 파싱·분석·통화 프롬프트 (§12) | 없음 |
| `tts.py` | XTTS v2 | 첫 `get_tts_model()` 때 |
| `avatar.py` | SadTalker·idle | 첫 사용 때 |
| `media.py` | 입력 정규화(PIL·ffmpeg·numpy)·재인코딩·팰린드롬 | 없음 |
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
get_speaker_latents(path)            # LRU(8), 키 (abspath, mtime), gpt_cond_len=30
normalize_tts_text(text) -> str      # think·마크다운·줄 앞 인용·이모지 제거, 1~2→1에서 2, ㅋㅋ/ㅎㅎ→하하, ㅇㅇ/ㄴㄴ/ㅇㅋ→응/아니/오케이,
                                     # ㅠㅠ·자모·~ 제거 (빈 결과 → "네.")
postprocess_tts_audio(wav, sr)       # 앞뒤 무음(앞 30ms·뒤 80ms 여유)·피크 −1dBFS·10ms 페이드
synthesize_voice(text, speaker_wav, out) -> str   # 정규화 → temperature 0.3, repetition_penalty 10, top_k 30, top_p 0.85,
                                                  # speed=TTS_SPEED → 후처리 → PCM_16
class TTSError                       # 모델·화자 임베딩 준비 실패 (예전엔 None 반환 후 진행 → SadTalker 엉뚱한 오류)
# avatar.py
get_sadtalker_models() -> dict | None   # SadTalker 모듈 지연 import, size 256
animate_avatar(source_image, driven_audio, output_path=None) -> str  # still, pose_style 0, batch SADTALKER_BATCH_SIZE,
    # enhancer SADTALKER_ENHANCER. 소스 3DMM LRU(8, 키 (경로, mtime), 파일은 세션 폴더 _3dmm/ — 지워졌으면 재계산)
    # → media.transcode_to_h264(짝수 scale·libx264 crf 20·yuv420p·+faststart), 실패 시 원본 이동
generate_idle_videos(source_image, out_dir, count, on_video=None) -> list[str]   # 노이즈 wav(seed=i*42) → idle_i_fwd.mp4
    # → media.make_palindrome_loop → idle_i.mp4 (실패 시 정방향만)
# media.py (LOG D25)
prepare_source_image(data, dst) -> (w, h)        # EXIF transpose·RGB(투명 → 흰 배경)·긴 변 ≤1024·짝수, JPEG 95
prepare_reference_audio(data, dst) -> seconds    # 세션 폴더 임시 파일(색인이 끝인 m4a 대비) → ffmpeg 앞 300s 디코드(mono 22050,
                                                 # highpass 80Hz) → 유성 구간(50ms 여유, 겹침 병합) → <3s 면 MediaInputError
                                                 # → ≤30s → 피크 −1dBFS → PCM_16. ffmpeg 부재·시간 초과는 예외 그대로(500)
voiced_intervals(y, top_db) / normalize_peak(y)  # numpy 제곱 누적합 RMS(프레임 2048/512) — librosa 미사용(numba import 비용)
make_palindrome_loop(src, dst) -> bool           # split → reverse·trim(첫 프레임) → concat, 무음
class MediaInputError(ValueError)                # 사용자 문구 → /api/session 400
class AvatarError;  class FaceNotFoundError(AvatarError)            # 얼굴 미검출 = 사용자 조치 필요
```

### 3.3 `backend/session_manager.py`

```python
Job(job_id=uuid4.hex[:8], status="pending"→"processing"→"done"|"error", stage=None|"llm"|"tts"|"video",
    response_text, video_filename, audio_filename, error, history_refs)   # .active = pending|processing
Session(session_id=uuid4.hex[:12], session_dir, persona, source_image, ref_audio,   # 사진·목소리·idle 은 연락처 폴더 경로
        guest_id, contact_id, contact_name, idle_videos, conversation_history=[{role, content}], jobs,
        state="preparing"|"ready"|"error", persona_done, persona_analyzed, idle_done, idle_total, error,
        created_at, last_active)
Session.state_payload() -> {state, persona_done, persona_analyzed, idle_done, idle_total, contact_name, error?}
SessionManager(store=GuestStore(GUEST_DIR), _gpu=ThreadPoolExecutor(1), _io=ThreadPoolExecutor(4))
SessionManager.create_contact(...) / start_call(gid, cid) / delete_contact / delete_guest / cleanup_guests / media_path   # §13.2 (D26)
    # (D26에서 폐지) create_session(photo, audio, chat_history, …) — 통화는 모두 연락처로 건다.
SessionManager.warmup()   # GPU 큐에 TTS·SadTalker 로딩 제출 (lifespan, WARMUP_ON_START) _prepare_persona(I/O 풀)·_prepare_idle(GPU 큐) 병렬 제출
SessionManager.get_session(sid, touch=True, owner=None)   # 조회 = 활동, last_active 갱신(락 안). owner 가 다르면 None(갱신도 안 함, D26)
SessionManager.submit_message(sid, text)      # state != ready → SessionNotReady. history에 user 추가 → GPU 큐에 run_turn
SessionManager.set_job_listener(fn(sid, job))         # 단계 진입·완료·오류 — GPU 워커 스레드에서 호출
SessionManager.set_session_listener(fn(sid, session)) # 분석 완료·idle k/N·ready·error — 워커 스레드에서 호출
SessionManager.cleanup_expired(ttl=SESSION_TTL_S)   # now - last_active > ttl, 준비 중·활성 작업 세션은 건너뜀
```
- 상태 전이(LOG D24 → D26 연락처로 이동): 연락처가 `persona_done` 이고 idle 파일이 다 있고 `idle_done >= idle_total`이면 `ready`. idle 생성 실패(`AvatarError` — 얼굴 미검출·SadTalker 불가)는 그 문구로, 그 밖의 예외는 고정 문구 + `logger.exception`으로 `error`. 준비 중 연락처에 건 세션은 연락처 진행을 그대로 비춘다(`_mirror_locked`). 실패 세션은 만료 정리 때 지우고, 실패 연락처는 다시 걸면 다시 준비한다. 분석 실패는 정적 페르소나를 유지할 뿐 상태를 막지 않는다(FR-35).
- 응답 텍스트는 `on_stage("tts")` 시점에 history에 넣는다. 작업이 어느 단계에서든 실패하면 그 작업이 넣은 dict(`job.history_refs`)만 **identity로** 지운다 — 큐에 줄 선 다른 턴의 메시지는 남는다(LOG D24, 예전엔 실패해도 남겨 두었다).
- `job.error`: `LLMError`·`TTSError`·`AvatarError`는 메시지 그대로, 그 밖의 예외는 고정 문구 + 서버 로그(`logger.exception`).

### 3.4 `backend/server.py` — HTTP/WS 계약
> 게스트·연락처 경로는 §13.3(LOG D26). 아래 세션 경로는 모두 **쿠키의 게스트가 세션을 만든 게스트일 때만** 응답한다 — 아니면 404(WS 4404).

| 경로 | 요청 | 응답 |
|---|---|---|
| (D26에서 폐지) `POST /api/session` | — | 1회성 업로드 통화 → `POST /api/contacts` + `POST /api/contacts/{cid}/call`(§13.3) |
| `GET /api/session/{sid}` | — | `state_payload()` — `{state, persona_done, persona_analyzed, idle_done, idle_total, contact_name, error?}` (404 "통화가 끝났거나 찾을 수 없어요.") |
| `GET /api/idle/{sid}` | — | `{idle_videos: ["/media/<sid>/idle_0.mp4", …]}` |
| `POST /api/message` | JSON `{session_id, text}` (text ≤ 500자) | `{job_id}` (400 형식·빈 값·길이, 404 세션 없음, 409 준비 중·준비 실패 — 문구 구분) |
| `GET /api/status/{sid}/{job}` | — | `{status, stage?, response_text?}` 진행 중 / done `video_url, audio_url, response_text` / error `error` |
| `GET /api/history/{sid}` | — | `{messages: [{role, content}]}` |
| `GET /media/{sid}/{file}` | sid `[0-9a-f]{12}`, file `idle_\d{1,2}.mp4 \| response_[0-9a-f]{8}.(mp4\|wav) \| source.jpg` (fullmatch) | mp4 / wav / jpg — `manager.media_path(session, file)`: idle·source는 연락처 폴더, response는 세션 폴더(D26). 그 밖(원본 `ref_audio.wav`·idle 무음 wav 포함)·없음·남의 세션 404 |
| `WS /ws/{sid}` | 클라이언트 `ping`(30s) — 받을 때마다 세션 touch. 없는 세션·형식 위반은 accept 후 **close 4404**(클라이언트 재연결 중지), 만료 때도 4404로 닫는다 | `{type:"session_state", …state_payload}` · `{type:"job_stage", job_id, stage, response_text?}`(tts부터 텍스트) · `{type:"job_complete", job_id, status, video_url?, audio_url?, response_text?, error?}` |
| `GET /{path}` | — | dist 실제 파일 또는 `index.html`, 미빌드 시 503 |
- 오류 본문은 항상 `{error: "<사용자용 문구>"}`(프론트 `jsonOrThrow`가 그대로 토스트).
- `POST /api/contacts`(D26 전 `/api/session`): 업로드를 1MB씩 읽어 상한 초과 시 중단한다. 순수 ASGI 미들웨어 `_UploadBodyLimit`가 `Content-Length > 사진+목소리+2MB`면 본문을 읽기 전에 413, Content-Length가 없으면(청크 전송) 받는 바이트를 세다가 넘는 순간 읽기를 끊고 앱 응답을 버린 뒤 413(LOG D24). 파일 저장은 `run_in_threadpool`, 준비는 매니저 백그라운드 — 이벤트 루프를 막지 않는다.
- 푸시: lifespan이 루프를 잡고 `set_job_listener(_on_job_update)`(단계 → `job_stage`, 끝 → `job_complete`)·`set_session_listener(_on_session_update)`(→ `session_state`). 워커 스레드가 메시지를 스냅샷으로 만들어 `run_coroutine_threadsafe`로 넘기고(루프가 닫혔으면 코루틴을 닫고 버림), `_broadcast`는 세션별 `asyncio.Lock`으로 보내는 순서를 지킨다. lifespan이 `SESSION_CLEANUP_INTERVAL_S`마다 `cleanup_expired`·`cleanup_guests`를 스레드에서 돌리고 만료 세션의 소켓을 4404로 닫는다. 연락처·게스트 삭제도 그 세션들의 소켓을 4404로 닫는다(`_close_sockets`, D26).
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
├── lib/ api.ts · ws.ts · speech.ts · chatFile.ts · fontScale.ts · format.ts
├── hooks/ useGuest.tsx · useCallContact.ts · useTwoStep.ts · useSessionSocket.ts · useSessionPrep.ts · useJobRunner.ts · useVoiceInput.ts · useWebAudio.ts
├── components/ PageHeader.tsx · ContactAvatar.tsx · icons.tsx · CallStatusScreen.tsx · VideoStage.tsx · CallCaptions.tsx · CallControls.tsx · HistorySheet.tsx · ChatLog.tsx · TextInputBar.tsx · Toast.tsx
├── routes/ WelcomePage.tsx · HomePage.tsx · NewContactPage.tsx · ContactPage.tsx · SettingsPage.tsx · CallPage.tsx
└── types/ speech.d.ts
```
- 게스트 게이트(`App.tsx`): `useGuest().status` — `loading`(스플래시) · `offline`("다시 시도") · `none`(→ `/welcome`) · `guest`(`/welcome`이면 → `/`). 다른 요청이 401을 받으면 `markGone()`으로 `none`(→ 시작 화면).
- 키보드(D28): `index.html` viewport `interactive-widget=resizes-content` — Android Chrome에서 가상 키보드가 열리면 레이아웃 높이(`dvh`)가 줄어 통화 화면 입력창·마법사 하단 고정 버튼이 키보드 위에 남는다. iOS Safari는 무시(화면을 밀어 올림), 데스크톱은 영향 없음.
- 글자 크기(`lib/fontScale.ts`): `<html>` font-size 100·112.5·125%(rem 기반 Tailwind 전체가 함께 커짐), `localStorage socall.fontScale`, `main.tsx`가 첫 렌더 전에 적용.
- 2단계 확인(`hooks/useTwoStep`): 첫 탭은 "한 번 더 누르면 …", 3초 안에 다시 누르면 실행 — 연락처 삭제·모두 지우기(통화 종료는 CallPage 자체 구현).
- 준비 진행: 홈·프로필은 준비 중 연락처가 있으면 3초 폴링, 통화 화면은 §5.4.

### 5.2 `lib/api.ts`
게스트·연락처 `getGuest`·`createGuest`·`deleteGuest`·`listContacts`·`getContact`·`createContact(FormData)`·`deleteContact`·`callContact(cid) -> {session_id, state}`·`contactPhotoUrl(cid)`(D26, 쿠키는 same-origin이라 fetch가 싣는다), `getSession(sid) -> SessionState`(`contact_name` 포함), `sendMessage(sid, text)`, `getStatus(sid, job)`(`stage` 포함), `getIdle(sid)`, `getHistory(sid)` — 오류 응답의 `{error}`를 `ApiError(message, status)`로 던진다(404 → 만료 화면 판단, LOG D24). FormData Content-Type 수동 지정 금지. (D26에서 `createSession` 폐지) `lib/ws.ts`의 `connect(sid, onMessage(ServerMessage), onNotFound?)`는 `session_state`·`job_stage`·`job_complete` 유니언을 넘기고, close 코드 4404면 재연결하지 않고 `onNotFound`를 부른다(→ 만료 화면). `useJobRunner` 폴링도 404면 작업을 실패로 끝낸다(서버 재시작 대비).

### 5.2b (D22에서 폐지) `lib/keyStore.ts`
사용자 키 입력(BYOK)을 없애면서 `keyStore.ts`·`KeyInput.tsx`·`lib/config.ts`를 삭제했다.

### 5.3 변환 원칙 (call.js → React)
| 원칙 | 구현 |
|---|---|
| DOM 조회·전역 버퍼 | `useRef`(렌더 비유발) |
| WS + keepalive | `lib/ws.ts` idempotent 핸들 + 단일 cleanup |
| AudioContext unlock | 전송·음성 진입 제스처 안에서 동기(useEffect 금지 — iOS) |
| 세션 ID / 종료 | `useParams()` / `navigate('/')` + cleanup |

### 5.4 CallPage 상태머신 (LOG D23 분해, D24 준비·단계·재전송)
- 준비: `useSessionPrep` phase `loading → preparing → ready | error | missing`. ready 전에는 `CallStatusScreen`("○○에게 전화 거는 중...", 사진은 세션 존재가 확인된 preparing·error에서만 요청, 펄스·"얼굴을 준비하고 있어요 (k/N)"·경과 초, 기다리는 동안 빨간 "끊기"(준비는 연락처에서 계속), 끝 상태면 "홈으로" — D26). 상태는 GET + 2s 폴링(WS가 붙기 전 전이를 놓치지 않게)과 WS `session_state`를 함께 받고, 끝난 phase는 덮어쓰지 않는다. 404 → missing("통화가 끝났어요").
- 통화: `IDLE ⇄ WAITING(llm → tts → video 문구) → PLAYING → IDLE` (음성: `LISTENING → WAITING → PLAYING → LISTENING`). tts 단계에서 응답 말풍선을 먼저 띄우고, 실패하면 그 말풍선을 지우고 사용자 말풍선을 `failed`로 표시("↻ 다시 보내기" — 같은 말풍선으로 재전송), 상태 문구는 2.5초 뒤 음성 재청취가 덮는다. 통화 종료는 2단계(3초).
- 화면(D28 — 영상통화형): 영상이 화면 전체(`absolute inset-0`, 검은 바탕 위 `max-w-lg`), 위 오버레이(이름·통화 시간·상태·자막 끄기/켜기 `localStorage socall.captions`) 바로 아래에 마지막 대화 자막 `CallCaptions`(입을 가리지 않게 위, 높이 560px 이하면 응답 1줄·내 말 줄 생략, 응답을 누르면 대화 기록), 아래 오버레이(종료 확인 띠 → 글자 모드에서만 `TextInputBar` → 버튼 줄 `CallControls`)를 겹친다. "글자"는 `flushSync`로 입력창을 그린 뒤 같은 클릭 안에서 `focus()`(iOS), 휴대폰은 보낸 뒤 `blur()`. 버튼 줄은 높이 500px 이하에서 48px·라벨 숨김. 토스트는 `--toast-bottom`(아래 오버레이 높이 + 8px)로 버튼 위에, `HistorySheet`는 네이티브 `<dialog>.showModal()`. 지난 대화는 `HistorySheet`(하단 시트 70%). `VideoStage`는 보이는 비율 min(화면비/영상비, 영상비/화면비)이 0.6 미만이면(`cover`로 40% 넘게 잘림) `contain`으로 바꾸고(ResizeObserver·`loadedmetadata`), 응답 대기 3-dot 전체 오버레이는 없앤다. viewport `interactive-widget=resizes-content`.
- 화면(D26): 전체 높이(`h-dvh`, 전역 헤더 없음), 상단 바에 상대 이름(`contact_name`)·통화 시간(`clock`, ready 순간부터). 끝내면 `navigate('/')` + 토스트 "통화를 마쳤어요 · m분 s초"(연결된 통화만).
- `App.tsx`는 `<CallPage key={sessionId}/>`로 세션이 바뀌면 다시 마운트한다(이전 세션의 idle·대화가 섞이지 않게).
- `CallPage`는 화면 상태(status·loading·sending·messages·input)와 조각 연결만 맡는다:

| 조각 | 책임 |
|---|---|
| `hooks/useSessionSocket` | 세션 WS 1개 소유 — 메시지를 prep·jobs의 `handleMessage`로 분배 |
| `components/VideoStage` (forwardRef) | 비디오 3개(idle-a/idle-b/response), idle blob objectURL 무작위 순환, opacity 300ms 크로스페이드. 핸들 `loadIdle(urls, signal)`(기존 blob 먼저 해제) · `playResponse(url, onReady)` · `endResponse()`, 응답 영상 오류 → `onResponseError`(멈춤 대신 idle 복귀) |
| `hooks/useWebAudio` | 응답 음성 `decodeAudioData` 재생, AudioContext는 제스처 안 동기 unlock |
| `hooks/useJobRunner` | `submit`→`POST /api/message`→WS `job_stage`(중복 단계 무시)·`job_complete`. `busy`는 전송부터 재생 종료 `finish()`까지(job_id 받기 전 구간 포함 — 이중 전송 창 제거). WS 미연결 1.5s 폴링, 연결 중에도 5s 안전 폴링(재연결 사이 유실 대비). job_id보다 먼저 온 완료 메시지는 보관 후 매칭(즉시 실패 경합) |
| `hooks/useVoiceInput` | §11 반-이중 루프·B1~B5, `resume()`은 응답 종료·작업 오류 뒤 음성 모드면(음소거가 아니면) 다시 청취, `mute()`·`unmute()`(D29) |
| `CallCaptions`(`lastExchange`) · `CallControls`(+`InsecureContextNotice`) · `HistorySheet`(+`ChatLog`) · `TextInputBar`(forwardRef, `maxLength=500`) | 표시 전용 (D28, `VoicePanel`·`ModeToggle` 삭제) |
- 응답 영상 muted + Web Audio. 음성은 `useWebAudio.loadAudio`(15s 제한)로 디코드하는 동안 영상도 병렬로 로딩하고(`playResponse(url, onReady, gate)`), 둘 다 준비되면 `play()` → `playing` 이벤트에서 `playBuffer`로 시작한다(LOG D25 — 예전엔 `canplay` 뒤에야 fetch·디코드를 시작해 소리가 늦었다). 대기 중 `canplay`·`playing` 리스너는 턴이 끝나거나 실패하면 떼어 낸다. 콜백은 ref 미러(재연결·재생성 없음).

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
- 입력 경계(D23·D24): `/media` sid·파일명 fullmatch **화이트리스트**(클라이언트용 idle mp4·응답 mp4/wav·source.jpg만 — 원본 목소리 `ref_audio.wav`는 서빙하지 않음), 업로드 15MB/30MB·본문 상한(Content-Length + 청크 바이트 계수), 메시지 500자, `/api/message` 본문 타입 검증, WS sid 형식·존재 검증(4404). 내부 예외 문자열은 사용자에게 보내지 않는다(고정 문구 + 서버 로그).
- 해소된 한계(D21 기록 → D23): `/media` 형식 미검증, 업로드 크기 무제한, `/api/session` 이벤트 루프 블로킹.
- 게스트 계정(D26): 쿠키 `socall_guest` = 서버가 만든 32hex 무작위 id(`secrets`), `HttpOnly`(스크립트에서 못 읽음)·`SameSite=Lax`·`Path=/`·`Max-Age=30일`, https면 `Secure`. id 형식(`[0-9a-f]{32}`·연락처 `[0-9a-f]{12}`)을 먼저 확인한 뒤에만 경로를 만든다(경로 조작 차단). 모든 연락처·세션·미디어·WS는 쿠키 게스트 기준으로만 찾는다 — 남의 것은 "없음"(404/4404)으로 답해 존재도 드러내지 않는다.
- CSRF: 쿠키 인증이지만 `SameSite=Lax`라 다른 사이트의 POST·DELETE(폼·fetch)에는 쿠키가 실리지 않는다. 다만 쿠키 없이 온 교차 사이트 POST의 **응답** `Set-Cookie`는 저장되므로(최상위 이동) 다른 사이트의 자동 제출 폼이 `POST /api/guest`로 게스트 쿠키를 새 게스트로 덮어써 연락처를 잃게 할 수 있었다(독립 리뷰 HIGH) → 순수 ASGI `_SameOriginWrites`(가장 바깥)가 `/api/*`의 POST·PUT·PATCH·DELETE를 본문을 읽기 전에 거른다: `Sec-Fetch-Site`가 있으면 `same-origin`·`none`만, 없으면 `Origin` netloc = `Host`만(`null` 거부), 둘 다 없으면(curl·테스트) 통과 → 403. GET은 읽기 전용(게스트 만료 갱신만). WS는 `SameSite=Lax`라 교차 사이트 핸드셰이크에 쿠키가 실리지 않고 sid도 무작위. 남은 위험 — 같은 사이트(서브도메인) 공격자, 오래된 브라우저는 범위 밖(단일 인스턴스 신뢰 모델, PRD R11).
- `Secure` 쿠키: 요청 scheme이 https일 때만 붙인다. TLS를 끝내는 프록시 뒤에서는 uvicorn이 `X-Forwarded-Proto`를 믿어야 한다 — 기본값 `proxy_headers=True`·`forwarded_allow_ips=127.0.0.1`이라 같은 호스트 프록시는 그대로, 다른 호스트면 `FORWARDED_ALLOW_IPS` 설정 필요. 같은 이유로 `Host`를 바꾸는 프록시 뒤에서는 `Sec-Fetch-Site`를 보내지 않는 오래된 브라우저의 쓰기 요청이 `Origin`≠`Host`로 403이 될 수 있다(프록시가 `Host`를 보존해야 한다).
- 남용: 게스트 생성은 누구나 가능 → 연락처 20명·업로드 상한·30일 만료로 디스크 사용을 묶는다. 공개 배포 시 생성 속도 제한 필요(PRD R11).

## 10. 테스트 전략
- 단위 테스트(unittest, GPU·네트워크 불필요): `.venv/Scripts/python.exe -m unittest discover -s backend/tests` — `test_llm.py`(키 풀 12), `test_persona.py`(파서·폴백 10), `test_media.py`(사진 정규화·무음 검출·참조 음성·m4a(색인 끝 포함)·겹침 병합·팰린드롬 16), `test_tts.py`(텍스트 정규화·후처리 4), `test_guest_store.py`(저장 왕복·ID 형식·디스크에 프롬프트/대화 없음·이름만 프롬프트·재시작 정규화·한도/정렬·남의 게스트 차단·삭제 후 늦은 저장 차단·지워진 게스트에 연락처 거부·rmtree 락 밖·고아 정리·만료 11), `test_server.py`(미디어 화이트리스트·게스트 API/쿠키·업로드 제한(청크 포함)·WS 4404(남의 세션 포함)·연락처 → 첫 통화 비춤 → 다시 걸기 즉시 ready(idle 1회)·대화 없는 연락처·한도/입력 오류·남의 게스트 404·실패 연락처 재준비·삭제 시 세션 정리·메시지 검증·`job_stage` 순서·실패 롤백·만료(소유·게스트 만료)·교차 사이트 쓰기 403·빈 owner·삭제 경합(걸기·업로드)·SadTalker 문구 비노출·파일 없는 성공 → error 34) — 합계 87(D26, 리뷰 반영 후). 서버 import가 torch를 끌어오지 않아 약 1초.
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
| `START_WATCHDOG_MS` / `MAX_PROMPT_WAITS` | 2500 / 24 | onstart 미도착 감지(B1). 울릴 때 마이크 권한(`micPermission`)이 `prompt`면 재시도 없이 대기(최대 약 60초), `denied`면 권한 안내 폴백, 그 밖엔 abort+재시도(D27, 예전 1000 — 휴대폰 권한 팝업·느린 시작에서 실패) |
| `MAX_START_RETRIES` | 3 | 무성 시작 실패 재시도 상한 |
- 음소거(D29): `VoiceInput.muted`·`mute()`·`unmute()` — 음성 모드 안에서만. `mutedRef`가 `startListening`·워치독·`onSpeechStart/Result/End`를 막고 `resume()`은 음소거면 상태 문구만 바꾼다. `setMode`(글자·폴백·음성 재진입)가 음소거를 푼다. CallPage는 처리한 마이크 탭 뒤 0.8초(`VOICE_DOUBLE_TAP_MS`) 안의 탭을 무시하고(진입·음소거·해제), 오류 뒤 자동 재청취 예약을 취소한다. 시작 대기 중(권한 팝업) 음소거는 abort하지 않는다. 상태 `MUTED_STATUS`="마이크를 껐어요", 자막 자리 "음소거를 다시 누르면 들어요". `enableText`는 작업 중이면 상태 문구를 덮지 않는다.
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

### 12.3 `resolve_persona` 계약 (연락처 준비 `_prepare_persona`가 호출, D26)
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
# _prepare_persona: 대화가 비면 호출하지 않는다(→ Contact.prompt() 이름만 기본 프롬프트). logger.info("contact %s persona analyzed=%s", …)   # bool만
```
- 카카오톡 머리말: 실제 PC export 첫 줄은 `"OOO 님과 카카오톡 대화"`(`assets/sample_chat.txt`) — D23 전까지 패턴이 `님과의`만 잡아 머리말이 하나도 걷히지 않았다 → `님과의?`(서버·프론트 `chatFile.ts` 동일).

### 12.4 연락처 계약 (D26 전 `/api/session`)
§13.3 표. 응답에 페르소나 요약·어휘·대화 원문 미포함(DR-6/7). 디스크 `contact.json`에는 분석 필드(`persona_fields`)만 — 대화 원문·정적 폴백 프롬프트는 메모리(`Contact.runtime_prompt`)에만.

### 12.5 프론트 계약
- `lib/chatFile.ts`: `MAX_CHAT_CHARS = 6000`, `parseKakaoChatTail(raw, max?)`.
- FormData(`NewContactPage`): `photo`, `audio`, `chat_history`(선택 — 제출 시 1회 정규화, 비면 생략), `name`(필수, ≤30자), `my_name`(선택, 빈 값 생략). 파일은 `readAsText(file, 'utf-8')`.

### 12.6 프라이버시 체크리스트
대화 원문·raw·정적 폴백 프롬프트는 in-memory만, `persona_fields`는 게스트 폴더 `contact.json`에만(응답 미포함), `/api/history`는 messages만, 로그는 bool/enum만.

## 13. 게스트 계정 · 연락처 (LOG D26)

> 요구사항 PRD §4.9, 화면 `WIREFRAMES.md`. 실측: 첫 통화(연락처 저장 → 대기 영상 2개 준비 끝) 약 25초, 준비된 연락처 다시 걸기는 📞 탭 → 통화 화면 0.04초 · 대기 영상 재생 0.06초(2026-12-05, 로컬 GPU).

### 13.1 저장 구조
```
output/guests/<gid: 32 hex>/
  guest.json                         {id, created_at, last_active}
  contacts/<cid: 12 hex>/
    contact.json                     {id, name, my_name, created_at, last_called_at, call_count,
                                      persona_done, persona_analyzed, persona_fields|null,
                                      state: preparing|ready|error, error}   (idle_total 은 저장 안 함 — 읽을 때 IDLE_VIDEO_COUNT)
    source.jpg · ref_audio.wav       정규화본 (D25 prepare_*)
    idle_0.mp4 · idle_1.mp4 · _3dmm/  한 번 만든 대기 영상·3DMM 캐시 (idle_N.wav 무음은 서빙 안 함)
output/sessions/<sid>/               통화별 응답 wav/mp4 (TTL 1시간, 지금과 같음)
```
- 대화 원문과 원문이 든 정적 폴백 프롬프트는 디스크에 쓰지 않는다 — 연락처 객체의 메모리 필드로만 두어 서버가 살아 있는 동안의 통화에 쓴다. 재시작 뒤에는 저장된 분석 필드로 프롬프트를 다시 만들고, 분석이 없으면 이름만 넣은 기본 프롬프트를 쓴다.
- 서버 재시작 시(`_normalize_loaded`) `state=preparing`으로 남은 연락처는 대기 영상이 다 있으면 `ready`, 아니면 `error`("준비가 중단됐어요. 다시 걸면 다시 준비해요."). `ready`인데 대기 영상이 모자라면(파일 삭제·`IDLE_VIDEO_COUNT` 증가) `error`. 다시 걸면 대기 영상을 다시 만든다. 불러온 연락처는 `persona_done=True`(말투는 저장된 필드 또는 기본 프롬프트).
- 쓰기는 원자적(`mkstemp` + `os.replace`). 게스트 `last_active`는 메모리에서 갱신하고 디스크에는 10분(`GUEST_TOUCH_PERSIST_S`)마다만 쓴다.
- 삭제는 락 안에서 폴더를 `<root>/.trash-<hex>`로 옮기기만 하고(`_detach_locked`) `rmtree`는 락 밖에서 — 이벤트 루프에서 부르는 `get_guest`가 디스크 삭제를 기다리지 않게(독립 리뷰). `sweep_orphans`(게스트 정리 주기)가 남은 `.trash-*`와 `guest.json`이 **없는** 게스트 폴더(1시간 유예, `ORPHAN_GRACE_S` — 잠깐 못 읽는 경우는 지우지 않음)를 치운다.
- 삭제 경합(독립 리뷰): `new_contact`는 지워진 게스트면 `GuestNotFound`(→ 401), `create_contact`는 미디어를 쓴 뒤 락 안에서 `deleted`를 다시 보고 준비를 시작하지 않는다. `start_call`은 락 안에서 `deleted`면 `ContactNotFound` — 삭제가 `deleted` 표시 뒤 같은 락으로 세션을 정리하므로 빠짐없이 걸러진다. idle 생성이 성공했는데 파일이 모자라면 `error`(preparing에 갇히지 않게). SadTalker 오류 문구(경로·로그 포함)는 화면·디스크에 싣지 않고 고정 문구 — 얼굴 미검출(`FaceNotFoundError`)만 그 안내 문구.

### 13.2 모듈
```python
# guest_store.py — 디스크 + 메모리 캐시, 락 하나. GPU·LLM 무의존
GuestStore(root).create_guest() / get_guest(gid) / touch_guest(guest) / delete_guest(gid) -> [Contact]
               .guest_ids() / expired_guest_ids(ttl, now)
               .list_contacts(gid) / new_contact(guest, name, my_name)  # 20명 초과 → ContactLimitError, 지워진 게스트 → GuestNotFound
               .get_contact(gid, cid) / save_contact(contact)  # deleted 면 쓰지 않음
               .delete_contact(gid, cid) / discard_contact(contact) / purge_deleted(contact) / sweep_orphans(now)
Contact(id, guest_id, dir, name, my_name, created_at, last_called_at, call_count, state, error,
        persona_done, persona_analyzed, persona_fields, idle_done, idle_total, runtime_prompt*, deleted*)   # * 메모리 전용
Contact.prompt() -> str          # runtime_prompt(이번 실행의 분석·정적 폴백) > 저장된 분석 필드(build_contact_prompt) > 이름만 넣은 기본 프롬프트
Contact.public() -> dict          # 응답용 — 분석 필드·프롬프트 미포함
# session_manager.py
SessionManager.create_contact(guest, photo, audio, chat, name, my_name) -> Contact   # 정규화 저장 → 분석(I/O) ∥ idle(GPU)
SessionManager.start_call(gid, cid) -> Session    # 준비된 연락처면 ready 세션, 준비 중이면 연락처 진행을 비춤, 실패면 idle 재준비(락 안에서 원자적). call_count·last_called_at 갱신. 없으면 ContactNotFound
SessionManager.delete_contact(gid, cid) / delete_guest(gid) -> 닫을 세션 id 목록
SessionManager.cleanup_guests(ttl) -> 지운 게스트 id   # 살아 있는 세션이 있으면 건너뜀
SessionManager.media_path(session, filename) -> str | None  # idle·source → 연락처 폴더, response → 세션 폴더
# 락 순서: SessionManager._lock → GuestStore._lock (반대 방향 금지). 연락처 필드 변경·저장은 매니저 락 안에서.
# 삭제: Contact.deleted 표시 → 늦게 끝난 준비 작업의 저장을 건너뛰고, _prepare_idle 끝에 purge_deleted 로 SadTalker 가 다시 만든 폴더를 치운다.
```

### 13.3 HTTP 계약
| 경로 | 요청 | 응답 |
|---|---|---|
| `POST /api/guest` | — | `{guest: {created_at, contact_count}}` + `Set-Cookie: socall_guest=<gid>; HttpOnly; SameSite=Lax; Path=/; Max-Age=30일` (이미 유효한 쿠키면 그 게스트 — 두 번 눌러도 하나) |
| `GET /api/guest` | 쿠키 | `{created_at, contact_count}` (쿠키 갱신) / 401 |
| `DELETE /api/guest` | 쿠키 | 연락처·세션 전부 삭제(소켓 4404) + 쿠키 제거 |
| `GET /api/contacts` | 쿠키 | `{contacts: [public]}` 최근 통화 순 |
| `POST /api/contacts` | multipart `photo`(≤15MB), `audio`(≤30MB), `chat_history?`, `name`(≤30자), `my_name?` | `{contact}` 즉시(`state=preparing`) — 400 이름 없음·길이·빈 파일·사진 아님·목소리 디코드 불가·말소리 3초 미만, 409 20명 초과, 413 크기 |
| `GET/DELETE /api/contacts/{cid}` | 쿠키 | `{contact}` / 삭제(연결 세션 소켓 4404) — 남의 연락처·없음 404 |
| `GET /api/contacts/{cid}/photo` | 쿠키 | image/jpeg (`Cache-Control: private`) |
| `POST /api/contacts/{cid}/call` | 쿠키 | `{session_id, state}` |
- 세션 경로(`/api/session/{sid}`·`/api/idle`·`/api/history`·`/api/status`·`/api/message`·`/media`·`/ws`)는 세션의 게스트와 쿠키가 같을 때만 — 다르면 404 / WS 4404.
- 게스트가 필요한 경로에 쿠키가 없거나 지워진 게스트면 401("게스트 계정이 없어요. 처음 화면에서 다시 시작해 주세요.") → 프론트가 시작 화면으로 보낸다.
- `public` 연락처: `{id, name, my_name, state, persona_done, persona_analyzed, idle_done, idle_total, error?, created_at, last_called_at, call_count}`.
