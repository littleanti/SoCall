"""
AI 파이프라인: LLM 응답 생성 + TTS 음성 합성 + SadTalker 토킹헤드 영상 생성

이 모듈은 Streamlit에 의존하지 않습니다.
모든 에러는 예외로 발생시키며, UI 레이어에서 처리합니다.
"""

import os
import sys
import glob
import subprocess
import torch

from langchain_ollama import ChatOllama
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.output_parsers import StrOutputParser

from config import (
    LLM_MODEL, LLM_TEMPERATURE,
    TTS_MODEL, TTS_LANGUAGE,
    SADTALKER_DIR, SADTALKER_CHECKPOINT_DIR, SADTALKER_RESULT_DIR,
    TEMP_VOICE_PATH,
)

# TTS 라이브러리 (설치된 경우에만 로드)
try:
    from TTS.api import TTS
except ImportError:
    TTS = None


# ──────────────────────────────────────────────
# 모델 로딩 (캐싱)
# ──────────────────────────────────────────────

_tts_model = None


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


_llm = None


def get_llm():
    """LLM 인스턴스를 싱글턴으로 반환합니다."""
    global _llm
    if _llm is None:
        _llm = ChatOllama(model=LLM_MODEL, temperature=LLM_TEMPERATURE)
    return _llm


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

def generate_response(
    user_text: str,
    persona_prompt: str,
    conversation_history: list[dict] | None = None,
) -> str:
    """
    LLM 응답을 생성합니다.

    Args:
        user_text: 사용자 입력 텍스트
        persona_prompt: 페르소나 시스템 프롬프트
        conversation_history: 이전 대화 기록 [{"role": "user"|"assistant", "content": "..."}]

    Returns:
        AI 응답 텍스트
    """
    messages = [("system", persona_prompt)]

    # 이전 대화 맥락 추가 (최근 10턴)
    if conversation_history:
        recent = conversation_history[-10:]
        for msg in recent:
            role = "human" if msg["role"] == "user" else "ai"
            messages.append((role, msg["content"]))

    messages.append(("human", "{input}"))

    prompt = ChatPromptTemplate.from_messages(messages)
    chain = prompt | get_llm() | StrOutputParser()
    return chain.invoke({"input": user_text})


# ──────────────────────────────────────────────
# TTS 음성 합성
# ──────────────────────────────────────────────

def synthesize_voice(text: str, speaker_wav_path: str) -> str | None:
    """
    텍스트를 음성으로 변환합니다.

    Returns:
        생성된 wav 파일 경로, 실패 시 None
    """
    tts = get_tts_model()
    if tts is None:
        return None

    tts.tts_to_file(
        text=text,
        speaker_wav=speaker_wav_path,
        language=TTS_LANGUAGE,
        file_path=TEMP_VOICE_PATH,
    )
    return TEMP_VOICE_PATH


# ──────────────────────────────────────────────
# SadTalker 토킹헤드 영상 생성
# ──────────────────────────────────────────────

class AvatarError(Exception):
    """토킹헤드 영상 생성 관련 에러"""


def animate_avatar(source_image: str, driven_audio: str) -> str:
    """
    SadTalker를 호출하여 토킹헤드 영상을 생성합니다.
    사진 + 음성(wav) → 입이 움직이는 영상(mp4)

    Args:
        source_image: 원본 인물 사진 경로
        driven_audio: 음성 파일 경로 (.wav)

    Returns:
        생성된 mp4 파일 경로

    Raises:
        AvatarError: SadTalker 실행 실패 시
    """
    inference_script = os.path.join(SADTALKER_DIR, "inference.py")

    if not os.path.exists(inference_script):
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

    cmd = [
        sys.executable, inference_script,
        "--driven_audio", os.path.abspath(driven_audio),
        "--source_image", os.path.abspath(source_image),
        "--result_dir", SADTALKER_RESULT_DIR,
        "--checkpoint_dir", SADTALKER_CHECKPOINT_DIR,
        "--enhancer", "gfpgan",
        "--still",
        "--preprocess", "crop",
    ]

    try:
        result = subprocess.run(
            cmd, check=True, cwd=SADTALKER_DIR,
            capture_output=True, text=True,
        )
    except subprocess.CalledProcessError as e:
        stderr = e.stderr or "(stderr 없음)"
        raise AvatarError(
            f"SadTalker 실행 중 오류 발생:\n{stderr[-1000:]}"
        ) from e

    # 생성된 최신 영상 파일 찾기
    # SadTalker는 result_dir 하위에 날짜 폴더를 만들고 그 안에 mp4를 생성
    video_files = glob.glob(os.path.join(SADTALKER_RESULT_DIR, "**", "*.mp4"), recursive=True)
    if not video_files:
        raise AvatarError("영상 파일이 생성되지 않았습니다.")

    return max(video_files, key=os.path.getctime)
