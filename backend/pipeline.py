"""
한 턴 파이프라인 — LLM(Gemini) → TTS(XTTS v2) → 토킹헤드(SadTalker) (TRD §3.2).

이 모듈은 UI·웹 프레임워크에 의존하지 않는다. 실패는 예외(LLMError·TTSError·AvatarError)로
올리고 세션 계층(session_manager)이 job.error 로 바꾼다. 각 단계의 실제 구현은
llm.py · tts.py · avatar.py 에 있다(LOG D23 모듈 분리).
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable

from avatar import AvatarError, animate_avatar, generate_idle_videos  # noqa: F401 (재노출)
from llm import LLMError, get_client  # noqa: F401 (재노출)
from tts import TTSError, synthesize_voice  # noqa: F401 (재노출)

HISTORY_TURNS = 10  # 문맥으로 보내는 최근 메시지 수 (FR-5)

# 단계 이름 — on_stage 콜백과 (D24) WS job_stage 가 같은 값을 쓴다.
STAGE_LLM = "llm"
STAGE_TTS = "tts"
STAGE_VIDEO = "video"


def generate_response(persona_prompt: str, conversation_history: list[dict]) -> str:
    """통화 응답을 생성한다.

    conversation_history 는 [{"role": "user"|"assistant", "content": str}] 이며 **마지막 항목이 지금
    사용자의 메시지**여야 한다(session_manager.submit_message 가 먼저 append). 예전 구현은 이
    메시지를 한 번 더 붙여 프롬프트에 두 번 들어갔다(LOG D22에서 수정).

    Raises:
        LLMError: 모든 키가 실패했거나 요청이 거부된 경우(사용자용 메시지).
    """
    recent = list(conversation_history or [])[-HISTORY_TURNS:]
    return get_client().generate(persona_prompt, recent, max_output_tokens=512)


@dataclass
class TurnResult:
    response_text: str
    audio_filename: str
    video_filename: str


def run_turn(
    *,
    persona_prompt: str,
    history: list[dict],
    ref_audio: str,
    source_image: str,
    out_dir: str,
    turn_id: str,
    on_stage: Callable[[str, str | None], None] | None = None,
) -> TurnResult:
    """한 턴을 실행해 out_dir 에 response_<turn_id>.wav / .mp4 를 만든다.

    on_stage(stage, response_text) 는 각 단계에 들어갈 때 불린다 — STAGE_TTS 부터는 응답 텍스트가
    함께 온다(호출부가 대화 기록에 넣거나 화면에 먼저 보여 줄 수 있다).
    """
    def stage(name: str, text: str | None = None) -> None:
        if on_stage is not None:
            on_stage(name, text)

    stage(STAGE_LLM)
    response_text = generate_response(persona_prompt, history)

    stage(STAGE_TTS, response_text)
    audio_filename = f"response_{turn_id}.wav"
    audio_path = os.path.join(out_dir, audio_filename)
    synthesize_voice(response_text, ref_audio, audio_path)

    stage(STAGE_VIDEO, response_text)
    video_filename = f"response_{turn_id}.mp4"
    animate_avatar(source_image, audio_path, output_path=os.path.join(out_dir, video_filename))

    return TurnResult(response_text, audio_filename, video_filename)
