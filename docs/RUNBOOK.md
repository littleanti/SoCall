# SoCall — Live 테스트 런북 (Phase 5)

> 작성일: 2026-06-09 · Phase 0~5 정적 검증(빌드/컴파일/키 비유출/통합) 완료 후, **실제 실행 검증(5a/5b/5c)** 을 위한 수동 절차.
>
> 정적 검증 상태: ✅ frontend `npm run build`(tsc 0 + vite) green · ✅ backend `py_compile` OK · ✅ Gemini 키 비유출(no-leak) · ✅ REST/WS 프론트↔백엔드 계약 일관. 아래 항목은 GPU + Ollama + 실제 Gemini 키 + 브라우저가 필요해 코드만으로는 검증 불가하다.

## 사전 준비

1. **PyTorch(CUDA) 설치** (저장소 루트):
   ```
   pip install torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu128
   ```
2. **백엔드 의존성**:
   ```
   .venv/Scripts/python.exe -m pip install -r backend/requirements.txt
   ```
   → `langchain-google-genai==4.2.4`, `langchain-core==1.4.1` 핀이 그대로 설치되는지 확인.
3. **Ollama(폴백 LLM)**:
   ```
   ollama pull qwen3:4b      # config.py OLLAMA_MODEL
   ollama list               # 설치 확인, 서버 기동 확인
   ```
4. **SadTalker / TTS**: SadTalker clone + checkpoints, Coqui TTS 설치(기존 요구사항).

## 빌드 & 기동

5. **프론트엔드 빌드**:
   ```
   cd frontend && npm install && npm run build      # dist/ 에 index.html + assets/ 생성
   ```
6. **백엔드 기동** (저장소 루트):
   ```
   .venv/Scripts/python.exe backend/server.py        # uvicorn, 기본 :8000
   ```
   → 시작 로그에 **키가 출력되지 않는지** 함께 점검(5e 회귀 가드).
7. 브라우저로 `http://localhost:8000` 접속 → SetupPage에서 사진/목소리 wav/대화내역 업로드.
   - (개발 모드 검증: 별도 터미널 `cd frontend && npm run dev` + Vite 프록시.)

## 5a — LLM 4경로 검증

| 경로 | 절차 | 기대 |
|------|------|------|
| ① 키 정상 | KeyInput에 유효 Gemini 키 → 세션 생성·전송 | 응답 생성, provider 뱃지 `gemini` |
| ② 키 미입력 | 키 없이 새 세션·전송 | Ollama(qwen3:4b) 응답, 뱃지 `ollama` |
| ③ 잘못된 키 | 틀린 키 입력·전송 | Gemini auth 실패 → **Ollama 폴백** 응답, 뱃지 `ollama`, **에러/응답/로그 어디에도 키 문자열 없음** |
| ④ 네트워크 차단 | 유효 키 + Gemini 도메인 차단(방화벽/hosts)·전송 | timeout/network 분류 → **Ollama 폴백** 응답 |

> 참고: 분류기(`_classify_llm_error`)는 폴백 게이팅에 쓰이지 않고 **모든 Gemini 실패가 Ollama로 폴백**되므로, 4경로 모두 응답이 끊기지 않아야 한다(① 제외 ②③④는 ollama).

## 5b — 모바일 자동재생 / 오디오

8. 모바일 단말 또는 브라우저 모바일 에뮬레이션으로 통화 화면 진입.
   - 응답 영상이 **muted 자동재생**되는지.
   - 모바일 자동재생 정책상 **첫 사용자 제스처(전송 버튼) 이후 오디오가 언락**되어 들리는지(AudioContext는 전송 핸들러 내 동기 unlock).

## 5c — 딥링크 & WS 중복 없음

9. 주소창에 `/call/:sessionId` 직접 입력 + F5 새로고침 → index.html 정상 서빙 + 세션 복구(이력 표시).
10. DevTools 네트워크(WS) 탭에서 `/ws/{sid}` 연결이 **1개만** 유지되는지(StrictMode 이중 마운트·재연결에도 소켓/keepalive ping 미누적 — `ws.ts` idempotent `open()`).
    - 응답 완료 시 WS `job_complete` 페이로드에 `llm_provider`만 있고 **키는 없는지** 확인.

## 회귀 가드 (저위험, 권고)

11. 향후 예외 로깅 추가 시 `traceback.format_exc()` / `str(e.__cause__)` 사용 금지 — `build_gemini_llm`이 `raise ... from e`로 원본 예외를 체인하므로 langchain 내부 예외에 키가 담길 수 있음. 현재 코드엔 해당 경로 없음.

---

## 6 — 음성 대화 모드 (Phase 6)

> 사전 준비: 위 1~7단계(백엔드 기동 + 브라우저 접속)가 완료된 상태에서 수행. 마이크가 연결된 데스크톱 또는 Android Chrome 권장(iOS Safari 편차는 별도 항목 참조).

### 6a — 마이크 권한 및 음성 인식 기동

| 절차 | 기대 결과 |
|------|-----------|
| 통화 화면 진입 후 마이크/음성 모드 토글 버튼 탭 | 브라우저 마이크 권한 요청 팝업 표시 |
| 권한 허용 | 마이크 펄스(시각화) 표시, "듣고 있어요" 등 안내 문구 노출 |
| 한국어로 발화 | `webkitSpeechRecognition`(lang `ko-KR`) interim 자막이 실시간 갱신됨 |
| 발화 종료(묵음 감지) | 최종 인식 텍스트가 자동 제출되어 `POST /api/message` 전송 → WAITING 상태 전환 |

### 6b — 턴테이킹(자동 제출 및 재청취)

| 절차 | 기대 결과 |
|------|-----------|
| 발화 → 자동 제출 → 응답 영상 재생 완료 | 마이크가 자동으로 재기동되어 다음 발화 대기(LISTENING 복귀) |
| 응답 영상 재생 중에 말을 걸어도 | 마이크가 비활성(half-duplex) — 재생 중엔 인식 불가(에코·피드백 방지) |
| 응답 종료 후 | 마이크 자동 재기동 확인 |

### 6c — 하프 듀플렉스 (에코/피드백 없음)

12. 응답 영상 재생 시작 직후 마이크 아이콘/펄스가 비활성화되는지 확인.
13. 응답 음성이 스피커로 출력되는 동안 인식 결과가 채팅창에 올라오지 않는지 확인(에코 루프 없음).
14. 재생 완료(video `ended` 이벤트) 후 마이크가 다시 활성화되는지 확인.

### 6d — 미지원 브라우저 폴백

| 브라우저 | 기대 |
|----------|------|
| `isSpeechSupported()` = false (예: Firefox, 일부 iOS Safari) | 음성 토글 버튼 비활성 또는 미표시, 텍스트 입력창으로 자동 폴백 |
| 마이크 권한 거부 | 에러 콜백 → 텍스트 모드로 전환, 강제 종료 없음 |

> **iOS Safari 주의사항**: `webkitSpeechRecognition` 지원은 버전마다 편차가 크며 `getUserMedia` 정책이 다를 수 있음. 실제 iPhone에서 반드시 별도 검증 필요. 미지원 감지 시 텍스트 모드 폴백이 동작하는지 우선 확인.

### 6e — 프라이버시 고지

15. 음성 인식은 브라우저 엔진(Chrome 음성 서버 등)을 경유하므로 발화 오디오가 외부로 전송될 수 있음. 고령 사용자 대상 서비스 특성상 UI에 해당 안내 문구가 표시되는지 확인.

### 6f — 회귀 가드

16. 음성 모드 사용 후 텍스트 모드로 전환해도 기존 채팅 전송(`/api/message`)이 정상 동작하는지 확인(음성 코드가 텍스트 경로를 간섭하지 않음).
17. DevTools 네트워크 탭에서 `/api/message` 요청 페이로드에 마이크 오디오 바이너리가 아닌 **텍스트 문자열**만 전송되는지 확인(백엔드 무변경 확인).

### 6g — 음성 인식 미작동 시 트리아지

> 말을 해도 자막/채팅이 나오지 않으면 **`docs/VOICE_TROUBLESHOOTING.md`** 의 심층 분석·수정 계획 참조. 요약 트리아지:

| 관찰 | 1차 추정 | 즉시 확인 |
|------|----------|-----------|
| 주소가 `http://<LAN IP>:8000`(자물쇠 없음) | 비보안 컨텍스트 — 마이크 원천 차단 | `http://localhost:8000` 으로 재시도 (HTTPS 또는 localhost 만 마이크 허용) |
| 권한 팝업 없이 "마이크 사용이 허용되지 않았어요" | origin 권한 차단 | 자물쇠 > 사이트 설정 > 마이크 = 허용 |
| "음성 인식에 문제가 있어요: network" 반복 | Google 음성 서비스 도달 불가 | 인터넷 연결 · **정품 Chrome 인지**(Chromium/Electron 불가) · 방화벽 |
| 펄스만 돌다가 "한동안 말씀이 없어…" | OS 가 무음 스트림 전달 | Windows 설정 > 개인 정보 > 마이크 / 시스템 > 소리 > 입력 레벨 확인 |
| "듣고 있어요" 무한 지속(폴백도 없음) | 무성 시작 실패(코드 결함 B1) | 새로고침 후 재시도, 수정 계획 P1 |

베이스라인: **정품 Chrome + localhost + 온라인 + OS 마이크 정상** 4조건에서 재검증 — 여기서 되면 환경 문제, 안 되면 코드 결함.
