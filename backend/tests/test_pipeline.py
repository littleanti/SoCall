"""pipeline.split_segments · run_turn 테스트 — LLM·TTS·SadTalker 는 모두 가짜 (LOG D30)."""

import os
import random
import sys
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pipeline  # noqa: E402
from pipeline import Segment, TurnResult, split_segments  # noqa: E402


def predicted_gaps(segments):
    """pipeline 상수의 시간 모델로 조각 사이 말 없는 틈(초)을 계산한다 — 첫 조각은 준비되자마자 재생."""
    base, per_char = pipeline.SEGMENT_AUDIO_S
    ready = end = 0.0
    gaps = []
    for k, seg in enumerate(segments):
        audio = base + per_char * len(seg)
        ready += pipeline.SEGMENT_READY_RATIO * audio
        if k:
            gaps.append(max(0.0, ready - end))
        end = max(ready, end) + audio
    return gaps


def sentence_ends(text):
    """낱말들과, 문장 끝 낱말 번호(맨 끝 포함) — 끊을 자리 판정은 pipeline._words_and_cuts 를 그대로 쓴다."""
    words, kinds = pipeline._words_and_cuts(text or "")
    return words, sorted({i for i, k in enumerate(kinds) if k == "sentence"} | {len(words)})


def word_spans(segments):
    """조각마다 (시작, 끝) 낱말 번호."""
    spans, a = [], 0
    for s in segments:
        spans.append((a, a + len(s.split())))
        a += len(s.split())
    return spans


class SplitSegmentsTests(unittest.TestCase):
    # 실제 응답 같은 예(손주에게 말하는 할머니·할아버지, 어르신을 돌보는 말투) — 모두 끊을 자리가 있고 24자보다 길다
    REPLIES = (
        "그럼요. 우리 손주 목소리 들으니까 할머니가 기운이 난다. 밥은 잘 챙겨 먹고 다니지?",
        "아이고, 우리 강아지. 오늘 학교에서 무슨 일 있었어? 할머니한테 얘기 좀 해 봐.",
        "할머니는 오늘 아침 일찍 일어나서 동네 한 바퀴 돌고 시장에도 다녀왔단다. 날씨가 많이 추워졌더라. 너도 옷 따뜻하게 입고 다녀.",
        "그래, 요즘 회사 일이 많이 바쁘다고 했지, 그래도 끼니는 거르지 말고 꼭 챙겨 먹어야 한다. 몸이 건강해야 일도 잘 되는 거야, 알았지?",
        "할아버지가 젊었을 때는 말이다 매일 새벽 다섯 시에 일어나서 논에 나가 해가 질 때까지 일을 하고 돌아와서도 너희 아버지 숙제를 봐 주곤 했단다.",
        "정말 잘했구나! 😊 할머니가 너무 자랑스럽다. ❤️ 다음에 오면 맛있는 거 해 줄게~",
        "네, 어르신. 오늘 아침 약은 드셨어요? 혈압약은 식사 후 삼십 분 뒤에 드시는 게 좋아요. 혹시 어지러우시면 바로 말씀해 주세요.",
        "어르신, 오늘은 날씨가 많이 춥다고 하니까 산책은 오후에 해가 좀 들 때 나가시는 게 좋겠어요. 나가실 때는 꼭 목도리 하시고요. 미끄러운 길은 조심하세요.",
        "허허, 그래 우리 손자 왔구나. 시험은 잘 봤니? 결과가 어떻든 할아버지는 네가 열심히 한 걸 안다. 너무 걱정하지 말거라.",
        "할머니가 김치 담가 놨어.\n다음 주에 와서 가져가렴. 엄마한테도 안부 전해 주고, 아빠한테는 술 좀 줄이라고 해라.",
        "아이고, 그랬구나. 친구랑 다퉈서 속상했겠다. 그래도 먼저 미안하다고 말하는 사람이 진짜 멋진 사람이란다. 내일 학교 가면 친구한테 먼저 웃으면서 인사해 보렴, 그러면 금방 풀릴 거야.",
        "네, 좋아요. 오늘 저녁에는 따뜻한 국이랑 생선구이를 준비해 두었어요. 드시고 나서 같이 산책 나가요.",
        "1,000원짜리 사과를 샀는데, 정말 맛있었어요. 다음에 또 사 올게요.",
    )

    def soups(self):
        """낱말을 아무렇게나 이은 글 — 이모지·기호·줄바꿈·띄어쓰기 없는 긴 낱말이 섞인다(같은 시드라 매번 같다)."""
        rng = random.Random(30)
        vocab = ["할머니가", "오늘", "아침,", "일찍", "일어나서.", "😊", "❤️", "!", "네.", "그래，", "응", "사랑해요!",
                 "가나다라마바사아자차카타파하", "1,000원", "3.5도", "…", "\n", "ok?", '"좋아요!"', "(그래요.)", "맞아요。"]
        return [" ".join(rng.choice(vocab) for _ in range(rng.randint(1, 40))) for _ in range(300)]

    # --- 성질 ---

    def test_empty_or_blank_gives_no_segments(self):
        for text in ("", "   ", "\n\n", None):
            with self.subTest(text=text):
                self.assertEqual(split_segments(text), [])

    def test_joining_segments_with_a_space_reproduces_the_text(self):
        for text in self.REPLIES + tuple(self.soups()):
            with self.subTest(text=text[:20]):
                self.assertEqual(" ".join(split_segments(text)), " ".join(text.split()))

    def test_every_segment_has_something_to_say(self):
        for text in self.REPLIES + tuple(self.soups()):
            out = split_segments(text)
            if len(out) > 1:
                with self.subTest(text=text[:20]):
                    self.assertTrue(all(pipeline._SPEAKABLE_RE.search(s) for s in out), out)

    def test_minimum_lengths_always_hold(self):
        """짧은 첫 조각은 문장 끝에서 끝나고 다음 문장까지 붙이면 첫 조각 상한을 넘을 때만 — 짧은 첫 문장을 홀로 낸다."""
        for text in self.REPLIES + tuple(self.soups()):
            out = split_segments(text)
            if len(out) > 1:
                with self.subTest(text=text[:20]):
                    self.assertTrue(all(len(s) >= pipeline.SEGMENT_MIN_CHARS for s in out[1:]), out)
                    if len(out[0]) < pipeline.SEGMENT_FIRST_MIN_CHARS:
                        words, ends = sentence_ends(text)
                        b = len(out[0].split())
                        self.assertIn(b, ends, out)
                        after_next = " ".join(words[:min(e for e in ends if e > b)])
                        self.assertGreater(len(after_next), pipeline.SEGMENT_FIRST_MAX_CHARS, out)

    def test_segment_crosses_a_sentence_end_only_when_it_ends_at_one(self):
        """조각은 문장(들)을 통째로 담거나 한 문장 안에서만 끊긴다 — 문장 끝을 넘어 다음 문장 중간에서 끝나지 않는다."""
        for text in self.REPLIES + tuple(self.soups()):
            words, ends = sentence_ends(text)
            for a, b in word_spans(split_segments(text)):
                if any(a < e < b for e in ends):
                    with self.subTest(text=text[:20], segment=" ".join(words[a:b])):
                        self.assertIn(b, ends)

    def test_upper_limits_hold_when_cut_positions_exist(self):
        for text in self.REPLIES:
            with self.subTest(text=text[:20]):
                out = split_segments(text)
                self.assertLessEqual(len(out[0]), pipeline.SEGMENT_FIRST_MAX_CHARS)
                self.assertTrue(all(len(s) <= pipeline.SEGMENT_MAX_CHARS for s in out), [len(s) for s in out])

    def test_same_text_gives_same_segments(self):
        for text in self.REPLIES + tuple(self.soups()[:50]):
            with self.subTest(text=text[:20]):
                self.assertEqual(split_segments(text), split_segments(text.encode().decode()))

    def test_does_not_shred_replies(self):
        chars = sum(len(" ".join(t.split())) for t in self.REPLIES)
        segments = sum(len(split_segments(t)) for t in self.REPLIES)
        self.assertGreaterEqual(chars / segments, 17)   # 평균 17자 이상 — 조각마다 음성 1초쯤, 끝 시각 1.22초쯤이 더 든다

    def test_predicted_gaps_stay_under_two_seconds(self):
        """옛 규칙은 같은 예에서 3~4초 틈이 났다(짧은 첫 문장 뒤 긴 조각, 2026-12-05 실측 3.7초)."""
        for text in self.REPLIES:
            with self.subTest(text=text[:20]):
                self.assertLess(max(predicted_gaps(split_segments(text)), default=0.0), 2.0)

    # --- 고정 예 (기대값은 docstring 의 비용 규칙으로 따진 것. 음성 = 1+0.125×글자수, 틈 = 1.22×음성(이 조각) − 음성(앞 조각),
    #     합 = 1.28×음성(첫 조각) + 조각마다 1.22 + 끊는 값(쉼표 0.3 · 띄어쓰기 0.6) + 2×max(0, 틈 + 끊는 값 − 1)²) ---

    def test_short_reply_is_one_segment(self):
        # 24자 이하이고, 나누면 12자 미만 조각이 생긴다(둘로 나누려면 25자 이상이어야 한다)
        for text in ("오늘 날씨가 정말 좋네요.", "지금 기온은 3.5도 정도예요.", "응. 그래 알겠어, 내가 해 볼게.",
                     "첫째 줄입니다\n둘째 줄입니다\n\n셋째 줄입니다"):
            with self.subTest(text=text):
                self.assertEqual(split_segments(text), [" ".join(text.split())])

    def test_short_first_sentence_stays_alone_when_the_next_one_does_not_fit(self):
        # "네, 좋아요."(7자)에 다음 문장(31자)을 붙이면 첫 조각 상한 24를 넘고, 그 문장 중간까지만 붙이면 문장을 넘는다 → 홀로.
        # 31자 문장은 15 | 15 (틈 1.63·0.63초, 합 7.57). 통째로면 틈 4.07초(23.72), 7 | 21 | 27 은 틈 2.55초(13.67)
        text = "네, 좋아요. 오늘 저녁에는 따뜻한 국이랑 생선구이를 준비해 두었어요. 드시고 나서 같이 산책 나가요."
        self.assertEqual(split_segments(text), [
            "네, 좋아요.", "오늘 저녁에는 따뜻한 국이랑", "생선구이를 준비해 두었어요.", "드시고 나서 같이 산책 나가요."])

    def test_first_sentence_of_min_length_stays_alone_and_whole_sentences_follow(self):
        # 12 | 17 | 15 — 틈 1.31·0.38초(합 5.84). 17자 문장은 12자 이상 둘로 못 나누고, 12 | 12 | 20 은 9.99,
        # 12 | 33 은 틈 3.75초(19.57). 옛 규칙은 12 | 33
        text = "아이고, 우리 강아지. 오늘 학교에서 무슨 일 있었어? 할머니한테 얘기 좀 해 봐."
        self.assertEqual(split_segments(text), ["아이고, 우리 강아지.", "오늘 학교에서 무슨 일 있었어?", "할머니한테 얘기 좀 해 봐."])

    def test_short_sentences_are_packed(self):
        # 26자 — 12자 이상 둘로 나누는 길은 13 | 12 하나뿐(문장 끝, 틈 0.43초)
        self.assertEqual(split_segments("그래. 잘했다. 고맙다. 사랑한다. 또 전화해."), ["그래. 잘했다. 고맙다.", "사랑한다. 또 전화해."])

    def test_newline_ends_a_sentence(self):
        # 31자라 한 조각은 첫 조각 상한 초과. 줄바꿈은 문장 끝이라 넘어서 다음 줄 중간에서 끝날 수 없다 → 15 | 15 뿐(틈 0.63초)
        self.assertEqual(split_segments("할머니가 김치를 담가 놨단다\n다음 주에 와서 꼭 가져가렴"),
                         ["할머니가 김치를 담가 놨단다", "다음 주에 와서 꼭 가져가렴"])

    def test_long_first_sentence_without_comma_is_cut_at_a_space(self):
        # 42자 — 21 | 20 (틈 0.64초, 합 6.58). 23 | 18 은 틈 0.09초지만 첫 조각이 늦어 6.78, 13 | 15 | 12 는 7.47
        text = "할머니는 오늘 아침 일찍 일어나서 동네 한 바퀴 돌고 밥도 든든히 먹었단다."
        self.assertEqual(split_segments(text), ["할머니는 오늘 아침 일찍 일어나서 동네", "한 바퀴 돌고 밥도 든든히 먹었단다."])

    def test_comma_wins_over_space(self):
        # 20 | 13 쉼표(틈 0, 합 6.0) vs 14 | 19 띄어쓰기(틈 1.37초, 7.21)
        text = "오늘은 날씨가 맑고 바람도 선선해서, 산책하기 좋은 날이에요."
        self.assertEqual(split_segments(text), ["오늘은 날씨가 맑고 바람도 선선해서,", "산책하기 좋은 날이에요."])

    def test_tail_is_packed_instead_of_left_tiny(self):
        # 옛 규칙은 "너는?"(3자)을 따로 냈다. 19 | 19 쉼표(틈 0.74초, 합 5.84) — 22 | 16·24 | 14 띄어쓰기(6.62·6.94)보다 싸다
        text = "할머니는 오늘 아침 일찍 일어나서, 동네 한 바퀴 돌고 왔단다. 너는?"
        self.assertEqual(split_segments(text), ["할머니는 오늘 아침 일찍 일어나서,", "동네 한 바퀴 돌고 왔단다. 너는?"])

    def test_sentence_end_is_not_crossed_even_if_a_long_gap_follows(self):
        # 둘째 문장(27자)은 12자 이상 둘로 못 나누고(11 | 15 · 16 | 10), 첫 문장에 그 앞부분을 붙이면 문장을 넘는다 →
        # 12 | 27 (틈 2.84초) 밖에 없다. 옛 규칙은 첫 문장을 넘어 24 | 15 로 끊었다
        text = "아이고, 우리 강아지. 할머니가 우리 손주를 생각하면 기분이 좋아진단다."
        self.assertEqual(split_segments(text), ["아이고, 우리 강아지.", "할머니가 우리 손주를 생각하면 기분이 좋아진단다."])

    def test_only_sentences_that_must_be_cut_are_cut(self):
        # 27 · 43 · 15자 문장. 첫 문장은 첫 조각 상한 24를 넘어 끊어야 하는데 12자 이상 둘은 13 | 13 뿐이고, 43자 문장은
        # 20 | 22, 마지막 문장은 통째로(틈 0.58·1.64·1.08·0초, 합 11.25). 22 + 15 를 한 조각(38자)으로 하면 틈 3.5초
        text = ("어르신도 걱정해주시니 제 마음이 다 따뜻해지네요. 저는 요즘 따뜻한 차를 자주 마시면서 감기에 걸리지 않도록 "
                "조심하고 있답니다. 어르신도 건강 잘 챙기세요.")
        self.assertEqual(split_segments(text), [
            "어르신도 걱정해주시니 제", "마음이 다 따뜻해지네요.", "저는 요즘 따뜻한 차를 자주 마시면서",
            "감기에 걸리지 않도록 조심하고 있답니다.", "어르신도 건강 잘 챙기세요."])

    def test_emoji_stays_with_its_sentence(self):
        # 20 | 20 문장 끝(틈 0.77초 → 값 0). 이모지 앞에서는 끊지 않는다
        text = "오늘 정말 잘했구나 우리 강아지! 😊 할머니가 너무너무 자랑스럽단다. ❤️"
        self.assertEqual(split_segments(text), ["오늘 정말 잘했구나 우리 강아지! 😊", "할머니가 너무너무 자랑스럽단다. ❤️"])

    def test_sentence_end_before_a_closing_quote_is_a_sentence_end(self):
        # "정말 잘했구나!"(10자)에 다음 문장(30자)을 붙이면 24자를 넘는다 → 홀로, 30자 문장은 14 | 15 (틈 1.1·0.76초, 합 6.2).
        # 통째로면 틈 3.54초(17.05). 따옴표 뒤를 문장 끝으로 못 보던 때는 18 | 22 로 문장을 넘어 중간에서 끊었다
        text = '"정말 잘했구나!" 할머니가 너무 자랑스러워서 동네방네 자랑하고 다녔단다.'
        self.assertEqual(split_segments(text), ['"정말 잘했구나!"', "할머니가 너무 자랑스러워서", "동네방네 자랑하고 다녔단다."])
        # 6 + 15 + 5자: 첫 두 문장(22자) 뒤 "고마워요."(5자)는 홀로 못 서고, 첫 문장은 다음 문장이 24자 안에 붙으니 홀로 못
        # 선다 — 허락되는 끊기가 없어 한 조각(29자). 예전에는 '"좋아요!" 그러면 내일 | 다시 …' 로 문장을 넘었다
        text = '"좋아요!" 그러면 내일 다시 이야기해요. 고마워요.'
        self.assertEqual(split_segments(text), [text])

    def test_sentence_end_before_a_closing_bracket_is_a_sentence_end(self):
        # 11 | 14 | 15 (합 6.34) — 11 | 30 은 틈 3.42초(15.97). 예전에는 19 | 22 로 괄호 뒤 문장 끝을 넘었다
        text = "(정말 다행이에요!) 할머니가 너무 자랑스러워서 동네방네 자랑하고 다녔단다."
        self.assertEqual(split_segments(text), ["(정말 다행이에요!)", "할머니가 너무 자랑스러워서", "동네방네 자랑하고 다녔단다."])

    def test_full_width_punctuation_counts_like_ascii(self):
        self.assertEqual(pipeline._words_and_cuts('좋아요、 그래요。 "네!" 응')[1], [None, "comma", "sentence", "sentence"])
        # 8 | 15 | 14 (합 6.13) — 8 | 30 은 틈 3.79초(19.4). 예전에는 20 | 18 로 "。"를 넘었다
        text = "네、 알겠어요。 오늘 저녁에는 따뜻한 국이랑 생선구이를 준비해 둘게요。"
        self.assertEqual(split_segments(text), ["네、 알겠어요。", "오늘 저녁에는 따뜻한 국이랑", "생선구이를 준비해 둘게요。"])
        # 4 | 14 | 13 | 18 (합 7.88) — 예전에는 19 | 17 | 14 로 "？"·"！"를 넘었다
        text = "정말요？ 우리 손주가 상을 받았다니 할머니는 너무 기쁘구나！ 다음에 오면 맛있는 거 해 줄게。"
        self.assertEqual(split_segments(text), [
            "정말요？", "우리 손주가 상을 받았다니", "할머니는 너무 기쁘구나！", "다음에 오면 맛있는 거 해 줄게。"])

    def test_leading_symbols_are_glued_to_the_following_words(self):
        self.assertEqual(split_segments("😊 ! 안녕하세요 반갑습니다."), ["😊 ! 안녕하세요 반갑습니다."])
        self.assertEqual(split_segments("😊 ❤️"), ["😊 ❤️"])   # 소리 낼 글자가 하나도 없으면 그대로 한 조각

    def test_overlong_word_without_any_cut_position_is_kept_whole(self):
        long = "나" * 100 + "."
        self.assertEqual(split_segments("안녕하세요 반갑습니다. " + long), ["안녕하세요 반갑습니다.", long])
        text = "가나다라마바사아자차카타파하가나다라마바사아자차카타파하."
        self.assertEqual(split_segments(text), [text])
        text2 = "네 가나다라마바사아자차카타파하가나다라마바사아자차카타파하."   # "네"는 홀로 못 선다
        self.assertEqual(split_segments(text2), [text2])


class RunTurnTests(unittest.TestCase):
    TEXT = "첫 번째 문장은 여기 있어요. 두 번째 문장도 여기 있어요."   # 16 | 16자 — 2 조각(한 조각 33자는 첫 조각 상한 24 초과)

    def setUp(self):
        self.events = []
        self.parts = split_segments(self.TEXT)
        assert len(self.parts) == 2, self.parts   # 이 클래스의 가정: 조각 2개
        self.llm = mock.patch.object(pipeline, "generate_response", return_value=self.TEXT)
        self.llm.start()
        self.addCleanup(self.llm.stop)

    def run_turn(self, **kw):
        return pipeline.run_turn(
            persona_prompt="p", history=[{"role": "user", "content": "안녕"}], ref_audio="ref.wav",
            source_image="src.jpg", out_dir=os.path.join("out"), turn_id="abcd1234",
            on_stage=lambda s, t: self.events.append(("stage", s, t)),
            on_segment=lambda seg: self.events.append(("segment", seg.index)), **kw)

    def patch_tts_video(self, tts=None, video=None):
        def default_tts(text, ref, out):
            self.events.append(("tts", os.path.basename(out)))
        def default_video(src, wav, output_path):
            self.events.append(("video", os.path.basename(output_path)))
        for name, fn in (("synthesize_voice", tts or default_tts), ("animate_avatar", video or default_video)):
            p = mock.patch.object(pipeline, name, side_effect=fn)
            p.start()
            self.addCleanup(p.stop)

    def alive_tts_threads(self):
        return [t for t in threading.enumerate() if t.name == "tts-ahead" and t.is_alive()]

    def test_happy_path_returns_all_segments_with_expected_filenames(self):
        self.patch_tts_video()
        result = self.run_turn()
        self.assertIsInstance(result, TurnResult)
        self.assertEqual(result.response_text, self.TEXT)
        self.assertEqual(result.segments, [
            Segment(0, self.parts[0], "response_abcd1234_00.wav", "response_abcd1234_00.mp4"),
            Segment(1, self.parts[1], "response_abcd1234_01.wav", "response_abcd1234_01.mp4"),
        ])

    def test_stage_callbacks_come_in_order_with_full_text_from_tts_on(self):
        self.patch_tts_video()
        self.run_turn()
        stages = [e for e in self.events if e[0] == "stage"]
        self.assertEqual(stages, [("stage", "llm", None), ("stage", "tts", self.TEXT), ("stage", "video", self.TEXT)])

    def test_video_stage_fires_once_before_first_video_and_segments_follow_their_videos(self):
        self.patch_tts_video()
        self.run_turn()
        ev = self.events
        self.assertLess(ev.index(("stage", "video", self.TEXT)), ev.index(("video", "response_abcd1234_00.mp4")))
        self.assertLess(ev.index(("video", "response_abcd1234_00.mp4")), ev.index(("segment", 0)))
        self.assertLess(ev.index(("segment", 0)), ev.index(("video", "response_abcd1234_01.mp4")))
        self.assertLess(ev.index(("video", "response_abcd1234_01.mp4")), ev.index(("segment", 1)))
        self.assertEqual([e for e in ev if e[0] == "segment"], [("segment", 0), ("segment", 1)])

    def test_files_are_written_under_out_dir(self):
        calls = []
        self.patch_tts_video(tts=lambda t, r, out: calls.append(out),
                             video=lambda s, w, output_path: calls.append((w, output_path)))
        self.run_turn()
        self.assertEqual(calls[0], os.path.join("out", "response_abcd1234_00.wav"))
        self.assertIn((os.path.join("out", "response_abcd1234_00.wav"), os.path.join("out", "response_abcd1234_00.mp4")), calls)

    def test_tts_failure_on_first_segment_raises(self):
        def boom(text, ref, out):
            raise pipeline.TTSError("음성 합성 실패")
        self.patch_tts_video(tts=boom)
        with self.assertRaises(pipeline.TTSError):
            self.run_turn()
        self.assertEqual([e for e in self.events if e[0] == "segment"], [])
        self.assertEqual(self.alive_tts_threads(), [])

    def test_video_failure_on_first_segment_raises(self):
        def boom(src, wav, output_path):
            raise pipeline.AvatarError("영상 실패")
        self.patch_tts_video(video=boom)
        with self.assertRaises(pipeline.AvatarError):
            self.run_turn()

    def test_video_failure_on_second_segment_returns_partial_result_and_logs_error(self):
        def flaky(src, wav, output_path):
            if output_path.endswith("_01.mp4"):
                raise pipeline.AvatarError("두 번째 실패")
        self.patch_tts_video(video=flaky)
        with self.assertLogs("pipeline", "ERROR") as logs:
            result = self.run_turn()
        self.assertEqual([s.index for s in result.segments], [0])
        self.assertEqual(result.response_text, self.parts[0])
        self.assertIn("1/2", logs.output[0])
        self.assertEqual([e for e in self.events if e[0] == "segment"], [("segment", 0)])
        self.assertEqual(self.alive_tts_threads(), [])

    def test_tts_failure_on_second_segment_returns_partial_result(self):
        def flaky(text, ref, out):
            if out.endswith("_01.wav"):
                raise pipeline.TTSError("두 번째 음성 실패")
        self.patch_tts_video(tts=flaky)
        with self.assertLogs("pipeline", "ERROR"):
            result = self.run_turn()
        self.assertEqual([s.index for s in result.segments], [0])
        self.assertEqual(result.response_text, self.parts[0])

    def test_should_stop_after_first_segment_skips_the_rest(self):
        self.patch_tts_video()
        result = self.run_turn(should_stop=lambda: any(e[0] == "segment" for e in self.events))
        self.assertEqual([s.index for s in result.segments], [0])
        self.assertEqual(result.response_text, self.parts[0])
        self.assertNotIn(("video", "response_abcd1234_01.mp4"), self.events)
        self.assertEqual(self.alive_tts_threads(), [])

    def test_should_stop_from_the_start_returns_no_segments(self):
        self.patch_tts_video()
        result = self.run_turn(should_stop=lambda: True)
        self.assertEqual(result.segments, [])
        self.assertEqual([e for e in self.events if e[0] == "video"], [])
        self.assertEqual(self.alive_tts_threads(), [])

    def test_producer_thread_is_joined_after_normal_finish(self):
        self.patch_tts_video()
        self.run_turn()
        self.assertEqual(self.alive_tts_threads(), [])

    def test_producer_does_not_run_far_ahead_of_video(self):
        """영상이 느려도 앞서 만드는 음성은 TTS_AHEAD 개까지만(큐 상한) — 무한정 쌓이지 않는다."""
        text = ". ".join(f"{n}번째 문장은 이렇게 깁니다 정말로 그렇습니다" for n in range(1, 15)) + "."
        long_parts = split_segments(text)
        done_tts = []
        release = threading.Event()
        in_video = threading.Event()

        def tts(t, r, out):
            done_tts.append(out)

        def video(s, w, output_path):
            in_video.set()
            release.wait(5)

        self.llm.stop()
        self.addCleanup(self.llm.start)
        with mock.patch.object(pipeline, "generate_response", return_value=text):
            self.patch_tts_video(tts=tts, video=video)
            t = threading.Thread(target=lambda: self.run_turn())
            t.start()
            self.assertTrue(in_video.wait(5))
            threading.Event().wait(0.5)
            ahead = len(done_tts)
            release.set()
            t.join(10)
        self.assertGreater(len(long_parts), pipeline.TTS_AHEAD + 2)
        self.assertLessEqual(ahead, pipeline.TTS_AHEAD + 2)   # 영상 중 1 + 큐 TTS_AHEAD + 대기 중 1

    def run_turn_in_thread(self, **kw):
        """run_turn 을 별 스레드에서 돌려 (끝났나, 결과, 예외) — 멈춤(교착)을 시간 초과로 잡는다."""
        out = {}

        def target():
            try:
                out["result"] = self.run_turn(**kw)
            except BaseException as e:   # noqa: B902 — 무엇이 올라오는지 그대로 본다
                out["error"] = e

        t = threading.Thread(target=target)
        t.start()
        t.join(10)
        return not t.is_alive(), out.get("result"), out.get("error")

    def test_non_exception_from_tts_thread_is_wrapped_so_callers_catch_it(self):
        """TTS 스레드의 SystemExit 등은 RuntimeError 로 감싸 올린다 — 호출부의 except Exception 에 걸려야 작업이 끝난다."""
        def tts(text, ref, out):
            raise SystemExit(3)
        self.patch_tts_video(tts=tts)
        finished, _, err = self.run_turn_in_thread()
        self.assertTrue(finished, "run_turn hung")
        self.assertIsInstance(err, RuntimeError)
        self.assertIsInstance(err.__cause__, SystemExit)
        self.assertEqual(self.alive_tts_threads(), [])

    def test_video_failure_with_many_parts_stops_the_blocked_producer_thread(self):
        """큐가 차서 막혀 있던 TTS 스레드도 첫 영상 실패 뒤 끝난다(스레드 누수 없음) — 남은 조각 음성은 만들지 않는다."""
        text = ". ".join(f"{n}번째 문장은 이렇게 깁니다 정말로 그렇습니다" for n in range(1, 9)) + "."
        parts = split_segments(text)
        done_tts = []
        blocked = threading.Event()

        def tts(t, r, out):
            done_tts.append(out)
            if len(done_tts) >= pipeline.TTS_AHEAD + 2:   # 영상 중 1 + 큐 TTS_AHEAD + 이것 → 다음 offer 에서 막힌다
                blocked.set()

        def video(s, w, output_path):
            blocked.wait(5)
            threading.Event().wait(0.3)
            raise pipeline.AvatarError("영상 실패")

        self.llm.stop()
        self.addCleanup(self.llm.start)
        with mock.patch.object(pipeline, "generate_response", return_value=text):
            self.patch_tts_video(tts=tts, video=video)
            finished, _, err = self.run_turn_in_thread()
        self.assertGreater(len(parts), pipeline.TTS_AHEAD + 2)
        self.assertTrue(finished, "run_turn hung")
        self.assertIsInstance(err, pipeline.AvatarError)
        self.assertEqual(self.alive_tts_threads(), [])
        self.assertEqual(len(done_tts), pipeline.TTS_AHEAD + 2)

    def test_should_stop_before_start_skips_llm_and_tts(self):
        """큐에서 기다리는 동안 끊긴 턴은 LLM·TTS 를 돌리지 않는다."""
        self.patch_tts_video()
        result = self.run_turn(should_stop=lambda: True)
        self.assertEqual(result.segments, [])
        pipeline.generate_response.assert_not_called()
        self.assertEqual([e for e in self.events if e[0] in ("tts", "video", "stage")], [])

    def test_stop_while_waiting_for_first_audio_ends_without_hanging(self):
        """LLM 뒤 첫 음성 전에 끊기면 TTS 스레드는 끝 표시만 보내고, 기다리던 소비 쪽도 끝난다."""
        self.patch_tts_video()
        stopped = lambda: ("stage", "tts", self.TEXT) in self.events   # noqa: E731
        finished, result, err = self.run_turn_in_thread(should_stop=stopped)
        self.assertTrue(finished, "run_turn hung")
        self.assertIsNone(err)
        self.assertEqual(result.segments, [])
        self.assertEqual([e for e in self.events if e[0] in ("tts", "video")], [])
        self.assertEqual(self.alive_tts_threads(), [])

    def test_stop_after_every_segment_was_delivered_keeps_the_full_turn(self):
        self.patch_tts_video()
        result = self.run_turn(should_stop=lambda: len([e for e in self.events if e[0] == "segment"]) == len(self.parts))
        self.assertEqual([s.index for s in result.segments], list(range(len(self.parts))))
        self.assertEqual(result.response_text, self.TEXT)


if __name__ == "__main__":
    unittest.main()
