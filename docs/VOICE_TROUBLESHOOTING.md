# 음성 인식 미작동 트러블슈팅 — 말해도 텍스트가 나오지 않음

> 작성일: 2026-06-12 · 대상: Phase 6 음성 대화 모드(커밋 `28c4b91`) · 관련: TRD §11, RUNBOOK §6, PRD FR-24~28
>
> **증상**: 통화 화면에서 🎤 음성 모드로 전환해 말을 해도 라이브 자막(interim)도, 채팅 메시지(최종 인식 텍스트)도 나타나지 않는다.

## 1. 음성 입력 경로 — 어디서 끊길 수 있는가

```
[마이크 HW] → [OS 마이크 권한·기본 입력 장치(Windows 프라이버시 설정)]
   → [브라우저 origin 마이크 권한 (★보안 컨텍스트 필수)]
   → [webkitSpeechRecognition 엔진 — Chrome 은 오디오를 Google 음성 서버로 스트리밍(★온라인 필수)]
   → onresult(interim/final) → CallPage 자막 갱신 / submitText → POST /api/message
```

핵심 인식 작업은 **우리 코드가 아니라 브라우저 + 외부 음성 서비스**가 수행한다.
`speech.ts`/`CallPage` 는 시작·종료·콜백 배선만 담당하므로, 위 체인의 어느 단계가 끊겨도
`onresult` 가 오지 않고 — 사용자 눈에는 모두 똑같이 "텍스트가 안 나옴"으로 보인다.
**따라서 이 증상은 단일 버그가 아니라 복수 원인의 합집합이며, §4 트리아지로 어느 단계인지 먼저 특정해야 한다.**

## 2. 근본 원인 분석 (가능성 순)

### 원인 ① 비보안 컨텍스트 — `http://<LAN IP>:8000` 접속 (가능성 최상)

- 서버는 `FASTAPI_HOST="0.0.0.0"` 평문 HTTP 로 떠 있다(`backend/config.py`). **`http://localhost:8000` 은 보안 컨텍스트로 취급되어 정상**이지만, 휴대폰·다른 PC 에서 `http://192.168.x.x:8000` 처럼 **LAN IP 로 접속하면 비보안 컨텍스트**가 된다.
- 비보안 origin 에서 Chrome 은 마이크 접근을 원천 차단한다 → 권한 팝업조차 뜨지 않고 `SpeechRecognition` 이 즉시 `error='not-allowed'` 로 실패한다.
- 함정: `window.webkitSpeechRecognition` 생성자 자체는 비보안 컨텍스트에서도 **존재**하므로 `isSpeechSupported()` 가 true 를 반환해 🎤 토글이 보인다. 즉 "토글은 보이는데 절대 동작 안 함" 상태가 된다.
- 현재 동작: `not-allowed` → 토스트("마이크 사용이 허용되지 않았어요") 후 텍스트 모드 전환. 사용자는 *왜* 거부됐는지 알 수 없다.
- NFR-5(HTTPS 는 키 입력의 전제조건)와 정확히 같은 제약인데, 음성 모드에는 이 게이트가 없다 — 코드·문서 양쪽의 공백.

### 원인 ② Google 음성 서비스 도달 불가 — 오프라인 / 방화벽 / 비정품 Chromium

- Chrome 의 `webkitSpeechRecognition` 은 로컬에서 인식하지 않는다. **발화 오디오를 Google 음성 서버로 스트리밍**해 결과를 받는다. 따라서 다음 환경에서는 인식이 `error='network'` 로 실패한다:
  - 인터넷 미연결(오프라인) — **SoCall 의 "완전 로컬 Ollama 모드"와 정면 충돌**. LLM 은 오프라인으로 동작해도 음성 인식은 불가능하다.
  - 방화벽/프록시가 Google 도메인 차단.
  - **Google API 키가 내장되지 않은 브라우저** — 순정 Chromium 빌드, Electron, 일부 파생 브라우저는 API 가 존재해도 음성 서비스 호출이 항상 실패한다. 반드시 **정품 Google Chrome** 으로 검증해야 한다.
- 현재 동작: 매 사이클 토스트("음성 인식에 문제가 있어요: network") → `onend` → 0.4s 후 재청취 → 다시 실패… 최대 8회 토스트 스팸 후 무발화 상한으로 텍스트 폴백. 원인 안내도, 조기 중단도 없다(§3 B2).

### 원인 ③ OS 단 마이크 무음 — Windows 프라이버시 설정 / 잘못된 기본 입력 장치

- Windows 10: `설정 > 개인 정보 > 마이크` 에서 "앱에서 마이크 액세스 허용" 또는 "데스크톱 앱 허용" 이 꺼져 있으면 브라우저가 무음 스트림을 받는다. 멀티 마이크 환경(헤드셋 + 웹캠 + 가상 오디오 케이블)에서 **기본 입력 장치가 엉뚱한 장치**로 잡혀 있어도 동일.
- 이 경우 인식은 정상 시작되지만 들리는 게 없으므로 짧게 듣다가 `error='no-speech'` 로 자동 종료된다.
- 현재 동작: `no-speech` 는 **조용히 무시**되고(onSpeechError 설계) onEnd 가 재청취 → 8사이클(수십 초) 동안 펄스만 돌다가 "한동안 말씀이 없어 텍스트 모드로 바꿨어요" 토스트. **사용자가 말하고 있는데도 "말이 없다"고 안내하는 오진**이 된다(§3 B4).
- Edge 사용 시 추가 변수: Windows `설정 > 개인 정보 > 음성 명령` 의 **온라인 음성 인식** 토글이 꺼져 있으면 Edge 의 인식이 실패한다.

### 원인 ④ origin 마이크 권한 영구 차단

- 과거 이 주소에서 권한 요청을 "차단"한 적이 있으면, 이후로는 팝업 없이 즉시 `not-allowed`. 증상은 원인 ①과 동일(토스트 후 텍스트 모드 튕김).
- 확인: 주소창 자물쇠(또는 ⓘ) > 사이트 설정 > 마이크, 또는 `chrome://settings/content/microphone` 의 차단 목록.

### 원인 ⑤ 브라우저별 편차

| 브라우저 | 상태 |
|----------|------|
| Chrome (정품, 데스크톱/Android) | 정상 기대 — 기준 브라우저 |
| Edge | API 존재하나 Windows 온라인 음성 인식 설정 의존, 버전별 `language-not-supported`/network 실패 사례 |
| Brave | 음성 서비스 의도적 비활성(토글 미표시 또는 즉시 실패) |
| Firefox | 미지원 → `isSpeechSupported()=false`, 토글 숨김(정상 폴백) |
| iOS Safari | 버전별 편차 큼(RUNBOOK §6d) |

## 3. 코드 결함 — 위 원인을 가리거나 악화시키는 우리 쪽 문제

> 아래는 환경이 정상이어도 발생할 수 있거나, 환경 문제의 *진단을 방해*하는 실제 결함이다.

### B1. 낙관적 `listening=true` 가 "무성 시작 실패"를 가린다 (`speech.ts:94-103`)

```ts
start: () => {
  if (listening) return;
  try {
    recognition.start();
    listening = true;   // ← onstart 도착 전에 낙관적으로 표시
  } catch { /* InvalidStateError 삼킴 */ }
},
```

- Chrome 에는 `abort()` 직후 `start()` 를 호출하면 **예외도 던지지 않고 어떤 이벤트도 발생시키지 않는**(엔진 winding-down) 알려진 경합이 있다.
- `CallPage.startListening`(CallPage.tsx:385-392)의 stall 재시도는 `isListening()===false` 일 때만 발화하는데, 낙관적 플래그 때문에 이 경우 `isListening()===true` 가 되어 **재시도가 영원히 일어나지 않는다**. UI 는 "듣고 있어요…" + 펄스를 무한 표시하지만 마이크는 죽어 있다. 폴백 토스트도 없다(onend 가 안 오므로 무발화 카운터도 안 돈다).
- **수정**: 낙관적 설정 제거 — `listening` 은 `onstart` 에서만 true. `start()` 호출 후 onstart 워치독(예: 1초) 타이머를 두고, 미도착 시 `abort()` 후 재시도. 재시도 N회 초과 시 텍스트 모드 폴백 + 안내.

### B2. 지속 오류(network 등)에도 재청취 루프가 계속 돈다 (`CallPage.tsx:457-502`)

- `onSpeechError` 는 `not-allowed` 만 즉시 텍스트 폴백하고, `network`/`audio-capture` 는 토스트만 띄운 뒤 `onEnd` 의 재청취 판단에 위임한다. `onEnd` 는 오류 종류를 모르므로 침묵과 동일하게 취급 → **회복 불가능한 오류를 최대 8번 재시도하며 토스트를 8번 띄운다.**
- **수정**: 오류를 두 부류로 분류. 회복 불가(`network`, `audio-capture`, `language-not-supported`, `service-not-allowed`) → 즉시 루프 중단 + 텍스트 모드 전환 + **원인별 안내**("인터넷 연결이 필요해요(브라우저 음성 인식은 온라인에서만 동작)" / "마이크를 찾을 수 없어요 — 연결을 확인해 주세요"). 일시적(`no-speech`, `aborted`) → 기존 재청취 유지. 분류 결과를 ref 로 onEnd 에 전달.

### B3. 보안 컨텍스트 미검사 (`speech.ts:9-11`)

- `isSpeechSupported()` 는 생성자 존재만 본다. 원인 ①의 비보안 컨텍스트에서 동작 불가능한 토글을 노출한다.
- **수정**: `isSpeechSupported()` 에 `window.isSecureContext` 조건 추가(localhost 는 보안 컨텍스트라 개발 흐름 무영향). 비보안이라 숨길 때는 토글 자리에 1줄 안내("음성 모드는 HTTPS 또는 localhost 접속에서만 사용할 수 있어요") — 침묵 숨김은 "기능이 없어졌다"는 혼란을 만든다.

### B4. `no-speech` 무시로 "마이크 무음"과 "사용자 침묵"을 구분 못 함 (`CallPage.tsx:469-470`)

- 원인 ③(OS 가 무음 스트림을 줌)과 "사용자가 정말 말 안 함"이 코드상 동일 경로다. 사용자가 말하는데도 수십 초 후 "말씀이 없어…" 오진 안내.
- **수정(점진)**: ⓐ 무발화 3사이클째부터 자막 영역에 힌트 표시("소리가 들리지 않아요 — 마이크 연결과 Windows 마이크 권한을 확인해 주세요"). ⓑ (선택) `enableVoiceMode` 제스처 안에서 `getUserMedia` 프리플라이트 + `AnalyserNode` 로 1~2초 입력 레벨을 측정해 "마이크가 소리를 받고 있는지"를 인식 엔진과 독립적으로 판별 — 권한 프롬프트도 인식 시작 전에 명시적으로 발생시켜 UX 가 명확해진다.

### B5. `onnomatch` 미처리 (`speech.ts`)

- 발화는 감지됐지만 인식 불가일 때 `nomatch` 이벤트가 오고 `onresult` 없이 종료된다. 현재는 침묵과 동일 취급. 영향 작음 — `onnomatch` 핸들러를 추가해 "잘 알아듣지 못했어요, 다시 말씀해 주세요" 안내로 구분.

## 4. 진단 절차 — 5분 트리아지

> 관찰되는 현상으로 원인을 특정한다. 위에서 아래로 순서대로.

| # | 관찰 | 추정 원인 | 확인 / 조치 |
|---|------|-----------|-------------|
| 1 | 주소창이 `http://localhost:8000` 이 아니라 LAN IP/도메인(자물쇠 없음) | ① 비보안 컨텍스트 | localhost 로 접속해 재시도. LAN/모바일 검증이 필요하면 HTTPS(리버스 프록시, 자체 인증서) 또는 `chrome://flags/#unsafely-treat-insecure-origin-as-secure` 에 해당 origin 추가(개발 한정) |
| 2 | 토글 탭 시 권한 팝업이 안 뜨고 곧장 "마이크 사용이 허용되지 않았어요" 토스트 → 텍스트 모드 | ① 또는 ④ 권한 차단 | 자물쇠 > 사이트 설정 > 마이크 = 허용으로 변경, `chrome://settings/content/microphone` 차단 목록 확인 |
| 3 | "음성 인식에 문제가 있어요: network" 토스트(반복) | ② 음성 서비스 도달 불가 | 인터넷 연결 확인 · **정품 Google Chrome 인지** 확인(Chromium/Electron 불가) · 방화벽의 Google 차단 여부 |
| 4 | "…: audio-capture" 토스트 | ③ 입력 장치 없음 | 마이크 연결, Windows `설정 > 시스템 > 소리 > 입력` 에서 장치 선택 |
| 5 | 펄스 + "듣고 있어요…"는 표시되는데 자막이 전혀 안 뜨고, 한참 뒤 "한동안 말씀이 없어…" 토스트 | ③ OS 무음 스트림 | Windows `설정 > 개인 정보 > 마이크` 두 토글 모두 켜기 · `설정 > 시스템 > 소리 > 입력` 레벨 미터가 말할 때 움직이는지 확인(안 움직이면 기본 장치 교체) |
| 6 | 펄스 + "듣고 있어요…" 무한 지속, 폴백 토스트조차 없음 | B1 무성 시작 실패(코드 결함) | 새로고침으로 일시 회복. 근본 수정은 §5 P1 |
| 7 | 🎤 토글 자체가 없음 | ⑤ 미지원 브라우저 | 정품 Chrome 으로 재시도(Firefox/Brave 는 미지원이 정상) |
| 8 | Edge 에서만 실패 | ⑤ + Windows 음성 설정 | `설정 > 개인 정보 > 음성 명령 > 온라인 음성 인식` 켜기 |

베이스라인 교차 검증: **정품 Chrome · `http://localhost:8000` · 인터넷 연결 · OS 마이크 정상**의 4조건을 모두 만족시킨 상태에서 재시도한다. 여기서 되면 환경 문제(①~⑤), 여기서도 안 되면 코드 결함(B1) 가능성이 높다.

## 5. 수정 계획 (우선순위)

| 순위 | 항목 | 변경 위치 | 내용 |
|------|------|-----------|------|
| **P0** | 보안 컨텍스트 게이트 (B3) | `speech.ts` `isSpeechSupported`, `CallPage` 토글 영역 | `window.isSecureContext` 검사 추가, 비보안 시 토글 대신 1줄 안내 문구 |
| **P0** | 오류 분류 폴백 (B2) | `CallPage` `onSpeechError`/`onSpeechEnd` | 회복 불가 오류 즉시 중단 + 원인별 한국어 안내, 재청취는 일시 오류만 |
| **P1** | onstart 기반 listening + 워치독 (B1) | `speech.ts` `start()`, `CallPage` `startListening` | 낙관적 플래그 제거, onstart 1s 워치독, 재시도 상한 후 텍스트 폴백 |
| **P1** | 무음 힌트 (B4-ⓐ) | `CallPage` 자막 영역 | 무발화 3사이클째부터 마이크 점검 안내 표시 |
| **P2** | 마이크 프리플라이트 (B4-ⓑ) | `CallPage` `enableVoiceMode` | 제스처 내 `getUserMedia` + AnalyserNode 입력 레벨 측정으로 권한·무음을 인식 엔진과 분리 진단 |
| **P2** | `onnomatch` 처리 (B5) | `speech.ts` | "다시 말씀해 주세요" 안내 분기 |
| **P3** | 오프라인 STT 경로 | TRD §11 | ⓐ Chrome 온디바이스 음성 인식(`processLocally` 계열 — 지원 버전·한국어 가용성 조사 필요) ⓑ 방식 B 서버 Whisper(faster-whisper, GPU 직렬화 정책 재설계 동반). 오프라인(완전 로컬 Ollama) 환경에서 음성 모드를 살리는 유일한 길 |

**적용 현황 (2026-06-12)**: P0 전체(B3 보안 컨텍스트 게이트 + 비보안 시 안내 문구, B2 오류 분류 폴백 `FATAL_SPEECH_ERRORS`), P1 전체(B1 낙관적 플래그 제거 + `onStart` 콜백 + 1s 워치독·3회 재시도 상한, B4-ⓐ 무발화 3사이클 힌트), P2 중 B5 `onnomatch` 구현 완료 — `tsc`+`vite build` green. 추가로 `speech.ts` 에 트리아지용 콘솔 로그(`[SoCall][speech]` onstart/onend=debug, onerror=warn — 오류 코드만, 발화 내용 미기록)를 넣어 DevTools 콘솔에서 실패 단계를 직접 확인할 수 있다. **잔여**: B4-ⓑ getUserMedia 프리플라이트(P2), P3 오프라인 STT.

수정 후 회귀 게이트: `cd frontend && npm run build`(tsc+vite) green + RUNBOOK §6 전 항목 + 본 문서 §4 표의 1·3·5 시나리오 재현 검증.

## 6. 문서 반영 현황

- TRD §11.4 — 보안 컨텍스트·온라인 의존 제약 및 본 문서 링크 추가.
- RUNBOOK §6g — 미작동 시 트리아지 표(본 문서 §4 요약) 추가.
- PLAN Phase 6 — 6g(강건화 작업) 체크리스트 추가.
