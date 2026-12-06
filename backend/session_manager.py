"""
세션 · 작업 · 연락처 준비 관리 (TRD §3.3, §13)

- 통화는 게스트의 연락처에 건다(LOG D26). 연락처의 말투 분석(I/O 풀)과 대기 영상(GPU 큐)은 연락처를 만들 때
  한 번만 준비해 연락처 폴더에 보관하고(guest_store), 통화 세션은 그것을 가리킨다. 준비된 연락처에 걸면 세션이
  곧바로 ready, 준비 중이면 연락처의 진행을 그대로 비춘다(준비가 끝나면 함께 ready).
- 세션마다 output/sessions/<sid>/ 에는 응답 wav/mp4 만 둔다. 대화는 메모리에만(DR-6/7/8).
- GPU 를 쓰는 일(대기 영상·응답 턴)은 모두 단일 워커 큐(_gpu, max_workers=1)로 직렬화한다.
- 상태가 바뀌면 등록된 리스너(server 의 WS 푸시)를 작업 스레드에서 부른다 — 폴링 없음.
- 실패한 응답 턴은 그 턴이 넣은 history 를 되돌린다 → 사용자가 같은 말을 다시 보낼 수 있다.
- 세션 만료는 마지막 활동 기준(준비 중·작업 중이면 보류). 게스트는 30일 미사용 시 지운다(통화 중이면 보류).
- 락 순서: SessionManager._lock → GuestStore._lock. 연락처 필드는 이 매니저의 락 안에서 바꾸고 저장한다.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from threading import Lock
from typing import Callable

from avatar import AvatarError, FaceNotFoundError, fast_render_unavailable
from config import (
    FAST_RENDER, GUEST_DIR, GUEST_TTL_S, IDLE_VERSION, IDLE_VIDEO_COUNT, PERSONA_ANALYSIS_MAX_CHARS, SESSION_DIR,
    SESSION_TTL_S,
)
from guest_store import (  # noqa: F401 (ContactLimitError·GuestNotFound 재노출)
    STATE_ERROR, STATE_PREPARING, STATE_READY, Contact, ContactLimitError, Guest, GuestNotFound, GuestStore,
)
from llm import LLMError
from persona import DEFAULT_STYLE_ID, parse_kakao_chat_tail, resolve_persona
from pipeline import generate_idle_videos, run_turn, STAGE_TTS
from media import MediaInputError, prepare_reference_audio, prepare_source_image
from tts import TTSError

logger = logging.getLogger(__name__)

# 사용자에게 메시지를 그대로 보여도 되는 예외(키·대화 원문을 담지 않는다).
_USER_FACING_ERRORS = (LLMError, TTSError, AvatarError)
_GENERIC_ERROR = "응답을 만드는 중 문제가 생겼어요. 다시 말씀해 주세요."
_GENERIC_PREP_ERROR = "통화 준비 중 문제가 생겼어요. 홈에서 다시 걸어 주세요."
_IDLE_FILE_RE = re.compile(r"idle_(\d{1,2})\.mp4")
_IDLE_LEFTOVER_RE = re.compile(r"idle_\d{1,2}(?:_fwd)?\.(?:mp4|wav)")   # 예전 방식이 남긴 영상·잡음 wav 까지
_IDLE_TMP_DIR = ".idle_new"   # 대기 영상을 다시 만들 때의 임시 폴더(연락처 폴더 안 — 바꿔 끼우기가 같은 디스크의 os.replace)
# 연락처 하나에서 다시 만들기가 이만큼 잇달아 실패하면 그만둔다 — 사진 탓(얼굴이 가장자리 등)이면 통화마다
# 준비 화면 + GPU 워커 시간(다른 세션이 기다린다)만 쓴다
_IDLE_MIGRATE_MAX_FAILURES = 2


def _remove_idle_leftovers(contact: Contact) -> None:
    """지금 쓰는 대기 영상(idle_0 … idle_{total-1}.mp4) 밖의 idle 파일(예전의 idle_1.mp4·잡음 wav)을 지운다."""
    keep = {os.path.basename(p) for p in contact.idle_videos}
    try:
        names = os.listdir(contact.dir)
    except OSError:
        return
    for name in names:
        if _IDLE_LEFTOVER_RE.fullmatch(name) and name not in keep:
            try:
                os.remove(os.path.join(contact.dir, name))
            except OSError:   # 열린 파일(Windows) 등 — 서빙하지 않는 파일이라 남아도 된다
                logger.warning("idle leftover not removed (contact %s): %s", contact.id, name)


class SessionNotReady(Exception):
    """준비가 끝나지 않은(또는 실패한) 세션에 메시지를 보냄."""


class ContactNotFound(Exception):
    """게스트에게 그런 연락처가 없다(남의 연락처 포함)."""


@dataclass
class Job:
    job_id: str
    status: str = "pending"  # pending → processing → done | error
    stage: str | None = None  # processing 중 현재 단계: llm | tts | video
    response_text: str | None = None
    # 준비된 응답 조각 [{index, text, audio_filename, video_filename}] — 만들어지는 대로 늘어난다(LOG D30)
    segments: list = field(default_factory=list)
    error: str | None = None
    # 이 턴이 conversation_history 에 넣은 dict 들 — 실패 시 identity 로 되돌린다.
    history_refs: list = field(default_factory=list, repr=False)
    cancelled: bool = False  # 통화를 끊음(end_call) — 남은 조각을 만들지 않는다. SessionManager._lock 안에서 읽고 쓴다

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
    guest_id: str = ""                     # 세션을 만든 게스트 — 다른 게스트에게는 없는 세션이다(LOG D26)
    contact_id: str = ""
    contact_name: str = ""
    idle_videos: list[str] = field(default_factory=list)
    conversation_history: list[dict] = field(default_factory=list)
    jobs: dict[str, Job] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    last_active: float = field(default_factory=time.time)
    # ── 준비 상태 (LOG D24) ──
    state: str = STATE_PREPARING
    persona_done: bool = False
    persona_analyzed: bool = False         # True=말투 분석 성공, False=기본·정적 프롬프트
    idle_done: int = 0
    idle_total: int = IDLE_VIDEO_COUNT
    error: str | None = None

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
            "contact_name": self.contact_name,
        }
        if self.error:
            payload["error"] = self.error
        return payload


JobListener = Callable[[str, Job, dict | None], None]   # (세션, 작업, 방금 준비된 조각 또는 None)
SessionListener = Callable[[str, Session], None]


class SessionManager:
    def __init__(self, store: GuestStore | None = None):
        self._sessions: dict[str, Session] = {}
        self._lock = Lock()
        self._gpu = ThreadPoolExecutor(max_workers=1, thread_name_prefix="gpu")  # GPU 직렬화
        self._io = ThreadPoolExecutor(max_workers=4, thread_name_prefix="persona")  # 말투 분석(LLM)
        self._job_listener: JobListener | None = None
        self._session_listener: SessionListener | None = None
        self.store = store if store is not None else GuestStore(GUEST_DIR)

    # ── 리스너 ──
    def set_job_listener(self, listener: JobListener | None) -> None:
        """작업 상태가 바뀔 때(단계 진입·조각 준비·완료·오류) 워커 스레드에서 부를 함수를 등록한다."""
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

    def warmup(self) -> None:
        """TTS·SadTalker 모델을 GPU 큐에서 미리 올린다 — 첫 통화가 모델 로딩을 기다리지 않게 (LOG D25)."""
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

    # ── 연락처 (LOG D26) ──
    def create_contact(
        self,
        guest: Guest,
        source_image_data: bytes,
        ref_audio_data: bytes,
        chat_history: str,
        name: str,
        my_name: str = "",
        speech_style: str = DEFAULT_STYLE_ID,
        character: str = "",
    ) -> Contact:
        """연락처 폴더에 정규화한 사진·목소리를 저장하고 준비(말투 ∥ 대기 영상)를 시작한다. 바로 돌아온다.

        Raises:
            ContactLimitError: 연락처 상한.  MediaInputError: 사진이 아님·목소리 디코드 불가·말소리 3초 미만.
            GuestNotFound: 그 사이 게스트가 지워졌다(모든 데이터 지우기와 경합).
        """
        contact = self.store.new_contact(guest, name, my_name, speech_style, character)
        try:
            prepare_source_image(source_image_data, contact.source_image)
            prepare_reference_audio(ref_audio_data, contact.ref_audio)
        except Exception as e:
            gone = contact.deleted               # discard 가 표시하기 전에 — 그 사이 지워져 폴더가 사라졌나
            self.store.discard_contact(contact)
            if gone and not isinstance(e, MediaInputError):   # 500 대신 401
                raise GuestNotFound(guest.id) from e
            raise
        with self._lock:
            gone = contact.deleted   # 미디어를 쓰는 동안 지워졌으면 준비를 시작하지 않는다
            if not gone:
                self._begin_preparation_locked(contact, reset_persona=True)
        if gone:
            self.store.purge_deleted(contact)   # 정규화가 다시 만든 폴더를 치운다
            raise GuestNotFound(guest.id)
        # 대화 원문은 분석 작업의 인자로만 넘긴다 — 어디에도 저장하지 않는다(DR-6)
        self._io.submit(self._prepare_persona, contact, chat_history)
        self._gpu.submit(self._prepare_idle, contact)
        return contact

    def _begin_preparation_locked(self, contact: Contact, reset_persona: bool) -> None:
        contact.state = STATE_PREPARING
        contact.error = None
        contact.idle_done = 0
        contact.idle_total = IDLE_VIDEO_COUNT
        if reset_persona:
            contact.persona_done = False
            contact.persona_analyzed = False
            contact.persona_fields = None
            contact.runtime_prompt = None
        self.store.save_contact(contact)

    def _prepare_persona(self, contact: Contact, chat_history: str) -> None:
        persona = None
        try:
            # 대화가 없으면 분석하지 않는다 — 빈 [대화 기록] 정적 프롬프트 대신 이름만 넣은 기본 프롬프트(Contact.prompt)
            if parse_kakao_chat_tail(chat_history or "", PERSONA_ANALYSIS_MAX_CHARS):
                persona = resolve_persona(
                    chat_history, name=contact.name, my_name=contact.my_name,
                    style=contact.speech_style, character=contact.character,
                )
        except Exception:  # resolve_persona 는 예외를 내지 않지만, 준비가 멈추면 안 된다
            logger.exception("persona preparation failed (contact %s)", contact.id)
        with self._lock:
            if persona is not None:
                contact.runtime_prompt = persona.prompt
                contact.persona_fields = persona.fields if persona.analyzed else None
                contact.persona_analyzed = persona.analyzed
            contact.persona_done = True
            self._update_contact_locked(contact)
        # 관찰 로그: persona_analyzed(bool)만 — 자유 텍스트 인자 금지 (DR-7)
        logger.info("contact %s persona analyzed=%s", contact.id, contact.persona_analyzed)
        self._contact_changed(contact)

    def _prepare_idle(self, contact: Contact) -> None:
        def on_video(done: int) -> None:
            with self._lock:
                contact.idle_done = done
            self._contact_changed(contact)

        legacy: list[str] = []
        try:
            generate_idle_videos(contact.source_image, contact.dir, count=contact.idle_total, on_video=on_video,
                                 legacy_paths=legacy)
            # 성공했는데 파일이 모자라면(출력 경로 문제) preparing 에 갇히지 않게 실패로 — 다시 걸면 다시 만든다
            error = None if contact.idle_ready() or contact.deleted else _GENERIC_PREP_ERROR
            if error is None and not contact.deleted:
                _remove_idle_leftovers(contact)   # 실패했던 예전 연락처를 다시 만든 경우 남은 idle_1.mp4 등
        except FaceNotFoundError as e:   # 사용자에게 보여 줄 문구(정면 사진 안내)
            error = str(e)
        except AvatarError as e:         # SadTalker 미설치·실행 오류 — 경로·로그가 섞여 있어 화면·디스크에는 고정 문구
            logger.error("idle generation failed (contact %s): %s", contact.id, e)
            error = _GENERIC_PREP_ERROR
        except Exception:
            logger.exception("idle generation failed (contact %s)", contact.id)
            error = _GENERIC_PREP_ERROR
        with self._lock:
            if error is None:
                contact.idle_done = contact.idle_total
                # 예전 방식으로 폴백해 만든 영상이면 예전 판(1) — 다음 통화 때 _migrate_idle 이 한 번 다시 시도한다
                contact.idle_version = 1 if legacy else IDLE_VERSION
                contact.idle_migrate_failures = 0   # 영상을 새로 만들었으니 다시 만들기 시도도 처음부터
            else:
                contact.state = STATE_ERROR
                contact.error = error
            self._update_contact_locked(contact)
        self.store.purge_deleted(contact)   # 준비 중에 지워졌으면 SadTalker 가 다시 만든 폴더를 치운다
        self._contact_changed(contact)

    def _migrate_idle(self, contact: Contact) -> None:
        """예전 방식 대기 영상을 새 방식(한 개짜리 주기 루프)으로 한 번 다시 만든다(LOG D31). GPU 워커에서.

        임시 폴더에 만들고 성공했을 때만 바꿔 끼운다(같은 폴더 안 os.replace — 반쯤 바뀐 상태가 없다). 만들다 실패하거나
        바꾸기 전에 죽어도 예전 영상이 그대로라 통화는 그것으로 이어진다 — 판(idle_version)을 올리지 않아 다음 통화 때 다시.
        예전 방식으로의 폴백은 하지 않는다(예전 것을 예전 것으로 바꾸는 셈이고 판만 잘못 올라간다).
        """
        tmp_dir = os.path.join(contact.dir, _IDLE_TMP_DIR)
        swapped = False
        try:
            os.makedirs(tmp_dir, exist_ok=True)
            made = generate_idle_videos(contact.source_image, tmp_dir, count=contact.idle_total, fallback=False)
            if not contact.deleted:
                for src, dst in zip(made, contact.idle_videos):
                    os.replace(src, dst)
                swapped = True
                _remove_idle_leftovers(contact)
        except Exception:
            logger.exception("idle migration failed (contact %s) — keeping the old idle video", contact.id)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
        gave_up = False
        with self._lock:
            if swapped:
                contact.idle_version = IDLE_VERSION
                contact.idle_migrate_failures = 0
            elif not contact.deleted and not fast_render_unavailable():   # 고속 경로가 전역으로 없으면 이 연락처 탓이 아니다
                contact.idle_migrate_failures += 1
                gave_up = contact.idle_migrate_failures == _IDLE_MIGRATE_MAX_FAILURES
            if contact.idle_ready() or contact.deleted:
                contact.idle_done = contact.idle_total   # 새 것이든 예전 것이든 대기 영상이 있다 → ready
            else:   # 예전 영상마저 없다 — preparing 에 갇히지 않게 실패로(다시 걸면 처음부터 만든다)
                contact.state = STATE_ERROR
                contact.error = _GENERIC_PREP_ERROR
            self._update_contact_locked(contact)
        if gave_up:
            logger.warning("idle migration gave up after %d failures (contact %s) — keeping the old idle video",
                           _IDLE_MIGRATE_MAX_FAILURES, contact.id)
        self.store.purge_deleted(contact)
        self._contact_changed(contact)

    def _update_contact_locked(self, contact: Contact) -> None:
        if (contact.state == STATE_PREPARING and contact.persona_done
                and contact.idle_done >= contact.idle_total and contact.idle_ready()):
            contact.state = STATE_READY
        self.store.save_contact(contact)

    def _contact_changed(self, contact: Contact) -> None:
        """연락처 준비 상태를 그 연락처에 건(아직 준비 중인) 세션들에 비추고 리스너에 알린다."""
        changed = []
        with self._lock:
            for session in self._sessions.values():
                if (session.contact_id == contact.id and session.guest_id == contact.guest_id
                        and session.state == STATE_PREPARING):
                    self._mirror_locked(session, contact)
                    changed.append(session)
        for session in changed:
            self._call(self._session_listener, session.session_id, session)

    @staticmethod
    def _mirror_locked(session: Session, contact: Contact) -> None:
        session.persona_done = contact.persona_done
        session.persona_analyzed = contact.persona_analyzed
        session.idle_done = contact.idle_done
        session.idle_total = contact.idle_total
        session.persona = contact.prompt()
        if contact.state == STATE_READY:
            session.idle_videos = list(contact.idle_videos)
            session.state = STATE_READY
            session.last_active = time.time()
        elif contact.state == STATE_ERROR:
            session.state = STATE_ERROR
            session.error = contact.error

    def contacts_public(self, guest_id: str) -> list[dict]:
        contacts = self.store.list_contacts(guest_id)
        with self._lock:   # 준비 스레드가 바꾸는 중인 필드를 한 번에 읽는다
            return [c.public() for c in contacts]

    def contact_public(self, guest_id: str, contact_id: str) -> dict | None:
        contact = self.store.get_contact(guest_id, contact_id)
        if contact is None:
            return None
        with self._lock:
            return contact.public()

    def start_call(self, guest_id: str, contact_id: str) -> Session:
        """연락처에 건다 — 준비된 연락처면 ready 세션, 준비 중이면 진행을 비추는 세션, 실패한 연락처면 대기 영상부터 다시.

        Raises:
            ContactNotFound: 게스트에게 그런 연락처가 없다.
        """
        contact = self.store.get_contact(guest_id, contact_id)
        if contact is None:
            raise ContactNotFound(contact_id)
        session_id = uuid.uuid4().hex[:12]
        session_dir = os.path.join(SESSION_DIR, session_id)
        with self._lock:
            # 지우기와 경합: 연락처 삭제는 deleted 표시 뒤에 이 락으로 세션을 정리하므로, 여기서 보면 빠짐없이 걸러진다
            if contact.deleted:
                raise ContactNotFound(contact_id)
            os.makedirs(session_dir, exist_ok=True)
            retry = contact.state == STATE_ERROR   # 확인과 재시작을 한 락 안에서 — 두 번 눌러도 한 번만 다시 만든다
            # 예전 방식 대기 영상이면 새 방식으로 한 번 다시(LOG D31). preparing 으로 바꾸므로 곧이은 통화는 같은 준비를 기다린다.
            # 고속 경로를 설정으로 껐으면(SOCALL_FAST_RENDER=0) 예전 방식이 의도된 결과 — 통화마다 시도하지 않는다(켜면 다음 통화 때).
            # 고속 경로가 전역으로 없거나(import 실패) 이 연락처에서 잇달아 실패했으면 시도하지 않는다
            migrate = (contact.state == STATE_READY and contact.idle_version < IDLE_VERSION and FAST_RENDER
                       and contact.idle_migrate_failures < _IDLE_MIGRATE_MAX_FAILURES and not fast_render_unavailable())
            if retry or migrate:
                self._begin_preparation_locked(contact, reset_persona=False)
            session = Session(
                session_id=session_id, session_dir=session_dir, persona=contact.prompt(),
                source_image=contact.source_image, ref_audio=contact.ref_audio,
                guest_id=guest_id, contact_id=contact.id, contact_name=contact.name,
            )
            self._mirror_locked(session, contact)
            contact.last_called_at = time.time()
            contact.call_count += 1
            self.store.save_contact(contact)
            self._sessions[session_id] = session
        if retry:
            self._gpu.submit(self._prepare_idle, contact)
        elif migrate:
            self._gpu.submit(self._migrate_idle, contact)
        return session

    def delete_contact(self, guest_id: str, contact_id: str) -> list[str] | None:
        """연락처와 그 연락처에 건 세션을 지운다. 닫을 세션 id 목록, 없는 연락처면 None."""
        if self.store.delete_contact(guest_id, contact_id) is None:
            return None
        return self._drop_sessions(lambda s: s.guest_id == guest_id and s.contact_id == contact_id)

    def delete_guest(self, guest_id: str) -> list[str]:
        """게스트의 모든 데이터(연락처·세션)를 지운다. 닫을 세션 id 목록."""
        self.store.delete_guest(guest_id)
        return self._drop_sessions(lambda s: s.guest_id == guest_id)

    def _drop_sessions(self, pred) -> list[str]:
        with self._lock:
            removed = [self._sessions.pop(sid) for sid, s in list(self._sessions.items()) if pred(s)]
        for session in removed:
            shutil.rmtree(session.session_dir, ignore_errors=True)
        return [s.session_id for s in removed]

    # ── 세션 ──
    def get_session(self, session_id: str, touch: bool = True, owner: str | None = None) -> Session | None:
        """세션 조회. owner 를 주면 그 게스트의 세션만 돌려준다(남의 세션은 없는 것과 같다, LOG D26).
        touch=True(기본)면 마지막 활동 시각을 갱신한다 — API·WS 접근이 곧 활동."""
        with self._lock:
            session = self._sessions.get(session_id)
            # owner 를 줬으면 빈 값(쿠키 없음)은 어떤 세션과도 맞지 않는다
            if session is None or (owner is not None and (not owner or session.guest_id != owner)):
                return None
            if touch:
                session.last_active = time.time()  # 만료 판정과 경합하지 않게 락 안에서
        return session

    def touch(self, session_id: str) -> bool:
        return self.get_session(session_id) is not None

    def media_path(self, session: Session, filename: str) -> str | None:
        """클라이언트용 파일 이름(서버가 형식을 먼저 검사) → 실제 경로. idle·사진은 연락처 폴더, 응답은 세션 폴더."""
        m = _IDLE_FILE_RE.fullmatch(filename)
        if m:
            i = int(m.group(1))
            return session.idle_videos[i] if i < len(session.idle_videos) else None
        if filename == "source.jpg":
            return session.source_image
        return os.path.join(session.session_dir, filename)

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
        reply: dict = {"role": "assistant", "content": ""}

        def on_stage(stage: str, text: str | None) -> None:
            job.stage = stage
            if stage == STAGE_TTS and text is not None:
                job.response_text = text
                reply["content"] = text
                job.history_refs.append(reply)
                with self._lock:
                    session.conversation_history.append(reply)
            self._call(self._job_listener, session.session_id, job, None)

        def on_segment(segment) -> None:   # 조각 하나(음성 + 영상) 준비 — 바로 알린다(LOG D30)
            entry = {"index": segment.index, "text": segment.text,
                     "audio_filename": segment.audio_filename, "video_filename": segment.video_filename}
            job.segments.append(entry)
            session.last_active = time.time()
            self._call(self._job_listener, session.session_id, job, entry)

        def should_stop() -> bool:   # 통화를 끊었거나(end_call) 연락처·게스트를 지워 세션이 사라졌으면 남은 조각을 만들지 않는다
            with self._lock:
                return job.cancelled or self._sessions.get(session.session_id) is not session

        try:
            result = run_turn(
                persona_prompt=session.persona,
                history=session.conversation_history,
                ref_audio=session.ref_audio,
                source_image=session.source_image,
                out_dir=session.session_dir,
                turn_id=job.job_id,
                on_stage=on_stage,
                on_segment=on_segment,
                should_stop=should_stop,
            )
            if not result.segments:   # 조각이 하나도 없으면(첫 조각 전에 끊음·세션 삭제) 들려준 말이 없다 — 실패로 되돌린다
                raise RuntimeError("turn produced no segments")
            with self._lock:   # 중간에 실패했으면 내보낸 조각까지만 대화 기록에 남긴다
                reply["content"] = result.response_text
            job.response_text = result.response_text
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
        self._call(self._job_listener, session.session_id, job, None)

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

    def end_call(self, session_id: str) -> bool:
        """통화를 끊는다 — 그 세션의 진행 중·대기 중 응답 턴을 취소해 남은 조각을 만들지 않는다(여러 번 불러도 같다).

        세션·파일은 지우지 않는다(만료 정리가 치운다). 취소된 턴은 run_turn 이 다음 확인 때 멈추고, 결과는 부분 결과
        규칙을 따른다 — 조각을 하나라도 내보냈으면 done(내보낸 말까지), 아니면 error + 대화 기록 되돌리기.
        없는 세션이면 False.
        """
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                return False
            for job in session.jobs.values():
                if job.active:
                    job.cancelled = True
        return True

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

    def cleanup_guests(self, ttl: float = GUEST_TTL_S, now: float | None = None) -> list[str]:
        """마지막 사용 후 ttl 초가 지난 게스트를 통째로 지운다. 살아 있는 세션이 있으면 남긴다."""
        with self._lock:
            live = {s.guest_id for s in self._sessions.values()}
        removed = []
        for gid in self.store.expired_guest_ids(ttl, now):
            if gid in live:
                continue
            self.delete_guest(gid)
            removed.append(gid)
        self.store.sweep_orphans(now)   # 남은 쓰레기 폴더·guest.json 없는 폴더
        return removed
