"""avatar.animate_avatar 고속 경로 ↔ 기존 SadTalker 경로 폴백 테스트 — 모델·가중치는 전부 가짜 (LOG D30)."""

import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import avatar  # noqa: E402


class AnimateAvatarFallbackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="socall_avatar_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pic = os.path.join(self.tmp, "source.jpg")
        self.audio = os.path.join(self.tmp, "a.wav")
        self.out = os.path.join(self.tmp, "out", "response.mp4")
        self.stock_result = os.path.join(self.tmp, "stock_result.mp4")
        for name in (self.pic, self.audio, self.stock_result):
            with open(name, "wb") as f:
                f.write(b"x")
        coeff = os.path.join(self.tmp, "first.mat")
        crop = os.path.join(self.tmp, "crop.png")
        for name in (coeff, crop):
            with open(name, "wb") as f:
                f.write(b"x")

        self.preprocess = mock.MagicMock()
        self.preprocess.generate.return_value = (coeff, crop, "crop_info")
        self.animate_from_coeff = mock.MagicMock()
        self.animate_from_coeff.generate.return_value = self.stock_result
        self.models = {"preprocess": self.preprocess, "audio_to_coeff": mock.MagicMock(),
                       "animate_from_coeff": self.animate_from_coeff, "device": "cpu"}
        self.st = {"get_data": mock.MagicMock(), "get_facerender_data": mock.MagicMock(),
                   "keypoint_transformation": mock.MagicMock()}

        def fake_transcode(src, dst):   # 기존 경로의 마지막 단계 — 결과 파일을 최종 경로에 만든다
            with open(dst, "wb") as f:
                f.write(b"h264")
            return True

        self.patches = {
            "modules": mock.patch.object(avatar, "_sadtalker_modules", return_value=self.st),
            "models": mock.patch.object(avatar, "get_sadtalker_models", return_value=self.models),
            "ckpt": mock.patch.object(avatar, "SADTALKER_CHECKPOINT_DIR", self.tmp),
            "results": mock.patch.object(avatar, "SADTALKER_RESULT_DIR", os.path.join(self.tmp, "results")),
            "transcode": mock.patch.object(avatar, "transcode_to_h264", side_effect=fake_transcode),
            "source": mock.patch.object(avatar, "_render_source", return_value="SRC"),
            "coeff": mock.patch.object(avatar.render, "audio_to_coeff", return_value="COEFF"),
            "video": mock.patch.object(avatar.render, "render_video", return_value=10),
        }
        self.m = {k: p.start() for k, p in self.patches.items()}
        for p in self.patches.values():
            self.addCleanup(p.stop)
        with avatar._source_lock:   # 3DMM 캐시가 다른 테스트와 섞이지 않게
            avatar._source_cache.clear()
        self.addCleanup(avatar._source_cache.clear)

    def run_avatar(self, fast, **kw):
        with mock.patch.object(avatar, "FAST_RENDER", fast):
            return avatar.animate_avatar(self.pic, self.audio, output_path=self.out, **kw)

    def test_fast_path_success_returns_output_and_skips_stock_path(self):
        result = self.run_avatar(True)
        self.assertEqual(result, self.out)
        self.m["video"].assert_called_once()
        self.animate_from_coeff.generate.assert_not_called()
        self.st["get_data"].assert_not_called()
        self.m["transcode"].assert_not_called()

    def test_frame_step_is_passed_to_fast_path(self):
        self.run_avatar(True, frame_step=3)
        self.assertEqual(self.m["video"].call_args.kwargs["frame_step"], 3)
        self.assertEqual(self.m["video"].call_args.args[5], self.out)   # out_path

    def test_fast_render_error_falls_back_to_stock_path_and_returns_its_result(self):
        self.m["video"].side_effect = avatar.render.RenderError("ffmpeg 실패")
        with self.assertLogs("avatar", "ERROR"):
            result = self.run_avatar(True)
        self.assertEqual(result, self.out)
        self.m["video"].assert_called_once()
        self.animate_from_coeff.generate.assert_called_once()
        self.m["transcode"].assert_called_once_with(self.stock_result, self.out)
        self.assertEqual(open(self.out, "rb").read(), b"h264")          # 기존 경로의 산출물

    def test_any_exception_type_in_fast_path_falls_back(self):
        for stage, exc in (("source", RuntimeError("cuda oom")), ("coeff", ValueError("bad audio"))):
            with self.subTest(stage=stage):
                self.animate_from_coeff.generate.reset_mock()
                self.m[stage].side_effect = exc
                with self.assertLogs("avatar", "ERROR"):
                    result = self.run_avatar(True)
                self.assertEqual(result, self.out)
                self.animate_from_coeff.generate.assert_called_once()
                self.m[stage].side_effect = None

    def test_fast_path_not_attempted_when_disabled(self):
        result = self.run_avatar(False)
        self.assertEqual(result, self.out)
        for name in ("source", "coeff", "video"):
            self.m[name].assert_not_called()
        self.animate_from_coeff.generate.assert_called_once()

    def test_face_not_found_is_not_swallowed_by_fallback(self):
        self.preprocess.generate.return_value = (None, None, None)
        for fast in (True, False):
            with self.subTest(fast=fast):
                with self.assertRaises(avatar.FaceNotFoundError):
                    self.run_avatar(fast)
        self.m["video"].assert_not_called()

    def test_stock_failure_after_fast_failure_raises_avatar_error(self):
        self.m["video"].side_effect = avatar.render.RenderError("ffmpeg 실패")
        self.animate_from_coeff.generate.side_effect = RuntimeError("stock boom")
        with self.assertLogs("avatar", "ERROR"), self.assertRaises(avatar.AvatarError):
            self.run_avatar(True)

    def test_fast_path_is_skipped_when_keypoint_transformation_import_failed(self):
        """고속 경로에 필요한 import 가 안 됐으면 시도하지 않고 곧장 기본 경로로 간다(턴마다 실패 로그를 남기지 않는다)."""
        self.st["keypoint_transformation"] = None
        with self.assertNoLogs("avatar", level="ERROR"):
            result = self.run_avatar(True)
        self.assertEqual(result, self.out)
        self.m["source"].assert_not_called()
        self.m["video"].assert_not_called()
        self.animate_from_coeff.generate.assert_called_once()


class FastRenderUnavailableTests(unittest.TestCase):
    def test_reports_only_what_is_already_known_without_importing(self):
        with mock.patch.object(avatar, "_import_sadtalker", side_effect=AssertionError("import 하면 안 된다")):
            for st, expected in ((None, False), (False, True), ({"keypoint_transformation": None}, True),
                                 ({"keypoint_transformation": object()}, False)):
                with self.subTest(st=st), mock.patch.object(avatar, "_st", st):
                    self.assertIs(avatar.fast_render_unavailable(), expected)


class GenerateIdleVideosTests(unittest.TestCase):
    """generate_idle_videos — 새 방식(한 개짜리 주기 루프) ↔ 예전 방식(잡음 + 팰린드롬) 폴백. 모델은 가짜 (LOG D31)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="socall_idle_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.pic = os.path.join(self.tmp, "source.jpg")
        self.out = os.path.join(self.tmp, "contact")
        self.results = os.path.join(self.tmp, "results")
        os.makedirs(self.out)
        coeff, crop = os.path.join(self.tmp, "first.mat"), os.path.join(self.tmp, "crop.png")
        for name in (self.pic, coeff, crop):
            with open(name, "wb") as f:
                f.write(b"x")
        self.preprocess = mock.MagicMock()
        self.preprocess.generate.return_value = (coeff, crop, "crop_info")
        self.models = {"preprocess": self.preprocess, "audio_to_coeff": mock.MagicMock(),
                       "animate_from_coeff": mock.MagicMock(), "device": "cpu"}
        self.st = {"get_data": mock.MagicMock(), "keypoint_transformation": mock.MagicMock()}

        def write(path, data=b"x"):
            with open(path, "wb") as f:
                f.write(data)

        def fake_render(models, st, source, coeff, audio_path, out_path, frame_step=1):
            write(out_path, b"loop")
            return 200

        def fake_animate(source_image, wav, output_path=None):   # 예전 방식 정방향 영상
            write(output_path, b"fwd")
            return output_path

        def fake_palindrome(src, dst):
            write(dst, b"palindrome")
            return True

        self.patches = {
            "modules": mock.patch.object(avatar, "_sadtalker_modules", return_value=self.st),
            "models": mock.patch.object(avatar, "get_sadtalker_models", return_value=self.models),
            "fast": mock.patch.object(avatar, "FAST_RENDER", True),
            "results": mock.patch.object(avatar, "SADTALKER_RESULT_DIR", self.results),
            "source": mock.patch.object(avatar, "_render_source", return_value="SRC"),
            "coeff": mock.patch.object(avatar.render, "idle_coeff", return_value="COEFF"),
            "video": mock.patch.object(avatar.render, "render_video", side_effect=fake_render),
            "animate": mock.patch.object(avatar, "animate_avatar", side_effect=fake_animate),
            "palindrome": mock.patch.object(avatar, "make_palindrome_loop", side_effect=fake_palindrome),
        }
        self.m = {k: p.start() for k, p in self.patches.items()}
        for p in self.patches.values():
            self.addCleanup(p.stop)
        with avatar._source_lock:
            avatar._source_cache.clear()
        self.addCleanup(avatar._source_cache.clear)
        self.idle0 = os.path.join(self.out, "idle_0.mp4")

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()

    def test_new_method_makes_one_silent_loop_with_the_fast_path(self):
        done = []
        result = avatar.generate_idle_videos(self.pic, self.out, count=1, on_video=done.append)
        self.assertEqual(result, [self.idle0])
        self.assertEqual(self.read(self.idle0), b"loop")
        self.assertEqual(done, [1])
        args, kw = self.m["coeff"].call_args
        self.assertEqual(args[4], avatar.IDLE_DURATION_SEC)
        self.assertEqual((kw["yaw"], kw["pitch"], kw["roll"]),
                         (avatar.IDLE_SWAY_YAW, avatar.IDLE_SWAY_PITCH, avatar.IDLE_SWAY_ROLL))
        self.assertEqual(kw["frame_step"], avatar.RENDER_FRAME_STEP)   # 깜빡임을 생성 프레임에 맞추려고
        args, kw = self.m["video"].call_args
        self.assertIsNone(args[4])                                 # 음성 없음
        self.assertEqual(args[5], self.idle0)
        self.assertEqual(kw["frame_step"], avatar.RENDER_FRAME_STEP)
        self.m["animate"].assert_not_called()
        self.assertEqual(os.listdir(self.out), ["idle_0.mp4"])   # 잡음 wav·정방향 영상 없음
        self.assertEqual(os.listdir(self.results) if os.path.isdir(self.results) else [], [])   # 작업 폴더 정리

    def test_default_count_is_one(self):
        self.assertEqual(avatar.generate_idle_videos(self.pic, self.out), [self.idle0])

    def test_new_method_failure_falls_back_to_noise_palindrome_for_that_clip(self):
        for stage, exc in (("video", avatar.render.RenderError("ffmpeg 실패")), ("coeff", RuntimeError("cuda oom"))):
            with self.subTest(stage=stage):
                self.m["animate"].reset_mock()
                self.m[stage].side_effect = exc
                with self.assertLogs("avatar", "ERROR"):
                    result = avatar.generate_idle_videos(self.pic, self.out, count=1)
                self.m[stage].side_effect = None
                self.assertEqual(result, [self.idle0])
                self.assertEqual(self.read(self.idle0), b"palindrome")
                wav, fwd = self.m["animate"].call_args.args[1], self.m["animate"].call_args.kwargs["output_path"]
                self.assertEqual(os.path.basename(wav), "idle_0.wav")
                self.assertEqual(os.path.basename(fwd), "idle_0_fwd.mp4")
                self.assertFalse(os.path.exists(fwd))
                self.assertAlmostEqual(avatar.sf.info(wav).duration, avatar.LEGACY_IDLE_SEC, places=3)

    def test_no_fast_path_goes_straight_to_the_old_method_without_error_logs(self):
        for case in ("disabled", "no_keypoint_transformation"):
            with self.subTest(case=case):
                self.m["animate"].reset_mock()
                with mock.patch.object(avatar, "FAST_RENDER", case != "disabled"), \
                        mock.patch.dict(self.st, {"keypoint_transformation": None if case != "disabled" else 1}), \
                        self.assertNoLogs("avatar", level="ERROR"):
                    result = avatar.generate_idle_videos(self.pic, self.out, count=1)
                self.assertEqual(result, [self.idle0])
                self.m["animate"].assert_called_once()
                self.m["coeff"].assert_not_called()

    def test_legacy_paths_reports_clips_made_by_the_old_method_only(self):
        made = []
        avatar.generate_idle_videos(self.pic, self.out, count=1, legacy_paths=made)
        self.assertEqual(made, [])                                   # 새 방식 성공
        self.m["video"].side_effect = avatar.render.RenderError("ffmpeg 실패")
        with self.assertLogs("avatar", "ERROR"):
            avatar.generate_idle_videos(self.pic, self.out, count=1, legacy_paths=made)
        self.assertEqual(made, [self.idle0])                         # 새 방식 실패 → 폴백
        self.m["video"].side_effect = None
        with mock.patch.object(avatar, "FAST_RENDER", False):
            avatar.generate_idle_videos(self.pic, self.out, count=1, legacy_paths=made)
        self.assertEqual(made, [self.idle0, self.idle0])             # 고속 경로 꺼짐 → 예전 방식

    def test_fallback_false_raises_instead_of_using_the_old_method(self):
        self.m["video"].side_effect = avatar.render.RenderError("ffmpeg 실패")
        with self.assertRaises(avatar.render.RenderError):
            avatar.generate_idle_videos(self.pic, self.out, count=1, fallback=False)
        self.m["video"].side_effect = None
        with mock.patch.object(avatar, "FAST_RENDER", False), self.assertRaises(avatar.AvatarError):
            avatar.generate_idle_videos(self.pic, self.out, count=1, fallback=False)
        self.m["animate"].assert_not_called()

    def test_face_not_found_is_raised_without_trying_the_old_method(self):
        self.preprocess.generate.return_value = (None, None, None)
        with self.assertRaises(avatar.FaceNotFoundError):
            avatar.generate_idle_videos(self.pic, self.out, count=1)
        self.m["animate"].assert_not_called()


if __name__ == "__main__":
    unittest.main()
