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
    PersonaAnalysis, extract_json, extract_other_fields, parse_kakao_chat_tail, resolve_persona,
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


if __name__ == "__main__":
    unittest.main()
