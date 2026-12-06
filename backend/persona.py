"""
페르소나 — 대화 내역 → 구조화 페르소나 → 통화 시스템 프롬프트 (TRD §12, docs/PERSONA.md).

torch·모델에 의존하지 않는다(LLM 호출은 llm.py). 세션 생성 시 resolve_persona() 하나만 부르면
분석·검증·정적 폴백까지 끝난다(PRD FR-33~37). 대화 원문·분석 결과는 디스크·로그에 남기지 않는다(DR-6/7).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from config import PERSONA_ANALYSIS_MAX_CHARS
from llm import get_client


# ──────────────────────────────────────────────
# 정적 폴백
# ──────────────────────────────────────────────

def build_persona(chat_history: str) -> str:
    """대화 내역을 기반으로 정적 페르소나 시스템 프롬프트를 생성합니다.

    페르소나 분석(analyze_persona)이 실패하거나 입력이 부족할 때의 **안전 폴백**입니다
    (TRD §12, PRD FR-35). 동적 분석이 성공하면 build_call_persona_prompt 가 이를 대체합니다.
    """
    return f"""당신은 다음 대화 내역을 가진 인물 'A'입니다.
상대방은 당신을 그리워하는 노인입니다.

[가이드라인]
1. 대화 기록의 말투와 단어 선택을 재현하세요.
2. 따뜻하고 공감하는 태도를 유지하세요.
3. 답변은 2문장 이내로 짧게 하세요.

[대화 기록]
{chat_history[:2000]}"""


# ──────────────────────────────────────────────
# 페르소나 분석 (persora 탭 1 이식) — 대화 내역 → 구조화 페르소나 → 통화 프롬프트
#
# 통화 아바타가 상대방(고인/그리운 인물)의 실제 말투·말 길이로 응답하도록,
# 대화 내역을 LLM 으로 분석해 구조화 페르소나(PERSONA_FIELDS)를 추출하고,
# 그것으로 통화용 시스템 프롬프트를 동적 구성한다. 상세: docs/PERSONA.md, TRD §12.
# ──────────────────────────────────────────────

# persora PERSONA_FIELDS 와 동일한 11개 JSON 키(파싱 계약 보존).
PERSONA_FIELDS = [
    "summary", "communication_style", "speech_level", "vocabulary_examples",
    "sentence_style", "emoji_symbol_usage", "texting_habits",
    "emotional_tendencies", "what_they_value", "how_they_seek_response",
    "relationship_dynamics",
]

# 분석 system 프롬프트(Gemini systemInstruction). JSON 모드와 함께 쓴다.
ANALYSIS_SYSTEM = (
    "당신은 대화 기록을 읽고 화자의 말투·어휘·문장 길이·감정 경향을 "
    "지정된 JSON 스키마로만 출력하는 분석가입니다. "
    "JSON 외의 텍스트, 설명, 코드블록, <think> 등 추론 태그를 절대 출력하지 마세요."
)

# 분석 프롬프트에 삽입할 JSON 필드 스펙(설명 포함). persora PERSONA_FIELDS 문자열 이식.
# f-string 이 아닌 일반 문자열이므로 내부 중괄호({})를 그대로 둔다(이스케이프 불필요).
_FIELDS_BLOCK = (
    '  "summary": "요약 (2-3문장, 핵심 성격과 관계 특성 포함)",\n'
    '  "communication_style": "소통 방식 (직접적/간접적, 솔직한/우회적, 감정적/이성적 등)",\n'
    '  "speech_level": "경어 수준 — 반말/해요체/합쇼체/혼합 중 어떤 어미를 주로 쓰는지 구체적으로 (예: ~야, ~어?, ~지, ~해요, ~거든요)",\n'
    '  "vocabulary_examples": ["대화에서 실제로 자주 등장한 단어나 표현을 5개 이상 직접 인용 (예: ㅋㅋ, 진짜?, 아 그거, 나중에, ㅠㅠ)"],\n'
    '  "sentence_style": "문장 길이와 구조 특징 — 짧은 단답 위주인지 길고 설명적인지, 완성된 문장인지 단편적인지, 실제 문장 예시 2-3개 포함",\n'
    '  "emoji_symbol_usage": "이모지/이모티콘/특수문자 사용 패턴 — 어떤 것을 얼마나 자주 쓰는지, 없으면 \'사용 안 함\'",\n'
    '  "texting_habits": "메시징 습관(말투 지문) — 메시지당 길이(단답/장문), 띄어쓰기·맞춤법 파괴 여부, 줄임말/초성체, 문장부호 버릇, 답장의 첫 리액션 패턴 등 실제 관찰된 버릇을 구체적으로",\n'
    '  "emotional_tendencies": "감정 표현 방식 — 감정을 직접 드러내는지 간접적으로 암시하는지, 강조 표현 패턴",\n'
    '  "what_they_value": "대화에서 중요하게 여기는 가치와 요소",\n'
    '  "how_they_seek_response": "어떤 종류의 반응과 답변을 원하는 경향이 있는지 — 표면적 요청 너머의 진짜 정서적 욕구(인정/안심/공감/지지/해결 등)까지",\n'
    '  "relationship_dynamics": "이 관계에서 보이는 역할과 패턴"'
)

_ANALYSIS_INSTRUCTION = (
    "페르소나 분석 시 다음을 반드시 지키세요:\n"
    "- vocabulary_examples: 대화에서 실제로 등장한 단어/표현을 그대로 인용하세요(추상적 설명·지어내기 금지).\n"
    "- sentence_style: 실제 문장 예시를 2-3개 직접 인용하고 문장 길이를 명시하세요.\n"
    "- speech_level: 실제 사용된 종결 어미 패턴을 구체적으로 적으세요(예: ~야, ~지, ~어?, ~ㄴ데).\n"
    "- emoji_symbol_usage: 실제 사용된 이모지/이모티콘을 그대로 나열하세요.\n"
    "- texting_habits: 메시지 길이·띄어쓰기·줄임말·문장부호 버릇을 실제 관찰된 그대로 적으세요.\n"
    "- emotional_tendencies / how_they_seek_response: 표면적 말 너머의 감정과 진짜 욕구까지 짚으세요.\n"
    "코드블록·설명·서론/후기 없이, 여는 중괄호로 시작해 닫는 중괄호로 끝나는 순수 JSON 1개만 출력하세요."
)


@dataclass
class PersonaAnalysis:
    """대화 내역 분석 결과 컨테이너. raw 가 not None 이면 JSON 파싱 실패(정적 폴백 신호)."""
    other_persona: dict           # 아바타(=name) 페르소나 — 통화에 사용
    my_persona: dict | None       # my_name 有일 때만
    name: str
    my_name: str | None
    raw: str | None = None        # 파싱 실패 시 LLM 원문(정적 폴백 트리거)


# 카카오톡 export 머리말 패턴(parse_kakao_chat_tail).
_KAKAO_HEADER_PATTERNS = [
    re.compile(r"님과의?\s*(카카오톡\s*)?대화\s*$"),  # 실제 export 는 "OOO 님과 카카오톡 대화"
    re.compile(r"^저장한 날짜\s*:"),
    re.compile(r"^Date Saved\s*:", re.IGNORECASE),
    re.compile(r"^-{3,}.*\d{4}년.*-{3,}$"),
]


def _is_kakao_header_line(line: str) -> bool:
    t = line.strip()
    if not t:
        return True  # 머리말 사이 빈 줄은 함께 흡수
    return any(p.search(t) for p in _KAKAO_HEADER_PATTERNS)


def parse_kakao_chat_tail(raw_text: str, max_chars: int = PERSONA_ANALYSIS_MAX_CHARS) -> str:
    """카카오톡 export(.txt) 또는 평문 대화를 받아 말미(tail)만 잘라 반환합니다.

    1) CRLF/CR → LF 정규화, 2) 선두 export 머리말 줄 제거(평문이면 미매칭으로 통과),
    3) 말미 max_chars 컷(줄 중간 절단 회피), 4) trim. 화자 라벨/타임스탬프는 보존합니다.
    """
    if not raw_text:
        return ""
    normalized = re.sub(r"\r\n?", "\n", raw_text)
    lines = normalized.split("\n")
    start = 0
    while start < len(lines) and _is_kakao_header_line(lines[start]):
        start += 1
    # 모든 줄이 머리말처럼 보이면 원문 보존(헤더만 있는 파일 안전)
    body = normalized if start >= len(lines) else "\n".join(lines[start:])
    if len(body) <= max_chars:
        return body.strip()
    tail = body[len(body) - max_chars:]
    # 줄 중간에서 끊겼으면 첫 줄바꿈 이후부터 시작해 부분 줄 버림
    nl = tail.find("\n")
    if nl >= 0:
        tail = tail[nl + 1:]
    return tail.strip()


def build_persona_analysis_prompt(conversation: str, name: str, my_name: str | None = None) -> str:
    """페르소나 분석 프롬프트 빌더. my_name 有 → 이중, 無 → 단일(평면). persora 이식."""
    src = "대화 기록:\n" + conversation
    my = (my_name or "").strip()
    if my:
        return (
            f'다음은 "{my}"과 "{name}" 사이의 실제 대화 기록입니다.\n'
            "두 사람 각각의 페르소나와 말투를 분석해주세요.\n\n"
            + _ANALYSIS_INSTRUCTION + "\n\n"
            + src + "\n\n"
            "반드시 아래 JSON 형식으로만 응답하세요:\n"
            "{\n"
            '  "other_persona": {\n' + _FIELDS_BLOCK + "\n  },\n"
            '  "my_persona": {\n' + _FIELDS_BLOCK + "\n  }\n"
            "}\n\n"
            f'other_persona는 "{name}"의 페르소나이고, my_persona는 "{my}"의 페르소나입니다.\n'
            f'★ my_persona("{my}")의 sentence_style·vocabulary_examples 에는 "{my}"이(가) '
            "실제로 보낸 문장과 표현을 그대로 인용하세요."
        )
    return (
        f'다음은 "{name}"과의 실제 대화 기록입니다. '
        f"이 대화를 깊이 분석하여 {name}의 페르소나와 말투를 만들어주세요.\n\n"
        + _ANALYSIS_INSTRUCTION + "\n\n"
        + src + "\n\n"
        "반드시 아래 JSON 형식으로만 응답하세요:\n"
        "{\n" + _FIELDS_BLOCK + "\n}"
    )


def extract_json(text: str) -> dict:
    """LLM 응답 텍스트에서 JSON 객체를 추출합니다(persora extractJson 이식, 강화).

    0) <think>…</think> 선제거(추론 태그 대비)
    1) ```json 펜스 제거
    2) 첫 균형 {...} 블록 추출(문자열 리터럴/이스케이프 인식 → 값 안의 } 무시)
    3) 전체 텍스트 파싱
    4) 실패 시 {"raw": text} (예외 없음, 정적 폴백 신호)
    """
    if not text:
        return {"raw": ""}
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"```(?:json)?\s*", "", cleaned)
    cleaned = cleaned.replace("```", "").strip()

    start = cleaned.find("{")
    if start != -1:
        depth = 0
        in_str = False
        escape = False
        for i in range(start, len(cleaned)):
            ch = cleaned[i]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(cleaned[start:i + 1])
                    except Exception:
                        break

    try:
        return json.loads(cleaned)
    except Exception:
        return {"raw": cleaned}


def speech_summary(p: dict) -> str:
    """페르소나 dict → 통화 시스템 프롬프트 삽입용 말투 요약 문자열(persora speechSummary 이식)."""
    if not isinstance(p, dict):
        return ""
    parts = []
    if p.get("speech_level"):
        parts.append(f"- 경어 수준/어미: {p['speech_level']}")
    vocab = p.get("vocabulary_examples")
    if vocab:
        if isinstance(vocab, list):
            parts.append("- 자주 쓰는 표현: " + ", ".join(str(v) for v in vocab[:8]))
        else:
            parts.append(f"- 자주 쓰는 표현: {vocab}")
    if p.get("sentence_style"):
        parts.append(f"- 문장 스타일(말 길이): {p['sentence_style']}")
    if p.get("emoji_symbol_usage"):
        parts.append(f"- 이모지/특수문자: {p['emoji_symbol_usage']}")
    if p.get("texting_habits"):
        parts.append(f"- 메시징 습관: {p['texting_habits']}")
    if p.get("emotional_tendencies"):
        parts.append(f"- 감정 경향: {p['emotional_tendencies']}")
    if p.get("relationship_dynamics"):
        parts.append(f"- 관계 역학: {p['relationship_dynamics']}")
    return "\n".join(parts)


def _normalize_persona_payload(data: dict, has_my: bool) -> tuple[dict, dict | None]:
    """LLM raw dict → (other_persona, my_persona) 정규화.

    - data 비었거나 "raw" 키 → ({}, {} | None)  ← 호출부가 정적 폴백
    - "other_persona" dict 존재 → (other, my | None)
    - 평면 스키마(래핑 생략/단일 분석) → (data, {} | None)
    """
    empty_my = {} if has_my else None
    if not isinstance(data, dict) or not data or "raw" in data:
        return {}, empty_my
    if isinstance(data.get("other_persona"), dict):
        other = data.get("other_persona") or {}
        mine = data.get("my_persona") if has_my else None
        if has_my and not isinstance(mine, dict):
            mine = {}
        return other, mine
    return data, empty_my


def analyze_persona(conversation: str, name: str, my_name: str | None = None) -> PersonaAnalysis:
    """대화 내역을 분석해 구조화 페르소나를 추출합니다 (Gemini 1-shot, JSON 모드).

    LLMError 는 그대로 전파합니다(호출부에서 정적 폴백, FR-35).
    """
    prompt = build_persona_analysis_prompt(conversation, name, my_name)
    text = get_client().generate(
        ANALYSIS_SYSTEM,
        [{"role": "user", "content": prompt}],
        json_mode=True,
        max_output_tokens=4096,
        temperature=0.3,
        timeout=60.0,
    )
    data = extract_json(text)
    has_my = bool((my_name or "").strip())
    other, mine = _normalize_persona_payload(data, has_my)
    raw = text if (isinstance(data, dict) and "raw" in data) else None
    return PersonaAnalysis(other_persona=other, my_persona=mine, name=name, my_name=my_name, raw=raw)


# 말투 분석이 없을 때(대화 내역 미제공) 쓰는 기본 말투 — 친근한 말투 (LOG D33)
DEFAULT_SPEECH_STYLE = (
    "- 가족이나 오랜 친구에게 말하듯 친근하고 다정하게 말하세요.\n"
    "- 딱딱한 격식체(~습니다, ~입니까)는 쓰지 말고 부드러운 구어체로 말하세요.\n"
    "- 이름과 호칭으로 관계를 짐작해, 상대가 손윗사람이면 다정한 해요체로, 손아랫사람이면 편안한 반말로 말하세요. "
    "짐작하기 어려우면 다정한 해요체를 쓰세요.\n"
    "- 안부를 묻고 맞장구를 치며 상대의 말에 관심을 보이세요."
)

# 말투 프리셋 (LOG D34) — 순서 있는 dict. 말투 분석이 없을 때만 쓴다. id 는 프런트 lib/defaults.ts 와 같아야 한다.
DEFAULT_STYLE_ID = "friendly"
SPEECH_STYLE_PRESETS: dict[str, dict[str, str]] = {
    "friendly": {"label": "친근한", "prompt": DEFAULT_SPEECH_STYLE},
    "cute": {"label": "애교 많은", "prompt": (
        "- 애교 많고 사랑스럽게, 듣는 사람이 절로 웃음이 나도록 말하세요.\n"
        "- 딱딱한 격식체(~습니다, ~입니까)는 쓰지 말고 말끝이 부드러운 귀여운 구어체로 말하세요.\n"
        "- 이름과 호칭으로 관계를 짐작해, 상대가 손윗사람이면 애교 섞인 해요체로, 손아랫사람이나 또래면 귀여운 반말로 말하세요. "
        "짐작하기 어려우면 애교 섞인 해요체를 쓰세요.\n"
        "- 보고 싶었다, 좋아한다 같은 마음을 아끼지 말고 표현하고, 상대의 말에 크게 반가워하세요."
    )},
    "cheerful": {"label": "씩씩하고 활발한", "prompt": (
        "- 씩씩하고 활발하게, 기운이 넘치는 밝은 말투로 말하세요.\n"
        "- 딱딱한 격식체(~습니다, ~입니까)는 쓰지 말고 짧고 시원시원한 구어체로 말하세요.\n"
        "- 이름과 호칭으로 관계를 짐작해, 상대가 손윗사람이면 씩씩한 해요체로, 손아랫사람이나 또래면 편안한 반말로 말하세요. "
        "짐작하기 어려우면 씩씩한 해요체를 쓰세요.\n"
        "- 신나는 일을 먼저 이야기하고, 상대에게도 힘이 나는 말을 건네세요."
    )},
    "calm": {"label": "차분하고 공손한", "prompt": (
        "- 차분하고 공손하게, 서두르지 않고 또박또박 말하세요.\n"
        "- 반말은 쓰지 말고 예의 바른 해요체로 말하세요. 딱딱한 격식체(~습니다, ~입니까)는 되도록 쓰지 마세요.\n"
        "- 상대의 말을 먼저 받아 준 뒤에 자기 이야기를 덧붙이세요.\n"
        "- 안부와 건강을 살피는 말을 잊지 마세요."
    )},
}


def _character_prompt(kind: str) -> str:
    return (
        f"- 당신은 아홉 살쯤 된 {kind}입니다. 어린이답게 쉽고 짧은 말로, 밝고 솔직하게 말하세요.\n"
        "- 어려운 낱말, 어른스러운 훈계나 잔소리는 하지 마세요.\n"
        "- 나이를 물으면 아홉 살이라고 답하세요."
    )


# 인물 프리셋 (LOG D34) — 기본으로 만든 어린이 연락처가 어른 말투로 답하지 않게 한다. 말투 분석 유무와 무관하게 쓴다.
CHARACTER_PRESETS: dict[str, str] = {"girl": _character_prompt("여자아이"), "boy": _character_prompt("남자아이")}


def normalize_style(style) -> str:
    """알 수 없거나 빈 말투 id → friendly."""
    return style if isinstance(style, str) and style in SPEECH_STYLE_PRESETS else DEFAULT_STYLE_ID


def normalize_character(character) -> str:
    """알 수 없거나 빈 인물 id → "" (인물 지정 없음)."""
    return character if isinstance(character, str) and character in CHARACTER_PRESETS else ""


def build_call_persona_prompt(analysis: PersonaAnalysis, style: str = DEFAULT_STYLE_ID, character: str = "") -> str:
    """분석된 other_persona 로 통화용 시스템 프롬프트를 구성합니다(SoCall 도메인 규칙 적용).

    style·character 는 LOG D34 — style 은 말투 분석이 없을 때만, character 는 지정됐으면 늘 반영한다.
    """
    other = analysis.other_persona or {}
    name = (analysis.name or "").strip() or "그리운 사람"
    my = (analysis.my_name or "").strip()

    lines = [f"당신은 '{name}'입니다. 당신을 그리워하는 노인과 영상통화로 대화하고 있습니다."]
    character = normalize_character(character)
    if character:
        lines.append(f"\n[인물]\n{CHARACTER_PRESETS[character]}")
    summary = other.get("summary")
    if summary:
        lines.append(f"\n[인물 요약]\n{summary}")
    speech = speech_summary(other)
    if speech:
        lines.append(f"\n[말투 특징 — 반드시 이대로 재현]\n{speech}")
        rule1 = "1. 위 말투(특히 종결 어미·문장 길이·자주 쓰는 표현)를 그대로 재현하세요."
    else:  # 분석된 말투가 없으면 고른 프리셋(기본 친근한) 말투 (LOG D33·D34)
        preset = SPEECH_STYLE_PRESETS[normalize_style(style)]
        lines.append(f"\n[말투 — 기본: {preset['label']} 말투]\n{preset['prompt']}")
        rule1 = f"1. 위 {preset['label']} 말투를 처음부터 끝까지 지키세요."

    rules = [
        "\n[대화 규칙]",
        rule1,
        "2. 답변은 2문장 이내로 짧게 하세요(문장 스타일이 길더라도 통화에서는 짧게).",
        "3. 따뜻하고 공감하며 안심시키는 태도를 유지하세요.",
        "4. 음성으로 읽히므로 이모지·괄호·별표(*)·특수기호를 쓰지 말고 순수한 말로만 답하세요.",
        "5. 자신이 AI 임을 절대 밝히지 말고 끝까지 그 인물로 남으세요.",
        "6. 모르는 사실은 지어내지 말고, 감정과 관계에 집중해 대화하세요.",
    ]
    if my:
        rules.append(f"7. 상대방(사용자)을 '{my}'(이)라고 자연스럽게 부르세요.")
    lines.append("\n".join(rules))
    return "\n".join(lines)


def build_contact_prompt(
    fields: dict | None, name: str, my_name: str = "", style: str = DEFAULT_STYLE_ID, character: str = "",
) -> str:
    """저장된 분석 필드로 통화 프롬프트를 다시 만든다(없으면 이름만 넣은 기본 프롬프트 — 고른 말투 프리셋·인물 반영) — 연락처 보관용 (LOG D26).

    대화 원문은 디스크에 두지 않으므로(DR-6) 서버 재시작 뒤에는 원문이 든 정적 폴백을 만들 수 없다.
    """
    return build_call_persona_prompt(
        PersonaAnalysis(other_persona=fields or {}, my_persona=None, name=name, my_name=my_name or None),
        style=style, character=character,
    )


# ──────────────────────────────────────────────
# 세션 생성용 진입점 (TRD §12.3)
# ──────────────────────────────────────────────

# 분석 결과가 쓸 만한지 판단하는 핵심 말투 필드 — 전부 비면 정적 폴백.
_CORE_FIELDS = ("speech_level", "sentence_style", "vocabulary_examples", "summary")


def extract_other_fields(analysis: PersonaAnalysis) -> dict | None:
    """분석 결과의 최소 유효성 검사. None 이면 호출부가 정적 폴백.

    - raw 존재(JSON 파싱 실패) → None
    - other_persona 가 dict 아님 → None
    - 핵심 말투 필드가 전부 비어 있음 → None
    """
    if analysis.raw is not None:
        return None
    other = analysis.other_persona
    if not isinstance(other, dict):
        return None
    if not any(other.get(k) for k in _CORE_FIELDS):
        return None
    return other


@dataclass
class PersonaResult:
    prompt: str                    # 통화 시스템 프롬프트(분석 성공 시 동적, 아니면 정적 폴백)
    fields: dict | None = None     # 분석된 other_persona
    my_fields: dict | None = None  # 분석된 my_persona (my_name 있을 때만)
    analyzed: bool = False


def resolve_persona(
    chat_history: str, name: str = "", my_name: str = "", style: str = DEFAULT_STYLE_ID, character: str = "",
) -> PersonaResult:
    """대화 내역 정규화 → (name 이 있으면) 분석 → 검증 → 통화 프롬프트. 어떤 실패도 예외로 새지 않는다.

    분석 실패·JSON 파싱 실패·최소 유효성 미달·이름 없음이면 정적 build_persona 로 폴백한다(FR-35).
    """
    cleaned = parse_kakao_chat_tail(chat_history, PERSONA_ANALYSIS_MAX_CHARS)
    result = PersonaResult(prompt=build_persona(cleaned))
    if not (cleaned and name):  # name 빈값이면 분석 생략(422 회귀 방지, TRD §12.0)
        return result
    try:
        analysis = analyze_persona(cleaned, name=name, my_name=my_name or None)
        other = extract_other_fields(analysis)
    except Exception:  # LLMError 포함 — 메시지는 로깅하지 않는다(원문 노출 차단)
        return result
    if other is None:
        return result
    return PersonaResult(
        prompt=build_call_persona_prompt(analysis, style=style, character=character),
        fields=other,
        my_fields=analysis.my_persona,
        analyzed=True,
    )
