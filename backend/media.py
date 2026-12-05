"""
미디어 유틸 — 입력 정규화(사진·참조 음성), 무음 구간 검출, ffmpeg 재인코딩·팰린드롬 루프 (TRD §3.2).

모델·torch 에 의존하지 않는다. librosa 도 쓰지 않는다(numba import 비용, LOG D25) — 무음 검출은 numpy RMS.
"""

from __future__ import annotations

import io
import logging
import os
import subprocess
import tempfile

import numpy as np

from config import (
    MAX_SOURCE_SIDE, REF_AUDIO_MAX_S, REF_AUDIO_MIN_VOICED_S, REF_AUDIO_SR, REF_AUDIO_TOP_DB,
)


logger = logging.getLogger(__name__)

REF_AUDIO_DECODE_MAX_S = 300  # 디코드는 앞 5분까지만 — 긴 업로드가 메모리를 잡아먹지 않게(LOG D25 리뷰)


class MediaInputError(ValueError):
    """업로드한 사진·목소리를 쓸 수 없음 — 메시지는 사용자에게 그대로 보인다(400)."""


def get_ffmpeg_exe() -> str:
    """ffmpeg 실행 파일. 번들 imageio-ffmpeg 우선, 없으면 PATH 의 ffmpeg."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def transcode_to_h264(src: str, dst: str) -> bool:
    """src 영상을 브라우저 호환(H.264 yuv420p + faststart)으로 재인코딩해 dst 에 쓴다.

    WHY: SadTalker full(pasteback) 경로는 OpenCV VideoWriter(MP4V=MPEG-4 Part 2)로
    영상을 쓰고 mux 단계도 `-vcodec copy` 라, 최종 mp4 코덱이 mp4v 가 된다. Windows Media
    Player 는 시스템 코덱으로 재생하지만 Chromium(브라우저)·VSCode 프리뷰는 H.264/VP9/AV1
    만 디코딩하므로 검은 화면이 된다. crop 경로(imageio→libx264)는 H.264 라 영향 없음.
    여기서 최종 산출물을 H.264 yuv420p 로 정규화해 모든 재생기에서 보이게 한다.

    성공 시 True, 실패 시 False(호출부가 원본 move 로 폴백).
    """
    cmd = [
        get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", src,
        # yuv420p 는 짝수 해상도만 받는다 — 홀수면 인코딩이 실패해 mp4v 로 폴백(브라우저 검은 화면)하므로 맞춘다
        "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high", "-preset", "veryfast", "-crf", "20",
        "-movflags", "+faststart",
        "-c:a", "aac",
        dst,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
        return proc.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0
    except Exception:
        return False


def make_palindrome_loop(src: str, dst: str) -> bool:
    """src 영상을 정방향 + 역방향(첫 프레임 제외)으로 이어 dst 에 쓴다 — 반복 재생해도 경계가 이어진다.

    idle 영상은 무음이라 오디오는 버린다. 성공 시 True (LOG D25).
    """
    cmd = [
        get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
        "-i", src,
        "-filter_complex",
        "[0:v]split[a][b];[b]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[r];[a][r]concat=n=2:v=1:a=0[v]",
        "-map", "[v]", "-an",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20",
        "-movflags", "+faststart",
        dst,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
        return proc.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0
    except Exception:
        return False


# ──────────────────────────────────────────────
# 입력 정규화 (LOG D25)
# ──────────────────────────────────────────────

def prepare_source_image(data: bytes, dst: str, max_side: int = MAX_SOURCE_SIDE) -> tuple[int, int]:
    """업로드 사진을 EXIF 회전 반영·RGB·긴 변 ≤ max_side·짝수 해상도 JPEG 로 dst 에 저장한다.

    Returns: (width, height).  Raises: MediaInputError — 이미지가 아님.
    """
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(data))
        img.load()
        img = ImageOps.exif_transpose(img)  # 휴대폰 세로 사진이 누워서 들어가지 않게
    except Exception as e:
        raise MediaInputError("사진을 열 수 없어요. JPEG나 PNG 사진을 올려 주세요.") from e

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")  # 투명 배경은 흰색으로 — 검은 배경이 얼굴 검출을 방해하지 않게
        canvas = Image.new("RGB", rgba.size, (255, 255, 255))
        canvas.paste(rgba, mask=rgba.split()[3])
        img = canvas
    else:
        img = img.convert("RGB")

    w, h = img.size
    scale = min(1.0, max_side / max(w, h))
    tw, th = max(2, int(w * scale) // 2 * 2), max(2, int(h * scale) // 2 * 2)
    if scale < 1.0:
        img = img.resize((tw, th), Image.LANCZOS)
    elif (tw, th) != (w, h):
        img = img.crop((0, 0, tw, th))  # 홀수 변만 1px 잘라 낸다(리샘플 없음)
    img.save(dst, "JPEG", quality=95)
    return tw, th


def voiced_intervals(y: np.ndarray, top_db: float = REF_AUDIO_TOP_DB,
                     frame_length: int = 2048, hop_length: int = 512) -> list[tuple[int, int]]:
    """최대 RMS 대비 top_db 이내인 구간들의 [start, end) 샘플 범위. 전부 무음이면 빈 리스트."""
    y = np.nan_to_num(np.asarray(y, dtype=np.float32).reshape(-1))
    if y.size == 0:
        return []
    if y.size < frame_length:
        y = np.pad(y, (0, frame_length - y.size))
    n = 1 + (y.size - frame_length) // hop_length
    # 프레임 에너지 = 제곱 누적합의 차 — 프레임 행렬(길이 × 4배 겹침 × float64)을 만들지 않는다(LOG D25 리뷰)
    csum = np.concatenate(([0.0], np.cumsum(y.astype(np.float64) ** 2)))
    starts = np.arange(n) * hop_length
    energy = np.maximum(csum[starts + frame_length] - csum[starts], 0.0)
    rms = np.sqrt(energy / frame_length)
    if rms.max() < 1e-4:  # −80dBFS 미만 — 사실상 무음
        return []
    db = 20 * np.log10(np.maximum(rms, 1e-10))
    mask = db > db.max() - top_db
    edges = np.flatnonzero(np.diff(np.concatenate(([0], mask.astype(np.int8), [0]))))
    # 프레임 b-1 이 마지막 유성 프레임 — 끝 샘플은 그 프레임의 끝. 경계는 프레임 창만큼(≤93ms) 넉넉해진다.
    return [(int(a) * hop_length, min((int(b) - 1) * hop_length + frame_length, y.size))
            for a, b in zip(edges[::2], edges[1::2])]


def normalize_peak(y: np.ndarray, peak_dbfs: float = -1.0) -> np.ndarray:
    peak = float(np.max(np.abs(y))) if y.size else 0.0
    if peak <= 0:
        return y
    return (y * (10 ** (peak_dbfs / 20) / peak)).astype(np.float32)


def prepare_reference_audio(data: bytes, dst: str, sr: int = REF_AUDIO_SR) -> float:
    """목소리 샘플을 디코드(형식 무관)·80Hz 하이패스·무음 제거·피크 정규화·최대 길이로 다듬어 dst(wav, PCM_16)에 쓴다.

    Returns: 남은 길이(초).  Raises: MediaInputError — 디코드 불가 또는 말소리가 너무 짧음.
    """
    import soundfile as sf

    # 파이프가 아니라 파일로 넘긴다 — m4a·mov·3gp 는 색인(moov)이 끝에 있으면 되감기(seek)가 필요하다(LOG D25 리뷰)
    fd, src = tempfile.mkstemp(suffix=".upload", dir=os.path.dirname(os.path.abspath(dst)) or None)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        cmd = [
            get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error",
            "-i", src, "-t", str(REF_AUDIO_DECODE_MAX_S), "-vn", "-af", "highpass=f=80",
            "-ac", "1", "-ar", str(sr), "-f", "f32le", "pipe:1",
        ]
        # ffmpeg 이 없거나 시간 초과 = 서버 문제 → 예외 그대로(500 + 서버 로그). 사용자 파일 탓으로 돌리지 않는다.
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
    finally:
        try:
            os.remove(src)
        except OSError:
            pass
    if proc.returncode != 0 or not proc.stdout:
        # 원인 파악용 — ffmpeg stderr 끝부분만(파일 내용·경로 외 사용자 정보 없음)
        logger.warning("reference audio decode failed (rc=%s): %s",
                       proc.returncode, proc.stderr.decode("utf-8", "replace")[-300:].strip())
        raise MediaInputError("목소리 파일을 읽지 못했어요. 녹음 파일(wav·mp3·m4a 등)을 올려 주세요.")

    y = np.frombuffer(proc.stdout, dtype=np.float32)
    pad = int(0.05 * sr)  # 말 앞뒤 50ms 는 남긴다(자음이 잘리지 않게)
    merged: list[list[int]] = []
    for a, b in voiced_intervals(y):  # 여유를 붙인 뒤 겹치는 구간은 합친다 — 같은 소리가 두 번 들어가지 않게
        a, b = max(0, a - pad), min(y.size, b + pad)
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    voiced = np.concatenate([y[a:b] for a, b in merged]) if merged else np.zeros(0, dtype=np.float32)
    if voiced.size < REF_AUDIO_MIN_VOICED_S * sr:
        raise MediaInputError(
            f"목소리가 너무 짧아요. 그분 말소리가 {REF_AUDIO_MIN_VOICED_S:g}초 이상 담긴 녹음을 올려 주세요.")
    voiced = normalize_peak(voiced[: int(REF_AUDIO_MAX_S * sr)])
    sf.write(dst, voiced, sr, subtype="PCM_16")
    return voiced.size / sr
