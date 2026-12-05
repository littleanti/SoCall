"""
TTS 음성 합성 — Coqui XTTS v2 목소리 복제 (TRD §3.2).

TTS 라이브러리(torch 포함)는 첫 사용 때 import 한다 — 서버 기동·테스트가 GPU 스택에 묶이지 않게(LOG D23).
"""

from __future__ import annotations

import os
import re
import threading
from collections import OrderedDict

import numpy as np
import soundfile as sf

import compat
from config import TTS_MODEL, TTS_LANGUAGE, TTS_SPEED
from media import normalize_peak, voiced_intervals


class TTSError(Exception):
    """음성 합성 실패(사용자에게 보여도 되는 메시지)."""


_tts_model = None
_tts_unavailable = False
_load_lock = threading.Lock()
# 화자 임베딩 LRU 캐시 — 키 (경로, mtime). 세션 여럿이 번갈아도 다시 계산하지 않는다 (LOG D25)
SPEAKER_CACHE_SIZE = 8
_speaker_cache: OrderedDict = OrderedDict()
_speaker_lock = threading.Lock()


# ──────────────────────────────────────────────
# 텍스트 정규화 · 오디오 후처리 (LOG D25)
# ──────────────────────────────────────────────

_THINK_RE = re.compile(r"<think>.*?</think>", re.S | re.I)
_MD_RE = re.compile(r"[*_`#|\[\]]+")
_QUOTE_RE = re.compile(r"^\s*>+\s?", re.M)          # 줄 앞 인용 기호만 — "3 > 2" 는 남긴다
_RANGE_RE = re.compile(r"(\d)\s*~\s*(\d)")          # 1~2시간 → 1에서 2시간
_SLANG = (("ㄴㄴ", " 아니 "), ("ㅇㅇ", " 응 "), ("ㅇㅋ", " 오케이 "))
_EMOJI_RE = re.compile("[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0000FE0F\U0000200D\U00002B50\U00002764]+")
_LAUGH_RE = re.compile(r"[ㅋㅎ]{2,}")
_CRY_RE = re.compile(r"[ㅠㅜ]{2,}")
_JAMO_RE = re.compile(r"[ㄱ-ㅎㅏ-ㅣ]+")
_REPEAT_PUNCT_RE = re.compile(r"([!?.,])\1+")


def normalize_tts_text(text: str) -> str:
    """TTS가 소리 내어 읽을 수 있게 다듬는다 — 화면에 보이는 응답 텍스트는 그대로 둔다.

    think 태그·마크다운 기호·이모지 제거, ㅋㅋ/ㅎㅎ → "하하", ㅠㅠ·홀로 쓴 자모·물결 제거, 반복 문장부호 축약.
    """
    t = _THINK_RE.sub(" ", text)
    t = _QUOTE_RE.sub("", t)
    t = _MD_RE.sub(" ", t)
    t = _RANGE_RE.sub(r"\1에서 \2", t)
    for k, v in _SLANG:
        t = t.replace(k, v)
    t = _EMOJI_RE.sub(" ", t)
    t = _LAUGH_RE.sub(" 하하 ", t)
    t = _CRY_RE.sub(" ", t)
    t = _JAMO_RE.sub(" ", t)
    t = t.replace("~", " ")
    t = _REPEAT_PUNCT_RE.sub(r"\1", t)
    t = re.sub(r"\s+", " ", t).strip()
    t = re.sub(r"\s+([!?.,])", r"\1", t)
    return t or "네."


def postprocess_tts_audio(wav, sr: int) -> np.ndarray:
    """합성 음성의 앞뒤 무음을 덜고(앞 30ms·뒤 80ms 여유), 피크 −1dBFS, 10ms 페이드 인/아웃."""
    y = np.asarray(wav, dtype=np.float32).reshape(-1)
    spans = voiced_intervals(y, top_db=40.0, frame_length=1024, hop_length=256)
    if spans:
        y = y[max(0, spans[0][0] - int(0.03 * sr)):min(y.size, spans[-1][1] + int(0.08 * sr))]
    y = normalize_peak(y, -1.0)
    fade = min(int(0.01 * sr), y.size // 2)
    if fade > 0:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        y = y.copy()
        y[:fade] *= ramp
        y[-fade:] *= ramp[::-1]
    return y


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
    try:
        key = (os.path.abspath(speaker_wav_path), os.path.getmtime(speaker_wav_path))
    except OSError:
        key = (os.path.abspath(speaker_wav_path), None)
    with _speaker_lock:
        if key in _speaker_cache:
            _speaker_cache.move_to_end(key)
            return _speaker_cache[key]

    tts = get_tts_model()
    if tts is None:
        return None, None

    gpt_cond_latent, speaker_embedding = tts.synthesizer.tts_model.get_conditioning_latents(
        audio_path=speaker_wav_path,
        gpt_cond_len=30,
        gpt_cond_chunk_len=4,
        max_ref_length=60,
    )
    with _speaker_lock:
        _speaker_cache[key] = (gpt_cond_latent, speaker_embedding)
        _speaker_cache.move_to_end(key)
        while len(_speaker_cache) > SPEAKER_CACHE_SIZE:
            _speaker_cache.popitem(last=False)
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
        text=normalize_tts_text(text),
        language=TTS_LANGUAGE,
        gpt_cond_latent=gpt_cond_latent,
        speaker_embedding=speaker_embedding,
        temperature=0.3,
        repetition_penalty=10.0,
        top_k=30,
        top_p=0.85,
        enable_text_splitting=True,
        speed=TTS_SPEED,
    )

    sr = tts.synthesizer.tts_model.config.audio.output_sample_rate
    # PCM_16 — float32 대비 용량 절반(모바일 다운로드), 후처리로 클리핑·앞뒤 무음 제거 (LOG D25)
    sf.write(output_path, postprocess_tts_audio(out["wav"], sr), sr, subtype="PCM_16")
    return output_path
