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
