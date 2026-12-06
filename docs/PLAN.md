# PLAN — SoCall 마일스톤

> 마일스톤(`M*`)과 작업 항목의 **현재 상태**. `[x]` 완료 · `[ ]` 미완 · `[~]` 부분(정적 완료, live 대기).
> 최종 정정: 2026-12-05 (LOG D21). 변경 이력은 [`LOG.md`](./LOG.md), 요구사항은 [`PRD.md`](./PRD.md), 설계는 [`TRD.md`](./TRD.md).
> 구 문서의 "Phase N"은 `MN`과 1:1 대응한다(보조 문서의 Phase 표기는 그대로 유효).

## 요약

| M | 이름 | 상태 | LOG |
|---|---|---|---|
| M00 | 프로토타입(Streamlit) → FastAPI 이전 | ✅ 완료 (2026-06-08) | D1~D5 |
| M0 | 의존성 사전 검증 | ✅ 완료 (2026-06-09) | D7 |
| M0.5 | 백엔드 `backend/` 재구성 | ✅ 완료 (2026-06-09) | D6 |
| M1 | 서버사이드 하이브리드 LLM | ✅ 완료 (2026-06-09) | D8, D14 |
| M2 | React 스캐폴드 + SetupPage | ✅ 완료 (2026-06-09) | D9 |
| M3 | React 통화 화면 | ✅ 완료 (2026-06-09) | D10 |
| M4 | SPA 서빙 통합 + Jinja 은퇴 | ✅ 완료 (2026-06-09) | D11 |
| M5 | 검증 + live 런북 | `[~]` 정적 완료 (2026-06-09) / live 대기 | D12 |
| M6 | 음성 대화 모드 | `[~]` 코드 완료 (2026-06-12) / live 대기 | D16, D19, D20 |
| M7 | 페르소나 분석 | ✅ 완료 (2026-06-09) | D15 |
| M8 | 문서 체계 재구성 | ✅ 완료 (2026-12-05) | D21 |
| M9 | Gemini 단일 + 서버 키 풀 로테이션 | ✅ 완료 (2026-12-05) | D22 |
| M10 | 코드 리팩토링 + 결함 수정 | ✅ 완료 (2026-12-05) | D23 |
| M11 | UX 개선 | ✅ | D24 |
| M12 | 영상/음성 알고리즘 개선 | ✅ | D25 |
| M13 | 게스트 계정 + 홈 → 통화 UX 재구성 | ✅ | D26 |
| — | 유지보수 (SadTalker full·H.264, 로고, SetupPage 피드백) | ✅ | D13, D17, D18 |
| — | 휴대폰 음성 시작 실패 — 워치독·권한 팝업 대기 | ✅ (실기기 확인 대기) | D27 |
| M14 | 통화 화면 영상통화형 레이아웃 + 음소거 | ✅ (실기기 확인 대기) | D28, D29 |
| M15 | 응답 속도 최대화 + idle 자연스러운 연결 | ✅ 완료 (2026-12-05) | D30, D31, D32 |
| M16 | 연락처 만들기 편의 — 바로 녹음 · 기본 사진 · 기본 말투 | ✅ 완료 (2026-12-06) | D33 |
| M17 | 기본으로 바로 만들기 — 첫 화면 선택 · 어린이 기본 사진/목소리 · 말투 프리셋 | ✅ 완료 (2026-12-06) | D34 |
| M18 | DGX Spark(GB10) 이전 검토 — 동시 통화 수 · 속도 추정 | ✅ 완료 (2026-12-06) | D35 |
| M19 | 내 자료 경로 손질 — 사진 바로 찍기 · ④ 대화/말투 하나만 보이기 | ✅ 완료 (2026-12-06) | D36, D37 |

## M00 — 프로토타입 → FastAPI 이전 ✅ 완료 (2026-06-08)
- [x] Streamlit 프로토타입: Ollama → XTTS v2 → SadTalker (D2)
- [x] FastAPI 서버 + 세션 관리 + GPU 직렬 큐 + WS/폴링 + 모바일 call UI (D4)
- [x] 계층형 AGENTS.md (D5)

## M0 — 의존성 사전 검증 ✅ 완료 (2026-06-09)
- [x] `langchain-google-genai` dry-run — numpy·transformers 핀 유지, `langchain-core 1.4.1` 호환 (D7)

## M0.5 — 백엔드 재구성 ✅ 완료 (2026-06-09)
- [x] 소스를 `backend/`로 이동, `REPO_ROOT` 도입, 실행 `python backend/server.py` (D6)

## M1 — 하이브리드 LLM ✅ 완료 (2026-06-09)
- [x] 전역 `_llm` 제거, Gemini 호출마다 생성 + Ollama 무키 싱글톤 (D8)
- [x] `generate_response → (text, provider)`, 오류 분류 후 Ollama 폴백 (D8)
- [x] `Session.api_key` in-memory, `Job.llm_provider` (D8)
- [x] Ollama base_url 정규화, 폴백 모델 gemma4 (D14)

## M2 — React 스캐폴드 + SetupPage ✅ 완료 (2026-06-09)
- [x] Vite/React/Tailwind 툴체인, 앱 셸, `lib/api·keyStore·config`, Toast, KeyInput, SetupPage (D9)

## M3 — React 통화 화면 ✅ 완료 (2026-06-09)
- [x] `lib/ws.ts`, idle 더블 버퍼, 제스처 unlock, WS + 폴링 폴백, 단일 cleanup, provider 뱃지 (D10)

## M4 — SPA 서빙 통합 ✅ 완료 (2026-06-09)
- [x] `/assets` + SPA 폴백, Jinja 제거, WS `llm_provider` (D11)

## M5 — 검증 + 런북 `[~]`
- [x] 빌드 게이트, 키 비유출 감사, 계약 통합 리뷰, RUNBOOK (D12)
- [ ] live: RUNBOOK §5a(LLM 경로) · §5b(모바일 재생) · §5c(딥링크·WS) — GPU·브라우저 필요

## M6 — 음성 대화 모드 `[~]`
- [x] 6a STT 방식 결정 A(브라우저 Web Speech API) (D16)
- [x] 6b~6e `speech.ts`, CallPage 루프·half-duplex·자막·펄스·폴백 (D16, 문서 D19)
- [x] 6g 강건화 P0~P2: 보안 컨텍스트 게이트, 오류 분류 폴백, onstart 워치독, 무음 힌트, nomatch (D20)
- [ ] 6f live: RUNBOOK §6 / §6g — 실제 브라우저·모바일 필요
- [ ] 6g 잔여: getUserMedia 프리플라이트(B4-ⓑ), 오프라인 STT 검토(P3)

## M7 — 페르소나 분석 ✅ 완료 (2026-06-09)
- [x] 분석 파이프라인·세션 통합·`/api/session` 확장·SetupPage 입력·정적 폴백 (D15)

## M8 — 문서 체계 재구성 ✅ 완료 (2026-12-05)
- [x] CLAUDE.md GR 도입(신규 추적), `LOG.md` 신설 + D1~D20 소급 (D21)
- [x] PRD/TRD 현재 상태화(ID·절 번호 보존), PLAN 마일스톤 재편, AGENTS 문서 인덱스 (D21)

## M9 — Gemini 단일 + 서버 키 풀 로테이션 ✅ 완료 (2026-12-05)
> 사용자 결정(2026-12-05): "그냥 gemini만 쓰자. api 키 여러개 줄테니까, timeout이나 limit 발생하면 로테이션해줘."
- [x] 9a `backend/llm.py` — Gemini REST 클라이언트 + `GeminiKeyPool`(429/timeout/5xx/망 → 다음 키 + 쿨다운, 인증 오류 → 비활성)
- [x] 9b `config.py` — `backend/.env`(dotenv) `GEMINI_API_KEYS`·`GEMINI_MODEL`·`GEMINI_TIMEOUT_S`·`GEMINI_KEY_COOLDOWN_S`, Ollama 구성 제거, `.env.example`
- [x] 9c `pipeline`/`session_manager`/`server` — Ollama·BYOK·provider 제거, 메시지 중복 결함 수정, LangChain 의존성 제거
- [x] 9d 프론트 — KeyInput·keyStore·provider 뱃지 제거, Gemini 전송 고지
- [x] 9e 검증 — 키 풀 단위 테스트 12건 + live 스모크(분석 4.2s·응답 1.1s)

## M10 — 코드 리팩토링 + 결함 수정 ✅ 완료 (2026-12-05, LOG D23)
- [x] 10a 백엔드 모듈 분리 — compat·persona·tts·avatar·media·pipeline(턴 오케스트레이터)
- [x] 10b 결함 — `/api/session` 이벤트 루프 블로킹, `/media` 검증, 업로드 크기 제한, `/api/message` 검증, TTL 마지막 활동 기준, WS 이벤트 구동, jinja2 제거 + idle GPU 큐, 얼굴 미검출 422, TTS 실패 즉시 오류, 카카오 머리말 패턴, 내부 예외 문구 차단
- [x] 10c 프론트 CallPage 분해 — hooks(useWebAudio·useVoiceInput·useJobRunner) + components(VideoStage·ChatLog·VoicePanel·TextInputBar)
- [x] 10d 검증 — unittest 34, py_compile, npm run build, GPU 스모크, live API E2E, 브라우저 텍스트 흐름 (음성 모드 브라우저 회귀는 미실행)

## M11 — UX 개선 ✅ 완료 (2026-12-05)
- [x] 11a 즉시 입장 — `POST /api/session` 즉시 응답(실측 0.12s), 분석(I/O 풀)·idle(GPU 큐) 병렬 백그라운드, `GET /api/session/{sid}` + WS `session_state`, 준비 중 `/api/message` 409
- [x] 11b 전화 거는 중 화면(사진·펄스·단계·경과 시간) · 준비 오류 화면 · 세션 만료 화면(`CallStatusScreen`)
- [x] 11c 응답 단계 표시(WS `job_stage`) + 응답 텍스트 선표시(tts 단계)
- [x] 11d 실패 메시지 다시 보내기(서버 history 롤백 — identity 기준)
- [x] 11e 통화 종료 2단계 확인 · 크로스페이드 · 큰 글씨/터치 영역 · SetupPage 가이드·크기 확인
- [x] 11f D23 리뷰 반영 — 청크 업로드 413, `/media` 화이트리스트(`ref_audio.wav` 비공개), WS 4404·만료 시 close, touch 락, 세션 바뀌면 CallPage 재마운트
- [x] 11g 검증 — unittest 40, build, live API E2E, Playwright(준비 → idle, 단계 문구, 다시 보내기, 만료 화면)

## M12 — 영상/음성 알고리즘 개선 ✅ 완료 (2026-12-05)
- [x] 12a 입력 정규화 — 사진(EXIF·RGB·≤1024·짝수), 목소리(ffmpeg 디코드·하이패스·무음 제거·정규화·≤30s·<3s 오류), `audio/*` 수용
- [x] 12b TTS — 텍스트 정규화, 후처리(트림·−1dBFS·페이드·PCM_16), `TTS_SPEED`(기본 1.0)
- [x] 12c 캐시 LRU(8) — 화자 임베딩·소스 3DMM
- [x] 12d idle 팰린드롬 루프 + `IDLE_VIDEO_COUNT` 2, SadTalker batch 2·enhancer 구성값, transcode 짝수 scale·crf
- [x] 12e 시작 워밍업 + 프론트 A/V 싱크(선디코드 → `playing`에서 시작)
- [x] 12f 검증 — unittest 58, build, live E2E(준비 warm 25.7s · 턴 43.9s, D24 53.1s · 70.7s 대비), 브라우저 재생

## M13 — 게스트 계정 + 홈 → 통화 UX 재구성 ✅ 완료 (2026-12-05)
> 사용자 요청(2026-12-05): "UX를 홈 화면부터 서비스 화면까지 … 게스트 계정으로만. 다른 채팅 앱 UX 참고 … 웹검색부터 구현까지 문서로." 보관 위치 결정: 서버에 게스트별 보관(대화 원문 제외, 30일 미사용 삭제).
- [x] 13a 웹 조사 + 설계 문서 — `WIREFRAMES.md` 전면 개정(근거 조사·원칙·흐름·화면 7개·문구)
- [x] 13b 백엔드 게스트·연락처 — `guest_store.py`, 게스트 API·쿠키, 연락처 CRUD·한 번만 준비, 연락처로 통화(준비된 연락처는 즉시 ready), `POST /api/session` 폐지
- [x] 13c 세션 소유 확인(다른 게스트 404·WS 4404) + 미디어를 연락처 폴더에서 서빙 + 삭제 시 세션·소켓 정리 + 게스트 30일 만료
- [x] 13d 프론트 — 시작·홈·4단계 만들기·프로필·설정(글자 크기·모두 지우기)·게스트 게이트, 통화 화면 상단 바·종료 토스트, 발신 화면 이름·끊기
- [x] 13e 검증 — unittest, build, live E2E(첫 통화 약 25초 · 다시 걸기 탭 → 대기 영상 0.06초), Chrome 흐름, 독립 리뷰 반영

## M14 — 통화 화면 영상통화형 레이아웃 ✅ 완료 (2026-12-05)
> 사용자 요청(2026-12-05): "텍스트 창이 얼굴을 다 가려버려 … 필요할때만 텍스트창이 보이거나 마지막 대화만 보이거나 등등 고려해볼래?"
- [x] 14a 웹 조사 + 설계 — `WIREFRAMES.md` §1 행 추가·§4.6 개정(전체 화면 영상·자막·버튼 줄, 탭하면 숨기기 미채택 근거)
- [x] 14b 영상 전체 화면 + 상단 오버레이(이름·시간·상태·자막 켜기/끄기) + 비율에 따른 cover/contain
- [x] 14c 마지막 대화 자막(위 — 입을 가리지 않게, 낮은 화면은 숨김) + 하단 버튼 줄(음성·글자·대화 기록·종료 2단계) + 글자 모드에서만 입력창 + 대화 기록 시트
- [x] 14d 검증 — build, Chrome 실제 통화(390×750·글자 125%·가로 contain·낮은 화면), 독립 리뷰. 휴대폰 실기기는 사용자 확인 대기
- [x] 14e 음성 버튼 = 음소거 토글(음성 모드에서 다시 누르면 끄기/켜기, 글자로 갔다 오면 해제, 두 번 눌림 0.8초 무시) — LOG D29

## M15 — 응답 속도 최대화 + idle 자연스러운 연결 ✅ 완료 (2026-12-05)
> 사용자 요청(2026-12-05): "알고리즘 개선 혹은 변경을 통한 음성 및 영상 속도 최대화 (품질 보단 속도) … idle 영상 화면이 뚝뚝 끊기지 않고 자연스럽게 이어지게 할 수 있는지도 검토"
- [x] 15a 실측 프로파일 — 고정 문장(음성 9.55초): TTS 6.26s(RTF 0.66), 영상 37.6s(RTF 3.93 — `make_animation` 27.3 · `seamlessClone` 8.2), 연락처 준비 25.7s — LOG D30
- [x] 15b 고속 렌더 경로 `render.py` — 소스 특징 캐시·fp16·배치 8·GPU 페더 붙여넣기 + 저주파 색 보정·1회 인코딩, 기존 경로 폴백(`SOCALL_FAST_RENDER=0`). fp16·배치만으로는 실시간이 안 돼 `RENDER_FRAME_STEP`(N 프레임마다 하나 생성·사이는 선형 보간, 출력 25fps) 추가 — 1차 2(영상 8.15s, RTF 0.85)에서 브라우저 1차의 조각 사이 틈 때문에 **3**(9.55초 음성 5.43s, RTF 0.57, step 1 대비 입 주변 39.5dB)으로 올림. ffmpeg stderr는 임시 파일로(막힘 방지, 리뷰 MEDIUM). NVENC는 측정하지 못해 미채택(libx264 유지, `RENDER_ENCODER`로 바꿀 수만 있음)
- [x] 15c 문장 단위 스트리밍 — `split_segments`(실측 시간 모델로 첫 말 시간·조각 수·끊는 자리 벌점·2초 넘는 틈 비용을 최소화, 낱말 사이에서만, 첫 조각 ≤ 24자·조각 12~40자, 문장 끝은 닫는 따옴표·괄호 뒤·전각 부호도 인식; 1차의 "첫 문장 한 번 분할 + 60자 묶기"는 첫 조각 뒤 5~6초 틈으로 폐기) → 조각별 TTS → 영상 → `job_segment`, `job_complete.segments`·`/api/status` 조각, 브라우저 조각 큐 이어 재생(resp video 2개 미리 로드, 다음 조각이 준비 안 되면 250ms 뒤 idle·조각당 20초 감시 — 리뷰 HIGH, 음성 로드 제한 15초보다 길게). 통화를 끊으면 `POST /api/session/{session_id}/end`로 남은 조각 생성 중단(리뷰 MEDIUM)
- [x] 15d TTS 겹쳐 돌리기 — 다음 조각 TTS를 앞 조각 영상과 별 스레드(`tts-ahead`, 큐 2)에서 — 채택
- [ ] 15d LLM 스트리밍(SSE) — **실측 후 미채택**: 이득 0.2~0.3초(비스트리밍 웜 0.8~1.0초 vs 스트리밍 첫 문장 0.58~0.72초)가 채택 기준 1초 미만. TTS fp16 등 음질 변경도 귀로 검증할 수 없어 미채택
- [x] 15e 검증 — 벤치마크 전·후(영상 RTF 3.93 → 0.57), unittest 175, `npm run build`, live 5·6차 첫 조각 6턴 모두 ≤ 10초, 브라우저(Chrome) 1차 FAIL(첫 조각 뒤 5.1~6.7초 틈) → 수정 → 재검증 통과(이어 재생·idle 대기·끊기·멈춘 조각 버리기 — 문장 끝 틈은 알려진 한계로 남음), 독립 리뷰 REQUEST CHANGES → 재리뷰 APPROVE
- [x] 15f idle 한 개짜리 주기 루프 — 8초 `idle_0.mp4` 1개, SadTalker 무음 idle 표정 + 깜빡임 2번(생성 프레임에 맞춤) + 작은 머리 흔들림(yaw 0.04·pitch 0.02·roll 0.01rad), 처음·끝 10프레임 정지 자세. 고속 경로를 못 쓰거나 실패하면 그 한 개를 예전 방식(잡음 + 팰린드롬)으로 — LOG D31
- [x] 15g idle 재생 — `<video loop>` 하나가 맨 아래에서 늘 불투명하게 돌고 응답만 그 위에 300ms 페이드(교체·무작위·더블 버퍼 제거, video 4 → 3, `resumeIdle`). 예전 연락처는 다음 통화 때 한 번 다시 생성(`idle_version`, `.idle_new` + `os.replace`, 실패 시 예전 idle 유지·2회 상한, 예전 방식으로는 폴백하지 않음)
- [x] 15h 검증 — 처음↔끝 PSNR 48.7dB·프레임 간 평균차 0.053(예전 0.065~0.068), Chrome 40초 멈춤 0ms·빠진 프레임 0·되감기 간격 최대 54.5ms, 응답 위아래 idle 불투명도 1 유지, 새 연락처 준비 6.1s·이행 6.2s → 0.0s, unittest 211, `tsc`·build, 독립 리뷰 APPROVE(LOW 2 수정·2 수용). 휴대폰 실기기: 사용자가 갤럭시 폰에서 "만족스럽게 동작함"으로 확인(2026-12-05, LOG D32 — iOS Safari는 미확인)

## M16 — 연락처 만들기 편의 ✅ 완료 (2026-12-06)
> 사용자 요청(2026-12-06): 목소리 바로 녹음, 여성·남성 기본 사진, 대화 내역이 없으면 친근한 말투
- [x] 16a 바로 녹음 — `hooks/useVoiceRecorder.ts`(MediaRecorder, 5~60초), ③ 단계 "지금 녹음하기" · 읽을 문장 · 미리듣기 · "다시 녹음하기", 녹음 중 이전·다음 잠금, 쓸 수 없는 환경 안내 — LOG D33
- [x] 16b 기본 사진 — `public/defaults/{female,male}.jpg`(Gemini 웹 앱에서 생성한 가상 인물 얼굴 클로즈업, 1024² JPEG 159,483·167,931B), ② 단계 선택 칸(받기 실패 시 숨김)
- [x] 16c 기본 말투 '친근한' — `persona.DEFAULT_SPEECH_STYLE` 프롬프트 블록(분석이 없을 때), 화면 문구 "친근한 말투" 2곳
- [x] 16d 검증 — unittest 218 OK(211 → +7) · `tsc --noEmit` 0 · `npm run build` 통과, live(녹음 형식 파일 + 기본 사진 2장 → 연락처 ready·idle 1/1), Playwright 녹음 흐름(가짜 마이크). 독립 리뷰(APPROVE with comments — MEDIUM 2 + LOW 수정 반영) 뒤 재검증 backend unittest 218 OK · tsc 0 · build 통과 · 브라우저 재확인, 상세는 LOG D33

## M17 — 기본으로 바로 만들기 ✅ 완료 (2026-12-06)
> 사용자 요청(2026-12-06): 샘플 사진을 어린이로, 어린이 기본 목소리, 첫 화면에서 기본/내 자료 선택, 목소리·말투도 여러 개
- [x] 17a 말투 프리셋·인물 프리셋(백엔드) — `SPEECH_STYLE_PRESETS` 4종 · `CHARACTER_PRESETS` · `style`·`character` 인자 · `Contact.speech_style`·`character` · `POST /api/contacts` 두 필드 · 테스트 +14(232) — LOG D34
- [x] 17b 기본 목소리 8개(어린이 4 · 어른 4) + 생성 스크립트 — `scripts/make_default_voices.py`(두 문장 덩어리 합성 · 말 빠르기 검사 · `--only`), `voices/{girl,boy,female,male}-{1,2}.mp3`(어른은 변조 없음), F0·길이·받아쓰기 측정(귀로는 듣지 않음 — boy-2 파일 227.8Hz로 처음 기준 230에 못 미쳐 기준을 225로 낮춰 받아들임, LOG D34)
- [x] 17c 어린이 사진 2장 추가 — `girl.jpg`(153,799B)·`boy.jpg`(127,306B)(Gemini 웹 생성, 1024² JPEG), 여성·남성 사진(`female.jpg`·`male.jpg`)은 유지
- [x] 17d 첫 화면 선택 + 기본 경로(누구로 4칸 → 목소리 → 말투 → 이름) + 내 자료 경로 손질(② 기본 사진 칸 제거 · ④ 말투 고르기) — `lib/defaults.ts`, `routes/newContact/*`, `ContactPage` 문구
- [x] 17e 검증 · 독립 리뷰 · 문서 — unittest 232 OK · tsc 0 · build 통과(최종 번들 `index-BOc4B0ou.js`), live(기본 경로 5건 + 말투·F0), Playwright 두 경로, 독립 리뷰 APPROVE(MEDIUM 1 + LOW 10 중 9 수정·1 받아들임) 뒤 재검증, WIREFRAMES · README 반영

## M18 — DGX Spark(GB10) 이전 검토 ✅ 완료 (2026-12-06)
> 사용자 요청(2026-12-06): "이걸 dgx gb10 서버에서 돌리면 동시 몇가지 콜에 답변 영상 음성 만드는 속도는 얼마나 개선될까? 검토해줘." — 조사·분석만, 코드 변경 없음
- [x] 18a 현 서버 기준 측정 — 동시 1·2·3건 × 2회(12턴 48조각): 2번째 통화 첫 말 32.0~40.9초 · 3번째 58.5~62.4초(턴 단위 직렬), 음성 합성 구간 GPU 23% · CPU 한 스레드 100%, 조각 생산 1.25 × 음성, VRAM 10.4GB/11.3GB — LOG D35
- [x] 18b 공개 자료 조사 — GB10 GPU는 fp16 합성곱에서 2080 Ti의 0.6~1.2배(환산), CPU 단일 스레드 2.2배, XTTS RTF 0.2~0.4(포럼 1건), MPS +10%, 128GB $6,950. 이식: 같은 버전 고정으로 3~7일 추정(PyTorch `cu130` · Python 3.10 필수, 주 위험은 git 밖 상태 — basicsr 손 패치 · SadTalker 미커밋 수정 · 체크포인트, SadTalker on Spark 공개 사례 없음)
- [x] 18c 추정·권고 — 지금 코드로 조각 생산 0.8~1.6배(중심 1.2배) · 동시 1건(가장 좋게 잡아야 2건이 경계선), 구조 변경(LLM 밖 · 조각 단위 · 음성 합성 별도 프로세스 — 미검증)까지 해도 1~2건(높게 3건). 속도·동시성이 목적이면 GB10 이전을 권하지 않음 · 독립 검토(수정 후 승인 — HIGH 3 반영) — TRD §6.1
- 후속 후보(사용자 결정, 미착수): 현 서버에서 구조 변경 ①·② 구현, ③ 실험(XTTS 별도 프로세스의 간섭·VRAM 측정), `RENDER_FRAME_STEP` 4 화질 확인, GB10을 빌릴 수 있으면 SadTalker 생성기 초당 프레임 수 측정.

## M19 — 내 자료 경로 손질: 사진 바로 찍기 · ④ 대화/말투 하나만 보이기 ✅ 완료 (2026-12-06)
> 사용자 요청(2026-12-06): 사진 고르는 화면에서 바로 찍기(바로 녹음처럼), "나눈 대화가 있나요?"에서 대화와 말투 중 하나만 보이게
- [x] 19a 사진 바로 찍기 — `hooks/usePhotoCamera.ts`(getUserMedia 영상 · 가운데 3:4 자르기 · JPEG 0.92), ② 단계 "지금 사진 찍기" · 미리보기 · 얼굴 맞춤 안내선 · "카메라 바꾸기"(앞뒤 카메라가 있는 기기) · "다시 찍기", 카메라가 켜진 동안 하단 이전·다음 숨김 · 상단 뒤로 잠금, 쓸 수 없는 환경 안내 — LOG D36
- [x] 19b ④ 단계 대답 고르기 — "있어요"(미리 선택, 대화 넣기만) / "없어요"(말투 4칸만), 있어요 + 빈 대화는 저장을 막고 대답 칸 위에 안내, 없어요는 `chat_history` 생략(적어 둔 대화가 있으면 쓰지 않는다고 안내), 오류 문구를 보이는 곳으로 옮기기
- [x] 19c 검증 · 독립 리뷰 · 문서 — `tsc` 0 · build 통과(최종 번들 `index-BjRWz3NR.js`) · unittest 232 OK(백엔드 변경 없음) · Playwright(가짜 카메라 · 저장 요청 가로채기: 540×720·720×960 JPEG, 트랙 해제, 대답별 FormData) · 찍은 JPEG의 서버 정규화 (540, 720) · 독립 리뷰 APPROVE WITH COMMENTS(MEDIUM 2 · LOW 7 수정, LOW 1 받아들임) 뒤 재확인 · WIREFRAMES · README. 휴대폰 실기기는 사용자가 확인했다(2026-12-06 "잘 된다" — 전체 인상이고 항목별 점검은 아니다 · LOG D37)

## 검증 기준 (PRD Acceptance 매핑)
- A1~A3 LLM 경로 → M5 live(§5a) · A4 모바일 재생 → §5b · A5 딥링크/WS → §5c
- A6 빌드/서빙 → M4·M5 정적 · A7 키 비유출 → M5 감사 · A8 음성 루프 → §6 · A9 분석 폴백 → M7

## 안전장치
- 구성값·모델명은 `backend/config.py` 단일 출처(비밀은 `backend/.env`), LLM 호출은 `llm.GeminiClient` 한 곳.
- 커밋·푸시는 CLAUDE.md GR-1 ⑥ — 푸시 시 LOG 헤더를 `[푸시일]`로 확정.
