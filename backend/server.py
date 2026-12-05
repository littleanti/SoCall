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

import uvicorn
from fastapi import FastAPI, File, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from config import (
    FASTAPI_HOST, FASTAPI_PORT,
    SESSION_DIR, DIST_DIR,
    SESSION_TTL_S, SESSION_CLEANUP_INTERVAL_S,
    MAX_PHOTO_BYTES, MAX_AUDIO_BYTES, MAX_MESSAGE_CHARS,
    WARMUP_ON_START,
)
from session_manager import Job, Session, SessionManager, SessionNotReady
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
MEDIA_FILE_RE = re.compile(r"(?:idle_\d{1,2}\.(mp4)|response_[0-9a-f]{8}\.(mp4|wav)|source\.(jpg))")
WS_CLOSE_NOT_FOUND = 4404  # 세션 없음 — 클라이언트는 재연결하지 않는다
MEDIA_TYPES = {"mp4": "video/mp4", "wav": "audio/wav", "jpg": "image/jpeg"}
_MB = 1024 * 1024
# multipart 전체 상한(파일 둘 + 대화 내역·폼 여유). Content-Length 로 본문을 읽기 전에 거른다.
MAX_SESSION_BODY = MAX_PHOTO_BYTES + MAX_AUDIO_BYTES + 2 * _MB


def _error(message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status)


# ──────────────────────────────────────────────
# 작업 완료 푸시 (SessionManager 리스너 → 이벤트 루프)
# ──────────────────────────────────────────────

def job_complete_message(session_id: str, job: Job) -> dict:
    msg = {"type": "job_complete", "job_id": job.job_id, "status": job.status}
    if job.status == "done":
        msg["video_url"] = f"/media/{session_id}/{job.video_filename}"
        msg["audio_url"] = f"/media/{session_id}/{job.audio_filename}"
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


def _on_job_update(session_id: str, job: Job) -> None:
    """GPU 워커 스레드에서 불린다 — 단계 진입은 job_stage, 끝나면 job_complete."""
    if job.status in ("done", "error"):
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
            except Exception:
                logger.exception("session cleanup failed")
                continue
            for sid in expired:
                _send_locks.pop(sid, None)
                for ws in list(_ws_connections.pop(sid, ())):
                    try:
                        await ws.close(code=WS_CLOSE_NOT_FOUND)
                    except Exception:
                        pass
            if expired:
                logger.info("expired sessions removed: %d", len(expired))

    task = asyncio.create_task(cleanup_loop())
    try:
        yield
    finally:
        task.cancel()
        manager.set_job_listener(None)
        manager.set_session_listener(None)
        _loop = None


app = FastAPI(title="SoCall", lifespan=lifespan)


class _SessionBodyLimit:
    """POST /api/session 본문이 상한을 넘으면 413 (순수 ASGI).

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
        if not (scope["type"] == "http" and scope["method"] == "POST" and scope["path"] == "/api/session"):
            await self.app(scope, receive, send)
            return
        length = dict(scope.get("headers") or []).get(b"content-length", b"")
        if length.isdigit() and int(length) > MAX_SESSION_BODY:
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
                if received > MAX_SESSION_BODY:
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


app.add_middleware(_SessionBodyLimit)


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


@app.post("/api/session")
async def create_session(
    photo: UploadFile = File(...),
    audio: UploadFile = File(...),
    chat_history: str = Form(...),
    name: str = Form(""),              # 상대방(아바타) 이름 — 빈값이면 분석 생략·정적 폴백(422 회귀 방지)
    my_name: str = Form(""),           # 나의 이름 — 선택(이중 분석 트리거)
):
    """세션 생성 — 업로드를 검증·저장하고 바로 돌려준다. 분석·idle 준비는 백그라운드(LOG D24).

    준비 상황은 GET /api/session/{sid} 또는 WS session_state 로 본다.
    """
    try:
        photo_data = await _read_upload(photo, MAX_PHOTO_BYTES, "사진")
        audio_data = await _read_upload(audio, MAX_AUDIO_BYTES, "목소리")
    except _UploadError as e:
        return _error(e.message, e.status)

    # 파일 쓰기(최대 수십 MB)는 스레드에서. 대화 원문·이름은 Session 에만(응답·로그·디스크 미포함, DR-6/7/8).
    try:
        session = await run_in_threadpool(
            manager.create_session, photo_data, audio_data, chat_history,
            name=name.strip(), my_name=my_name.strip(),
        )
    except MediaInputError as e:  # 사진이 아님·목소리 디코드 불가·말소리 3초 미만 (LOG D25)
        return _error(str(e), 400)
    return JSONResponse({"session_id": session.session_id, "state": session.state})


@app.get("/api/session/{session_id}")
async def get_session_state(session_id: str):
    """준비 상태 — {state: preparing|ready|error, persona_done, persona_analyzed, idle_done, idle_total, error?}"""
    session = manager.get_session(session_id)
    if session is None:
        return _error("통화가 끝났거나 찾을 수 없어요.", 404)
    return JSONResponse(session.state_payload())


@app.get("/api/idle/{session_id}")
async def get_idle_videos(session_id: str):
    """idle 영상 URL 목록"""
    session = manager.get_session(session_id)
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

    if manager.get_session(session_id) is None:
        return _error("Session not found", 404)
    try:
        job_id = manager.submit_message(session_id, text)
    except SessionNotReady as e:
        if e.args and e.args[0] == "error":
            return _error("통화를 준비하지 못했어요. 처음 화면에서 다시 시작해 주세요.", 409)
        return _error("아직 통화 준비 중이에요. 잠시만 기다려 주세요.", 409)
    except ValueError:  # 조회 직후 만료된 드문 경합
        return _error("Session not found", 404)
    return JSONResponse({"job_id": job_id})


@app.get("/api/status/{session_id}/{job_id}")
async def get_status(session_id: str, job_id: str):
    """작업 상태 폴링 (WS 미연결 시 폴백)"""
    job = manager.get_job(session_id, job_id)
    if job is None:
        return _error("Job not found", 404)
    msg = job_complete_message(session_id, job)
    msg.pop("type")
    msg.pop("job_id")
    if job.active:  # 진행 중이면 단계·선표시 텍스트도 (WS 미연결 폴링 경로, LOG D24)
        msg["stage"] = job.stage
        if job.response_text:
            msg["response_text"] = job.response_text
    return JSONResponse(msg)


@app.get("/api/history/{session_id}")
async def get_history(session_id: str):
    """대화 기록"""
    session = manager.get_session(session_id)
    if session is None:
        return _error("Session not found", 404)
    return JSONResponse({"messages": list(session.conversation_history)})


# ──────────────────────────────────────────────
# 미디어 파일 서빙
# ──────────────────────────────────────────────

@app.get("/media/{session_id}/{filename}")
async def serve_media(session_id: str, filename: str):
    """세션별 미디어(mp4·wav·jpg). sid·파일명 형식을 먼저 검사해 세션 폴더 밖을 열지 못하게 한다."""
    m = MEDIA_FILE_RE.fullmatch(filename)
    if not SESSION_ID_RE.fullmatch(session_id) or m is None:
        return _error("File not found", 404)
    file_path = os.path.join(SESSION_DIR, session_id, filename)
    if not os.path.isfile(file_path):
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
    if not SESSION_ID_RE.fullmatch(session_id) or not manager.touch(session_id):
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
