# SoCall — 모바일 React UI/UX 와이어프레임

> 작성일: 2026-06-08 · 목적: persora의 React/Tailwind 모바일 셸을 기준으로 SoCall의 2개 화면(설정 → 통화)을 재구성한다. 기준: PRD 1.0 / TRD 1.0.

## 1. 공통 셸

동일하게 맞출 것 (persora 차용):
- `bg-slate-50` 베이스, 흰색/반투명 sticky 헤더, 인디고 액센트.
- 중앙 정렬 max-w 컨테이너(모바일 우선, `max-w-lg`/`max-w-2xl`).
- rounded-2xl 카드, soft shadow, fade/slide 애니메이션 톤.
- Toast(우하단/상단 알림), 3-dot 로딩 인디케이터.
- 모바일 viewport + web-app meta(`viewport-fit=cover`, `apple-mobile-web-app-capable`, `theme-color`).

다르게 유지할 것:
- 앱 제목: `SoCall` / 부제 "AI 말벗 도우미".
- **하단 4탭 네비 미채택** — 설정 → 통화의 2화면 선형 플로우이므로 단순 라우팅(`/`, `/call/:id`).
- API 키는 **게이트가 아닌 선택 입력** — 키 없이도 Ollama 폴백으로 동작.

```
┌──────────────────────────────────────────────┐
│  [logo] SoCall            ● Gemini / 로컬모드 │  ← sticky 헤더 + LLM 상태
├──────────────────────────────────────────────┤
│                                              │
│            active route content              │
│         mobile-first, 중앙 max-w             │
│                                              │
└──────────────────────────────────────────────┘
        (하단 탭바 없음 — 선형 플로우)
```

## 2. 라우트 1 — 설정 / 업로드 (`/`, SetupPage)

`upload.html`의 multipart 폼을 persora 카드/드롭존 스타일로 이식. 사진 미리보기·로딩 버튼 상태 유지. **Gemini 키 입력 필드 신규 추가**.

```
┌──────────────────────────────────────────────┐
│  [logo] SoCall                               │
│  AI 말벗 도우미 서비스                        │
│                                              │
│  ┌─ 인물 사진 ────────────────────────────┐  │
│  │   [ 사진 선택 / 드래그 ]   [미리보기]   │  │  ← 파일 드롭존(persora AnalyzePage 패턴)
│  └────────────────────────────────────────┘  │
│  ┌─ 목소리 샘플 (wav/mp3) ─────────────────┐  │
│  │   [ 오디오 파일 선택 ]                   │  │
│  └────────────────────────────────────────┘  │
│  ┌─ 대화 내역 ────────────────────────────┐  │
│  │  [ 카카오톡 대화 내보내기 등...      ]   │  │  ← textarea
│  │  [                                  ]   │  │
│  └────────────────────────────────────────┘  │
│                                              │
│  ┌─ Gemini API 키 (선택) ──────────────────┐  │  ← 신규
│  │  [ AIza...                     (비밀) ]  │  │  type=password, 재방문 시 localStorage prefill
│  │  ⓘ 미입력 시 로컬 모델(Ollama)로 동작   │  │
│  │  [AI Studio에서 키 발급 →]              │  │  GEMINI_API_KEY_HELP_URL
│  │  ⚠ 입력 시 대화 내역이 Google로 전송됨  │  │  DR-1 고지
│  │  (gemini-3.1-flash-lite 사용)           │  │
│  └────────────────────────────────────────┘  │
│                                              │
│            [    통화 시작    ]               │  ← 로딩 시 "준비 중...(idle 영상 생성)"
│                                              │
│  [error-msg: 실패 시 표시]                    │
└──────────────────────────────────────────────┘
```

상호작용:
- 키 입력은 마운트 시 `keyStore.getApiKey()`로 prefill(재방문 재사용), 변경 시 localStorage 저장.
- 사진 선택 → FileReader 미리보기(upload.html:54-63 이식).
- 제출 → 버튼 로딩 상태, `FormData`(photo/audio/chat_history/api_key) → `POST /api/session`(Content-Type 수동 금지).
- 성공 → `navigate('/call/' + session_id)`.
- HTTPS 미구성 환경: 키 입력 비활성화 + 경고(NFR-5).

## 3. 라우트 2 — 통화 (`/call/:sessionId`, CallPage)

`call.html` + `call.js` 상태머신을 React로 이식. 영상 영역 전면 + 하단 입력 + 상태/대화.

```
┌──────────────────────────────────────────────┐
│ ┌──────────────────────────────────────────┐ │
│ │                                          │ │
│ │         [ 토킹헤드 영상 영역 ]           │ │  ← idle-a/idle-b/response (useRef)
│ │     idle 순환 ⇄ 응답 재생 ⇄ idle         │ │     항상 muted+playsinline 자동재생
│ │                                          │ │
│ │         (로딩 시 3-dot 오버레이)         │ │  ← loading-overlay
│ └──────────────────────────────────────────┘ │
│  ● 연결됨 / 응답을 준비하고 있어요... / 말하는 중 │  ← status-bar + LLM 모드
│                                              │
│  ┌─ 대화 기록 ────────────────────────────┐  │
│  │  (나) 안녕하세요                         │  │  chat-user
│  │  (상대) 그래, 오랜만이구나               │  │  chat-assistant
│  └────────────────────────────────────────┘  │
│                                              │
│  [ 말씀을 입력하세요...        ]  [ ▶ 전송 ] │  ← 입력 영역(Enter 전송)
│                                              │
│             [   통화 종료   ]                │  ← navigate('/') + cleanup
└──────────────────────────────────────────────┘
```

상태머신 (call.js 보존):
```
LOADING → IDLE ⇄ WAITING → PLAYING → IDLE
- LOADING: /api/idle 로 idle mp4 fetch → blob URL 생성, WS 연결, history 로드
- IDLE: 더블 버퍼 idle 영상 순환(ended 이벤트로 swap)
- WAITING: 전송 → AudioContext unlock(제스처) → POST /api/message → 로딩 오버레이
- PLAYING: WS job_complete(또는 폴링) → 응답 영상 muted 재생 + Web Audio 음성 동기 재생
- 응답 ended → IDLE 복귀, 전송 버튼 재활성화
```

상호작용 주의(React 이식):
- AudioContext는 전송 onClick 핸들러 안에서 동기 unlock(useEffect 금지).
- 비디오/blob/WS/interval은 useRef + 단일 useEffect cleanup으로 관리.
- WS 미연결 시 1.5s 폴링 폴백.
- LLM 폴백 발생 시 status에 "로컬 모드로 응답 중" 표시(FR-22).

## 3b. 라우트 2 (확장) — 음성 대화 모드 (Phase 6 · future)

> 텍스트 입력 대신 말로 대화하는 핸즈프리 모드. 통화 화면에 음성/텍스트 토글을 두고, 음성 모드에서는 입력창 대신 마이크 상태를 표시한다. **향후 단계 — 와이어프레임 스케치만.**

```
┌──────────────────────────────────────────────┐
│ ┌──────────────────────────────────────────┐ │
│ │         [ 토킹헤드 영상 영역 ]           │ │
│ │     듣기 ⇄ 응답 ⇄ 듣기 (연속 통화)        │ │
│ └──────────────────────────────────────────┘ │
│  ● 듣고 있어요… / 인식 중 / 말하는 중         │  ← 상태(마이크/응답)
│                                              │
│  ┌─ (선택) 라이브 자막 ───────────────────┐  │
│  │ "오늘 날씨가 참 좋네…"                   │  │  ← STT 중간 결과
│  └────────────────────────────────────────┘  │
│                                              │
│   (∿∿∿ 음성 파형 / 마이크 펄스 애니메이션 ∿∿∿)  │  ← LISTENING 시각화
│                                              │
│  [ 🎤 음성 ] [ ⌨ 텍스트 ]      [ 통화 종료 ] │  ← 모드 토글
└──────────────────────────────────────────────┘
```

상태머신 확장(11.3): `IDLE → LISTENING(마이크) → (VAD 발화종료) → WAITING → PLAYING → LISTENING`(자동 복귀).
- 마이크 권한 요청·안내(고령 사용자 친화 문구).
- 응답 재생 중에는 청취 중단(half-duplex, 에코 방지) — barge-in 정책 FR-28.
- 음성/텍스트 모드는 언제든 토글 가능(텍스트 모드는 기존 3절 통화 화면).

## 4. 상태/에러 표시 패턴
- 헤더 우측: 세션의 LLM 모드 인디케이터 — `● Gemini` (키 사용) / `● 로컬` (Ollama).
- 통화 중 오류(잘못된 키·폴백 불가): status-bar에 친절 메시지 + Toast. 스택트레이스 노출 금지(A3).
- 설정 화면 키 발급 링크: persora의 외부 링크 버튼 패턴(아이콘 + "AI Studio에서 키 발급").

## 5. 구현 메모
- `src/App.tsx`는 헤더 + `<Routes>`(SetupPage, CallPage)만. persora의 4탭 nav·OnboardingModal 게이트는 제외.
- `components/Toast.tsx`, `components/KeyInput.tsx`는 persora 컴포넌트 구조 참조.
- Tailwind 토큰(인디고/슬레이트, rounded-2xl, soft shadow)은 persora `index.css`/`tailwind.config.js`에서 차용.
- 기존 `static/style.css`의 통화 화면 레이아웃(전면 영상 + 하단 입력)은 Tailwind로 재구성하되 동작은 동일하게 유지.
