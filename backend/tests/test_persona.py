"""persona.py 파서·폴백 단위 테스트 (네트워크·torch 없음).

실행: .venv/Scripts/python.exe -m unittest discover -s backend/tests
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import persona  # noqa: E402
from llm import LLMError  # noqa: E402
from persona import (  # noqa: E402
    CHARACTER_PRESETS, DEFAULT_SPEECH_STYLE, SPEECH_STYLE_PRESETS, PersonaAnalysis, build_contact_prompt, build_persona, extract_json, extract_other_fields, parse_kakao_chat_tail, resolve_persona,
)


class KakaoTailTests(unittest.TestCase):
    def test_strips_export_header_and_normalizes_newlines(self):
        # 실제 PC export 머리말(assets/sample_chat.txt)은 "OOO 님과 카카오톡 대화" — "님과의" 만 잡던 결함(D23).
        for first in ("엄마 님과 카카오톡 대화", "엄마님과의 카카오톡 대화"):
            raw = first + "\r\n저장한 날짜 : 2024-01-01\r\n\r\n[엄마] 밥 먹었니\r\n[나] 응"
            with self.subTest(first=first):
                self.assertEqual(parse_kakao_chat_tail(raw), "[엄마] 밥 먹었니\n[나] 응")

    def test_tail_cut_drops_partial_first_line(self):
        raw = "\n".join(f"줄{i:03d} 내용" for i in range(100))
        out = parse_kakao_chat_tail(raw, max_chars=50)
        self.assertLessEqual(len(out), 50)
        self.assertTrue(out.startswith("줄"))           # 줄 중간에서 시작하지 않는다
        self.assertTrue(out.endswith("줄099 내용"))      # 말미는 보존

    def test_plain_text_and_empty(self):
        self.assertEqual(parse_kakao_chat_tail("  그냥 대화  "), "그냥 대화")
        self.assertEqual(parse_kakao_chat_tail(""), "")


class ExtractJsonTests(unittest.TestCase):
    def test_fenced_json_with_think_and_brace_in_string(self):
        text = '<think>고민</think>```json\n{"summary": "괄호 } 포함", "n": 1}\n```'
        self.assertEqual(extract_json(text), {"summary": "괄호 } 포함", "n": 1})

    def test_unparseable_returns_raw(self):
        self.assertIn("raw", extract_json("JSON 아님"))


def _analysis(other, raw=None, my=None):
    return PersonaAnalysis(other_persona=other, my_persona=my, name="엄마", my_name=None, raw=raw)


class ResolvePersonaTests(unittest.TestCase):
    def test_extract_other_fields_rules(self):
        self.assertIsNone(extract_other_fields(_analysis({}, raw="x")))
        self.assertIsNone(extract_other_fields(_analysis({"what_they_value": "가족"})))
        ok = {"speech_level": "반말"}
        self.assertEqual(extract_other_fields(_analysis(ok)), ok)

    def test_no_name_skips_analysis(self):
        with mock.patch.object(persona, "analyze_persona") as analyze:
            r = resolve_persona("[엄마] 밥 먹었니", name="")
        analyze.assert_not_called()
        self.assertFalse(r.analyzed)
        self.assertIn("밥 먹었니", r.prompt)          # 정적 폴백 프롬프트

    def test_success_builds_dynamic_prompt(self):
        other = {"speech_level": "~니? 반말", "summary": "다정한 엄마"}
        with mock.patch.object(persona, "analyze_persona", return_value=_analysis(other)):
            r = resolve_persona("[엄마] 밥 먹었니", name="엄마")
        self.assertTrue(r.analyzed)
        self.assertEqual(r.fields, other)
        self.assertIn("당신은 '엄마'입니다", r.prompt)

    def test_llm_error_falls_back(self):
        with mock.patch.object(persona, "analyze_persona", side_effect=LLMError("x")):
            r = resolve_persona("[엄마] 밥 먹었니", name="엄마")
        self.assertFalse(r.analyzed)
        self.assertIsNone(r.fields)

    def test_unexpected_error_falls_back(self):
        with mock.patch.object(persona, "analyze_persona", side_effect=RuntimeError("boom")):
            r = resolve_persona("[엄마] 밥 먹었니", name="엄마")
        self.assertFalse(r.analyzed)


class DefaultSpeechStyleTests(unittest.TestCase):
    HEADER = "[말투 — 기본: 친근한 말투]"
    OLD_HEADER = "[말투 특징 — 반드시 이대로 재현]"
    NEW_RULE1 = "1. 위 친근한 말투를 처음부터 끝까지 지키세요."
    OLD_RULE1 = "1. 위 말투(특히 종결 어미·문장 길이·자주 쓰는 표현)를 그대로 재현하세요."

    def test_no_fields_gets_default_friendly_style(self):
        p = build_contact_prompt(None, "손주", "할머니")
        self.assertIn(self.HEADER, p)
        for line in DEFAULT_SPEECH_STYLE.splitlines():
            self.assertIn(line, p)
        self.assertIn(self.NEW_RULE1, p)
        self.assertNotIn(self.OLD_RULE1, p)
        self.assertNotIn(self.OLD_HEADER, p)
        self.assertIn("'할머니'", p)

    def test_speech_fields_keep_old_prompt(self):
        p = build_contact_prompt({"speech_level": "반말(~야, ~지)"}, "엄마", "")
        self.assertIn(self.OLD_HEADER, p)
        self.assertIn("- 경어 수준/어미: 반말(~야, ~지)", p)
        self.assertIn(self.OLD_RULE1, p)
        self.assertNotIn(self.HEADER, p)
        self.assertNotIn(self.NEW_RULE1, p)
        self.assertNotIn(DEFAULT_SPEECH_STYLE, p)

    def test_analysed_persona_prompt_is_unchanged(self):
        # 말투 정보가 있으면 D33 이전(HEAD)과 글자 하나까지 같아야 한다 — 전체 문자열 고정
        fields = {
            "summary": "다정한 엄마", "speech_level": "반말(~야, ~지)",
            "vocabulary_examples": ["밥 먹었니", "아이고"], "sentence_style": "짧은 단문",
        }
        expected = """당신은 '엄마'입니다. 당신을 그리워하는 노인과 영상통화로 대화하고 있습니다.

[인물 요약]
다정한 엄마

[말투 특징 — 반드시 이대로 재현]
- 경어 수준/어미: 반말(~야, ~지)
- 자주 쓰는 표현: 밥 먹었니, 아이고
- 문장 스타일(말 길이): 짧은 단문

[대화 규칙]
1. 위 말투(특히 종결 어미·문장 길이·자주 쓰는 표현)를 그대로 재현하세요.
2. 답변은 2문장 이내로 짧게 하세요(문장 스타일이 길더라도 통화에서는 짧게).
3. 따뜻하고 공감하며 안심시키는 태도를 유지하세요.
4. 음성으로 읽히므로 이모지·괄호·별표(*)·특수기호를 쓰지 말고 순수한 말로만 답하세요.
5. 자신이 AI 임을 절대 밝히지 말고 끝까지 그 인물로 남으세요.
6. 모르는 사실은 지어내지 말고, 감정과 관계에 집중해 대화하세요.
7. 상대방(사용자)을 '철수'(이)라고 자연스럽게 부르세요."""
        self.assertEqual(build_contact_prompt(fields, "엄마", "철수"), expected)

    def test_summary_only_still_gets_default_style(self):
        # summary 는 말투 요약(speech_summary)에 들어가지 않는다 → 말투 정보가 없으므로 기본 말투를 쓴다
        p = build_contact_prompt({"summary": "다정한 할머니"}, "할머니", "")
        self.assertIn("[인물 요약]\n다정한 할머니", p)
        self.assertIn(self.HEADER, p)
        self.assertIn(self.NEW_RULE1, p)
        self.assertNotIn(self.OLD_HEADER, p)

    def test_static_fallback_has_no_default_block(self):
        p = build_persona("[엄마] 밥 먹었니")
        self.assertNotIn(self.HEADER, p)
        self.assertNotIn(DEFAULT_SPEECH_STYLE, p)
        self.assertIn("1. 대화 기록의 말투와 단어 선택을 재현하세요.", p)


class StylePresetTests(unittest.TestCase):
    def test_presets_are_ordered_with_friendly_first(self):
        self.assertEqual(list(SPEECH_STYLE_PRESETS), ["friendly", "cute", "cheerful", "calm"])
        self.assertEqual(SPEECH_STYLE_PRESETS["friendly"]["prompt"], DEFAULT_SPEECH_STYLE)
        self.assertEqual([p["label"] for p in SPEECH_STYLE_PRESETS.values()],
                         ["친근한", "애교 많은", "씩씩하고 활발한", "차분하고 공손한"])

    def test_each_preset_block_and_rule1(self):
        for sid, preset in SPEECH_STYLE_PRESETS.items():
            with self.subTest(style=sid):
                p = build_contact_prompt(None, "손주", "할머니", style=sid)
                self.assertIn(f"[말투 — 기본: {preset['label']} 말투]", p)
                for line in preset["prompt"].splitlines():
                    self.assertIn(line, p)
                self.assertIn(f"1. 위 {preset['label']} 말투를 처음부터 끝까지 지키세요.", p)
                self.assertIn("'할머니'", p)
                for other, op in SPEECH_STYLE_PRESETS.items():
                    if other != sid:
                        self.assertNotIn(f"[말투 — 기본: {op['label']} 말투]", p)

    def test_unknown_or_empty_style_is_friendly(self):
        want = build_contact_prompt(None, "손주", "할머니")
        for bad in ("", "nope", None, 3):
            with self.subTest(style=bad):
                self.assertEqual(build_contact_prompt(None, "손주", "할머니", style=bad), want)
                self.assertEqual(persona.normalize_style(bad), "friendly")

    def test_speech_summary_ignores_style(self):
        fields = {"speech_level": "반말(~야, ~지)"}
        base = build_contact_prompt(fields, "엄마", "철수")
        for sid in SPEECH_STYLE_PRESETS:
            with self.subTest(style=sid):
                self.assertEqual(build_contact_prompt(fields, "엄마", "철수", style=sid), base)

    def test_summary_only_uses_chosen_style(self):
        p = build_contact_prompt({"summary": "다정한 할머니"}, "할머니", "", style="calm")
        self.assertIn("[말투 — 기본: 차분하고 공손한 말투]", p)
        self.assertIn("[인물 요약]", p)


class CharacterPresetTests(unittest.TestCase):
    BLOCK = "[인물]"

    def test_character_block_for_girl_and_boy(self):
        for cid, kind in (("girl", "여자아이"), ("boy", "남자아이")):
            with self.subTest(character=cid):
                p = build_contact_prompt(None, "지우", "할머니", character=cid)
                self.assertIn(self.BLOCK, p)
                self.assertIn(f"- 당신은 아홉 살쯤 된 {kind}입니다. 어린이답게 쉽고 짧은 말로, 밝고 솔직하게 말하세요.", p)
                self.assertIn("- 어려운 낱말, 어른스러운 훈계나 잔소리는 하지 마세요.", p)
                self.assertIn("- 나이를 물으면 아홉 살이라고 답하세요.", p)
                self.assertEqual(p.count(CHARACTER_PRESETS[cid]), 1)
                # 정체 문장 바로 뒤, 말투 블록 앞
                self.assertLess(p.index("당신은 '지우'입니다"), p.index(self.BLOCK))
                self.assertLess(p.index(self.BLOCK), p.index("[말투 — 기본:"))

    def test_no_or_unknown_character_adds_nothing(self):
        want = build_contact_prompt(None, "지우", "할머니")
        for bad in ("", "robot", None):
            with self.subTest(character=bad):
                p = build_contact_prompt(None, "지우", "할머니", character=bad)
                self.assertEqual(p, want)
                self.assertNotIn(self.BLOCK, p)
                self.assertEqual(persona.normalize_character(bad), "")

    def test_character_combined_with_analysed_fields(self):
        fields = {"summary": "다정한 엄마", "speech_level": "반말(~야, ~지)"}
        p = build_contact_prompt(fields, "엄마", "철수", style="cute", character="girl")
        self.assertIn(self.BLOCK, p)
        self.assertIn("[말투 특징 — 반드시 이대로 재현]", p)
        self.assertLess(p.index(self.BLOCK), p.index("[인물 요약]"))
        self.assertNotIn("[말투 — 기본:", p)
        self.assertIn("1. 위 말투(특히 종결 어미·문장 길이·자주 쓰는 표현)를 그대로 재현하세요.", p)

    def test_resolve_persona_passes_style_and_character(self):
        other = {"summary": "다정한 엄마"}   # 말투 필드 없음 → 프리셋이 쓰인다
        with mock.patch.object(persona, "analyze_persona", return_value=_analysis(other)):
            r = resolve_persona("[엄마] 밥 먹었니", name="엄마", style="cheerful", character="boy")
        self.assertTrue(r.analyzed)
        self.assertIn("[말투 — 기본: 씩씩하고 활발한 말투]", r.prompt)
        self.assertIn("남자아이", r.prompt)


if __name__ == "__main__":
    unittest.main()
