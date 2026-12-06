"""media.py 입력 정규화·무음 검출·팰린드롬 루프 테스트 (GPU 불필요, ffmpeg 은 imageio-ffmpeg 번들) — LOG D25.

실행: .venv/Scripts/python.exe -m unittest discover -s backend/tests
"""

import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import media  # noqa: E402
from media import MediaInputError  # noqa: E402

SR = 22050


def tone(seconds, sr=SR, freq=220.0, amp=0.3):
    t = np.arange(int(seconds * sr)) / sr
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def silence(seconds, sr=SR):
    return np.zeros(int(seconds * sr), dtype=np.float32)


def wav_bytes(y, sr=SR):
    buf = io.BytesIO()
    sf.write(buf, y, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def png_bytes(size, mode="RGB", exif_orientation=None):
    img = Image.new(mode, size, (200, 100, 50, 0) if mode == "RGBA" else (200, 100, 50))
    buf = io.BytesIO()
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        img.save(buf, "JPEG", exif=exif.tobytes())
    else:
        img.save(buf, "PNG")
    return buf.getvalue()


class TempCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="socall_media_")
        self.addCleanup(shutil.rmtree, self.tmp, True)


class SourceImageTests(TempCase):
    def test_large_odd_image_is_downscaled_to_even_jpeg(self):
        dst = os.path.join(self.tmp, "source.jpg")
        w, h = media.prepare_source_image(png_bytes((3001, 2001)), dst)
        self.assertLessEqual(max(w, h), 1024)
        self.assertEqual((w % 2, h % 2), (0, 0))
        with Image.open(dst) as img:
            self.assertEqual((img.format, img.mode, img.size), ("JPEG", "RGB", (w, h)))

    def test_small_odd_image_is_cropped_not_resampled(self):
        dst = os.path.join(self.tmp, "source.jpg")
        self.assertEqual(media.prepare_source_image(png_bytes((301, 199)), dst), (300, 198))

    def test_exif_rotation_is_applied(self):
        # orientation 6 = 90° 회전 → 가로 400×200 이 세로 200×400 으로 저장돼야 한다
        dst = os.path.join(self.tmp, "source.jpg")
        self.assertEqual(media.prepare_source_image(png_bytes((400, 200), exif_orientation=6), dst), (200, 400))

    def test_transparent_png_gets_white_background(self):
        dst = os.path.join(self.tmp, "source.jpg")
        media.prepare_source_image(png_bytes((100, 100), mode="RGBA"), dst)
        with Image.open(dst) as img:
            r, g, b = img.getpixel((50, 50))
        self.assertGreater(min(r, g, b), 240)

    def test_not_an_image_raises_user_error(self):
        with self.assertRaises(MediaInputError) as cm:
            media.prepare_source_image(b"not an image", os.path.join(self.tmp, "x.jpg"))
        self.assertIn("사진", str(cm.exception))


class VoicedIntervalTests(unittest.TestCase):
    def test_finds_two_voiced_regions(self):
        y = np.concatenate([silence(1), tone(1), silence(1), tone(0.5), silence(1)])
        spans = media.voiced_intervals(y)
        self.assertEqual(len(spans), 2)
        voiced = sum(b - a for a, b in spans) / SR
        self.assertAlmostEqual(voiced, 1.5, delta=0.45)  # 구간마다 앞뒤로 프레임 창(≤93ms)만큼 넉넉하다

    def test_all_silent_is_empty(self):
        self.assertEqual(media.voiced_intervals(silence(2)), [])
        self.assertEqual(media.voiced_intervals(np.zeros(0, dtype=np.float32)), [])


class ReferenceAudioTests(TempCase):
    def test_silence_is_removed_and_peak_normalized(self):
        y = np.concatenate([silence(2), tone(2, amp=0.05), silence(3), tone(2, amp=0.05), silence(2)])
        dst = os.path.join(self.tmp, "ref.wav")
        seconds = media.prepare_reference_audio(wav_bytes(y), dst)
        self.assertAlmostEqual(seconds, 4.0, delta=0.6)  # 11초 → 말소리 4초(+여유)
        out, sr = sf.read(dst, dtype="float32")
        self.assertEqual(sr, SR)
        self.assertEqual(sf.info(dst).subtype, "PCM_16")
        self.assertAlmostEqual(float(np.max(np.abs(out))), 10 ** (-1 / 20), delta=0.02)

    def test_long_audio_is_capped(self):
        dst = os.path.join(self.tmp, "ref.wav")
        self.assertLessEqual(media.prepare_reference_audio(wav_bytes(tone(40)), dst), 30.0 + 1e-6)

    def test_too_short_voice_is_rejected(self):
        y = np.concatenate([silence(3), tone(1.5), silence(3)])
        with self.assertRaises(MediaInputError) as cm:
            media.prepare_reference_audio(wav_bytes(y), os.path.join(self.tmp, "ref.wav"))
        self.assertIn("짧아요", str(cm.exception))

    def test_undecodable_file_is_rejected(self):
        with self.assertRaises(MediaInputError) as cm:
            media.prepare_reference_audio(b"definitely not audio", os.path.join(self.tmp, "ref.wav"))
        self.assertIn("읽지 못했어요", str(cm.exception))

    def test_overlapping_segments_are_not_duplicated(self):
        # 짧은 간격의 말소리 10개 — 여유를 붙인 구간이 겹쳐도 같은 소리를 두 번 넣지 않는다(리뷰: 6.52s 로 부풀던 문제)
        parts = []
        for _ in range(10):
            parts += [tone(0.4), silence(0.12)]
        y = np.concatenate([silence(1)] + parts + [silence(1)])
        seconds = media.prepare_reference_audio(wav_bytes(y), os.path.join(self.tmp, "ref.wav"))
        self.assertLessEqual(seconds, 10 * 0.4 + 10 * 0.12 + 0.3)  # 원래 구간 합(≈5.2s)을 넘지 않는다

    def test_long_m4a_with_index_at_end_is_decoded(self):
        # 색인(moov)이 끝에 있는 60초 m4a — 파이프 입력이면 되감기를 못 해 실패하던 형식(리뷰 H1)
        src = os.path.join(self.tmp, "long.wav")
        sf.write(src, tone(60), SR)
        m4a = os.path.join(self.tmp, "long.m4a")
        subprocess.run([media.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", src, "-c:a", "aac", m4a],
                       check=True, capture_output=True)
        with open(m4a, "rb") as f:
            seconds = media.prepare_reference_audio(f.read(), os.path.join(self.tmp, "ref.wav"))
        self.assertAlmostEqual(seconds, 30.0, delta=0.1)  # 30초 상한
        self.assertEqual([n for n in os.listdir(self.tmp) if n.endswith(".upload")], [])  # 임시 파일 정리

    def test_non_wav_container_is_decoded(self):
        # m4a(AAC) 같은 압축 형식도 ffmpeg 로 받는다 — 업로드 형식 확대(audio/*)
        src = os.path.join(self.tmp, "in.wav")
        sf.write(src, tone(4), SR)
        m4a = os.path.join(self.tmp, "in.m4a")
        subprocess.run([media.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-i", src, "-c:a", "aac", m4a],
                       check=True, capture_output=True)
        with open(m4a, "rb") as f:
            seconds = media.prepare_reference_audio(f.read(), os.path.join(self.tmp, "ref.wav"))
        self.assertAlmostEqual(seconds, 4.0, delta=0.5)


def _duration(path):
    err = subprocess.run([media.get_ffmpeg_exe(), "-hide_banner", "-i", path], capture_output=True, text=True).stderr
    h, m, s = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err).groups()
    return int(h) * 3600 + int(m) * 60 + float(s)


class PalindromeTests(TempCase):
    def test_loop_is_forward_plus_reverse(self):
        src = os.path.join(self.tmp, "fwd.mp4")
        subprocess.run([media.get_ffmpeg_exe(), "-y", "-loglevel", "error", "-f", "lavfi",
                        "-i", "testsrc=duration=2:size=128x96:rate=25", "-pix_fmt", "yuv420p", src],
                       check=True, capture_output=True)
        dst = os.path.join(self.tmp, "loop.mp4")
        self.assertTrue(media.make_palindrome_loop(src, dst))
        self.assertAlmostEqual(_duration(dst), 4.0 - 1 / 25, delta=0.1)

    def test_missing_source_returns_false(self):
        self.assertFalse(media.make_palindrome_loop(os.path.join(self.tmp, "nope.mp4"),
                                                    os.path.join(self.tmp, "out.mp4")))


class BrowserRecordingTests(TempCase):
    """MediaRecorder 결과물(Chrome WebM/Opus, Safari 조각난 MP4/AAC)도 목소리 샘플로 받아진다 — LOG D33."""

    def _encode(self, args):
        # 말소리 6초 + 사이 무음. 파이프(stdout)로 받아 길이 헤더가 없는 스트리밍 컨테이너를 만든다(MediaRecorder 방식).
        y = np.concatenate([tone(2.5, amp=0.2), silence(0.5), tone(3.0, freq=330.0, amp=0.2)])
        cmd = [media.get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-f", "wav", "-i", "pipe:0", *args, "pipe:1"]
        r = subprocess.run(cmd, input=wav_bytes(y), capture_output=True)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8", "replace"))
        self.assertGreater(len(r.stdout), 1000)
        return r.stdout

    def _check(self, data):
        dst = os.path.join(self.tmp, "ref.wav")
        seconds = media.prepare_reference_audio(data, dst)
        self.assertGreaterEqual(seconds, 3.0)
        out, sr = sf.read(dst, dtype="float32")
        self.assertEqual(sr, SR)
        self.assertGreaterEqual(len(out) / sr, 3.0)
        self.assertGreater(float(np.max(np.abs(out))), 0.1)

    def test_chrome_webm_opus(self):
        data = self._encode(["-c:a", "libopus", "-b:a", "32k", "-f", "webm"])
        self.assertEqual(data[:4], bytes([0x1A, 0x45, 0xDF, 0xA3]))  # EBML
        self._check(data)

    def test_safari_fragmented_mp4_aac(self):
        data = self._encode(["-c:a", "aac", "-b:a", "64k", "-movflags", "frag_keyframe+empty_moov", "-f", "mp4"])
        self.assertEqual(data[4:8], b"ftyp")
        self._check(data)


if __name__ == "__main__":
    unittest.main()
