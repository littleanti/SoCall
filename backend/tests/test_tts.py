"""tts.py 텍스트 정규화·오디오 후처리 테스트 (TTS 모델 불필요 — torch 를 import 하지 않는다) — LOG D25.

실행: .venv/Scripts/python.exe -m unittest discover -s backend/tests
"""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tts import normalize_tts_text, postprocess_tts_audio  # noqa: E402

SR = 24000


class NormalizeTextTests(unittest.TestCase):
    def test_cases(self):
        cases = {
            "밥 먹었어?ㅋㅋㅋ 😀": "밥 먹었어? 하하",
            "보고 싶다ㅠㅠ": "보고 싶다",
            "**정말** 좋아~~": "정말 좋아",
            "<think>내부 생각</think>안녕!!!": "안녕!",
            "그래 ㅎㅎ 알았어...": "그래 하하 알았어.",
            "ㄱㄱ 가자": "가자",
            "날씨 좋다 ☀️❤️ 산책 가자": "날씨 좋다 산책 가자",
            "1~2시간 걸려": "1에서 2시간 걸려",
            "3 > 2 맞지": "3 > 2 맞지",
            "> 인용한 말": "인용한 말",
            "ㅇㅇ 알았어": "응 알았어",
            "ㄴㄴ 괜찮아": "아니 괜찮아",
        }
        for src, want in cases.items():
            with self.subTest(src=src):
                self.assertEqual(normalize_tts_text(src), want)

    def test_emoji_only_falls_back_to_short_reply(self):
        self.assertEqual(normalize_tts_text("😀😀"), "네.")


class PostprocessAudioTests(unittest.TestCase):
    def setUp(self):
        t = np.arange(SR) / SR
        self.voice = (0.5 * np.sin(2 * np.pi * 200 * t)).astype(np.float32)

    def test_trims_edges_normalizes_peak_and_fades(self):
        y = np.concatenate([np.zeros(SR), self.voice * 1.8, np.zeros(SR)])  # 클리핑(>1) + 앞뒤 1초 무음
        out = postprocess_tts_audio(y, SR)
        self.assertLess(out.size, SR * 1.5)  # 3초 → 약 1초 + 여유
        self.assertAlmostEqual(float(np.max(np.abs(out))), 10 ** (-1 / 20), delta=0.01)
        self.assertLess(abs(float(out[0])), 1e-3)   # 페이드 인
        self.assertLess(abs(float(out[-1])), 1e-3)  # 페이드 아웃
        self.assertEqual(out.dtype, np.float32)

    def test_silent_input_is_safe(self):
        out = postprocess_tts_audio(np.zeros(1000, dtype=np.float32), SR)
        self.assertEqual(out.size, 1000)
        self.assertFalse(np.any(np.isnan(out)))


if __name__ == "__main__":
    unittest.main()
