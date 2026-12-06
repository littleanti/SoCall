"""
게스트 계정 · 연락처 저장소 (TRD §13, LOG D26)

- 게스트 = 브라우저 쿠키에 든 32자리 hex id. 가입·로그인은 없다.
- 디스크: output/guests/<gid>/guest.json, contacts/<cid>/contact.json + 정규화 사진·목소리·대기 영상.
- 대화 원문과 원문이 든 프롬프트는 디스크에 쓰지 않는다(DR-6) — 말투 분석 필드만 저장하고,
  원문 기반 폴백 프롬프트는 Contact.runtime_prompt(메모리)에만 둔다.
- 메모리 캐시 + 락 하나. 같은 게스트·연락처는 늘 같은 객체다(준비 스레드와 요청 스레드가 공유).
  연락처 필드를 바꾸는 쪽(session_manager)은 자기 락 안에서 바꾸고 save_contact 를 부른다.
- GPU·LLM 에 의존하지 않는다.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from threading import RLock

from config import IDLE_VIDEO_COUNT, MAX_CONTACTS_PER_GUEST
from persona import DEFAULT_STYLE_ID, build_contact_prompt, normalize_character, normalize_style

logger = logging.getLogger(__name__)

GUEST_ID_RE = re.compile(r"[0-9a-f]{32}")
CONTACT_ID_RE = re.compile(r"[0-9a-f]{12}")

STATE_PREPARING = "preparing"
STATE_READY = "ready"
STATE_ERROR = "error"

GUEST_TOUCH_PERSIST_S = 600   # last_active 를 디스크에 쓰는 최소 간격(요청마다 쓰지 않게)
_INTERRUPTED = "준비가 중단됐어요. 다시 걸면 다시 준비해요."
_IDLE_MISSING = "대기 영상이 없어요. 다시 걸면 다시 준비해요."
_TRASH_PREFIX = ".trash-"     # 지울 폴더를 락 안에서 이 이름으로 옮기고, 실제 삭제는 락 밖에서 (리뷰 D26)
ORPHAN_GRACE_S = 3600         # guest.json 없는 게스트 폴더(삭제와 경합해 남은 것)를 치우기 전 유예


class ContactLimitError(Exception):
    """게스트당 연락처 상한(MAX_CONTACTS_PER_GUEST)을 넘었다."""


class GuestNotFound(Exception):
    """게스트가 (그 사이에) 지워졌다 — 모든 데이터 지우기와 경합한 업로드."""


@dataclass
class Guest:
    id: str
    dir: str
    created_at: float
    last_active: float
    persisted_active: float = 0.0   # 디스크에 마지막으로 쓴 last_active


@dataclass
class Contact:
    id: str
    guest_id: str
    dir: str
    name: str
    my_name: str = ""
    speech_style: str = DEFAULT_STYLE_ID   # 말투 프리셋 id — 분석된 말투가 없을 때만 쓴다 (LOG D34)
    character: str = ""                    # 인물 프리셋 id("girl"/"boy"/"") — 기본으로 만든 어린이 연락처 (LOG D34)
    created_at: float = field(default_factory=time.time)
    last_called_at: float | None = None
    call_count: int = 0
    state: str = STATE_PREPARING
    error: str | None = None
    persona_done: bool = False
    persona_analyzed: bool = False
    persona_fields: dict | None = None   # 분석된 other_persona (응답에 싣지 않는다)
    idle_done: int = 0
    idle_total: int = IDLE_VIDEO_COUNT
    idle_version: int = 1   # 대기 영상을 만든 방식의 판(config.IDLE_VERSION) — 낮으면 다음 통화 때 다시 만든다(LOG D31)
    idle_migrate_failures: int = 0   # 새 방식으로 다시 만들기가 잇달아 실패한 횟수 — 상한에 닿으면 더 시도하지 않는다
    # ── 메모리 전용 (디스크·응답 미기록) ──
    runtime_prompt: str | None = field(default=None, repr=False)   # 이번 프로세스에서 만든 프롬프트(원문 폴백 포함)
    deleted: bool = False

    @property
    def source_image(self) -> str:
        return os.path.join(self.dir, "source.jpg")

    @property
    def ref_audio(self) -> str:
        return os.path.join(self.dir, "ref_audio.wav")

    @property
    def idle_videos(self) -> list[str]:
        return [os.path.join(self.dir, f"idle_{i}.mp4") for i in range(self.idle_total)]

    def idle_ready(self) -> bool:
        return all(os.path.isfile(p) for p in self.idle_videos)

    def prompt(self) -> str:
        """통화 프롬프트 — 메모리 프롬프트 > 저장된 분석 필드 > 이름만 넣은 기본 프롬프트."""
        if self.runtime_prompt:
            return self.runtime_prompt
        return build_contact_prompt(self.persona_fields if self.persona_analyzed else None, self.name, self.my_name,
            style=self.speech_style, character=self.character,
        )

    def to_json(self) -> dict:
        return {
            "id": self.id, "name": self.name, "my_name": self.my_name,
            "speech_style": self.speech_style, "character": self.character,
            "created_at": self.created_at, "last_called_at": self.last_called_at, "call_count": self.call_count,
            "state": self.state, "error": self.error,
            "persona_done": self.persona_done, "persona_analyzed": self.persona_analyzed,
            "persona_fields": self.persona_fields, "idle_version": self.idle_version,
            "idle_migrate_failures": self.idle_migrate_failures,
        }

    def public(self) -> dict:
        """API 응답용 — 분석 필드·프롬프트는 싣지 않는다(DR-6/7)."""
        out = {
            "id": self.id, "name": self.name, "my_name": self.my_name,
            "speech_style": self.speech_style, "character": self.character,
            "state": self.state, "persona_done": self.persona_done, "persona_analyzed": self.persona_analyzed,
            "idle_done": self.idle_done, "idle_total": self.idle_total,
            "created_at": self.created_at, "last_called_at": self.last_called_at, "call_count": self.call_count,
        }
        if self.error:
            out["error"] = self.error
        return out

    @classmethod
    def from_json(cls, data: dict, guest_id: str, path: str) -> "Contact":
        fields = data.get("persona_fields")
        return cls(
            id=os.path.basename(path), guest_id=guest_id, dir=path,
            name=str(data.get("name") or ""), my_name=str(data.get("my_name") or ""),
            speech_style=normalize_style(data.get("speech_style")), character=normalize_character(data.get("character")),
            created_at=float(data.get("created_at") or 0.0),
            last_called_at=data.get("last_called_at"), call_count=int(data.get("call_count") or 0),
            state=data.get("state") if data.get("state") in (STATE_PREPARING, STATE_READY, STATE_ERROR) else STATE_ERROR,
            error=data.get("error"),
            persona_done=bool(data.get("persona_done")), persona_analyzed=bool(data.get("persona_analyzed")),
            persona_fields=fields if isinstance(fields, dict) else None,
            idle_version=int(data.get("idle_version") or 1),   # D31 이전 파일에는 없다 — 예전 방식(1)
            idle_migrate_failures=int(data.get("idle_migrate_failures") or 0),
        )


def _write_json(path: str, data: dict) -> None:
    """같은 폴더의 임시 파일에 쓰고 교체한다 — 쓰다 죽어도 반쪽 파일이 남지 않게."""
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _read_json(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


class GuestStore:
    def __init__(self, root: str):
        self.root = root
        os.makedirs(root, exist_ok=True)
        self._lock = RLock()
        self._guests: dict[str, Guest] = {}
        self._contacts: dict[str, dict[str, Contact]] = {}   # gid → {cid: Contact}, 처음 쓸 때 디스크에서 읽는다

    def _guest_dir(self, gid: str) -> str:
        return os.path.join(self.root, gid)

    def _detach_locked(self, path: str) -> str:
        """지울 폴더를 쓰레기 이름으로 옮긴다(락 안 — 빠르다). 실제 삭제는 호출부가 락 밖에서 _remove 로.

        옮기지 못하면(Windows 에서 열린 파일 등) 원래 경로를 돌려준다 — 그래도 락 밖에서 지운다.
        rmtree 를 락 안에서 하면 이벤트 루프에서 부르는 get_guest 까지 디스크 삭제가 끝날 때까지 멈춘다.
        """
        if not os.path.exists(path):
            return path
        trash = os.path.join(self.root, f"{_TRASH_PREFIX}{uuid.uuid4().hex}")
        try:
            os.replace(path, trash)
            return trash
        except OSError:
            return path

    @staticmethod
    def _remove(path: str) -> None:
        shutil.rmtree(path, ignore_errors=True)

    # ── 게스트 ──
    def create_guest(self) -> Guest:
        gid = secrets.token_hex(16)
        now = time.time()
        guest = Guest(gid, self._guest_dir(gid), now, now, now)
        os.makedirs(os.path.join(guest.dir, "contacts"), exist_ok=True)
        _write_json(os.path.join(guest.dir, "guest.json"), {"id": gid, "created_at": now, "last_active": now})
        with self._lock:
            self._guests[gid] = guest
            self._contacts[gid] = {}
        return guest

    def get_guest(self, gid) -> Guest | None:
        """쿠키 값 → Guest. 형식이 틀리거나 없으면 None (형식을 먼저 봐서 폴더 밖을 열지 않는다)."""
        if not isinstance(gid, str) or not GUEST_ID_RE.fullmatch(gid):
            return None
        with self._lock:
            guest = self._guests.get(gid)
            if guest is not None:
                return guest
            data = _read_json(os.path.join(self._guest_dir(gid), "guest.json"))
            if data is None:
                return None
            created = float(data.get("created_at") or time.time())
            active = float(data.get("last_active") or created)
            guest = Guest(gid, self._guest_dir(gid), created, active, active)
            self._guests[gid] = guest
            return guest

    def touch_guest(self, guest: Guest) -> None:
        now = time.time()
        with self._lock:
            guest.last_active = now
            if now - guest.persisted_active < GUEST_TOUCH_PERSIST_S or self._guests.get(guest.id) is not guest:
                return
            guest.persisted_active = now
            try:
                _write_json(os.path.join(guest.dir, "guest.json"),
                            {"id": guest.id, "created_at": guest.created_at, "last_active": now})
            except OSError:
                logger.exception("guest touch persist failed")

    def delete_guest(self, gid: str) -> list[Contact]:
        """게스트 폴더 전체를 지운다. 준비 중인 작업이 늦게 쓰지 않도록 연락처에 deleted 표시."""
        if not GUEST_ID_RE.fullmatch(gid):
            return []
        with self._lock:
            contacts = list(self._contacts.get(gid, {}).values())
            for c in contacts:
                c.deleted = True
            self._guests.pop(gid, None)
            self._contacts.pop(gid, None)
            target = self._detach_locked(self._guest_dir(gid))
        self._remove(target)
        return contacts

    def guest_ids(self) -> list[str]:
        try:
            return [n for n in os.listdir(self.root) if GUEST_ID_RE.fullmatch(n)]
        except OSError:
            return []

    def expired_guest_ids(self, ttl: float, now: float | None = None) -> list[str]:
        now = time.time() if now is None else now
        out = []
        for gid in self.guest_ids():
            guest = self.get_guest(gid)
            if guest is not None and now - guest.last_active > ttl:
                out.append(gid)
        return out

    def sweep_orphans(self, now: float | None = None) -> int:
        """남은 쓰레기 폴더와, guest.json 을 읽을 수 없는 게스트 폴더(유예 ORPHAN_GRACE_S 지남)를 지운다. 지운 수."""
        now = time.time() if now is None else now
        try:
            names = os.listdir(self.root)
        except OSError:
            return 0
        targets = []
        for name in names:
            path = os.path.join(self.root, name)
            if name.startswith(_TRASH_PREFIX):
                targets.append(path)
                continue
            # guest.json 이 아예 없을 때만 고아 — 잠깐 못 읽는 것(파일 잠금·깨진 쓰기)으로 살아 있는 게스트를 지우지 않는다
            if (not GUEST_ID_RE.fullmatch(name) or os.path.exists(os.path.join(path, "guest.json"))
                    or self.get_guest(name) is not None):
                continue
            try:
                stale = now - os.path.getmtime(path) > ORPHAN_GRACE_S
            except OSError:
                continue
            if stale:
                with self._lock:
                    if self._guests.get(name) is None:          # 그 사이 만들어진 게스트가 아니면
                        targets.append(self._detach_locked(path))
        for path in targets:
            self._remove(path)
        return len(targets)

    # ── 연락처 ──
    def _load_contacts_locked(self, gid: str) -> dict[str, Contact]:
        contacts = self._contacts.get(gid)
        if contacts is not None:
            return contacts
        contacts = {}
        cdir = os.path.join(self._guest_dir(gid), "contacts")
        names = sorted(os.listdir(cdir)) if os.path.isdir(cdir) else []
        for cid in names:
            if not CONTACT_ID_RE.fullmatch(cid):
                continue
            path = os.path.join(cdir, cid)
            data = _read_json(os.path.join(path, "contact.json"))
            if data is None:
                continue
            contact = Contact.from_json(data, gid, path)
            if self._normalize_loaded(contact):
                _write_json(os.path.join(path, "contact.json"), contact.to_json())
            contacts[cid] = contact
        self._contacts[gid] = contacts
        return contacts

    @staticmethod
    def _normalize_loaded(c: Contact) -> bool:
        """재시작 뒤 디스크 상태를 믿을 수 있게 고친다. 바꿨으면 True.

        - preparing 으로 남음(준비 중 재시작): 말투는 원문이 없어 다시 못 하므로 끝난 것으로 보고,
          대기 영상이 다 있으면 ready, 아니면 error(다시 걸면 대기 영상만 다시 만든다).
        - ready 인데 대기 영상이 모자람(파일 삭제·IDLE_VIDEO_COUNT 변경): error.
        """
        changed = not c.persona_done
        c.persona_done = True   # 재시작 뒤에는 원문이 없어 말투를 다시 분석할 수 없다 — 어느 상태든 끝난 것으로
        if c.state == STATE_PREPARING:
            if c.idle_ready():
                c.state, c.error, c.idle_done = STATE_READY, None, c.idle_total
            else:
                c.state, c.error, c.idle_done = STATE_ERROR, _INTERRUPTED, 0
            return True
        if c.state == STATE_READY and not c.idle_ready():
            c.state, c.error, c.idle_done = STATE_ERROR, _IDLE_MISSING, 0
            return True
        c.idle_done = c.idle_total if c.state == STATE_READY else 0
        return changed

    def list_contacts(self, gid: str) -> list[Contact]:
        """최근 통화 순, 그다음 최근 만든 순."""
        with self._lock:
            if self.get_guest(gid) is None:
                return []
            items = list(self._load_contacts_locked(gid).values())
        return sorted(items, key=lambda c: (c.last_called_at or 0.0, c.created_at), reverse=True)

    def new_contact(
        self, guest: Guest, name: str, my_name: str = "", speech_style: str = DEFAULT_STYLE_ID, character: str = "",
    ) -> Contact:
        """폴더를 만들고 캐시에 등록한다. contact.json 은 미디어를 저장한 뒤 save_contact 로 쓴다.

        Raises:
            GuestNotFound: 게스트가 그 사이 지워졌다(지운 폴더를 되살리지 않는다).  ContactLimitError: 상한.
        """
        with self._lock:
            if self._guests.get(guest.id) is not guest:
                raise GuestNotFound(guest.id)
            contacts = self._load_contacts_locked(guest.id)
            if len(contacts) >= MAX_CONTACTS_PER_GUEST:
                raise ContactLimitError()
            cid = uuid.uuid4().hex[:12]
            path = os.path.join(guest.dir, "contacts", cid)
            os.makedirs(path, exist_ok=True)
            contact = Contact(id=cid, guest_id=guest.id, dir=path, name=name, my_name=my_name,
                              speech_style=normalize_style(speech_style), character=normalize_character(character))
            contacts[cid] = contact
        return contact

    def get_contact(self, gid: str, cid) -> Contact | None:
        if not isinstance(cid, str) or not CONTACT_ID_RE.fullmatch(cid):
            return None
        with self._lock:
            if self.get_guest(gid) is None:
                return None
            return self._load_contacts_locked(gid).get(cid)

    def save_contact(self, contact: Contact) -> None:
        with self._lock:
            if contact.deleted:
                return
            try:
                _write_json(os.path.join(contact.dir, "contact.json"), contact.to_json())
            except OSError:
                logger.exception("contact save failed (%s)", contact.id)

    def delete_contact(self, gid: str, cid: str) -> Contact | None:
        with self._lock:
            contact = self.get_contact(gid, cid)
            if contact is None:
                return None
            self._contacts.get(gid, {}).pop(cid, None)
            contact.deleted = True
            target = self._detach_locked(contact.dir)
        self._remove(target)
        return contact

    def discard_contact(self, contact: Contact) -> None:
        """만들다 실패했거나 게스트째 지워진 연락처를 흔적 없이 지운다(게스트가 없어도)."""
        with self._lock:
            contact.deleted = True
            self._contacts.get(contact.guest_id, {}).pop(contact.id, None)
        self.purge_deleted(contact)

    def purge_deleted(self, contact: Contact) -> None:
        """지운 연락처에 늦게 끝난 작업이 다시 만든 폴더를 치운다(SadTalker 가 출력 폴더를 다시 만든다)."""
        if not contact.deleted:
            return
        targets = []
        with self._lock:
            targets.append(self._detach_locked(contact.dir))
            if self.get_guest(contact.guest_id) is None:   # 게스트째 지워졌으면 빈 게스트 폴더도
                targets.append(self._detach_locked(self._guest_dir(contact.guest_id)))
        for path in targets:
            self._remove(path)
