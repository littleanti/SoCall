"""
AI 파이프라인: LLM 응답 생성 + TTS 음성 합성 + SadTalker 토킹헤드 영상 생성

이 모듈은 UI 프레임워크에 의존하지 않습니다.
모든 에러는 예외로 발생시키며, UI 레이어에서 처리합니다.
"""

import os
import sys
import shutil
import numpy as np
import soundfile as sf
import torch
from time import strftime

# TTS 0.22.0은 torch.load(weights_only=True) 미지원 — PyTorch 2.11+ 호환 우회
_orig_torch_load = torch.load
def _patched_torch_load(*args, **kwargs):
    kwargs["weights_only"] = False
    return _orig_torch_load(*args, **kwargs)
torch.load = _patched_torch_load

# torchaudio 2.11+: torchcodec 미설치 시 soundfile로 대체
import torchaudio
def _torchaudio_load_sf(uri, frame_offset=0, num_frames=-1, normalize=True,
                        channels_first=True, format=None, buffer_size=4096, backend=None):
    data, sr = sf.read(uri, start=frame_offset,
                       stop=frame_offset + num_frames if num_frames > 0 else None,
                       dtype="float32", always_2d=True)
    tensor = torch.from_numpy(data.T) if channels_first else torch.from_numpy(data)
    return tensor, sr
torchaudio.load = _torchaudio_load_sf

from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser

from config import (
    GEMINI_MODEL, OLLAMA_MODEL, OLLAMA_BASE_URL, LLM_TEMPERATURE, GEMINI_THINKING_BUDGET,
    TTS_MODEL, TTS_LANGUAGE,
    SADTALKER_DIR, SADTALKER_CHECKPOINT_DIR, SADTALKER_RESULT_DIR,
    SADTALKER_PREPROCESS,
    OUTPUT_DIR, IDLE_DURATION_SEC, NOISE_AMPLITUDE,
)

# TTS 라이브러리 (설치된 경우에만 로드)
try:
    from TTS.api import TTS
except ImportError:
    TTS = None

# SadTalker 내부 모듈 (sys.path에 추가하여 직접 import)
if os.path.isdir(SADTALKER_DIR):
    sys.path.insert(0, SADTALKER_DIR)
    try:
        from src.utils.preprocess import CropAndExtract
        from src.test_audio2coeff import Audio2Coeff
        from src.facerender.animate import AnimateFromCoeff
        from src.generate_batch import get_data
        from src.generate_facerender_batch import get_facerender_data
        from src.utils.init_path import init_path
        _SADTALKER_AVAILABLE = True
    except ImportError:
        _SADTALKER_AVAILABLE = False
else:
    _SADTALKER_AVAILABLE = False


# ──────────────────────────────────────────────
# 모델 로딩 (캐싱)
# ──────────────────────────────────────────────

_tts_model = None
# 화자 임베딩 캐시 (동일 ref_audio에 대해 재계산 생략)
_speaker_cache = {"path": None, "gpt_cond_latent": None, "speaker_embedding": None}


def get_tts_model():
    """TTS 모델을 싱글턴으로 로드합니다."""
    global _tts_model
    if _tts_model is not None:
        return _tts_model
    if TTS is None:
        return None
    device = "cuda" if torch.cuda.is_available() else "cpu"
    _tts_model = TTS(TTS_MODEL).to(device)
    return _tts_model


def get_speaker_latents(speaker_wav_path: str):
    """화자 임베딩을 캐싱하여 반환합니다. gpt_cond_len=30으로 더 정밀한 화자 특성 추출."""
    global _speaker_cache
    if _speaker_cache["path"] == speaker_wav_path:
        return _speaker_cache["gpt_cond_latent"], _speaker_cache["speaker_embedding"]

    tts = get_tts_model()
    if tts is None:
        return None, None

    gpt_cond_latent, speaker_embedding = tts.synthesizer.tts_model.get_conditioning_latents(
        audio_path=speaker_wav_path,
        gpt_cond_len=30,
        gpt_cond_chunk_len=4,
        max_ref_length=60,
    )
    _speaker_cache = {
        "path": speaker_wav_path,
        "gpt_cond_latent": gpt_cond_latent,
        "speaker_embedding": speaker_embedding,
    }
    return gpt_cond_latent, speaker_embedding


# ──────────────────────────────────────────────
# 하이브리드 LLM 제공자 (Gemini 기본 + Ollama 폴백)
# ──────────────────────────────────────────────
#
# 보안 주의:
#   - 전역 _llm 싱글톤은 제거되었습니다. 세션마다 다른 Gemini 키를 사용하므로
#     단일 전역 인스턴스를 캐시하면 한 사용자의 키가 다른 세션으로 유출됩니다.
#   - Ollama(폴백)는 키가 없으므로 무키 싱글톤 캐시가 안전합니다.
#   - api_key·프롬프트·응답은 절대 로그에 남기지 않습니다.


class LLMError(Exception):
    """LLM 응답 생성 관련 에러 (Gemini·Ollama 모두 실패 시)."""


_ollama_llm = None


def get_ollama_llm():
    """폴백 LLM(Ollama). 키가 없으므로 무키 싱글톤 캐시가 안전합니다."""
    global _ollama_llm
    if _ollama_llm is None:
        _ollama_llm = ChatOllama(model=OLLAMA_MODEL, temperature=LLM_TEMPERATURE, base_url=OLLAMA_BASE_URL)
    return _ollama_llm


def build_gemini_llm(api_key: str):
    """
    세션 키로 Gemini 클라이언트를 생성합니다 (호출마다 생성, 전역 캐시 금지).

    langchain_google_genai 는 지연(lazy) 임포트합니다 (TTS/SadTalker import guard와
    동일 패턴). 이렇게 하면 패키지가 아직 설치되지 않아도 Ollama 전용 동작이 가능하고,
    Gemini가 실제로 요청될 때만 명확한 에러를 발생시킵니다.
    """
    try:
        from langchain_google_genai import ChatGoogleGenerativeAI
    except ImportError as e:
        raise LLMError(
            "Gemini 사용을 위해 'langchain-google-genai' 패키지가 필요합니다. "
            "requirements.txt 설치 후 다시 시도하세요."
        ) from e

    kwargs = {
        "model": GEMINI_MODEL,
        "google_api_key": api_key,
        "temperature": LLM_TEMPERATURE,
    }

    # thinking budget 은 gemini-* 모델에만 적용 (gemma 계열은 미지원).
    # langchain-google-genai 는 thinking_budget 을 ChatGoogleGenerativeAI 의 *최상위
    # 생성자 파라미터*로 받습니다 (내부적으로 ThinkingConfig(thinking_budget=...) 로 구성 —
    # chat_models._build_thinking_config). thinking_budget=0 은 추론을 꺼 지연을 줄이며
    # (persora 가 gemini-3.1-flash-lite 에서 동일하게 사용), 검증된 네이티브 필드라
    # 생성자에서 안전하게 처리됩니다. 모델이 값을 무시하더라도 호출은 정상 동작하므로
    # '조용한 Ollama 강등' 위험이 없습니다.
    # 참고: Gemini 3+ 계열은 thinking_level 이 thinking_budget 보다 우선합니다(둘 다 주면
    # 경고). 여기서는 thinking_budget 만 설정하므로 그대로 전달됩니다.
    if GEMINI_MODEL.startswith("gemini-") and GEMINI_THINKING_BUDGET is not None:
        kwargs["thinking_budget"] = GEMINI_THINKING_BUDGET

    return ChatGoogleGenerativeAI(**kwargs)


def _classify_llm_error(exc: Exception) -> str:
    """
    persora gemini.ts(124-176) 에러 분류 이식.
    반환값: "auth" | "quota" | "timeout" | "network" | "server" | "unknown".
    폴백 여부 판단에 사용 (키·프롬프트·응답은 참조하지 않음).
    """
    msg = str(exc).lower()
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)

    def has(*keys):
        return any(k in msg for k in keys)

    # 인증 (400/403, API_KEY_INVALID 등)
    if status in (400, 401, 403) or has(
        "api_key", "api key", "permission", "unauthor", "forbidden",
        "invalid argument", "invalid_argument",
    ):
        return "auth"
    # 할당량/레이트리밋 (429)
    if status == 429 or has("quota", "rate limit", "resource_exhausted", "resource exhausted"):
        return "quota"
    # 타임아웃
    if has("timeout", "timed out", "deadline"):
        return "timeout"
    # 5xx 서버 오류
    if (isinstance(status, int) and 500 <= status < 600) or has(
        "internal", "unavailable", "503", "500", "502", "504",
    ):
        return "server"
    # 네트워크/연결
    if has("connection", "network", "dns", "ssl", "socket", "unreachable", "getaddrinfo"):
        return "network"
    return "unknown"


def _build_chain_messages(persona_prompt: str, conversation_history):
    """ChatPromptTemplate 메시지 리스트 구성 (제공자 무관)."""
    messages = [("system", persona_prompt)]
    if conversation_history:
        recent = conversation_history[-10:]
        for msg in recent:
            role = "human" if msg["role"] == "user" else "ai"
            messages.append((role, msg["content"]))
    messages.append(("human", "{input}"))
    return messages


# SadTalker 모델 싱글턴
_sadtalker_models = None
# 소스 이미지 3DMM 전처리 캐시 (동일 이미지 재사용)
_source_image_cache = {"path": None, "first_coeff_path": None, "crop_pic_path": None, "crop_info": None}


def get_sadtalker_models():
    """SadTalker 3개 모델(preprocess, audio2coeff, animate)을 싱글턴으로 로드합니다."""
    global _sadtalker_models
    if _sadtalker_models is not None:
        return _sadtalker_models

    if not _SADTALKER_AVAILABLE:
        return None

    device = "cuda" if torch.cuda.is_available() else "cpu"
    config_dir = os.path.join(SADTALKER_DIR, "src", "config")
    sadtalker_paths = init_path(SADTALKER_CHECKPOINT_DIR, config_dir, size=256, old_version=False, preprocess=SADTALKER_PREPROCESS)

    preprocess_model = CropAndExtract(sadtalker_paths, device)
    audio_to_coeff = Audio2Coeff(sadtalker_paths, device)
    animate_from_coeff = AnimateFromCoeff(sadtalker_paths, device)

    _sadtalker_models = {
        "preprocess": preprocess_model,
        "audio_to_coeff": audio_to_coeff,
        "animate_from_coeff": animate_from_coeff,
        "device": device,
    }
    return _sadtalker_models


# ──────────────────────────────────────────────
# 페르소나 구성
# ──────────────────────────────────────────────

def build_persona(chat_history: str) -> str:
    """대화 내역을 기반으로 페르소나 시스템 프롬프트를 생성합니다."""
    return f"""당신은 다음 대화 내역을 가진 인물 'A'입니다.
상대방은 당신을 그리워하는 노인입니다.

[가이드라인]
1. 대화 기록의 말투와 단어 선택을 재현하세요.
2. 따뜻하고 공감하는 태도를 유지하세요.
3. 답변은 2문장 이내로 짧게 하세요.

[대화 기록]
{chat_history[:2000]}"""


# ──────────────────────────────────────────────
# LLM 응답 생성
# ──────────────────────────────────────────────

def _invoke_chain(llm, persona_prompt, conversation_history, user_text) -> str:
    """기존 ChatPromptTemplate | llm | StrOutputParser 체인 (제공자 객체만 교체)."""
    messages = _build_chain_messages(persona_prompt, conversation_history)
    prompt = ChatPromptTemplate.from_messages(messages)
    chain = prompt | llm | StrOutputParser()
    return chain.invoke({"input": user_text})


def generate_response(
    user_text: str,
    persona_prompt: str,
    conversation_history: list[dict] | None = None,
    api_key: str | None = None,
) -> tuple[str, str]:
    """
    LLM 응답을 생성합니다.

    라우팅:
      - api_key 있음 → Gemini 시도. 인증(400/403)/네트워크/타임아웃/할당량(429)/5xx
        오류 시 Ollama 폴백(가능 시).
      - api_key 없음 → Ollama.
      - 둘 다 실패 → LLMError.

    Returns:
        (응답 텍스트, 사용 제공자 "gemini" | "ollama")
    """
    # 키 미입력 → 로컬 Ollama
    if not api_key:
        try:
            text = _invoke_chain(
                get_ollama_llm(), persona_prompt, conversation_history, user_text
            )
            return text, "ollama"
        except Exception as e:
            # 키·프롬프트·응답 미노출: 분류만 메시지에 포함.
            raise LLMError(
                f"로컬 모델(Ollama) 응답 생성에 실패했습니다 ({_classify_llm_error(e)}). "
                "Ollama 서버 기동 및 모델 설치 상태를 확인하세요."
            ) from e

    # 키 입력 → Gemini 시도
    try:
        gemini = build_gemini_llm(api_key)
        text = _invoke_chain(gemini, persona_prompt, conversation_history, user_text)
        return text, "gemini"
    except LLMError:
        # build_gemini_llm 의 패키지 미설치 등 — Ollama 폴백 시도로 넘어감.
        category = "unknown"
    except Exception as e:
        category = _classify_llm_error(e)

    # Gemini 실패 → Ollama 폴백
    try:
        text = _invoke_chain(
            get_ollama_llm(), persona_prompt, conversation_history, user_text
        )
        return text, "ollama"
    except Exception as e:
        raise LLMError(
            f"Gemini 호출 실패({category}) 후 로컬 모델(Ollama) 폴백도 실패했습니다. "
            "키 유효성 또는 Ollama 서버 상태를 확인하세요."
        ) from e


# ──────────────────────────────────────────────
# TTS 음성 합성
# ──────────────────────────────────────────────

def synthesize_voice(text: str, speaker_wav_path: str, output_path: str) -> str | None:
    """
    텍스트를 음성으로 변환합니다 (low-level API, 품질 최적화).

    Returns:
        생성된 wav 파일 경로, 실패 시 None
    """
    tts = get_tts_model()
    if tts is None:
        return None

    gpt_cond_latent, speaker_embedding = get_speaker_latents(speaker_wav_path)
    if gpt_cond_latent is None:
        return None

    out = tts.synthesizer.tts_model.inference(
        text=text,
        language=TTS_LANGUAGE,
        gpt_cond_latent=gpt_cond_latent,
        speaker_embedding=speaker_embedding,
        temperature=0.3,
        repetition_penalty=10.0,
        top_k=30,
        top_p=0.85,
        enable_text_splitting=True,
    )

    sf.write(output_path, out["wav"], tts.synthesizer.tts_model.config.audio.output_sample_rate)
    return output_path


# ──────────────────────────────────────────────
# Idle 영상용 무음 WAV 생성
# ──────────────────────────────────────────────

def generate_near_silent_wav(
    output_path: str,
    duration_sec: float = IDLE_DURATION_SEC,
    amplitude: float = NOISE_AMPLITUDE,
    sample_rate: int = 16000,
    seed: int = 0,
) -> str:
    """저진폭 화이트노이즈 WAV를 생성합니다 (idle 영상 구동용)."""
    rng = np.random.default_rng(seed)
    samples = int(duration_sec * sample_rate)
    noise = (rng.standard_normal(samples) * amplitude).astype(np.float32)
    sf.write(output_path, noise, sample_rate)
    return output_path


def generate_idle_videos(
    source_image: str,
    output_dir: str,
    count: int = 3,
) -> list[str]:
    """
    idle 영상을 여러 개 생성합니다.
    각각 다른 seed의 무음 WAV로 미세한 변형을 줍니다.

    Returns:
        생성된 mp4 파일 경로 리스트
    """
    idle_videos = []
    for i in range(count):
        wav_path = os.path.join(output_dir, f"idle_{i}.wav")
        generate_near_silent_wav(wav_path, seed=i * 42)
        video_path = animate_avatar(source_image, wav_path, output_path=os.path.join(output_dir, f"idle_{i}.mp4"))
        idle_videos.append(video_path)
    return idle_videos


# ──────────────────────────────────────────────
# SadTalker 토킹헤드 영상 생성
# ──────────────────────────────────────────────

class AvatarError(Exception):
    """토킹헤드 영상 생성 관련 에러"""


def _get_ffmpeg_exe() -> str:
    """재인코딩용 ffmpeg 실행 파일. 번들 imageio-ffmpeg 우선, 없으면 PATH 의 ffmpeg."""
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _transcode_to_h264(src: str, dst: str) -> bool:
    """src 영상을 브라우저 호환(H.264 yuv420p + faststart)으로 재인코딩해 dst 에 쓴다.

    WHY: SadTalker full(pasteback) 경로는 OpenCV VideoWriter(MP4V=MPEG-4 Part 2)로
    영상을 쓰고 mux 단계도 `-vcodec copy` 라, 최종 mp4 코덱이 mp4v 가 된다. Windows Media
    Player 는 시스템 코덱으로 재생하지만 Chromium(브라우저)·VSCode 프리뷰는 H.264/VP9/AV1
    만 디코딩하므로 검은 화면이 된다. crop 경로(imageio→libx264)는 H.264 라 영향 없음.
    여기서 최종 산출물을 H.264 yuv420p 로 정규화해 모든 재생기에서 보이게 한다.

    성공 시 True, 실패 시 False(호출부가 원본 move 로 폴백).
    """
    import subprocess
    ff = _get_ffmpeg_exe()
    cmd = [
        ff, "-y", "-hide_banner", "-loglevel", "error",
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


def animate_avatar(source_image: str, driven_audio: str, output_path: str | None = None) -> str:
    """
    SadTalker 모델을 직접 호출하여 토킹헤드 영상을 생성합니다.

    Args:
        source_image: 원본 인물 사진 경로
        driven_audio: 음성 파일 경로 (.wav)
        output_path: 출력 mp4 경로 (None이면 자동 생성)

    Returns:
        생성된 mp4 파일 경로

    Raises:
        AvatarError: SadTalker 실행 실패 시
    """
    global _source_image_cache

    if not _SADTALKER_AVAILABLE:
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

        # 소스 이미지 3DMM 전처리 (동일 이미지면 캐시 재사용)
        if _source_image_cache["path"] != pic_path:
            first_frame_dir = os.path.join(save_dir, "first_frame_dir")
            os.makedirs(first_frame_dir, exist_ok=True)
            first_coeff_path, crop_pic_path, crop_info = preprocess_model.generate(
                pic_path, first_frame_dir, SADTALKER_PREPROCESS, source_image_flag=True, pic_size=256
            )
            if first_coeff_path is None:
                raise AvatarError("소스 이미지에서 얼굴을 검출할 수 없습니다.")

            cache_dir = os.path.join(OUTPUT_DIR, "_source_cache")
            os.makedirs(cache_dir, exist_ok=True)
            cached_coeff = shutil.copy2(first_coeff_path, cache_dir)
            cached_crop = shutil.copy2(crop_pic_path, cache_dir)

            _source_image_cache = {
                "path": pic_path,
                "first_coeff_path": cached_coeff,
                "crop_pic_path": cached_crop,
                "crop_info": crop_info,
            }
        else:
            first_coeff_path = _source_image_cache["first_coeff_path"]
            crop_pic_path = _source_image_cache["crop_pic_path"]
            crop_info = _source_image_cache["crop_info"]

        # audio → coefficients
        batch = get_data(first_coeff_path, audio_path, device, ref_eyeblink_coeff_path=None, still=True)
        coeff_path = audio_to_coeff.generate(batch, save_dir, pose_style=0, ref_pose_coeff_path=None)

        # coefficients → video
        data = get_facerender_data(
            coeff_path, crop_pic_path, first_coeff_path, audio_path,
            batch_size=1, expression_scale=1.0, still_mode=True, preprocess=SADTALKER_PREPROCESS, size=256,
        )
        result = animate_from_coeff.generate(
            data, save_dir, pic_path, crop_info,
            enhancer=None, background_enhancer=None, preprocess=SADTALKER_PREPROCESS, img_size=256,
        )

        final_path = output_path or (save_dir + ".mp4")
        os.makedirs(os.path.dirname(os.path.abspath(final_path)), exist_ok=True)
        # 브라우저 호환을 위해 H.264 로 재인코딩 (full 경로 산출물은 mp4v 라 브라우저/VSCode 에서
        # 검은 화면). 실패 시 원본을 그대로 이동(최소한 네이티브 플레이어에서는 재생 가능).
        if _transcode_to_h264(result, final_path):
            try:
                os.remove(result)
            except OSError:
                pass
        else:
            shutil.move(result, final_path)

        # 임시 파일 정리
        shutil.rmtree(save_dir, ignore_errors=True)

        return final_path

    except AvatarError:
        raise
    except Exception as e:
        raise AvatarError(f"SadTalker 실행 중 오류 발생:\n{str(e)[-1000:]}") from e
