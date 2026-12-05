# PRD — SoCall (AI 영상통화 말벗)

> **현재 상태 문서**다 — 지금 코드가 만족하는 요구사항과 범위를 적는다. 변경 이력은 [`LOG.md`](./LOG.md), 작업 계획은 [`PLAN.md`](./PLAN.md), 설계·계약은 [`TRD.md`](./TRD.md).
> 최종 정정: 2026-12-05 (LOG D21 — 문서 체계 재구성). 요구사항 ID(FR/DR/NFR/A/R)는 코드 주석·보조 문서가 참조하므로 **번호를 바꾸지 않는다**.

## 0. 문서 인덱스

| 문서 | 역할 | 갱신 방식 |
|---|---|---|
| `PRD.md` | 요구사항·범위·성공 기준 | 정정(현재 상태) |
| `TRD.md` | 아키텍처·모듈 계약·구성값 | 정정(현재 상태) |
| `PLAN.md` | 마일스톤(`M*`)·작업 항목 | 정정 + 체크 |
| `LOG.md` | 변경 이력(`Dn`) | 추가(append) |
| `WIREFRAMES.md` | 화면 설계(SetupPage·CallPage) | 보조 |
| `PERSONA.md` | 페르소나 분석 상세(§4.8의 단일 참조) | 보조 |
| `RUNBOOK.md` | live 수동 검증 절차 | 보조 |
| `VOICE_TROUBLESHOOTING.md` | 음성 인식 장애 트리아지 | 보조 |

## 1. 배경 및 목적

SoCall(Social Call)은 돌아가신 가족·지인을 그리워하는 노인을 위한 **AI 영상통화 말벗 서비스**다. 사용자가 인물 사진·목소리 샘플·대화 내역을 올리면, 서버가 대화 내역에서 그 인물의 말투를 분석해 페르소나를 만들고(LLM), 답변을 그 목소리로 합성하며(XTTS v2), 사진을 말하는 영상으로 움직여(SadTalker) 통화 화면에서 재생한다.

구조는 **FastAPI 단일 서버 + 서버 GPU 파이프라인(LLM→TTS→SadTalker) + 모바일 React SPA**다. TTS·SadTalker는 GPU·Python 전용이라 반드시 서버에서 돈다. LLM도 서버에서 호출해 한 턴(LLM→TTS→영상)을 하나의 작업으로 묶는다.

핵심 한 줄: **"AI 연산은 서버 GPU에, UI는 모바일 React로, 대화는 그리운 사람의 말투로."**

## 2. 목표(Goals) / 비목표(Non-Goals)

### Goals
- G1. 사용자가 시작 화면에서 Gemini API 키를 (선택) 입력하면, 서버는 그 키를 **세션 동안 메모리에만** 보관하고 그 키로 Gemini를 호출한다.
- G2. **하이브리드 LLM** — Gemini가 기본, 키가 없거나 Gemini가 실패하면 로컬 Ollama로 자동 폴백한다(오프라인·무비용 동작).
- G3. 모바일 우선 React + Vite + Tailwind SPA로 설정 → 통화 2화면을 제공한다.
- G4. 한 턴(LLM→TTS→SadTalker)은 GPU 직렬 큐의 단일 작업이며, REST·WebSocket으로 결과를 받는다.
- G5. 잘못된 키·망 단절·할당량 초과 같은 오류를 사용자 친화 메시지로 바꾼다(스택트레이스 비노출).
- G6. 빌드된 React `dist/`를 FastAPI가 같은 출처로 서빙한다(CORS 불필요).
- G7. 음성 대화 모드 — 사용자가 말로 대화하면 브라우저 STT → 기존 파이프라인으로 핸즈프리 통화를 제공한다(§4.7).
- G8. 대화 내역에서 상대방의 실제 말투(어미·자주 쓰는 표현·문장 길이)를 분석해 통화 응답에 반영한다(§4.8). 분석은 부가가치일 뿐, 실패해도 통화 시작을 막지 않는다.

### Non-Goals
- N1. 사용자 계정·로그인·클라우드 동기화(세션은 익명·휘발성).
- N2. 임의 개수의 LLM 공급자 추상화(현재 Gemini·Ollama 둘).
- N3. 수평 확장·다중 워커·로드밸런서(단일 GPU·단일 인스턴스·in-memory 세션을 설계 제약으로 수용).
- N4. 브라우저에서 LLM 직접 호출(파이프라인 원자성을 깨므로 배제).
- N5. TTS/토킹헤드 엔진 교체.

## 3. 대상 사용자 & 핵심 가치

- **대상**: 돌아가신 가족·지인을 그리워하는 **노인**과 이를 돕는 **돌봄 제공자**(복지사·가족). 모바일 중심.
- **가치**: 그리운 인물의 얼굴·목소리·말투로 대화하는 정서적 위안 / 키를 사용자·기관이 소유해 운영자 LLM 비용 없음 / 망 단절·키 미발급 환경에서도 Ollama로 기본 동작.

## 4. 기능 요구사항 (FR)

> 각 항목 끝의 *구현*은 현재 코드 위치다.

### 4.1 세션 & 입력
- FR-1. 인물 사진(jpg/png)·목소리 샘플(wav/mp3)·대화 내역(텍스트)을 올려 세션을 만든다. *구현: `server.py` `POST /api/session`, `SetupPage.tsx`*
- FR-2. 세션 생성 직후 사진으로 idle 영상 N개(`IDLE_VIDEO_COUNT=3`)를 만든다. *구현: `session_manager.generate_idle` → `pipeline.generate_idle_videos`*
- FR-3. 대화 내역으로 통화용 시스템 프롬프트(페르소나)를 만든다 — 분석 성공 시 동적 프롬프트(FR-34), 실패 시 정적 프롬프트(FR-35). *구현: `pipeline.build_call_persona_prompt` / `pipeline.build_persona`*
- FR-4. 시작 화면에 **Gemini API 키 입력란(선택)**을 두고 `/api/session`에 함께 보낸다. 미입력 시 Ollama로 동작함을 안내한다. *구현: `components/KeyInput.tsx`, `lib/keyStore.ts`*

### 4.2 LLM 응답
- FR-5. 사용자 메시지에 대해 페르소나와 최근 대화(최대 10턴)를 문맥으로 응답을 만든다. *구현: `pipeline.generate_response`*
- FR-6. 세션에 키가 있으면 Gemini(`gemini-3.1-flash-lite`), 없으면 Ollama(`gemma4`)를 쓴다. *구현: `pipeline.generate_response`*
- FR-7. Gemini가 인증·망·타임아웃·할당량·5xx로 실패하면 Ollama로 폴백해 통화가 끊기지 않게 하고, 사용 제공자를 응답에 싣는다. *구현: `pipeline._classify_llm_error`, `Job.llm_provider`*
- FR-8. 폴백도 불가하면 사용자 친화 오류를 `job.error` → `/api/status`·WS로 전달한다. *구현: `LLMError`, `session_manager._run_pipeline`*

### 4.3 음성·영상 파이프라인
- FR-9. 응답 텍스트를 업로드한 목소리로 클로닝 합성한다(XTTS v2, 화자 임베딩 캐시). *구현: `pipeline.synthesize_voice`, `get_speaker_latents`*
- FR-10. 합성 음성으로 사진을 말하는 영상으로 만든다(SadTalker full 모드, H.264 재인코딩). *구현: `pipeline.animate_avatar`, `_transcode_to_h264`*
- FR-11. LLM→TTS→SadTalker를 단일 백그라운드 작업으로 직렬 실행하고(GPU `max_workers=1`) 상태를 `pending→processing→done|error`로 관리한다. *구현: `session_manager._run_pipeline`*

### 4.4 실시간 통화 화면
- FR-12. idle 영상을 더블 버퍼로 끊김 없이 순환 재생한다. *구현: `CallPage` `preloadStandby`/`swapToStandby`*
- FR-13. 작업이 끝나면 응답 영상을 재생하고 음성은 Web Audio로 동기 재생한다. *구현: `CallPage.playResponse`/`playAudioFromUrl`*
- FR-14. WebSocket으로 작업 완료를 받고, 소켓이 열려 있지 않으면 폴링(1.5s)으로 폴백한다. *구현: `lib/ws.ts`, `CallPage.pollJobStatus`, `server.py /ws`*
- FR-15. 영상은 항상 muted 자동재생, AudioContext는 사용자 제스처 안에서 unlock한다(모바일 autoplay 정책). *구현: `CallPage.ensureAudioContext`*
- FR-16. 대화 기록을 표시하고 세션 history를 불러온다. *구현: `CallPage`, `GET /api/history`*
- FR-17. 통화 상태머신은 useRef 기반 React로 구현하고, 단일 cleanup으로 WS·타이머·blob URL·오디오를 정리한다(StrictMode 이중 마운트 안전). *구현: `CallPage` 마운트 `useEffect`*

### 4.5 모바일 React UI
- FR-18. 화면은 라우트 2개 — `/`(SetupPage), `/call/:sessionId`(CallPage). *구현: `App.tsx`*
- FR-19. persora풍 Tailwind 모바일 프리미티브(sticky 헤더, max-w 컨테이너, rounded-2xl 카드, 파일 드롭존, 3-dot 로딩, Toast). *구현: `index.css`, `tailwind.config.js`, `components/Toast.tsx`*
- FR-20. 키 입력은 게이트로 강제하지 않는다(키 없이도 Ollama로 동작). *구현: `KeyInput.tsx`*
- FR-21. 하단 탭 네비게이션은 쓰지 않는다(2화면 선형 흐름). *구현: `App.tsx`*

### 4.6 상태 표시 & 안내
- FR-22. 마지막 응답의 LLM 제공자를 뱃지로 표시한다(Ollama면 "로컬 모드로 응답"). *구현: `CallPage` 상태 바*
- FR-23. 키 입력란에 "입력 시 대화 내역이 Google로 전송됨"을 표시한다. *구현: `KeyInput.tsx`*

### 4.7 음성 대화 모드
> STT는 **브라우저 Web Speech API**(결정 A, 2026-06-10). 인식 텍스트만 기존 `/api/message`로 보내므로 백엔드 변경이 없다. 상세 계약은 TRD §11, 장애 대응은 `VOICE_TROUBLESHOOTING.md`.

- FR-24. 통화 화면에서 음성/텍스트 입력 모드를 토글한다. 미지원 브라우저는 토글을 숨기고, 비보안 접속(`http://<LAN IP>`)이면 이유를 안내한다. *구현: `CallPage` `enableVoiceMode`/`enableTextMode`, `speech.getSpeechSupport`*
- FR-25. 사용자가 말을 멈추면 인식을 자동 종료하고 응답 생성을 시작한다(턴테이킹). *구현: `speech.ts` `continuous=false`*
- FR-26. 응답 영상이 끝나면 자동으로 다시 듣는다. 무발화가 8회 이어지면 텍스트 모드로 돌아가며, 3회째부터 마이크 점검 힌트를 보인다. *구현: `handleResponseEnded`, `MAX_SILENT_CYCLES`, `SILENT_HINT_CYCLES`*
- FR-27. 듣는 중(마이크 펄스)·인식 중 텍스트(라이브 자막)·안내 문구를 보인다. *구현: `CallPage` `listening`/`interimText`/`voiceHint`*
- FR-28. half-duplex — 작업 진행·응답 재생 중엔 마이크를 끈다. 권한 거부·network·장치 없음 같은 회복 불가 오류는 즉시 텍스트 모드로 전환하고 원인을 안내한다. *구현: `startListening` 가드, `FATAL_SPEECH_ERRORS`, `fallbackToText`*

### 4.8 대화 내역 기반 페르소나 분석
> 상세 단일 참조: `PERSONA.md`. 계약: TRD §12.

- FR-29. 대화 내역은 textarea 붙여넣기 또는 `.txt` 첨부로 넣는다(카카오톡 export 머리말 자동 정리, 말미 6000자). *구현: `SetupPage`, `lib/chatFile.ts`*
- FR-30. 상대방 이름(`name`, 필수)과 나의 이름(`my_name`, 선택)을 받는다. `name`=아바타가 연기할 인물, `my_name`=노인 사용자(호칭). *구현: `SetupPage`, `/api/session`*
- FR-31. 대화에서 상대방(과 선택적으로 사용자)의 페르소나 11개 필드(persora `PERSONA_FIELDS`)를 분석한다 — 특히 경어 수준·어미와 문장 길이. *구현: `pipeline.analyze_persona`*
- FR-32. 분석은 통화와 같은 하이브리드 라우팅을 무상태 1-shot(JSON 강제 system 프롬프트)으로 재사용한다. *구현: `analyze_persona → generate_response`*
- FR-33. `my_name`이 있으면 이중 분석(`{other_persona, my_persona}`), 없으면 단일 분석(평면). *구현: `build_persona_analysis_prompt`*
- FR-34. 분석 결과로 통화 프롬프트를 만든다(말투 요약 + 2문장 이내·따뜻함·TTS 친화(이모지·괄호 금지)·`my_name` 호명·AI 비공개·지어내기 금지). *구현: `build_call_persona_prompt`*
- FR-35. 분석 실패·JSON 파싱 실패·최소 유효성 미달이면 정적 `build_persona`로 폴백하고, `/api/session`은 항상 200 + `session_id`를 돌려준다. *구현: `session_manager.create_session`*
- FR-36. `<think>` 블록·코드펜스·설명이 섞인 출력에서도 JSON을 추출한다. *구현: `pipeline.extract_json`*
- FR-37. `/api/session` 응답에는 분석 메타(`persona_analyzed`, `persona_provider`)만 싣는다 — 페르소나 요약·어휘 인용·대화 원문은 싣지 않는다. *구현: `server.py`*

## 5. 데이터 & 프라이버시 (DR)

> 사망한 가족의 대화 원문은 **극히 민감한 개인정보**다. LLM이 서버에서 돌기 때문에 데이터와 키가 서버를 거친다.

- DR-1. Gemini 사용 시 사용자 메시지와 페르소나(대화 요약)가 서버를 거쳐 Google Gemini API로 전송된다 — 키 입력란에 고지한다.
- DR-2. 키를 넣지 않으면(또는 Ollama 폴백 시) LLM 연산은 전부 로컬이며 외부 전송이 없다.
- DR-3. Gemini 키는 in-memory `Session`에만 둔다 — 디스크·로그·어떤 API 응답에도 남기지 않는다.
- DR-4. 세션 TTL(3600s) 만료 시 키도 메모리에서 사라진다.
- DR-5. 업로드 미디어와 생성 결과는 세션 디렉터리에 저장되고 TTL 정리된다.
- DR-6. 대화 원문·분석 페르소나 JSON·LLM 원문은 in-memory `Session`에만 둔다(디스크·로그·응답 비노출).
- DR-7. 분석 오류 메시지·로그에 키·프롬프트·대화·응답을 넣지 않는다. 관찰 로그는 `persona_analyzed`(bool)·`persona_provider`(enum)만.
- DR-8. `name`/`my_name`은 in-memory 필드로만 두고 프롬프트 구성·호칭 외에 쓰지 않는다.

## 6. 비기능 요구사항 (NFR)
- NFR-1. 모바일 우선, persora와 같은 계열의 React + Tailwind 디자인 토큰.
- NFR-2. 단일 인스턴스(단일 GPU, in-memory 세션·WS)를 전제로 한다.
- NFR-3. 키·대화·프롬프트를 콘솔·서버 로그에 남기지 않는다(음성 인식 로그는 오류 코드만).
- NFR-4. LLM 의존성은 핀 고정 스택(`numpy<2.0.0`, `transformers==4.36.2`)을 깨지 않는다(`langchain-google-genai==4.2.4`, `langchain-core==1.4.1` 핀).
- NFR-5. 평문 HTTP(LAN)는 키 전송이 노출되고 브라우저가 마이크를 막는다 — 키 입력·음성 모드는 HTTPS 또는 localhost를 전제한다.
- NFR-6. Gemini 지연을 줄이려 `thinking_budget=0`을 쓴다.

## 7. 성공 기준 (Acceptance)
- A1. 키를 넣고 통화하면 Gemini가 답한다(뱃지 `gemini`).
- A2. 키 없이 통화하면 Ollama가 답한다(뱃지 "로컬 모드로 응답").
- A3. 잘못된 키·망 단절에서 Ollama 폴백 또는 친절한 오류가 나오고, 스택트레이스는 보이지 않는다.
- A4. 모바일(iOS Safari/Chrome)에서 idle·응답 영상이 자동재생되고 음성은 제스처 후 재생된다.
- A5. `/call/:id` 새로고침 딥링크가 동작하고 WS 중복 연결이 없다.
- A6. `npm run build` 후 FastAPI가 `dist/`를 같은 출처로 서빙한다.
- A7. 키·대화 원문이 서버 로그·응답에 나오지 않는다.
- A8. 음성 모드에서 말하면 자동 전송되고, 응답이 끝나면 다시 듣는다(RUNBOOK §6).
- A9. 분석이 실패해도 세션이 만들어지고 정적 페르소나로 통화가 된다.

> 검증 상태: A6·A7·A9는 정적 검증 완료(LOG D12·D15). A1~A5·A8은 live 미실행 — `RUNBOOK.md`.

## 8. 리스크 & 완화 (현재 상태)
- R1. (high) 전역 LLM 싱글톤에 의한 키 교차 유출 → **완화됨**: Gemini 클라이언트를 호출마다 생성, Ollama만 무키 싱글톤(LOG D8).
- R2. (high) 민감 대화의 클라우드 전송·오프라인 상실 → Ollama 폴백 + 전송 고지(DR-1/2).
- R3. (high) 의존성 충돌 → M0 dry-run 통과, 버전 핀(NFR-4).
- R4. (medium) 키 평문 전송·메모리 상주 → HTTPS 전제(NFR-5), in-memory·TTL 폐기(DR-3/4).
- R5. (medium) 모바일 autoplay → 제스처 안에서 동기 unlock(FR-15).
- R6. (medium) StrictMode 이중 마운트 → idempotent WS + 단일 cleanup(FR-17).
- R7. (medium) SPA catch-all이 API를 가로챔 → `/api`·`/media`·`/ws`를 먼저 등록(TRD §6).
- R8. (medium) Gemini 파라미터 불일치 → `thinking_budget`을 생성자 파라미터로 확인(LOG D8).
- R9. (low) 프로세스 재시작 시 세션·키 유실 → 재입력 흐름(시작 화면 재진입).
- R10. (medium) STT 플랫폼 편차·프라이버시 → 미지원 감지 폴백, 브라우저 엔진 경유 고지, 비보안 컨텍스트 안내(LOG D20). live 검증은 RUNBOOK §6.

## 9. 결정 사항 (확정)
| 결정 | 내용 | LOG |
|---|---|---|
| LLM 전략 | Gemini 기본 + Ollama 폴백, 서버사이드 호출 | D8 |
| Gemini 모델 | `gemini-3.1-flash-lite`, `thinking_budget=0` | D8 |
| LLM 어댑터 | `langchain-google-genai`(기존 체인 재사용) | D7·D8 |
| 키 영속화 | 브라우저 localStorage(편의), 서버는 세션 in-memory | D9 |
| 프론트 빌드 | `dist/`는 커밋하지 않고 항상 빌드 | D9 |
| STT | 브라우저 Web Speech API(결정 A), 서버 Whisper는 미래 옵션 | D16 |
| 토킹헤드 전처리 | SadTalker `full` + H.264 재인코딩 | D13 |
| 페르소나 | 분석 best-effort, 실패 시 정적 폴백 | D15 |
