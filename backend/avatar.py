"""
토킹헤드 영상 — SadTalker 직접 호출 + idle 영상 생성 (TRD §3.2).

SadTalker 내부 모듈(torch 포함)은 첫 사용 때 import 한다 — 서버 기동·테스트가 GPU 스택에 묶이지
않게(LOG D23). 사용 가능 여부도 그때 판정한다(없으면 AvatarError 로 안내).
"""

from __future__ import annotations

import logging
import os
import shutil
import sys
import threading
import uuid
from collections import OrderedDict
from time import strftime

import numpy as np
import soundfile as sf

import compat
from config import (
    SADTALKER_DIR, SADTALKER_CHECKPOINT_DIR, SADTALKER_RESULT_DIR, SADTALKER_PREPROCESS,
    OUTPUT_DIR, IDLE_DURATION_SEC, NOISE_AMPLITUDE, SADTALKER_BATCH_SIZE, SADTALKER_ENHANCER,
    FAST_RENDER, RENDER_FRAME_STEP, IDLE_VIDEO_COUNT, IDLE_SWAY_YAW, IDLE_SWAY_PITCH, IDLE_SWAY_ROLL,
)
from media import make_palindrome_loop, transcode_to_h264
import render

logger = logging.getLogger(__name__)


class AvatarError(Exception):
    """토킹헤드 영상 생성 관련 에러(사용자에게 보여도 되는 메시지)."""


class FaceNotFoundError(AvatarError):
    """사진에서 얼굴을 찾지 못함 — 서버 문제가 아니라 사진을 바꿔야 하는 경우."""


# ──────────────────────────────────────────────
# SadTalker 모듈·모델 로딩 (지연, 싱글턴)
# ──────────────────────────────────────────────

_st = None                 # SadTalker 내부 함수/클래스 묶음(dict). import 실패면 False
_sadtalker_models = None
_load_lock = threading.Lock()
# 소스 이미지 3DMM 전처리 캐시 (동일 이미지 재사용)
# 소스 3DMM LRU 캐시 — 키 (경로, mtime), 값은 세션 폴더 _3dmm/ 의 파일 (LOG D25, 예전엔 1개짜리)
SOURCE_CACHE_SIZE = 8
_source_cache: "OrderedDict" = OrderedDict()
_source_lock = threading.Lock()


def _sadtalker_modules():
    """SadTalker 내부 모듈을 import 해 dict 로 돌려준다. 없으면 None."""
    global _st
    if _st is None:
        with _load_lock:
            if _st is None:
                _st = _import_sadtalker()
    return _st or None


def fast_render_unavailable() -> bool:
    """SadTalker 모듈을 이미 불러왔는데 고속 경로를 쓸 수 없으면 True(설치 없음·keypoint_transformation import 실패).

    import 하지 않는다 — 요청 스레드(start_call)에서 부른다. 아직 안 불러왔으면 모르는 것이라 False.
    """
    st = _st
    return st is False or (isinstance(st, dict) and st.get("keypoint_transformation") is None)


def _import_sadtalker():
    if not os.path.isdir(SADTALKER_DIR):
        return False
    compat.apply()
    if SADTALKER_DIR not in sys.path:
        sys.path.insert(0, SADTALKER_DIR)
    try:
        from src.utils.preprocess import CropAndExtract
        from src.test_audio2coeff import Audio2Coeff
        from src.facerender.animate import AnimateFromCoeff
        from src.generate_batch import get_data
        from src.generate_facerender_batch import get_facerender_data
        from src.utils.init_path import init_path
    except ImportError:
        return False
    try:   # 고속 경로(render.py)만 쓴다 — 없으면 None 으로 두어 고속 경로가 실패 → 기존 경로로 폴백(기존 경로는 살린다)
        from src.facerender.modules.make_animation import keypoint_transformation
    except ImportError:
        logger.warning("SadTalker keypoint_transformation import failed — fast render disabled, using the stock path")
        keypoint_transformation = None
    return {
        "CropAndExtract": CropAndExtract,
        "Audio2Coeff": Audio2Coeff,
        "AnimateFromCoeff": AnimateFromCoeff,
        "get_data": get_data,
        "get_facerender_data": get_facerender_data,
        "init_path": init_path,
        "keypoint_transformation": keypoint_transformation,
    }


def get_sadtalker_models():
    """SadTalker 3개 모델(preprocess, audio2coeff, animate)을 싱글턴으로 로드한다. 불가하면 None."""
    global _sadtalker_models
    if _sadtalker_models is not None:
        return _sadtalker_models
    st = _sadtalker_modules()
    if st is None:
        return None
    with _load_lock:
        if _sadtalker_models is not None:
            return _sadtalker_models
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        config_dir = os.path.join(SADTALKER_DIR, "src", "config")
        paths = st["init_path"](SADTALKER_CHECKPOINT_DIR, config_dir, size=256, old_version=False,
                                preprocess=SADTALKER_PREPROCESS)
        _sadtalker_models = {
            "preprocess": st["CropAndExtract"](paths, device),
            "audio_to_coeff": st["Audio2Coeff"](paths, device),
            "animate_from_coeff": st["AnimateFromCoeff"](paths, device),
            "device": device,
        }
        return _sadtalker_models


# ──────────────────────────────────────────────
# 토킹헤드 영상
# ──────────────────────────────────────────────

def _source_key(pic_path: str):
    try:
        return (pic_path, os.path.getmtime(pic_path))
    except OSError:
        return (pic_path, None)


def _get_source_cache(pic_path: str):
    """(first_coeff_path, crop_pic_path, crop_info) 또는 None. 파일이 지워졌으면(세션 만료) 버린다."""
    key = _source_key(pic_path)
    with _source_lock:
        hit = _source_cache.get(key)
        if hit is None:
            return None
        if not (os.path.exists(hit[0]) and os.path.exists(hit[1])):
            del _source_cache[key]
            return None
        _source_cache.move_to_end(key)
        return hit


def _put_source_cache(pic_path: str, value) -> None:
    with _source_lock:
        _source_cache[_source_key(pic_path)] = value
        while len(_source_cache) > SOURCE_CACHE_SIZE:
            _source_cache.popitem(last=False)


# 고속 경로용 소스 계산물(GPU 텐서) LRU — 키는 3DMM 캐시와 같다 (LOG D30)
_render_cache: "OrderedDict" = OrderedDict()


def _render_source(models, st, pic_path: str, first_coeff_path: str, crop_pic_path: str, crop_info):
    key = _source_key(pic_path)
    with _source_lock:
        hit = _render_cache.get(key)
        if hit is not None:
            _render_cache.move_to_end(key)
            return hit
    value = render.build_source(models, st, pic_path, first_coeff_path, crop_pic_path, crop_info)
    with _source_lock:
        _render_cache[key] = value
        while len(_render_cache) > SOURCE_CACHE_SIZE:
            _render_cache.popitem(last=False)
    return value


def _source_3dmm(preprocess_model, pic_path: str, work_dir: str):
    """소스 사진 3DMM 전처리 → (first_coeff_path, crop_pic_path, crop_info). 같은 사진이면 LRU 캐시에서.

    Raises:
        FaceNotFoundError: 사진에서 얼굴을 찾지 못함.
    """
    cached = _get_source_cache(pic_path)
    if cached is not None:
        return cached
    first_frame_dir = os.path.join(work_dir, "first_frame_dir")
    os.makedirs(first_frame_dir, exist_ok=True)
    first_coeff_path, crop_pic_path, crop_info = preprocess_model.generate(
        pic_path, first_frame_dir, SADTALKER_PREPROCESS, source_image_flag=True, pic_size=256
    )
    if first_coeff_path is None:
        raise FaceNotFoundError("사진에서 얼굴을 찾지 못했어요. 정면 얼굴이 잘 보이는 사진을 올려 주세요.")

    # 사진 옆(세션 폴더)에 보관 — 세션이 지워지면 함께 지워진다
    cache_dir = os.path.join(os.path.dirname(pic_path), "_3dmm")
    os.makedirs(cache_dir, exist_ok=True)
    value = (shutil.copy2(first_coeff_path, cache_dir), shutil.copy2(crop_pic_path, cache_dir), crop_info)
    _put_source_cache(pic_path, value)
    return value


def animate_avatar(source_image: str, driven_audio: str, output_path: str | None = None,
                   frame_step: int = RENDER_FRAME_STEP) -> str:
    """사진(source_image)을 음성(driven_audio)에 맞춰 말하게 한 mp4 경로를 돌려준다.

    고속 경로(render.py, LOG D30)를 먼저 쓰고, 실패하면 기존 SadTalker 경로로 폴백한다(`SOCALL_FAST_RENDER=0` 이면 항상 기존 경로).
    frame_step 은 고속 경로에서만 쓴다(N프레임마다 하나만 생성). 기본값 RENDER_FRAME_STEP 은 idle 루프에도
    같이 걸린다(generate_idle_videos 는 render_video 를 같은 값으로 부르고, 예전 방식 폴백은 이 함수를 부른다).

    Raises:
        AvatarError: SadTalker 미설치·체크포인트 없음·얼굴 미검출·실행 실패.
    """

    st = _sadtalker_modules()
    if st is None:
        raise AvatarError(
            f"SadTalker를 찾을 수 없습니다.\n"
            f"설정된 경로: {SADTALKER_DIR}\n"
            f"다음 명령으로 설치하세요:\n"
            f"  git clone https://github.com/OpenTalker/SadTalker.git"
        )
    if not os.path.exists(SADTALKER_CHECKPOINT_DIR):
        raise AvatarError(
            f"SadTalker 체크포인트를 찾을 수 없습니다.\n"
            f"경로: {SADTALKER_CHECKPOINT_DIR}\n"
            f"SadTalker/checkpoints/ 에 모델 가중치를 다운로드하세요."
        )

    try:
        models = get_sadtalker_models()
        if models is None:
            raise AvatarError("SadTalker 모델 로딩에 실패했습니다.")

        preprocess_model = models["preprocess"]
        audio_to_coeff = models["audio_to_coeff"]
        animate_from_coeff = models["animate_from_coeff"]
        device = models["device"]

        pic_path = os.path.abspath(source_image)
        audio_path = os.path.abspath(driven_audio)
        save_dir = os.path.join(SADTALKER_RESULT_DIR, strftime("%Y_%m_%d_%H.%M.%S"))
        os.makedirs(save_dir, exist_ok=True)

        first_coeff_path, crop_pic_path, crop_info = _source_3dmm(preprocess_model, pic_path, save_dir)

        final_path = output_path or (save_dir + ".mp4")
        os.makedirs(os.path.dirname(os.path.abspath(final_path)), exist_ok=True)

        if FAST_RENDER and st.get("keypoint_transformation") is not None:   # import 가 안 됐으면 시도하지 않는다(턴마다 실패 로그 방지)
            try:
                source = _render_source(models, st, pic_path, first_coeff_path, crop_pic_path, crop_info)
                coeff = render.audio_to_coeff(models, st, source, first_coeff_path, audio_path)
                render.render_video(models, st, source, coeff, audio_path, final_path, frame_step=frame_step)
                shutil.rmtree(save_dir, ignore_errors=True)
                return final_path
            except Exception:   # 어떤 실패든 기존 경로로 — 느려도 응답은 나간다
                logger.exception("fast render failed — falling back to the stock SadTalker path")

        # audio → coefficients
        batch = st["get_data"](first_coeff_path, audio_path, device, ref_eyeblink_coeff_path=None, still=True)
        coeff_path = audio_to_coeff.generate(batch, save_dir, pose_style=0, ref_pose_coeff_path=None)

        # coefficients → video
        data = st["get_facerender_data"](
            coeff_path, crop_pic_path, first_coeff_path, audio_path,
            batch_size=SADTALKER_BATCH_SIZE, expression_scale=1.0, still_mode=True, preprocess=SADTALKER_PREPROCESS,
            size=256,
        )
        result = animate_from_coeff.generate(
            data, save_dir, pic_path, crop_info,
            enhancer=SADTALKER_ENHANCER, background_enhancer=None, preprocess=SADTALKER_PREPROCESS, img_size=256,
        )

        # 브라우저 호환을 위해 H.264 로 재인코딩 (full 경로 산출물은 mp4v 라 브라우저/VSCode 에서
        # 검은 화면). 실패 시 원본을 그대로 이동(최소한 네이티브 플레이어에서는 재생 가능).
        if transcode_to_h264(result, final_path):
            try:
                os.remove(result)
            except OSError:
                pass
        else:
            shutil.move(result, final_path)

        shutil.rmtree(save_dir, ignore_errors=True)
        return final_path

    except AvatarError:
        raise
    except Exception as e:
        raise AvatarError(f"SadTalker 실행 중 오류 발생:\n{str(e)[-1000:]}") from e


# ──────────────────────────────────────────────
# Idle 영상
# ──────────────────────────────────────────────

LEGACY_IDLE_SEC = 3.0   # 예전 방식 폴백은 검증된 예전 길이 그대로 — 잡음 구동은 길수록 떨림만 길고 기존 경로에선 느리다


def generate_near_silent_wav(
    output_path: str,
    duration_sec: float = LEGACY_IDLE_SEC,
    amplitude: float = NOISE_AMPLITUDE,
    sample_rate: int = 16000,
    seed: int = 0,
) -> str:
    """저진폭 화이트노이즈 WAV를 생성한다 (idle 영상 구동용)."""
    rng = np.random.default_rng(seed)
    samples = int(duration_sec * sample_rate)
    noise = (rng.standard_normal(samples) * amplitude).astype(np.float32)
    sf.write(output_path, noise, sample_rate)
    return output_path


def _render_idle_loop(st: dict, source_image: str, video_path: str) -> None:
    """음성 없이 만든 계수로 한 개짜리 주기 루프(무음 mp4)를 고속 경로로 그린다 (LOG D31). 실패하면 예외."""
    models = get_sadtalker_models()
    if models is None:
        raise AvatarError("SadTalker 모델 로딩에 실패했습니다.")
    pic_path = os.path.abspath(source_image)
    work_dir = os.path.join(SADTALKER_RESULT_DIR, f"idle_{uuid.uuid4().hex[:8]}")   # 3DMM 캐시가 없을 때만 쓴다
    try:
        first_coeff_path, crop_pic_path, crop_info = _source_3dmm(models["preprocess"], pic_path, work_dir)
        source = _render_source(models, st, pic_path, first_coeff_path, crop_pic_path, crop_info)
        coeff = render.idle_coeff(models, st, source, first_coeff_path, IDLE_DURATION_SEC,
                                  yaw=IDLE_SWAY_YAW, pitch=IDLE_SWAY_PITCH, roll=IDLE_SWAY_ROLL,
                                  frame_step=RENDER_FRAME_STEP)
        render.render_video(models, st, source, coeff, None, video_path, frame_step=RENDER_FRAME_STEP)
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def _legacy_idle_video(source_image: str, output_dir: str, i: int) -> str:
    """예전 방식 idle(LOG D25) — 저진폭 잡음 wav 로 말하게 한 3초 영상 + 역방향을 붙인 팰린드롬."""
    wav_path = os.path.join(output_dir, f"idle_{i}.wav")
    generate_near_silent_wav(wav_path, duration_sec=LEGACY_IDLE_SEC, seed=i * 42)
    forward = os.path.join(output_dir, f"idle_{i}_fwd.mp4")
    video_path = os.path.join(output_dir, f"idle_{i}.mp4")
    animate_avatar(source_image, wav_path, output_path=forward)
    # 정방향 + 역방향 → 반복 재생해도 마지막 프레임이 첫 프레임으로 이어진다 (LOG D25). 실패하면 정방향만.
    if make_palindrome_loop(forward, video_path):
        os.remove(forward)
    else:
        os.replace(forward, video_path)
    return video_path


def generate_idle_videos(source_image: str, output_dir: str, count: int = IDLE_VIDEO_COUNT, on_video=None,
                         fallback: bool = True, legacy_paths: list | None = None) -> list[str]:
    """idle 영상 count 개(idle_{i}.mp4)를 만든다 — 음성 없이 만든 계수로 그린 한 개짜리 주기 루프(LOG D31).

    고속 경로가 꺼졌거나(import 실패 포함) 새 방식이 실패하면 그 영상은 예전 방식(잡음 + 팰린드롬)으로 만든다.
    fallback=False 면 예전 방식으로 가지 않고 예외를 낸다 — 예전 idle 을 가진 연락처를 다시 만들 때, 예전 방식으로
    다시 만드는 것은 의미가 없다(실패하면 예전 것을 그대로 쓴다).
    legacy_paths 에 list 를 주면 예전 방식으로 만든 영상 경로를 거기에 넣는다 — 호출부가 판(idle_version)을 정한다.
    on_video(done_count) 는 영상 하나가 끝날 때마다 불린다(준비 화면 진행률, LOG D24).
    """
    st = _sadtalker_modules()
    fast = FAST_RENDER and st is not None and st.get("keypoint_transformation") is not None
    idle_videos = []
    for i in range(count):
        video_path = os.path.join(output_dir, f"idle_{i}.mp4")
        made = False
        if fast:
            try:
                _render_idle_loop(st, source_image, video_path)
                made = True
            except FaceNotFoundError:   # 예전 방식도 같은 사진이라 똑같이 실패한다
                raise
            except Exception:
                if not fallback:
                    raise
                logger.exception("idle loop render failed — falling back to the noise + palindrome clip")
        if not made:
            if not fallback:
                raise AvatarError("고속 렌더 경로를 쓸 수 없어 idle 루프를 만들지 못했어요")
            _legacy_idle_video(source_image, output_dir, i)
            if legacy_paths is not None:
                legacy_paths.append(video_path)
        idle_videos.append(video_path)
        if on_video is not None:
            on_video(len(idle_videos))
    return idle_videos
