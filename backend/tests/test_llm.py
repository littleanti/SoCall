"""llm.py 키 풀 로테이션·응답 해석 단위 테스트 (네트워크 없음).

실행: .venv/Scripts/python.exe -m unittest discover -s backend/tests
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import requests  # noqa: E402

import llm  # noqa: E402
from llm import GeminiClient, GeminiKeyPool, LLMError, build_contents, extract_text  # noqa: E402


class FakeResp:
    def __init__(self, status, payload):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


def ok(text="안녕"):
    return FakeResp(200, {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]})


class FakeHttp:
    """키별로 미리 정한 응답(또는 예외)을 돌려주고, 어떤 키로 호출됐는지 기록한다."""

    def __init__(self, plan):
        self.plan = plan          # {key: [resp|exception, ...]}
        self.calls = []

    def post(self, url, json, timeout, headers):
        key = headers["x-goog-api-key"]
        assert "key=" not in url, "키가 URL 에 들어가면 안 된다"
        self.calls.append(key)
        item = self.plan[key].pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def make(plan, keys=("k1", "k2", "k3"), clock=None):
    pool = GeminiKeyPool(list(keys), cooldown_s=60, clock=clock or Clock())
    http = FakeHttp(plan)
    return GeminiClient(pool, model="m", session=http), pool, http


MSG = [{"role": "user", "content": "안녕하세요"}]


class RotationTests(unittest.TestCase):
    def test_success_sticks_to_current_key(self):
        c, _, http = make({"k1": [ok("a"), ok("b")]})
        self.assertEqual(c.generate("sys", MSG), "a")
        self.assertEqual(c.generate("sys", MSG), "b")
        self.assertEqual(http.calls, ["k1", "k1"])

    def test_rate_limit_rotates_and_cools_down(self):
        clock = Clock()
        rl = FakeResp(429, {"error": {"status": "RESOURCE_EXHAUSTED", "details": [{"retryDelay": "90s"}]}})
        c, pool, http = make({"k1": [rl], "k2": [ok("from k2"), ok("again")]}, clock=clock)
        self.assertEqual(c.generate("sys", MSG), "from k2")
        # 다음 요청은 성공한 k2 를 계속 쓴다(k1 은 90s 쿨다운).
        self.assertEqual(c.generate("sys", MSG), "again")
        self.assertEqual(http.calls, ["k1", "k2", "k2"])
        k1 = pool._states[0]
        self.assertAlmostEqual(k1.cooldown_until, clock.t + 90)

    def test_timeout_and_server_error_rotate(self):
        c, _, http = make({
            "k1": [requests.Timeout()],
            "k2": [FakeResp(503, {"error": {"status": "UNAVAILABLE"}})],
            "k3": [ok("k3")],
        })
        self.assertEqual(c.generate("sys", MSG), "k3")
        self.assertEqual(http.calls, ["k1", "k2", "k3"])

    def test_invalid_key_is_disabled(self):
        bad = FakeResp(400, {"error": {"status": "INVALID_ARGUMENT", "message": "API key not valid.",
                                       "details": [{"reason": "API_KEY_INVALID"}]}})
        c, pool, http = make({"k1": [bad], "k2": [ok("x"), ok("y")]})
        c.generate("sys", MSG)
        self.assertTrue(pool._states[0].disabled)
        c.generate("sys", MSG)
        self.assertEqual(http.calls, ["k1", "k2", "k2"])

    def test_all_keys_exhausted_raises_friendly_error(self):
        rl = lambda: FakeResp(429, {"error": {}})  # noqa: E731
        c, _, _ = make({"k1": [rl()], "k2": [rl()], "k3": [rl()]})
        with self.assertRaises(LLMError) as cm:
            c.generate("sys", MSG)
        self.assertIn("잠시 후", str(cm.exception))
        self.assertNotIn("k1", str(cm.exception))

    def test_cooling_keys_are_tried_last(self):
        clock = Clock()
        pool = GeminiKeyPool(["k1", "k2"], cooldown_s=60, clock=clock)
        pool.report_failure(pool._states[0], "rate_limit")
        order = [s.key for s in pool.candidates()]
        self.assertEqual(order, ["k2", "k1"])
        clock.t += 61
        pool.report_success(pool._states[0])
        self.assertEqual([s.key for s in pool.candidates()], ["k1", "k2"])

    def test_bad_request_does_not_rotate(self):
        c, _, http = make({"k1": [FakeResp(400, {"error": {"status": "INVALID_ARGUMENT", "message": "bad"}})]})
        with self.assertRaises(LLMError):
            c.generate("sys", MSG)
        self.assertEqual(http.calls, ["k1"])

    def test_safety_block_does_not_rotate(self):
        blocked = FakeResp(200, {"promptFeedback": {"blockReason": "SAFETY"}})
        c, _, http = make({"k1": [blocked]})
        with self.assertRaises(LLMError):
            c.generate("sys", MSG)
        self.assertEqual(http.calls, ["k1"])

    def test_no_keys(self):
        c = GeminiClient(GeminiKeyPool([]), model="m", session=FakeHttp({}))
        with self.assertRaises(LLMError) as cm:
            c.generate("sys", MSG)
        self.assertIn("GEMINI_API_KEYS", str(cm.exception))


class ParsingTests(unittest.TestCase):
    def test_extract_text_skips_thought_and_think_tags(self):
        payload = {"candidates": [{"content": {"parts": [
            {"text": "생각 중", "thought": True},
            {"text": "<think>x</think>반가워요"},
        ]}}]}
        self.assertEqual(extract_text(payload), "반가워요")

    def test_build_contents_merges_and_maps_roles(self):
        contents = build_contents([
            {"role": "assistant", "content": "앞선 인사"},     # 선행 model 턴은 버린다
            {"role": "user", "content": "첫 말"},
            {"role": "user", "content": "또 말"},               # 연속 user 병합
            {"role": "assistant", "content": "답"},
            {"role": "user", "content": "{중괄호} 그대로"},      # 템플릿 해석 없음
        ])
        self.assertEqual([c["role"] for c in contents], ["user", "model", "user"])
        self.assertEqual(contents[0]["parts"][0]["text"], "첫 말\n또 말")
        self.assertEqual(contents[2]["parts"][0]["text"], "{중괄호} 그대로")

    def test_retry_delay_parse(self):
        a = llm.classify_http_error(429, {"error": {"details": [{"@type": "x"}, {"retryDelay": "1.5s"}]}})
        self.assertEqual((a.kind, a.retry_after), ("rate_limit", 1.5))


if __name__ == "__main__":
    unittest.main()
