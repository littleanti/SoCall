"""
SadTalker facerender 고속 경로 (TRD §3.2, LOG D30) — 화질보다 속도.

기존 경로(`AnimateFromCoeff.generate` → `paste_pic` → 재인코딩)와 같은 모델·가중치를 쓰되 일을 줄인다:

- 소스 사진의 불변 계산물(정준 키포인트·소스 키포인트·3D 특징·붙여 넣을 자리)은 사진당 한 번만 만든다.
  원래 생성기는 프레임마다 같은 사진을 다시 인코딩한다.
- 프레임은 fp16 autocast + 큰 배치로 만든다(원래 fp32·배치 2). 그래도 프레임당 65ms(2080 Ti)라 실시간(25fps)에 못 미쳐,
  응답·idle 영상은 `frame_step` 프레임마다 하나만 만들고 사이 프레임은 앞뒤를 섞어 채운다(출력은 그대로 25fps).
- 256 얼굴을 원본 사진에 붙이는 일은 GPU 알파(페더) 합성 — 프레임마다 CPU `cv2.seamlessClone`을 돌지 않는다.
  생성 얼굴과 원본의 밝기·색 차이(흰 배경이 살짝 회색으로 나오는 등)는 사진당 한 번 구한 저주파 보정값(delta)을 더해 없앤다.
- 프레임을 ffmpeg 표준 입력으로 흘려 H.264 로 **한 번만** 인코딩한다(원래 imageio → mp4v → libx264 세 번).
- still 모드에서 버려지는 audio2pose 는 돌리지 않고, 계수는 디스크(.mat·.txt)를 거치지 않는다.

이 모듈은 SadTalker·torch 를 직접 import 하지 않는다 — 모델 묶음(models)과 SadTalker 함수 묶음(st)은 avatar 가 넘긴다.
GPU 워커 스레드 하나에서만 부른다(직렬).
"""

from __future__ import annotations

import logging
import subprocess
import tempfile
from dataclasses import dataclass

import numpy as np

from config import RENDER_BATCH_SIZE, RENDER_CRF, RENDER_ENCODER, RENDER_FP16, SADTALKER_PREPROCESS
from media import get_ffmpeg_exe

logger = logging.getLogger(__name__)

FPS = 25                 # SadTalker 계수는 25fps 기준
SEMANTIC_RADIUS = 13     # 프레임마다 앞뒤 13프레임 계수를 함께 본다(MappingNet 입력 27칸)
FACE_SIZE = 256
FEATHER_RATIO = 0.10     # 붙여 넣는 조각 가장자리를 이 비율만큼 원본과 섞는다
DELTA_DOWNSCALE = 16     # 색 보정값은 조각을 이만큼 줄였다 늘린 저주파 성분
# idle 루프 (LOG D31)
IDLE_HOLD_FRAMES = 10                    # 처음·끝 이만큼은 소스 자세로 쉰다 — 브라우저가 되감는 순간이 정지 구간에 든다
IDLE_BLINK = (0.5, 0.9, 1.0, 0.9, 0.5)   # 눈 깜빡임 한 번(SadTalker ratio_gt 모양)
IDLE_BLINK_AT = (0.275, 0.675)           # 깜빡임 시작 위치(루프 길이 비율) — 8초(200프레임)·step 1 이면 55, 135프레임


class RenderError(Exception):
    """고속 경로 실패 — 호출부(avatar)가 기존 경로로 폴백한다."""


@dataclass
class RenderSource:
    """소스 사진 한 장의 불변 계산물. 텐서는 모델과 같은 장치(GPU)에 있다."""
    coeff: np.ndarray        # (C,) 소스 3DMM 계수 — full 이면 73(exp 64 + pose 6 + crop 3)
    kp_canonical: object     # (1, 15, 3)
    kp_source: object        # (1, 15, 3)
    feature_3d: object       # (1, 32, 16, 64, 64) 생성기 인코더가 만든 3D 특징
    frame: np.ndarray        # (H, W, 3) uint8 RGB — 원본 사진(영상의 바탕)
    rect: tuple              # 붙여 넣을 자리 (x1, y1, x2, y2), 사진 안으로 잘라 낸 값
    patch_size: tuple        # 자르기 전 조각 크기 (h, w)
    inner: tuple             # 조각에서 실제로 쓰는 범위 (y1, y2, x1, x2)
    base: object             # (1, 3, h, w) 자리의 원본 픽셀 [0, 1]
    alpha: object            # (1, 1, h, w) 페더 마스크
    delta: object = None     # (1, 3, h, w) 원본 − 생성(무표정)의 저주파 성분 — 조각마다 더해 색을 맞춘다


def feather_mask(h: int, w: int, ratio: float = FEATHER_RATIO) -> np.ndarray:
    """가운데 1, 가장자리로 갈수록 0 인 (h, w) 마스크 — 조각 테두리를 원본 사진에 녹인다."""
    f = max(2.0, min(h, w) * ratio)
    y = np.minimum(np.arange(h) + 0.5, h - np.arange(h) - 0.5) / f
    x = np.minimum(np.arange(w) + 0.5, w - np.arange(w) - 0.5) / f
    a = np.clip(y, 0.0, 1.0)[:, None] * np.clip(x, 0.0, 1.0)[None, :]
    return (a * a * (3.0 - 2.0 * a)).astype(np.float32)   # smoothstep


def paste_rect(crop_info, width: int, height: int):
    """SadTalker crop_info → (사진 안 자리 (x1, y1, x2, y2), 조각 크기 (h, w), 조각 안 범위 (y1, y2, x1, x2)).

    full(비확장) 전처리의 `paste_pic` 과 같은 자리다. 자리가 사진 밖으로 나가면 사진 안쪽만 쓴다.
    """
    if len(crop_info) != 3 or crop_info[1] is None or crop_info[2] is None:
        raise RenderError("crop_info 에 붙여 넣을 자리가 없어요")
    clx, cly, _crx, _cry = (int(v) for v in crop_info[1])
    lx, ly, rx, ry = (int(v) for v in crop_info[2])
    x1, y1, x2, y2 = clx + lx, cly + ly, clx + rx, cly + ry
    if x2 - x1 < 8 or y2 - y1 < 8:
        raise RenderError("붙여 넣을 자리가 너무 작아요")
    cx1, cy1, cx2, cy2 = max(0, x1), max(0, y1), min(width, x2), min(height, y2)
    if cx2 - cx1 < 8 or cy2 - cy1 < 8:
        raise RenderError("붙여 넣을 자리가 사진 밖이에요")
    return (cx1, cy1, cx2, cy2), (y2 - y1, x2 - x1), (cy1 - y1, cy2 - y1, cx1 - x1, cx2 - x1)


def build_source(models: dict, st: dict, pic_path: str, first_coeff_path: str, crop_pic_path: str,
                 crop_info) -> RenderSource:
    """사진·3DMM 전처리 결과로 RenderSource 를 만든다(사진당 한 번, fp32)."""
    import scipy.io as scio
    import torch
    import torch.nn.functional as F
    from PIL import Image

    device = models["device"]
    anim = models["animate_from_coeff"]
    g = anim.generator
    n_coeff = 73 if "full" in SADTALKER_PREPROCESS.lower() else 70

    face = Image.open(crop_pic_path).convert("RGB")
    if face.size != (FACE_SIZE, FACE_SIZE):
        face = face.resize((FACE_SIZE, FACE_SIZE), Image.BILINEAR)
    source_image = torch.from_numpy(np.asarray(face, dtype=np.float32).transpose(2, 0, 1) / 255.0)
    source_image = source_image.unsqueeze(0).to(device)

    coeff = scio.loadmat(first_coeff_path)["coeff_3dmm"][0, :n_coeff].astype(np.float32)
    sem = torch.from_numpy(np.repeat(coeff[:, None], 2 * SEMANTIC_RADIUS + 1, axis=1)).unsqueeze(0).to(device)

    frame = np.ascontiguousarray(np.asarray(Image.open(pic_path).convert("RGB")))
    height, width = frame.shape[:2]
    rect, patch_size, inner = paste_rect(crop_info, width, height)
    x1, y1, x2, y2 = rect
    iy1, iy2, ix1, ix2 = inner

    with torch.inference_mode():
        kp_canonical = anim.kp_extractor(source_image)
        kp_source = st["keypoint_transformation"](kp_canonical, anim.mapping(sem))
        out = g.first(source_image)
        for block in g.down_blocks:
            out = block(out)
        out = g.second(out)
        bs, _c, h, w = out.shape
        feature_3d = g.resblocks_3d(out.view(bs, g.reshape_channel, g.reshape_depth, h, w))

        base = torch.from_numpy(frame[y1:y2, x1:x2].astype(np.float32).transpose(2, 0, 1) / 255.0)
        alpha = torch.from_numpy(feather_mask(*patch_size)[iy1:iy2, ix1:ix2])
        base = base.unsqueeze(0).to(device)
        alpha = alpha.unsqueeze(0).unsqueeze(0).to(device)

    source = RenderSource(
        coeff=coeff, kp_canonical=kp_canonical["value"].clone(), kp_source=kp_source["value"].clone(),
        feature_3d=feature_3d.clone(), frame=frame, rect=rect, patch_size=patch_size, inner=inner,
        base=base, alpha=alpha,
    )
    with torch.inference_mode():   # 소스 계수 그대로 그린 얼굴(무표정)과 원본의 차이에서 큰 흐름만 남긴다
        neutral = _to_patch(_generate(st, anim, source, sem).float(), source)
        diff = base - neutral
        small = F.interpolate(diff, scale_factor=1.0 / DELTA_DOWNSCALE, mode="area")
        source.delta = F.interpolate(small, size=diff.shape[2:], mode="bilinear", align_corners=False).clone()
    return source


def _to_patch(face, source: RenderSource):
    """생성 얼굴 (b, 3, 256, 256) → 붙여 넣을 조각 크기로 늘리고 사진 안쪽 범위만 남긴다."""
    import torch.nn.functional as F

    patch = F.interpolate(face, size=source.patch_size, mode="bilinear", align_corners=False)
    iy1, iy2, ix1, ix2 = source.inner
    if (iy1, ix1) != (0, 0) or (iy2, ix2) != tuple(source.patch_size):
        patch = patch[:, :, iy1:iy2, ix1:ix2]
    return patch


def audio_to_coeff(models: dict, st: dict, source: RenderSource, first_coeff_path: str, audio_path: str) -> np.ndarray:
    """음성 → 프레임별 3DMM 계수 (T, C). 표정(앞 64칸)만 음성에서 오고 머리 자세는 소스 그대로(still)."""
    import torch

    batch = st["get_data"](first_coeff_path, audio_path, models["device"], ref_eyeblink_coeff_path=None, still=True)
    with torch.inference_mode():
        exp = models["audio_to_coeff"].audio2exp_model.test(batch)["exp_coeff_pred"][0]   # (T, 64)
    coeff = np.repeat(source.coeff[None, :], exp.shape[0], axis=0)
    coeff[:, :64] = exp.float().cpu().numpy()
    return coeff


def idle_motion(total: int, hold: int, yaw: float, pitch: float, roll: float) -> np.ndarray:
    """idle 루프의 머리 흔들림 (total, 3) — 소스 자세에 더할 값, 3DMM 각도 순서(pitch, yaw, roll) (LOG D31).

    처음·끝 hold 프레임은 정확히 0(쉬는 자세)이고, 사이는 sin² 창을 씌운 사인이라 쉬는 자세에서 부드럽게 나갔다 돌아온다.
    """
    if total - 2 * hold <= 0:
        return np.zeros((total, 3), np.float32)
    s = np.clip((np.arange(total) - hold) / float(total - 2 * hold), 0.0, 1.0)
    w = np.where((s > 0.0) & (s < 1.0), np.sin(np.pi * s) ** 2, 0.0)   # 끝(s=1)의 sin²(π) 잔여값도 0 으로
    return np.stack([pitch * w * np.sin(4 * np.pi * s),
                     yaw * w * np.sin(2 * np.pi * s),
                     roll * w * np.sin(2 * np.pi * s + 1.0)], axis=1).astype(np.float32)


def blink_ratio(total: int, starts) -> np.ndarray:
    """눈 깜빡임 세기 (total,) — starts 프레임마다 IDLE_BLINK 한 번. 루프 안에 다 들어가지 않는 깜빡임은 넣지 않는다."""
    ratio = np.zeros(total, np.float32)
    for b in starts:
        if 0 <= b and b + len(IDLE_BLINK) <= total:
            ratio[b:b + len(IDLE_BLINK)] = IDLE_BLINK
    return ratio


def blink_starts(total: int, step: int = 1, hold: int = IDLE_HOLD_FRAMES) -> list[int]:
    """idle 루프 깜빡임 시작 프레임 — 최고점(가운데)이 실제로 생성하는 프레임(step 의 배수)에 오게 맞춘다.

    render_video 는 step 프레임마다 하나만 만들고 사이는 섞어 채운다 — 최고점이 사이 프레임에 오면 깜빡임이 얕아지거나
    사라진다. step 1 이면 예전 자리(루프 길이 × IDLE_BLINK_AT) 그대로. 처음·끝 쉬는 구간에 걸리는 깜빡임은 넣지 않는다
    (끝 프레임이 쉬는 표정이어야 반복 재생이 이어진다).
    """
    step, mid = max(1, int(step)), len(IDLE_BLINK) // 2
    starts = []
    for f in IDLE_BLINK_AT:
        b = int(round((f * total + mid) / step)) * step - mid
        if hold <= b and b + len(IDLE_BLINK) <= total - hold:
            starts.append(b)
    return starts


def idle_coeff(models: dict, st: dict, source: RenderSource, first_coeff_path: str, seconds: float,
               yaw: float = 0.0, pitch: float = 0.0, roll: float = 0.0, hold: int = IDLE_HOLD_FRAMES,
               frame_step: int = 1) -> np.ndarray:
    """음성 없이 idle 루프 계수 (T, C) — 표정은 SadTalker idle 모드(무음 mel) + 정해 둔 깜빡임, 머리는 idle_motion.

    무음 입력이라 깜빡임 밖 프레임의 표정은 서로 같다 — 처음과 끝 프레임 계수가 같아 반복 재생이 이어진다.
    frame_step 은 이 계수를 그릴 render_video 의 값 — 깜빡임 최고점을 생성 프레임에 맞춘다.
    """
    import torch

    # idle 모드는 음성 파일을 읽지 않고 length_of_audio 초 분량의 무음 mel 을 만든다
    batch = st["get_data"](first_coeff_path, "idle.wav", models["device"], ref_eyeblink_coeff_path=None,
                           still=True, idlemode=True, length_of_audio=seconds)
    total = int(batch["num_frames"])
    ratio = blink_ratio(total, blink_starts(total, frame_step, hold))   # 무작위 깜빡임 대신 정해 둔 자리
    batch["ratio_gt"] = torch.from_numpy(ratio).view(1, total, 1).to(batch["ratio_gt"].device)
    with torch.inference_mode():
        exp = models["audio_to_coeff"].audio2exp_model.test(batch)["exp_coeff_pred"][0]   # (T, 64)
    coeff = np.repeat(source.coeff[None, :], total, axis=0)
    coeff[:, :64] = exp.float().cpu().numpy()
    coeff[:, 64:67] += idle_motion(total, hold, yaw, pitch, roll)
    return coeff


def _generate(st: dict, anim, source: RenderSource, sem):
    """계수 창 (b, C, 27) → 얼굴 프레임 (b, 3, 256, 256). 생성기에서 소스 인코더만 뺀 나머지."""
    import torch.nn.functional as F

    g = anim.generator
    b = sem.shape[0]
    kp_driving = st["keypoint_transformation"]({"value": source.kp_canonical.expand(b, -1, -1)}, anim.mapping(sem))
    kp_source = {"value": source.kp_source.expand(b, -1, -1)}
    feature = source.feature_3d.expand(b, -1, -1, -1, -1)
    motion = g.dense_motion_network(feature=feature, kp_driving=kp_driving, kp_source=kp_source)
    out = g.deform_input(feature, motion["deformation"])
    bs, c, d, h, w = out.shape
    out = g.fourth(g.third(out.reshape(bs, c * d, h, w)))
    occlusion = motion.get("occlusion_map")
    if occlusion is not None:
        if occlusion.shape[2:] != out.shape[2:]:
            occlusion = F.interpolate(occlusion, size=out.shape[2:], mode="bilinear")
        out = out * occlusion
    return g.decoder(out)


def encoder_args(encoder: str, crf: int) -> list[str]:
    """ffmpeg 영상 인코더 인자. 속도 우선 — libx264 veryfast 또는 NVENC."""
    if encoder == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", str(crf), "-b:v", "0",
                "-pix_fmt", "yuv420p", "-profile:v", "high"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-pix_fmt", "yuv420p", "-profile:v", "high"]


def _open_encoder(out_path: str, width: int, height: int, audio_path: str | None, log) -> subprocess.Popen:
    """ffmpeg 을 띄운다. stderr 는 파일(log)로 받는다 — 파이프로 받으면 프레임을 쓰는 동안 아무도 읽지 않아
    버퍼(Windows 약 4KB)가 차는 순간 ffmpeg 이 멈추고, stdin 쓰기도 함께 영원히 막힌다(GPU 워커 정지)."""
    cmd = [get_ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(FPS), "-i", "pipe:0"]
    if audio_path:
        cmd += ["-i", audio_path]
    if width % 2 or height % 2:   # yuv420p 는 짝수 해상도만 — 저장 사진은 짝수지만(D25) 옛 사진 대비
        cmd += ["-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2"]
    cmd += encoder_args(RENDER_ENCODER, RENDER_CRF)
    cmd += ["-c:a", "aac", "-b:a", "96k", "-shortest"] if audio_path else ["-an"]
    cmd += ["-movflags", "+faststart", out_path]
    return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log)


def _log_tail(log, limit: int = 300) -> str:
    """ffmpeg stderr 파일의 끝 limit 자."""
    try:
        size = log.seek(0, 2)
        log.seek(max(0, size - 4 * limit))
        return log.read().decode("utf-8", "replace")[-limit:]
    except (OSError, ValueError):
        return ""


def _reap(proc: subprocess.Popen) -> None:
    """ffmpeg 을 죽이고 끝날 때까지(최대 10초) 기다려 프로세스 핸들을 거둔다."""
    proc.kill()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        logger.warning("ffmpeg did not exit after kill (pid %s)", proc.pid)


def expand_frames(prev, cur, step: int):
    """생성한 프레임 묶음 cur (b, …) 앞에 사이 프레임을 끼워 넣는다 — 직전 묶음의 마지막 프레임 prev (1, …) 와 이어서.

    step=2 면 [섞음(prev, c0), c0, 섞음(c0, c1), c1, …]. prev 가 None(맨 처음)이면 c0 앞에는 넣지 않는다.
    """
    import torch

    if step <= 1:
        return cur
    seq = cur if prev is None else torch.cat([prev, cur], dim=0)
    out = [] if prev is not None else [cur[:1]]
    for i in range(seq.shape[0] - 1):
        a, b = seq[i:i + 1], seq[i + 1:i + 2]
        out.extend(torch.lerp(a, b, t / step) for t in range(1, step))
        out.append(b)
    return torch.cat(out, dim=0)


def render_video(models: dict, st: dict, source: RenderSource, coeff: np.ndarray, audio_path: str | None,
                 out_path: str, batch_size: int = RENDER_BATCH_SIZE, fp16: bool = RENDER_FP16,
                 frame_step: int = 1) -> int:
    """계수 (T, C) → out_path(mp4, H.264 + 있으면 음성). 프레임 수를 돌려준다.

    frame_step > 1 이면 그 간격의 프레임만 생성하고 사이는 섞어 채운다(프레임 수·길이는 같다).

    Raises:
        RenderError: 계수가 비었거나 ffmpeg 이 실패.
    """
    import torch

    total = int(coeff.shape[0])
    if total <= 0:
        raise RenderError("만들 프레임이 없어요")
    device = models["device"]
    anim = models["animate_from_coeff"]
    use_fp16 = bool(fp16) and str(device).startswith("cuda")
    x1, y1, x2, y2 = source.rect
    height, width = source.frame.shape[:2]
    canvas = source.frame.copy()   # 자리 밖은 한 번도 바뀌지 않는다 — 자리만 프레임마다 덮어쓴다

    log = tempfile.TemporaryFile()   # ffmpeg stderr — 끝난 뒤에 끝부분만 읽는다
    try:
        proc = _open_encoder(out_path, width, height, audio_path, log)
    except BaseException:
        log.close()
        raise
    try:
        with torch.inference_mode():
            coeff_t = torch.from_numpy(np.ascontiguousarray(coeff, dtype=np.float32)).to(device)
            offsets = torch.arange(-SEMANTIC_RADIUS, SEMANTIC_RADIUS + 1, device=device)
            step = max(1, int(frame_step))
            keys = torch.arange(0, total, step, device=device)   # 실제로 생성하는 프레임
            prev, written = None, 0
            for start in range(0, keys.shape[0], batch_size):
                frames = keys[start:start + batch_size]
                index = (frames[:, None] + offsets[None, :]).clamp_(0, total - 1)
                sem = coeff_t[index].transpose(1, 2)                     # (b, C, 27)
                with torch.autocast("cuda", dtype=torch.float16, enabled=use_fp16):
                    face = _generate(st, anim, source, sem)
                patch = _to_patch(face.float(), source) + source.delta
                mixed = source.base + source.alpha * (patch - source.base)
                seq = expand_frames(prev, mixed, step)
                prev = mixed[-1:]
                rois = (seq.clamp(0.0, 1.0) * 255.0 + 0.5).to(torch.uint8).permute(0, 2, 3, 1).cpu().numpy()
                for roi in rois[: total - written]:
                    canvas[y1:y2, x1:x2] = roi
                    proc.stdin.write(canvas.data)
                    written += 1
            while written < total:   # 간격 때문에 모자란 끝 프레임은 마지막 프레임으로 채운다
                proc.stdin.write(canvas.data)
                written += 1
        proc.stdin.close()
        code = proc.wait(timeout=120)
        err = _log_tail(log) if code != 0 else ""
    except (BrokenPipeError, OSError) as e:   # ffmpeg 이 먼저 죽음
        _reap(proc)
        raise RenderError(f"영상 인코딩 실패: {_log_tail(log) or e}") from e
    except BaseException:
        _reap(proc)
        raise
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        log.close()
    if code != 0:
        raise RenderError(f"영상 인코딩 실패(rc={code}): {err}")
    return total
