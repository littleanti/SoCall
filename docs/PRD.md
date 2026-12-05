# PRD — SoCall (AI 영상통화 말벗)

> **현재 상태 문서**다 — 지금 코드가 만족하는 요구사항과 범위를 적는다. 변경 이력은 [`LOG.md`](./LOG.md), 작업 계획은 [`PLAN.md`](./PLAN.md), 설계·계약은 [`TRD.md`](./TRD.md).
> 최종 정정: 2026-12-05 (LOG D23 — 모듈 분리·입력 경계, 구현 위치 갱신). 요구사항 ID(FR/DR/NFR/A/R)는 코드 주석·보조 문서가 참조하므로 **번호를 바꾸지 않는다**.

## 0. 문서 인덱스

| 문서 | 역할 | 갱신 방식 |
|---|---|---|
| `PRD.md` | 요구사항·범위·성공 기준 | 정정(현재 상태) |
| `TRD.md` | 아키텍처·모듈 계약·구성값 | 정정(현재 상태) |
| `PLAN.md` | 마일스톤(`M*`)·작업 항목 | 정정 + 체크 |
| `LOG.md` | 변경 이력(`Dn`) | 추가(append) |
| `WIREFRAMES.md` | 화면 설계(시작·홈·만들기·프로필·설정·통화) + UX 조사 | 보조 |
| `PERSONA.md` | 페르소나 분석 상세(§4.8의 단일 참조) | 보조 |
| `RUNBOOK.md` | live 수동 검증 절차 | 보조 |
| `VOICE_TROUBLESHOOTING.md` | 음성 인식 장애 트리아지 | 보조 |

## 1. 배경 및 목적

SoCall(Social Call)은 돌아가신 가족·지인을 그리워하는 노인을 위한 **AI 영상통화 말벗 서비스**다. 사용자가 인물 사진·목소리 샘플·대화 내역을 올리면, 서버가 대화 내역에서 그 인물의 말투를 분석해 페르소나를 만들고(LLM), 답변을 그 목소리로 합성하며(XTTS v2), 사진을 말하는 영상으로 움직여(SadTalker) 통화 화면에서 재생한다.

구조는 **FastAPI 단일 서버 + 서버 GPU 파이프라인(LLM→TTS→SadTalker) + 모바일 React SPA**다. LLM은 **Google Gemini 하나**이며, 서버가 `backend/.env`의 키 여러 개를 돌려 쓴다(LOG D22). TTS·SadTalker는 GPU·Python 전용이라 반드시 서버에서 돈다. LLM도 서버에서 호출해 한 턴(LLM→TTS→영상)을 하나의 작업으로 묶는다.

핵심 한 줄: **"AI 연산은 서버 GPU에, UI는 모바일 React로, 대화는 그리운 사람의 말투로."**

## 2. 목표(Goals) / 비목표(Non-Goals)

### Goals
- G1. 사용자는 키를 다루지 않는다 — 서버가 `backend/.env`의 Gemini API 키 풀로 LLM을 호출한다(LOG D22).
- G2. 한 키가 한도 초과(429)·타임아웃·서버 오류를 내면 **다음 키로 자동 로테이션**해 통화가 끊기지 않게 한다. 인증 오류 키는 제외한다.
- G3. 모바일 우선 React + Vite + Tailwind SPA로 시작(게스트) → 홈(연락처) → 만들기·프로필·설정 → 통화 화면을 제공한다(§4.9, LOG D26).
- G4. 한 턴(LLM→TTS→SadTalker)은 GPU 직렬 큐의 단일 작업이며, REST·WebSocket으로 결과를 받는다.
- G5. 모든 키 소진·망 단절·차단 같은 오류를 사용자 친화 메시지로 바꾼다(스택트레이스 비노출).
- G6. 빌드된 React `dist/`를 FastAPI가 같은 출처로 서빙한다(CORS 불필요).
- G7. 음성 대화 모드 — 사용자가 말로 대화하면 브라우저 STT → 기존 파이프라인으로 핸즈프리 통화를 제공한다(§4.7).
- G8. 대화 내역에서 상대방의 실제 말투(어미·자주 쓰는 표현·문장 길이)를 분석해 통화 응답에 반영한다(§4.8). 분석은 부가가치일 뿐, 실패해도 통화 시작을 막지 않는다.

### Non-Goals
- N1. 가입·로그인·기기 간 동기화. 대신 이 브라우저에 묶인 **게스트 계정** 하나만 둔다(httpOnly 쿠키, 30일 미사용 시 삭제 — §4.9, LOG D26).
- N2. 여러 LLM 공급자 지원 — Gemini 하나만 쓴다(Ollama 폴백·사용자 키 입력은 D22에서 제거).
- N3. 수평 확장·다중 워커·로드밸런서(단일 GPU·단일 인스턴스·in-memory 세션을 설계 제약으로 수용).
- N4. 브라우저에서 LLM 직접 호출(파이프라인 원자성을 깨므로 배제).
- N5. TTS/토킹헤드 엔진 교체.

## 3. 대상 사용자 & 핵심 가치

- **대상**: 돌아가신 가족·지인을 그리워하는 **노인**과 이를 돕는 **돌봄 제공자**(복지사·가족). 모바일 중심.
- **가치**: 그리운 인물의 얼굴·목소리·말투로 대화하는 정서적 위안 / 키 발급·입력 없이 바로 통화 시작(키는 운영자가 서버에서 관리).

## 4. 기능 요구사항 (FR)

> 각 항목 끝의 *구현*은 현재 코드 위치다.

### 4.1 세션 & 입력
- FR-1. 인물 사진(jpg/png)·목소리 샘플(wav·mp3·m4a 등 `audio/*`)·대화 내역(텍스트, 선택)·이름으로 **연락처**를 만든다(§4.9 FR-40). 서버가 사진(EXIF 회전·긴 변 1024·짝수 해상도)과 목소리(무음 제거·음량 정규화·최대 30초)를 정규화해 연락처 폴더에 저장하고, 말소리가 3초 미만이거나 읽을 수 없는 파일이면 바로 400으로 알려 준다(§D25). 사진 15MB·목소리 30MB를 넘거나 빈 파일이면 이유를 알려 준다(413/400 — 청크 전송 포함, 업로드 전 클라이언트도 같은 한도로 확인). 저장 직후 첫 통화를 걸어 **바로 발신 화면으로 들어가고** 준비는 백그라운드로 진행된다(§D24·D26). 마법사는 사진(정면·밝은 곳)·목소리(조용한 곳, 혼자 10초 이상) 가이드를 보여 준다. *구현: `server.py` `POST /api/contacts`·`POST /api/contacts/{cid}/call`, `NewContactPage.tsx`* (D26에서 1회성 `POST /api/session` 폐지)
- FR-2. 연락처를 만들면 페르소나 분석과 idle 영상 N개(`IDLE_VIDEO_COUNT=2`) 생성을 병렬로 돌린다(연락처당 한 번 — FR-41). 준비 중인 연락처에 건 통화는 "○○에게 전화 거는 중..." 화면(사진·펄스·단계 문구 "얼굴을 준비하고 있어요 (k/N)"·경과 시간·끊기)에서 연락처 진행을 그대로 비추고, 끝나면 idle 영상으로 넘어간다. 사진에서 얼굴을 찾지 못하는 등 준비가 실패하면 같은 화면에서 사유와 "홈으로"를 보여 주고, 그 연락처에 다시 걸면 다시 준비한다. 준비 중에는 메시지를 받지 않는다(409). *구현: `session_manager.create_contact` → `_prepare_persona`(I/O 풀)·`_prepare_idle`(GPU 큐), `start_call`, `CallStatusScreen`, `hooks/useSessionPrep`*
- FR-3. 대화 내역으로 통화용 시스템 프롬프트(페르소나)를 만든다 — 분석 성공 시 동적 프롬프트(FR-34), 실패 시 정적 프롬프트(FR-35). *구현: `persona.resolve_persona` → `build_call_persona_prompt` / `build_persona`*
- FR-4. 어떤 화면에도 키 입력란을 두지 않는다. 대신 "대화 내역·메시지가 Google Gemini로 전송됨"을 고지한다(DR-1). *구현: `NewContactPage.tsx` 4단계·`SettingsPage.tsx` 고지 문구* (D22에서 BYOK 입력 제거)

### 4.2 LLM 응답
- FR-5. 사용자 메시지에 대해 페르소나와 최근 대화(최대 10턴)를 문맥으로 응답을 만든다. *구현: `pipeline.generate_response`*
- FR-6. LLM은 Gemini(`gemini-3.1-flash-lite`, REST 직접 호출)이며 서버 키 풀(`GEMINI_API_KEYS`)로 호출한다. *구현: `llm.GeminiClient`, `pipeline.generate_response`*
- FR-7. 429(한도)·타임아웃·5xx·망 오류면 그 키에 쿨다운을 걸고 다음 키로 재시도한다. 인증 오류 키는 비활성화하고, 요청 자체가 잘못됐거나(400) 안전 정책으로 차단되면 재시도하지 않는다. *구현: `llm.GeminiKeyPool`, `llm.classify_http_error`*
- FR-8. 모든 키가 실패하면 사용자 친화 오류("잠시 후 다시 말씀해 주세요" 등)를 `job.error` → `/api/status`·WS로 전달한다. *구현: `llm.LLMError`, `session_manager._run_pipeline`*

### 4.3 음성·영상 파이프라인
- FR-9. 응답 텍스트를 업로드한 목소리로 클로닝 합성한다(XTTS v2, 화자 임베딩 LRU 캐시 8). 합성 전 이모지·마크다운·"ㅋㅋ"(→ "하하")·"ㅠㅠ"를 정리하고(화면 텍스트는 그대로), 합성 후 앞뒤 무음 정리·피크 −1dBFS·페이드·PCM_16으로 내보낸다. 말 속도는 `TTS_SPEED`(기본 1.0)(§D25). *구현: `tts.synthesize_voice`, `get_speaker_latents`*
- FR-10. 합성 음성으로 사진을 말하는 영상으로 만든다(SadTalker full 모드, batch 2, 소스 3DMM LRU 캐시 8, H.264 crf 20·짝수 해상도 재인코딩, §D25). 서버 시작 시 TTS·SadTalker를 미리 올려 첫 통화가 모델 로딩을 기다리지 않는다. *구현: `avatar.animate_avatar`, `media.transcode_to_h264`*
- FR-11. LLM→TTS→SadTalker를 단일 백그라운드 작업으로 직렬 실행하고(GPU `max_workers=1`) 상태를 `pending→processing→done|error`로 관리한다. *구현: `pipeline.run_turn`, `session_manager._run_pipeline`*

### 4.4 실시간 통화 화면
- FR-12. idle 영상(2개, 정방향 + 역방향 팰린드롬이라 반복해도 경계가 이어짐, §D25)을 더블 버퍼로 끊김 없이 순환 재생한다. *구현: `components/VideoStage`*
- FR-13. 작업이 끝나면 응답 영상을 재생하고 음성은 Web Audio로 동기 재생한다. 음성은 미리 디코드해 두었다가 영상이 실제로 흐르기 시작하는 `playing` 시점에 시작한다(입 모양과 싱크, §D25). idle ↔ 응답 전환은 300ms 크로스페이드이고, 응답 영상이 재생되지 않으면 안내 후 idle로 돌아간다(멈춤 없음, §D24). *구현: `VideoStage.playResponse`, `hooks/useWebAudio`*
- FR-14. WebSocket으로 작업 단계(`job_stage` llm → tts → video)와 완료를 받고, 소켓이 열려 있지 않으면 폴링(1.5s)으로 폴백한다(열려 있어도 5s 안전 폴링, §D23). 상태 문구가 "생각하고 있어요 → 목소리를 만들고 있어요 → 얼굴 영상을 만들고 있어요 → 말하는 중"으로 바뀌고, 응답 텍스트는 tts 단계에서 먼저 대화창에 보인다(§D24). 메시지는 500자까지. *구현: `lib/ws.ts`, `hooks/useSessionSocket`·`useJobRunner`, `server.py /ws`*
- FR-15. 영상은 항상 muted 자동재생, AudioContext는 사용자 제스처 안에서 unlock한다(모바일 autoplay 정책). *구현: `useWebAudio.ensureAudioContext`*
- FR-16. 대화 기록을 표시하고 세션 history를 불러온다(D28부터 마지막 대화는 자막, 전체는 "대화 기록" 시트). 응답 작업이 실패하면 서버가 그 턴의 history를 되돌리고, 실패한 말풍선에 "↻ 다시 보내기"를 단다(먼저 보인 응답 텍스트는 지운다, §D24). 세션이 없거나 만료되면 "통화가 끝났어요" + "처음으로" 화면을 보여 준다. *구현: `CallPage`, `CallCaptions`, `HistorySheet`·`ChatLog`, `GET /api/history`*
- FR-46. 통화 화면은 영상통화처럼 상대 얼굴을 **화면 전체**에 띄우고, 이름·통화 시간·상태와 버튼을 그 위에 겹친다. 대화 글은 **마지막 대화만** 이름·상태 아래 자막(내 말 1줄 + 응답 최대 3줄)으로 보이고 끌 수 있다 — 위에 두는 것은 화면 높이에 맞춘 얼굴의 입을 가리지 않기 위해서다. 글 입력창은 글자 모드에서만, 지난 대화는 "대화 기록" 버튼을 눌렀을 때만(하단 시트) 보인다. 얼굴이 잘릴 만큼 사진 비율이 다르면(40% 넘게 잘림) 화면 안에 다 들어오게 맞추고, 높이가 낮은 화면(가로 휴대폰·작은 휴대폰·키보드)에서는 자막을 응답 1줄로, 버튼을 작게 줄인다. 응답 자막을 누르면 대화 기록이 열린다. 버튼이 저절로 숨는 방식은 쓰지 않는다(§D28). *구현: `CallPage`, `components/{VideoStage,CallCaptions,CallControls,HistorySheet}`*
- FR-17. 통화 상태머신은 useRef 기반 React로 구현하고, WS·타이머·blob URL·오디오·인식기를 정리한다(StrictMode 이중 마운트 안전). *구현: 각 훅·`VideoStage`의 cleanup (D23에서 단일 effect를 조각별로 분리)*

### 4.5 모바일 React UI
- FR-18. 화면은 라우트 6개 — `/welcome`(WelcomePage), `/`(HomePage), `/contacts/new`(NewContactPage), `/contacts/:contactId`(ContactPage), `/settings`(SettingsPage), `/call/:sessionId`(CallPage). 그 밖의 주소는 홈으로. 전역 헤더 없이 화면마다 머리말(뒤로·제목)을 둔다. *구현: `App.tsx`, `components/PageHeader.tsx`* (D26에서 2개 → 6개)
- FR-19. persora풍 Tailwind 모바일 프리미티브(sticky 헤더, max-w 컨테이너, rounded-2xl 카드, 파일 드롭존, 3-dot 로딩, Toast). *구현: `index.css`, `tailwind.config.js`, `components/Toast.tsx`*
- FR-20. 키 입력 게이트·온보딩 모달이 없다. 유일한 관문은 게스트 게이트 — 게스트 쿠키가 없으면 `/welcome`, 있으면 `/welcome` 대신 홈(서버에 닿지 못하면 "다시 시도" 화면). *구현: `App.tsx`, `hooks/useGuest.tsx`*
- FR-21. 하단 탭 네비게이션은 쓰지 않는다 — 홈이 허브이고 나머지는 홈에서 한 단계(설정·프로필·만들기·통화). 어르신에게 탭 전환은 길을 잃게 한다(`WIREFRAMES.md` P3). *구현: `App.tsx`*

### 4.6 상태 표시 & 안내
- FR-22. (D22에서 폐지) LLM 제공자 뱃지 — 제공자가 Gemini 하나라 표시하지 않는다.
- FR-23. 데이터 전송·보관을 고지한다 — 대화와 통화 메시지는 Gemini로 전송, 사진·목소리·말투 요약은 게스트 계정에 보관, 대화 원문은 저장 안 함, 30일 미사용 시 삭제. 시작 화면에는 30일 삭제를 짧게 알린다. *구현: `NewContactPage.tsx` 4단계, `SettingsPage.tsx` "내 데이터", `WelcomePage.tsx`*

### 4.7 음성 대화 모드
> STT는 **브라우저 Web Speech API**(결정 A, 2026-06-10). 인식 텍스트만 기존 `/api/message`로 보내므로 백엔드 변경이 없다. 상세 계약은 TRD §11, 장애 대응은 `VOICE_TROUBLESHOOTING.md`.

- FR-24. 통화 화면에서 음성/텍스트 입력 모드를 토글한다(D28부터 하단 버튼 줄의 "음성"·"글자" 버튼). 음성 모드에서 "음성"을 다시 누르면 음소거(마이크 끔 — 응답이 끝나도 다시 듣지 않음), 한 번 더 누르면 해제한다. 글자로 갔다가 음성을 다시 고르면 음소거는 풀리고, 대화 기록을 열고 닫는 것은 음소거에 영향이 없다. 마이크 버튼을 누른 뒤 0.8초 안의 다음 탭은 무시한다(두 번 눌림 — §D29). *구현: `CallPage.handleMicButton`, `useVoiceInput.mute`/`unmute`* 미지원 브라우저는 토글을 숨기고, 비보안 접속(`http://<LAN IP>`)이면 이유를 안내한다. *구현: `useVoiceInput.enableVoice`/`enableText`, `CallControls`, `speech.getSpeechSupport`*
- FR-25. 사용자가 말을 멈추면 인식을 자동 종료하고 응답 생성을 시작한다(턴테이킹). *구현: `speech.ts` `continuous=false`*
- FR-26. 응답 영상이 끝나면 자동으로 다시 듣는다(음소거가 아니면 — FR-24, §D29). 무발화가 8회 이어지면 텍스트 모드로 돌아가며, 3회째부터 마이크 점검 힌트를 보인다. *구현: `handleResponseEnded`, `MAX_SILENT_CYCLES`, `SILENT_HINT_CYCLES`*
- FR-27. 듣는 중(마이크 펄스)·인식 중 텍스트(라이브 자막)·안내 문구를 보인다(D28부터 마이크 버튼의 링 + 자막 자리). *구현: `components/CallControls`·`CallCaptions` (D28에서 `VoicePanel` 삭제)*
- FR-28. half-duplex — 작업 진행·응답 재생 중엔 마이크를 끈다. 권한 거부·network·장치 없음 같은 회복 불가 오류는 즉시 텍스트 모드로 전환하고 원인을 안내한다. *구현: `startListening` 가드, `FATAL_SPEECH_ERRORS`, `fallbackToText`*

### 4.8 대화 내역 기반 페르소나 분석
> 상세 단일 참조: `PERSONA.md`. 계약: TRD §12.

- FR-29. 대화 내역은 textarea 붙여넣기 또는 `.txt` 첨부로 넣는다(카카오톡 export 머리말 자동 정리, 말미 6000자). *구현: `NewContactPage` 4단계, `lib/chatFile.ts`*
- FR-30. 상대방 이름(`name`, 필수)과 나의 이름(`my_name`, 선택)을 받는다. `name`=아바타가 연기할 인물, `my_name`=노인 사용자(호칭). *구현: `NewContactPage` 1단계, `POST /api/contacts`*
- FR-31. 대화에서 상대방(과 선택적으로 사용자)의 페르소나 11개 필드(persora `PERSONA_FIELDS`)를 분석한다 — 특히 경어 수준·어미와 문장 길이. *구현: `persona.analyze_persona`*
- FR-32. 분석은 같은 Gemini 키 풀로 무상태 1-shot 호출한다(JSON 모드 `responseMimeType=application/json` + JSON 강제 system 프롬프트). *구현: `persona.analyze_persona` → `llm.GeminiClient.generate(json_mode=True)`*
- FR-33. `my_name`이 있으면 이중 분석(`{other_persona, my_persona}`), 없으면 단일 분석(평면). *구현: `build_persona_analysis_prompt`*
- FR-34. 분석 결과로 통화 프롬프트를 만든다(말투 요약 + 2문장 이내·따뜻함·TTS 친화(이모지·괄호 금지)·`my_name` 호명·AI 비공개·지어내기 금지). *구현: `build_call_persona_prompt`*
- FR-35. 분석 실패·JSON 파싱 실패·최소 유효성 미달이면 정적 `build_persona`로 폴백하고, 세션 준비는 분석 때문에 실패하지 않는다(정적 페르소나로 먼저 등록해 두고 분석 결과로 교체, §D24; 얼굴 미검출·업로드 오류는 FR-1/FR-2). *구현: `persona.resolve_persona`, `session_manager._prepare_persona`*
- FR-36. `<think>` 블록·코드펜스·설명이 섞인 출력에서도 JSON을 추출한다. *구현: `persona.extract_json`*
- FR-37. 세션·연락처 응답에는 분석 메타(`persona_analyzed`)만 싣는다 — 페르소나 요약·어휘 인용·대화 원문은 싣지 않는다. *구현: `server.py`*

### 4.9 게스트 계정 · 연락처 · 홈 화면 (LOG D26)
> 화면 설계·근거 조사: `WIREFRAMES.md`. 계약: TRD §13. 가입·로그인은 두지 않는다 — **게스트 계정 하나**로만 쓴다.

- FR-38. 처음 들어오면 시작 화면(`/welcome`)에서 "게스트로 시작하기" 하나로 게스트 계정을 만든다. 계정은 이 브라우저의 httpOnly 쿠키로 식별하고, 쿠키가 없으면 어떤 주소로 들어와도 시작 화면으로 보낸다. 다른 사이트가 보낸 쓰기 요청(게스트 만들기·삭제·연락처 만들기 등)은 받지 않는다 — 내 게스트 쿠키가 남의 사이트에서 덮어써지지 않게(403, 독립 리뷰 반영 — LOG D26).
- FR-39. 홈(`/`)은 내가 만든 연락처 목록이다 — 사진·이름·마지막 통화·통화 횟수, 카드마다 바로 거는 영상통화 버튼, "새 연락처 만들기". 준비 중·준비 실패 상태를 카드에 보인다. 연락처가 없으면 3단계 안내와 "첫 연락처 만들기".
- FR-40. 새 연락처는 4단계 마법사(이름 → 사진 → 목소리 → 대화 내역(선택))로 만들고, 마지막 "저장하고 전화 걸기"로 저장과 첫 통화를 한 번에 한다. 서버 검증 오류는 해당 단계로 돌아가 보여 준다. 게스트당 20명까지.
- FR-41. 연락처의 말투 분석과 대기 영상은 만들 때 **한 번만** 준비해 보관한다. 준비된 연락처에 다시 걸면 업로드·분석·대기 영상 생성 없이 바로 통화가 시작된다(실측: 탭 → 대기 영상 재생 0.06초, 첫 준비 약 25초 — LOG D26). 준비가 실패한 연락처에 걸면 다시 준비한다.
- FR-42. 연락처 프로필(`/contacts/:id`) — 큰 사진·이름·통화 기록 요약·말투 분석 여부, 영상통화 걸기, 연락처 삭제(2단계 확인).
- FR-43. 설정(`/settings`) — 글자 크기 3단계(보통·크게·아주 크게, 즉시 적용·브라우저 저장), 게스트 정보(시작일·연락처 수·이 브라우저에서만 보임), 데이터 안내, 모든 데이터 지우기(2단계 확인 → 시작 화면).
- FR-44. 통화 화면은 화면 전체를 쓰고 상단에 상대 이름·통화 시간을 보인다. 끝내면 홈으로 돌아가 "통화를 마쳤어요 · m분 s초"를 알린다. 발신 화면은 "○○에게 전화 거는 중..."과 끊기 버튼(준비는 계속)을 보인다.
- FR-45. 통화 세션은 만든 게스트만 볼 수 있다 — 다른 게스트(또는 쿠키 없음)의 세션 조회·메시지·미디어·WS는 404(WS 4404).

## 5. 데이터 & 프라이버시 (DR)

> 사망한 가족의 대화 원문은 **극히 민감한 개인정보**다. LLM이 외부(Google Gemini)라서 대화가 서버를 거쳐 Google로 나간다.

- DR-1. 대화 내역(분석용)과 통화 메시지·최근 대화는 서버를 거쳐 Google Gemini API로 전송된다 — 연락처 만들기·설정에서 고지한다(FR-23).
- DR-2. (D22에서 폐지) "키 미입력 시 완전 로컬" 선택지 — Ollama 제거로 없어졌다. 사진·목소리·생성 영상은 여전히 서버 밖으로 나가지 않는다.
- DR-3. Gemini 키는 서버 `backend/.env`(gitignore)에만 둔다 — 브라우저로 보내지 않고, 로그·API 응답·`job.error`에 남기지 않는다(로그는 키 순번 `#n`만). 키는 URL이 아닌 헤더로 보낸다.
- DR-4. 통화 세션(응답 영상·음성·대화 기록)은 TTL(3600s)이 지나면 메모리와 디스크에서 지운다. 게스트 계정과 연락처는 30일(`GUEST_TTL_S`) 동안 쓰지 않으면 지운다(통화 중인 게스트는 보류). 설정의 "모든 데이터 지우기"·연락처 삭제는 즉시 지우고 열린 통화도 끊는다(§D26).
- DR-5. 연락처(정리한 사진·목소리, 이름·나의 이름, 말투 분석 필드, 대기 영상)는 게스트 폴더 `output/guests/<gid>/contacts/<cid>/`에 보관한다. 통화마다 생기는 응답 미디어는 세션 디렉터리에 두고 TTL 정리한다.
- DR-6. 대화 원문·원문이 들어간 정적 폴백 프롬프트·LLM 원문은 메모리에만 둔다(디스크·로그·응답 비노출). 디스크의 `contact.json`에는 말투 분석 필드만 있고, API 응답에는 그것도 싣지 않는다(`persona_analyzed` bool만).
- DR-7. 분석 오류 메시지·로그에 키·프롬프트·대화·응답을 넣지 않는다. 관찰 로그는 `persona_analyzed`(bool)만.
- DR-8. `name`/`my_name`은 연락처 표시·프롬프트 구성·호칭 외에 쓰지 않는다. 게스트 데이터는 그 게스트의 쿠키로만 열린다(FR-45).

## 6. 비기능 요구사항 (NFR)
- NFR-1. 모바일 우선, persora와 같은 계열의 React + Tailwind 디자인 토큰. 어르신 접근성: 본문 18px(`text-lg`), 주 버튼 높이 56px 이상·그 밖의 터치 영역 48px 이상, 아이콘에는 글자 라벨, 글자 크기 3단계(100·112.5·125%), 되돌릴 수 없는 일(통화 종료·연락처 삭제·모두 지우기)은 2단계 확인(3초 안에 한 번 더, 브라우저 confirm 대화상자 없음 — §D24·D26).
- NFR-2. 단일 인스턴스(단일 GPU, in-memory 세션·WS)를 전제로 한다.
- NFR-3. 키·대화·프롬프트를 콘솔·서버 로그에 남기지 않는다(음성 인식 로그는 오류 코드만).
- NFR-4. 핀 고정 스택(`numpy<2.0.0`, `transformers==4.36.2`)을 깨지 않는다 — LLM은 `requests`로 REST를 직접 호출해 LangChain 계열 의존성을 두지 않는다(D22).
- NFR-5. 평문 HTTP(LAN)에서는 브라우저가 마이크를 막고 대화가 평문으로 오간다 — 음성 모드와 실사용은 HTTPS 또는 localhost를 전제한다.
- NFR-6. Gemini 지연을 줄이려 `thinkingBudget=0`을 쓴다. 한 키 시도의 읽기 타임아웃은 30초(`GEMINI_TIMEOUT_S`).

## 7. 성공 기준 (Acceptance)
- A1. 통화하면 서버 키 풀로 Gemini가 답한다(키 입력 없음).
- A2. 한 키가 429·타임아웃·5xx를 내면 다음 키로 넘어가 답이 나온다.
- A3. 모든 키가 실패하면 친절한 오류가 나오고 스택트레이스·키는 보이지 않는다.
- A4. 모바일(iOS Safari/Chrome)에서 idle·응답 영상이 자동재생되고 음성은 제스처 후 재생된다.
- A5. `/call/:id` 새로고침 딥링크가 동작하고 WS 중복 연결이 없다.
- A6. `npm run build` 후 FastAPI가 `dist/`를 같은 출처로 서빙한다.
- A7. 키·대화 원문이 서버 로그·응답에 나오지 않는다.
- A8. 음성 모드에서 말하면 자동 전송되고, 응답이 끝나면 다시 듣는다(음소거면 듣지 않음 — §D29)(RUNBOOK §6).
- A9. 분석이 실패해도 세션이 만들어지고 정적 페르소나로 통화가 된다.

> 검증 상태: A1은 live 스모크 통과, A2·A3는 단위 테스트(HTTP 목) 통과(LOG D22). A6·A7·A9는 정적 검증 완료(D12·D15). A4·A5·A8은 live 미실행 — `RUNBOOK.md`.

## 8. 리스크 & 완화 (현재 상태)
- R1. (해소) 사용자 키 교차 유출 — 사용자 키 자체를 받지 않는다(D22).
- R2. (high) 민감 대화의 클라우드 전송 → 전송 고지(DR-1). 오프라인에서는 통화 불가(Ollama 폴백 제거로 수용한 트레이드오프, D22).
- R3. (high) 의존성 충돌 → M0 dry-run 통과, 버전 핀(NFR-4).
- R4. (medium) 서버 키 유출 → `.env` gitignore, 헤더 전송, 로그엔 순번만(DR-3). 키별 한도는 로테이션으로 분산.
- R5. (medium) 모바일 autoplay → 제스처 안에서 동기 unlock(FR-15).
- R6. (medium) StrictMode 이중 마운트 → idempotent WS + 단일 cleanup(FR-17).
- R7. (medium) SPA catch-all이 API를 가로챔 → `/api`·`/media`·`/ws`를 먼저 등록(TRD §6).
- R8. (medium) Gemini API 변경 → REST 계약(`generateContent`, `thinkingConfig`, `responseMimeType`)을 live 스모크로 확인(D22).
- R9. (low) 프로세스 재시작 시 통화 세션 유실 → 연락처는 디스크에 남으므로 홈에서 다시 걸면 된다. 준비 중이던 연락처는 재시작 때 "준비가 중단됐어요"로 바뀌고 다시 걸면 다시 준비한다(§D26).
- R11. (medium) 누구나 게스트를 만들 수 있어 디스크를 채울 수 있다 → 게스트당 연락처 20명, 업로드 크기 상한, 30일 미사용 삭제로 줄인다. 단일 인스턴스·신뢰 네트워크 전제(NFR-2)의 잔여 위험으로 수용 — 공개 배포 시 게스트 생성 속도 제한이 필요하다(§D26).
- R10. (medium) STT 플랫폼 편차·프라이버시 → 미지원 감지 폴백, 브라우저 엔진 경유 고지, 비보안 컨텍스트 안내(LOG D20). live 검증은 RUNBOOK §6.

## 9. 결정 사항 (확정)
| 결정 | 내용 | LOG |
|---|---|---|
| LLM 전략 | Gemini 단일, 서버사이드 호출 (구: Gemini + Ollama 폴백, D8) | D22 |
| LLM 키 | 서버 `.env` 키 풀 + 429·타임아웃·5xx 로테이션 (구: 사용자 입력 BYOK, D9) | D22 |
| Gemini 모델 | `gemini-3.1-flash-lite`, `thinkingBudget=0` | D8 |
| LLM 어댑터 | `requests` REST 직접 호출 (구: `langchain-google-genai`) | D22 |
| 프론트 빌드 | `dist/`는 커밋하지 않고 항상 빌드 | D9 |
| 계정 | 가입 없는 게스트 계정(httpOnly 쿠키) + 서버에 연락처 보관, 대화 원문은 비저장, 30일 미사용 삭제 | D26 |
| STT | 브라우저 Web Speech API(결정 A), 서버 Whisper는 미래 옵션 | D16 |
| 토킹헤드 전처리 | SadTalker `full` + H.264 재인코딩 | D13 |
| 페르소나 | 분석 best-effort, 실패 시 정적 폴백 | D15 |
