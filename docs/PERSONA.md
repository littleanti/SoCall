# PERSONA — 대화 내역 기반 페르소나 분석 (Phase 7)

> persora "탭 1 — 페르소나" 방법론을 SoCall 서버사이드 하이브리드 LLM 위에 이식한 기능의 단일 참조 문서. 방법론·프롬프트·스키마·데이터 흐름·폴백 정책을 통합한다. 코드 계약은 TRD §12, 요구사항은 PRD §4.8, UI 는 WIREFRAMES §2 와 정합.

## 1. 목적과 도메인 매핑
통화 아바타가 대화 내역에서 추출한 **상대방(고인/그리운 인물)** 의 실제 말투·말 길이로 응답하게 한다.

| persora | SoCall | 의미 |
|---|---|---|
| `name`(분석 대상) | `name` | **아바타가 연기하는 상대방**. 통화 시스템 프롬프트의 주체(`other_persona`) |
| `my_name` | `my_name` | **노인 사용자**. 대화 화자 구분 + 아바타가 사용자를 부르는 호칭(선택) |
| 클라이언트 Gemini 직접 호출 | 서버 하이브리드(`generate_response`) | api_key 有→Gemini→Ollama 폴백, 無→Ollama |

라벨 반전 주의: persora 의 분석 대상이 SoCall 에서는 곧 아바타다. UI 안내로 "상대방 = 아바타가 흉내 낼 인물" 명시.

## 2. 데이터 스키마 (persora PERSONA_FIELDS — JSON 키 보존)
페르소나 1인분 = `dict`, 전 값 문자열이며 `vocabulary_examples` 만 `list[str]`. 누락 키는 소비 측 `.get(k,"")` 로 방어.

| 필드 | 통화 행동 영향 |
|---|---|
| `summary` | 인물 한 줄 요약(프롬프트 도입) |
| `speech_level` ★ | 종결 어미(반말/해요체/합쇼체, ~야/~지/~어?) → 아바타 말투 결정 |
| `sentence_style` ★ | 문장 길이/구조(단답 vs 설명형) → **말 길이** 가이드(2문장 규칙과 결합) |
| `vocabulary_examples` | 자주 쓰는 표현 재사용(상위 8개 노출) |
| `emotional_tendencies` | 톤(다정/무뚝뚝/장난) |
| `relationship_dynamics` | 친밀도·호명 톤 보정 |
| `emoji_symbol_usage` | 분석엔 기록, 통화 출력은 억제(TTS 미독) |
| `texting_habits`, `communication_style`, `what_they_value`, `how_they_seek_response` | 톤·맥락 보조 |

컨테이너 `PersonaAnalysis(other_persona, my_persona, name, my_name, raw, provider)` — `raw` 가 not None 이면 파싱 실패(정적 폴백 신호).

## 3. 분석 프롬프트 (`build_persona_analysis_prompt`)
- `my_name` 有 → 이중 분석, 최상위 `{ "other_persona": {…}, "my_persona": {…} }`. other=name, my=my_name. my_persona 의 vocabulary_examples·sentence_style 에는 my_name 의 실제 문장 인용 강제.
- `my_name` 無 → 단일 분석, 최상위 평면 `{ 필드들 }`(파서가 `(data, None)` 로 정규화).
- 분석 지침: vocabulary_examples=실제 표현 그대로 인용(지어내기 금지), sentence_style=실제 문장 2~3개 인용+길이 명시, speech_level=실제 어미 명시, emoji/texting=관찰된 것만.
- 약한 모델(qwen3:4b) 대비 JSON 강제 강화: 코드블록·설명·서론/후기 금지, 여는 `{` 로 시작해 닫는 `}` 로 끝나는 순수 JSON 1개만.
- f-string 내 JSON 리터럴 중괄호는 `{{ }}` 이스케이프. `conversation` 은 호출 전 `parse_kakao_chat_tail(…, PERSONA_ANALYSIS_MAX_CHARS=6000)` 로 컷.

system 프롬프트(`ANALYSIS_SYSTEM`)는 "JSON 스키마로만 출력, JSON 외 텍스트·코드블록·`<think>` 태그 금지" 를 명시하고 `generate_response` 의 `persona_prompt` 자리에 주입한다.

## 4. JSON 추출 (`extract_json`) — 검증 완료
1) `<think>…</think>` 선제거(qwen3:4b 추론 태그·내부 중괄호 회피) → 2) ```` ```json ``` ```` 펜스 제거 → 3) 첫 균형 `{…}` 블록 추출(문자열 리터럴·이스케이프 인식 → 값 안의 `}` 무시) → 4) 전체 파싱 → 5) 실패 시 `{"raw": text}`(예외 없음, 정적 폴백 신호).
검증: think블록+펜스+문자열내 `{x}` 혼입에서 정확 추출, `"has } brace"` 값 보존, garbage→`{"raw":…}` 확인.

## 5. 통화 프롬프트 빌더 (`build_call_persona_prompt`)
`other_persona` 를 SoCall 도메인에 녹인다:
- `speech_summary(other)` 주입(경어/어미·자주 쓰는 표현 vocab[:8]·문장 스타일(말 길이)·이모지·메시징 습관·감정 경향·관계 역학).
- 규칙: ① 위 말투(특히 어미·문장 길이·표현) 그대로 재현 ② 2문장 이내·TTS 친화(이모지·괄호·`*` 금지) ③ 따뜻·공감·안심 ④ my_name 있으면 자연스러운 자리에서 호명 ⑤ AI 비공개·끝까지 인물 유지 ⑥ 모르는 사실 지어내기 금지(감정·관계 집중).

정적 `build_persona` 대비: 구조화된 선분석 특징을 명시 주입 → 말투 일관성↑·프롬프트 길이↓(원문 2000자 통째 첨부 제거).

## 6. 데이터 흐름
```
SetupPage(name·my_name·chat[.txt 첨부/붙여넣기]) ──FormData──▶ POST /api/session
  └ 제출 시 parseKakaoChatTail(MAX_CHAT_CHARS=6000) 1회 정규화
server.create_session ─▶ manager.create_session(name, my_name, api_key)
  ├ source.jpg/ref_audio.wav 저장 (chat·key·name·my_name 디스크 미기록)
  ├ cleaned = parse_kakao_chat_tail(chat, 6000)        ← 서버 단일 컷(권위)
  ├ persona = build_persona(cleaned)                   ← 기본=정적 폴백
  └ if cleaned and name:
       analyze_persona ─▶ generate_response(ANALYSIS_SYSTEM, history=None, api_key)
                          (Gemini→Ollama 폴백 / 無→Ollama)  ─▶ text
       extract_json(text) ─▶ _normalize_persona_payload
       _extract_other_fields(유효성) ─▶ build_call_persona_prompt  (성공)
                                      └ 실패/raw/유효성미달 ─▶ 정적 폴백 유지
Session(persona=…, name, my_name, persona_fields, my_persona_fields,
        persona_provider, persona_analyzed)  ← 전부 in-memory
generate_idle(GPU) ─▶ 200 {session_id, persona_analyzed, persona_provider}
통화: _run_pipeline ─▶ generate_response(session.persona, …)  ← 무변경
```

## 7. 폴백 정책 (절대 세션 실패 금지)
정적 `build_persona` 로 강등하는 경우: (1) `analyze_persona` LLMError, (2) `raw` 존재(JSON 파싱 실패), (3) `other_persona` 가 dict 아님, (4) 핵심 말투 필드(speech_level·sentence_style·vocabulary_examples·summary) 전무, (5) `name` 빈값(분석 미호출). 어떤 경우든 `/api/session` 은 200 + session_id 반환. `persona_analyzed=false` 로만 구분.

## 8. 프라이버시(DR-6/7/8)
api_key·대화 원문·persona_fields·my_persona_fields·raw 는 in-memory Session 만. 디스크(source.jpg/ref_audio.wav 옆)·로그·`/api/session`·`/api/history` 응답 미기록. 관찰 로그는 `persona_analyzed`(bool)·`persona_provider`(enum)만. 에러 분류 메시지에 키·프롬프트·대화·응답 미포함.

## 9. 입력 UX
- 붙여넣기 + `.txt` 첨부 두 경로가 단일 `chatHistory` 로 수렴(탭 토글 없음 — 파일은 textarea 를 채우는 보조 수단).
- 첨부: `readAsText(utf-8)` → `parseKakaoChatTail` → textarea 채움(이후 직접 편집 가능). 붙여넣기: 제출 시 1회 정규화.
- 컷 길이 `MAX_CHAT_CHARS=6000` = 서버 `PERSONA_ANALYSIS_MAX_CHARS` 일치(이중 컷 혼란 제거).
