"""
미디어 유틸 — ffmpeg 재인코딩 (TRD §3.2).

모델·torch 에 의존하지 않는다.
"""

import os
import subprocess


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
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-profile:v", "high", "-preset", "veryfast",
        "-movflags", "+faststart",
        "-c:a", "aac",
        dst,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=120)
        return proc.returncode == 0 and os.path.exists(dst) and os.path.getsize(dst) > 0
    except Exception:
        return False
