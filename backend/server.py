"""
SoCall FastAPI 서버 (TRD §3.4)

REST API, WebSocket, 미디어 서빙, 그리고 React SPA(frontend/dist) 정적 서빙을 담당한다.
블로킹 작업(페르소나 분석 LLM·GPU)은 이벤트 루프 밖에서 돌린다 — 루프가 멈추면 다른 사용자의
요청·WS keepalive 까지 함께 멈춘다(LOG D23).
"""

import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, File, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from config import (
    FASTAPI_HOST, FASTAPI_PORT,
    DIST_DIR,
    SESSION_TTL_S, SESSION_CLEANUP_INTERVAL_S,
    MAX_PHOTO_BYTES, MAX_AUDIO_BYTES, MAX_MESSAGE_CHARS,
    GUEST_COOKIE, GUEST_TTL_S, MAX_CONTACTS_PER_GUEST, MAX_NAME_CHARS,
    WARMUP_ON_START,
)
from guest_store import Guest
from persona import normalize_character, normalize_style
from session_manager import (
    ContactLimitError, ContactNotFound, GuestNotFound, Job, Session, SessionManager, SessionNotReady,
)
from media import MediaInputError

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("socall.server")

manager = SessionManager()

# WebSocket 연결 (session_id → sockets). 이벤트 루프 스레드에서만 만진다.
_ws_connections: dict[str, set[WebSocket]] = {}
# 워커 스레드가 WS 푸시를 넘길 이벤트 루프 (lifespan 에서 설정).
_loop: asyncio.AbstractEventLoop | None = None
# 세션별 전송 락 — 한 소켓에 동시 send 를 막고 job_stage → job_complete 순서를 지킨다(asyncio.Lock 은 FIFO).
_send_locks: dict[str, asyncio.Lock] = {}

SESSION_ID_RE = re.compile(r"[0-9a-f]{12}")
# 클라이언트에 내주는 파일만 — 원본 목소리(ref_audio.wav)·idle 무음 wav 는 서빙하지 않는다(LOG D24).
MEDIA_FILE_RE = re.compile(r"(?:idle_\d{1,2}\.(mp4)|response_[0-9a-f]{8}_\d{2}\.(mp4|wav)|source\.(jpg))")
WS_CLOSE_NOT_FOUND = 4404  # 세션 없음 — 클라이언트는 재연결하지 않는다
MEDIA_TYPES = {"mp4": "video/mp4", "wav": "audio/wav", "jpg": "image/jpeg"}
_MB = 1024 * 1024
# multipart 전체 상한(파일 둘 + 대화 내역·폼 여유). Content-Length 로 본문을 읽기 전에 거른다.
MAX_UPLOAD_BODY = MAX_PHOTO_BYTES + MAX_AUDIO_BYTES + 2 * _MB
UPLOAD_PATHS = {"/api/contacts"}   # 본문 상한을 거는 업로드 경로 (LOG D26: /api/session → /api/contacts)
_NO_GUEST = "게스트 계정이 없어요. 처음 화면에서 다시 시작해 주세요."
_NO_CONTACT = "연락처를 찾을 수 없어요."


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


# ──────────────────────────────────────────────
# 작업 완료 푸시 (SessionManager 리스너 → 이벤트 루프)
# ──────────────────────────────────────────────

def segment_payload(session_id: str, segment: dict) -> dict:
    """응답 조각 하나의 클라이언트용 표현 (LOG D30)."""
    return {
        "index": segment["index"],
        "video_url": f"/media/{session_id}/{segment['video_filename']}",
        "audio_url": f"/media/{session_id}/{segment['audio_filename']}",
        "text": segment["text"],
    }


def job_segment_message(session_id: str, job: Job, segment: dict) -> dict:
    return {"type": "job_segment", "job_id": job.job_id, **segment_payload(session_id, segment)}


def job_complete_message(session_id: str, job: Job) -> dict:
    msg = {"type": "job_complete", "job_id": job.job_id, "status": job.status}
    if job.status == "done":
        msg["segments"] = [segment_payload(session_id, s) for s in list(job.segments)]
        msg["response_text"] = job.response_text
    elif job.status == "error":
        msg["error"] = job.error
    return msg


def job_stage_message(job: Job) -> dict:
    msg = {"type": "job_stage", "job_id": job.job_id, "stage": job.stage}
    if job.response_text:
        msg["response_text"] = job.response_text
    return msg


def _push(session_id: str, msg: dict) -> None:
    """작업 스레드에서 루프로 WS 메시지를 넘긴다(스냅샷은 호출부가 만든다)."""
    loop = _loop
    if loop is None or loop.is_closed():
        return
    coro = _broadcast(session_id, msg)
    try:
        asyncio.run_coroutine_threadsafe(coro, loop)
    except RuntimeError:  # 종료 중 루프가 닫힘 — 보낼 곳이 없다
        coro.close()


def _on_job_update(session_id: str, job: Job, segment: dict | None = None) -> None:
    """GPU 워커 스레드에서 불린다 — 단계 진입은 job_stage, 조각 준비는 job_segment, 끝나면 job_complete."""
    if segment is not None:
        _push(session_id, job_segment_message(session_id, job, segment))
    elif job.status in ("done", "error"):
        _push(session_id, job_complete_message(session_id, job))
    elif job.stage:
        _push(session_id, job_stage_message(job))


def _on_session_update(session_id: str, session: Session) -> None:
    """준비 상태 변화(분석 완료·idle 진행·ready·error)를 WS session_state 로."""
    _push(session_id, {"type": "session_state", **session.state_payload()})


def _drop_ws(session_id: str, ws: WebSocket) -> None:
    conns = _ws_connections.get(session_id)
    if conns is None:
        return
    conns.discard(ws)
    if not conns:
        _ws_connections.pop(session_id, None)


async def _broadcast(session_id: str, msg: dict) -> None:
    if not _ws_connections.get(session_id):
        return  # 받을 소켓이 없다 — 만료 뒤 늦게 온 푸시가 락을 다시 만들지 않게
    lock = _send_locks.setdefault(session_id, asyncio.Lock())
    async with lock:
        for ws in list(_ws_connections.get(session_id, ())):
            try:
                await ws.send_json(msg)
            except Exception:
                _drop_ws(session_id, ws)


async def _close_sockets(session_ids) -> None:
    """지운 세션의 소켓을 4404 로 닫는다 — 클라이언트는 재연결을 멈추고 "통화가 끝났어요"로 간다."""
    for sid in session_ids:
        _send_locks.pop(sid, None)
        for ws in list(_ws_connections.pop(sid, ())):
            try:
                await ws.close(code=WS_CLOSE_NOT_FOUND)
            except Exception:
                pass


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _loop
    _loop = asyncio.get_running_loop()
    manager.set_job_listener(_on_job_update)
    manager.set_session_listener(_on_session_update)
    if WARMUP_ON_START:
        manager.warmup()

    async def cleanup_loop():
        while True:
            await asyncio.sleep(SESSION_CLEANUP_INTERVAL_S)
            try:
                expired = await run_in_threadpool(manager.cleanup_expired, SESSION_TTL_S)
                gone = await run_in_threadpool(manager.cleanup_guests, GUEST_TTL_S)
            except Exception:
                logger.exception("session cleanup failed")
                continue
            await _close_sockets(expired)
            if expired:
                logger.info("expired sessions removed: %d", len(expired))
            if gone:
                logger.info("expired guests removed: %d", len(gone))

    task = asyncio.create_task(cleanup_loop())
    try:
        yield
    finally:
        task.cancel()
        manager.set_job_listener(None)
        manager.set_session_listener(None)
        _loop = None


app = FastAPI(title="SoCall", lifespan=lifespan)


class _UploadBodyLimit:
    """업로드(POST /api/contacts) 본문이 상한을 넘으면 413 (순수 ASGI).

    - Content-Length 가 있으면 본문을 읽기 전에 바로 거른다.
    - 없으면(청크 전송) 받는 바이트를 세다가 넘는 순간 읽기를 끊고(disconnect 로 위장) 앱의 응답을
      버린 뒤 413 을 보낸다 — 멀티파트 파서가 상한 없이 임시 파일에 쓰는 것을 막는다(LOG D24).
    """

    def __init__(self, app):
        self.app = app

    @staticmethod
    def _too_large():
        return _error(
            f"업로드 파일이 너무 커요 (사진 {MAX_PHOTO_BYTES // _MB}MB, 목소리 {MAX_AUDIO_BYTES // _MB}MB까지).",
            413,
        )

    async def __call__(self, scope, receive, send):
        if not (scope["type"] == "http" and scope["method"] == "POST" and scope["path"] in UPLOAD_PATHS):
            await self.app(scope, receive, send)
            return
        length = dict(scope.get("headers") or []).get(b"content-length", b"")
        if length.isdigit() and int(length) > MAX_UPLOAD_BODY:
            await self._too_large()(scope, receive, send)
            return

        received = 0
        exceeded = False
        started = False

        async def counting_receive():
            nonlocal received, exceeded
            if exceeded:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > MAX_UPLOAD_BODY:
                    exceeded = True
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            nonlocal started
            if exceeded and not started:
                return  # 앱이 만든 오류 응답 대신 아래에서 413 을 보낸다
            started = True
            await send(message)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except Exception:
            if not exceeded:
                raise
        if exceeded and not started:
            await self._too_large()(scope, receive, send)


app.add_middleware(_UploadBodyLimit)

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class _SameOriginWrites:
    """다른 사이트가 보낸 쓰기 요청(/api 의 POST·DELETE 등)을 본문을 읽기 전에 403 으로 막는다 (순수 ASGI, 리뷰 D26).

    SameSite=Lax 쿠키는 교차 사이트 POST 에 실리지 않지만, 그 응답의 Set-Cookie 는 저장된다(최상위 이동).
    그래서 다른 사이트의 자동 제출 폼이 POST /api/guest 로 사용자의 게스트 쿠키를 새 게스트로 덮어써
    연락처를 잃게 할 수 있었다. 브라우저가 붙이는 Sec-Fetch-Site(없으면 Origin)로 같은 출처만 받는다.
    둘 다 없으면(curl·테스트 클라이언트·아주 오래된 브라우저) 통과 — 브라우저가 보내는 교차 사이트 요청에는 둘 중 하나가 붙는다.
    """

    def __init__(self, app):
        self.app = app

    @staticmethod
    def allowed(headers: dict) -> bool:
        site = headers.get(b"sec-fetch-site")
        if site is not None:
            return site in (b"same-origin", b"none")
        origin = headers.get(b"origin")
        if origin is None:
            return True
        host = headers.get(b"host", b"").decode("latin-1")
        try:
            netloc = urlsplit(origin.decode("latin-1")).netloc   # "null"(샌드박스·file) → "" → 거부
        except ValueError:
            return False
        return bool(host) and netloc == host

    async def __call__(self, scope, receive, send):
        if (scope["type"] == "http" and scope["method"] in _UNSAFE_METHODS and scope["path"].startswith("/api/")
                and not self.allowed(dict(scope.get("headers") or []))):
            await _error("다른 사이트에서 보낸 요청은 받을 수 없어요.", 403)(scope, receive, send)
            return
        await self.app(scope, receive, send)


app.add_middleware(_SameOriginWrites)   # 나중에 더한 것이 바깥 — 크기 검사보다 먼저 거른다


# ──────────────────────────────────────────────
# API
# ──────────────────────────────────────────────

class _UploadError(Exception):
    def __init__(self, message: str, status: int):
        super().__init__(message)
        self.message = message
        self.status = status


async def _read_upload(upload: UploadFile, limit: int, label: str) -> bytes:
    """업로드를 1MB 씩 읽으며 상한을 넘으면 즉시 중단한다(Content-Length 없는 청크 전송 대비)."""
    buf = bytearray()
    while True:
        chunk = await upload.read(_MB)
        if not chunk:
            break
        buf.extend(chunk)
        if len(buf) > limit:
            raise _UploadError(f"{label} 파일이 너무 커요 (최대 {limit // _MB}MB).", 413)
    if not buf:
        raise _UploadError(f"{label} 파일이 비어 있어요.", 400)
    return bytes(buf)


# ── 게스트 계정 (LOG D26) ──

def _guest(cookies) -> Guest | None:
    return manager.store.get_guest(cookies.get(GUEST_COOKIE, ""))


def _owner(cookies) -> str:
    """세션 소유 확인용 게스트 id — 쿠키가 없거나 틀리면 "" (어떤 세션과도 맞지 않는다)."""
    guest = _guest(cookies)
    return guest.id if guest else ""


def _set_guest_cookie(response: JSONResponse, request: Request, gid: str) -> None:
    # httpOnly — 스크립트가 읽지 못한다. SameSite=Lax — 다른 사이트의 POST·DELETE 에는 실리지 않는다(CSRF).
    response.set_cookie(GUEST_COOKIE, gid, max_age=int(GUEST_TTL_S), httponly=True, samesite="lax",
                        secure=request.url.scheme == "https", path="/")


def _guest_info(guest: Guest) -> dict:
    return {"created_at": guest.created_at, "contact_count": len(manager.store.list_contacts(guest.id))}


@app.post("/api/guest")
async def create_guest(request: Request):
    """게스트 계정을 만든다. 이미 유효한 쿠키가 있으면 그 게스트를 그대로 쓴다(두 번 눌러도 하나)."""
    guest = _guest(request.cookies)
    if guest is None:
        guest = await run_in_threadpool(manager.store.create_guest)
    else:
        manager.store.touch_guest(guest)
    resp = JSONResponse({"guest": _guest_info(guest)})
    _set_guest_cookie(resp, request, guest.id)
    return resp


@app.get("/api/guest")
async def get_guest(request: Request):
    guest = _guest(request.cookies)
    if guest is None:
        return _error(_NO_GUEST, 401)
    manager.store.touch_guest(guest)
    resp = JSONResponse(_guest_info(guest))
    _set_guest_cookie(resp, request, guest.id)   # 쓸 때마다 30일 연장
    return resp


@app.delete("/api/guest")
async def delete_guest(request: Request):
    """모든 데이터(연락처·통화)를 지우고 쿠키를 없앤다."""
    guest = _guest(request.cookies)
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(GUEST_COOKIE, path="/")
    if guest is not None:
        sids = await run_in_threadpool(manager.delete_guest, guest.id)
        await _close_sockets(sids)
    return resp


# ── 연락처 (LOG D26) ──

@app.get("/api/contacts")
async def list_contacts(request: Request):
    guest = _guest(request.cookies)
    if guest is None:
        return _error(_NO_GUEST, 401)
    manager.store.touch_guest(guest)
    return JSONResponse({"contacts": manager.contacts_public(guest.id)})


@app.post("/api/contacts")
async def create_contact(
    request: Request,
    photo: UploadFile = File(...),
    audio: UploadFile = File(...),
    chat_history: str = Form(""),      # 선택 — 없으면 이름만 넣은 기본 프롬프트(고른 말투 프리셋 — 기본 친근한)
    name: str = Form(""),              # 상대방(아바타) 이름 — 필수
    my_name: str = Form(""),           # 대화 속 나의 이름 — 선택(이중 분석·호칭)
    speech_style: str = Form(""),      # 선택 — 말투 프리셋 id. 모르는 값·빈값은 friendly (LOG D34)
    character: str = Form(""),         # 선택 — "girl"/"boy"(기본 어린이), 모르는 값·빈값은 "" (LOG D34)
):
    """연락처 만들기 — 업로드를 검증·정규화해 저장하고 바로 돌려준다. 말투·대기 영상 준비는 백그라운드."""
    guest = _guest(request.cookies)
    if guest is None:
        return _error(_NO_GUEST, 401)
    name, my_name = name.strip(), my_name.strip()
    if not name:
        return _error("상대방 이름을 입력해 주세요.", 400)
    if len(name) > MAX_NAME_CHARS or len(my_name) > MAX_NAME_CHARS:
        return _error(f"이름은 {MAX_NAME_CHARS}자까지 쓸 수 있어요.", 400)
    try:
        photo_data = await _read_upload(photo, MAX_PHOTO_BYTES, "사진")
        audio_data = await _read_upload(audio, MAX_AUDIO_BYTES, "목소리")
    except _UploadError as e:
        return _error(e.message, e.status)

    # 파일 쓰기·디코드는 스레드에서. 대화 원문은 준비 작업 인자로만(응답·로그·디스크 미포함, DR-6/7).
    try:
        contact = await run_in_threadpool(
            manager.create_contact, guest, photo_data, audio_data, chat_history, name, my_name,
            normalize_style(speech_style), normalize_character(character),
        )
    except ContactLimitError:
        return _error(f"연락처는 {MAX_CONTACTS_PER_GUEST}명까지 만들 수 있어요. 안 쓰는 연락처를 지워 주세요.", 409)
    except MediaInputError as e:  # 사진이 아님·목소리 디코드 불가·말소리 3초 미만 (LOG D25)
        return _error(str(e), 400)
    except GuestNotFound:         # 올리는 동안 "모든 데이터 지우기" — 되살리지 않는다
        return _error(_NO_GUEST, 401)
    info = manager.contact_public(guest.id, contact.id)
    if info is None:              # 응답 직전에 지워짐(같은 경합)
        return _error(_NO_GUEST, 401)
    manager.store.touch_guest(guest)
    return JSONResponse({"contact": info})


@app.get("/api/contacts/{contact_id}")
async def get_contact(contact_id: str, request: Request):
    guest = _guest(request.cookies)
    if guest is None:
        return _error(_NO_GUEST, 401)
    info = manager.contact_public(guest.id, contact_id)
    if info is None:
        return _error(_NO_CONTACT, 404)
    return JSONResponse({"contact": info})


@app.delete("/api/contacts/{contact_id}")
async def delete_contact(contact_id: str, request: Request):
    guest = _guest(request.cookies)
    if guest is None:
        return _error(_NO_GUEST, 401)
    sids = await run_in_threadpool(manager.delete_contact, guest.id, contact_id)
    if sids is None:
        return _error(_NO_CONTACT, 404)
    await _close_sockets(sids)
    return JSONResponse({"ok": True})


@app.get("/api/contacts/{contact_id}/photo")
async def get_contact_photo(contact_id: str, request: Request):
    guest = _guest(request.cookies)
    contact = manager.store.get_contact(guest.id, contact_id) if guest else None
    if contact is None or not os.path.isfile(contact.source_image):
        return _error("File not found", 404)
    return FileResponse(contact.source_image, media_type="image/jpeg",
                        headers={"Cache-Control": "private, max-age=86400"})


@app.post("/api/contacts/{contact_id}/call")
async def call_contact(contact_id: str, request: Request):
    """연락처에 건다 → 통화 세션. 준비된 연락처면 state=ready 로 바로 돌아온다(업로드·분석·대기 영상 생략)."""
    guest = _guest(request.cookies)
    if guest is None:
        return _error(_NO_GUEST, 401)
    try:
        session = await run_in_threadpool(manager.start_call, guest.id, contact_id)
    except ContactNotFound:
        return _error(_NO_CONTACT, 404)
    manager.store.touch_guest(guest)
    return JSONResponse({"session_id": session.session_id, "state": session.state})


# ── 통화 세션 (만든 게스트만 — 다른 게스트에게는 없는 세션, LOG D26) ──

@app.get("/api/session/{session_id}")
async def get_session_state(session_id: str, request: Request):
    """준비 상태 — {state, persona_done, persona_analyzed, idle_done, idle_total, contact_name, error?}"""
    session = manager.get_session(session_id, owner=_owner(request.cookies))
    if session is None:
        return _error("통화가 끝났거나 찾을 수 없어요.", 404)
    return JSONResponse(session.state_payload())


@app.post("/api/session/{session_id}/end")
async def end_call(session_id: str, request: Request):
    """통화 끊기 — 진행 중·대기 중 응답 턴의 남은 조각을 만들지 않는다. 본문 없음, 여러 번 불러도 200 {"ok": true}.
    세션은 지우지 않는다(만료 정리가 치운다). 남의 세션·없는 세션은 404."""
    if manager.get_session(session_id, touch=False, owner=_owner(request.cookies)) is None:
        return _error("통화가 끝났거나 찾을 수 없어요.", 404)
    manager.end_call(session_id)
    return JSONResponse({"ok": True})


@app.get("/api/idle/{session_id}")
async def get_idle_videos(session_id: str, request: Request):
    """idle 영상 URL 목록"""
    session = manager.get_session(session_id, owner=_owner(request.cookies))
    if session is None:
        return _error("Session not found", 404)
    idle_urls = [f"/media/{session_id}/{os.path.basename(v)}" for v in session.idle_videos]
    return JSONResponse({"idle_videos": idle_urls})


@app.post("/api/message")
async def send_message(request: Request):
    """사용자 메시지 제출 → GPU 큐에 응답 턴 등록. 완료는 WS(job_complete) 또는 /api/status."""
    try:
        body = await request.json()
    except Exception:
        return _error("요청 형식이 올바르지 않아요.", 400)
    if not isinstance(body, dict):
        return _error("요청 형식이 올바르지 않아요.", 400)

    session_id = body.get("session_id")
    text = body.get("text")
    if not isinstance(session_id, str) or not isinstance(text, str) or not session_id or not text.strip():
        return _error("session_id and text required", 400)
    text = text.strip()
    if len(text) > MAX_MESSAGE_CHARS:
        return _error(f"메시지는 {MAX_MESSAGE_CHARS}자까지 보낼 수 있어요.", 400)

    if manager.get_session(session_id, owner=_owner(request.cookies)) is None:
        return _error("Session not found", 404)
    try:
        job_id = manager.submit_message(session_id, text)
    except SessionNotReady as e:
        if e.args and e.args[0] == "error":
            return _error("통화를 준비하지 못했어요. 홈에서 다시 걸어 주세요.", 409)
        return _error("아직 통화 준비 중이에요. 잠시만 기다려 주세요.", 409)
    except ValueError:  # 조회 직후 만료된 드문 경합
        return _error("Session not found", 404)
    return JSONResponse({"job_id": job_id})


@app.get("/api/status/{session_id}/{job_id}")
async def get_status(session_id: str, job_id: str, request: Request):
    """작업 상태 폴링 (WS 미연결 시 폴백)"""
    owned = manager.get_session(session_id, owner=_owner(request.cookies)) is not None
    job = manager.get_job(session_id, job_id) if owned else None
    if job is None:
        return _error("Job not found", 404)
    msg = job_complete_message(session_id, job)
    msg.pop("type")
    msg.pop("job_id")
    if job.active:  # 진행 중이면 단계·선표시 텍스트·지금까지 준비된 조각도 (WS 미연결 폴링 경로, LOG D24·D30)
        msg["stage"] = job.stage
        msg["segments"] = [segment_payload(session_id, s) for s in list(job.segments)]
        if job.response_text:
            msg["response_text"] = job.response_text
    return JSONResponse(msg)


@app.get("/api/history/{session_id}")
async def get_history(session_id: str, request: Request):
    """대화 기록"""
    session = manager.get_session(session_id, owner=_owner(request.cookies))
    if session is None:
        return _error("Session not found", 404)
    return JSONResponse({"messages": list(session.conversation_history)})


# ──────────────────────────────────────────────
# 미디어 파일 서빙
# ──────────────────────────────────────────────

@app.get("/media/{session_id}/{filename}")
async def serve_media(session_id: str, filename: str, request: Request):
    """세션별 미디어(mp4·wav·jpg). sid·파일명 형식을 먼저 검사하고, 세션이 가리키는 곳에서만 연다 —
    idle·사진은 연락처 폴더, 응답은 세션 폴더(LOG D26). 남의 세션이면 404."""
    m = MEDIA_FILE_RE.fullmatch(filename)
    if not SESSION_ID_RE.fullmatch(session_id) or m is None:
        return _error("File not found", 404)
    session = manager.get_session(session_id, owner=_owner(request.cookies))
    file_path = manager.media_path(session, filename) if session else None
    if file_path is None or not os.path.isfile(file_path):
        return _error("File not found", 404)
    ext = next(g for g in m.groups() if g)
    return FileResponse(file_path, media_type=MEDIA_TYPES[ext])


# ──────────────────────────────────────────────
# WebSocket (실시간 작업 완료 알림)
# ──────────────────────────────────────────────

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()
    # 없는 세션이면 4404 로 닫는다 — 클라이언트는 재연결을 멈추고 "통화 종료" 화면으로 간다(LOG D24).
    owner = _owner(websocket.cookies)
    if not SESSION_ID_RE.fullmatch(session_id) or manager.get_session(session_id, owner=owner) is None:
        await websocket.close(code=WS_CLOSE_NOT_FOUND)
        return
    _ws_connections.setdefault(session_id, set()).add(websocket)
    try:
        while True:
            # 클라이언트 keepalive(30s ping) — 통화 화면이 열려 있는 동안 세션을 살려 둔다.
            await websocket.receive_text()
            manager.touch(session_id)
    except WebSocketDisconnect:
        pass
    except Exception:
        pass
    finally:
        _drop_ws(session_id, websocket)


# ──────────────────────────────────────────────
# React SPA 서빙 (frontend/dist)
#
# 주의: 위의 /api·/media·/ws 라우트가 먼저 등록되어 우선권을 가진다.
# 아래 /assets 마운트와 catch-all 폴백은 그 다음에 등록되어야 한다.
# ──────────────────────────────────────────────

# 해시된 빌드 에셋 (js/css). dist가 빌드된 경우에만 마운트.
_assets_dir = os.path.join(DIST_DIR, "assets")
if os.path.isdir(_assets_dir):
    app.mount("/assets", StaticFiles(directory=_assets_dir), name="assets")


@app.get("/{full_path:path}")
async def spa_fallback(full_path: str):
    """React SPA 서빙 + 딥링크 폴백.

    실제 파일(favicon 등)이 dist에 있으면 그대로 반환하고,
    없으면 index.html 을 반환해 클라이언트 라우터가 /call/<id> 등을 처리한다.
    """
    index_path = os.path.join(DIST_DIR, "index.html")
    if not os.path.exists(index_path):
        return _error("Frontend not built. Run: cd frontend && npm install && npm run build", 503)

    candidate = os.path.normpath(os.path.join(DIST_DIR, full_path))
    # 경로 탈출 방지: DIST_DIR 내부 경로만 허용 (형제 디렉터리 prefix 오통과 차단).
    # commonpath 는 다른 드라이브(Windows) 경로에서 ValueError → 탈출로 간주.
    try:
        within_dist = os.path.commonpath([DIST_DIR, candidate]) == DIST_DIR
    except ValueError:
        within_dist = False
    if full_path and within_dist and os.path.isfile(candidate):
        return FileResponse(candidate)

    return FileResponse(index_path)


# ──────────────────────────────────────────────
# 실행
# ──────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(app, host=FASTAPI_HOST, port=FASTAPI_PORT)
