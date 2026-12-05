"""render.py 순수 헬퍼 테스트 — GPU·SadTalker 없이 (LOG D30)."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402
import torch  # noqa: E402

import media  # noqa: E402
import render  # noqa: E402
from render import RenderError, encoder_args, expand_frames, feather_mask, paste_rect  # noqa: E402


class FeatherMaskTests(unittest.TestCase):
    def test_shape_and_dtype(self):
        m = feather_mask(40, 60, 0.1)
        self.assertEqual(m.shape, (40, 60))
        self.assertEqual(m.dtype, np.float32)

    def test_values_stay_within_zero_and_one(self):
        m = feather_mask(33, 47, 0.2)
        self.assertGreaterEqual(float(m.min()), 0.0)
        self.assertLessEqual(float(m.max()), 1.0)

    def test_centre_is_one_and_border_is_below_centre(self):
        m = feather_mask(100, 100, 0.1)
        self.assertEqual(float(m[50, 50]), 1.0)
        self.assertLess(float(m[0, 50]), float(m[50, 50]))
        self.assertLess(float(m[50, 0]), float(m[50, 50]))
        self.assertLess(float(m[0, 0]), float(m[0, 50]))   # 모서리가 가장 옅다

    def test_symmetric_left_right_and_top_bottom(self):
        m = feather_mask(64, 80, 0.1)
        np.testing.assert_allclose(m, m[::-1, :], atol=1e-6)
        np.testing.assert_allclose(m, m[:, ::-1], atol=1e-6)

    def test_tiny_patch_does_not_crash(self):
        m = feather_mask(4, 4, 0.1)
        self.assertEqual(m.shape, (4, 4))
        self.assertTrue(np.isfinite(m).all())


class PasteRectTests(unittest.TestCase):
    # crop_info = (원본 크기, (crop_left, crop_top, crop_right, crop_bottom), (lx, ly, rx, ry))
    def info(self, clx=100, cly=50, lx=10, ly=20, rx=266, ry=276):
        return ((0, 0), (clx, cly, clx + 300, cly + 300), (lx, ly, rx, ry))

    def test_rect_inside_image_is_unclamped(self):
        rect, size, inner = paste_rect(self.info(), 800, 600)
        self.assertEqual(rect, (110, 70, 366, 326))
        self.assertEqual(size, (256, 256))
        self.assertEqual(inner, (0, 256, 0, 256))

    def test_rect_leaving_image_is_clamped_with_matching_inner_range(self):
        rect, size, inner = paste_rect(self.info(clx=-50, cly=-30), 800, 600)   # x1=-40, y1=-10
        self.assertEqual(rect, (0, 0, 216, 246))
        self.assertEqual(size, (256, 256))
        self.assertEqual(inner, (10, 256, 40, 256))
        x1, y1, x2, y2 = rect
        iy1, iy2, ix1, ix2 = inner
        self.assertEqual((y2 - y1, x2 - x1), (iy2 - iy1, ix2 - ix1))    # 붙일 자리와 조각 범위의 크기가 같다

    def test_rect_past_bottom_right_is_clamped(self):
        rect, size, inner = paste_rect(self.info(clx=600, cly=400), 800, 600)   # x:610..866, y:420..676
        self.assertEqual(rect, (610, 420, 800, 600))
        self.assertEqual(inner, (0, 180, 0, 190))

    def test_missing_rect_raises(self):
        for bad in ((0, 0), ((0, 0), None, (1, 2, 3, 4))), ((0, 0), (1, 2, 3, 4), None), ((0, 0), (1, 2, 3, 4)):
            with self.subTest(bad=bad):
                with self.assertRaises(RenderError):
                    paste_rect(bad, 800, 600)

    def test_too_small_rect_raises(self):
        with self.assertRaises(RenderError):
            paste_rect(self.info(lx=10, ly=20, rx=15, ry=276), 800, 600)

    def test_rect_mostly_outside_image_raises(self):
        for clx in (-260, -262):    # 사진 안에 남는 폭이 6px · 4px — 8px 미만
            with self.subTest(clx=clx):
                with self.assertRaises(RenderError):
                    paste_rect(self.info(clx=clx), 800, 600)


class ExpandFramesTests(unittest.TestCase):
    def frames(self, *values):
        return torch.tensor(values, dtype=torch.float32).view(-1, 1, 1, 1)

    def flat(self, t):
        return [round(float(v), 6) for v in t.flatten()]

    def test_step_one_returns_cur_unchanged(self):
        cur = self.frames(1, 2, 3)
        self.assertIs(expand_frames(self.frames(0), cur, 1), cur)
        self.assertIs(expand_frames(None, cur, 1), cur)

    def test_step_two_without_prev_gives_2b_minus_1_frames(self):
        out = expand_frames(None, self.frames(0, 2, 6), 2)
        self.assertEqual(self.flat(out), [0, 1, 2, 4, 6])

    def test_step_two_with_prev_gives_2b_frames(self):
        out = expand_frames(self.frames(-2), self.frames(0, 2, 6), 2)
        self.assertEqual(self.flat(out), [-1, 0, 1, 2, 4, 6])

    def test_single_frame_batch_without_prev_is_just_that_frame(self):
        self.assertEqual(self.flat(expand_frames(None, self.frames(5), 2)), [5])

    def test_single_frame_batch_with_prev_adds_one_midpoint(self):
        self.assertEqual(self.flat(expand_frames(self.frames(1), self.frames(5), 2)), [3, 5])

    def test_midpoints_are_exact_averages_for_image_shaped_frames(self):
        a = torch.rand(1, 3, 4, 4)
        b = torch.rand(2, 3, 4, 4)
        out = expand_frames(a, b, 2)
        self.assertEqual(tuple(out.shape), (4, 3, 4, 4))
        torch.testing.assert_close(out[0], (a[0] + b[0]) / 2)
        torch.testing.assert_close(out[1], b[0])
        torch.testing.assert_close(out[2], (b[0] + b[1]) / 2)
        torch.testing.assert_close(out[3], b[1])

    def test_chained_batches_total_exactly_twice_the_generated_frames(self):
        batches = [self.frames(1, 2, 3), self.frames(4, 5), self.frames(6, 7, 8)]
        prev, total = None, 0
        for cur in batches:
            total += expand_frames(prev, cur, 2).shape[0]
            prev = cur[-1:]
        self.assertEqual(total, 2 * 8 - 1)    # 맨 처음 프레임 앞에는 사이 프레임이 없다


class EncoderArgsTests(unittest.TestCase):
    def test_nvenc_uses_h264_nvenc_with_cq(self):
        a = encoder_args("h264_nvenc", 23)
        self.assertEqual(a[a.index("-c:v") + 1], "h264_nvenc")
        self.assertEqual(a[a.index("-cq") + 1], "23")
        self.assertIn("yuv420p", a)

    def test_default_is_libx264_veryfast_with_crf(self):
        for enc in ("libx264", "anything-else"):
            with self.subTest(enc=enc):
                a = encoder_args(enc, 28)
                self.assertEqual(a[a.index("-c:v") + 1], "libx264")
                self.assertEqual(a[a.index("-preset") + 1], "veryfast")
                self.assertEqual(a[a.index("-crf") + 1], "28")
                self.assertIn("yuv420p", a)


W, H = 64, 48          # 짝수 해상도 — 원본 사진
RECT = (8, 8, 40, 40)  # 얼굴 조각이 붙는 자리 32x32


def _fake_generate(st, anim, source, sem):
    """계수 창 (b, C, 27) 의 가운데 칸 첫 계수를 얼굴 전체 밝기로 — 진짜 생성기 없이 결정적인 프레임."""
    value = sem[:, 0, render.SEMANTIC_RADIUS].view(-1, 1, 1, 1)
    return value.expand(-1, 3, render.FACE_SIZE, render.FACE_SIZE).clone()


def _make_source() -> render.RenderSource:
    x1, y1, x2, y2 = RECT
    h, w = y2 - y1, x2 - x1
    return render.RenderSource(
        coeff=np.zeros(2, np.float32), kp_canonical=None, kp_source=None, feature_3d=None,
        frame=np.full((H, W, 3), 40, np.uint8), rect=RECT, patch_size=(h, w), inner=(0, h, 0, w),
        base=torch.zeros(1, 3, h, w), alpha=torch.ones(1, 1, h, w), delta=torch.zeros(1, 3, h, w))


@unittest.skipUnless(os.path.exists(media.get_ffmpeg_exe()), "ffmpeg 없음")
class RenderVideoTests(unittest.TestCase):
    """render_video 끝에서 끝까지 — 생성기만 가짜, ffmpeg 은 진짜(CPU)."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="socall_render_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.object(render, "_generate", side_effect=_fake_generate)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.models = {"device": "cpu", "animate_from_coeff": None}

    def coeffs(self, total):
        c = np.zeros((total, 2), np.float32)
        c[:, 0] = np.linspace(0.0, 1.0, total)
        return c

    def render(self, total, step, audio=None, out_name="out.mp4", batch_size=2):
        out = os.path.join(self.tmp, out_name)
        n = render.render_video(self.models, {}, _make_source(), self.coeffs(total), audio, out,
                                batch_size=batch_size, fp16=False, frame_step=step)
        return n, out

    def decode_raw(self, path, extra=()):
        r = subprocess.run([media.get_ffmpeg_exe(), "-v", "error", "-i", path, "-map", "0:v:0", *extra,
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-300:])
        return r.stdout

    def decode_frames(self, path):
        """영상을 raw RGB 로 풀어 (프레임 수, 프레임 크기로 나눈 나머지) 를 돌려준다."""
        raw = self.decode_raw(path)
        return len(raw) // (W * H * 3), len(raw) % (W * H * 3)

    def probe_text(self, path):
        r = subprocess.run([media.get_ffmpeg_exe(), "-hide_banner", "-i", path], capture_output=True, timeout=60)
        return r.stderr.decode("utf-8", "replace")

    def test_frame_count_and_size_match_for_each_frame_step(self):
        for step in (1, 2, 3):
            for total in (7, 8, 9):    # 간격으로 나누어떨어지지 않는 끝 프레임(꼬리) 포함
                with self.subTest(step=step, total=total):
                    n, out = self.render(total, step, out_name=f"o_{step}_{total}.mp4")
                    self.assertEqual(n, total)
                    self.assertTrue(os.path.getsize(out) > 0)
                    self.assertEqual(self.decode_frames(out), (total, 0))    # 프레임 수 일치 + 크기 W x H
                    self.assertIn(f"{W}x{H}", self.probe_text(out))

    def test_single_frame_video(self):
        n, out = self.render(1, 3)
        self.assertEqual((n, self.decode_frames(out)[0]), (1, 1))

    def test_face_patch_is_painted_and_outside_stays_original(self):
        n, out = self.render(4, 1)
        frames = np.frombuffer(self.decode_raw(out), np.uint8).reshape(-1, H, W, 3).astype(int)
        x1, y1, x2, y2 = RECT
        cy, cx = (y1 + y2) // 2, (x1 + x2) // 2
        self.assertLess(abs(int(frames[-1, 0, 0, 0]) - 40), 12)    # 바깥은 원본 색(손실 압축 허용)
        self.assertGreater(frames[-1, cy, cx].mean(), 200)         # 마지막 프레임 얼굴 = 계수 1.0 → 흰색
        self.assertLess(frames[0, cy, cx].mean(), 60)              # 첫 프레임 얼굴 = 계수 0.0 → 검정

    def test_output_has_audio_stream_when_audio_given(self):
        wav = os.path.join(self.tmp, "a.wav")
        sf.write(wav, np.zeros(16000, np.float32), 16000)    # 1초 ≥ 영상 길이
        n, out = self.render(10, 2, audio=wav)
        self.assertEqual(self.decode_frames(out)[0], 10)
        self.assertIn("Audio:", self.probe_text(out))

    def test_output_has_no_audio_stream_without_audio(self):
        n, out = self.render(5, 1)
        self.assertNotIn("Audio:", self.probe_text(out))

    def test_empty_coefficients_raise_before_starting_ffmpeg(self):
        with mock.patch.object(render.subprocess, "Popen") as popen:
            with self.assertRaises(RenderError):
                render.render_video(self.models, {}, _make_source(), np.zeros((0, 2), np.float32), None,
                                    os.path.join(self.tmp, "x.mp4"), fp16=False)
        popen.assert_not_called()

    def _assert_failure_leaves_no_process(self, out):
        procs = []
        real_popen = subprocess.Popen

        def spy(*a, **kw):
            p = real_popen(*a, **kw)
            procs.append(p)
            return p

        with mock.patch.object(render.subprocess, "Popen", side_effect=spy):
            with self.assertRaises(RenderError):
                # 프레임을 많이 써서(파이프 버퍼 초과) ffmpeg 이 먼저 죽는 경로도 지난다
                render.render_video(self.models, {}, _make_source(), self.coeffs(400), None, out,
                                    batch_size=8, fp16=False, frame_step=1)
        self.assertEqual(len(procs), 1)
        for p in procs:
            self.assertIsNotNone(p.poll(), "ffmpeg 프로세스가 아직 살아 있다")

    def test_unwritable_output_path_raises_render_error_and_leaves_no_process(self):
        self._assert_failure_leaves_no_process(os.path.join(self.tmp, "no_such_dir", "out.mp4"))

    def test_bogus_encoder_raises_render_error_and_leaves_no_process(self):
        with mock.patch.object(render, "encoder_args", return_value=["-c:v", "no_such_encoder_xyz"]):
            self._assert_failure_leaves_no_process(os.path.join(self.tmp, "fail.mp4"))


class RenderEncoderProcessTests(unittest.TestCase):
    """ffmpeg 프로세스 다루기 — stderr 는 파이프가 아니라 파일, kill 뒤에는 wait, 열린 것은 모두 닫는다."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="socall_render_")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.models = {"device": "cpu", "animate_from_coeff": None}
        self.logs = []
        real_tempfile = tempfile.TemporaryFile

        def spy_tempfile(*a, **kw):
            f = real_tempfile(*a, **kw)
            self.logs.append(f)
            return f

        patcher = mock.patch.object(render.tempfile, "TemporaryFile", side_effect=spy_tempfile)
        patcher.start()
        self.addCleanup(patcher.stop)

    def render(self, total=20, out_name="out.mp4"):
        return render.render_video(self.models, {}, _make_source(), np.zeros((total, 2), np.float32), None,
                                   os.path.join(self.tmp, out_name), batch_size=4, fp16=False, frame_step=1)

    @unittest.skipUnless(os.path.exists(media.get_ffmpeg_exe()), "ffmpeg 없음")
    def test_stderr_goes_to_a_file_and_its_tail_is_in_the_error(self):
        # 아무도 읽지 않는 stderr 파이프는 버퍼(Windows 약 4KB)가 차면 ffmpeg 을 멈춰 stdin 쓰기까지 막는다
        kwargs = []
        real_popen = subprocess.Popen

        def spy(*a, **kw):
            kwargs.append(kw)
            return real_popen(*a, **kw)

        with mock.patch.object(render, "_generate", side_effect=_fake_generate), \
                mock.patch.object(render.subprocess, "Popen", side_effect=spy):
            self.assertEqual(self.render(), 20)
            with mock.patch.object(render, "encoder_args", return_value=["-c:v", "no_such_encoder_xyz"]):
                with self.assertRaises(RenderError) as cm:
                    self.render(out_name="fail.mp4")
        self.assertEqual(len(kwargs), 2)
        for kw in kwargs:
            self.assertIsNot(kw["stderr"], subprocess.PIPE)
            self.assertTrue(hasattr(kw["stderr"], "fileno"))
        self.assertIn("no_such_encoder_xyz", str(cm.exception))          # 파일에서 읽은 ffmpeg 메시지
        self.assertTrue(all(f.closed for f in self.logs))

    def test_kill_is_followed_by_wait_and_everything_is_closed(self):
        cases = {
            "broken pipe": (dict(stdin_error=BrokenPipeError()), RenderError),   # ffmpeg 이 먼저 죽음
            "generator error": (dict(generate_error=RuntimeError("gpu")), RuntimeError),
        }
        for name, (kw, expected) in cases.items():
            with self.subTest(name):
                proc = mock.MagicMock(pid=1)
                proc.stdin.write.side_effect = kw.get("stdin_error")
                gen = mock.MagicMock(side_effect=kw.get("generate_error") or _fake_generate)
                with mock.patch.object(render, "_open_encoder", return_value=proc), \
                        mock.patch.object(render, "_generate", gen):
                    with self.assertRaises(expected):
                        self.render()
                names = [c[0] for c in proc.mock_calls]
                self.assertIn("kill", names)
                self.assertEqual(proc.wait.call_args, mock.call(timeout=10))
                self.assertLess(names.index("kill"), names.index("wait"))     # 죽인 뒤 거둔다
                proc.stdin.close.assert_called()
                self.assertTrue(self.logs[-1].closed)


if __name__ == "__main__":
    unittest.main()
