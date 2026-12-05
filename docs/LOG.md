# LOG — SoCall 변경 이력 (Changelog)

> 작성 규칙은 루트 [`CLAUDE.md`](../CLAUDE.md) GR-1을 따른다. 최신 항목이 맨 위, `Dn`은 이 파일 안에서만 통용되는 일련번호다.
> 헤더: 미푸시 `## [Unreleased] — <작업일> · Dn. 제목` → 푸시 `## [<푸시일>] — Dn. 제목` (작업일이 푸시일과 다르면 `— <작업일> ·`를 남긴다).

## [2026-12-05] — D29. 음성 버튼 = 음소거 토글 — 음성 모드에서 다시 누르면 마이크 끄기/켜기 [feat]
- 상태: 완료(실기기 미검증)
- 배경: 사용자 요청(2026-12-05, D28 화면을 본 뒤) "음성 버튼 한번 더 누르면 음소거가 되는게 더 ux가 좋지 않아? 다른 버튼 눌렀다가 돌아가면 음소거를 풀지 그대로 음소거 이고 다시 눌러야 풀지는 너가 고민해서 구현해줘." 지금은 음성 모드에서 음성 버튼을 다시 눌러도 같은 모드로 재진입할 뿐이고, 마이크를 잠시 끄려면 "글자"로 바꿔야 한다. 영상통화 앱의 마이크 버튼은 음소거 토글이다.
- 결정(설계 판단):
  1. 음성 모드에서 음성 버튼 = 음소거 토글. 음소거 중엔 듣지 않고, 응답 영상이 끝나도 다시 듣지 않는다(상태 "마이크를 껐어요 — 음소거를 누르면 다시 들어요"). 듣던 말은 버린다(보내지 않음). 버튼은 빗금 마이크 + 라벨 "음소거".
  2. **글자로 갔다가 음성을 다시 누르면 음소거를 푼다** — 글자 모드에서 "음성"을 누르는 것 자체가 "말로 하겠다"는 뜻이다. 음소거가 남아 있으면 눌러도 아무 일도 없는 것처럼 보여 어르신이 헷갈린다(한 번 더 눌러야 하는 숨은 상태). 회복 불가 오류·무발화 상한으로 글자로 폴백할 때도 풀린다.
  3. "대화 기록"을 열고 닫는 것은 마이크와 무관 — 음소거를 유지한다.
  4. 두 번 눌림 방지 — 음성 모드에 들어간 뒤 0.8초 안의 두 번째 탭은 무시한다(어르신이 버튼을 두 번 누르는 습관으로 켜자마자 음소거되지 않게).
  5. 음소거 해제는 음성 모드 진입과 같은 사용자 제스처라 AudioContext unlock도 같이 한다.
- 문서 검토(4종): PRD — 변경 예정: §4.7 FR-24에 음소거 토글·해제 규칙. TRD — 변경 예정: §11.3 `VoiceInput`에 `muted`·`mute`·`unmute`, §5.4 버튼 동작. PLAN — 변경 예정: M14에 14e 추가. LOG — 본 항목. (보조: `WIREFRAMES.md` §4.6 버튼 줄 설명.)
- 변경 파일(예정): `frontend/src/hooks/useVoiceInput.ts`, `frontend/src/components/{CallControls,icons}.tsx`, `frontend/src/routes/CallPage.tsx`, `docs/{PRD,TRD,PLAN,LOG,WIREFRAMES}.md`.
- 검증(예정): `npm run build`, 훅 동작은 코드 리뷰(마이크 권한 팝업 때문에 Chrome 자동화로 음성 모드를 켜지 않는다), 독립 리뷰. 휴대폰 실기기는 사용자 확인.
- 재검토(②) 보강: (a) 지금은 음성 모드에서 음성을 다시 누르면 청취를 다시 시작해 "멈춘 듯할 때 다시 누르기" 복구 경로였다 → 음소거 → 해제가 `startListening`을 다시 부르므로 같은 복구가 된다(해제 시 무발화·재시도 카운터 리셋). (b) 음소거한 채 권한 팝업·워치독 대기 중이면 워치독이 재시도하지 않게 `stillWaiting`에 음소거 조건. (c) 리뷰 D28이 남긴 기존 결함 — 음성 → 글자 전환 때 응답 대기 문구를 "연결됨"으로 덮음 — 을 같은 파일이라 함께 고친다(`enableText`는 작업 중이 아니면만 "연결됨"). (d) 마이크 버튼은 상태마다 행동 이름(aria-label "음성으로 말하기"·"마이크 끄기(음소거)"·"음소거 풀기")을 쓰고 `aria-pressed`는 쓰지 않는다(라벨이 바뀌는 버튼에 pressed를 겹치면 낭독이 헷갈림).
- 실제 수행:
  - `useVoiceInput`: `muted` 상태 + `mutedRef`, `mute()`(음성 모드에서만 — `sawFinal` 표시로 재청취 차단, 카운터 리셋, 타이머 정리 + 인식 abort(단 시작 대기 중이면 abort 안 함 — 권한 팝업 보호), 작업 중이 아니면 상태 "마이크를 껐어요"), `unmute()`(카운터·힌트 리셋, 작업 중이 아니면 바로 `startListening`). `startListening`·워치독 `stillWaiting`·`onSpeechStart`(경합이면 abort)·`onSpeechResult`(음소거 직전 말은 보내지 않음)·`onSpeechEnd`가 음소거를 막고, `resume()`은 음소거면 상태 문구만 다시 쓴다. `setMode`가 음소거를 푼다(글자·폴백·음성 재진입). `enableText`·`fallbackToText`는 작업 중이 아니면만 "연결됨"(리뷰 D28의 남은 결함), 음소거 중 인식 오류는 무시.
  - `CallPage.handleMicButton`: 처리한 마이크 탭 뒤 0.8초(`VOICE_DOUBLE_TAP_MS`) 안의 탭은 무시(두 번 눌림 — 진입·음소거·해제 모두), 오류 뒤 자동 재청취 예약 취소, 글자 모드면 음성 진입, 음성 모드면 음소거 토글(해제는 AudioContext unlock 포함).
  - `CallControls`: 음성 버튼 라벨 "음성"/"음소거", 음소거면 흰 바탕 빨간 빗금 마이크(`MicOffIcon` 신규), aria-label은 상태별 행동 이름("음성으로 말하기"·"음성 끄기(음소거)"·"음소거 풀기" — 보이는 글자 포함), `aria-pressed` 없음. `CallCaptions`: 음소거 중 "음소거를 다시 누르면 들어요"(상태 줄은 휴대폰 폭에서 잘려 짧게 "마이크를 껐어요").
- 예정 대비 차이: 상태 문구를 "마이크를 껐어요 — 음소거를 누르면 다시 들어요"로 정했으나 390px 폭 상태 줄에서 잘려(자막 토글과 한 줄) "마이크를 껐어요"로 줄이고 다시 켜는 법은 자막 자리 한 줄로 옮겼다.
- 변경 파일: `frontend/src/hooks/useVoiceInput.ts`, `frontend/src/routes/CallPage.tsx`, `frontend/src/components/{CallControls,CallCaptions,icons}.tsx`, `docs/{PRD,TRD,PLAN,LOG,WIREFRAMES}.md`.
- 검증:
  - `npm run build` 통과(tsc + vite).
  - Chrome(MCP, localhost — 마이크 권한이 `prompt`라 권한 팝업을 띄우지 않으려고 페이지의 인식기 `start/abort`만 가짜로 바꿔 onstart/onend를 흉내): 음성 → "듣고 있어요..."·링·"말씀하시면 자동으로 전달돼요" / 0.2초 안의 두 번째 탭 무시(음소거 안 됨) / 다시 탭 → "음소거"·빗금 마이크·"마이크를 껐어요"·"음소거를 다시 누르면 들어요"·링 없음 / 대화 기록 열고 닫기 → 음소거 유지 / 다시 탭 → 듣기 / 음소거 → 글자 → "연결됨" → 음성 → 바로 듣기(음소거 풀림).
  - 미실행: 실제 음성 인식(휴대폰 실기기·권한 허용 상태)에서의 음소거 중 발화 무시·응답 뒤 재청취 차단 — 사용자 확인 필요.
- 독립 리뷰(code-reviewer, APPROVE — HIGH 0·MEDIUM 1·LOW 4·질문 1) 반영:
  - MEDIUM 두 번 눌림 방지가 음성 진입에만 걸려 음소거를 풀려고 두 번 누르면 다시 꺼짐 → 마이크 버튼의 모든 처리된 탭(진입·음소거·해제) 뒤 0.8초 안의 탭을 무시(`lastMicTapAtRef`).
  - 질문(MEDIUM, 실기기 필요) 권한 팝업이 떠 있을 때 음소거하면 abort가 팝업을 닫음(D27이 피한 동작) → 시작을 기다리는 중(워치독 대기·아직 안 들음)이면 abort 없이 타이머만 정리, 늦게 온 onstart는 `onSpeechStart`가 음소거를 보고 abort.
  - LOW 오류 뒤 2.5초 자동 재청취 타이머가 해제 직후 울려 상태가 "마이크 준비 중..."에 머묾 → 마이크 버튼을 누르면 그 예약을 취소. (제안된 `startListening`의 "이미 듣는 중이면 반환"은 채택하지 않음 — abort 직후 onend 전에 재진입하면 워치독 없이 멈출 수 있다.)
  - LOW 접근성 이름이 보이는 글자를 포함하지 않음(WCAG 2.5.3) → 듣는 중 aria-label "음성 끄기(음소거)". `fallbackToText`도 작업 중이면 "연결됨"으로 덮지 않음, 음소거 뒤 오는 인식 오류는 무시(실제 문제면 해제 때 다시 난다).
  - LOW 문서 — PRD FR-26·A8·TRD §5.4 표의 "응답이 끝나면 다시 듣는다"에 "음소거가 아니면"을 붙이고, 상태 문구 정정은 위 "예정 대비 차이"에 남김.
  - 남긴 것: 작업 중에 음소거하면 상태 줄이 단계 문구를 유지해 화면 낭독기에는 음소거가 따로 알려지지 않는다(버튼 이름·자막 안내는 바뀜).
  - 리뷰 반영 뒤 다시: `npm run build` 통과, Chrome(가짜 인식기) 진입 두 번 탭 → 듣기 유지, 음소거 → 해제 두 번 탭 → 듣기 유지, 글자 → 음성 → 듣기, 콘솔 오류 0.

## [2026-12-05] — D28. 통화 화면 영상통화형 레이아웃 — 얼굴 전체 화면 + 마지막 대화 자막 + 필요할 때만 입력창·대화 기록 [feat]
- 상태: 완료(실기기 미검증)
- 배경: 사용자 요청(2026-12-05) "텍스트 창이 얼굴을 다 가려버려. 어떻게 UI UX를 짜야 화상대화 처럼 보일까? 필요할때만 텍스트창이 보이거나 마지막 대화만 보이거나 등등 고려해볼래?" 지금 통화 화면은 영상 아래로 상태 바·대화 기록(최대 30vh)·모드 토글·마이크 패널(약 140px)·종료 버튼이 세로로 쌓여, 휴대폰에서는 영상이 화면의 절반도 안 되고 `object-cover`로 얼굴이 잘린다.
- 조사(웹 검색, `WIREFRAMES.md` §1 추가 행): 영상통화 앱은 상대 영상을 **전체 화면**에 깔고 조작을 그 위에 겹친다(Android 몰입형 콘텐츠 가이드·WhatsApp 전체 화면 통화). 자막은 영상 위 검은 말풍선(흰 글씨)으로 하단 버튼 줄 **위에** 둔다(Google Meet), FaceTime Live Captions는 말한 사람을 붙여 짧게 보여 준다. FaceTime·Zoom은 화면을 탭하면 버튼이 숨는다 — 어르신은 버튼이 사라지면 되돌리는 법을 모르고 종료 버튼을 잃으므로 **채택하지 않는다**(대신 자막 켬/끔).
- 범위(프론트만, 백엔드·API 변경 없음):
  1. 영상 전체 화면 — 통화 화면을 세로로 쪼개지 않고 영상(`absolute inset-0`) 위에 상단·하단 오버레이를 겹친다. 사진 비율이 화면과 많이 달라 `cover`로 40% 넘게 잘리면 `contain`(얼굴이 잘리지 않게, 남는 곳은 검정).
  2. 상단 오버레이(위→아래 어두운 그라데이션): 이름·통화 시간, 상태 점 + 문구("생각하고 있어요..." 등), "자막 켬/끔" 토글(`localStorage socall.captions`).
  3. 자막 = 마지막 대화만 — 버튼 줄 위 반투명 검은 상자: 내 말 1줄(흐리게) + 상대 응답 최대 3줄. 말하는 중엔 인식 중 텍스트, 응답 준비 중엔 3-dot, 실패한 내 말엔 "↻ 다시 보내기", 마이크 안내(`voiceHint`)는 노란 글씨. 자막을 끄면 대화 자막만 숨긴다(인식 중 텍스트·안내·다시 보내기는 내가 해야 할 일이라 남긴다).
  4. 하단 버튼 줄 — 동그란 버튼 + 글자 라벨: 🎤 음성 · ⌨ 글자 · 💬 대화 기록 · 📞 종료(빨강, 2단계 — 첫 탭에 "한 번 더 누르면 통화가 끝나요" 띠). 음성 미지원 브라우저는 음성·글자 버튼을 숨기고 입력창을 고정한다.
  5. 입력창은 **글자 모드에서만** 버튼 줄 위에 한 줄. "글자" 버튼을 누르면 입력창에 포커스(키보드). 음성 모드에선 입력창이 없다.
  6. 대화 기록은 "대화 기록" 버튼 → 하단 시트(화면 70%, "닫기"·바깥 탭·Esc로 닫음). 지난 대화·다시 보내기도 시트에서.
  7. 응답을 기다리는 동안 영상 전체를 어둡게 덮던 3-dot 오버레이를 없앤다(얼굴을 가림) — 자막 자리의 3-dot + 상태 문구로.
  8. 키보드 — viewport에 `interactive-widget=resizes-content`: Android Chrome에서 키보드가 열리면 화면 높이가 줄어 입력창이 키보드 위에 남는다(iOS Safari는 무시하고 화면을 밀어 올린다).
- 문서 검토(4종):
  - PRD — 변경 예정: §4.4 FR-46 신설(영상통화형 레이아웃), FR-16(대화 기록 → 자막 + 시트), §4.7 FR-24(토글 → 버튼 줄)·FR-27(마이크 패널 → 버튼 펄스 + 자막 자리).
  - TRD — 변경 예정: §5.1 디렉터리(`VoicePanel` → `CallControls`, `CallCaptions`·`HistorySheet` 신규), §5.4 화면·조각 표(`VideoStage` 맞춤 방식·`loading` 오버레이 제거).
  - PLAN — 변경 예정: M14 신설.
  - LOG — 본 항목. (보조: `WIREFRAMES.md` §1 조사 행·§4.6 통화 화면 — 착수 시 작성.)
- 변경 파일(예정): `frontend/index.html`, `frontend/src/routes/CallPage.tsx`, `frontend/src/components/{VideoStage,ChatLog,TextInputBar}.tsx`, `frontend/src/components/{CallControls,CallCaptions,HistorySheet}.tsx`(신규), `frontend/src/components/VoicePanel.tsx`(삭제 — `CallControls`로), `docs/{PRD,TRD,PLAN,LOG,WIREFRAMES}.md`.
- 검증(예정): `npm run build`, Chrome(MCP) 휴대폰 크기(약 400×800)에서 통화 화면 — 대기·글자 모드·응답 자막·대화 기록 시트·종료 2단계·자막 끔, 글자 크기 125%에서 얼굴이 가려지지 않는지 스크린샷 확인. 독립 리뷰(code-reviewer).
- 재검토(②) 정정·보강: (a) 기본 입력 모드가 글자라 통화 시작 때 입력창이 보인다 — 숨겨 두면 어르신에게 "글자"를 한 번 더 누르는 단계가 생기므로 한 줄 입력창은 그대로 둔다(얼굴을 가리던 것은 30vh 대화 기록·마이크 패널). (b) `interactive-widget`은 앱 전체에 걸린다 → 마법사의 하단 고정 "이전/다음"도 키보드 위로 올라온다(입력 중에도 누를 수 있음, 데스크톱 영향 없음) — TRD §5.1에 적는다. (c) 휴대폰에서 글을 쓰는 동안은 키보드·입력창·버튼이 화면 대부분을 차지한다 — 응답 자막을 읽어야 하므로 자막은 숨기지 않고 한계로 둔다. (d) cover/contain 기준을 수치로: 보이는 비율 = min(화면비/영상비, 영상비/화면비) < 0.6이면 contain.
- 실제 수행:
  - `VideoStage`: 루트를 `absolute inset-0 bg-black`으로, `loading` 3-dot 전체 오버레이 삭제, `chooseFit(화면비, 영상비)`(`MIN_COVER_VISIBLE=0.6`)로 `loadedmetadata`·ResizeObserver 때마다 세 영상의 `object-fit`을 cover/contain으로.
  - `CallPage`: 검은 바탕 위 `max-w-lg` 화면에 영상 전체 + 위 오버레이(이름·통화 시간·상태 점/문구·"자막 끄기/켜기" — `localStorage socall.captions`) → 그 아래 `CallCaptions`, 아래 오버레이(종료 확인 띠 → 비보안 안내 → 글자 모드에서만 `TextInputBar` → `CallControls`), "대화 기록" → `HistorySheet`. "글자"는 `flushSync`로 입력창을 그린 뒤 같은 클릭 안에서 `focus()`(iOS 키보드), 이미 글자 모드면 포커스만. 휴대폰(`pointer: coarse`)은 보낸 뒤 입력창 `blur()`로 키보드를 내려 얼굴이 다시 보이게. 낮은 화면은 숨기지 않고 줄인다 — 높이 560px 이하: 응답 1줄·내 말 줄 생략, 500px 이하: 버튼 48px·라벨 숨김.
  - 신규 `CallCaptions`(마지막 대화 `lastExchange` — 내 말 1줄 + 응답 3줄 `line-clamp`, 인식 중 텍스트, 응답 대기 3-dot, 실패 시 "↻ 다시 보내기", 마이크 안내), `CallControls`(동그란 64px 버튼 + 글자 라벨: 음성·글자·대화 기록·종료 — 듣는 중 링, 종료 2단계 "한 번 더"; `InsecureContextNotice` 이전), `HistorySheet`(70% 하단 시트, `role=dialog`, 열리면 "닫기" 포커스, 바깥 탭·Esc), `icons`(마이크·키보드·말풍선). `ChatLog`는 30vh 제한을 없애고 `className`으로 높이를 받으며 글씨 18px. `TextInputBar`는 forwardRef·흰 입력칸·배경 없음. `VoicePanel.tsx` 삭제. `index.html` viewport `interactive-widget=resizes-content`.
- 예정 대비 차이: (1) **자막 위치를 아래 → 위(이름·상태 바로 아래)로** — Chrome 휴대폰 폭(390×750) 확인에서 세로 사진을 화면 높이에 맞추면 입이 화면 약 65% 높이에 와서 아래 자막(버튼 줄 위)이 입을 가렸다. 위쪽은 머리·이마라 눈·입이 자막과 입력창 사이에 남는다(FaceTime Live Captions도 위 — Meet의 "하단 바 위"는 가로 타일 기준이라 참고만). (2) 재검토 (c) "입력 중에도 자막 유지" 정정 — 키보드가 열리면(Android `resizes-content`) 화면이 약 400px로 줄어 위아래 오버레이가 겹친다 → 처음엔 높이 560px 미만이면 자막을 숨겼으나 리뷰 지적(아래)으로 숨기지 않고 줄이는 것으로 바꿨다(560px 이하 응답 1줄, 500px 이하 버튼 축소). 휴대폰은 보내는 순간 키보드를 내려 응답 자막을 볼 수 있게 했다. (3) 이미 글자 모드에서 "글자"를 누르면 모드 전환 없이 포커스만 — `enableText`가 상태 문구를 "연결됨"으로 덮어써 응답 대기 문구가 지워지는 것을 막는다.
- 변경 파일: `frontend/index.html`, `frontend/src/routes/CallPage.tsx`, `frontend/src/index.css`, `frontend/src/components/{VideoStage,ChatLog,TextInputBar,Toast,icons}.tsx`, `frontend/src/components/{CallControls,CallCaptions,HistorySheet}.tsx`(신규), `frontend/src/components/VoicePanel.tsx`(삭제), `docs/{PRD,TRD,PLAN,LOG,WIREFRAMES}.md`, `README.md`.
- 검증:
  - `npm run build` 통과(tsc + vite). 백엔드 변경 없음 — unittest 비대상.
  - Chrome(MCP, localhost, 새 시험 게스트·연락처 "손주")로 실제 통화: 대기 영상 전체 화면 → 글자로 "안녕, 오늘 뭐 했어?" → 상태 "목소리를 만들고 있어요… → 얼굴 영상을 만들고 있어요…" 동안 자막에 내 말 + 먼저 온 응답 → 응답 영상 재생 → "연결됨" 뒤에도 마지막 대화 자막 유지 → 새로고침해도 history로 같은 자막. 휴대폰 폭 390×750에서 눈·코·입·턱이 자막(위)과 입력창(아래) 사이에 보임(자막을 위로 옮긴 뒤), 글자 크기 125%에서도 같음(응답은 3줄 뒤 …). 대화 기록 시트 열기·Esc 닫기, "자막 끄기" → 얼굴 전체 + `socall.captions=off`, 종료 첫 탭 → 붉은 띠 "한 번 더 누르면 통화가 끝나요" + 버튼 "한 번 더"(3초 뒤 복귀). 화면 512×300(가로) → 세 영상 `contain`, 다시 390×750 → `cover`. 콘솔 오류 0.
  - 미실행: 휴대폰 실기기(키보드 `resizes-content`·iOS 포커스), 음성 모드 화면(Chrome 마이크 권한 팝업을 띄우지 않으려고 생략 — 듣는 중 링·인식 중 자막은 코드 리뷰로만 확인).
- 독립 리뷰(code-reviewer, REQUEST CHANGES — HIGH 0·MEDIUM 5·LOW 13) 반영:
  - MEDIUM 문서가 자막 위치·숨김을 코드와 반대로 적음 → 본 완료 문서에서 정정(PRD FR-46·TRD §5.4·WIREFRAMES §1·§4.6, `VoicePanel` 언급·README).
  - MEDIUM 높이 560px 이하에서 자막 블록을 통째로 숨겨 iPhone SE(세로 약 548px)·화면 배율을 키운 Android에서 다시 보내기·마이크 안내·인식 중 텍스트까지 사라짐 → 숨기지 않고 응답 1줄로 줄이고 내 말 줄만 생략.
  - MEDIUM 토스트(`fixed bottom-6`)가 종료·대화 기록 버튼을 가려 첫 탭이 토스트 닫기로 먹힘 → `Toast`가 `--toast-bottom`을 따르고 CallPage가 아래 오버레이 높이 + 8px로 설정(ResizeObserver, 화면을 떠나면 제거).
  - MEDIUM 대화 기록 시트가 포커스를 가두지 않고 닫을 때 돌려주지 않음 → 네이티브 `<dialog>.showModal()`(뒤 화면 inert·Esc), 닫히면 연 버튼으로 포커스 복귀, 버튼에 `aria-haspopup`·`aria-expanded`.
  - MEDIUM 가로 휴대폰·글자 125%에서 아래 오버레이가 입·상태 줄을 덮음 → 높이 500px 이하에서 버튼 48px·라벨 숨김(이름은 aria-label), 자막 1줄.
  - LOW 반영: 자막을 끈 채 응답 글이 먼저 오면 3-dot이 사라짐, 3줄에서 잘린 응답 → 응답 자막을 누르면 대화 기록, 예전 실패 말풍선을 다시 보내면 자막 짝이 어긋남 → 다시 보낸 말을 맨 아래로 옮김, 듣는 중 기본 안내 "말씀하시면 자동으로 전달돼요" 복원, 머리말 그라데이션이 내용(노치·큰 글씨)과 함께 자라고 "자막 끄기"에 어두운 배경, 종료 확인 띠를 늘 붙어 있는 알림 영역으로(낭독), `onClose` ref(매초 포커스가 튀는 잠재 결함), 버튼 `flex-1 min-w-0`(좁은 화면 잘림), 통화 시간 `role=timer`, 영상마다 자기 비율로 cover/contain. 질문(마법사 입력칸이 하단 고정 버튼 뒤로 스크롤될 수 있음) → `html { scroll-padding-bottom: 7rem }`(실기기 미확인).
  - 남긴 것: 음성 → 글자 전환 때 응답 대기 상태 문구를 "연결됨"으로 덮는 기존 결함(`useVoiceInput.enableText`) — D29에서 같은 파일을 고치며 함께. iOS가 `max-height`를 작은/큰 뷰포트 중 무엇으로 재는지는 실기기 확인 필요.
  - 리뷰 반영 뒤 다시: `npm run build` 통과, Chrome에서 대화 기록 dialog 열림·"닫기" 포커스·`aria-expanded=true`·Esc로 닫힌 뒤 포커스 "대화 기록" 복귀, 토스트 영역 `bottom` 218px(아래 오버레이 위), 창 높이 550 → 자막 1줄·내 말 줄 생략, 450 → 버튼 48px·라벨 숨김(얼굴 보임).

## [2026-12-05] — D27. 휴대폰 음성 인식 시작 실패 — onstart 워치독을 모바일·권한 팝업에 맞춤 [fix]
- 상태: 완료(실기기 미검증)
- 배경: 사용자 보고(2026-12-05, Cloudflare 터널로 Android Chrome 통화, 스크린샷 17:17:40) — 음성을 누르면 "음성 인식을 시작하지 못했어요. 텍스트로 대화해요." 토스트 후 텍스트로 돌아감. 서버 로그 대조: 통화 연결 ~17:16:28(통화 시간 01:12와 일치)·첫 메시지 응답 17:16:47 뒤 스크린샷까지 메시지 없음 → 이후 `GET /call/<sid>`(새로고침)·두 번째 메시지. 음성 인식은 브라우저 안에서만 돌아 서버 로그에는 원인이 없다.
- 원인(코드): 토스트는 `useVoiceInput`의 onstart 워치독 상한 경로 — `start()` 뒤 1초(`START_WATCHDOG_MS`) 안에 onstart가 안 오면 abort+재시도, 3회(`MAX_START_RETRIES`)면 폴백. 데스크톱 Chrome 경합(B1)에 맞춘 1초가 휴대폰에선 짧다: (a) 새 출처(trycloudflare.com)의 첫 사용 = 마이크 권한 팝업 — 허용 전엔 onstart가 오지 않는데 1초마다 abort해 팝업을 닫고 3초 만에 포기, (b) 권한이 있어도 Android 인식기 시작이 1초를 넘기 쉽다.
- 범위: `lib/speech.ts`에 마이크 권한 상태 조회(`micPermission` — Permissions API, 미지원이면 unknown). 워치독이 울리면 권한이 `prompt`면 재시도·카운트 없이 "마이크 사용을 허용해 주세요" 안내 후 계속 기다리고, `denied`면 권한 안내로 폴백, 그 밖에만 재시도 카운트. 워치독 2500ms로 상향(최대 약 7.5초 후 폴백).
- 문서 검토(4종): PRD — 해당 없음(FR-28 "회복 불가 오류는 폴백" 동작 그대로, 시작 대기만 바뀜). TRD — 변경 예정: §11 구성값 표 `START_WATCHDOG_MS` 1000 → 2500 + 권한 대기. PLAN — 변경 예정: 유지보수 항목 추가. LOG — 본 항목.
- 변경 파일(예정): `frontend/src/lib/speech.ts`, `frontend/src/hooks/useVoiceInput.ts`, `docs/{TRD,PLAN,LOG}.md`.
- 검증(예정): `npm run build`, 휴대폰(터널) 실기기 재시험은 사용자 확인.
- 재검토(②) 정정: 권한 팝업을 무시하면 끝없이 기다린다 → 권한 대기 상한(약 60초) 뒤 권한 안내로 폴백.
- 실제 수행: `speech.ts` `micPermission()` 추가. `useVoiceInput` 워치독을 `arm()`으로 분리 — 울리면 권한 조회 후 `prompt`면 "마이크 사용을 허용해 주세요" 표시·재시도 없이 다시 대기(`MAX_PROMPT_WAITS=24` × 2.5초), `denied`(또는 대기 상한)면 `not-allowed` 안내로 폴백, 그 밖엔 기존처럼 abort+재시도(3회). `START_WATCHDOG_MS` 1000 → 2500. 대기 중 다른 시작이 새 워치독을 걸었으면 이전 판정은 버린다.
- 변경 파일: `frontend/src/lib/speech.ts`, `frontend/src/hooks/useVoiceInput.ts`, `docs/{TRD,PLAN,LOG}.md`.
- 검증: `npm run build` 통과(서버가 `dist/`를 바로 서빙해 터널 주소에 즉시 반영). 휴대폰 실기기 재시험은 미실행 — 사용자 확인 필요. 독립 리뷰는 변경이 작아 생략(세션 컨텍스트 한도).

## [2026-12-05] — D26. 게스트 계정 + 홈 → 통화 UX 재구성 — 연락처 보관·4단계 만들기·프로필·설정 [feat]
- 상태: 완료
- 배경: 사용자 요청(2026-12-05) "UX를 홈 화면부터 서비스 화면까지 구성해줄 수 있어? 게스트 계정으로만. 다른 채팅 앱이 있다면 그거 UX 좀 참고해줘. 웹검색부터 시작해서 구현까지 문서로 정리하고 진행해줘." 지금은 시작 화면이 곧 업로드 폼이고, 통화가 끝나면 사진·목소리·말투 분석이 1시간 뒤 지워져 같은 사람과 다시 이야기하려면 매번 처음부터 올리고 25초 이상 기다려야 한다.
- 조사: 웹 검색 결과와 설계 원칙은 `WIREFRAMES.md` §1~§2(출처 포함). 요지 — 첫 화면은 사람 목록(카카오톡 친구 탭 원복), 만들기는 짧게 끝내고 바로 대화(Character.AI), "게스트" 단어가 든 단일 주 버튼(Baymard), 서버 발급 토큰 + 만료 + 삭제 경로(게스트 계정 패턴), 큰 글씨·큰 터치·글자 크기 조절·단순 내비게이션(고령자 UX 문헌), 발신 화면의 이름·사진·진행 문구(통화 앱).
- 사용자 결정(2026-12-05, 질문 응답): 게스트 데이터는 **서버에 게스트별로 보관** — 연락처(정리한 사진·목소리, 이름, 말투 분석 결과, 대기 영상)를 보관하고 대화 원문은 저장하지 않는다. 30일 미사용 시 자동 삭제, 설정에서 모두 지우기. (대안: 브라우저에만 보관 / 보관 없이 흐름만 개선 — 선택하지 않음.)
- 범위:
  1. 게스트 계정 — `POST /api/guest`(httpOnly·SameSite=Lax 쿠키 `socall_guest`, 이미 있으면 그대로), `GET /api/guest`(없으면 401), `DELETE /api/guest`(모든 데이터 삭제 + 쿠키 제거). 저장 `output/guests/<gid>/guest.json`, 30일(`GUEST_TTL_S`) 미사용 시 정리 루프가 삭제.
  2. 연락처 — `POST /api/contacts`(multipart: 사진·목소리·대화 내역(선택)·이름·나의 이름) → 정규화 저장 후 즉시 `preparing`, 말투 분석(I/O 풀) ∥ 대기 영상(GPU 큐)을 연락처 폴더에 한 번만 만든다. `GET /api/contacts`·`GET/DELETE /api/contacts/{cid}`·`GET /api/contacts/{cid}/photo`. 게스트당 20명(`MAX_CONTACTS_PER_GUEST`). `contact.json`에는 이름·나의 이름·말투 분석 필드·상태·통화 횟수만 — 대화 원문·정적 폴백 프롬프트(원문 포함)는 메모리에만.
  3. 통화 = 연락처에 걸기 — `POST /api/contacts/{cid}/call` → 세션 생성. 연락처가 준비돼 있으면 세션이 곧바로 `ready`(업로드·분석·대기 영상 생략), 준비 중이면 연락처 진행을 그대로 비추고, 실패한 연락처면 대기 영상을 다시 만든다. `POST /api/session`(1회성 업로드 통화)은 없앤다 — 통화는 모두 게스트의 연락처로 건다.
  4. 세션 소유 확인 — 세션은 만든 게스트 것만: `/api/session`·`/api/idle`·`/api/history`·`/api/status`·`/api/message`·`/media`·`/ws`가 쿠키의 게스트와 다르면 404(WS 4404). `/media/<sid>/idle_N.mp4`·`source.jpg`는 세션이 가리키는 연락처 폴더에서 서빙.
  5. 프론트 화면 — `/welcome`(게스트로 시작하기), `/`(연락처 홈·빈 상태·준비 진행 3초 폴링), `/contacts/new`(4단계 마법사 → 저장하고 전화 걸기), `/contacts/:id`(프로필·영상통화·삭제 2단계), `/settings`(글자 크기 3단계·게스트 정보·모든 데이터 지우기 2단계), 통화 화면 전체 높이 + 이름·통화 시간 상단 바 + 종료 토스트, 발신 화면 "○○에게 전화 거는 중..."·끊기. 게스트 게이트(쿠키 없으면 `/welcome`). `SetupPage` 삭제.
- 문서 검토(4종):
  - PRD — 변경 예정: G3·N1(계정 없음 → 게스트 계정), §4.1 FR-1·FR-2·FR-4(업로드 = 연락처 만들기), §4.5 FR-18·FR-20·FR-21(라우트 5개·게스트 게이트·하단 탭 미채택 근거), FR-23(고지 문구), §4.9 신설(게스트·연락처·홈·설정 FR-38~45), DR-4~DR-8(게스트 보관 정책으로 개정), NFR-1(본문 18px·주 버튼 56px·글자 크기), R9·R11.
  - TRD — 변경 예정: §1 구조도, §3.1 구성값(`GUEST_DIR`·`GUEST_TTL_S`·`GUEST_COOKIE`·`MAX_CONTACTS_PER_GUEST`), §3.3 Session(guest·contact 필드, `create_session` 폐지), §3.4 API 표, §5.1·§5.2·§5.4 프론트, §9 보안(쿠키·소유 확인), §10 테스트, §13 신설(게스트·연락처 저장·준비·통화 계약).
  - PLAN — 변경 예정: M13 신설.
  - LOG — 변경 예정: 본 항목. (보조: `WIREFRAMES.md` 전면 개정 — 착수 시 작성 완료, `README.md` API 표·`AGENTS.md` 모듈 표는 완료 시.)
- 변경 파일(예정): `backend/{config,guest_store(신규),session_manager,server,persona}.py`, `backend/tests/{test_guest_store(신규),test_server}.py`, `frontend/src/{App,main}.tsx`, `frontend/src/lib/{api,fontScale(신규)}.ts`, `frontend/src/hooks/useGuest.tsx`(신규), `frontend/src/components/{PageHeader,ContactAvatar,icons}.tsx`(신규)·`CallStatusScreen.tsx`, `frontend/src/routes/{WelcomePage,HomePage,NewContactPage,ContactPage,SettingsPage}.tsx`(신규)·`CallPage.tsx`, `frontend/src/routes/SetupPage.tsx`(삭제), `docs/{PRD,TRD,PLAN,LOG,WIREFRAMES}.md`, `README.md`, `AGENTS.md`.
- 검증(예정): unittest(게스트 저장 왕복·재시작 시 준비 중 정규화·한도·만료·ID 형식, 게스트 API·쿠키, 연락처 생성 → 준비 → 통화, 준비된 연락처는 세션 즉시 ready, 다른 게스트 404·WS 4404, 미디어가 연락처 폴더에서, 삭제 시 세션·소켓 정리), `npm run build`, live E2E(GPU·Gemini: 첫 통화 준비 시간 vs **다시 걸기 연결 시간**), Chrome(MCP) 흐름 — 시작 → 빈 홈 → 4단계 만들기 → 발신 → 통화 → 종료 토스트 → 홈 카드 → 프로필 → 설정 글자 크기 → 모두 지우기.
- 재검토(②) 정정: (a) 대화 내역을 비우면 `resolve_persona`가 빈 `[대화 기록]` 블록짜리 정적 프롬프트를 만든다 → 대화가 없으면 메모리 폴백을 두지 않고 이름만 넣은 기본 프롬프트(`build_call_persona_prompt`에 빈 분석)를 쓴다. (b) 준비 중에 연락처·게스트를 지우면 준비 스레드가 지워진 폴더에 `contact.json`을 다시 쓸 수 있다 → 연락처에 `deleted` 표시, 저장은 표시가 있으면 건너뛴다. (c) "다시 걸기 연결 시간" 기준이 모호 → 완료 기준을 "준비된 연락처의 `POST …/call` 응답이 `state=ready`, 브라우저에서 📞 탭 → 대기 영상 재생까지 실측"으로 명시. (d) 쿠키 인증이라 다른 사이트가 요청을 위조할 수 있는지(CSRF) → SameSite=Lax로 교차 사이트 POST·DELETE에 쿠키가 실리지 않는다는 점을 TRD §9에 적는다. (e) 누구나 게스트를 만들 수 있어 디스크를 채울 수 있다 → 게스트당 20명 상한 + 30일 만료로 줄이고, 단일 인스턴스 신뢰 모델의 잔여 위험으로 PRD R11에 남긴다. (f) `IDLE_VIDEO_COUNT`를 바꾼 뒤 재시작하면 저장된 대기 영상 수가 모자랄 수 있다 → 파일 수가 모자라면 준비 안 됨으로 보고 다시 걸 때 다시 만든다.
- 실제 수행:
  - 백엔드: `guest_store.py` 신규(게스트·연락처 디스크 저장 + 메모리 캐시, 원자적 쓰기, id 정규식 선검사, `deleted` 표시, 재시작 정규화 `_normalize_loaded`), `session_manager.py`(연락처 준비 `create_contact`·`_prepare_persona`∥`_prepare_idle`, `start_call` — 준비된 연락처는 즉시 ready·준비 중은 비춤·실패는 원자적 재준비, 세션 소유 `get_session(owner=)`, `media_path`, `delete_contact`·`delete_guest`·`cleanup_guests`, `create_session` 폐지), `server.py`(게스트 API·쿠키, 연락처 CRUD·사진·걸기, 모든 세션 경로·`/media`·WS 소유 확인, 삭제 시 소켓 4404, `POST /api/session` 폐지), `config.py`(`GUEST_DIR`·`GUEST_TTL_S`·`GUEST_COOKIE`·`MAX_CONTACTS_PER_GUEST`·`MAX_NAME_CHARS`), `persona.py`(`build_contact_prompt`).
  - 프론트: 라우트 6개 + 게스트 게이트(`App.tsx`·`hooks/useGuest.tsx`), `WelcomePage`·`HomePage`(연락처 카드·초록 통화 버튼·빈 상태·준비 중 3초 폴링)·`NewContactPage`(4단계, 하단 고정 이전/다음, 마지막 "저장하고 전화 걸기" = 만들기 + 걸기, 서버 오류는 해당 단계로)·`ContactPage`(160px 사진·통화 기록·말투 여부·삭제 2단계)·`SettingsPage`(글자 크기 3단계·내 계정·내 데이터·모두 지우기 2단계), `CallPage`(전체 높이·상단 이름/통화 시간·종료 토스트·종료 버튼 56px), `CallStatusScreen`("○○에게 전화 거는 중..."·끊기·홈으로), 공용 `PageHeader`·`ContactAvatar`·`icons`·`useTwoStep`·`useCallContact`·`lib/fontScale`·`lib/format`, `SetupPage.tsx` 삭제.
- 독립 리뷰(code-reviewer, 1차 REQUEST CHANGES — HIGH 1·MEDIUM 3·LOW 8) 반영:
  - HIGH 교차 사이트 쿠키 덮어쓰기 — SameSite=Lax라도 쿠키 없는 교차 사이트 `POST /api/guest` 응답의 Set-Cookie는 저장돼 사용자의 게스트(연락처)를 잃게 할 수 있었다 → `_SameOriginWrites` 미들웨어: `/api/*` 쓰기 요청은 `Sec-Fetch-Site` same-origin·none(없으면 Origin = Host)만, 아니면 403.
  - MEDIUM 업로드 중 "모두 지우기" → 게스트 폴더 부활·`{"contact": null}` → `new_contact`가 지워진 게스트면 `GuestNotFound`(401), `create_contact`가 미디어 저장 뒤 `deleted` 재확인, `discard_contact`가 게스트 없이도 정리, `sweep_orphans`(쓰레기·guest.json 없는 폴더 1시간 유예).
  - MEDIUM `rmtree`를 저장소 락 안에서 → 이벤트 루프의 `get_guest`까지 멈춤 → 락 안에서는 `.trash-*`로 이름만 바꾸고 삭제는 락 밖.
  - MEDIUM 삭제와 경합한 걸기가 지워진 연락처의 세션을 만듦 → `start_call`이 락 안에서 `deleted`면 `ContactNotFound`.
  - LOW: SadTalker 오류 원문(경로 포함) 비노출(얼굴 미검출만 안내 문구), 성공했는데 파일 없음 → error(preparing 고착 방지), 빈 owner는 어떤 세션과도 불일치, 마법사 413 → 사진 단계, 테스트 4건 보강(늦은 저장은 폴더를 되살린 뒤 확인·touch는 옛 값에서·status는 실제 작업으로·준비 작업 drain 후 목 해제). `Secure` 쿠키는 uvicorn 기본 `proxy_headers`로 같은 호스트 프록시에서 동작 — TRD §9에 기록(코드 변경 없음).
  - 2차 리뷰 **APPROVE**(회귀 없음). 남은 LOW 2건도 반영: 정규화 중 지워져 폴더가 사라지면 500 대신 `GuestNotFound`(401), 고아 정리는 `guest.json`이 아예 없을 때만(일시적 읽기 실패로 살아 있는 게스트를 지우지 않게). `Host`를 바꾸는 프록시 뒤 오래된 브라우저의 403 가능성은 TRD §9에 기록.
- 예정 대비 차이: (1) `contact.json`에 `idle_total`을 저장하지 않는다 — 읽을 때 현재 `IDLE_VIDEO_COUNT`로 두고 파일이 모자라면 error(재검토 (f)의 구현 방식). (2) 연락처 삭제·모두 지우기는 열린 통화 소켓도 4404로 닫는다(범위 4의 확장). (3) 프로필 통화 기록 문구는 "마지막 통화 방금"이 어색해 "방금 통화 · 모두 N번"으로(WIREFRAMES 정정). (4) 리뷰로 교차 사이트 쓰기 차단·고아 폴더 정리·삭제 경합 처리가 범위에 더해졌다. (5) 발신 화면 끊기 버튼은 64→72px.
- 변경 파일: `backend/{config,guest_store(신규),session_manager,server,persona}.py`, `backend/tests/{test_guest_store(신규),test_server}.py`, `frontend/src/{App,main}.tsx`, `frontend/src/lib/{api,fontScale(신규),format(신규)}.ts`, `frontend/src/hooks/{useGuest.tsx,useCallContact.ts,useTwoStep.ts}`(신규), `frontend/src/components/{PageHeader,ContactAvatar,icons}.tsx`(신규)·`CallStatusScreen.tsx`, `frontend/src/routes/{WelcomePage,HomePage,NewContactPage,ContactPage,SettingsPage}.tsx`(신규)·`CallPage.tsx`, `frontend/src/routes/SetupPage.tsx`(삭제), `docs/{PRD,TRD,PLAN,LOG,WIREFRAMES}.md`, `README.md`, `AGENTS.md`.
- 검증:
  - unittest 87/87 통과(`-W error::ResourceWarning`, D25의 60건에서 게스트 저장소 11건 신규 + 서버 테스트 34건으로 재구성).
  - `npm run build` 통과(tsc + vite).
  - Chrome(MCP) 실브라우저 흐름 통과: 시작 → 빈 홈 → 4단계(이름 빈 값 안내 확인) → "저장하고 전화 걸기" → 발신 화면("손주에게 전화 거는 중..."·얼굴 1/2) → 통화(상단 이름·시간, 대화 내역 없이 이름만 프롬프트로 응답 — 나의 이름 "할머니"로 호칭) → 종료 2단계 → 토스트 "통화를 마쳤어요 · 1분 5초" → 홈 카드 "1분 전 통화 · 1번" → 프로필 → 설정 글자 크기(아주 크게 → 새로고침 후 유지 125%) → 모두 지우기 2단계 → `/welcome`, 게스트 폴더·세션 삭제 확인. 콘솔 오류 0.
  - live 실측(로컬 GPU, 웜업 후): 첫 통화 = 연락처 저장 → 대기 영상 2개 준비 끝 약 25초. **다시 걸기 = 📞 탭 → 통화 화면 41ms · 대기 영상 재생(연결됨) 61ms**(`POST …/call` → `state=ready`).
  - 리뷰 반영 뒤 서버 재시작 → 실브라우저 같은 출처 `POST`·`DELETE /api/guest` 200(미들웨어가 정상 요청을 막지 않음), 삭제 뒤 `output/guests/` 비어 있음(쓰레기 폴더 없음).

## [2026-12-05] — D25. 영상/음성 알고리즘 개선 — 입력 정규화·TTS 후처리·idle 루프·캐시·워밍업·A/V 싱크 [feat]
- 상태: 완료
- 배경: 사용자 요청(2026-12-05) "영상/음성 알고리즘 개선". 지금은 (1) 업로드 원본을 그대로 쓴다 — 휴대폰 사진의 EXIF 회전이 무시되고, 큰 사진은 SadTalker 시간만 늘리며, 홀수 해상도면 libx264(yuv420p) 재인코딩이 실패해 mp4v로 폴백(브라우저 검은 화면) 할 수 있다. 목소리 샘플의 앞뒤 무음·잡음·작은 음량이 그대로 화자 임베딩에 들어가고, m4a 등은 받지 못한다. (2) LLM 응답의 이모지·"ㅋㅋ"·마크다운을 TTS가 그대로 읽으려 하고, 합성 음성 앞뒤 무음·클리핑·float32 wav(용량 2배)가 그대로 나간다. (3) idle 영상은 3초짜리 3개를 이어 붙여 루프 경계에서 얼굴이 튄다. (4) 화자 임베딩·소스 3DMM 캐시가 1개짜리라 세션이 둘만 번갈아도 매번 다시 계산한다. (5) 첫 통화는 모델 로딩(수십 초)을 사용자가 기다린다. (6) 응답 음성은 영상 `canplay` 뒤에 fetch·디코드를 시작해 입 모양보다 늦게 나온다.
- 범위:
  1. `media.prepare_source_image` — EXIF 회전 반영·RGB·긴 변 ≤1024·짝수 해상도로 `source.jpg` 저장(세션 생성 시). `transcode_to_h264`에 짝수 scale 필터 + `-crf 20`.
  2. `media.prepare_reference_audio` — ffmpeg로 mono 22050Hz 디코드(m4a·ogg 등 수용) → 80Hz 하이패스 → 무음 구간 제거(`librosa.effects.split`, top_db 35) → 피크 정규화 → 최대 30초. 유성 3초 미만이면 400 "목소리가 너무 짧아요…". SetupPage `accept="audio/*"`(D24에서 이관).
  3. `tts.normalize_tts_text`(think 태그·마크다운·이모지·ㅋㅋ/ㅎㅎ→웃음·ㅠㅠ 제거, 공백 정리) + `tts.postprocess_tts_audio`(앞뒤 무음 트림·피크 −1dBFS·10ms 페이드·PCM_16). `TTS_SPEED`(기본 0.95 — 어르신 청취).
  4. 캐시 LRU(8): 화자 임베딩(경로+mtime 키), 소스 3DMM(세션 폴더 `_3dmm/`에 보관 — 세션 정리 때 같이 지워짐).
  5. idle 팰린드롬 루프 — 정방향 + 역방향을 이어 붙여 루프 경계가 이어지게 하고, `IDLE_VIDEO_COUNT` 3 → 2(준비 시간 단축). SadTalker `batch_size` 2, `SADTALKER_ENHANCER`(기본 None, `gfpgan` 선택) 구성값.
  6. 서버 시작 시 TTS·SadTalker 워밍업을 GPU 큐에 넣는다(`SOCALL_WARMUP=0`이면 끔 — 테스트).
  7. 프론트 A/V 싱크 — 응답 음성을 먼저 받아 디코드해 두고, 영상 `playing` 이벤트에서 소리를 시작한다.
- 문서 검토(4종):
  - PRD — 변경 예정: FR-1(목소리 형식 확대·짧은 샘플 안내), FR-9(텍스트 정규화·후처리·속도), FR-10(사진 정규화), FR-12(idle 팰린드롬·개수), FR-13(A/V 싱크).
  - TRD — 변경 예정: §3.1(구성값 `TTS_SPEED`·`SADTALKER_ENHANCER`·`SADTALKER_BATCH_SIZE`·`IDLE_VIDEO_COUNT`·`MAX_SOURCE_SIDE`·`REF_AUDIO_*`·`SOCALL_WARMUP`), §3.2(tts·avatar·media 계약), §5.4(재생 싱크), §10(테스트).
  - PLAN — 변경 예정: M12 항목.
  - LOG — 변경 예정: 본 항목.
- 변경 파일(예정): `backend/{config,media,tts,avatar,session_manager,server}.py`, `backend/tests/test_media.py`(신규)·`test_tts.py`(신규)·`test_server.py`, `frontend/src/{hooks/useWebAudio.ts,components/VideoStage.tsx,routes/CallPage.tsx,routes/SetupPage.tsx}`
- 검증(예정): unittest(텍스트 정규화·오디오 후처리·참조 음성 무음 제거/짧음 오류·사진 EXIF/짝수/축소), build, GPU 스모크(팰린드롬 idle 길이 2배·H.264), live E2E — 준비 시간·한 턴 시간을 D24 실측(준비 53.1s, 턴 70.7s)과 비교, 브라우저 재생 확인.
- 재검토(②) 정정: (a) `librosa`를 media.py에서 import하면 numba까지 끌려와 서버 import(현재 ~1.3s)·테스트가 느려진다 → 하이패스는 ffmpeg `highpass` 필터, 무음 제거는 numpy 프레임 RMS(최대 대비 −35dB)로 직접 구현. (b) `TTS_SPEED` 0.95는 한국어 음질을 귀로 확인할 수 없어 위험 → 구성값만 두고 기본 1.0(변화 없음). (c) 참조 음성 정규화는 `POST /api/session` 안에서 동기로 돈다(짧은 샘플 400을 즉시 알려야 하므로) — D24 "즉시 응답"이 디코드 시간(1초 안팎)만큼 늘어나는 것을 감수하고 실측해 기록한다. (d) 투명 PNG는 흰 배경에 합성해 RGB로 — 검은 배경이 얼굴 검출을 방해하지 않게.
- 실제 수행:
  - `media.py`: `prepare_source_image`(EXIF·RGB/흰 배경·긴 변 1024·짝수, JPEG 95), `prepare_reference_audio`(업로드를 세션 폴더 임시 파일로 → ffmpeg `-t 300`·highpass 80Hz·mono 22050 → 유성 구간(50ms 여유, 겹치면 병합) → <3s면 `MediaInputError` → ≤30s → 피크 −1dBFS → PCM_16), `voiced_intervals`(numpy 제곱 누적합 RMS), `normalize_peak`, `make_palindrome_loop`, `transcode_to_h264` 짝수 scale + crf 20, `MediaInputError`.
  - `tts.py`: `normalize_tts_text`, `postprocess_tts_audio`, 화자 임베딩 LRU(8, (abspath, mtime)), `speed=TTS_SPEED`, PCM_16 저장. `avatar.py`: 3DMM LRU(8, 세션 폴더 `_3dmm/`, 파일이 지워졌으면 재계산), `SADTALKER_BATCH_SIZE`·`SADTALKER_ENHANCER`, idle `idle_i_fwd.mp4` → 팰린드롬 `idle_i.mp4`(실패 시 정방향). `config.py`: 구성값 7개 + `IDLE_VIDEO_COUNT` 2.
  - `session_manager.py`: `create_session`이 입력을 정규화해 저장(실패 시 폴더 삭제), `warmup()`(GPU 큐). `server.py`: `MediaInputError` → 400, lifespan `WARMUP_ON_START`.
  - 프론트: `useWebAudio.loadAudio`(15s 시간 제한)·`playBuffer`, `VideoStage.playResponse(url, onReady, gate)` — 영상 로딩과 음성 디코드를 병렬로 하고 둘 다 끝나면 `play()`, 소리는 `playing` 이벤트에서(턴 토큰으로 늦은 gate 무시). `SetupPage` `accept="audio/*"`.
- D25 독립 리뷰(code-reviewer, HIGH 1 · MEDIUM 3 · LOW 2) 반영: (H1) 표준 입력 파이프로 디코드하면 색인(moov)이 끝에 있는 긴 m4a·mov·3gp가 되감기를 못 해 400 → 임시 파일 입력 + 정리. (M1) 여유를 붙인 유성 구간이 겹친 채 이어 붙어 같은 소리가 반복(0.4s×10 → 6.52s) → 구간 병합. (M2) 프레임 행렬 float64 복사로 5분 음성에 404MB → 디코드 앞 5분 제한 + 누적합 RMS. (M3) ffmpeg 부재·시간 초과까지 "파일을 읽지 못했어요"(400)로 위장 → 인프라 오류는 예외 그대로(500 + 로그), 디코드 실패는 stderr 끝부분을 로그. (L) `1~2시간` → "1에서 2시간", `3 > 2` 보존(줄 앞 인용 기호만 제거), ㅇㅇ/ㄴㄴ/ㅇㅋ → 응/아니/오케이. (L) 음성 디코드가 끝나야 영상 로딩을 시작하던 직렬 대기 → gate로 병렬화 + fetch 15s 제한.
- 예정 대비 차이: (1) ②에서 정정한 대로 librosa 대신 numpy·ffmpeg, `TTS_SPEED` 기본 1.0. (2) 참조 음성 디코드는 파이프가 아니라 임시 파일(리뷰 H1). (3) 계획에 없던 것: 디코드 앞 5분 제한(`REF_AUDIO_DECODE_MAX_S`), 오디오 fetch 시간 제한, 짧은 은어(ㅇㅇ 등) 치환.
- 변경 파일: `backend/{config,media,tts,avatar,session_manager,server}.py`, `backend/tests/{test_media,test_tts}.py`(신규)·`test_server.py`, `frontend/src/{hooks/useWebAudio.ts,components/VideoStage.tsx,routes/CallPage.tsx,routes/SetupPage.tsx}`, `docs/{PRD,TRD,PLAN,LOG}.md`.
- 검증:
  - unittest **60건 통과**(test_media 16: 사진 축소·짝수·EXIF·투명·비이미지, 유성 구간, 참조 음성 무음 제거·30s 상한·짧음·디코드 불가·m4a·**색인 끝 60s m4a**·**겹침 병합**, 팰린드롬 길이; test_tts 4: 정규화 12케이스·후처리). `npm run build` 통과.
  - live E2E(GPU·Gemini, 서버 기동 직후): 무음 목소리 → 400 "목소리가 너무 짧아요". `POST /api/session` 0.21s(정규화 포함, 리뷰 반영 뒤 0.26s), `source.jpg` JPEG 412×530, `ref_audio` 25.3s → 22.3s PCM_16. 워밍업 34.5s(TTS·SadTalker). 준비 ready 59.2s(워밍업 대기 포함) / **warm 25.7s**(D24 53.1s). idle 2개 각 5.92s(팰린드롬) H.264. 한 턴 **43.9s**(D24 70.7s — llm 3.6s, tts 6.5s, video 33.8s), 응답 wav 24kHz PCM_16, mp4 H.264.
  - 브라우저(Playwright): idle 길이 5.92s 확인, 이모지 섞인 메시지 → 단계 문구 → 재생 → idle 복귀, 콘솔 오류 0. 소리·입 모양 싱크는 귀·눈으로 확인하지 못함(헤드리스).
  - 미실행: 음성 모드 브라우저 회귀, 모바일 실기기, `SADTALKER_ENHANCER=gfpgan` 경로(기본 꺼짐).

## [2026-12-05] — D24. 통화 UX 개선 — 즉시 입장·준비 화면·단계 표시·다시 보내기 [feat]
- 상태: 완료
- 배경: 사용자 요청(2026-12-05) "UX 개선". 지금은 "통화 시작"을 누르면 SetupPage 버튼이 "준비 중..."인 채로 30~60초(분석 + idle 3개) 멈춰 있고, 응답 한 턴도 20초 넘게 3-dot만 보인다. 어르신이 "고장 났나" 하고 이탈하기 쉬운 구간이다. 통화 중 실패하면 다시 입력해야 하고, 세션이 만료되면 빈 화면에 토스트만 뜬다.
- 범위:
  1. 즉시 입장 — `POST /api/session`은 업로드 검증·저장 후 바로 `{session_id}`를 돌려주고, 페르소나 분석(스레드)과 idle 생성(GPU 큐)을 **병렬** 백그라운드로 돌린다. `GET /api/session/{sid}` → `{state: preparing|ready|error, stage, idle_done, idle_total, persona_analyzed, error?}`, 같은 내용을 WS `session_state`로 푸시. 얼굴 미검출은 동기 422 대신 `state=error` + 안내.
  2. "전화 거는 중..." 화면 — CallPage가 준비 중이면 사진(`/media/<sid>/source.jpg`)·펄스 링·단계 문구·경과 시간을 보이고 입력을 막는다. 준비가 끝나면 idle로 넘어간다. 오류면 사유 + "처음으로" 버튼.
  3. 응답 단계 표시 — WS `job_stage {job_id, stage: llm|tts|video, response_text?}`(+ `/api/status`에도 `stage`·`response_text`). 상태 문구가 "생각하는 중 → 목소리 만드는 중 → 영상 만드는 중"으로 바뀌고, 응답 텍스트는 TTS 단계에서 먼저 대화창에 보인다.
  4. 실패한 메시지 "다시 보내기" — 작업이 실패하면 서버가 그 턴이 넣은 history(사용자 메시지·응답)를 되돌리고, 프론트는 해당 말풍선에 "다시 보내기" 버튼을 단다(먼저 보인 응답 텍스트는 지운다).
  5. 세션 만료/없음 안내 화면 — `/api/session/{sid}`·`/api/message` 404면 "통화가 끝났어요" + "처음으로".
  6. 통화 종료 2단계 확인(첫 탭 → "한 번 더 누르면 끝나요" 3초), 영상 전환 크로스페이드(opacity), 통화 화면 글씨·터치 영역 확대(본문 16px+, 버튼 48px+).
  7. SetupPage 사진·목소리 촬영/녹음 가이드 문구 + 클라이언트 측 크기 확인(15MB/30MB, 서버와 동일).
- 문서 검토(4종):
  - PRD — 변경 예정: FR-1(즉시 입장), FR-2(백그라운드 준비·오류 표시), FR-13/14(단계 표시·선표시), FR-16(다시 보내기), NFR-1(어르신 접근성 수치)에 반영.
  - TRD — 변경 예정: §3.3(Session.state·롤백), §3.4(`GET /api/session/{sid}`, WS `session_state`·`job_stage`, `/api/session` 응답 계약), §5.2(api.ts), §5.4(준비 화면·단계·재전송·만료).
  - PLAN — 변경 예정: M11 항목.
  - LOG — 변경 예정: 본 항목.
- 변경 파일(예정): `backend/{session_manager,server}.py`, `backend/tests/test_server.py`, `frontend/src/lib/{api,ws}.ts`, `frontend/src/hooks/{useJobRunner,useSessionPrep}.ts`, `frontend/src/components/{VideoStage,ChatLog,TextInputBar,VoicePanel,CallStatusScreen}.tsx`, `frontend/src/routes/{CallPage,SetupPage}.tsx`
- 검증(예정): unittest(세션 상태 전이·병렬 준비·롤백·job_stage), `npm run build`, live: 세션 POST 즉시 응답 시간, 준비 화면 → idle 전환, 단계 문구 순서, 다시 보내기(키 없는 상태로 강제 실패), 만료 화면(없는 sid).
- 재검토(②) 정정: (a) 클라이언트가 GET으로 상태를 읽은 뒤 WS가 붙기 전에 준비가 끝나면 `session_state`를 놓친다 → 준비 중에는 WS와 별개로 2초 폴링을 함께 돈다. (b) 준비 중에 메시지가 오면(딥링크·다른 탭) 응답 턴이 idle 생성 뒤에 줄 서고 페르소나도 미확정이다 → `/api/message`는 `state != ready`면 409 "아직 통화 준비 중이에요". (c) m4a 등 `audio/*` 허용은 서버 디코드(D25 `prepare_reference_audio`)가 있어야 동작한다 → D24 범위에서 빼고 D25로 옮긴다(커밋마다 동작하는 상태 유지). (d) 롤백은 큐에 여러 작업이 있을 때 남의 메시지를 지우면 안 된다 → 그 작업이 넣은 dict 객체를 기억했다가 identity로만 제거.
- 실제 수행:
  - 백엔드: `Session.state`(preparing|ready|error)·`persona_done`·`idle_done/idle_total`·`state_payload()`, `create_session`은 저장 + 정적 페르소나 등록 후 즉시 반환하고 `_prepare_persona`(I/O 풀 4)·`_prepare_idle`(GPU 큐 1)을 병렬 제출. `avatar.generate_idle_videos(on_video=)`로 k/N 진행을 알린다. `SessionNotReady` → `/api/message` 409. `Job.stage`·`history_refs` — 실패 턴은 그 작업이 넣은 dict만 identity로 롤백. 서버는 `set_session_listener` → WS `session_state`, 단계 → `job_stage`, 세션별 `asyncio.Lock`으로 송신 순서 보장. `GET /api/session/{sid}` 신설, `/api/status`에 `stage`·`response_text`.
  - 프론트: `hooks/useSessionSocket`(WS 1개 소유·분배), `hooks/useSessionPrep`(GET + 2s 폴링 + WS, phase loading|preparing|ready|error|missing), `useJobRunner`(onStage·`ApiError.status`), `components/CallStatusScreen`(전화 거는 중·준비 오류·통화 끝남), `ChatLog`(failed + "↻ 다시 보내기"), `VideoStage`(opacity 300ms 크로스페이드·`onResponseError`), `CallPage` 재작성(단계 문구·tts 단계 응답 선표시·실패 시 선표시 제거·재전송·통화 종료 2단계), `TextInputBar`·`VoicePanel` 확대(본문 16px+, 버튼 48px), `SetupPage`(사진·목소리 가이드, 15/30MB 사전 확인, 버튼 문구 "파일을 올리는 중..."), `App.tsx` `<CallPage key={sessionId}/>`.
  - D23 독립 리뷰 반영: ① 청크 업로드(Content-Length 없음)가 크기 상한을 우회 → 미들웨어가 받는 바이트를 세어 413 ② `get_session` touch를 락 안으로 ③ `run_coroutine_threadsafe` RuntimeError(루프 종료) 시 코루틴 close ④ 세션이 바뀌어도 이전 idle이 남음 → `key={sessionId}` 재마운트 + `loadIdle`이 기존 blob 먼저 해제 ⑤ 음성 재청취가 오류 문구를 즉시 덮음 → 2.5초 뒤 resume ⑥ 통화 종료 뒤 늦게 실패한 전송이 홈 화면에 토스트 → `useJobRunner` catch에서 busy 먼저 확인 ⑦ WS가 없는 sid에도 붙어 영원히 재연결 → 형식·존재 검증 후 close 4404, 클라이언트는 4404면 재연결 중지, 만료 때도 소켓을 4404로 닫음 ⑧ `/media`가 원본 목소리 `ref_audio.wav`를 내줌 → 클라이언트용 파일 화이트리스트 ⑨ 응답 영상 재생 오류 시 화면이 멈춤 → `onResponseError`로 안내 후 idle 복귀.
- 예정 대비 차이: (1) 범위 7의 `audio/*`(m4a) 허용은 ②에서 D25로 옮겼다(SetupPage `accept`는 wav/mp3 유지). (2) `GET /api/session/{sid}` 응답에 예정한 `stage` 필드는 넣지 않았다 — `persona_done`·`idle_done/idle_total`로 문구를 만든다. (3) 준비 실패 세션은 즉시 지우지 않고 `state=error`로 두었다가 만료 정리 때 지운다(오류 화면이 사유를 읽을 수 있게). (4) 계획에 없던 것: D23 리뷰 반영 ①~⑨, 없는 세션 화면에서 `source.jpg` 404가 나던 것 → 사진은 세션 존재 확인(preparing·error) 뒤에만 요청.
- 변경 파일: `backend/{session_manager,server,avatar}.py`, `backend/tests/test_server.py`, `frontend/src/App.tsx`, `frontend/src/lib/{api,ws}.ts`, `frontend/src/hooks/{useSessionSocket,useSessionPrep,useJobRunner,useWebAudio}.ts`(앞 둘 신규), `frontend/src/components/{CallStatusScreen,VideoStage,ChatLog,TextInputBar,VoicePanel}.tsx`(CallStatusScreen 신규), `frontend/src/routes/{CallPage,SetupPage}.tsx`, `docs/{PRD,TRD,PLAN,LOG}.md`, `README.md`, `AGENTS.md`.
- 검증:
  - unittest **40건 통과**(test_server 18: 비동기 준비·`session_state` 순서·준비 중 409·얼굴 미검출 → error·없는 sid 404·`job_stage` 3개 + `job_complete` 순서·실패 롤백·청크 업로드 413·미디어 화이트리스트·WS 4404 등). `npm run build`(tsc + vite) 통과.
  - live API E2E(실제 Gemini·GPU): `POST /api/session` **0.12초** 응답 → WS `session_state` 분석 완료 10.8s → idle 1/3·2/3·3/3 → ready **53.1s**. 준비 중 메시지 409, `ref_audio.wav` 404·`source.jpg` 200, 없는 sid GET 404·WS close 4404, 50MB 청크 업로드 413. 메시지 → `job_stage` llm 0.0s → tts 3.7s(응답 텍스트 포함) → video 34.1s → `job_complete` 70.7s, 영상 H.264 200.
  - Playwright: 없는 sid → "통화가 끝났어요" 화면(콘솔 오류 0 — `source.jpg` 404 수정 후). 새 세션 → "얼굴을 준비하고 있어요 (1/3→3/3)"·경과 초 → 38초에 통화 화면. 텍스트 전송 → "목소리를 만들고 있어요"(응답 말풍선 선표시) → "얼굴 영상을 만들고 있어요" → "말하는 중"(크로스페이드 중간 opacity 확인) → idle 복귀, 콘솔 오류 0. `/api/message`를 500으로 강제 실패 → 실패 말풍선 + "↻ 다시 보내기" + 토스트 → 재전송 시 같은 말풍선으로 "생각하고 있어요" 진행.
  - D24 독립 리뷰(code-reviewer, CRITICAL/HIGH 0 · MEDIUM 2 · LOW 6) 반영 뒤 재검증: unittest 40 통과, build 통과, live 한 턴(단계 문구 → 재생 → idle 복귀, 콘솔 오류 0), **서버 재시작 → WS 4404 → 2초 안에 "통화가 끝났어요" 화면**.
  - 미실행: 음성 모드 브라우저 회귀(마이크 필요), 모바일 실기기.
- D24 리뷰 반영: (M1) 응답 영상이 canplay 전에 실패하면 `{once}` 리스너가 남아 다음 턴에 두 음성이 겹쳐 재생 → 대기 중 시작 콜백을 ref로 들고 `playResponse`·`endResponse`·오류 때 떼어 냄 + `useWebAudio` 세대 카운터(늦게 끝난 디코드 무시). (M2) 서버 재시작 등으로 작업이 사라지면 `getStatus` 404를 네트워크 오류로 삼켜 영원히 busy → 폴링 404면 `fail(…, 404)`(→ 만료 화면), WS 4404면 `onNotFound` → `prep.markMissing()`. (L) `video.play()` 거부(자동 재생 차단)도 `onResponseError`로 복구, 단계는 llm → tts → video 순으로만 진행(늦은 폴링이 문구를 되돌리지 않게), idle 로드 실패 시 blob 회수·`!r.ok`면 중단, 준비 오류 화면에서도 소켓 close(keepalive가 실패 세션을 살려 두지 않게), 받을 소켓이 없으면 `_broadcast`가 락을 만들지 않음, 오류 세션의 409 문구를 "통화를 준비하지 못했어요…"로 분리, 쓰이지 않는 `discard_session` 삭제, SetupPage 상수를 import 뒤로. 보류: 작업 POST 응답보다 먼저 온 `job_stage`는 버려진다(llm 문구 한 번 누락 가능 — 표시만의 문제).

## [2026-12-05] — D23. 코드 리팩토링 — 백엔드 모듈 분리·CallPage 분해 + 결함 수정 [chore]
- 상태: 완료
- 배경: 사용자 요청(2026-12-05) "코드 리팩토링". `pipeline.py`(LLM 제외 후에도 TTS·SadTalker·페르소나·호환 패치가 한 파일)와 `CallPage.tsx`(930줄, 영상·오디오·작업·음성 상태머신이 한 컴포넌트)가 비대하다. D21에서 기록한 알려진 한계(TRD §9)도 함께 고친다.
- 범위: (1) 백엔드를 평면 모듈로 분리 — `compat.py`(torch 호환 패치), `persona.py`(torch 무의존), `tts.py`, `avatar.py`(SadTalker), `media.py`(ffmpeg), `pipeline.py`(한 턴 오케스트레이터), 실행 명령 `python backend/server.py`는 그대로. (2) 결함 수정 — `/api/session`이 페르소나 분석 LLM 호출을 이벤트 루프에서 동기 실행(서버 전체가 수 초 멈춤) → executor로; `/media/{sid}/{file}` 형식 미검증 → 정규식 + 세션 디렉터리 내부 확인; 업로드 크기 무제한 → 사진 15MB·음성 30MB; `/api/message` 본문 검증·길이 500자; TTL이 생성 시각 기준이라 1시간 넘게 통화하면 중간에 세션이 지워짐 → 마지막 활동 기준 + 진행 중 작업 보호; WS 완료 푸시가 작업마다 1초 폴링 → SessionManager 이벤트 콜백 구동; 미사용 `jinja2` 의존성 제거. (3) 프론트 `CallPage`를 훅(`useWebAudio`·`useVoiceInput`·`useJobRunner`)과 컴포넌트(`VideoStage`·`ChatLog`·`VoicePanel`·`TextInputBar`)로 분해 — 동작(B1~B5 음성 강건화 포함)은 바꾸지 않는다.
- 문서 검토(4종):
  - PRD — 변경 예정(구현 위치 표기만): 요구사항·범위·성공 기준은 그대로다(결함 수정은 기존 FR을 지키는 쪽). FR-2·FR-11·FR-14 등의 *구현:* 표기가 파일 이동으로 바뀐다.
  - TRD — 변경 예정: §1 다이어그램, §3.2~3.4 모듈·계약(신규 모듈, 업로드 제한, WS 이벤트), §5.1/§5.4 프론트 구조, §9 알려진 한계 해소, §10 테스트, §12.2 페르소나 심볼 위치(`pipeline.py`→`persona.py`).
  - PLAN — 변경 예정: M10 항목.
  - LOG — 변경 예정: 본 항목.
- 변경 파일(예정): `backend/{compat,persona,tts,avatar,media,pipeline,session_manager,server,config}.py`, `backend/requirements.txt`, `backend/tests/test_persona.py`·`test_server.py`(신규), `frontend/src/routes/CallPage.tsx`, `frontend/src/hooks/*`(신규), `frontend/src/components/{VideoStage,ChatLog,VoicePanel,TextInputBar}.tsx`(신규), `README.md`·`AGENTS.md`(구조)
- 검증(예정): unittest(기존 12 + 페르소나 파서 + 서버 검증), `py_compile`, `npm run build`, 서버 기동 후 `/media` 경로 탈출·업로드 제한 응답 확인. 브라우저 음성 회귀(RUNBOOK §6)는 자동화 불가 — 미실행이면 그렇게 적는다.
- 재검토(②) 정정: (a) PRD를 "해당 없음"으로 적고 구현 위치는 고친다고 해 모순 → "변경 예정(구현 위치 표기만)"으로. (b) TRD §12.2가 `pipeline.py`를 가리킴 → 대상 절에 추가. (c) 서버 테스트가 `server.py`를 import하면 torch·TTS·SadTalker까지 끌려와 느리고 GPU 환경에 묶인다 → `tts.py`·`avatar.py`의 무거운 라이브러리 import를 첫 사용 시점으로 미룬다(모델 로딩은 원래 첫 사용 시라 동작 차이는 서버 기동이 빨라지는 것뿐). (d) "마지막 활동"의 정의가 없었다 → 그 세션에 대한 API·WS 접근(30초 keepalive 포함)마다 갱신, 대기·처리 중 작업이 있는 세션은 정리 대상에서 뺀다. (e) README·AGENTS에 D22에서 못 지운 "Ollama 폴백" 서술이 남아 있다 → 구조 갱신 때 함께 정정. (f) 입력 500자 제한은 서버만 막으면 사용자가 이유를 모른다 → 텍스트 입력창 `maxLength=500`도 함께.
- 재검토(②) 추가 결함(코드 정독 중 발견): (g) idle 생성이 GPU 큐가 아니라 기본 executor에서 돈다 — 다른 세션의 응답 작업과 SadTalker가 동시에 돌 수 있다(전역 소스 캐시 경합·VRAM 초과 위험) → GPU 큐로 보낸다. (h) 사진에서 얼굴을 못 찾으면 `AvatarError`가 처리되지 않아 `/api/session`이 본문 없는 500을 낸다 → 422 + 안내 문구, 만든 세션은 지운다. (i) TTS 모델을 못 불러오면 `synthesize_voice`가 None을 돌려주고도 진행해 SadTalker의 엉뚱한 오류가 나온다 → 음성 합성 실패를 바로 알린다.
- 실행 중 추가 결함(⑤ 기록): (j) 카카오톡 머리말 패턴이 `님과의`만 잡았는데 실제 PC export 첫 줄은 `"OOO 님과 카카오톡 대화"`(`assets/sample_chat.txt`)라 머리말이 하나도 걷히지 않았다 → `님과의?`(서버 `persona.py`·프론트 `chatFile.ts`). (k) 서버가 완료를 즉시 푸시하게 되면서, 즉시 실패한 작업(키 없음 등)의 `job_complete`가 `POST /api/message` 응답보다 먼저 도착해 버려지는 경합이 생긴다 → `useJobRunner`가 job_id보다 먼저 온 완료를 보관했다 매칭. (l) 작업 도중 WS가 끊겼다 재연결되면 그 사이 완료 메시지를 잃고 화면이 영원히 "응답을 준비하고 있어요"에 머문다(기존 결함) → WS 연결 중에도 5초 안전 폴링. (m) 음성 모드에서 작업 오류가 나면 마이크가 꺼진 채 멈췄다(기존 결함) → 오류 뒤에도 `voice.resume()`. (n) 그 밖의 예외는 내부 문자열(경로 등)을 `job.error`로 그대로 보냈다 → 고정 문구 + `logger.exception`. (o) `submitText`가 job_id를 받기 전 구간에는 작업 중으로 보지 않아 이중 전송 창이 있었다 → `busy`를 전송 즉시 켠다.
- 예정 대비 달라진 점: PRD는 "구현 위치 표기만" 바꿀 예정이었으나, 사용자에게 보이는 새 경계(업로드 413/400·얼굴 미검출 422·메시지 500자·5초 안전 폴링)를 FR-1·FR-2·FR-14·FR-35에 한 줄씩 적었다(요구사항 ID·범위는 불변). `/api/message`는 pydantic 대신 수동 검증으로 했다 — FastAPI 기본 422 `{detail:[…]}`는 프론트의 `{error}` 계약과 달라 사용자에게 "요청 실패 (422)"만 보인다.
- 변경 파일(실제): 신규 `backend/{compat,persona,tts,avatar,media}.py`, `backend/tests/{test_persona,test_server}.py`, `frontend/src/hooks/{useJobRunner,useVoiceInput,useWebAudio}.ts`, `frontend/src/components/{VideoStage,ChatLog,VoicePanel,TextInputBar}.tsx` / 수정 `backend/{pipeline,session_manager,server,config}.py`, `backend/requirements.txt`(jinja2 제거), `frontend/src/routes/CallPage.tsx`(914→195줄), `frontend/src/lib/chatFile.ts`, `README.md`, `AGENTS.md`, `docs/{PRD,TRD,PLAN,LOG,RUNBOOK}.md`(RUNBOOK은 D22에서 남은 "Ollama" 한 줄).
- 검증(실행·통과):
  - unittest 34건 통과(`test_llm` 12 + `test_persona` 10 + `test_server` 12, 0.17초) · `py_compile` 전 모듈 · `npm run build`(tsc 0 + vite).
  - 서버 import 1.3초·torch 미로드 확인. GPU 스모크(지연 로딩 경로): idle 1개 31초(모델 로딩 포함), TTS 31초(로딩 포함), 응답 영상 17.4초, 산출물 H.264 High yuv420p.
  - live API E2E(실제 Gemini·GPU): 경로 탈출 요청은 파일 미노출, 501자 메시지 400, 세션 생성 200·`persona_analyzed=true` 56초, WS로 `job_complete` 수신(폴링 없이) 69초(첫 TTS 로딩 포함), 응답 영상 200.
  - 이벤트 루프 블로킹 해소 실측: 세션 생성 42.7초 동안 다른 요청 84건 — 최대 34ms·중앙값 2ms.
  - 브라우저(Playwright, 텍스트 모드): 딥링크 진입 → history·idle 로드 → idle 더블 버퍼 스왑 → 전송 → "말하는 중..." 응답 영상 재생 → 종료 후 idle 복귀·전송 버튼 복구 → 통화 종료 `/` 이동, 콘솔 오류 0.
  - 미실행: 브라우저 음성 모드 회귀(RUNBOOK §6 — 마이크·Web Speech 필요, 자동화 불가). `useVoiceInput`은 상수·분기를 그대로 옮겼다.

## [2026-12-05] — D22. LLM을 Gemini 단일로 — 서버 `.env` 키 풀 + timeout/한도 시 로테이션 [feat]
- 상태: 완료
- 배경: 사용자 결정(2026-12-05) — "그냥 gemini만 쓰자. api 키 여러개 줄테니까, timeout이나 limit 발생하면 로테이션해줘." 키 4개를 받아 모두 `gemini-3.1-flash-lite`에서 200 응답을 확인했다. intelian 엔드포인트(OpenAI 호환)는 키가 거부돼(`Invalid API key`) 쓰지 않기로 했다.
- 범위: (1) Ollama 폴백과 사용자 키 입력(BYOK)을 제거하고, 서버가 `backend/.env`의 `GEMINI_API_KEYS`(gitignore) 키 풀로 Gemini를 호출한다. (2) 429·타임아웃·5xx·망 오류면 다음 키로 넘기고 그 키에 쿨다운을 건다. 인증 오류 키는 비활성화한다. (3) LangChain을 걷어내고 Gemini REST를 `requests`로 직접 호출한다 — 상태 코드를 정확히 분류해야 로테이션 판단이 서고, 핀 고정 스택에 걸리는 의존성(`langchain-core` 등)이 줄며, history의 `{}` 템플릿 오해석(TRD §4 알려진 한계)이 사라진다. (4) 현재 사용자 메시지가 프롬프트에 두 번 들어가던 결함을 같이 고친다(generate_response 계약을 다시 쓰므로).
- 문서 검토(4종):
  - PRD — 변경 예정: G1/G2, FR-4·6·7·8·20·22·23, DR-1~4, NFR-4~6, A1~A3, R1·R2·R4·R8·R9, 결정 표.
  - TRD — 변경 예정: §1 다이어그램, §2, §3.1 구성값, §3.2~3.4 계약, §4 키 풀 로테이션, §5(키 입력 제거), §8, §9.
  - PLAN — 변경 예정: M9 항목 추가.
  - LOG — 변경 예정: 본 항목.
- 변경 파일(예정): `backend/llm.py`(신규), `backend/config.py`, `backend/pipeline.py`, `backend/session_manager.py`, `backend/server.py`, `backend/requirements.txt`, `backend/.env.example`(신규), `backend/.env`(신규·gitignore), `backend/tests/test_llm.py`(신규), `frontend/src/routes/SetupPage.tsx`, `frontend/src/routes/CallPage.tsx`, `frontend/src/lib/api.ts`, `frontend/src/lib/ws.ts`, `frontend/src/App.tsx`, `frontend/src/components/KeyInput.tsx`·`lib/keyStore.ts`·`lib/config.ts`(삭제), `README.md`, `AGENTS.md`, `docs/RUNBOOK.md` §5a
- 검증(예정): 키 풀 단위 테스트(unittest, HTTP 목) + 실제 키로 live 스모크(통화 응답·페르소나 분석 JSON) + `py_compile` + `npm run build`.
- ② 재검토 정정: (a) 키는 URL 쿼리(`?key=`)가 아니라 `x-goog-api-key` 헤더로만 보낸다 — `requests` 예외 메시지에 URL이 찍혀 키가 로그·`job.error`로 새는 경로를 막는다. 로그는 키 순번(`#n`)만. (b) 엣지케이스 추가: 키 미설정이면 기동 시 경고 + 호출 시 설정 안내 오류, 모든 키 소진이면 "잠시 후 다시" 오류(페르소나 분석은 기존대로 정적 폴백), 키 풀은 GPU 워커와 요청 스레드에서 동시에 쓰이므로 락으로 보호. (c) Ollama 제거로 "완전 로컬" 선택지(DR-2)가 사라진다 — SetupPage에 전송 고지를 필수로 둔다.
- 변경 파일(실제): 예정대로 + `docs/RUNBOOK.md`(사전 준비·§5a), `docs/PRD.md`·`docs/TRD.md`(§4 전면 교체). `backend/.env`는 받은 키 4개로 생성(gitignore 확인, 키 값은 어떤 문서·로그에도 남기지 않음). 예정과 달라진 점: `jinja2` 잔존 의존성은 D11 이후 미사용이지만 범위 밖이라 D23에서 정리한다.
- 결과: `llm.py`(GeminiKeyPool·GeminiClient·classify_http_error·extract_text·build_contents), `config.py`(dotenv, `GEMINI_API_KEYS`·`GEMINI_TIMEOUT_S`·`GEMINI_KEY_COOLDOWN_S`), `pipeline.generate_response(persona, history) -> str`(메시지 중복 결함 수정)·`analyze_persona` JSON 모드, Session/Job/응답에서 `api_key`·`llm_provider`·`persona_provider` 제거, requirements에서 LangChain 4종 제거. 프론트는 `KeyInput.tsx`·`keyStore.ts`·`lib/config.ts` 삭제, provider 뱃지 제거, SetupPage 전송 고지(FR-23) 추가.
- 검증: 단위 테스트 `python -m unittest discover -s backend/tests` **12건 통과**(로테이션·쿨다운·retryDelay·인증 비활성·즉시 중단·안전 차단·파싱). live 스모크 **통과** — 실제 키로 `analyze_persona`(sample_chat, 4.2s, 11개 필드 JSON) + `generate_response`(1.1s, 페르소나 말투 응답). `py_compile` 5개 모듈 통과, `npm run build`(tsc 0 + vite) 통과. 브라우저 E2E는 D24·D25 검증에서 함께 수행 예정.

## [2026-12-05] — D21. 문서 체계 재구성 — CLAUDE.md GR 도입, LOG 신설·소급, PRD/TRD/PLAN 현재 상태화 [docs]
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
