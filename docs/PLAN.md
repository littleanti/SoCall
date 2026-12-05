# PLAN — SoCall 리팩토링 실행 계획 (하이브리드 LLM + 모바일 React)

> 문서 버전: 1.0 · 작성일: 2026-06-08 · 기준: PRD 1.0 / TRD 1.0 / WIREFRAMES 1.0
>
> 체크박스 규칙: `[x]` = **현재 코드에 이미 구현됨**(추적용), `[ ]` = 이번 리팩토링에서 신규/변경.
> 결정 사항: LLM = **Gemini 기본 + Ollama 폴백 병존(서버사이드)**, UI = **persora풍 모바일 React SPA**.

## 1. 목표 디렉터리 구조

> 백엔드 소스를 `backend/`로, 프론트엔드를 `frontend/`로 분리한다. 무거운 vendored/생성 디렉터리(`SadTalker/`·`gfpgan/`·`output/`)와 `assets/`는 **repo 루트에 그대로 둔다**(gitignore 대상이거나 공용 입력). `config.py`가 `BASE_DIR`(=backend) 대신 `REPO_ROOT`로 이들을 가리킨다(TRD §3.1).

```
SoCall/
├── docs/
│   ├── PRD.md
│   ├── TRD.md
│   ├── WIREFRAMES.md
│   └── PLAN.md
├── backend/                # [신규 구조] Python 앱 (기존 루트 소스 이동)
│   ├── config.py           # [이동+변경] BASE_DIR/REPO_ROOT 경로, GEMINI/OLLAMA 모델, 키 헬프URL, DIST_DIR
│   ├── pipeline.py         # [이동+변경] 전역 _llm 제거, generate_response(api_key=) 하이브리드 라우팅
│   ├── session_manager.py  # [이동+변경] Session.api_key 필드, _run_pipeline 전달
│   ├── server.py           # [이동+변경] /api/session api_key=Form, dist 서빙 + SPA 폴백, Jinja 라우트 retire
│   ├── requirements.txt    # [이동+변경] langchain-ollama 유지(폴백) + langchain-google-genai 추가
│   └── (한시 유지) templates/, static/   # React 안정화 후 retire (롤백 대비 마지막에 제거)
├── frontend/               # [신규] React + Vite + Tailwind
│   ├── index.html
│   ├── package.json
│   ├── vite.config.ts      # base:'/', dev proxy(/api,/media,/ws→:8000)
│   ├── tsconfig.json
│   ├── tailwind.config.js
│   ├── postcss.config.js
│   ├── dist/               # 빌드 산출물(FastAPI가 서빙) — gitignore, 배포 시 항상 빌드
│   └── src/
│       ├── main.tsx
│       ├── App.tsx
│       ├── index.css
│       ├── lib/{api.ts, ws.ts, keyStore.ts, config.ts}
│       ├── components/{Toast.tsx, KeyInput.tsx}
│       └── routes/{SetupPage.tsx, CallPage.tsx}
├── .gitignore              # [변경] frontend/node_modules + frontend/dist 제외(커밋 안 함)
├── assets/                 # [루트 유지] 샘플 입력(테스트용)
├── SadTalker/              # [루트 유지] vendored, gitignore
├── gfpgan/                 # [루트 유지] vendored, gitignore
├── output/                 # [루트 유지] 생성물, gitignore
└── .venv/                  # [루트 유지]
```

> 경로 함의: `backend/config.py`에서 `BASE_DIR = dirname(__file__)`(=`backend/`), `REPO_ROOT = dirname(BASE_DIR)`(=repo 루트). 소스 옆 자원(`templates/`·`static/`)은 `BASE_DIR` 기준, vendored/생성 자원(`SadTalker/`·`gfpgan/`·`output/`)과 `frontend/dist`는 `REPO_ROOT` 기준으로 해석한다. 이로써 무거운 디렉터리를 물리적으로 옮기지 않고도 소스만 정리된다.

## 2. 현재 구현 현황 (추적용 — 모두 완료됨)

> 리팩토링이 보존해야 할 기존 자산. 변경 대상이 아니면 그대로 유지.

### 백엔드 파이프라인
- [x] FastAPI 서버 + 업로드/통화 페이지 + REST API + WebSocket *(server.py)*
- [x] 세션 생성·파일 저장·TTL 정리 *(session_manager.SessionManager)*
- [x] GPU 작업 직렬화 ThreadPoolExecutor(max_workers=1) *(session_manager.py:55)*
- [x] 페르소나 구성(정적 프롬프트) *(pipeline.build_persona)*
- [x] LLM 응답 생성 — Ollama qwen3:4b *(pipeline.generate_response, get_llm)*
- [x] TTS 음성 클로닝 — XTTS v2 + 화자 임베딩 캐시 *(pipeline.synthesize_voice, get_speaker_latents)*
- [x] SadTalker 토킹헤드 영상 + 소스 이미지 캐시 *(pipeline.animate_avatar, get_sadtalker_models)*
- [x] idle 영상 생성(무음 wav 구동) *(pipeline.generate_idle_videos)*
- [x] LLM→TTS→SadTalker 단일 작업 파이프라인 + 상태 관리 *(session_manager._run_pipeline)*
- [x] 미디어 파일 서빙(mp4/wav) *(server.py /media)*
- [x] WebSocket 작업완료 알림 + 폴링용 status API *(server.py /ws, /api/status)*
- [x] PyTorch 2.11+ / torchaudio 호환 패치 *(pipeline.py:16-32)*

### 프론트엔드 (현재 Jinja2 + 바닐라 JS — React로 이식 예정)
- [x] 업로드 폼 + 사진 미리보기 + 로딩 상태 *(templates/upload.html)*
- [x] 통화 화면 레이아웃(전면 영상 + 입력 + 대화) *(templates/call.html)*
- [x] 영상 상태머신 LOADING→IDLE⇄WAITING→PLAYING *(static/call.js)*
- [x] idle 더블 버퍼링 순환 *(call.js playNextIdle/swapToStandby)*
- [x] Web Audio 제스처 unlock + 음성 동기 재생 *(call.js ensureAudioContext/playAudioFromUrl)*
- [x] WebSocket 연결 + keepalive + 재연결 + 폴링 폴백 *(call.js connectWebSocket/pollJobStatus)*
- [x] 대화 기록 표시/로드 *(call.js appendMessage/loadHistory)*

## 3. 작업 분해 & 의존성 (Phases)

### Phase 0 — 의존성 사전 검증 (선행 필수, 차단 조건) ✅ 완료(2026-06-09)
- [x] 0a. 기존 `.venv` baseline 확인(`pip check`) — 기존 `tts 0.22.0`의 numpy==1.22.0 경고 1건(무관·양성)만 존재. *(별도 venv 풀설치 대신 작동 중 .venv 보존 위해 dry-run 방식 채택)*
- [x] 0b. **`langchain-google-genai`** dry-run 검증(`pip install --dry-run`, .venv 미변경)
- [x] 0c. 검증 결과: `numpy 1.26.4(<2.0.0 유지)`·`transformers 4.36.2 그대로`, `protobuf/grpcio 미변경`(google-genai가 REST/httpx 경로). 유일한 공유 변경은 `langchain-core 1.2.23→1.4.1`인데 langchain 1.2.13·langchain-ollama 1.0.1 요구 범위 내 → 호환
- [x] 0d. 충돌 없음 → 차선책 불필요. **결론: langchain-google-genai 채택 진행 가능(safe-with-caveats)**
- **출구 조건 충족**: 핀 고정 스택 안전, 네이티브 ABI 위험 없음.
- ⚠️ Phase 1 권고: requirements에 **버전 핀**(`langchain-google-genai==4.2.4`, `langchain-core==1.4.1`), 실제 설치는 임시 venv에서 Ollama LCEL 체인 스모크 테스트 후 적용(현 .venv 보존).

### Phase 0.5 — 백엔드 폴더 재구성 (frontend/와 대칭) ✅ 완료(2026-06-09, 미커밋)
- [x] 0.5a. `backend/` 생성 후 `git mv`로 11개 파일 이동(config/pipeline/session_manager/server.py + requirements.txt + templates/ + static/) — 전부 R100 rename으로 히스토리 보존
- [x] 0.5b. `backend/config.py`: `REPO_ROOT` 추가, `OUTPUT_DIR`/`SESSION_DIR`/`SADTALKER_DIR`(+파생 CHECKPOINT/RESULT)를 `REPO_ROOT` 기준으로 변경, `TEMPLATES_DIR`/`STATIC_DIR`는 `BASE_DIR`(backend) 유지. LLM 상수 등 그 외 무변경
- [x] 0.5c. 참조 갱신: README.md(구조·실행명령·표·다이어그램), AGENTS.md(Key Files·Subdirectories·경로 규칙), `.claude/settings.local.json`(`backend/server.py`). `.gitignore`·docs/ 변경 불필요
- [x] 0.5d. 정적 검증 완료: `git status` rename 확인, config 경로 해석 검증(vendored→REPO_ROOT / 소스옆→backend/), 디렉터리 존재 확인, `py_compile` 4개 모듈 OK, `import config` 정상. *(torch/TTS 전체 로드·GPU 통화 실행은 모델 가중치 필요로 미실행 — 정적 검증까지)*
- **출구 조건 충족**: 소스가 `backend/`로 정리되고 경로/임포트가 의도대로 해석됨. 변경은 **미커밋**(사용자 요청 시 커밋).

### Phase 1 — 백엔드 하이브리드 LLM 스왑 (Phase 0, 0.5 이후) ✅ 구현 완료(2026-06-09, 정적 검증)
- [x] 1a. `backend/config.py`: `GEMINI_MODEL="gemini-3.1-flash-lite"`/`OLLAMA_MODEL`/`LLM_MODEL`(별칭)/`GEMINI_API_KEY_HELP_URL`/`GEMINI_THINKING_BUDGET=0`/`DIST_DIR`(=`REPO_ROOT/frontend/dist`) 추가
- [x] 1b. `backend/pipeline.py`: 전역 `_llm` 싱글톤 제거(키 교차유출 방지), `get_ollama_llm()`(무키 싱글톤) + `build_gemini_llm(api_key)`(`ChatGoogleGenerativeAI`, 호출마다 생성, lazy import) 분리
- [x] 1c. `backend/pipeline.py`: `generate_response(..., api_key=) -> (text, provider)` 하이브리드 라우팅 + persora식 `_classify_llm_error` 이식 + 전 카테고리 Ollama 폴백 + **thinking_budget 네이티브 생성자 파라미터로 정정**(context7 문서 확인)
- [x] 1d. `backend/session_manager.py`: `Session.api_key`(in-memory 전용, 디스크/로그 금지) + `Job.llm_provider`, `create_session(api_key=)`, `_run_pipeline`에서 전달·기록
- [x] 1e. `backend/server.py`: `/api/session`에 `api_key=Form(None)` forward, `/api/status`에 `llm_provider` 포함, `/api/history` 등엔 키 미노출
- [x] 1f. `backend/requirements.txt`: `langchain-google-genai==4.2.4` + `langchain-core==1.4.1` 핀 추가, langchain-ollama 유지(폴백)
- [~] 1g. 임시 키 입력 UI를 `backend/templates/upload.html`에 추가(localStorage prefill, Phase 2 React로 교체 예정). **live end-to-end(키 有/無/오류 3경로)는 미실행** — `pip install` + Ollama 기동 + 실제 Gemini 키 필요(수동 단계)
- **출구 조건(정적)**: 구현·적대적 리뷰 통과(approve-with-nits, 차단 0), `py_compile` OK. **live 실행 검증은 의존성 설치 후 수동 수행 필요.**

> Phase 1 리뷰 후속(비차단): ① 잘못된 키→Ollama 폴백 시 "로컬 모드 전환"을 사용자에게 안내(Phase 2 프론트 `llm_provider` 표시). ② `_classify_llm_error` 5xx 부분문자열 매칭 정밀화(현재 라벨링만 영향). ③ (선행 버그·범위 외) `ChatPromptTemplate.from_messages`가 history의 리터럴 `{}`를 템플릿 변수로 파싱 → 별도 수정 권장.

### Phase 2 — React 프론트 툴체인 + 설정 화면 ✅ 완료(2026-06-09, build green)
- [x] 2a. `frontend/` 생성: package.json(react18/vite5/tailwind3), vite.config.ts(base:'/', dev proxy /api·/media·/ws→:8000, `@`→src), tsconfig, tailwind/postcss, index.html(모바일 meta)
- [x] 2b. `src/main.tsx`(BrowserRouter), `src/App.tsx`(sticky 헤더 + 라우트 `/`·`/call/:sessionId`, 4탭/키게이트 미채택), `src/index.css`(persora 토큰)
- [x] 2c. `lib/api.ts`(createSession + sendMessage/getStatus/getIdle/getHistory 스텁), `lib/keyStore.ts`(localStorage `socall_gemini_key`), `lib/config.ts`, `components/Toast.tsx`(React Context)
- [x] 2d. `routes/SetupPage.tsx`(upload.html 이식: FormData multipart, 사진 미리보기, 로딩 버튼) + `components/KeyInput.tsx`(선택 입력·안내·발급 링크·localStorage prefill). `CallPage.tsx`는 Phase 3용 스텁
- [x] (Phase 4c 앞당김) `.gitignore`에 `frontend/node_modules`·`frontend/dist` + Python `lib/` 패턴이 `frontend/src/lib/`를 무시하던 문제 재포함(`!frontend/src/lib/`)
- **출구 조건 충족**: `npm install` + `npm run build`(tsc 0 에러 + vite build, dist 생성) green. 적대적 리뷰 approve. *(브라우저 실행/세션 생성 live 확인은 백엔드 기동 필요 — Phase 5/수동)*

### Phase 3 — React 통화 화면 (상태머신 이식) ✅ 완료(2026-06-09, build green)
- [x] 3a. `lib/ws.ts`: WebSocket(ws/wss, 30s keepalive, 재연결) 캡슐화 + `isOpen()` 접근자(폴백 판정용), 멱등 connect
- [x] 3b. `routes/CallPage.tsx`: 비디오 3개 useRef, idle 더블 버퍼 스왑(pickNext/preload/swap), blob URL 생성/revoke
- [x] 3c. AudioContext 제스처 unlock(handleSend 내 동기, mount effect 금지), 응답 영상 muted 재생 + Web Audio 음성 동기
- [x] 3d. WS job_complete + 폴링 폴백(소켓 미OPEN 시 발화 — 리뷰가 회귀 잡아 Fix), 단일 useEffect cleanup(ws/timeout/blob/audio/AudioContext), StrictMode 멱등
- [x] 3e. 대화 기록 표시/로드, LLM 모드 상태 표시(FR-22, ollama이면 "로컬 모드" 뱃지)
- **출구 조건 충족(정적)**: `npm run build`(tsc 0 + vite) green, 적대적 리뷰 통과(차단 1건 Fix됨). *(브라우저 live 통화는 백엔드 기동 필요 — Phase 5/수동)*

> Phase 3 후속(Phase 4에서 처리): WS job_complete 푸시(`server.py:_monitor_job`)에 `llm_provider` 미포함 → FR-22 뱃지가 WS 주경로에서 미표시. **Phase 4에서 server.py WS 메시지에 `llm_provider` 추가** 필요.

### Phase 4 — 서빙 통합 + 정리 ✅ 완료(2026-06-09, build+py_compile green)
- [x] 4a. `backend/server.py`: `/assets` StaticFiles 마운트 + catch-all `spa_fallback`(딥링크→index.html, 실제 파일 반환, dist 미빌드 시 503 안내, 경로탈출 `commonpath` 가드) — /api·/media·/ws 뒤에 등록. + **WS job_complete에 `llm_provider` 추가**(Phase 3 후속, FR-22)
- [x] 4b. Jinja `TemplateResponse` 라우트·`Jinja2Templates`·`/static` 마운트 제거, `backend/templates/`·`backend/static/` `git rm`(6파일)
- [x] 4c. `.gitignore`: `frontend/node_modules`+`frontend/dist` (Phase 2에서 반영)
- [x] 4d. README.md / AGENTS.md 갱신: 하이브리드 LLM, 2-step 빌드(`npm run build` → `python backend/server.py`) + 개발모드(`npm run dev` proxy), Node 요구 명시
- [x] 4e. `backend/config.py`: 미사용 `TEMPLATES_DIR`/`STATIC_DIR` + makedirs 제거
- **출구 조건 충족(정적)**: `npm run build` green + `py_compile` OK + Jinja 잔존 0, 적대적 리뷰 approve. *(서버 기동 live 서빙은 GPU/모델 필요 — Phase 5/수동)*

### Phase 5 — 검증 + 리뷰 루프 (별도 레인) ✅ 정적 완료 / live 수동 대기(2026-06-09)
- [~] 5a. 백엔드 4경로(키 有→Gemini / 無→Ollama / 잘못된 키→폴백 / 망 차단→폴백): 로직·계약 정적 검증 완료. **live 실행은 GPU+Ollama+실제 키 필요 → `docs/RUNBOOK.md` §5a**
- [~] 5b. 모바일 자동재생·오디오 unlock: 코드 경로 정적 확인. **live는 실제 브라우저/모바일 필요 → RUNBOOK §5b**
- [~] 5c. 딥링크·WS 중복 연결 없음: SPA 폴백·`ws.ts` idempotent 정적 확인. **live는 브라우저 필요 → RUNBOOK §5c**
- [x] 5d. `tsc --noEmit` 0 에러 + `vite build` 성공 (42 modules, dist 생성)
- [x] 5e. 키 비유출 감사 **no-leak**: 백엔드 로그/응답/디스크 + 프론트 localStorage 전 surface 점검, 누출 0
- [x] 5f. 통합 적대적 리뷰 통과(verdict consistent): REST/WS 계약 일관·하이브리드 LLM 정합·문서 런북 정확. stale 주석(ws.ts) 1건 정정
- [x] 5g. 커밋(Phase 0~5 각 단계 커밋·푸시 완료)
- **종합 verdict: `ready-for-live-test`** — 정적 검증 전부 통과, 차단 이슈 0. live 항목은 `docs/RUNBOOK.md`로 수행.

### Phase 6 — 음성 인식 화상 대화 모드 ✅ 코드 완료(정적 게이트 통과) / live 수동 대기(2026-06-10)
> 텍스트 입력을 음성으로 대체하여 실제 통화처럼 핸즈프리 대화. 기존 파이프라인(LLM→TTS→SadTalker)을 재사용하고 입력단(STT)과 통화 루프만 추가. 상세: PRD §4.7, TRD §11, WIREFRAMES §3b.
- [x] 6a. **STT 방식 결정 = A. 브라우저 Web Speech API(`webkitSpeechRecognition`)** 확정(2026-06-10). 근거: 핀 고정 스택(`numpy<2.0.0`/`transformers==4.36.2`)·단일 GPU `max_workers=1`(TTS+SadTalker 경합) 보존, 신규 Python 의존성 0, 백엔드 무변경(기존 `/api/message` 재사용). 트레이드오프: iOS Safari 편차·인식 브라우저 엔진 경유(프라이버시 고지). 서버 Whisper(B/B+분리워커)는 비채택(미래 옵션으로 TRD §11 보존).
- [x] 6b. 백엔드 무변경 — 방식 A 는 STT 가 브라우저에서 일어나 인식 텍스트를 기존 `POST /api/message` 로 전송. 신규 엔드포인트·GPU 정책 변경 없음.
- [x] 6c. 신규 `frontend/src/lib/speech.ts`: `SpeechRecognition`/`webkitSpeechRecognition` 캡슐화(한국어 `lang='ko-KR'`, `continuous=false`, `interimResults=true`, 미지원 브라우저 감지 `isSpeechSupported()`, 시작/중지/결과·에러 콜백, idempotent stop).
- [x] 6d. `CallPage`: 음성/텍스트 모드 토글, 상태머신 확장 `IDLE→LISTENING→WAITING→PLAYING→LISTENING`(응답 종료 시 자동 재청취), barge-in=half-duplex(응답 재생 중 청취 중단). 음성 인식 시작이 사용자 제스처(토글/탭)이므로 AudioContext unlock 도 그 안에서 동기 수행.
- [x] 6e. 라이브 자막(STT interim 결과), 마이크 펄스 시각화, 고령 사용자 친화 안내 문구·마이크 권한 UX.
- [~] 6f. 검증: 정적 게이트(`tsc --noEmit`+`vite build`) 통과 + 적대적 리뷰. **iOS Safari getUserMedia/권한·에코·한국어 STT 정확도 live 검증은 실제 브라우저/모바일 필요 → RUNBOOK §6**.
- [~] 6g. **음성 인식 미작동 강건화** (live 테스트에서 "말해도 텍스트 안 나옴" 보고, 2026-06-12 분석 → `docs/VOICE_TROUBLESHOOTING.md`): [x] P0 보안 컨텍스트 게이트(`getSpeechSupport`)·오류 분류 폴백(`FATAL_SPEECH_ERRORS` 즉시 중단 + 원인별 안내), [x] P1 onstart 워치독(낙관적 listening 플래그 제거, 1s·3회 상한)·무음 3사이클 힌트, [x] P2 onnomatch 처리 + 트리아지 콘솔 로그. 잔여: [ ] P2 getUserMedia 프리플라이트, [ ] P3 오프라인 STT(Chrome 온디바이스/서버 Whisper) 검토. live 재검증 필요(RUNBOOK §6g).
- **출구 조건(정적)**: 음성/텍스트 토글·연속 루프·폴백(미지원 시 텍스트 모드)·정적 게이트 통과 + 차단 0 → `ready-for-live-test`. live 는 RUNBOOK.

### Phase 7 — 대화 내역 기반 페르소나 분석 (persora 탭 1 이식) ✅ 완료(2026-06-09, 커밋 d74ee1f)

> 통화 아바타가 상대방(고인/그리운 인물)의 실제 말투·말 길이로 응답하도록, 세션 생성 시 대화 내역을 분석해 통화 시스템 프롬프트를 동적 구성. 분석은 best-effort — 어떤 실패도 세션 생성을 막지 않음(정적 `build_persona` 폴백). 상세: PRD §4.8, TRD §12, WIREFRAMES §6, PERSONA.md.

#### 7a. 백엔드 분석 파이프라인 (`backend/pipeline.py`) ✅
- [x] `config.py` 에 `PERSONA_ANALYSIS_MAX_CHARS = 6000`(분석 입력 단일 컷 상수) 추가
- [x] `PERSONA_FIELDS`(persora 11키), `ANALYSIS_SYSTEM`(JSON 강제·think 태그 금지), `PersonaAnalysis` dataclass 추가
- [x] `parse_kakao_chat_tail(raw, max_chars)`: CRLF 정규화 → 카카오 머리말 제거 → 말미 컷(줄 경계 보존) → trim
- [x] `build_persona_analysis_prompt(conversation, name, my_name)`: my_name 有→이중, 無→단일(평면). JSON 리터럴 `{{ }}` 이스케이프
- [x] `extract_json(text)`: `<think>` 선제거 → 펜스 제거 → 문자열-인식 균형 `{...}` → 전체 파싱 → `{"raw":text}`
- [x] `speech_summary(p)`, `build_call_persona_prompt(analysis)`(2문장·TTS친화(이모지/괄호 금지)·my_name 호명·AI 비공개)
- [x] `analyze_persona(...)`: 기존 `generate_response(persona_prompt=ANALYSIS_SYSTEM, conversation_history=None, …)` 재사용 + `extract_json` + `_normalize_persona_payload`
- [x] `build_persona`·`generate_response`·`_invoke_chain` 무변경 확인(폴백·통화 경로 보존)
- **출구 조건 충족**: `python -m py_compile backend/pipeline.py` 통과. `extract_json` 이 think블록/문자열내 중괄호/garbage 입력에서 올바르게 동작.

#### 7b. 세션 통합 + 폴백 (`backend/session_manager.py`) ✅
- [x] `Session` 에 in-memory 필드 추가: `name`, `my_name`, `persona_fields`, `my_persona_fields`, `persona_provider`, `persona_analyzed`(DR-6/7/8)
- [x] import 확장 + `logging` 도입
- [x] `create_session` 시그니처에 `name=""`, `my_name=""` 추가 + 본문: `cleaned=parse_kakao_chat_tail(...)` → `if cleaned and name:` 분석 시도 → 성공 시 `build_call_persona_prompt`, 실패/유효성미달 시 정적 폴백
- [x] `_extract_other_fields(analysis)` 헬퍼(raw 있음·dict 아님·핵심 필드 전무 → None=폴백)
- [x] 관찰 로그는 `persona_analyzed`·`persona_provider` 만. `_run_pipeline` 무변경 확인
- **출구 조건 충족**: `py_compile` 통과. 분석 LLMError/JSON실패/빈name 모든 경로에서 `create_session` 이 예외 없이 Session 반환. `name` 빈값에서 422 없음.

#### 7c. 서버 엔드포인트 (`backend/server.py`) ✅
- [x] `/api/session` 에 `name: str = Form("")`, `my_name: str = Form("")` 추가, `manager.create_session(..., name=name.strip(), my_name=my_name.strip())`
- [x] 응답에 `persona_analyzed`(bool)·`persona_provider`(enum|null) 추가. 페르소나 요약·대화 원문 미포함(DR-6/7)
- **출구 조건 충족**: `py_compile` 통과. 기존 필드만 보낸 레거시 요청도 200(무회귀).

#### 7d. 프론트 입력 개선 (`frontend/src/`) ✅
- [x] 신규 `lib/chatFile.ts`: `MAX_CHAT_CHARS=6000`(서버 상수와 일치), `parseKakaoChatTail` TS 이식
- [x] `lib/api.ts`: `createSession` 응답 타입(`CreateSessionResult`)에 `persona_analyzed?`/`persona_provider?` 추가(시그니처·로직 무변경)
- [x] `SetupPage.tsx`: state `name`/`myName`/`chatFileName` 추가, 대화 상대 카드(이름 2단), 대화 내역 카드에 `.txt` 첨부 버튼 + 파일명/길이 피드백
- [x] `onChatFileChange`(FileReader utf-8 → parseKakaoChatTail → setChatHistory), `onSubmit` 검증(name 필수)·제출 시 1회 정규화·FormData(name 필수/my_name 선택) 추가
- **출구 조건 충족**: `npx tsc --noEmit` + `npm run build`(vite) 통과. 빌드 게이트 무회귀.

#### 7e. 검증 (적대적 + 무회귀) ✅
- [x] 정적 게이트: backend `py_compile`(pipeline/session_manager/server) + frontend `tsc`+`vite build` 전부 통과
- [x] 폴백 경로: (i) Ollama JSON 성공, (ii) `<think>`/펜스 혼입 → extract_json 정상, (iii) 분석 전면 실패 → 정적 폴백·세션 생성 성공, (iv) name 빈값 → 정적 폴백·422 없음
- [x] 도메인: 분석 성공 시 통화 시스템 프롬프트 주체가 other_persona(상대방)인지, my_name 호명이 들어가는지 확인
- [x] DR 점검: 로그·`/api/session`·`/api/history` 응답에 api_key·대화원문·페르소나 JSON 미노출(grep)
- **종합 verdict: `ready-for-live-test`** — 정적 게이트 통과 + 차단 이슈 0 + 분석 실패가 세션 생성을 막지 않음. live 는 RUNBOOK. 커밋 d74ee1f 로 반영.

## 4. 검증 기준 (PRD Acceptance 매핑)
- A1/A2 LLM 분기: 키 有→Gemini, 키 無→Ollama 응답 + 상태 표시 *(Phase 5a)*
- A3 폴백/에러: 망 단절·잘못된 키 → 폴백 또는 친절 메시지, 스택트레이스 미노출 *(Phase 5a)*
- A4 모바일 재생: 자동재생 + 제스처 후 음성 *(Phase 5b)*
- A5 딥링크/WS: /call/:id 새로고침, 중복 연결 없음 *(Phase 5c)*
- A6 빌드/서빙: build + FastAPI dist 서빙 동일 출처 *(Phase 4a, 5d)*
- A7 키 비유출: 로그/응답/디스크 점검 *(Phase 5e)*

## 5. 롤백 / 안전장치
- 리팩토링은 **신규 파일 추가 중심**(frontend/). 레거시(templates/, static/) 제거는 **Phase 4 마지막**에 일괄(되돌리기 쉬움).
- LLM 모델명·키 헬프URL·DIST_DIR은 `config.py` 단일 출처.
- LLM 호출은 `pipeline.generate_response` 한 곳에 캡슐화 → 제공자 교체 용이.
- Phase 1g(Jinja에 키 임시 추가)로 백엔드를 React 전에 독립 검증 → 위험 분리.

## 6. 위험 & 대응 (요약, 상세는 PRD §8)
- 의존성 충돌(R3): Phase 0 게이트가 모든 코드 작업의 선행 조건.
- 키 교차유출(R1): 전역 _llm 제거 + Gemini 호출마다 생성.
- 민감정보/오프라인(R2): Ollama 폴백 병존 + 전송 고지.
- 모바일 autoplay/StrictMode(R5/R6): 제스처 unlock 보존 + useRef/cleanup.
- 라우트 충돌(R7): /api·/ws·/media를 SPA 폴백보다 먼저 등록.

## 7. 결정 사항 (확정 완료)
- [x] LLM 어댑터: **`langchain-google-genai`** (기존 체인 재사용). Phase 0에서 의존성 호환만 검증.
- [x] Gemini 모델: **`gemini-3.1-flash-lite`**
- [x] 키 클라이언트 영속화: **localStorage 저장**(재방문 재사용, persora settingsRepo 패턴)
- [x] `frontend/dist`: **git 커밋하지 않음**(.gitignore) — 배포 시 항상 `npm run build`
