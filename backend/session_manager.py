"""
세션 및 백그라운드 작업 관리

각 세션은 고유 디렉토리를 가지며, 파이프라인 작업은
ThreadPoolExecutor를 통해 GPU 직렬화됩니다.
"""

import os
import shutil
import time
import uuid
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Lock

from config import SESSION_DIR, IDLE_VIDEO_COUNT, PERSONA_ANALYSIS_MAX_CHARS
from pipeline import (
    build_persona,
    build_call_persona_prompt,
    analyze_persona,
    parse_kakao_chat_tail,
    PersonaAnalysis,
    LLMError,
    generate_response,
    synthesize_voice,
    animate_avatar,
    generate_idle_videos,
    AvatarError,
)

logger = logging.getLogger(__name__)


@dataclass
class Job:
    job_id: str
    status: str = "pending"  # pending → processing → done | error
    response_text: str | None = None
    video_filename: str | None = None
    audio_filename: str | None = None
    error: str | None = None
    llm_provider: str | None = None  # "gemini" | "ollama" (상태 표시용, 선택)


@dataclass
class Session:
    session_id: str
    session_dir: str
    persona: str
    source_image: str
    ref_audio: str
    idle_videos: list[str] = field(default_factory=list)
    conversation_history: list[dict] = field(default_factory=list)
    jobs: dict[str, Job] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    # in-memory 전용: 디스크(SESSION_DIR)·로그·API 응답에 절대 기록하지 않음 (DR-3).
    api_key: str | None = None
    # ── Phase 7 페르소나 분석 (모두 in-memory 전용, DR-6/7/8) ──
    name: str = ""                         # 상대방(아바타) 이름
    my_name: str = ""                      # 나(노인 사용자) 이름
    persona_fields: dict | None = None     # 분석된 other_persona (응답·디스크·로그 미기록)
    my_persona_fields: dict | None = None  # 분석된 my_persona (있을 때만)
    persona_provider: str | None = None    # "gemini"|"ollama"|None(정적 폴백)
    persona_analyzed: bool = False         # True=분석 성공, False=정적 폴백


class SessionManager:
    def __init__(self):
        self._sessions: dict[str, Session] = {}
        self._lock = Lock()
        # GPU 작업 직렬화: max_workers=1
        self._executor = ThreadPoolExecutor(max_workers=1)

    def create_session(
        self,
        source_image_data: bytes,
        ref_audio_data: bytes,
        chat_history: str,
        api_key: str | None = None,
        name: str = "",
        my_name: str = "",
    ) -> Session:
        """새 세션을 생성하고 파일을 저장합니다.

        대화 내역을 분석해(analyze_persona) 통화용 시스템 프롬프트를 동적 구성합니다.
        분석은 best-effort 이며 어떤 실패도 세션 생성을 막지 않습니다 — 실패 시
        기존 정적 build_persona 로 안전 폴백합니다 (PRD FR-35, TRD §12).

        주의: api_key·대화 원문·분석 페르소나 JSON·name/my_name 은 Session 에 in-memory
        로만 보관하며, source.jpg/ref_audio.wav 등 어떤 파일에도 기록하지 않습니다 (DR-6/7/8).
        """
        session_id = uuid.uuid4().hex[:12]
        session_dir = os.path.join(SESSION_DIR, session_id)
        os.makedirs(session_dir, exist_ok=True)

        # 파일 저장 (대화 원문·api_key·name/my_name 은 디스크 미기록)
        image_path = os.path.join(session_dir, "source.jpg")
        audio_path = os.path.join(session_dir, "ref_audio.wav")
        with open(image_path, "wb") as f:
            f.write(source_image_data)
        with open(audio_path, "wb") as f:
            f.write(ref_audio_data)

        # 대화 내역 정규화(카카오 머리말 제거 + 말미 컷) — 서버 단일 출처(TRD §12.0)
        cleaned = parse_kakao_chat_tail(chat_history, PERSONA_ANALYSIS_MAX_CHARS)

        # 기본값 = 정적 폴백
        persona = build_persona(cleaned)
        persona_fields = None
        my_persona_fields = None
        persona_provider = None
        persona_analyzed = False

        if cleaned and name:  # name 빈값이면 분석 생략(정적 폴백, 422 회귀 방지)
            try:
                analysis = analyze_persona(
                    cleaned, name=name, my_name=my_name or None, api_key=api_key
                )
                other = self._extract_other_fields(analysis)
                if other is not None:
                    persona = build_call_persona_prompt(analysis)
                    persona_fields = other
                    my_persona_fields = analysis.my_persona
                    persona_provider = analysis.provider
                    persona_analyzed = True
                # other is None → persona 는 정적 폴백값 유지
            except LLMError:
                pass  # 정적 폴백 (메시지 로깅 안 함 — 키/원문 노출 차단)
            except Exception:
                pass  # 어떤 예외도 세션 생성을 막지 못함

        # 관찰 로그: persona_analyzed(bool)·persona_provider(enum)만 — 자유 텍스트 인자 금지
        logger.info(
            "session %s persona analyzed=%s provider=%s",
            session_id, persona_analyzed, persona_provider or "static",
        )

        session = Session(
            session_id=session_id,
            session_dir=session_dir,
            persona=persona,
            source_image=image_path,
            ref_audio=audio_path,
            api_key=api_key,
            name=name,
            my_name=my_name,
            persona_fields=persona_fields,
            my_persona_fields=my_persona_fields,
            persona_provider=persona_provider,
            persona_analyzed=persona_analyzed,
        )
        with self._lock:
            self._sessions[session_id] = session
        return session

    @staticmethod
    def _extract_other_fields(analysis: PersonaAnalysis) -> dict | None:
        """분석 결과의 최소 유효성을 검사합니다. None 반환 시 호출부가 정적 폴백.

        - raw 존재(JSON 파싱 실패) → None
        - other_persona 가 dict 아님 → None
        - 핵심 말투 필드가 전부 비어 있음 → None
        """
        if analysis.raw is not None:
            return None
        other = analysis.other_persona
        if not isinstance(other, dict):
            return None
        if not any(
            other.get(k)
            for k in ("speech_level", "sentence_style", "vocabulary_examples", "summary")
        ):
            return None
        return other

    def get_session(self, session_id: str) -> Session | None:
        with self._lock:
            return self._sessions.get(session_id)

    def generate_idle(self, session_id: str) -> list[str]:
        """idle 영상을 생성합니다 (동기, 세션 생성 직후 호출)."""
        session = self.get_session(session_id)
        if session is None:
            raise ValueError(f"Session not found: {session_id}")

        idle_videos = generate_idle_videos(
            session.source_image,
            session.session_dir,
            count=IDLE_VIDEO_COUNT,
        )
        session.idle_videos = idle_videos
        return idle_videos

    def submit_message(self, session_id: str, user_text: str) -> str:
        """사용자 메시지를 제출하고 백그라운드 파이프라인을 시작합니다."""
        session = self.get_session(session_id)
        if session is None:
            raise ValueError(f"Session not found: {session_id}")

        job_id = uuid.uuid4().hex[:8]
        job = Job(job_id=job_id)
        session.jobs[job_id] = job

        session.conversation_history.append({"role": "user", "content": user_text})

        self._executor.submit(self._run_pipeline, session, job, user_text)
        return job_id

    def _run_pipeline(self, session: Session, job: Job, user_text: str):
        """백그라운드에서 LLM → TTS → SadTalker 파이프라인을 실행합니다."""
        job.status = "processing"
        try:
            # 1. LLM 응답 (하이브리드: 키 有→Gemini, 실패/無→Ollama 폴백)
            response_text, provider = generate_response(
                user_text,
                session.persona,
                session.conversation_history,
                api_key=session.api_key,
            )
            job.llm_provider = provider
            job.response_text = response_text
            session.conversation_history.append({"role": "assistant", "content": response_text})

            # 2. TTS 음성 합성
            audio_filename = f"response_{job.job_id}.wav"
            audio_path = os.path.join(session.session_dir, audio_filename)
            synthesize_voice(response_text, session.ref_audio, audio_path)

            # 3. SadTalker 영상 생성
            video_filename = f"response_{job.job_id}.mp4"
            video_path = os.path.join(session.session_dir, video_filename)
            animate_avatar(session.source_image, audio_path, output_path=video_path)

            job.video_filename = video_filename
            job.audio_filename = audio_filename
            job.status = "done"

        except Exception as e:
            job.error = str(e)[-500:]
            job.status = "error"

    def get_job(self, session_id: str, job_id: str) -> Job | None:
        session = self.get_session(session_id)
        if session is None:
            return None
        return session.jobs.get(job_id)

    def cleanup_expired(self, ttl: float = 3600):
        """만료된 세션을 정리합니다."""
        now = time.time()
        expired = []
        with self._lock:
            for sid, session in self._sessions.items():
                if now - session.created_at > ttl:
                    expired.append(sid)
            for sid in expired:
                session = self._sessions.pop(sid)
                shutil.rmtree(session.session_dir, ignore_errors=True)
        return expired
