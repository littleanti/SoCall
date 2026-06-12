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
│  │   [ 사진 선택 / 드래그 ]   [썸네일 미리보기]│  │  ← 파일 드롭존(persora AnalyzePage 패턴)
│  │                              📎 photo.jpg │  │  ← 선택 시 파일명 표시
│  └────────────────────────────────────────┘  │
│  ┌─ 목소리 샘플 (wav/mp3) ─────────────────┐  │
│  │   [ 오디오 파일 선택 ]        📎 voice.wav │  │  ← 선택 시 파일명 표시
│  │   ▶ ───────●────────  0:03                │  │  ← <audio controls> 재생 미리듣기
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
- 사진 선택 → `FileReader` dataURL 썸네일 미리보기 + 파일명 표시(upload.html:54-63 이식).
- 목소리 샘플 선택 → **파일명 표시 + `<audio controls>` 재생 미리듣기**. objectURL(`URL.createObjectURL`)로 재생하고 파일 변경·언마운트 시 `URL.revokeObjectURL`로 해제(누수 방지). 사진 미리보기와 동등한 "선택됨" 피드백을 양쪽 카드에 일관 제공.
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

## 3b. 라우트 2 (확장) — 음성 대화 모드 (Phase 6 · 구현 완료)

> 텍스트 입력 대신 말로 대화하는 핸즈프리 모드. 통화 화면에 음성/텍스트 토글을 두고, 음성 모드에서는 입력폼 대신 마이크 패널(펄스 + 라이브 자막)을 표시한다. **구현 완료 — 커밋 `28c4b91`, CallPage + lib/speech.ts.** 미지원 브라우저(`isSpeechSupported()=false`)에서는 토글 자체를 숨기고 기존 3절 텍스트 화면으로 고정한다.

```
┌──────────────────────────────────────────────┐
│ ┌──────────────────────────────────────────┐ │
│ │         [ 토킹헤드 영상 영역 ]           │ │
│ │     듣기 ⇄ 응답 ⇄ 듣기 (연속 통화)        │ │
│ └──────────────────────────────────────────┘ │
│  ● 듣고 있어요... / 응답을 준비하고 있어요... / │  ← status-bar + LLM 모드 뱃지(3절 공유)
│    말하는 중...                               │
│  ┌─ 대화 기록 ────────────────────────────┐  │
│  │  (나) 오늘 날씨가 참 좋네               │  │  ← 음성 인식 확정 텍스트도 채팅으로 표시
│  └────────────────────────────────────────┘  │
│                                              │
│        [ 🎤 음성 ]  [ ⌨️ 텍스트 ]            │  ← 모드 토글(aria-pressed, 미지원 시 숨김)
│                                              │
│              ( ((🎤)) )                       │  ← 마이크 펄스 — 청취 중 ping 애니메이션
│         "오늘 날씨가 참 좋네…"                 │  ← 라이브 자막(STT interim 결과)
│       말씀하시면 자동으로 전달돼요             │  ← 어르신 친화 안내 문구
│                                              │
│             [   통화 종료   ]                │
└──────────────────────────────────────────────┘
```

상태머신 확장(TRD §11.3): `IDLE → LISTENING(마이크) → (continuous=false 침묵 자동 종료) → WAITING → PLAYING → LISTENING`(응답 영상 ended 시 자동 재청취).
- 음성 모드 진입이 사용자 제스처 → 그 안에서 AudioContext 동기 unlock(텍스트 onSubmit 과 동일 패턴).
- 응답 재생·작업 진행 중에는 청취 중단(half-duplex, 에코 방지) — barge-in 정책 FR-28. 펄스도 비활성 표시.
- 음성/텍스트 모드는 언제든 토글 가능(텍스트 모드는 기존 3절 통화 화면).
- 마이크 권한 거부(`not-allowed`) → 토스트("마이크 사용이 허용되지 않았어요. 텍스트로 대화해요.") 후 텍스트 모드 전환.
- 연속 무발화 8회(MAX_SILENT_CYCLES) → 텍스트 모드 폴백 + 토스트("한동안 말씀이 없어 텍스트 모드로 바꿨어요…") — 마이크 무한 점유 방지.

## 4. 상태/에러 표시 패턴
- 헤더 우측: 세션의 LLM 모드 인디케이터 — `● Gemini` (키 사용) / `● 로컬` (Ollama).
- 통화 중 오류(잘못된 키·폴백 불가): status-bar에 친절 메시지 + Toast. 스택트레이스 노출 금지(A3).
- 설정 화면 키 발급 링크: persora의 외부 링크 버튼 패턴(아이콘 + "AI Studio에서 키 발급").

## 5. 구현 메모
- `src/App.tsx`는 헤더 + `<Routes>`(SetupPage, CallPage)만. persora의 4탭 nav·OnboardingModal 게이트는 제외.
- `components/Toast.tsx`, `components/KeyInput.tsx`는 persora 컴포넌트 구조 참조.
- Tailwind 토큰(인디고/슬레이트, rounded-2xl, soft shadow)은 persora `index.css`/`tailwind.config.js`에서 차용.
- 기존 `static/style.css`의 통화 화면 레이아웃(전면 영상 + 하단 입력)은 Tailwind로 재구성하되 동작은 동일하게 유지.

## 6. 라우트 1 — 설정 / 업로드 (`/`, SetupPage) — Phase 7 갱신

> §2 의 SetupPage 를 갱신한다. **이름 입력(상대방 필수 / 나 선택)·대화 내역 `.txt` 파일 첨부** 신규 추가. 사진/음성/Gemini 키 카드는 유지. 상세: PRD §4.8, PERSONA.md §9.

카드 배치 순서(모바일 우선 단일 컬럼): ① 인물 사진 → ② 목소리 샘플 → ③ **대화 상대(이름 2단)** → ④ **대화 내역(textarea + .txt 첨부)** → ⑤ Gemini 키 → ⑥ 통화 시작. 이름 카드를 대화 내역 바로 위에 두어 "누구의 대화인지" 선언 후 내용을 넣는 흐름.

```
┌──────────────────────────────────────────────┐
│  ┌─ 대화 상대 ────────────────────────────┐  │  ← 신규(이름 2단, grid-cols-2)
│  │  상대방 이름 *        나의 이름 (선택)   │  │
│  │  [ 예: 손주      ]   [ 예: 할머니    ]   │  │  name=other_persona(자식·손주·친구) / my_name=노인 사용자(화자·호칭)
│  │  ⓘ 상대방은 아바타가 흉내 낼 인물입니다. │  │  ← persora 라벨 반전 주의 안내
│  │     나의 이름을 넣으면 화자를 구분하고,   │  │
│  │     아바타가 당신을 그 이름으로 부릅니다. │  │
│  └────────────────────────────────────────┘  │
│  ┌─ 대화 내역 ──────────────────[ 📎.txt 첨부 ]┐│  ← 신규: 우상단 파일 첨부(accept=.txt)
│  │  [ 카카오톡 대화 .txt 첨부 또는 붙여넣기 ]  ││  ← textarea(붙여넣기·첨부 모두 chatHistory로 수렴)
│  │  [ 첨부 후에도 직접 수정 가능            ]  ││
│  │                              📎 chat.txt   ││  ← 파일명(좌) + 길이(우) 피드백
│  │                                   1,234자  ││
│  └────────────────────────────────────────┘  │
└──────────────────────────────────────────────┘
```

스타일 토큰(기존 일관 유지):
- 카드: `rounded-2xl bg-white border border-slate-200 p-4 shadow-soft-sm`
- 카드 제목 라벨: `text-xs font-semibold uppercase tracking-wide text-slate-400`
- 이름 input 라벨(persora 톤): `text-xs font-medium text-slate-500`, 필수 표식 `*` = `text-red-500`
- input: `bg-slate-50 border-[1.5px] border-slate-200 rounded-xl px-3 py-2.5 text-sm … focus:border-indigo-500 focus:bg-white`
- .txt 첨부 버튼: `inline-flex items-center gap-1.5 text-xs font-medium text-indigo-600 hover:text-indigo-500 cursor-pointer`(아이콘 + ".txt 첨부", `<input type="file" accept=".txt,text/plain" hidden>`)

상호작용:
- .txt 첨부 → `FileReader.readAsText(file,'utf-8')` → `parseKakaoChatTail(raw, MAX_CHAT_CHARS)` → textarea(`chatHistory`) 채움 + 파일명 표시. 채운 뒤 직접 편집 가능(state 단일 출처). 읽기 실패 → "대화 파일을 읽지 못했습니다. 다른 파일을 시도해 주세요."(CP949 깨짐 포함 동일 안내).
- 붙여넣기 → 원문 유지, **제출 시 1회** `parseKakaoChatTail` 일괄 정규화(편집 중 머리말 깜빡임/커서 점프 방지).
- 제출 검증 순서: photo → audio → **name(상대방, 필수, 클라이언트 검증)** → chatHistory(필수). `my_name` 빈값이면 FormData 미append(서버 단일 분석).
- 제출 → `FormData`(photo/audio/chat_history/name/[my_name]/[api_key]) → `POST /api/session` → 성공 시 `navigate('/call/'+session_id)`. (응답의 `persona_analyzed`/`persona_provider` 는 표시 안 함 — 통화 화면 LLM 뱃지로 충분.)
