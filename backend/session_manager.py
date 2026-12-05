"""
세션 · 작업 관리 (TRD §3.3)

- 세션마다 output/sessions/<sid>/ 디렉터리를 가진다. 대화·페르소나는 메모리에만 둔다(DR-6/7/8).
- GPU 를 쓰는 일(idle 생성·응답 턴)은 모두 단일 워커 큐(_gpu, max_workers=1)로 직렬화한다.
- 작업 상태가 바뀌면 등록된 리스너(server 의 WS 푸시)를 워커 스레드에서 부른다 — 폴링 없음.
- 세션 만료는 마지막 활동 기준이며, 대기·처리 중 작업이 있는 세션은 지우지 않는다.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
import uuid
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Lock
from typing import Callable

from avatar import AvatarError
from config import IDLE_VIDEO_COUNT, SESSION_DIR, SESSION_TTL_S
from llm import LLMError
from persona import resolve_persona
from pipeline import generate_idle_videos, run_turn, STAGE_TTS
from tts import TTSError

logger = logging.getLogger(__name__)

# 사용자에게 메시지를 그대로 보여도 되는 예외(키·대화 원문을 담지 않는다).
_USER_FACING_ERRORS = (LLMError, TTSError, AvatarError)
_GENERIC_ERROR = "응답을 만드는 중 문제가 생겼어요. 다시 말씀해 주세요."


@dataclass
class Job:
    job_id: str
    status: str = "pending"  # pending → processing → done | error
    stage: str | None = None  # processing 중 현재 단계: llm | tts | video
    response_text: str | None = None
    video_filename: str | None = None
    audio_filename: str | None = None
    error: str | None = None

    @property
    def active(self) -> bool:
        return self.status in ("pending", "processing")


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
    last_active: float = field(default_factory=time.time)
    # ── 페르소나 분석 (모두 in-memory 전용, DR-6/7/8) ──
    name: str = ""                         # 상대방(아바타) 이름
    my_name: str = ""                      # 나(노인 사용자) 이름
    persona_fields: dict | None = None     # 분석된 other_persona (응답·디스크·로그 미기록)
    my_persona_fields: dict | None = None  # 분석된 my_persona (있을 때만)
    persona_analyzed: bool = False         # True=분석 성공, False=정적 폴백

    def has_active_jobs(self) -> bool:
        return any(j.active for j in list(self.jobs.values()))


JobListener = Callable[[str, Job], None]


class SessionManager:
    def __init__(self):
        self._sessions: dict[str, Session] = {}
        self._lock = Lock()
        self._gpu = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gpu")  # GPU 직렬화
        self._listener: JobListener | None = None

    # ── 리스너 ──
    def set_job_listener(self, listener: JobListener | None) -> None:
        """작업 상태가 바뀔 때(단계 진입·완료·오류) 워커 스레드에서 부를 함수를 등록한다."""
        self._listener = listener

    def _notify(self, session_id: str, job: Job) -> None:
        listener = self._listener
        if listener is None:
            return
        try:
            listener(session_id, job)
        except Exception:
            logger.exception("job listener failed (session %s job %s)", session_id, job.job_id)

    # ── 세션 ──
    def create_session(
        self,
        source_image_data: bytes,
        ref_audio_data: bytes,
        chat_history: str,
        name: str = "",
        my_name: str = "",
    ) -> Session:
        """세션을 만들고 파일을 저장한 뒤 페르소나를 정한다(분석은 best-effort, FR-35).

        블로킹(LLM 호출) — server 는 스레드에서 부른다. 대화 원문·분석 결과·이름은 Session 에만
        두고 어떤 파일에도 기록하지 않는다(DR-6/7/8).
        """
        session_id = uuid.uuid4().hex[:12]
        session_dir = os.path.join(SESSION_DIR, session_id)
        os.makedirs(session_dir, exist_ok=True)

        image_path = os.path.join(session_dir, "source.jpg")
        audio_path = os.path.join(session_dir, "ref_audio.wav")
        with open(image_path, "wb") as f:
            f.write(source_image_data)
        with open(audio_path, "wb") as f:
            f.write(ref_audio_data)

        persona = resolve_persona(chat_history, name=name, my_name=my_name)
        # 관찰 로그: persona_analyzed(bool)만 — 자유 텍스트 인자 금지 (DR-7)
        logger.info("session %s persona analyzed=%s", session_id, persona.analyzed)

        session = Session(
            session_id=session_id,
            session_dir=session_dir,
            persona=persona.prompt,
            source_image=image_path,
            ref_audio=audio_path,
            name=name,
            my_name=my_name,
            persona_fields=persona.fields,
            my_persona_fields=persona.my_fields,
            persona_analyzed=persona.analyzed,
        )
        with self._lock:
            self._sessions[session_id] = session
        return session

    def get_session(self, session_id: str, touch: bool = True) -> Session | None:
        """세션 조회. touch=True(기본)면 마지막 활동 시각을 갱신한다 — API·WS 접근이 곧 활동."""
        with self._lock:
            session = self._sessions.get(session_id)
        if session is not None and touch:
            session.last_active = time.time()
        return session

    def touch(self, session_id: str) -> bool:
        return self.get_session(session_id) is not None

    def discard_session(self, session_id: str) -> None:
        """세션과 파일을 즉시 지운다(생성 직후 idle 실패 등)."""
        with self._lock:
            session = self._sessions.pop(session_id, None)
        if session is not None:
            shutil.rmtree(session.session_dir, ignore_errors=True)

    # ── idle ──
    def generate_idle(self, session_id: str) -> list[str]:
        """idle 영상을 만든다(동기). GPU 를 쓰므로 직접 부르지 말고 submit_idle 을 쓴다."""
        session = self.get_session(session_id, touch=False)
        if session is None:
            raise ValueError(f"Session not found: {session_id}")
        idle_videos = generate_idle_videos(session.source_image, session.session_dir, count=IDLE_VIDEO_COUNT)
        session.idle_videos = idle_videos
        return idle_videos

    def submit_idle(self, session_id: str) -> Future:
        """idle 생성을 GPU 큐에 넣는다 — 다른 세션의 응답 작업과 SadTalker 가 겹치지 않는다."""
        return self._gpu.submit(self.generate_idle, session_id)

    # ── 메시지 ──
    def submit_message(self, session_id: str, user_text: str) -> str:
        """사용자 메시지를 기록하고 응답 턴을 GPU 큐에 넣는다. job_id 를 돌려준다."""
        session = self.get_session(session_id)
        if session is None:
            raise ValueError(f"Session not found: {session_id}")

        job = Job(job_id=uuid.uuid4().hex[:8])
        session.jobs[job.job_id] = job
        session.conversation_history.append({"role": "user", "content": user_text})
        self._gpu.submit(self._run_pipeline, session, job)
        return job.job_id

    def _run_pipeline(self, session: Session, job: Job) -> None:
        job.status = "processing"

        def on_stage(stage: str, text: str | None) -> None:
            job.stage = stage
            if stage == STAGE_TTS and text is not None:
                # LLM 이 끝난 시점에 응답을 기록한다(이후 TTS·영상이 실패해도 대화 맥락은 유지).
                job.response_text = text
                session.conversation_history.append({"role": "assistant", "content": text})
            self._notify(session.session_id, job)

        try:
            result = run_turn(
                persona_prompt=session.persona,
                history=session.conversation_history,
                ref_audio=session.ref_audio,
                source_image=session.source_image,
                out_dir=session.session_dir,
                turn_id=job.job_id,
                on_stage=on_stage,
            )
            job.response_text = result.response_text
            job.audio_filename = result.audio_filename
            job.video_filename = result.video_filename
            job.status = "done"
        except _USER_FACING_ERRORS as e:
            job.error = str(e)[-500:]
            job.status = "error"
        except Exception:
            logger.exception("session %s job %s failed", session.session_id, job.job_id)
            job.error = _GENERIC_ERROR
            job.status = "error"
        finally:
            session.last_active = time.time()
        self._notify(session.session_id, job)

    def get_job(self, session_id: str, job_id: str) -> Job | None:
        session = self.get_session(session_id)
        if session is None:
            return None
        return session.jobs.get(job_id)

    # ── 만료 ──
    def cleanup_expired(self, ttl: float = SESSION_TTL_S, now: float | None = None) -> list[str]:
        """마지막 활동 후 ttl 초가 지난 세션을 지운다. 대기·처리 중 작업이 있으면 남긴다."""
        now = time.time() if now is None else now
        removed: list[Session] = []
        with self._lock:
            for sid, session in list(self._sessions.items()):
                if now - session.last_active > ttl and not session.has_active_jobs():
                    removed.append(self._sessions.pop(sid))
        for session in removed:
            shutil.rmtree(session.session_dir, ignore_errors=True)
        return [s.session_id for s in removed]
