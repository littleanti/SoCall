"""
TTS 음성 합성 — Coqui XTTS v2 목소리 복제 (TRD §3.2).

TTS 라이브러리(torch 포함)는 첫 사용 때 import 한다 — 서버 기동·테스트가 GPU 스택에 묶이지 않게(LOG D23).
"""

from __future__ import annotations

import threading

import soundfile as sf

import compat
from config import TTS_MODEL, TTS_LANGUAGE


class TTSError(Exception):
    """음성 합성 실패(사용자에게 보여도 되는 메시지)."""


_tts_model = None
_tts_unavailable = False
_load_lock = threading.Lock()
# 화자 임베딩 캐시 (동일 ref_audio 에 대해 재계산 생략)
_speaker_cache = {"path": None, "gpt_cond_latent": None, "speaker_embedding": None}


def get_tts_model():
    """XTTS v2 모델 싱글턴(cuda 우선). TTS 라이브러리가 없으면 None."""
    global _tts_model, _tts_unavailable
    if _tts_model is not None or _tts_unavailable:
        return _tts_model
    with _load_lock:
        if _tts_model is not None or _tts_unavailable:
            return _tts_model
        compat.apply()
        try:
            from TTS.api import TTS
        except ImportError:
            _tts_unavailable = True
            return None
        import torch
        device = "cuda" if torch.cuda.is_available() else "cpu"
        _tts_model = TTS(TTS_MODEL).to(device)
        return _tts_model


def get_speaker_latents(speaker_wav_path: str):
    """화자 임베딩을 캐싱하여 반환한다. gpt_cond_len=30 으로 더 정밀한 화자 특성 추출."""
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


def synthesize_voice(text: str, speaker_wav_path: str, output_path: str) -> str:
    """텍스트를 목소리 샘플의 음색으로 읽어 output_path(wav)에 쓴다.

    Raises:
        TTSError: TTS 모델·화자 임베딩을 준비하지 못한 경우.
    """
    tts = get_tts_model()
    if tts is None:
        raise TTSError("음성 합성 모델(Coqui TTS)을 불러오지 못했어요. 서버 설치를 확인해 주세요.")

    gpt_cond_latent, speaker_embedding = get_speaker_latents(speaker_wav_path)
    if gpt_cond_latent is None:
        raise TTSError("목소리 샘플을 분석하지 못했어요.")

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
