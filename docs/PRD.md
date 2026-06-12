# PRD — SoCall (Gemini 하이브리드 LLM + 모바일 React UI 리팩토링)

> 문서 버전: 1.0 · 작성일: 2026-06-08 · 상태: 리팩토링 착수 전 검증 완료
>
> 기준: `D:\yoon\codes\persora` 의 사용자 키 온보딩 / 모바일 React 셸을 참조하되, SoCall의 서버사이드 GPU 파이프라인(LLM→TTS→SadTalker) 제약에 맞춘 **하이브리드 구조**로 재설계한다.

## 1. 배경 및 목적

SoCall(Social Call)은 돌아가신 가족·지인을 그리워하는 노인을 위한 **AI 영상통화 말벗 서비스**다. 사용자가 인물 사진·목소리 샘플·대화 내역을 업로드하면, 앱이 페르소나를 구성하고 그 인물의 말투로 답변을 생성하여(LLM) 목소리를 클로닝하고(TTS) 사진을 토킹헤드 영상으로 애니메이션(SadTalker)한 뒤 통화 화면에서 재생한다.

현재 구조는 **FastAPI 서버 + 서버사이드 GPU 파이프라인 + Jinja2/바닐라 JS 프론트엔드**이며, LLM은 로컬 **Ollama(qwen3:4b)** 를 사용한다. 이번 리팩토링의 목적은 다음과 같다.

1. **LLM을 Google AI Studio(Gemini)로 전환하되, 로컬 Ollama 폴백을 병존**시킨다. 사용자는 페이지 시작 시 본인의 Gemini API 키를 입력하고, 그 키로 서버가 Gemini를 호출한다. 키가 없거나 Gemini 호출이 실패(망 단절·인증 오류)하면 로컬 Ollama로 폴백한다. → persora의 "사용자 소유 키" UX를 차용하되, 복지 도메인 특유의 **오프라인 가용성**을 폴백으로 보존.
2. **모바일 친화적 UI/UX 제공.** persora의 React + Vite + Tailwind 모바일 셸을 참조하여 현재 Jinja2/바닐라 JS 프론트엔드를 React SPA로 교체한다. 백엔드(FastAPI)는 기능 변경 없이 유지한다.

핵심 한 줄: **"AI 연산은 서버 GPU에, 키는 사용자가, UI는 모바일 React로, 오프라인은 Ollama가 지킨다."**

> ⚠️ persora를 그대로 복제하지 않는다. persora는 무거운 연산이 없어 100% 브라우저(클라이언트) 처리가 가능하지만, SoCall의 TTS(XTTS)·SadTalker는 GPU·Python 전용이라 **반드시 서버사이드**다. 따라서 LLM 호출도 서버사이드로 두어 기존 파이프라인의 단일 작업(atomic job) 원자성을 보존한다.

## 2. 목표(Goals) / 비목표(Non-Goals)

### Goals
- G1. 페이지 시작 시 사용자에게 Gemini API 키를 입력받아 **해당 세션 동안 서버 메모리에만 보관**하고, 서버가 그 키로 Gemini를 호출한다.
- G2. **하이브리드 LLM**: Gemini를 기본 제공자로 쓰되, 키 미입력 또는 Gemini 호출 실패 시 로컬 Ollama로 자동 폴백한다(오프라인·무비용 동작 보존).
- G3. 현재 Jinja2/바닐라 JS 프론트엔드를 **persora풍 모바일 React + Vite + Tailwind SPA**로 교체한다.
- G4. 기존 REST/WebSocket API와 GPU 파이프라인(LLM→TTS→SadTalker)·세션 모델·미디어 서빙을 **기능 변경 없이 유지**한다.
- G5. 잘못된/만료된 키, 망 단절, 할당량 초과 등을 사용자 친화적 메시지로 변환한다(persora `gemini.ts`의 에러 분류 이식).
- G6. 프로덕션에서 빌드된 React `dist/`를 FastAPI가 동일 출처(same-origin)로 서빙하여 CORS를 회피한다.
- G7. 음성 인식 기반 화상 대화 모드(Phase 6) — 사용자가 말로 대화하면 브라우저 STT→LLM→TTS→SadTalker로 핸즈프리 통화 경험을 제공한다. **(구현 완료 — 커밋 `28c4b91`, 2026-06-10. §4.7 참조)**

### Non-Goals
- N1. 사용자 계정/로그인/클라우드 동기화. (세션은 기존처럼 익명·휘발성 유지)
- N2. 다중 LLM 공급자 추상화(Gemini·Ollama 2개로 한정). 단, 교체가 쉬운 구조는 유지.
- N3. 수평 확장·다중 워커·로드밸런서. (단일 GPU·단일 인스턴스·in-memory 세션을 설계 제약으로 수용)
- N4. 브라우저 사이드 LLM 직접 호출(persora 방식). 파이프라인 원자성을 깨므로 **명시적으로 배제**한다.
- N5. SadTalker/TTS 엔진 교체 및 GPU 파이프라인 재설계.

## 3. 대상 사용자 & 핵심 가치

- **대상**: 돌아가신 가족·지인을 그리워하는 **노인** 및 이를 돕는 **돌봄 제공자**(복지사·가족). 모바일 중심.
- **가치**:
  - 정서적 위안: 그리운 인물의 얼굴·목소리·말투로 대화하는 경험.
  - 운영 유연성: Gemini 키는 사용자/기관이 소유하여 운영자가 LLM 비용을 부담하지 않음.
  - 가용성: 망 단절·키 미발급 환경에서도 로컬 Ollama로 기본 동작(복지시설·가정 환경 대응).

## 4. 기능 요구사항 (FR)

> 표기: `[x]` = 현재 구현 완료(코드 존재), `[ ]` = 이번 리팩토링에서 신규/변경.

### 4.1 세션 & 입력 (대부분 기존 유지)
- [x] FR-1. 인물 사진(jpg/png), 목소리 샘플(wav/mp3), 대화 내역(텍스트)을 업로드하여 세션을 생성한다. *(server.py `/api/session`, upload.html)*
- [x] FR-2. 세션 생성 직후 사진 기반 idle 영상 N개를 생성한다. *(session_manager.generate_idle, pipeline.generate_idle_videos)*
- [x] FR-3. 대화 내역으로 페르소나(시스템 프롬프트)를 구성한다. *(pipeline.build_persona — 정적 f-string, LLM 미사용)*
- [ ] FR-4. 세션 생성 시 **Gemini API 키 입력 필드**를 제공하고, 입력값을 `/api/session`으로 함께 전송한다. 키는 선택 입력이며, 미입력 시 Ollama 폴백으로 동작함을 안내한다.

### 4.2 LLM 응답 (하이브리드로 변경)
- [x] FR-5. 사용자 메시지를 받아 페르소나·최근 대화 기록(최대 10턴)을 문맥으로 LLM 응답을 생성한다. *(pipeline.generate_response)*
- [ ] FR-6. LLM 제공자를 **Gemini(기본) / Ollama(폴백)** 하이브리드로 전환한다. 세션에 키가 있으면 Gemini, 없으면 Ollama를 사용한다.
- [ ] FR-7. Gemini 호출이 인증 오류(400/403)·망 단절·타임아웃·할당량(429)으로 실패하면, 가능한 경우 **Ollama로 폴백**하여 통화가 끊기지 않게 한다(폴백 발생을 상태로 표시).
- [ ] FR-8. 키가 유효하지 않거나 폴백도 불가하면, 사용자 친화적 오류 메시지를 기존 `job.error → /api/status` 경로로 전달한다.

### 4.3 음성·영상 파이프라인 (전부 기존 유지)
- [x] FR-9. LLM 응답 텍스트를 업로드된 목소리로 클로닝하여 음성을 합성한다(XTTS v2). *(pipeline.synthesize_voice)*
- [x] FR-10. 합성 음성으로 사진을 토킹헤드 영상으로 애니메이션한다(SadTalker). *(pipeline.animate_avatar)*
- [x] FR-11. LLM→TTS→SadTalker를 단일 백그라운드 작업으로 직렬 실행하고(GPU max_workers=1), 작업 상태를 pending→processing→done/error로 관리한다. *(session_manager._run_pipeline)*

### 4.4 실시간 통화 화면 (기능 유지 + React 이식)
- [x] FR-12. idle 영상을 더블 버퍼링으로 끊김 없이 순환 재생한다. *(call.js playNextIdle/swapToStandby)*
- [x] FR-13. 작업 완료 시 응답 영상을 재생하고, Web Audio API로 음성을 동기 재생한다. *(call.js playResponse/playAudioFromUrl)*
- [x] FR-14. WebSocket으로 작업 완료를 실시간 수신하고, 미연결 시 폴링으로 폴백한다. *(call.js connectWebSocket/pollJobStatus, server.py /ws)*
- [x] FR-15. 영상은 항상 muted로 자동재생하고, AudioContext는 사용자 제스처 안에서 unlock한다(모바일 autoplay 정책 대응). *(call.js ensureAudioContext)*
- [x] FR-16. 대화 기록을 화면에 표시하고 세션의 history를 불러온다. *(call.js appendMessage/loadHistory, server.py /api/history)*
- [ ] FR-17. 위 통화 화면 상태머신을 **React 컴포넌트(useRef 기반)** 로 이식하고, useEffect cleanup으로 WS·interval·blob URL·audio를 정리한다(StrictMode 이중 마운트 대비).

### 4.5 모바일 React UI/UX (신규)
- [ ] FR-18. 두 화면(설정/업로드, 통화)을 React 라우트 2개(SetupPage, CallPage)로 구성한다.
- [ ] FR-19. persora의 Tailwind 모바일 프리미티브(sticky 헤더, max-w 컨테이너, rounded-2xl 카드, 파일 드롭존, 3-dot 로딩, Toast)를 차용한다.
- [ ] FR-20. 키 입력은 persora의 Onboarding/모달 패턴을 차용하되, **API 키 게이트로 강제하지 않는다**(키 없이도 Ollama로 동작하므로 선택 입력 + 안내).
- [ ] FR-21. persora의 4탭 하단 네비게이션은 채택하지 않는다(설정→통화의 2화면 선형 플로우엔 과함). 단순 라우팅을 사용한다.

### 4.6 상태 표시 & 안내
- [ ] FR-22. 현재 사용 중인 LLM 제공자(Gemini 사용 중 / Ollama 폴백 중)를 상태로 표시한다.
- [ ] FR-23. 키 입력 UI와 설정 안내에 "대화 내역이 Google Gemini로 전송됨", "키는 본 세션 동안 서버 메모리에만 보관됨", "AI 결과 면책"을 명시한다.

### 4.7 음성 대화 모드 (Phase 6)
> 텍스트 채팅 입력을 넘어, 사용자가 **말로 대화**하면 음성을 인식(STT)하여 실제 화상 통화처럼 핸즈프리로 대화하는 모드. 고령 사용자가 타이핑 없이 자연스럽게 말벗과 통화하는 경험이 목표.
>
> **STT 방식 확정(2026-06-10): A. 브라우저 Web Speech API(`webkitSpeechRecognition`).** 핀 고정 스택·단일 GPU(`max_workers=1`) 보존을 위해 신규 Python 의존성·서버 STT 엔드포인트를 도입하지 않고, 인식은 브라우저에서 수행해 텍스트만 기존 `/api/message` 로 보낸다. 서버 Whisper(TRD §11 B)는 GPU 경합·의존성 위험으로 비채택(미래 옵션 보존). 인식 텍스트가 브라우저 엔진(예: Chrome→Google) 경유될 수 있음을 안내한다.

- [x] FR-24. 통화 화면에서 **음성 입력 모드**를 제공한다. 사용자가 말하면 STT로 텍스트화하여 기존 파이프라인(LLM→TTS→SadTalker)에 투입한다. 텍스트 입력 모드와 토글 가능. 미지원 브라우저에서는 토글을 숨기고 텍스트 입력으로 폴백한다. *(CallPage enableVoiceMode/enableTextMode, speech.ts isSpeechSupported)*
- [x] FR-25. **발화 종료 감지(VAD/turn-taking)**: 사용자가 말을 멈추면 자동으로 인식을 종료하고 응답 생성을 시작한다(수동 전송 버튼 없이). *(speech.ts `continuous=false` — 침묵 시 인식 자동 종료, 최종 결과를 기존 텍스트 경로(submitText)로 자동 제출)*
- [x] FR-26. **연속 대화 루프**: 응답 영상 재생이 끝나면 자동으로 다시 듣기 상태로 전환하여, 실제 통화처럼 번갈아 대화한다. 연속 무발화가 상한(8회)에 도달하면 텍스트 모드로 폴백하여 마이크가 무한정 켜져 있지 않게 한다. *(CallPage handleResponseEnded→startListening, MAX_SILENT_CYCLES)*
- [x] FR-27. 듣는 중/인식된 텍스트/응답 준비 중 상태를 시각적으로 표시한다(마이크 펄스 인디케이터 + interim 라이브 자막 + "듣고 있어요" 상태 문구). *(CallPage listening/interimText)*
- [x] FR-28. 응답 영상 재생 중 사용자 발화(barge-in) 처리 정책 = **half-duplex 차단**. 작업 진행·응답 재생 중에는 마이크를 끄고(에코·피드백 방지), 재생 종료 후 자동 재청취한다. 마이크 권한 거부 시 텍스트 모드로 안내 후 전환한다. *(CallPage startListening 가드, onSpeechError not-allowed 폴백)*

> Phase 6 구현 완료 — 커밋 `28c4b91`(2026-06-10). 백엔드 무변경(인식 텍스트는 기존 `/api/message` 로 전송), 정적 게이트(tsc + vite build) 통과, 적대적 리뷰 approve. live 검증 체크리스트는 RUNBOOK §6.

## 5. 데이터 & 프라이버시 요구사항

> ⚠️ 복지 도메인 특성상 **사망한 가족의 대화 원문은 극히 민감한 개인정보**다. persora(브라우저가 Gemini를 직접 호출, 키·데이터가 클라이언트를 떠나지 않음)와 달리, SoCall은 LLM이 서버사이드라 데이터·키가 서버를 경유한다. 이 비대칭을 명확히 인지하고 보호한다.

- DR-1. Gemini를 사용하는 경우, 사용자 메시지·페르소나(=사망자 대화 원문 요약)가 **서버를 거쳐 Google Gemini API로 전송**된다. 이를 키 입력 UI와 안내에 **명확히 고지**한다.
- DR-2. Ollama 폴백(또는 키 미입력) 시 LLM 연산은 **전부 로컬**에서 일어나며 외부로 데이터가 나가지 않는다. 민감 데이터 보호가 중요한 사용자는 키를 입력하지 않음으로써 완전 로컬 동작을 선택할 수 있다.
- DR-3. Gemini API 키는 **in-memory Session 객체에만** 보관한다. SESSION_DIR 디스크(source.jpg/ref_audio.wav 옆)에 절대 기록하지 않고, 로그에 출력하지 않으며, `/api/history` 등 어떤 응답에도 포함하지 않는다.
- DR-4. 세션 TTL(기본 3600s) 만료 또는 세션 정리 시 키를 메모리에서 폐기한다.
- DR-5. 업로드 미디어와 생성 결과는 기존처럼 세션별 디스크에 저장되고 TTL 정리된다(기존 유지).

## 6. 비기능 요구사항 (NFR)
- NFR-1. 모바일 우선, persora와 동질적인 React + Tailwind 디자인 토큰/레이아웃.
- NFR-2. 백엔드는 단일 인스턴스(단일 GPU, in-memory 세션/WS)를 전제로 동작한다.
- NFR-3. 키/대화/프롬프트를 콘솔·서버 로그로 절대 유출하지 않는다.
- NFR-4. 새 LLM 의존성(`langchain-google-genai`)이 기존 핀 고정 스택(`numpy<2.0.0`, `transformers==4.36.2`)과 전이 의존성(`langchain-core`·`protobuf`·`grpcio`·`pydantic`)을 깨지 않아야 한다(사전 핀-테스트 필수).
- NFR-5. **HTTPS는 키 입력 활성화의 전제조건**으로 다룬다. 평문 HTTP(LAN) 환경에서는 키 전송 구간이 패킷 캡처에 노출되므로, HTTPS 미구성 시 키 입력을 비활성화하거나 명확히 경고한다.
- NFR-6. Gemini 지연 단축을 위해 가능하면 `thinking_budget=0`(gemini-* 계열)을 적용한다(라이브러리 지원 여부 확인 후).

## 7. 성공 지표 (Acceptance)
- A1. 키를 입력하고 통화하면 응답이 Gemini로 생성된다(상태 표시 "Gemini 사용 중").
- A2. 키 없이 통화하면 Ollama로 응답이 생성된다(상태 표시 "로컬 모드").
- A3. 키 입력 후 망을 끊거나 잘못된 키를 넣으면 Ollama로 폴백하거나(가능 시) 친절한 오류 메시지가 표시된다 — 앱이 스택트레이스를 노출하지 않는다.
- A4. 모바일(iOS Safari/Chrome)에서 idle/응답 영상이 자동재생되고 음성이 사용자 제스처 후 정상 재생된다.
- A5. `/call/:id` 직접 진입(새로고침 딥링크)이 동작하고, WS 중복 연결이 없다.
- A6. `npm run build` 후 FastAPI가 `dist/`를 서빙하여 React SPA가 동일 출처로 동작한다.
- A7. DevTools에서 Gemini 키·대화 원문이 우리 서버 로그/응답에 노출되지 않는다.

## 8. 리스크 & 완화

> 검증 워크플로우(3차원 병렬 + 적대적 비판)에서 도출. severity 표기.

- **R1. (high) 전역 LLM 싱글톤이 사용자 키를 교차 유출.** `pipeline.py:113-121`의 단일 `_llm` 캐시는 per-user 키와 함께 쓰면 첫 사용자 키에 모든 세션이 묶인다. → 전역 싱글톤 제거, Gemini 클라이언트는 호출마다 생성(또는 api_key 키잉 캐시). Ollama 클라이언트만 무키 싱글톤 유지 가능.
- **R2. (high) 민감 대화의 클라우드 전송 & 오프라인 상실.** Gemini 전환 시 사망자 대화가 Google로 전송되고, 망 단절 시 기능 정지. → **Ollama 폴백 병존**으로 완화(키 미입력 시 완전 로컬). 데이터 전송을 명확히 고지(DR-1).
- **R3. (high) 의존성 충돌.** 핀 고정된 TTS 스택과 Gemini SDK의 전이 의존성(`langchain-core`·`protobuf`·`grpcio`·`pydantic`) 충돌 가능. → 채택 전 별도 환경 핀-테스트, 가능하면 raw `google-genai` SDK로 `langchain-core` 버전 압력 회피.
- **R4. (medium) 키 평문 전송·메모리 상주.** 키가 네트워크로 이동하고 Session에 상주. → HTTPS 전제조건화(NFR-5), in-memory 한정·TTL 폐기·로그/디스크 금지(DR-3,4).
- **R5. (medium) 모바일 autoplay/Web Audio 정책.** AudioContext를 useEffect mount에서 만들면 iOS에서 차단. → 전송 핸들러 제스처 안에서 동기 unlock(기존 call.js 패턴 보존).
- **R6. (medium) React StrictMode 이중 마운트.** WS 중복 연결·interval 중복. → useRef + 단일 useEffect + cleanup, WS 연결 idempotent.
- **R7. (medium) dev/prod base·라우트 충돌.** SPA catch-all이 /api·/media·/ws를 가로채거나 딥링크 깨짐. → API/WS 라우트를 SPA 폴백보다 먼저 등록, StaticFiles html=True, 딥링크 테스트.
- **R8. (medium) Gemini 모델명·thinking 파라미터 미검증.** `thinking_budget=0`은 JS SDK 개념이며 Python 어댑터 지원 여부 미확정. → 라이브러리 문서로 모델명·파라미터 확인 후 확정(잘못되면 런타임 400).
- **R9. (low) 키 유실 UX.** 단일 워커 in-memory라 프로세스 재시작 시 키 유실. → 재입력 흐름 설계(세션 만료 안내 + 재진입).
- **R10. (medium) STT 플랫폼 편차·프라이버시 (Phase 6 — 방식 A 확정 후 잔여 리스크).** STT 방식은 브라우저 Web Speech API(방식 A)로 확정·구현되었다(TRD §11). 잔여 리스크: ① iOS Safari 등 미지원/편차 브라우저 → `isSpeechSupported()` 감지 시 텍스트 모드 폴백으로 완화, ② 인식 오디오가 브라우저 엔진(예: Chrome→Google)을 경유하는 프라이버시 → UI 안내로 고지, ③ 한국어 인식 정확도 편차 → live 검증(RUNBOOK §6)으로 확인.

## 9. 결정 사항 (확정 완료)
- [x] LLM 전략: **Gemini + Ollama 폴백 병존**
- [x] LLM 호출 위치: **서버사이드**
- [x] 키 클라이언트 영속화: **localStorage 저장**(재방문 재사용). persora `settingsRepo` 패턴 차용. 단, 저장은 클라이언트 편의용이며 서버는 여전히 세션마다 키를 받아 in-memory로만 보관한다(DR-3).
- [x] Gemini 모델: **`gemini-3.1-flash-lite`** (persora와 동일, thinking_budget=0 지원으로 지연 단축).
- [x] 프론트 `dist/`: **git 커밋하지 않고(.gitignore 제외) 항상 빌드**. 배포 시 `npm run build` 필수.
- [x] LLM 어댑터: **`langchain-google-genai`** (`ChatGoogleGenerativeAI`). 기존 `ChatPromptTemplate | llm | StrOutputParser` 체인을 재작성 없이 재사용.

> ⚠️ 어댑터로 `langchain-google-genai`를 확정했으므로, Phase 0 의존성 검증(TRD §8)에서 `langchain-core` 버전 상승이 기존 체인·핀 고정 스택을 깨지 않는지 반드시 확인한다.

---

## 4.8 대화 내역 기반 페르소나 분석 (Phase 7 · 신규)

> persora "탭 1 — 페르소나" 방법론을 SoCall 서버사이드 하이브리드 LLM 위에 이식한다. 통화 아바타가 **상대방(고인/그리운 인물)** 의 말투·말 길이로 응답하도록, 세션 생성 시 대화 내역을 분석해 통화용 시스템 프롬프트를 동적으로 구성한다. 분석은 **best-effort** 이며, 어떤 실패도 세션 생성을 막지 않는다(정적 폴백). 상세 단일 참조: `docs/PERSONA.md`.

- [x] FR-29. 대화 내역 입력 UX 를 개선한다. 사용자는 (a) 정해진 포맷의 대화를 textarea 에 **붙여넣기** 하거나, (b) **`.txt` 대화 파일을 첨부**할 수 있다. 두 경로 모두 단일 `chat_history` 텍스트로 수렴한다. *(SetupPage, lib/chatFile.ts)*
- [x] FR-30. 세션 생성 시 **상대방 이름(`name`)** 과 **나의 이름(`my_name`, 선택)** 을 입력받는다. `name` = 아바타가 연기하는 인물(통화 시스템 프롬프트의 주체), `my_name` = 노인 사용자(대화 화자 구분 + 아바타가 사용자를 부르는 호칭). *(SetupPage, /api/session)*
- [x] FR-31. 대화 내역에서 상대방(필요 시 사용자도)의 페르소나를 분석한다. 필드 = persora `PERSONA_FIELDS`(summary, communication_style, speech_level, vocabulary_examples, sentence_style, emoji_symbol_usage, texting_habits, emotional_tendencies, what_they_value, how_they_seek_response, relationship_dynamics). 특히 **speech_level(경어 수준·어미)·sentence_style(말 길이)** 를 통화 응답에 반영한다. *(pipeline.analyze_persona)*
- [x] FR-32. 분석은 통화 응답과 **동일한 하이브리드 라우팅**(`generate_response`: api_key 有→Gemini→Ollama 폴백, 無→Ollama)을 재사용하되 무상태 1-shot(history 없음, JSON 출력 강제 system 프롬프트)으로 호출한다. *(pipeline.analyze_persona → generate_response)*
- [x] FR-33. `my_name` 입력 시 **이중 분석**(`{other_persona, my_persona}`), 미입력 시 **단일 분석**(평면 `{필드들}`)으로 분기한다. 트리거는 프론트의 `my_name` 전송/생략으로 한다(빈 문자열 전송과 미전송을 서버가 동일 취급). *(build_persona_analysis_prompt)*
- [x] FR-34. 분석 결과로 통화용 시스템 프롬프트를 구성한다(상대방=other_persona 의 말투 요약 주입 + 2문장 이내·따뜻함·TTS 친화(이모지·괄호 금지)·my_name 호명·AI 비공개 규칙). *(build_call_persona_prompt)*
- [x] FR-35. 분석 실패(LLMError) 또는 JSON 파싱 실패(`{"raw":...}`) 또는 최소 유효성 미달 시, **기존 정적 `build_persona(chat_history)`** 로 안전 폴백한다. `/api/session` 은 분석 결과와 무관하게 항상 200 + `session_id` 를 반환한다(무회귀). *(session_manager.create_session)*
- [x] FR-36. 약한 폴백 모델(qwen3:4b)이 `<think>…</think>` 블록이나 코드펜스·설명을 섞어 출력해도 견고하게 JSON 을 추출한다(think 선제거 + 문자열-인식 균형 중괄호 파서 + 전체 파싱 + `{"raw"}` 최종 폴백). *(pipeline.extract_json)*
- [x] FR-37. `/api/session` 응답에 분석 메타(`persona_analyzed: bool`, `persona_provider: "gemini"|"ollama"|null`)만 선택 노출한다. 페르소나 요약·어휘 인용·대화 원문은 응답에 **포함하지 않는다**(DR 위반 방지).

> Phase 7 구현 완료 — 커밋 `d74ee1f`(2026-06-09). 정적 게이트(py_compile + tsc + vite build) 통과, 적대적 리뷰 approve, DR no-leak 감사 통과. live 검증은 RUNBOOK.

> 도메인 주의(persora 대비 라벨 반전): persora 의 `name`(분석 대상)이 SoCall 에서는 곧 아바타다. UI 안내 문구로 "상대방 = 아바타가 흉내 낼 인물" 을 명시한다(FR-30).

### Goals 추가
- (G7-1) 통화 아바타가 대화 내역에서 추출한 상대방의 실제 말투(어미·자주 쓰는 표현·문장 길이)로 응답하여, 정적 페르소나 대비 일관성·자연스러움을 높인다.
- (G7-2) 대화 내역 입력을 붙여넣기·파일 첨부 두 경로로 단순화하고, 카카오톡 export 머리말을 자동 정리한다.
- (G7-3) 분석은 부가가치이며 절대 필수 경로가 아니다 — 어떤 분석 실패도 통화 시작을 막지 않는다.

### DR 추가 (프라이버시)
- DR-6. 대화 원문(`chat_history`/정리본)·분석 페르소나 JSON(`persona_fields`/`my_persona_fields`)·LLM 원문(`raw`)은 **in-memory Session 에만** 둔다. SESSION_DIR 디스크(source.jpg/ref_audio.wav 옆)·로그·`/api/session`·`/api/history` 등 어떤 응답에도 기록·노출하지 않는다(기존 chat_history 미기록 정책 연장).
- DR-7. 분석 LLM 호출의 에러 분류 메시지·로그에는 api_key·프롬프트·대화·응답을 절대 포함하지 않는다(기존 NFR-3 연장). 관찰 로그는 `persona_analyzed`(bool)·`persona_provider`(enum) 만 허용한다.
- DR-8. `name`/`my_name` 은 in-memory Session 필드로만 보관하며 통화 프롬프트 구성·화자 표시 외 용도로 디스크 기록하지 않는다.
