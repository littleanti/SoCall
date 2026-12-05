"""
세션 · 작업 관리 (TRD §3.3)

- 세션마다 output/sessions/<sid>/ 디렉터리를 가진다. 대화·페르소나는 메모리에만 둔다(DR-6/7/8).
- 세션은 만들자마자 돌려주고(state=preparing), 페르소나 분석(I/O 스레드)과 idle 생성(GPU 큐)을
  병렬로 돌린다. 둘 다 끝나면 ready, idle 이 실패하면 error (LOG D24).
- GPU 를 쓰는 일(idle 생성·응답 턴)은 모두 단일 워커 큐(_gpu, max_workers=1)로 직렬화한다.
- 상태가 바뀌면 등록된 리스너(server 의 WS 푸시)를 작업 스레드에서 부른다 — 폴링 없음.
- 실패한 응답 턴은 그 턴이 넣은 history 를 되돌린다 → 사용자가 같은 말을 다시 보낼 수 있다.
- 세션 만료는 마지막 활동 기준이며, 준비 중이거나 대기·처리 중 작업이 있는 세션은 지우지 않는다.
"""

from __future__ import annotations

import logging
import os
import shutil
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Lock
from typing import Callable

from avatar import AvatarError
from config import IDLE_VIDEO_COUNT, PERSONA_ANALYSIS_MAX_CHARS, SESSION_DIR, SESSION_TTL_S
from llm import LLMError
from persona import build_persona, parse_kakao_chat_tail, resolve_persona
from pipeline import generate_idle_videos, run_turn, STAGE_TTS
from media import prepare_reference_audio, prepare_source_image
from tts import TTSError

logger = logging.getLogger(__name__)

# 사용자에게 메시지를 그대로 보여도 되는 예외(키·대화 원문을 담지 않는다).
_USER_FACING_ERRORS = (LLMError, TTSError, AvatarError)
_GENERIC_ERROR = "응답을 만드는 중 문제가 생겼어요. 다시 말씀해 주세요."
_GENERIC_PREP_ERROR = "통화 준비 중 문제가 생겼어요. 처음부터 다시 시도해 주세요."

STATE_PREPARING = "preparing"
STATE_READY = "ready"
STATE_ERROR = "error"


class SessionNotReady(Exception):
    """준비가 끝나지 않은(또는 실패한) 세션에 메시지를 보냄."""


@dataclass
class Job:
    job_id: str
    status: str = "pending"  # pending → processing → done | error
    stage: str | None = None  # processing 중 현재 단계: llm | tts | video
    response_text: str | None = None
    video_filename: str | None = None
    audio_filename: str | None = None
    error: str | None = None
    # 이 턴이 conversation_history 에 넣은 dict 들 — 실패 시 identity 로 되돌린다.
    history_refs: list = field(default_factory=list, repr=False)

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
    # ── 준비 상태 (LOG D24) ──
    state: str = STATE_PREPARING
    persona_done: bool = False
    idle_done: int = 0
    idle_total: int = IDLE_VIDEO_COUNT
    error: str | None = None
    # ── 페르소나 분석 (모두 in-memory 전용, DR-6/7/8) ──
    name: str = ""                         # 상대방(아바타) 이름
    my_name: str = ""                      # 나(노인 사용자) 이름
    persona_fields: dict | None = None     # 분석된 other_persona (응답·디스크·로그 미기록)
    my_persona_fields: dict | None = None  # 분석된 my_persona (있을 때만)
    persona_analyzed: bool = False         # True=분석 성공, False=정적 폴백

    def has_active_jobs(self) -> bool:
        return any(j.active for j in list(self.jobs.values()))

    def state_payload(self) -> dict:
        """GET /api/session/{sid}·WS session_state 본문 — 페르소나 내용·대화는 싣지 않는다(DR-6/7)."""
        payload = {
            "state": self.state,
            "persona_done": self.persona_done,
            "persona_analyzed": self.persona_analyzed,
            "idle_done": self.idle_done,
            "idle_total": self.idle_total,
        }
        if self.error:
            payload["error"] = self.error
        return payload


JobListener = Callable[[str, Job], None]
SessionListener = Callable[[str, Session], None]


class SessionManager:
    def __init__(self):
        self._sessions: dict[str, Session] = {}
        self._lock = Lock()
        self._gpu = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gpu")  # GPU 직렬화
        self._io = ThreadPoolExecutor(max_workers=4, thread_name_prefix="persona")  # 페르소나 분석(LLM)
        self._job_listener: JobListener | None = None
        self._session_listener: SessionListener | None = None

    # ── 리스너 ──
    def set_job_listener(self, listener: JobListener | None) -> None:
        """작업 상태가 바뀔 때(단계 진입·완료·오류) 워커 스레드에서 부를 함수를 등록한다."""
        self._job_listener = listener

    def set_session_listener(self, listener: SessionListener | None) -> None:
        """세션 준비 상태가 바뀔 때 작업 스레드에서 부를 함수를 등록한다."""
        self._session_listener = listener

    def _call(self, listener, *args) -> None:
        if listener is None:
            return
        try:
            listener(*args)
        except Exception:
            logger.exception("listener failed")

    # ── 세션 ──
    def warmup(self) -> None:
        """TTS·SadTalker 모델을 GPU 큐에서 미리 올린다 — 첫 통화가 모델 로딩을 기다리지 않게 (LOG D25).

        GPU 큐에 넣으므로 그사이 들어온 세션 준비는 워밍업 뒤에 줄 선다(어차피 같은 로딩이 필요하다).
        """
        def _run() -> None:
            t = time.time()
            try:
                from avatar import get_sadtalker_models
                from tts import get_tts_model
                tts_ok = get_tts_model() is not None
                st_ok = get_sadtalker_models() is not None
                logger.info("warmup done in %.1fs (tts=%s, sadtalker=%s)", time.time() - t, tts_ok, st_ok)
            except Exception:
                logger.exception("warmup failed")

        self._gpu.submit(_run)

    def create_session(
        self,
        source_image_data: bytes,
        ref_audio_data: bytes,
        chat_history: str,
        name: str = "",
        my_name: str = "",
    ) -> Session:
        """파일을 저장하고 세션을 등록한 뒤 준비(분석 ∥ idle)를 백그라운드로 시작한다. 바로 돌아온다.

        준비가 끝나기 전 persona 는 정적 폴백이다. 대화 원문·분석 결과·이름은 Session 에만 두고
        어떤 파일에도 기록하지 않는다(DR-6/7/8) — 원문은 분석 작업의 인자로만 넘긴다.
        """
        session_id = uuid.uuid4().hex[:12]
        session_dir = os.path.join(SESSION_DIR, session_id)
        os.makedirs(session_dir, exist_ok=True)

        image_path = os.path.join(session_dir, "source.jpg")
        audio_path = os.path.join(session_dir, "ref_audio.wav")
        # 원본을 그대로 쓰지 않고 정규화해 저장한다 — 사진 EXIF·크기·짝수 해상도, 목소리 디코드·무음 제거 (LOG D25)
        try:
            prepare_source_image(source_image_data, image_path)
            prepare_reference_audio(ref_audio_data, audio_path)
        except Exception:
            shutil.rmtree(session_dir, ignore_errors=True)
            raise

        session = Session(
            session_id=session_id,
            session_dir=session_dir,
            persona=build_persona(parse_kakao_chat_tail(chat_history, PERSONA_ANALYSIS_MAX_CHARS)),
            source_image=image_path,
            ref_audio=audio_path,
            name=name,
            my_name=my_name,
        )
        with self._lock:
            self._sessions[session_id] = session
        self._io.submit(self._prepare_persona, session, chat_history)
        self._gpu.submit(self._prepare_idle, session)
        return session

    def _prepare_persona(self, session: Session, chat_history: str) -> None:
        try:
            persona = resolve_persona(chat_history, name=session.name, my_name=session.my_name)
        except Exception:  # resolve_persona 는 예외를 내지 않지만, 준비가 멈추면 안 된다
            logger.exception("persona preparation failed (session %s)", session.session_id)
            persona = None
        with self._lock:
            if persona is not None:
                session.persona = persona.prompt
                session.persona_fields = persona.fields
                session.my_persona_fields = persona.my_fields
                session.persona_analyzed = persona.analyzed
            session.persona_done = True
            self._update_state_locked(session)
        # 관찰 로그: persona_analyzed(bool)만 — 자유 텍스트 인자 금지 (DR-7)
        logger.info("session %s persona analyzed=%s", session.session_id, session.persona_analyzed)
        self._call(self._session_listener, session.session_id, session)

    def _prepare_idle(self, session: Session) -> None:
        def on_video(done: int) -> None:
            with self._lock:
                session.idle_done = done
            self._call(self._session_listener, session.session_id, session)

        try:
            videos = generate_idle_videos(session.source_image, session.session_dir,
                                          count=session.idle_total, on_video=on_video)
            error = None
        except AvatarError as e:
            videos, error = [], str(e)
        except Exception:
            logger.exception("idle generation failed (session %s)", session.session_id)
            videos, error = [], _GENERIC_PREP_ERROR
        with self._lock:
            if error is None:
                session.idle_videos = videos
                session.idle_done = len(videos)
            else:
                session.state = STATE_ERROR
                session.error = error
            self._update_state_locked(session)
        self._call(self._session_listener, session.session_id, session)

    @staticmethod
    def _update_state_locked(session: Session) -> None:
        if session.state != STATE_PREPARING:
            return
        if session.persona_done and session.idle_videos and session.idle_done >= session.idle_total:
            session.state = STATE_READY
            session.last_active = time.time()

    def get_session(self, session_id: str, touch: bool = True) -> Session | None:
        """세션 조회. touch=True(기본)면 마지막 활동 시각을 갱신한다 — API·WS 접근이 곧 활동."""
        with self._lock:
            session = self._sessions.get(session_id)
            if session is not None and touch:
                session.last_active = time.time()  # 만료 판정과 경합하지 않게 락 안에서
        return session

    def touch(self, session_id: str) -> bool:
        return self.get_session(session_id) is not None

    # ── 메시지 ──
    def submit_message(self, session_id: str, user_text: str) -> str:
        """사용자 메시지를 기록하고 응답 턴을 GPU 큐에 넣는다. job_id 를 돌려준다.

        Raises:
            ValueError: 세션 없음.  SessionNotReady: 준비 중이거나 준비 실패.
        """
        session = self.get_session(session_id)
        if session is None:
            raise ValueError(f"Session not found: {session_id}")
        if session.state != STATE_READY:
            raise SessionNotReady(session.state)

        job = Job(job_id=uuid.uuid4().hex[:8])
        user_msg = {"role": "user", "content": user_text}
        job.history_refs.append(user_msg)
        with self._lock:  # history 는 GPU 워커(응답·롤백)와 요청 스레드가 함께 만진다
            session.jobs[job.job_id] = job
            session.conversation_history.append(user_msg)
        self._gpu.submit(self._run_pipeline, session, job)
        return job.job_id

    def _run_pipeline(self, session: Session, job: Job) -> None:
        job.status = "processing"

        def on_stage(stage: str, text: str | None) -> None:
            job.stage = stage
            if stage == STAGE_TTS and text is not None:
                job.response_text = text
                reply = {"role": "assistant", "content": text}
                job.history_refs.append(reply)
                with self._lock:
                    session.conversation_history.append(reply)
            self._call(self._job_listener, session.session_id, job)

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
        except Exception as e:
            if isinstance(e, _USER_FACING_ERRORS):
                job.error = str(e)[-500:]
            else:
                logger.exception("session %s job %s failed", session.session_id, job.job_id)
                job.error = _GENERIC_ERROR
            self._rollback(session, job)
            job.status = "error"
        finally:
            session.last_active = time.time()
        self._call(self._job_listener, session.session_id, job)

    def _rollback(self, session: Session, job: Job) -> None:
        """실패한 턴이 넣은 메시지만 identity 로 지운다(큐의 다른 턴 메시지는 건드리지 않는다)."""
        refs = {id(m) for m in job.history_refs}
        with self._lock:
            session.conversation_history[:] = [m for m in session.conversation_history if id(m) not in refs]
        job.history_refs.clear()

    def get_job(self, session_id: str, job_id: str) -> Job | None:
        session = self.get_session(session_id)
        if session is None:
            return None
        return session.jobs.get(job_id)

    # ── 만료 ──
    def cleanup_expired(self, ttl: float = SESSION_TTL_S, now: float | None = None) -> list[str]:
        """마지막 활동 후 ttl 초가 지난 세션을 지운다. 준비 중·작업 중이면 남긴다."""
        now = time.time() if now is None else now
        removed: list[Session] = []
        with self._lock:
            for sid, session in list(self._sessions.items()):
                if session.state == STATE_PREPARING or session.has_active_jobs():
                    continue
                if now - session.last_active > ttl:
                    removed.append(self._sessions.pop(sid))
        for session in removed:
            shutil.rmtree(session.session_dir, ignore_errors=True)
        return [s.session_id for s in removed]
