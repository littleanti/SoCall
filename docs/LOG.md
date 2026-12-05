# LOG — SoCall 변경 이력 (Changelog)

> 작성 규칙은 루트 [`CLAUDE.md`](../CLAUDE.md) GR-1을 따른다. 최신 항목이 맨 위, `Dn`은 이 파일 안에서만 통용되는 일련번호다.
> 헤더: 미푸시 `## [Unreleased] — <작업일> · Dn. 제목` → 푸시 `## [<푸시일>] — Dn. 제목` (작업일이 푸시일과 다르면 `— <작업일> ·`를 남긴다).

## [Unreleased] — 2026-12-05 · D21. 문서 체계 재구성 — CLAUDE.md GR 도입, LOG 신설·소급, PRD/TRD/PLAN 현재 상태화 [docs]
- 상태: 완료
- 배경: 사용자 요청(2026-12-05) — "현재 폴더의 CLAUDE.md 보고 기존 커밋들 기준으로 docs 부터 재구성". `docs/`의 PRD/TRD/PLAN은 2026-06-08 "리팩토링 착수 전 계획서" 형식이라 `[x]`/`[ ]` 표기와 "이번 리팩토링에서" 서술이 현재 코드와 섞여 있고, CLAUDE.md가 요구하는 `LOG.md`가 없다.
- 범위: (1) `LOG.md` 신설 + git 이력 19커밋과 미커밋 1건(→ `6b8dc6d`)을 D1~D20으로 소급 기록, (2) PRD/TRD를 현재 상태 문서로 정정(계획 시점 서술 정리, 코드와 어긋난 서술 정정), (3) PLAN을 마일스톤(`M*`) 체계로 재편, (4) 보조 문서(WIREFRAMES/RUNBOOK/PERSONA/VOICE_TROUBLESHOOTING)는 유지하고 PRD/TRD에서 인덱스로 참조.
- 비범위: 코드 변경 없음. LLM 교체·리팩토링·UX·영상/음성 개선은 후속 항목(D22~)에서 각자 문서를 갱신한다.
- 문서 검토(4종):
  - PRD — 변경 예정: 현재 상태 문서로 재편(요구사항 의미 불변).
  - TRD — 변경 예정: 현재 구현 기준 설계·계약으로 정정.
  - PLAN — 변경 예정: 완료 마일스톤(M00~M7) + M8(본 항목) 추가.
  - LOG — 변경 예정: 신설.
- 변경 파일(예정): `docs/LOG.md`(신규), `docs/PRD.md`, `docs/TRD.md`, `docs/PLAN.md`, `CLAUDE.md`(신규 추적), `AGENTS.md`(문서 인덱스)
- 변경 파일(실제): `docs/LOG.md`(신규 — D1~D21), `docs/PRD.md`(재작성: 문서 인덱스 §0, FR별 구현 위치, G8·A8·A9 추가, 리스크 현재 상태, 결정 표), `docs/TRD.md`(재작성: §3.1 구성값 표를 config.py 실제 값으로, §3.4 HTTP/WS 계약 표, §4·§9에 알려진 한계 명시), `docs/PLAN.md`(마일스톤 표 M00~M12, 구 Phase N = MN), `AGENTS.md`(작업 규칙·문서 인덱스 1줄), `CLAUDE.md`(신규 추적).
- 결론: 코드와 어긋났던 서술을 정정했다 — 폴백 모델 qwen3:4b→gemma4(D14 반영 누락), Jinja·templates 서술 제거(D11), `TEMPLATES_DIR` 등 사라진 구성값 제거. 정리 중 드러난 결함은 TRD §4·§9 "알려진 한계"로 기록하고 D23에서 고친다: history의 `{}` 템플릿 오해석, 현재 사용자 메시지의 프롬프트 중복, `/api/session`의 이벤트 루프 블로킹, `/media` 경로 미검증, 업로드 크기 무제한.
- 검증: 검증 비대상(문서). PRD FR 37개 구현 위치와 TRD §3.1 구성값을 코드와 대조했다.
- 검증: 문서 변경 — 검증 비대상(GR-1 검증 정책). 서술↔코드 대조로 정합성만 확인한다.
- ② 재검토 정정: (a) 코드 주석·보조 문서가 `TRD §11/§12/§5.x`, `FR-22/FR-35`, `DR-3/DR-6`, `NFR-5` 등을 참조하므로 **PRD의 FR/DR/NFR ID와 TRD 절 번호(§1~§12)는 보존**한다는 방침을 추가. (b) 완료 기준을 구체화 — PRD의 각 FR에 구현 위치(파일·심볼)를 달고, TRD의 구성값 표는 `backend/config.py` 실제 값과 일치해야 한다. (c) 소급 항목의 릴리스 날짜는 커밋 일자(push 시각은 git에 남지 않음)로 한다는 원칙을 LOG 머리말에 명시한다.

---

> 아래 D1~D20은 D21(2026-12-05)에서 git 이력으로 **소급 작성**했다. 릴리스 날짜는 커밋 일자(author date)다 — push 시각은 git에 남지 않으므로 커밋 일자를 릴리스 기점으로 간주한다. D20만 작업일(2026-06-12)과 커밋일이 다르다.

## [2026-12-05] — 2026-06-12 · D20. 음성 인식 미작동 강건화 — VOICE_TROUBLESHOOTING P0~P2 (M6g) [fix]
- 상태: 완료(live 미검증) · 커밋 `6b8dc6d`
- 배경: live 테스트에서 "말해도 텍스트가 나오지 않음" 보고(2026-06-12). 원인 분석 결과 비보안 컨텍스트(`http://<LAN IP>`)·Google 음성 서버 미도달·OS 마이크 무음 등 환경 원인과, 그것을 가리던 코드 결함(B1~B5)이 겹쳐 있었다 → `docs/VOICE_TROUBLESHOOTING.md`.
- 변경: `speech.ts` — `getSpeechSupport()`(`'ok'|'insecure-context'|'no-api'`, B3), listening을 onstart로만 true(낙관적 마킹 제거, B1), `onStart`/`onNoMatch` 콜백, 오류 코드 트리아지 로그. `CallPage.tsx` — onstart 워치독(1s·3회 상한), `FATAL_SPEECH_ERRORS` 즉시 중단 + 원인별 안내(B2), 무음 3사이클 점검 힌트(B4), nomatch 재발화 안내(B5), `fallbackToText` 공통 경로. 문서 — VOICE_TROUBLESHOOTING 신규, RUNBOOK §6g, TRD §11.4, PLAN 6g.
- 검증: `npm run build`(tsc 0 에러 + vite) 통과(2026-12-05). live 재검증(RUNBOOK §6g)은 미실행.
- 잔여: getUserMedia 프리플라이트(B4-ⓑ), 오프라인 STT(P3).

## [2026-06-12] — D19. 음성 대화 모드 문서 동기화 — future 표기 제거 [docs]
- 상태: 완료 · 커밋 `4ae7aa7`
- 배경: D16(`28c4b91`)에서 누락된 문서 갱신 후속. 코드 무변경.
- 변경: PRD G7·FR-24~28 완료 표기와 구현 위치, R10을 "결정 A 확정 후 잔여 리스크"로 재작성 · TRD §11을 구현 완료 계약(speech.ts 인터페이스, half-duplex, `RELISTEN_MS=400`, `MAX_SILENT_CYCLES=8`)으로 교체 · WIREFRAMES §3b 실제 UI · README/AGENTS 구조·STT 행.

## [2026-06-11] — D18. SetupPage 파일 선택 피드백 — 오디오 미리듣기 + 파일명 표시 [feat]
- 상태: 완료 · 커밋 `567c68f`
- 변경: 목소리 샘플 objectURL `<audio controls>` 미리듣기 + 📎 파일명, 사진 파일명 표시 통일. objectURL은 교체·언마운트 시 revoke(ref 미러로 stale closure·StrictMode 이중 호출 누수 방지). WIREFRAMES §2 반영.
- 검증: tsc + vite build 통과, 적대적 리뷰 후속 반영.

## [2026-06-10] — D17. 투명 배경 SVG 로고·파비콘 [feat]
- 상태: 완료 · 커밋 `23e2e17`
- 변경: `frontend/public/logo.svg`·`favicon.svg`(말풍선+하트, indigo 그라디언트), index.html favicon 링크, App 헤더 로고 교체.

## [2026-06-10] — D16. 음성 대화 모드 — 브라우저 Web Speech API (M6) [feat]
- 상태: 완료(live 미검증) · 커밋 `28c4b91`
- 배경: 타이핑이 어려운 고령 사용자를 위한 핸즈프리 통화(PRD §4.7). STT 방식은 결정 A(브라우저 `webkitSpeechRecognition`) — 핀 고정 스택·단일 GPU 보존, 백엔드 무변경.
- 변경: `lib/speech.ts`(ko-KR, interim, `continuous=false` 턴테이킹, idempotent start/stop/abort) · `types/speech.d.ts` · CallPage 음성/텍스트 토글, `IDLE→LISTENING→WAITING→PLAYING→LISTENING` 루프, half-duplex, 제스처 내 AudioContext unlock, 미지원·권한 거부 폴백, 무발화 상한 텍스트 전환 · PRD FR-24~28, RUNBOOK §6.
- 검증: 적대적 리뷰 approve-with-nits + nit 반영, `npm run build` 통과. live는 RUNBOOK §6.

## [2026-06-09] — D15. 대화 내역 기반 페르소나 분석 (M7) [feat]
- 상태: 완료 · 커밋 `d74ee1f`
- 배경: 아바타가 상대방의 실제 말투·말 길이로 응답하도록 대화 내역을 분석해 통화 시스템 프롬프트를 동적 구성(persora 탭 1 이식). best-effort — 실패 시 정적 `build_persona` 폴백(FR-35).
- 변경: pipeline(`analyze_persona`·`build_persona_analysis_prompt`·`build_call_persona_prompt`·`parse_kakao_chat_tail`·`extract_json`·`speech_summary`·`PersonaAnalysis`) · session_manager(분석 결과 in-memory 전용, DR-6/7/8) · server(`name`/`my_name` Form, 응답에 분석 메타만) · frontend(SetupPage 이름 입력·`.txt` 첨부, `lib/chatFile.ts`) · config(`PERSONA_ANALYSIS_MAX_CHARS=6000`) · docs(PERSONA.md 신규, PRD §4.8, TRD §12, WIREFRAMES §6) · `assets/sample_chat.txt` 테스트 데이터.
- 검증: py_compile + tsc + vite build, 폴백 4경로·DR no-leak 정적 감사.

## [2026-06-09] — D14. Ollama 접속 base_url 정규화 + 폴백 모델 gemma4 [fix]
- 상태: 완료 · 커밋 `8304c72`
- 배경: `OLLAMA_HOST=0.0.0.0`(리슨 주소) 환경에서 langchain_ollama가 이를 접속 대상으로 써 Windows `ConnectError [WinError 10049]` 발생.
- 변경: `config._resolve_ollama_base_url`(와일드카드 → 127.0.0.1, 스킴·포트 보충) → `OLLAMA_BASE_URL`. 폴백 모델 qwen3:4b → gemma4.
- 후속: D22에서 Ollama 경로 자체를 제거.

## [2026-06-09] — D13. SadTalker full 모드 전환 + 산출물 H.264 재인코딩 [fix]
- 상태: 완료 · 커밋 `9936179`
- 배경: crop 모드는 얼굴만 정사각으로 잘라 과도하게 확대돼 보였다. full(pasteback)로 바꾸자 산출물 코덱이 mp4v(OpenCV MP4V + `-vcodec copy`)가 되어 브라우저에서 검은 화면.
- 변경: `SADTALKER_PREPROCESS="full"`(config 단일 출처), `animate_avatar` 최종 단계 `_transcode_to_h264`(libx264·yuv420p·+faststart, 실패 시 원본 이동 폴백).

## [2026-06-09] — D12. 정적 검증 게이트 + live 테스트 런북 (M5) [test]
- 상태: 완료(정적) · 커밋 `9c92570`
- 변경: 빌드 게이트(tsc 0 + vite, py_compile), 키 비유출 감사(no-leak), REST/WS 계약 통합 리뷰, ws.ts stale 주석 정정, `docs/RUNBOOK.md` 신규(live 5a/5b/5c 수동 절차).
- 결론: `ready-for-live-test`. live 항목은 GPU·Ollama·키·브라우저 필요로 RUNBOOK 위임.

## [2026-06-09] — D11. FastAPI에서 React SPA 서빙 + Jinja 은퇴 (M4) [feat]
- 상태: 완료 · 커밋 `a800860`
- 변경: `/assets` 마운트 + catch-all `spa_fallback`(딥링크 → index.html, 실제 파일 반환, dist 미빌드 시 503, `commonpath` 경로 탈출 가드)을 `/api`·`/media`·`/ws` 뒤에 등록 · Jinja 라우트·`/static`·`backend/templates`·`backend/static` 제거 · WS `job_complete`에 `llm_provider` 추가 · README/AGENTS 2-step 빌드.

## [2026-06-09] — D10. React 통화 화면 — call.js 상태머신 이식 (M3) [feat]
- 상태: 완료 · 커밋 `26667fd`
- 변경: `lib/ws.ts`(ws/wss, 30s keepalive, 자동 재연결, `isOpen()`, idempotent) · `CallPage.tsx`(비디오 3개 useRef, idle 더블 버퍼, blob URL 생성/회수, 전송 제스처 내 AudioContext unlock, muted 영상 + Web Audio, WS 우선·폴링 폴백, 단일 cleanup, history 로드, provider 뱃지).
- 검증: 리뷰가 폴링 폴백 회귀(핸들이 항상 truthy) 발견 → `isOpen()`으로 수정. build 통과.

## [2026-06-09] — D9. React 프론트 스캐폴드 + SetupPage (M2) [feat]
- 상태: 완료 · 커밋 `c2accd9`
- 변경: `frontend/`(React 18·TS·Vite 5·Tailwind 3, dev proxy `/api`·`/media`·`/ws`→:8000, `@`→src) · App 셸(sticky 헤더, 라우트 `/`·`/call/:sessionId`) · `lib/api.ts`·`keyStore.ts`·`config.ts`, `Toast`, `KeyInput` · SetupPage(upload.html 이식) · `.gitignore`(node_modules·dist, `frontend/src/lib/` 재포함).
- 검증: `npm install` + `npm run build` 통과.

## [2026-06-09] — D8. 서버사이드 하이브리드 LLM — Gemini 기본 + Ollama 폴백 (M1) [feat]
- 상태: 완료 · 커밋 `e147b7d`
- 배경: 사용자 소유 Gemini 키로 품질을 높이되 오프라인 가용성은 Ollama 폴백으로 보존.
- 변경: config(`GEMINI_MODEL=gemini-3.1-flash-lite`, thinking budget 0, `DIST_DIR`) · pipeline(전역 `_llm` 제거 → 키 교차유출 차단, `get_ollama_llm`/`build_gemini_llm`, `generate_response(...)->(text, provider)`, 오류 분류 후 Ollama 폴백) · session_manager(`Session.api_key` in-memory, `Job.llm_provider`) · server(`api_key` Form) · requirements(`langchain-google-genai==4.2.4`, `langchain-core==1.4.1`).
- 검증: py_compile + 적대적 리뷰. live 4경로 미실행(RUNBOOK §5a).
- 후속: D22에서 Gemini 단일 + 서버 키 풀로 대체.

## [2026-06-09] — D7. 리팩토링 계획 문서 PRD/TRD/WIREFRAMES/PLAN (M0 의존성 검증 포함) [docs]
- 상태: 완료 · 커밋 `c6c09e5`
- 변경: 하이브리드 LLM·persora풍 모바일 React·backend/ 재구성·미래 음성 모드(Phase 6) 계획. M0(의존성 dry-run: numpy·transformers 핀 유지, langchain-core 1.2.23→1.4.1 호환) 결과 포함.

## [2026-06-09] — D6. 백엔드 소스를 backend/ 로 재구성 (M0.5) [chore]
- 상태: 완료 · 커밋 `cd9c86f`
- 변경: config/pipeline/session_manager/server/requirements/templates/static을 `backend/`로 `git mv`(R100). `config.REPO_ROOT` 도입 — vendored·생성 자원(SadTalker/, output/)은 루트 유지. 실행 `python backend/server.py`.

## [2026-06-08] — D5. 계층형 AGENTS.md 문서 [docs]
- 상태: 완료 · 커밋 `3d16319`
- 변경: 루트 AGENTS.md + templates/·static/·assets/ 하위 가이드.

## [2026-06-08] — D4. Streamlit → FastAPI 서버 아키텍처 이전 [feat]
- 상태: 완료 · 커밋 `26a0559`
- 변경: 단일 파일 Streamlit 앱을 FastAPI로 교체 — `server.py`(페이지·REST·미디어·WS), `session_manager.py`(세션 수명·GPU 직렬화 작업), `config.py`, `pipeline.py`(UI 독립 LLM→TTS→SadTalker, 모델 싱글턴, PyTorch 2.11+ 호환 패치), templates/static(idle 상태머신, Web Audio, WS + 폴링). 토킹헤드 SadTalker 직접 호출, LLM qwen3:4b.

## [2026-03-29] — D3. README 작성 [docs]
- 상태: 완료 · 커밋 `8b11b1a`

## [2026-03-20] — D2. Streamlit 프로토타입 — "It works!!" [feat]
- 상태: 완료 · 커밋 `b48bc57`
- 변경: `app.py`(Streamlit) + `pipeline.py`(Ollama llama3.1 → XTTS v2 음성 클로닝 → SadTalker 서브프로세스) + `config.py`, `assets/` 샘플 사진·대화.

## [2025-12-28] — D1. 저장소 생성 [chore]
- 상태: 완료 · 커밋 `44dcbbb`
- 변경: `.gitignore`, `LICENSE`, `README.md`.
