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
│ pipeline.py     run_turn: llm → 문장 조각마다 tts → avatar (D30)          │
│ llm.py          Gemini REST 클라이언트 + GeminiKeyPool(로테이션)         │
│ persona.py      대화 파싱 · 페르소나 분석 · 통화 프롬프트 (torch 무의존)   │
│ tts.py · avatar.py · media.py · compat.py   XTTS v2 · SadTalker · ffmpeg │
│ render.py       SadTalker 고속 렌더(fp16·GPU 붙여넣기·1회 인코딩, D30)    │
│ config.py       구성값 단일 출처 (+ backend/.env: GEMINI_API_KEYS)       │
└──────────────┬───────────────────────────────────────────────────────┘
               │ HTTPS, x-goog-api-key = 키 풀의 현재 키 (실패 시 다음 키)
               ▼
 Gemini API generateContent (gemini-3.1-flash-lite)
```
- 연산: TTS·SadTalker는 서버 GPU 전용, LLM도 서버 호출(한 턴 = 한 작업).
- 데이터: 게스트·연락처(정리한 사진·목소리, 이름, 말투 분석 필드, 대기 영상)는 `output/guests/<gid>/`에 보관(30일 미사용 삭제), 통화 세션·대화·키는 프로세스 메모리, 응답 미디어는 `output/sessions/<sid>/`(TTL 1시간). 대화 원문은 디스크에 쓰지 않는다(§13, LOG D26).
- 동시성: 이벤트 루프에서는 블로킹 작업을 하지 않는다 — 페르소나 분석은 스레드풀, GPU 일(idle·응답 턴)은 단일 GPU 큐. 한 턴 안에서는 다음 조각의 TTS가 별 스레드(`tts-ahead`)에서 같은 GPU로 앞 조각 영상과 겹쳐 돌고, 턴이 끝나기 전에 join한다(LOG D30). 작업의 단계·조각·완료는 GPU 워커가 리스너로 알리고 서버가 루프에 넘겨 WS로 푸시한다(LOG D23·D30).
- 서빙: FastAPI가 API·WS·`frontend/dist`를 같은 출처로 제공.

## 2. 기술 스택

| 구분 | 사용 기술 |
|---|---|
| 백엔드 | FastAPI + Uvicorn (Python 3.10) |
| 세션/작업 | `SessionManager` + `ThreadPoolExecutor(max_workers=1)` |
| LLM | Gemini REST(`generateContent`)를 `requests`로 직접 호출 + 서버 키 풀 로테이션 (`backend/llm.py`) |
| TTS | Coqui TTS 0.22.0 `xtts_v2` (저수준 `inference`, 화자 임베딩 캐시) |
| 토킹헤드 | SadTalker 가중치(직접 import, `full` 전처리) + 고속 렌더 경로 `render.py`(fp16 autocast·ffmpeg rawvideo 파이프 1회 H.264 인코딩, LOG D30). 실패 시 SadTalker 원래 경로 + ffmpeg H.264 재인코딩 폴백 |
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
| `FAST_RENDER` | env `SOCALL_FAST_RENDER` ≠ `0` (기본 켬) | 고속 렌더 경로 `render.py` 사용, `0`이면 항상 SadTalker 원래 경로(seamlessClone·재인코딩) (D30) |
| `RENDER_BATCH_SIZE` / `RENDER_FP16` | env 또는 `8` / env `RENDER_FP16` ≠ `0` (기본 켬) | 고속 경로 한 번에 만드는 프레임 수 / 생성기 fp16 autocast(CUDA일 때만) (D30) |
| `RENDER_FRAME_STEP` | env 또는 `3` (최소 1) | 응답·idle 영상 모두: N프레임마다 하나만 생성하고 사이는 lerp — 출력 25fps·길이 그대로, `1`이면 전부 생성. 실측(9.55s 음성) 1 → RTF 1.64 / 2 → 0.84, 입 주변 41.4dB / **3 → 0.57, 39.5dB** / 4 → 0.43, 38.2dB (표는 §3.2). 음성(RTF 0.66)과 같은 GPU에서 합산돼야 조각 사이 틈이 짧아 3, 입 모양이 뭉개져 보이면 2 (D30 — 1차 기본 2) |
| `RENDER_ENCODER` / `RENDER_CRF` | env 또는 `"libx264"`(`h264_nvenc` 선택) / env 또는 `23` | 고속 경로 인코더(libx264 veryfast · NVENC p4 vbr cq — NVENC는 미측정) / 품질(클수록 작고 거침, 폴백 재인코딩은 20) (D30) |
| `SEGMENT_FIRST_MIN_CHARS` / `SEGMENT_FIRST_MAX_CHARS` / `SEGMENT_MIN_CHARS` / `SEGMENT_MAX_CHARS` | `12` / `24` / `12` / `40` | **`pipeline.py` 모듈 상수**(env 없음, 이하 같음) — 첫 조각 최소·최대, 둘째부터 최소·최대(최대는 끊을 자리가 없을 때만 넘음) (D30) |
| `SEGMENT_AUDIO_S` / `SEGMENT_READY_RATIO` / `SEGMENT_FIRST_READY_RATIO` | `(1.0, 0.125)` / `1.22` / `1.28` | 분할 시간 모델(실제 `run_turn` 실측): 조각 음성 ≈ 1.0 + 0.125×글자수 초, 조각은 앞 조각 준비 뒤 음성 × 1.22에 준비(첫 조각은 LLM 답 뒤 × 1.28) (D30) |
| `SEGMENT_FREE_GAP_S` / `SEGMENT_GAP_WEIGHT` / `SEGMENT_CUT_PENALTY` | `1.0` / `2.0` / `{sentence: 0, comma: 0.3, space: 0.6}` | 분할 비용: 1초 넘는 틈의 초² × 2, 끊는 자리 벌점(초) — 문장 중간은 피하는 틈이 약 2초 이상일 때만 끊긴다 (D30) |
| `TTS_AHEAD` | `2` | 영상보다 앞서 만들어 둘 음성 조각 수(`tts-ahead` 큐) (D30) |
| `IDLE_VIDEO_COUNT` / `IDLE_DURATION_SEC` | `1` / `8.0` | idle은 8초(200프레임) 주기 루프 한 개, 프론트가 `<video loop>`로 재생 (D31 — 예전 2개 · 3초 정방향 + 역방향 ≈ 5.9초, D25) |
| `IDLE_SWAY_YAW` / `IDLE_SWAY_PITCH` / `IDLE_SWAY_ROLL` | `0.04` / `0.02` / `0.01` (rad, env) | idle 머리 흔들림 진폭 — 소스 자세에 더함 (D31) |
| `IDLE_VERSION` | `2` | idle 만드는 방식의 판. 연락처 `idle_version`이 낮으면 다음 통화 때 다시 만든다 (D31 — 예전 방식 = 1) |
| `NOISE_AMPLITUDE` | `0.002` | 예전 방식 idle(잡음 wav + 팰린드롬) — 고속 경로를 못 쓰거나 새 방식이 실패할 때의 폴백 전용 |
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
> LOG D30(응답 속도): ① `render.py` — SadTalker facerender 고속 경로. `avatar.animate_avatar`가 먼저 쓰고, 어떤 예외든 SadTalker 원래 경로로 폴백(`SOCALL_FAST_RENDER=0`이면 항상 원래 경로). ② `pipeline.run_turn`이 응답을 조각(`split_segments` — 실측 시간 모델 비용 최소화)으로 나눠 조각마다 음성 → 영상을 만들고 `on_segment(Segment)`로 먼저 내보낸다(다음 조각 음성은 `tts-ahead` 스레드가 선행). 통화 끊기(`POST /api/session/{sid}/end` → `Job.cancelled`)·세션 삭제면 남은 조각을 만들지 않는다. ③ `Job.segments` + WS `job_segment` + `/api/status`의 `segments`, 미디어 이름 `response_<job>_<nn>.(mp4|wav)`(§3.3·§3.4). LLM 스트리밍(`streamGenerateContent`)은 실측 이득 0.2~0.3s(< 1s 기준)라 **채택하지 않았다** — `llm.py`는 그대로다.
> (D31) idle은 `generate_idle_videos`가 음성 없이 계수를 직접 만들어(`render.idle_coeff` — 무음 idle 표정 + 깜빡임 2번 + 주기 머리 흔들림, 처음·끝 정지) 고속 경로로 그린 8초 루프 한 개다. 연락처 `idle_version`이 낮으면 다음 통화 때 다시 만들고(§3.3), 프론트 idle은 `<video loop>` 하나다(§5.4).
| 모듈 | 책임 | torch import |
|---|---|---|
| `pipeline.py` | 한 턴 오케스트레이터 | 없음 |
| `llm.py` | Gemini 클라이언트·키 풀 (§4) | 없음 |
| `persona.py` | 대화 파싱·분석·통화 프롬프트 (§12) | 없음 |
| `tts.py` | XTTS v2 | 첫 `get_tts_model()` 때 |
| `avatar.py` | SadTalker·idle, 고속/원래 경로 선택·폴백 | 첫 사용 때 |
| `render.py` | 고속 렌더 경로 — 소스 계산물·fp16·`frame_step`·GPU 붙여넣기·ffmpeg 파이프 (D30) | 함수 안(첫 호출 때) — 모델·SadTalker 함수는 avatar가 넘김 |
| `media.py` | 입력 정규화(PIL·ffmpeg·numpy)·재인코딩·팰린드롬 | 없음 |
| `compat.py` | `torch.load(weights_only=False)`·`torchaudio.load`→soundfile 패치, `apply()` 1회 | `apply()` 때 |
```python
# pipeline.py
HISTORY_TURNS = 10;  STAGE_LLM, STAGE_TTS, STAGE_VIDEO = "llm", "tts", "video"
SEGMENT_FIRST_MIN_CHARS, SEGMENT_FIRST_MAX_CHARS, SEGMENT_MIN_CHARS, SEGMENT_MAX_CHARS = 12, 24, 12, 40   # (D30, §3.1)
SEGMENT_AUDIO_S = (1.0, 0.125);  SEGMENT_READY_RATIO = 1.22;  SEGMENT_FIRST_READY_RATIO = 1.28
SEGMENT_FREE_GAP_S = 1.0;  SEGMENT_GAP_WEIGHT = 2.0;  SEGMENT_CUT_PENALTY = {"sentence": 0.0, "comma": 0.3, "space": 0.6};  TTS_AHEAD = 2
generate_response(persona_prompt, conversation_history) -> str   # history 마지막 = 이번 user 메시지, 최근 10개
split_segments(text) -> list[str]   # (D30) 첫 말은 빨리, 말 없는 틈은 짧게, 조각 수는 적게 — 동적 계획법(결정적)
    # _words_and_cuts: 공백으로 낱말을 나누고 낱말 앞 끊을 자리 종류 — sentence(앞 낱말이 .!?…。！？ 로 끝남·줄바꿈·
    #   문장 끝 뒤 기호만 낱말) · comma(`,`·`，`·`、`) · space. 끝 글자는 닫는 따옴표·괄호(_CLOSERS "'”’)]}」』》〉】）)를 떼고 본다
    #   (`좋아요!"`·`(그래요.)` 뒤도 문장 끝 — 재리뷰 LOW). 소리 낼 글자([0-9A-Za-z가-힣])가 없는 낱말 앞에선 끊지 않음(이웃에 붙음)
    # 비용(초) = 1.28 × 음성(첫 조각) + Σ[1.22 × 1.0(조각 하나가 늦추는 끝 시각) + 벌점(끊는 자리)
    #           + 2.0 × max(0, 예상 틈 + 벌점 − 1.0)²],  예상 틈 = max(0, 1.22 × 음성(이 조각) − 음성(앞 조각)),  음성 = 1.0 + 0.125 × 글자수
    #   → 문장은 그렇게 해서 피하는 틈이 약 2초 이상일 때만 중간에서 끊긴다
    # 만들 수 없는 조각: 문장 끝을 넘어 다음 문장 중간에서 끝남, 12자 미만(첫 조각은 다음 문장을 붙이면 24자를 넘을 때만 예외,
    #   응답 전체가 짧으면 한 조각). 상한(첫 24·이후 40자)은 넘는 글자마다 100 — 끊을 자리가 없을 때만 넘음
    # 조각을 공백으로 이으면 원문과 같은 말(공백·줄바꿈만 정리), 소리 낼 글자가 없는 조각은 만들지 않음
run_turn(*, persona_prompt, history, ref_audio, source_image, out_dir, turn_id,
         on_stage=None, on_segment=None, should_stop=None) -> TurnResult
    # should_stop() 이 이미 참이면(큐에서 기다리는 동안 끊김) LLM·TTS 없이 TurnResult("", [])
    # on_stage("llm", None) → generate_response → split_segments(빈 결과면 [전문]) → on_stage("tts", 전문)
    # 생산자 스레드 tts-ahead: 조각마다 (stop·should_stop 확인) synthesize_voice → response_<turn_id>_<nn>.wav → 큐(maxsize TTS_AHEAD)
    #   Exception 은 큐로 넘김, BaseException(SystemExit 등)은 RuntimeError 로 감싸 넘김(작업이 processing 에 갇히지 않게)
    # 소비자(GPU 워커): 조각을 꺼낼 때마다 should_stop() 확인 → 첫 조각 직전 on_stage("video", 전문) → animate_avatar
    #   → response_<turn_id>_<nn>.mp4 → on_segment(Segment).  끝나면 stop + 생산자 join(TTS 모델을 다음 턴과 겹쳐 쓰지 않게)
    #   즉 LLM 전·조각 음성마다·조각 영상마다 확인한다 — 이미 시작한 TTS·영상 하나는 끝까지 간다
    # 실패: 첫 조각 전이면 예외 그대로, 뒤면 logger.error(조각 수·예외 이름) 후 내보낸 조각까지로 반환
Segment(index, text, audio_filename, video_filename)
TurnResult(response_text, segments: list[Segment])   # response_text = 실제로 내보낸 말(일부만 나갔으면 그 조각들을 이은 것)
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
animate_avatar(source_image, driven_audio, output_path=None, frame_step=RENDER_FRAME_STEP) -> str
    # 소스 3DMM LRU(8, 키 (경로, mtime), 파일은 세션 폴더 _3dmm/ — 지워졌으면 재계산) — 두 경로 공통
    # FAST_RENDER(D30): _render_source(소스 계산물 RenderSource LRU 8, 3DMM 캐시와 같은 키) → render.audio_to_coeff
    #   → render.render_video(frame_step) → output_path.  어떤 예외든 logger.exception 후 아래 원래 경로로 폴백
    #   (SadTalker keypoint_transformation import 는 따로 — 실패하면 경고 후 None, 그때는 고속 경로를 시도하지 않고
    #    원래 경로만 쓴다: `if FAST_RENDER and st.get("keypoint_transformation") is not None`)
    # 원래(폴백) 경로: get_data → audio_to_coeff.generate(.mat) → AnimateFromCoeff.generate(still, pose_style 0,
    #   batch SADTALKER_BATCH_SIZE, enhancer SADTALKER_ENHANCER, full 붙여넣기 = 프레임마다 CPU cv2.seamlessClone)
    #   → media.transcode_to_h264(짝수 scale·libx264 crf 20·yuv420p·+faststart), 실패 시 원본 이동
fast_render_unavailable() -> bool   # (D31) FAST_RENDER=0 이거나 이미 불러 본 SadTalker 에 keypoint_transformation 이 없음 — 새로 import 하지 않음
generate_idle_videos(source_image, out_dir, count, on_video=None, fallback=True, legacy_paths=None) -> list[str]   # (D31)
    # 새 방식: render.idle_coeff → render.render_video(소리 없음) → idle_i.mp4 — 8초(IDLE_DURATION_SEC) 주기 루프, count 기본 1
    #   idle_coeff = SadTalker 무음 idle 표정 + blink_ratio(blink_starts) + 소스 자세 + idle_motion
    #   idle_motion: 처음·끝 IDLE_HOLD_FRAMES(10)는 0, 사이는 sin² 창 × 사인(yaw·roll 1주기, pitch 2주기) → 끝 = 처음
    #   blink_starts: IDLE_BLINK(0.5·0.9·1.0·0.9·0.5)를 루프 길이의 IDLE_BLINK_AT(0.275·0.675)에, 최고점이 실제 생성
    #     프레임(frame_step 배수)에 오게 맞춤 — 200프레임·step 1 → 55·135, step 3 → 55·136
    # 폴백(고속 경로를 못 쓰거나 새 방식 실패, fallback=True): 그 한 개를 예전 방식 — 노이즈 wav(seed=i*42) → animate_avatar
    #   → media.make_palindrome_loop(3초 → 5.92초), legacy_paths 에 경로를 넣음. FaceNotFoundError 는 폴백 없이 그대로
# media.py (LOG D25)
prepare_source_image(data, dst) -> (w, h)        # EXIF transpose·RGB(투명 → 흰 배경)·긴 변 ≤1024·짝수, JPEG 95
prepare_reference_audio(data, dst) -> seconds    # 세션 폴더 임시 파일(색인이 끝인 m4a 대비) → ffmpeg 앞 300s 디코드(mono 22050,
                                                 # highpass 80Hz) → 유성 구간(50ms 여유, 겹침 병합) → <3s 면 MediaInputError
                                                 # → ≤30s → 피크 −1dBFS → PCM_16. ffmpeg 부재·시간 초과는 예외 그대로(500)
voiced_intervals(y, top_db) / normalize_peak(y)  # numpy 제곱 누적합 RMS(프레임 2048/512) — librosa 미사용(numba import 비용)
make_palindrome_loop(src, dst) -> bool           # split → reverse·trim(첫 프레임) → concat, 무음
class MediaInputError(ValueError)                # 사용자 문구 → /api/session 400
class AvatarError;  class FaceNotFoundError(AvatarError)            # 얼굴 미검출 = 사용자 조치 필요
# render.py (LOG D30) — SadTalker facerender 고속 경로. torch·SadTalker 는 함수 안에서만(models·st 는 avatar 가 넘김), GPU 워커 1스레드
FPS = 25;  SEMANTIC_RADIUS = 13 (계수 창 27칸);  FACE_SIZE = 256;  FEATHER_RATIO = 0.10;  DELTA_DOWNSCALE = 16
RenderSource(coeff, kp_canonical, kp_source, feature_3d, frame, rect, patch_size, inner, base, alpha, delta)   # 사진당 불변, 텐서는 GPU
build_source(models, st, pic_path, first_coeff_path, crop_pic_path, crop_info) -> RenderSource   # 사진당 1회, fp32
    # kp_extractor·mapping → kp_canonical·kp_source,  생성기 first → down_blocks → second → resblocks_3d → feature_3d
    # (원래 생성기는 이 소스 인코딩을 프레임마다 다시 한다)  붙일 자리 base·페더 alpha,
    # delta = (원본 − 소스 계수로 그린 무표정 얼굴)을 1/16로 줄였다 늘린 저주파 — 흰 배경이 회색으로 나와 상자 경계가 비치는 것을 맞춤
paste_rect(crop_info, w, h) -> (rect, patch_size, inner)   # full 전처리 paste_pic 과 같은 자리, 사진 밖은 안쪽만. 자리 없음·8px 미만 → RenderError
feather_mask(h, w, ratio=FEATHER_RATIO) -> (h, w) float32   # 가운데 1, 가장자리 ratio 폭 smoothstep (seamlessClone 대체)
audio_to_coeff(models, st, source, first_coeff_path, audio_path) -> (T, C)   # audio2exp 만(표정 64칸), 자세는 소스 그대로 — audio2pose·.mat 없음
render_video(models, st, source, coeff, audio_path, out_path, batch_size=RENDER_BATCH_SIZE, fp16=RENDER_FP16, frame_step=1) -> 프레임 수
    # frame_step 간격 프레임만 배치로 생성(fp16 autocast) → 조각 크기로 늘림 + delta → base + alpha·(patch − base)  (모두 GPU)
    # expand_frames 로 사이 프레임 lerp(출력 25fps·프레임 수 그대로, 모자란 끝은 마지막 프레임) → 자리만 덮어쓴 원본 크기 RGB
    # → ffmpeg stdin(rawvideo rgb24) 1회 인코딩: encoder_args(RENDER_ENCODER, RENDER_CRF) + AAC 96k + -shortest + faststart,
    #   홀수 해상도면 짝수 scale.  ffmpeg 실패(파이프 끊김·rc≠0) → RenderError(stderr 꼬리 300자)
    # ffmpeg stderr 는 파이프가 아니라 임시 파일(tempfile.TemporaryFile) — 아무도 읽지 않는 파이프가 차면(Windows 약 4KB)
    #   ffmpeg 과 stdin 쓰기가 함께 멈춰 GPU 워커가 정지한다(리뷰 MEDIUM). 정상 종료 wait(120s)
_open_encoder(out_path, w, h, audio_path, log) -> Popen   # stdin PIPE · stdout DEVNULL · stderr=log 파일
_log_tail(log, limit=300) -> str               # stderr 파일 끝부분
_reap(proc)                                    # 실패·예외 경로: kill → wait(최대 10s, 넘으면 경고 로그). stdin·임시 파일은 모든 경로에서 닫음
expand_frames(prev, cur, step)                 # [lerp(prev, c0), c0, lerp(c0, c1), c1, …] — 배치 경계도 이어서
encoder_args(encoder, crf) -> list[str]        # libx264 veryfast -crf | h264_nvenc -preset p4 -rc vbr -cq, 둘 다 yuv420p high
class RenderError(Exception)                   # avatar 가 잡아 폴백
```

실측(LOG D30 — RTX 2080 Ti 11GB · i7-7820X · `sample_photo.png` 412×530 · 고정 문장 음성 9.55s, 모델 웜):

| 항목 | 원래 경로 | 고속 경로 |
|---|---|---|
| 영상 생성 | 37.6s, RTF 3.93 (`make_animation` 27.3 · `seamlessClone` 8.2 · 나머지 약 1) | **5.43s, RTF 0.57** (`frame_step` 3, 기본) — 아래 `frame_step` 표 |
| 첫 문장 영상 | 10.6s (음성 2.57s, 응답 전체가 끝난 뒤에야 전달) | 2.2s (첫 문장 조각, `frame_step` 2 때 측정) |
| 생성기 프레임당 | fp32 102.5ms | fp16 65ms (디코더 32 · mask conv3d 23 · hourglass 6) |
| fp16 대 fp32 (`frame_step` 1, 같은 계수) | — | 얼굴 영역 43.7dB(최악 프레임 42.6dB), 전체 45.3dB, NaN·빈 프레임 없음 · 시간 24.85s → 15.95s · 최대 메모리 7.1 → 6.4GB |
| GPU 최대 메모리 | — (미기록) | 영상만 4.8GB · 실제 `run_turn`(TTS + 영상) allocated 6.5GB / reserved 9.3GB (카드 11.26GB, OOM 없음) |
| TTS | 6.26s, RTF 0.66 | 변경 없음 |
| 연락처 준비(idle 포함) | 25.7s (idle 2개) | 6.1s (D31 — idle 루프 1개) · 예전 연락처 이행 첫 통화 6.2s → 다음 0.0s / D30 때 idle 2개 4.5~5.6s (`frame_step` 3 · live 4·5·6차) · 6.3~7.1s (`frame_step` 2) |
| idle 파일 (D31) | 3초 잡음 클립 × 2, 팰린드롬 5.92s, 처음↔끝 50.8dB, 프레임 간 평균차 0.065~0.068, 떨림 0.070~0.075 | 8.00s 200프레임 36~37KB, 처음↔끝 48.7dB, 평균차 0.053(최대 0.315 — 깜빡임), 떨림 0.068, 앞 46·뒤 52프레임 정지 |
| 브라우저 idle 재생 (D31, Chrome) | 5.93초마다 5.92s → 0 하드컷 | 8.00초마다 되감기 · 멈춤 0ms · 빠진 프레임 0 · 되감기 프레임 간격 최대 54.5ms(평소 중앙값 42.3) · 이음매 평균차 0.41/255 |
| live 메시지 전송 → 첫 조각 (WS 도착, live 5차 4턴 · 6차 2턴) | — (첫 소리는 턴 완료 뒤, D25 한 턴 43.9s) | 9.90 / 4.04 / 5.26 / 5.13s · 6.21 / 6.86s (9.90s 턴은 LLM만 5.15s — LLM 뒤 4.75s) |
| live 메시지 전송 → 완료 (같은 6턴) | 43.9s (D25) | 18.02 / 12.33 / 13.76 / 16.08s · 15.23 / 16.49s |
| 브라우저 첫 응답 영상 재생 시작 (Chrome, 3턴) | — | 7.75 / 6.43 / 6.31s (1차 `frame_step` 2 · 60자 묶기 8.37 / 7.78 / 9.60s) |
| 브라우저 조각 사이 말 없는 틈 (조각 넘김 9번) | — | 평균 1.70s · 최대 6.89s · 2초 초과 3건(모두 문장 끝), 문장 중간은 0.72s 이하 (1차: 4번 중 3번 5.07~6.68s, 문장 중간) |

| `RENDER_FRAME_STEP` (9.55s 음성) | 영상 생성 | RTF | 입 주변 PSNR (step 1 대비 평균 / 사이 프레임 / 최악 프레임) |
|---|---|---|---|
| 1 | 15.69s | 1.64 | — (기준) |
| 2 | 7.98s | 0.84 | 41.4 / 40.4 / 34.6dB |
| **3 (기본)** | **5.43s** | **0.57** | 39.5 / 38.5 / 31.6dB |
| 4 | 4.12s | 0.43 | 38.2 / 37.4 / 30.0dB |

- 참고로 원본 영상의 인접 프레임 차이가 39.0dB다. 2를 기본으로 썼을 때(1차) 브라우저에서 첫 조각 뒤 5.1~6.7초 틈이 났다 — 조각 하나를 만드는 데 재생 시간의 1.55~1.6배(음성 0.66 + 영상 0.85, 같은 GPU라 합산)가 걸렸다.
- 실제 `run_turn` 시간 모델(LLM만 고정 문장, 3회 × 4조각 — `split_segments`의 근거): 조각 준비 간격 = 그 조각 음성 × 1.21~1.29(평균 1.22, 턴 첫 조각 1.28), 음성 ≈ 1.0 + 0.125 × 글자수 초(7자 2.15~2.61s, 19자 3.24~3.45s, 26자 4.26~5.00s, 32자 4.35~4.79s). 조각을 하나 더 나누면 음성 약 1초·완료 약 1.2초가 늘고, 7자 조각은 음성 안에 0.7초 무음이 생긴다(XTTS는 아주 짧은 입력에 불안정).
- 분할 규칙 모델 예측(무작위 응답 2,000개, 40~130자): 2초 넘는 틈이 있는 응답 87.9%(구 60자 묶기) → 9.2%, LLM 뒤 첫 말 3.40s → 3.62s, 응답당 조각 3.36 → 4.30개, 문장을 걸친 조각 0.
- 브라우저 재검증(최종 규칙, 감시 12초 빌드)에서 큰 틈은 음성이 글자 수 예측보다 훨씬 길게 나온 조각에서 났다(23자 → 6.04s(예측 3.9s), 12자 → 4.48s(예측 2.5s) — XTTS 말 빠르기·쉼이 조각마다 다름). 도착 간격 ÷ 영상 길이 1.27~1.64(16구간; 서버 단독 1.21~1.29 — 같은 PC의 브라우저 탓일 수 있으나 미확인). **생산이 재생보다 느린 한 조각 사이 틈은 남는다**(알려진 한계 — 쓰지 않은 지렛대: `frame_step` 4, TTS 반정밀도, 더 짧은 응답).
- 채택하지 않은 가속(실측): `cudnn.benchmark`·spectral norm 제거(이득 0), `channels_last`(78ms — 더 느림), `channels_last_3d`(vendored 코드 `.view` 오류), 배치 16 fp32(VRAM 초과로 멈춤), NVENC(측정 못 함), TTS fp16 등 음질 변경(귀로 검증 불가), LLM 스트리밍(이득 0.2~0.3s).
- 미기록: 고속 경로 대 SadTalker 원래 생성기 시각 동일성. `frame_step` 3 화질을 눈으로(실제 생성 8.3fps — 120ms보다 짧은 입술 닫힘을 놓칠 수 있음, 재리뷰에서 수용). TTS 선행 스레드가 첫 조각을 늦추는지(따로 재지 않음).

### 3.3 `backend/session_manager.py`

```python
Job(job_id=uuid4.hex[:8], status="pending"→"processing"→"done"|"error", stage=None|"llm"|"tts"|"video",
    response_text, segments=[{index, text, audio_filename, video_filename}], error, cancelled=False, history_refs)   # .active = pending|processing
    # segments: 준비되는 대로 늘어난다(D30 — 예전 video_filename·audio_filename 하나씩을 대체)
    # cancelled: 통화를 끊음(end_call) — 남은 조각을 만들지 않는다. SessionManager._lock 안에서 읽고 쓴다(D30)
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
SessionManager.end_call(sid) -> bool      # (D30) 그 세션의 진행·대기 중(active) 작업에 cancelled=True — 여러 번 불러도 같음. 세션·파일은 지우지 않음
                                          # (만료 정리가 치운다), last_active 갱신 안 함. 없는 세션이면 False
SessionManager.set_job_listener(fn(sid, job, segment))   # 단계 진입·완료·오류는 segment=None, 조각 준비는 그 조각 dict (D30) — GPU 워커 스레드에서 호출
SessionManager.set_session_listener(fn(sid, session)) # 분석 완료·idle k/N·ready·error — 워커 스레드에서 호출
SessionManager.cleanup_expired(ttl=SESSION_TTL_S)   # now - last_active > ttl, 준비 중·활성 작업 세션은 건너뜀
```
- idle 준비·이행(D31): `_prepare_idle`(새 연락처·실패 연락처)은 `generate_idle_videos(..., legacy_paths=[])`로 만들고, 예전 방식(폴백)으로 만들어졌으면 `idle_version` 1로 기록해 다음 통화 때 다시 시도한다(아니면 `IDLE_VERSION` 2). 기존 연락처 이행: `start_call`이 `_lock` 안에서 "ready이고 `idle_version` < `IDLE_VERSION`이고 `idle_migrate_failures` < 2이고 `not fast_render_unavailable()`"이면 연락처를 `preparing`으로 바꾸고 GPU 큐에 `_migrate_idle`을 넣는다(판단과 전환이 같은 잠금 안 — 이미 연결된 세션은 영향 없음, 연달아 건 두 통화는 같은 작업 하나를 기다림). `_migrate_idle`은 `<contact>/.idle_new/`에 `fallback=False`로 새로 만들고, 성공했을 때만 `os.replace`로 `idle_0.mp4`를 바꾼 뒤 `idle_1.mp4`·잡음 wav 삭제 + `idle_version` 2·실패 횟수 0 저장. 생성·교체가 실패하면(Windows에서 전송 중인 파일의 `PermissionError` 포함) 예전 idle 유지·버전 그대로·`idle_migrate_failures` +1, `.idle_new` 정리, 연락처는 다시 ready — 통화는 예전 idle로 진행된다. 2번 실패하면 더 시도하지 않는다(경고 1회). 고속 경로를 쓸 수 없으면(`FAST_RENDER=0` 또는 SadTalker 함수 import 실패) 시도하지 않고 횟수도 세지 않는다. 이행은 예전 방식으로 폴백하지 않는다. 생성과 교체 사이에 프로세스가 죽어도 예전 idle은 그대로 쓸 수 있다. 실패 횟수는 버전과 묶여 있지 않다(성공·재준비·`contact.json` 수정으로만 초기화).
- 상태 전이(LOG D24 → D26 연락처로 이동): 연락처가 `persona_done` 이고 idle 파일이 다 있고 `idle_done >= idle_total`이면 `ready`. idle 생성 실패(`AvatarError` — 얼굴 미검출·SadTalker 불가)는 그 문구로, 그 밖의 예외는 고정 문구 + `logger.exception`으로 `error`. 준비 중 연락처에 건 세션은 연락처 진행을 그대로 비춘다(`_mirror_locked`). 실패 세션은 만료 정리 때 지우고, 실패 연락처는 다시 걸면 다시 준비한다. 분석 실패는 정적 페르소나를 유지할 뿐 상태를 막지 않는다(FR-35).
- 응답 텍스트(전문)는 `on_stage("tts")` 시점에 history에 넣는다. 작업이 실패하면 그 작업이 넣은 dict(`job.history_refs`)만 **identity로** 지운다 — 큐에 줄 선 다른 턴의 메시지는 남는다(LOG D24, 예전엔 실패해도 남겨 두었다).
- 조각(LOG D30): `_run_pipeline`이 `run_turn`에 `on_segment`·`should_stop`을 넘긴다. `on_segment`는 `job.segments`에 `{index, text, audio_filename, video_filename}`을 붙이고 `last_active`를 갱신한 뒤 리스너를 부른다(→ WS `job_segment`). `should_stop`은 (락 안에서) **`job.cancelled`(통화 끊기 `end_call`)이거나 세션이 더는 `_sessions`에 등록된 그 객체가 아니면**(연락처·게스트 삭제 `_drop_sessions`) 참 — `run_turn`이 LLM 전·조각 음성마다·조각 영상마다 본다. 큐에서 기다리다 끊긴 턴은 LLM을 부르지 않고 조각 0개 → error + 롤백, 첫 조각 전에 끊기면 같은 경로(일반 오류 — `logger.exception` 트레이스백이 남는다, 알려진 한계), 첫 조각 뒤에 끊기면 그때 만들던 조각까지 done. 결과 조각이 0개면 `RuntimeError` → 고정 문구 `error` + 롤백. 첫 조각 뒤 실패는 실패가 아니라 부분 완료 — `run_turn`이 돌려준 내보낸 말로 history의 같은 assistant dict 내용을 바꾸고(identity 유지) `done`.
- `job.error`: `LLMError`·`TTSError`·`AvatarError`는 메시지 그대로, 그 밖의 예외는 고정 문구 + 서버 로그(`logger.exception`).

### 3.4 `backend/server.py` — HTTP/WS 계약
> 게스트·연락처 경로는 §13.3(LOG D26). 아래 세션 경로는 모두 **쿠키의 게스트가 세션을 만든 게스트일 때만** 응답한다 — 아니면 404(WS 4404).

| 경로 | 요청 | 응답 |
|---|---|---|
| (D26에서 폐지) `POST /api/session` | — | 1회성 업로드 통화 → `POST /api/contacts` + `POST /api/contacts/{cid}/call`(§13.3) |
| `GET /api/session/{sid}` | — | `state_payload()` — `{state, persona_done, persona_analyzed, idle_done, idle_total, contact_name, error?}` (404 "통화가 끝났거나 찾을 수 없어요.") |
| `POST /api/session/{sid}/end` | 본문 없음 (게스트 쿠키) | 통화 끊기(D30) — `manager.end_call`로 진행·대기 중 응답 턴의 남은 조각을 만들지 않는다. 200 `{"ok": true}`(두 번 불러도·진행 중인 것이 없어도), 모르는·남의 세션·쿠키 없음 404 "통화가 끝났거나 찾을 수 없어요.". 세션·파일은 유지(만료 정리), touch 안 함. `_SameOriginWrites` 대상(교차 사이트 403). 프론트는 끊기·홈 버튼·화면 떠남에서 `keepalive`로 한 번 보낸다 |
| `GET /api/idle/{sid}` | — | `{idle_videos: ["/media/<sid>/idle_0.mp4", …]}` |
| `POST /api/message` | JSON `{session_id, text}` (text ≤ 500자) | `{job_id}` (400 형식·빈 값·길이, 404 세션 없음, 409 준비 중·준비 실패 — 문구 구분) |
| `GET /api/status/{sid}/{job}` | — | 진행 중 `{status, stage, segments, response_text?}`(segments = 지금까지 준비된 조각) / done `{status, segments, response_text}`(전달된 조각 전부, `response_text` = 실제로 전달된 말) / error `{status, error}`. 조각 = `{index, video_url: "/media/<sid>/response_<job>_<nn>.mp4", audio_url: "…_<nn>.wav", text}` (D30 — 최상위 `video_url`·`audio_url` 없음) |
| `GET /api/history/{sid}` | — | `{messages: [{role, content}]}` |
| `GET /media/{sid}/{file}` | sid `[0-9a-f]{12}`, file `idle_\d{1,2}.mp4 \| response_[0-9a-f]{8}_\d{2}.(mp4\|wav) \| source.jpg` (fullmatch — 조각 번호 없는 옛 `response_<8hex>.mp4`는 404, D30) | mp4 / wav / jpg — `manager.media_path(session, file)`: idle·source는 연락처 폴더, response는 세션 폴더(D26). 그 밖(원본 `ref_audio.wav`·idle 무음 wav 포함)·없음·남의 세션 404 |
| `WS /ws/{sid}` | 클라이언트 `ping`(30s) — 받을 때마다 세션 touch. 없는 세션·형식 위반은 accept 후 **close 4404**(클라이언트 재연결 중지), 만료 때도 4404로 닫는다 | `{type:"session_state", …state_payload}` · `{type:"job_stage", job_id, stage, response_text?}`(tts부터 전문, 첫 조각 전까지) · `{type:"job_segment", job_id, index, video_url, audio_url, text}`(조각이 준비될 때마다, index 0,1,2… — D30) · `{type:"job_complete", job_id, status, segments?, response_text?, error?}`(done이면 전달된 조각 전부 — "더 올 조각 없음") |
| `GET /{path}` | — | dist 실제 파일 또는 `index.html`, 미빌드 시 503 |
- 오류 본문은 항상 `{error: "<사용자용 문구>"}`(프론트 `jsonOrThrow`가 그대로 토스트).
- `POST /api/contacts`(D26 전 `/api/session`): 업로드를 1MB씩 읽어 상한 초과 시 중단한다. 순수 ASGI 미들웨어 `_UploadBodyLimit`가 `Content-Length > 사진+목소리+2MB`면 본문을 읽기 전에 413, Content-Length가 없으면(청크 전송) 받는 바이트를 세다가 넘는 순간 읽기를 끊고 앱 응답을 버린 뒤 413(LOG D24). 파일 저장은 `run_in_threadpool`, 준비는 매니저 백그라운드 — 이벤트 루프를 막지 않는다.
- 푸시: lifespan이 루프를 잡고 `set_job_listener(_on_job_update)`(`_on_job_update(sid, job, segment)` — 조각 → `job_segment`, 끝 → `job_complete`, 단계 → `job_stage`, D30)·`set_session_listener(_on_session_update)`(→ `session_state`). 워커 스레드가 메시지를 스냅샷으로 만들어 `run_coroutine_threadsafe`로 넘기고(루프가 닫혔으면 코루틴을 닫고 버림), `_broadcast`는 세션별 `asyncio.Lock`으로 보내는 순서를 지킨다. lifespan이 `SESSION_CLEANUP_INTERVAL_S`마다 `cleanup_expired`·`cleanup_guests`를 스레드에서 돌리고 만료 세션의 소켓을 4404로 닫는다. 연락처·게스트 삭제도 그 세션들의 소켓을 4404로 닫는다(`_close_sockets`, D26).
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
├── hooks/ useGuest.tsx · useCallContact.ts · useTwoStep.ts · useSessionSocket.ts · useSessionPrep.ts · useJobRunner.ts · useVoiceInput.ts · useVoiceRecorder.ts · usePhotoCamera.ts · useWebAudio.ts
├── components/ PageHeader.tsx(`backDisabled` 선택 속성, D33) · ContactAvatar.tsx · icons.tsx · CallStatusScreen.tsx · VideoStage.tsx · CallCaptions.tsx · CallControls.tsx · HistorySheet.tsx · ChatLog.tsx · TextInputBar.tsx · Toast.tsx
├── routes/ WelcomePage.tsx · HomePage.tsx · NewContactPage.tsx · ContactPage.tsx · SettingsPage.tsx · CallPage.tsx
└── types/ speech.d.ts
```
- 새 파일(D36): `frontend/src/hooks/usePhotoCamera.ts`(사진 바로 찍기 — 내 자료 경로 ② 단계). `components/icons.tsx`에 `CameraIcon`을 더했다.
- 새 파일(D34): `frontend/src/lib/defaults.ts`(기본 사진·목소리·말투 목록 — 말투 id는 백엔드 프리셋과 같아야 함), `frontend/src/routes/newContact/{DefaultWizard,OwnDataWizard,shared,TonePicker}.tsx`(선택 화면 뒤의 두 경로 · 공통 · 말투 라디오), `frontend/public/defaults/{girl,boy,female,male}.jpg`(`girl`·`boy` 어린이 사진 신규, D33의 `female.jpg`·`male.jpg`는 유지), `frontend/public/defaults/voices/{girl,boy,female,male}-{1,2}.mp3`(8개), `scripts/make_default_voices.py`(XTTS v2 내장 화자 합성 → 어린이만 ffmpeg 음높이·포먼트 올림, 어른은 변조 없음 → mono mp3, 재현용). `character`는 어린이(`girl`/`boy`)일 때만 보낸다.
- 정적 파일 `frontend/public/defaults/{female,male}.jpg` — 연락처 만들기 ② 단계의 기본 사진(1024×1024 JPEG, Gemini 웹 앱에서 생성한 가상 인물 — LOG D33). Vite가 빌드 때 `dist/defaults/`로 복사하고 FastAPI가 SPA 정적 파일로 서빙한다.
- 게스트 게이트(`App.tsx`): `useGuest().status` — `loading`(스플래시) · `offline`("다시 시도") · `none`(→ `/welcome`) · `guest`(`/welcome`이면 → `/`). 다른 요청이 401을 받으면 `markGone()`으로 `none`(→ 시작 화면).
- 키보드(D28): `index.html` viewport `interactive-widget=resizes-content` — Android Chrome에서 가상 키보드가 열리면 레이아웃 높이(`dvh`)가 줄어 통화 화면 입력창·마법사 하단 고정 버튼이 키보드 위에 남는다. iOS Safari는 무시(화면을 밀어 올림), 데스크톱은 영향 없음.
- 글자 크기(`lib/fontScale.ts`): `<html>` font-size 100·112.5·125%(rem 기반 Tailwind 전체가 함께 커짐), `localStorage socall.fontScale`, `main.tsx`가 첫 렌더 전에 적용.
- 2단계 확인(`hooks/useTwoStep`): 첫 탭은 "한 번 더 누르면 …", 3초 안에 다시 누르면 실행 — 연락처 삭제·모두 지우기(통화 종료는 CallPage 자체 구현).
- 준비 진행: 홈·프로필은 준비 중 연락처가 있으면 3초 폴링, 통화 화면은 §5.4.

### 5.2 `lib/api.ts`
게스트·연락처 `getGuest`·`createGuest`·`deleteGuest`·`listContacts`·`getContact`·`createContact(FormData)`·`deleteContact`·`callContact(cid) -> {session_id, state}`·`contactPhotoUrl(cid)`(D26, 쿠키는 same-origin이라 fetch가 싣는다), `getSession(sid) -> SessionState`(`contact_name` 포함), `endCall(sid)`(D30 — `POST /api/session/{sid}/end`를 `fetch keepalive`로 보내고 결과·오류는 무시, 반환 없음), `sendMessage(sid, text)`, `getStatus(sid, job)`(`stage`·`segments: JobSegment[]` 포함 — `JobSegment {index, video_url, audio_url, text}`, D30), `getIdle(sid)`, `getHistory(sid)` — 오류 응답의 `{error}`를 `ApiError(message, status)`로 던진다(404 → 만료 화면 판단, LOG D24). FormData Content-Type 수동 지정 금지. (D26에서 `createSession` 폐지) `lib/ws.ts`의 `connect(sid, onMessage(ServerMessage), onNotFound?)`는 `session_state`·`job_stage`·`job_segment`(D30)·`job_complete` 유니언을 넘기고, close 코드 4404면 재연결하지 않고 `onNotFound`를 부른다(→ 만료 화면). `useJobRunner` 폴링도 404면 작업을 실패로 끝낸다(서버 재시작 대비).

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
- 통화: `IDLE ⇄ WAITING(llm → tts → video 문구) → PLAYING(첫 조각부터, "말하는 중...") → IDLE` (음성: `LISTENING → WAITING → PLAYING → LISTENING`). 응답 조각은 오는 대로 재생 큐에 들어가고, 완료(`onDone`)에서 말풍선을 실제 전달된 말로 맞춘 뒤 큐를 봉한다 — 큐가 다 끝나면(`onResponseEnded`) IDLE(LOG D30). tts 단계에서 응답 말풍선을 먼저 띄우고, 실패하면 그 말풍선을 지우고 사용자 말풍선을 `failed`로 표시("↻ 다시 보내기" — 같은 말풍선으로 재전송), 상태 문구는 2.5초 뒤 음성 재청취가 덮는다. 통화 종료는 2단계(3초).
- 화면(D28 — 영상통화형): 영상이 화면 전체(`absolute inset-0`, 검은 바탕 위 `max-w-lg`), 위 오버레이(이름·통화 시간·상태·자막 끄기/켜기 `localStorage socall.captions`) 바로 아래에 마지막 대화 자막 `CallCaptions`(입을 가리지 않게 위, 높이 560px 이하면 응답 1줄·내 말 줄 생략, 응답을 누르면 대화 기록), 아래 오버레이(종료 확인 띠 → 글자 모드에서만 `TextInputBar` → 버튼 줄 `CallControls`)를 겹친다. "글자"는 `flushSync`로 입력창을 그린 뒤 같은 클릭 안에서 `focus()`(iOS), 휴대폰은 보낸 뒤 `blur()`. 버튼 줄은 높이 500px 이하에서 48px·라벨 숨김. 토스트는 `--toast-bottom`(아래 오버레이 높이 + 8px)로 버튼 위에, `HistorySheet`는 네이티브 `<dialog>.showModal()`. 지난 대화는 `HistorySheet`(하단 시트 70%). `VideoStage`는 보이는 비율 min(화면비/영상비, 영상비/화면비)이 0.6 미만이면(`cover`로 40% 넘게 잘림) `contain`으로 바꾸고(ResizeObserver·`loadedmetadata`), 응답 대기 3-dot 전체 오버레이는 없앤다. viewport `interactive-widget=resizes-content`.
- 화면(D26): 전체 높이(`h-dvh`, 전역 헤더 없음), 상단 바에 상대 이름(`contact_name`)·통화 시간(`clock`, ready 순간부터). 끝내면 `navigate('/')` + 토스트 "통화를 마쳤어요 · m분 s초"(연결된 통화만).
- 통화 끊기 알림(D30 리뷰): `CallPage.hangUp(sid)`가 세션당 한 번(`endedSidRef`) `api.endCall`을 보낸다 — `goHome`(종료 2단계·발신/오류 화면의 끊기·홈)과 언마운트 정리(뒤로 가기·다른 경로). 언마운트는 `setTimeout(0)` 뒤 같은 세션으로 다시 마운트되지 않았을 때만 보낸다(StrictMode 개발 이중 마운트에서 끊지 않게). 탭 닫기(`pagehide`)에서는 보내지 않는다 — 새로고침에도 발생해 진행 중인 응답을 끊기 때문(결정).
- `App.tsx`는 `<CallPage key={sessionId}/>`로 세션이 바뀌면 다시 마운트한다(이전 세션의 idle·대화가 섞이지 않게).
- `CallPage`는 화면 상태(status·loading·sending·messages·input)와 조각 연결만 맡는다:

| 조각 | 책임 |
|---|---|
| `hooks/useSessionSocket` | 세션 WS 1개 소유 — 메시지를 prep·jobs의 `handleMessage`로 분배 |
| `components/VideoStage` (forwardRef) | 비디오 3개(idle/resp-a/resp-b, D31 — 예전 4개). **idle(D31)**: `<video loop muted playsInline preload="auto">` 하나(autoPlay 없음)가 맨 아래에서 늘 opacity 1로 계속 돈다 — 교체·무작위·더블 버퍼 없음. `loadIdle`은 목록의 첫 URL만 blob으로 받아(되감기가 로컬이라 이음매가 짧음, 여러 개면 이행 못 한 옛 연락처 — 첫 클립만) `src`로 두고 `play()`(거부돼도 다음 `resumeIdle`에서 다시), 새 src로 바꾼 뒤 옛 blob 해제. `resumeIdle` — 브라우저가 idle을 멈췄으면 이어서 재생: 화면이 다시 보일 때(`visibilitychange`), 조각 사이 idle로 돌아갈 때, 턴이 끝날 때. idle 오류·멈춤이어도 화면을 비우지 않는다. idle ↔ 응답 전환은 **응답 영상만** opacity 300ms로 나타났다 사라진다(idle은 아래에서 계속 움직임 — 예전엔 둘 다 반투명한 순간이 있었다). 무대는 검은 배경이고 poster가 없어 첫 화면은 idle 첫 프레임까지 약 0.1초 검다(76~102ms, 예전과 같음). 핸들 `loadIdle(urls, signal)` · `enqueueResponse(url, onStart, gate)` · `sealResponse()` · `endResponse()`. **응답 조각 큐(D30)**: 조각 하나가 재생되는 동안 다음 조각을 마지막에 뜬 resp 버퍼의 반대쪽에 `preload="auto"`로 미리 로드하고, 앞 조각 `ended` 뒤 다음 조각이 `canplay`(readyState ≥ 3) + gate(음성 디코드)를 마치면 `play()` → `playing`에서 크로스페이드 없이 즉시 교체(`transition: none` — 같은 얼굴·자세라 이중 노출 방지) + `onStart`(소리 시작). 다음 조각이 아직이면(큐가 비었으면 바로, 큐에 있지만 재생 준비가 덜 됐으면 `IDLE_FALLBACK_MS` 250ms 뒤 — 끝난 조각의 마지막 프레임에 멈춰 있지 않게, 그 사이 `playing`이 오면 취소) idle로 돌아가 기다리고, 오면 idle에서 크로스페이드로 이어 간다. 재생이 기다리는 큐 머리 조각이 `HEAD_WATCHDOG_MS` 20초 안에 시작하지 못하면(`canplay`·`error`가 끝내 안 옴) 버리고 다음으로(`dropHead` — 영상을 멈추고 `src`를 비워 숨은 채 재생되지 않게, 소리는 `playing`에 묶여 있어 나지 않음, 리뷰 HIGH). 20초는 음성 로드 제한(`useWebAudio` 15초)보다 길어야 해서다 — 짧으면 음성만 늦은 조각을 통째로 버린다(재리뷰 LOW, 처음 12초). 버린 조각의 글은 자막(응답 전문)에 그대로 남는다. 재생 불가 조각(`error`·`play()` 거부)도 `dropHead`로 건너뛰고, 봉한 뒤 큐가 비면 한 조각이라도 틀었으면 `onResponseEnded`, 하나도 못 틀었으면 `onResponseError`(턴마다 한 번). 턴 토큰으로 늦은 gate·`play()` 콜백을 무시 |
| `hooks/useWebAudio` | 응답 음성 `decodeAudioData` 재생, AudioContext는 제스처 안 동기 unlock. `loadAudio`는 지금 나는 소리를 멈추지 않고(앞 조각이 말하는 동안 다음 조각 선디코드), `playBuffer`는 이전 소리만 멈추고, 진행 중 디코드 무효화는 `stopAudio()`(턴 끝·통화 종료)만 한다(D30) |
| `hooks/useJobRunner` | `submit`→`POST /api/message`→WS `job_stage`(중복 단계 무시, 첫 조각 뒤 무시)·`job_segment`·`job_complete`. `busy`는 전송부터 재생 종료 `finish()`까지(job_id 받기 전 구간 포함 — 이중 전송 창 제거). WS 미연결 1.5s 폴링, 연결 중에도 5s 안전 폴링(재연결 사이 유실 대비). **조각(D30)**: WS·폴링 `segments`·완료 `segments` 어디서 오든 index 순서대로 한 번씩 `onSegment` — WS `job_segment`는 바로 다음 차례만 받고, 그보다 큰 index가 오면(소켓이 끊겼다 붙어 중간 조각을 잃음) 건너뛰지 않고 즉시 `/api/status`를 한 번 조회해 순서대로 채운다(공백마다 한 번 — `gapCheckedRef`, 주기 폴링은 그대로, 실패하면 다음 주기·완료 목록이 채움, D30 리뷰), `onDone({responseText})`은 "더 올 조각 없음"(그 전에 못 넘긴 조각부터). 조각 없는 done은 실패("응답을 만들지 못했어요…"), 조각을 넘긴 뒤 온 error는 전달된 것까지로 끝. job_id보다 먼저 온 조각·완료 메시지는 job별 목록으로 보관 후 순서대로 처리(즉시 실패 경합) |
| `hooks/useVoiceInput` | §11 반-이중 루프·B1~B5, `resume()`은 응답 종료·작업 오류 뒤 음성 모드면(음소거가 아니면) 다시 청취, `mute()`·`unmute()`(D29) |
| `CallCaptions`(`lastExchange`) · `CallControls`(+`InsecureContextNotice`) · `HistorySheet`(+`ChatLog`) · `TextInputBar`(forwardRef, `maxLength=500`) | 표시 전용 (D28, `VoicePanel`·`ModeToggle` 삭제) |
- 응답 영상 muted + Web Audio. 조각마다 음성은 `useWebAudio.loadAudio`(15s 제한)로 디코드하는 동안 영상도 병렬로 로딩하고(`enqueueResponse(url, onStart, gate)` — gate = 디코드), 차례가 오고 둘 다 준비되면 `play()` → `playing` 이벤트에서 `playBuffer`로 시작한다(LOG D25 — 예전엔 `canplay` 뒤에야 fetch·디코드를 시작해 소리가 늦었다). 두 조각의 소리는 겹치지 않는다(`playBuffer`가 이전 소리를 멈춤). resp 버퍼의 `canplay`·`playing`·`ended`·`error` 리스너는 마운트 때 한 번 달고, 큐 머리 조각인지로 판단한다. `endResponse()`는 대기·재생 중 조각과 타이머(idle 대기·감시)를 모두 버리고 두 resp 버퍼를 멈춘다. 남은 한계: 재생 중인 조각 자체가 멈춰 `ended`가 오지 않으면 턴이 끝나지 않는다(D30 이전부터, 감시는 시작 전 조각만 본다). 콜백은 ref 미러(재연결·재생성 없음). (D30 전에는 응답 영상 1개를 작업 완료 뒤 `playResponse`로 한 번 틀었다.)

## 6. 배포 / 서버 / CORS
- 프로덕션은 FastAPI가 `frontend/dist`를 서빙(CORS 없음), 개발은 Vite proxy.
- 라우트 순서: `/api`·`/media`·`/ws` → `/assets` → SPA 폴백(`commonpath` 탈출 차단).
- 단일 인스턴스 전제(`_ws_connections`·`_sessions`·`max_workers=1` 프로세스 로컬). HTTPS는 키·음성의 전제(NFR-5).

### 6.1 배포 하드웨어 검토 — DGX Spark(GB10) (LOG D35, 2026-12-06)
> **결론**: 지금 코드를 그대로 GB10으로 옮기면 응답 조각을 만드는 속도는 **0.8~1.6배(중심 1.2배)**, 동시 통화는 **1건 그대로(가장 좋게 잡아야 2건이 경계선)** 로 추정한다. 음성 합성은 CPU 덕에 1.2~2.4배 빨라지지만, 영상 생성은 GPU에 묶여 있고 GB10의 GPU는 이런 연산(fp16 합성곱)에서 RTX 2080 Ti의 0.6~1.2배다. 128GB 메모리는 지금 코드에는 보탬이 되지 않는다. **GB10 수치는 모두 공개 벤치마크에서 옮겨 온 추정이며 측정이 아니다**(장비 없음, 출처는 LOG D35). 코드는 바꾸지 않았다.

**(1) 현 서버 실측 — 통화 K건이 같은 순간에 말을 보냄** (RTX 2080 Ti · i7-7820X, 2026-12-06, K = 1·2·3 × 2회 = 12턴 48조각. 질문이 "자세히 말해 줘"류라 답이 조각 3~5개 · 음성 10.4~24.4초로 긴 편이다)

| 보낸 순서 | 줄 선 시간(전송 → 작업 시작) | 전송 → 첫 말 | 전송 → 완료 |
|---|---|---|---|
| 1번째 (6턴) | 0초 | 6.2~8.4초 (LLM 0.8~2.9초인 4턴) · 13.5초(LLM 8.2초) · 37.8초(LLM 31.0초) | 21.3~49.6초 |
| 2번째 (4턴) | 24.4~33.7초 | 32.0~40.9초 (평균 36.6초) | 50.6~58.3초 |
| 3번째 (2턴) | 50.6~57.2초 | 58.5~62.4초 | 71.2~71.5초 |

- 턴 단위로 완전히 줄을 선다 — 뒤 통화는 앞 통화의 턴이 LLM까지 포함해 끝나야 시작한다(`_gpu` 워커 하나, §3.3).
- LLM 12턴: 0.77~1.37초 8번, 2.66·2.88초 2번, 8.18초·31.03초 각 1번(원인 미확인 — 키 풀의 대기·타임아웃으로 보임). LLM을 GPU 워커 안에서 부르므로 그동안 다른 통화도 멈춘다.

**(2) 단계별 부하** (같은 측정, 250ms 표본 — `nvidia-smi` · 서버 프로세스 CPU 시간)

| 구간 | GPU 사용률 | GPU 전력 | 서버 프로세스 CPU | 뜻 |
|---|---|---|---|---|
| 음성 합성만(턴 첫 조각, 116표본) | 평균 23% · 중앙 24% · 90% 값 38% | 평균 84W (대기 중앙 70W) | 1.0코어, 가장 바쁜 스레드 100% | **CPU 쪽에 묶임** — GPU 커널이 도는 시간은 1/4뿐이고 나머지는 파이썬 루프와 커널 띄우기(Windows 드라이버 몫 포함)다 |
| 영상 + 다음 조각 음성(889표본) | 평균 59% · 중앙 67% · 90% 값 92% | 평균 193W · 90% 값 294W | 평균 2.9코어 + ffmpeg 0.5코어 | 영상 생성기가 GPU를 채운다 |

- 조각을 만드는 시간 ÷ 조각 음성 길이: 첫 조각 음성 합성 0.70(0.64~0.75), 첫 조각 준비 1.36(1.31~1.42), 둘째부터 준비 간격 1.25(1.2~1.3) — D30의 1.22~1.29와 같다. 아래 추정은 **음성 1초당 음성 합성 0.68초 + 영상 0.57초 = 1.25초**로 본다(겹쳐 돌려도 합과 같다. 까닭 — 같은 CUDA 스트림에 줄을 서는지, GIL인지 — 은 확인하지 않았다).
- GPU 메모리 사용: 측정 내내 10.4GB / 11.3GB(중앙 10,381MiB) — 남는 것이 0.9GB쯤이다.

**(3) GB10 공개 자료** (2026-12-06 조사. "환산"은 두 출처를 한 카드로 이은 것)

| 항목 | 수치 | 2080 Ti · i7-7820X 대비 | 성격 |
|---|---|---|---|
| GPU — fp16 합성곱 추론(YOLO11 m·x, 배치 16) | GB10 172·82장/초, RTX 3090 397·165 | 3090의 0.43~0.50배 | GB10 직접 측정(카드마다 호스트가 다름) |
| GPU — SDXL 30스텝(ComfyUI, 10분 연속) | GB10 4.98장/분, RTX 5070 Ti 9.84 | 5070 Ti의 0.51배 | 직접 측정 |
| GPU — Real-ESRGAN(순수 합성곱, 같은 362프레임) | GB10 316초, RTX 5090 약 109초 | 5090의 0.34배 | 직접 측정 |
| 2080 Ti로 잇는 고리 | RTX 3090 = 2080 Ti의 1.41배(ResNet50 fp16) · 1.45배(SD 1.5 TensorRT) | GB10 ≈ 2080 Ti의 **0.6~1.2배**(대부분 0.6~1.0배) | 환산 — GB10과 2080 Ti를 같은 조건에서 잰 자료는 없다 |
| 메모리 대역폭 | GB10 273GB/s(CPU·GPU가 같이 씀), 2080 Ti 616GB/s | 0.44배 | 제원 |
| CPU 단일 스레드(Geekbench 6) | GB10 3123, i7-7820X 1415 | 2.2배 (PassMark 대리 지표로는 1.76배) | 직접 측정(7820X는 집계값) |
| CPU 여러 스레드 x264(Phoronix, 1080p) | GB10 203.9fps, i7-7820X 92.0fps | 2.2배 | 환산(같은 시험) |
| XTTS v2 (DGX Spark GPU) | RTF 0.2~0.4 — 3초 음성 1.1초, 7초 음성 1.5초 | 지금 0.66~0.70의 1.7~3.5배 | 포럼 사용자 1명의 보고, 조건 미상 |
| GPU 나눠 쓰기(CUDA MPS) | 인스턴스 2개: 총 처리량 +10%, 토큰당 시간 156 → 290ms | — | LLM 사례 |
| 큰 배치 | 큰 합성곱 망에서 배치 1 → 16 이득 1.0~1.1배 | — | 위 YOLO11 측정 |
| 하드웨어 인코더 | `h264_nvenc` 동작(드라이버 580) | — | 속도 자료 없음 |
| 오래 돌릴 때 | 리뷰 2건은 속도 저하 없음(GPU 82~84°C). 포럼에는 전원 어댑터 문제로 GPU 클록이 묶여 속도가 절반이 된 사례(전원을 뽑았다 꽂아 풀림) | — | |
| 가격 | 128GB 본체 $6,950(2026-10-02부터, 출시가 $3,999) | — | 보도 |

- 자료가 없는 것: SadTalker·face-vid2vid·conv3d를 GB10에서 잰 값, GB10과 2080 Ti를 같은 조건으로 잰 합성곱 시험, 다른 모델과 GPU를 같이 쓸 때의 XTTS, 작은 화면 libx264 `veryfast`, NVENC 속도.
- "GB10 = RTX 5070급"은 코어 수(6,144)와 NVIDIA 자체 도표(GB10만 NVFP4 양자화)에서만 맞는다. fp16으로 독립 측정한 SDXL은 데스크톱 5070의 0.65~0.69배(환산)다. 2080 Ti에는 FP4·FP8 경로가 없고 SadTalker는 fp16이라 fp16 수치가 맞는 기준이다.

**(4) 단계별 추정**

| 단계 | 지금(음성 1초당) | 묶인 곳(실측) | GB10 배속: 낮음 · 중심 · 높음 | 근거 |
|---|---|---|---|---|
| LLM(Gemini) | 턴당 0.8~1.4초 | 바깥 API | 변화 없음 | — |
| 음성 합성(XTTS) | 0.68초 | CPU 쪽(GPU 23%) | 1.2 · 1.8 · 2.4 | CPU 몫 77%에 단일 스레드 1.76~2.4배, GPU 몫 23%에 0.6~1.2배를 차례로 넣으면 1.2~1.95배. GPU 몫이 CPU 일에 가려진다고 보면 1.76~2.4배. 포럼 보고(1.7~3.5배)와 겹치는 1.8을 중심으로 잡았다. Windows → Linux로 커널 띄우는 값이 줄면 더 높을 수 있다(미확인) |
| 영상 생성(SadTalker 생성기 fp16) | 0.57초 | GPU(생성기가 영상 시간의 약 95% — §3.2) | 0.6 · 0.9 · 1.2 | (3)의 환산. 합성곱 망(YOLO11) 고리만 보면 0.6~0.7배, SDXL 고리는 0.8~1.0배라 0.9는 넉넉한 쪽이다 |
| 인코딩(libx264, 따로 도는 프로세스) | 0.5코어 | CPU | 1.7~2.5 | 임계 경로가 아니라 합계에 넣지 않는다 |
| **합계(지금 코드)** | **1.25초** | — | **1.52초(0.8배) · 1.01초(1.2배) · 0.76초(1.6배)** | 0.68 ÷ 음성 배속 + 0.57 ÷ 영상 배속 |
| 전송 → 첫 말(LLM 1.0초 · 첫 조각 음성 4.3초) | 6.8초 | — | 8.1초 · 5.7초 · 4.5초 | 1.0 + 4.3 × 합계 × 1.09(턴 첫 조각 1.36 ÷ 1.25) |

- 합계가 1을 넘으면 만드는 속도가 말하는 속도보다 느려 조각 사이에 말 없는 틈이 남는다(지금 1.25 — §3.2의 알려진 한계). 중심 추정 1.01은 겨우 실시간이다. 시뮬레이션으로는 2초 넘는 틈이 있는 답이 지금 31% → 중심 7%(낮음 72% · 높음 1%).
- 낮은 쪽이면 지금보다 느리다 — 영상 단계가 느려지는 몫이 음성 단계가 빨라지는 몫보다 크다. 영상 중심값을 0.75로 잡으면 합계 1.14초(1.1배)다.
- 음성 합성이 아무리 빨라져도 영상이 그대로면 합계는 0.57 ÷ 0.9 = 0.63초 밑으로 내려가지 않는다(최대 2.0배) — 결론이 뒤집히지 않는다.

**(5) 동시 통화 수 — 대기열 시뮬레이션** (GPU 한 대를 통화 N건이 나눠 씀, 24회 평균)
- 가정: 답 = 조각 2~3개(음성 9~14초 — 조각 길이는 실측 48개에서 뽑음), 다 듣고 4~12초 뒤 다시 말함. LLM은 0.8~1.4초(85%) · 2.5~5.5초(15%)로 넣었다 — 실측의 8.2초·31.0초 턴은 뺐고 2.5~5.5초 띠는 실측 2.7·2.9초(이번)와 5.2초(D30)를 덮게 잡은 가정이다.
- 기준: NFR-7 "전송 → 첫 말 10초 이내"인 턴이 **85% 이상**(지금 혼자 통화할 때 89%와 비슷한 수준). 85~87% 칸은 경계선이다(반복마다 ±2%p쯤 흔들린다).
- 검증(턴 단위 줄 서기만): 동시에 보낸 긴 답 K건에서 2·3번째 통화 첫 말이 모형 32.2 · 57.7초, 실측 32.0~40.9(평균 36.6) · 58.5~62.4초. 번갈아 처리·별도 프로세스 정책과 사용자 행동은 검증하지 못했다.

전송 → 첫 말: 중앙값 / 95% 값 / 10초 안 비율

| 서버 · 코드 | 통화 1건 | 2건 | 3건 | 4건 |
|---|---|---|---|---|
| 지금 서버 · 지금 코드 | 7.3초 / 11.1초 / 89% | 11.2 / 19.7 / 40% | — | — |
| GB10 낮음 · 지금 코드 | 8.7 / 12.6 / 79% | 15.4 / 24.7 / 16% | — | — |
| GB10 중심 · 지금 코드 | 6.1 / 9.7 / 96% | 8.1 / 16.1 / 67% | 19.6 / 28.5 / 2% | — |
| GB10 높음 · 지금 코드 | 4.9 / 8.1 / 100% | 5.5 / 12.8 / 87% | 11.7 / 19.2 / 35% | — |
| 지금 서버 · ①·② | 7.3 / 11.1 / 89% | 8.6 / 13.8 / 67% | 13.0 / 19.5 / 24% | — |
| GB10 낮음 · ①·② | 8.7 / 12.6 / 79% | 10.5 / 16.6 / 44% | 16.2 / 23.7 / 10% | — |
| GB10 중심 · ①·② | 6.1 / 9.7 / 96% | 6.9 / 11.4 / 87% | 9.8 / 15.6 / 52% | 14.2 / 20.5 / 13% |
| GB10 높음 · ①·② | 4.9 / 8.1 / 100% | 5.2 / 9.1 / 98% | 6.7 / 11.3 / 89% | 9.7 / 14.9 / 54% |
| 지금 서버 · ①~③ | 7.5 / 11.3 / 87% | 7.8 / 12.3 / 80% | 8.8 / 14.5 / 65% | 12.2 / 19.0 / 27% |
| GB10 낮음 · ①~③ | 9.2 / 13.4 / 72% | 10.4 / 17.7 / 45% | 19.0 / 28.3 / 4% | — |
| GB10 중심 · ①~③ | 6.5 / 10.2 / 94% | 6.9 / 12.2 / 83% | 9.3 / 16.0 / 58% | 15.9 / 23.5 / 9% |
| GB10 높음 · ①~③ | 5.2 / 8.5 / 99% | 5.4 / 9.6 / 96% | 6.3 / 11.8 / 88% | 8.6 / 14.8 / 66% |

- 구조 변경 = ① LLM 호출을 GPU 워커 밖(I/O 풀)으로, ② 턴이 아니라 조각 단위로 통화를 번갈아 처리, ③ 음성 합성을 통화마다 별도 프로세스(코어 하나씩)로 돌리고 GPU 줄에는 영상만 세움.
- 읽는 법(85% 기준 통화 수): **지금 코드** — 지금 1건 → GB10 1건(높음에서만 2건이 87%로 경계선, 낮음이면 혼자여도 79%로 지금보다 못하다). **①·②** — 지금 서버 1건(2건일 때 40% → 67%), GB10 중심 2건(87%, 경계선) · 높음 3건. 다만 통화끼리 조각을 번갈아 만들어 조각 사이 틈이 늘어난다. **①~③** — 지금 서버 1건(2건 80%), GB10 중심 1건(2건 83%) · 높음 3건. ③은 첫 말보다 틈을 줄인다(지금 서버 혼자일 때 2초 넘는 틈 31% → 5%).
- ③은 **검증하지 않은 가정** 위의 값이다: 음성 합성 프로세스끼리 서로 늦추지 않고, 영상에는 음성 합성의 GPU 몫 27%(0.23 × 0.68 ÷ 0.57)가 얹힌다. Linux의 MPS로 커널이 겹쳐 돈다고 낙관해 15%로 잡으면 2건이 지금 서버 86%(경계선) · GB10 중심 88%, GB10 높음은 3건 92%다. 지금 겹쳐 돌려도 합과 같은 까닭을 모르므로 프로세스를 나눠도 풀리지 않을 수 있다. GB10의 단일 스레드 2.2배는 성능 코어(Cortex-X925) 10개에만 해당한다.
- 최악(모두 같은 순간에 말함, 보통 답): 2번째 통화의 첫 말이 지금 23.4초 → GB10 중심 19.5초, 3번째 39.1초 → 32.5초 — 어느 쪽이든 10초를 크게 넘는다(지금 코드).
- 민감도: 사용자가 느리게 말해도(8~20초) 통화 수는 같다. 답이 길면(조각 3~5개) GB10 높음 · 지금 코드가 1건으로, 높음 · ①~③이 2건으로 내려간다.

**(6) 128GB 메모리** — 지금 코드에는 보탬이 되지 않는다: 모델 한 벌(XTTS + SadTalker)을 모든 통화가 같이 쓰고 통화마다 늘어나는 것은 작은 캐시뿐이라, 동시 통화 수를 막는 것은 메모리가 아니라 GPU 연산(영상)과 CPU 쪽(음성 합성)이다. 프로세스를 여러 개 띄워도 GPU는 하나라 영상 처리량은 늘지 않는다((3)의 MPS · 큰 배치 자료). 다만 구조 변경 ③은 프로세스마다 XTTS를 한 벌씩 올리므로(한 벌 2~3GB로 어림 — 재지 않음) 메모리가 든다 — 지금 서버(남는 VRAM 0.9GB)에서는 ③을 그대로 하기 어렵고, GB10의 메모리는 ③을 할 때 비로소 쓸모가 있다.

**(7) 이식** — Arm64(aarch64) + CUDA로 옮길 수는 있어 보인다. 예상 공수는 **3~7일**(같은 버전 고정으로 그대로 옮길 때의 추정). GB10에서 돌려 본 것은 없다 — 휠이 있는지는 PyPI·PyTorch 색인에서 확인했고 동작은 미확인이다.
- 그대로 되는 것: 지금 고정한 버전(Python 3.10 · torch 2.11.0 / torchvision 0.26.0 / torchaudio 2.11.0 · numpy 1.26 · scipy 1.11 · scikit-image 0.21 · opencv-python 4.8 · numba · transformers 4.36.2)은 모두 linux-aarch64 cp310 휠이 있다. `backend/`·`scripts/` 코드에 Windows 전용 가정(드라이브 문자 · 경로 구분자 · subprocess 플래그)은 없다. 번들 ffmpeg(imageio-ffmpeg 0.6.0 aarch64)에 libx264 · AAC · libmp3lame이 들어 있다.
- 꼭 바꿀 것: ① PyTorch를 `cu128`이 아니라 **`cu130`** 색인에서 설치한다 — cu128 휠의 NVRTC 12.8은 GB10(sm_121)용 JIT 컴파일을 못 해, XTTS가 화자 임베딩을 낼 때 쓰는 GPU 멜 스펙트로그램에서 실패할 것으로 본다(다른 TTS 프로젝트들의 보고 — 이 앱에서는 미확인). ② DGX OS 기본 Python 3.12를 쓰지 않는다 — TTS 0.22.0은 3.12 미만만 받고 scikit-image 0.21.0은 cp312 휠이 없다. ③ 시스템 ffmpeg을 깐다(SadTalker 원래 경로가 `os.system("ffmpeg")`).
- 가장 큰 위험은 Arm이 아니라 **git 밖에 있는 상태**다: `.venv` 안에서 손으로 고친 basicsr(`functional_tensor` import 한 줄), gitignore된 SadTalker 클론(upstream `cd4c046`)의 커밋 안 된 수정 4곳(그중 numpy 호환 2곳이 앱 경로), 체크포인트(`SadTalker/checkpoints` · `gfpgan/weights`), XTTS 모델 캐시와 첫 내려받기 때의 라이선스 동의 입력(`COQUI_TOS_AGREED`), `requirements.txt`에 없는 PyTorch · TTS 설치 순서.
- 모르는 것: SadTalker를 DGX Spark에서 돌린 공개 사례가 없다. fp16 고속 경로와 2080 Ti에 맞춘 렌더 설정(`RENDER_*`)이 GB10에서 어떻게 도는지도 자료가 없다. `h264_nvenc`는 Spark에서 동작한다는 보고가 있으나 번들 ffmpeg 0.6.0에는 없다(0.8.2에는 있다).
- 이 경로에서 import되지 않는 의존성(옮길 때 빼도 됨): dlib-bin · face_alignment · resampy · ffmpeg-python.

**(8) 권고** (코드 변경은 이 검토의 범위 밖 — 사용자 결정)
1. 속도와 동시 통화 수가 목적이면 GB10 이전을 권하지 않는다 — 이 앱에서 가장 무거운 영상 생성이 GPU 연산에 묶여 있는데 GB10의 GPU는 2080 Ti와 비슷하거나 느리다.
2. 장비보다 구조가 먼저다 — 지금 서버에서 ①·②는 작은 변경이고 장비 값이 들지 않는다(추정: 2건일 때 10초 안 40% → 67%). ③은 VRAM이 빠듯하니 먼저 XTTS 프로세스 하나를 따로 띄워 영상·음성이 서로 얼마나 늦어지는지와 메모리를 재 본다. 영상 값을 더 줄이는 지렛대로 `RENDER_FRAME_STEP` 4가 남아 있다(영상 RTF 0.57 → 0.43, §3.2 실측 — 화질은 눈으로 확인 필요).
3. 장비로 늘리려면 GPU 연산이 큰 카드가 맞다 — 같은 고리로 RTX 3090 ≈ 2080 Ti의 1.4배, RTX 4090 ≈ 2.6배(SD 1.5 TensorRT fp16, 한 출처). 음성 합성은 단일 스레드가 빠른 CPU가 맞다.
4. GB10을 이미 갖고 있거나 다른 까닭(소형 · 대기 전력 31.5W · 로컬 LLM)으로 쓴다면 (7)의 이식과 구조 변경을 함께 해야 1~2건이다. 사기 전에 가장 값진 확인은 GB10을 빌려 SadTalker 생성기(fp16 · 배치 8)의 초당 프레임 수를 재는 것이다 — 가장 넓은 범위(영상 0.6~1.2배)가 여기서 정해진다.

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
- 단위 테스트(unittest, GPU·네트워크 불필요): `.venv/Scripts/python.exe -m unittest discover -s backend/tests` — `test_llm.py`(키 풀 12), `test_persona.py`(파서·폴백 10 · 기본 말투(D33) — 분석 없으면 친근한 말투 블록과 규칙 1·말투 필드가 있으면 예전 프롬프트 그대로·요약만 있어도 기본 말투·정적 폴백에는 블록 없음 4 · 분석된 프롬프트가 예전과 같음(기준 문자열) 1 — 24; D34 +9 — 프리셋 블록·`normalize_*`·`character` 블록·말투 요약이 있으면 예전과 같음 등), `test_media.py`(사진 정규화·무음 검출·참조 음성·m4a(색인 끝 포함)·겹침 병합·팰린드롬 16 · 브라우저 녹음 형식(D33) — Chrome WebM/Opus·Safari 조각난 MP4/AAC가 목소리 샘플로 받아짐 2 — 18), `test_tts.py`(텍스트 정규화·후처리 4), `test_guest_store.py`(저장 왕복·ID 형식·디스크에 프롬프트/대화 없음·이름만 프롬프트·재시작 정규화·한도/정렬·남의 게스트 차단·삭제 후 늦은 저장 차단·지워진 게스트에 연락처 거부·rmtree 락 밖·고아 정리·만료 11 · 예전 JSON의 `idle_version`·`idle_migrate_failures` 기본값 1(D31) · `speech_style`·`character` 저장·예전 파일 기본값·공개 JSON(D34 +3) — 15), `test_server.py`(미디어 화이트리스트·게스트 API/쿠키·업로드 제한(청크 포함)·WS 4404(남의 세션 포함)·연락처 → 첫 통화 비춤 → 다시 걸기 즉시 ready(idle 1회)·대화 없는 연락처·한도/입력 오류·남의 게스트 404·실패 연락처 재준비·삭제 시 세션 정리·메시지 검증·`job_stage` 순서·실패 롤백·만료(소유·게스트 만료)·교차 사이트 쓰기 403·빈 owner·삭제 경합(걸기·업로드)·SadTalker 문구 비노출·파일 없는 성공 → error · 조각 계약 — 미디어 이름 `_<nn>`·옛 이름 404, `job_stage`×3 → `job_segment`×2 → `job_complete`, 진행 중 `/api/status` 조각, 부분 결과 history 교체, 조각 0개 실패·롤백, 리스너 셋째 인자 · 통화 끊기 `EndCallTests` — 소유자만·404·두 번 200·세션 유지, 첫 영상 중 끊기 → done·조각 1개, 첫 조각 전 끊기 → error·롤백, 대기 중 턴 취소 → LLM 생략, TTS 스레드 SystemExit → error 5 · idle 이행(D31) — 예전 연락처 다음 통화에 교체, 생성 실패·교체 실패면 예전 idle 유지·통화 진행, 이행 중 재시작해도 예전 idle 사용 가능, 연달은 두 통화는 한 번만, 실패 재시도는 새 버전 기록·잔여물 삭제, 폴백·고속 경로 끔이면 버전 1, 2회 실패 뒤 중단·성공 시 초기화, 고속 경로 없으면 세지 않고 건너뜀, 새 연락처는 이행 안 함 11 · `POST /api/contacts`의 `speech_style`·`character` 처리(D34 +2) — 55), `test_pipeline.py`(`split_segments` — 이으면 원문·모든 조각에 말할 글자·최소/최대 길이·문장 끝을 넘지 않음·결정적·잘게 쪼개지 않음·예측 틈 2초 미만·짧은 응답 한 조각·짧은 첫 문장·줄바꿈·쉼표 우선·꼬리 묶기·이모지/기호·닫는 따옴표/괄호 앞 문장 끝·전각 부호 25, `run_turn` — 조각 파일명·단계 순서·첫/둘째 조각 TTS·영상 실패·`should_stop`(시작 전·첫 음성 대기 중·첫 조각 뒤·다 보낸 뒤)·생산자 join·선행 상한·SystemExit 감싸기·막힌 생산자 정리 17 — 42), `test_render.py`(`feather_mask` 5 · `paste_rect` 6 · `expand_frames` 7 · `encoder_args` 2 · `render_video`를 실제 ffmpeg·가짜 생성기로 — step별 프레임 수·크기, 1프레임, 자리만 칠함, 오디오 스트림 유무, 빈 계수, 쓸 수 없는 경로·없는 인코더 → `RenderError` + 프로세스 남지 않음 8 · 인코더 프로세스 — stderr 파일·꼬리, kill 뒤 wait·모두 닫힘 2 · idle(D31) — `idle_motion`·`blink_ratio`·`blink_starts`·`idle_coeff` 16 — 46), `test_avatar.py`(고속 경로 성공·`frame_step` 전달·`RenderError`/아무 예외 폴백·`FAST_RENDER` 끔·`FaceNotFoundError` 전파·둘 다 실패 → `AvatarError`·keypoint import 실패면 고속 경로 생략 8 · idle(D31) — 새 방식 1개·기본 개수 1·실패 시 그 클립만 잡음 팰린드롬·고속 경로 없으면 바로 예전 방식·`legacy_paths`·`fallback=False`·얼굴 없음 전파·`fast_render_unavailable` 8 — 16 — `render_video`·SadTalker 는 목) — 합계 232(D34; D33 218; D31 211; D30 175). `test_render.py`는 torch(CPU)를 import하고, 그 안의 `render_video` 테스트는 ffmpeg(`media.get_ffmpeg_exe`)이 없으면 건너뛴다. 서버 import가 torch를 끌어오지 않아 약 1초.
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

> 구현 LOG D15. 분석 프롬프트 원문은 `backend/persona.py`(예전 `PERSONA.md`는 LOG D38에서 삭제).

### 12.0 설계 결정
- 분석은 `llm.get_client().generate(ANALYSIS_SYSTEM, [prompt], json_mode=True, max_output_tokens=4096, temperature=0.3, timeout=60)` — 키 풀 로테이션을 통화와 공유한다(D22).
- 분석 입력 컷은 서버 단일 출처(`PERSONA_ANALYSIS_MAX_CHARS=6000`), 서버가 항상 재슬라이스.
- `name`은 `Form("")` — 빈 값이면 분석 생략·정적 폴백(422 회귀 방지), 프론트가 필수 검증.

### 12.1 구성값
`PERSONA_ANALYSIS_MAX_CHARS = 6000` (§3.1).

### 12.2 심볼 (`persona.py`, D23에서 `pipeline.py`에서 분리)
```python
DEFAULT_SPEECH_STYLE   # D33 — 친근한 기본 말투 4줄. speech_summary 가 비면 build_call_persona_prompt 가
                       # "[말투 — 기본: 친근한 말투]" 블록으로 넣고 대화 규칙 1을 "위 친근한 말투를 처음부터 끝까지 지키세요."로 바꾼다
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
# _prepare_persona: 대화가 비면 호출하지 않는다(→ Contact.prompt() 이름만 기본 프롬프트 — 친근한 기본 말투 블록 포함, D33). logger.info("contact %s persona analyzed=%s", …)   # bool만
```
- 카카오톡 머리말: 실제 PC export 첫 줄은 `"OOO 님과 카카오톡 대화"`(`assets/sample_chat.txt`) — D23 전까지 패턴이 `님과의`만 잡아 머리말이 하나도 걷히지 않았다 → `님과의?`(서버·프론트 `chatFile.ts` 동일).

### 12.4 연락처 계약 (D26 전 `/api/session`)
§13.3 표. 응답에 페르소나 요약·어휘·대화 원문 미포함(DR-6/7). 디스크 `contact.json`에는 분석 필드(`persona_fields`)만 — 대화 원문·정적 폴백 프롬프트는 메모리(`Contact.runtime_prompt`)에만.

### 12.5 프론트 계약
- `lib/chatFile.ts`: `MAX_CHAT_CHARS = 6000`, `parseKakaoChatTail(raw, max?)`.
- FormData(`NewContactPage`): `photo`, `audio`, `chat_history`(선택 — 제출 시 1회 정규화, 비면 생략; 내 자료 경로는 ④ 대답이 "없어요"면 적어 둔 것이 있어도 생략 — D36), `name`(필수, ≤30자), `my_name`(선택, 빈 값 생략). 파일은 `readAsText(file, 'utf-8')`.
- 바로 녹음(D33): `hooks/useVoiceRecorder({minSeconds, maxSeconds, onDone(file, seconds), onError(message)})` → `{state: 'idle'|'starting'|'recording', seconds, start, stop, cancel}`. `recorderSupported()`는 `isSecureContext`·`getUserMedia`·`MediaRecorder`가 모두 있을 때만 true. `start()`는 클릭 핸들러 안에서 `getUserMedia({audio: {channelCount: 1, echoCancellation: false, noiseSuppression: true, autoGainControl: true}})`를 await 없이 바로 부르고(사용자 제스처), 형식은 `audio/webm;codecs=opus` → `audio/webm` → `audio/mp4` → `audio/ogg;codecs=opus` 중 `MediaRecorder.isTypeSupported`가 처음 true인 것(없으면 브라우저 기본값), 128kbps, 조각 없이 한 덩어리로 받는다. 결과는 `recording.{webm|m4a|ogg}` File이고 서버는 ffmpeg로 형식에 상관없이 읽는다 — 서버 계약은 그대로다(`audio`로 올림). 시도마다 번호를 매겨 늦게 끝난 `getUserMedia`·`onstop`은 마이크만 끄고 버린다. 끝내기·그만두기·오류·언마운트 어디서든 트랙을 모두 멈춘다. 5초 미만(`MIN_REC_SEC`)이면 버리고 오류 문구, 60초(`MAX_REC_SEC`)가 되면 저절로 `stop()`. 페이지가 가려지면(`visibilitychange` → hidden) 뒤 탭의 타이머 지연으로 60초를 넘기지 않도록 정상 `stop()` 경로로 녹음을 끝내고 결과를 남긴다. 녹음 결과도 업로드와 같은 크기 검사(30MB)를 거쳐 넘으면 "녹음이 너무 커요. 다시 녹음하거나 30MB 이하 파일을 골라 주세요."를 보인다. `NewContactPage`는 단계를 옮길 때 `recorder.cancel()`을 부르고 녹음기가 쉬지 않는 동안 이전·다음과 상단 뒤로 버튼을 `disabled`로 둔다(`components/PageHeader`의 선택 속성 `backDisabled`). 마이크를 켜는 중("그만두기")과 녹음 중("녹음 끝내기")은 한 버튼이 글자만 바꿔 포커스를 유지하고, 녹음이 어떤 이유로든 끝나면 포커스를 녹음 버튼으로 옮기며 화면 읽기 영역이 "녹음했어요 · N초"를 한 번 알린다.
- 기본 사진(D33): `NewContactPage`의 `DEFAULT_PHOTOS`(female/male → `/defaults/*.jpg`). 누르면 `fetch`한 blob을 `default-<key>.jpg` File로 만들어 올린 사진과 같은 `photo` 상태·미리보기로 쓴다. 없는 경로는 SPA 폴백이 index.html(200)로 답하므로 `blob.type`이 `image/*`인지 확인하고, 타일 `<img>`의 `onError`가 한 번이라도 나면 기본 사진 칸 전체를 숨긴다. 사진 고르기 번호(`photoReqRef`)로 늦게 끝난 받기·미리보기가 나중 선택을 덮지 않게 한다. 받기에 성공하면 이전 오류를 지우고 실패하면 `console.warn`으로 원인을 남긴다. 타일은 `role="radiogroup"`/`"radio"` + `aria-checked`, roving tabindex, 방향키로 옮긴다.
- 사진 바로 찍기(D36): `hooks/usePhotoCamera({aspect, onDone(file), onError(message)})` → `{state: 'idle'|'starting'|'live', mirrored, canSwitch, videoRef, start, switchCamera, capture, cancel}`. `cameraSupported()`는 `isSecureContext`·`getUserMedia`가 있을 때만 true. `start()`는 클릭 핸들러 안에서 `getUserMedia({audio: false, video: {facingMode: {ideal}, width: {ideal: 1440}, height: {ideal: 1080}}})`를 await 없이 부른다(사용자 제스처; `ideal`이라 맞는 카메라가 없어도 실패하지 않는다; 4:3으로 청하는 것은 16:9 프레임을 세로 3:4로 자르면 화면이 더 잘려 나가서다). 처음은 뒤쪽(`environment`)이고 `switchCamera()`가 앞쪽과 맞바꾸며(`live`일 때만 — 켜는 중에 또 열면 휴대폰은 두 카메라를 함께 열지 못한다) `start()`는 마지막으로 **열린** 쪽으로 연다(실패한 쪽은 기억하지 않는다). 화면이 `<video ref={videoRef} autoPlay playsInline muted>`를 `state`가 `idle`이 아닌 동안 그려 두면 훅이 effect에서 스트림을 붙이고, 첫 프레임(`loadeddata`/`playing`/`resize` + `readyState ≥ 2` + 너비 > 0)이 와야 `live`가 된다. `capture()`는 `live`일 때만 프레임 가운데를 `aspect`(가로/세로, 마법사는 3/4)로 잘라 캔버스 → JPEG(품질 0.92) `camera.jpg` File을 `onDone`으로 넘기고 카메라를 놓는다 — 미리보기 상자를 같은 비율 + `object-cover`로 그리므로 보이는 영역이 그대로 찍힌다(1280×720 → 540×720, 720×1280 → 720×960). 미리보기가 멈춰 있으면(`video.paused` — 자동 재생이 막힌 경우) 찍지 않고 그 누름으로 재생부터 한다. `mirrored`는 `track.getSettings().facingMode`가 `user`이거나 값이 없을 때(PC 웹캠) true — 화면이 미리보기만 좌우로 뒤집고 사진은 뒤집지 않는다. `canSwitch`는 트랙이 `facingMode`를 알려 주고 권한을 받은 뒤 `enumerateDevices()`의 `videoinput`이 둘 이상일 때만 true다(방향 없는 PC 웹캠은 `facingMode`로 다른 카메라가 열리지 않아 버튼을 보이지 않는다). 시도 번호로 늦게 끝난 `getUserMedia`·`toBlob`은 버리고(트랙은 끈다), 찍기·그만두기·오류·언마운트 어디서든 트랙을 모두 멈춘다. 페이지가 가려지면(`visibilitychange` → hidden) 스트림이 있을 때만 끄고 — 권한을 기다리는 동안은 권한 창이 가린 것일 수 있어 그대로 둔다 — 기다리는 사이 가려진 채로 스트림이 오면 켜지 않고 놓는다. 트랙이 저절로 끝나면(`onended`) "카메라가 꺼졌어요…"를 알린다. `OwnDataWizard`는 단계를 옮길 때 `camera.cancel()`을 부르고, 카메라가 켜진 동안 하단 이전·다음(`WizardNav`)을 그리지 않으며(누를 수 없는 막대가 "그만두기"를 가리지 않게) 상단 뒤로는 `disabled`로 둔다(녹음과 함께 `busy`). 미리보기 상자는 너비로 크기를 정한다(`w-[min(100%,33.75dvh,18rem)] aspect-[3/4]` — 높이 45dvh·24rem까지, 좁은 화면에서도 3:4 유지). 패널이 열리면 포커스를 "찍기"로 옮기고 패널을 화면 위쪽으로 올리며(`scrollIntoView`), 닫히면 "지금 사진 찍기"/"다시 찍기"로 돌려준다. "찍기"와 "카메라 바꾸기"는 켜지기 전에도 포커스를 받도록 `disabled` 대신 `aria-disabled`다. 화면 읽기 영역이 "카메라를 켜고 있어요" → "카메라가 켜졌어요" → "사진을 찍었어요"를 알린다. 서버 계약은 그대로다(`photo`로 올림).
- ④ 대답 고르기(D36): `OwnDataWizard`의 ④ 단계가 `hasChat`(기본 true = "있어요")을 갖고 고른 쪽만 그린다 — 대답 두 칸은 `role="radiogroup"`(단계 제목이 이름표)·roving tabindex·방향키(`shared.onRadioKeyDown`). FormData 규칙 — 있어요: `chat_history`(정규화한 대화) + `speech_style` / 없어요: `chat_history` 생략 + `speech_style`(고른 말투). 있어요인데 정규화한 대화가 비면 요청을 보내지 않고 문구를 보인다(`stepError(3)`). `speech_style`은 늘 보낸다(대화를 넣었으면 분석이 실패했을 때의 값). ④ 단계의 오류 상자는 대답 칸 바로 위에 그리고(다른 단계는 입력 아래), 오류가 생기거나 같은 문구로 다시 막히면(`blockedCount`) `scrollIntoView({block: 'nearest'})`로 보이는 곳에 둔다(`scroll-mt-20`·`scroll-mb-28` — 상단 머리말·하단 고정 버튼에 가리지 않게). 오류 상자는 `key={blockedCount}`로 새로 만들어 화면 읽기 프로그램이 같은 문구도 다시 읽게 한다. "적어 둔 대화는 쓰지 않아요…"는 보이는 문단과 함께 늘 있는 `aria-live` 영역으로도 알린다. 서버 `POST /api/contacts` 계약은 그대로다.
- 인물 프리셋(D34): `persona.CHARACTER_PRESETS`({"girl","boy"} — 아홉 살쯤 어린이 `[인물]` 블록 2~3줄), `build_call_persona_prompt(…, character="")`·`build_contact_prompt(…, character="")`는 `character`가 있으면 `[인물]` 블록을 더하고 `""`이면 출력이 바이트 단위로 같다. `Contact.character`(기본 `""`, 예전 파일 `""`, 공개 JSON 포함)를 저장하고 `POST /api/contacts`가 선택 form 필드 `character`(`""`|`"girl"`|`"boy"`, 모르는 값은 `""`)를 받는다. 말투 프리셋: `persona.SPEECH_STYLE_PRESETS`(friendly 친근한·cute 애교 많은·cheerful 씩씩하고 활발한·calm 차분하고 공손한 — 이름표 + 프롬프트 3~4줄, friendly 문구는 `DEFAULT_SPEECH_STYLE`과 같게). `build_call_persona_prompt(analysis, style="friendly")`·`build_contact_prompt(fields, name, my_name="", style="friendly")`는 말투 요약이 비었을 때만 `[말투 — 기본: <이름표> 말투]` 블록과 맞는 규칙 1을 넣고, 말투 요약이 있으면 출력이 바이트 단위로 같다(분석된 프롬프트 기준 문자열 테스트 유지). 모르는 style은 friendly. 정적 폴백(`build_persona`)은 style을 쓰지 않는다. `Contact.speech_style`을 저장하고 `POST /api/contacts`가 선택 form 필드 `speech_style`을 받는다(비었거나 모르는 값이면 friendly).
- 기본 목소리(D34): `frontend/public/defaults/voices/{girl,boy,female,male}-{1,2}.mp3`(모노 mp3, 10~25초)는 기본 경로의 미리듣기이자 연락처의 `audio`로 그대로 올라간다. `scripts/make_default_voices.py`가 XTTS v2 내장 화자(새로 내려받지 않음)로 한국어 문장을 두 문장씩 덩어리로 합성하고(문장별 합성은 짧은 문장을 늘어뜨림) 말 빠르기 3.5~7.0음절/초를 벗어나면 시드를 바꿔 다시 만든다. 어린이만 ffmpeg `asetrate`→`aresample`→`atempo`로 음높이·포먼트를 함께 올리고 어른은 변조하지 않는다. 사용(저장소 루트): `.venv/Scripts/python.exe scripts/make_default_voices.py`(8개 + 수치), `--clone`(통화 경로 복제 F0도), `--device cpu`(서버가 GPU를 쓸 때), `--only female-2`(하나만). 새 mp3는 임시 폴더에 만들어 검사(`--clone`이면 복제 검사 포함)를 통과했을 때만 저장소 파일을 바꾼다(아니면 "바꾸지 않았어요", 종료 코드 1). `--only`는 모르는 id를 거부한다(종료 코드 2). 발음이 맞는지까지는 걸러지지 않아 새로 만들면 듣거나 받아쓰기로 확인해야 한다(실제로 Ana Florence 시드 22·32가 말 빠르기는 정상인데 뭉개졌다).

| id | 내장 화자 | 올림 비율 | 파일 F0(Hz) | 복제 합성 F0(Hz) | 길이(초) |
|---|---|---|---|---|---|
| girl-1 | Daisy Studious | ×1.15 | 282.1 | 279.7 | 11.90 |
| girl-2 | Brenda Stern | ×1.24 | 271.0 | 252.8 | 14.55 |
| boy-1 | Gracie Wise | ×1.22 | 240.0 | 223.9 | 14.45 |
| boy-2 | Gitta Nikolina | ×1.18 | 227.8 | 221.4 | 14.96 |
| female-1 | Annmarie Nele | 없음 | 196.1 | 193.8 | 20.76 |
| female-2 | Sofia Hellen(시드 25) | 없음 | 176.7 | 177.2(live 응답 음성) | 20.65 |
| male-1 | Royston Min | 없음 | 106.3 | 104.5 | 21.39 |
| male-2 | Damien Black | 없음 | 92.0 | 90.9 | 18.86 |

  알려진 한계(D34 리뷰에서 받아들임): 대화를 넣었지만 분석이 실패한 연락처는 정적 폴백(`build_persona`)을 쓰므로 고른 말투가 적용되지 않고 서버 재시작 뒤에 적용된다. 화면은 "대화를 넣지 않으면"까지만 약속한다.

  8개 모두 앱의 Gemini 클라이언트로 받아쓰기한 결과가 원문과 일치했다(일회성 확인, 저장소에 없음). 사람이 귀로 듣지는 않았다. 라이선스: XTTS v2(Coqui Public Model License, 비상업).
- 기본 말투(D33): `persona.build_call_persona_prompt`가 `speech_summary`가 비면 `DEFAULT_SPEECH_STYLE` 블록을 넣는다(§12.2). 대화 내역이 없는 연락처(`build_contact_prompt`)와 저장된 필드에 말투 항목이 없는 연락처(요약만 있는 경우 포함)에 해당한다. 정적 폴백(`build_persona`)에는 넣지 않는다.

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
                                      speech_style(D34 — 없으면 "friendly", API 응답에 포함), character(D34 — 없으면 "", API 응답에 포함),
                                      state: preparing|ready|error, error,
                                      idle_version(D31 — 없으면 1), idle_migrate_failures(D31 — 없으면 0, API 응답에는 없음)}
                                      (idle_total 은 저장 안 함 — 읽을 때 IDLE_VIDEO_COUNT)
    source.jpg · ref_audio.wav       정규화본 (D25 prepare_*)
    idle_0.mp4 · _3dmm/  한 번 만든 대기 영상(D31부터 루프 1개 — 예전 연락처의 idle_1.mp4·잡음 wav는 이행 때 삭제)·3DMM 캐시 (wav는 서빙 안 함)
output/sessions/<sid>/               통화별 응답 wav/mp4 (TTL 1시간, 지금과 같음)
```
- 대화 원문과 원문이 든 정적 폴백 프롬프트는 디스크에 쓰지 않는다 — 연락처 객체의 메모리 필드로만 두어 서버가 살아 있는 동안의 통화에 쓴다. 재시작 뒤에는 저장된 분석 필드로 프롬프트를 다시 만들고, 분석이 없으면(말투 요약이 비어 있으면) 이름만 넣은 기본 프롬프트(친근한 기본 말투 블록 포함, D33)를 쓴다.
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
Contact.prompt() -> str          # runtime_prompt(이번 실행의 분석·정적 폴백) > 저장된 분석 필드(build_contact_prompt) > 이름만 넣은 기본 프롬프트(친근한 기본 말투 포함, D33)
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
