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


if __name__ == "__main__":
    unittest.main()
