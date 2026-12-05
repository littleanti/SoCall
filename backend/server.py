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

from avatar import AvatarError, FaceNotFoundError
from config import (
    FASTAPI_HOST, FASTAPI_PORT,
    SESSION_DIR, DIST_DIR,
    SESSION_TTL_S, SESSION_CLEANUP_INTERVAL_S,
    MAX_PHOTO_BYTES, MAX_AUDIO_BYTES, MAX_MESSAGE_CHARS,
)
from session_manager import Job, SessionManager

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("socall.server")

manager = SessionManager()

# WebSocket 연결 (session_id → sockets). 이벤트 루프 스레드에서만 만진다.
_ws_connections: dict[str, set[WebSocket]] = {}
# 워커 스레드가 WS 푸시를 넘길 이벤트 루프 (lifespan 에서 설정).
_loop: asyncio.AbstractEventLoop | None = None

SESSION_ID_RE = re.compile(r"[0-9a-f]{12}")
MEDIA_FILE_RE = re.compile(r"[A-Za-z0-9_.-]+\.(mp4|wav|jpg)")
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


def _on_job_update(session_id: str, job: Job) -> None:
    """GPU 워커 스레드에서 불린다. 메시지를 지금 스냅샷으로 만들어 루프에 넘긴다."""
    if job.status not in ("done", "error"):
        return
    loop = _loop
    if loop is None or loop.is_closed():
        return
    msg = job_complete_message(session_id, job)
    asyncio.run_coroutine_threadsafe(_broadcast(session_id, msg), loop)


def _drop_ws(session_id: str, ws: WebSocket) -> None:
    conns = _ws_connections.get(session_id)
    if conns is None:
        return
    conns.discard(ws)
    if not conns:
        _ws_connections.pop(session_id, None)


async def _broadcast(session_id: str, msg: dict) -> None:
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

    async def cleanup_loop():
        while True:
            await asyncio.sleep(SESSION_CLEANUP_INTERVAL_S)
            try:
                expired = await run_in_threadpool(manager.cleanup_expired, SESSION_TTL_S)
            except Exception:
                logger.exception("session cleanup failed")
                continue
            for sid in expired:
                _ws_connections.pop(sid, None)
            if expired:
                logger.info("expired sessions removed: %d", len(expired))

    task = asyncio.create_task(cleanup_loop())
    try:
        yield
    finally:
        task.cancel()
        manager.set_job_listener(None)
        _loop = None


app = FastAPI(title="SoCall", lifespan=lifespan)


class _SessionBodyLimit:
    """POST /api/session 의 Content-Length 가 상한을 넘으면 본문을 읽기 전에 413 (순수 ASGI)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["method"] == "POST" and scope["path"] == "/api/session":
            length = dict(scope.get("headers") or []).get(b"content-length", b"")
            if length.isdigit() and int(length) > MAX_SESSION_BODY:
                resp = _error(
                    f"업로드 파일이 너무 커요 (사진 {MAX_PHOTO_BYTES // _MB}MB, 목소리 {MAX_AUDIO_BYTES // _MB}MB까지).",
                    413,
                )
                await resp(scope, receive, send)
                return
        await self.app(scope, receive, send)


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
    """세션 생성 + 페르소나 분석 + idle 영상 생성."""
    try:
        photo_data = await _read_upload(photo, MAX_PHOTO_BYTES, "사진")
        audio_data = await _read_upload(audio, MAX_AUDIO_BYTES, "목소리")
    except _UploadError as e:
        return _error(e.message, e.status)

    # 페르소나 분석(LLM, 수 초~수십 초)은 스레드에서 — 이벤트 루프를 막지 않는다.
    # 대화 원문·분석 페르소나·name/my_name 은 Session 에만 보관(응답·로그·디스크 미포함, DR-6/7/8).
    session = await run_in_threadpool(
        manager.create_session, photo_data, audio_data, chat_history,
        name=name.strip(), my_name=my_name.strip(),
    )

    # idle 영상은 GPU 큐에서 — 다른 세션의 응답 작업과 겹치지 않는다.
    try:
        await asyncio.wrap_future(manager.submit_idle(session.session_id))
    except FaceNotFoundError as e:
        manager.discard_session(session.session_id)
        return _error(str(e), 422)
    except AvatarError as e:
        manager.discard_session(session.session_id)
        return _error(str(e), 503)
    except Exception:
        logger.exception("idle generation failed (session %s)", session.session_id)
        manager.discard_session(session.session_id)
        return _error("통화 준비 중 문제가 생겼어요. 잠시 후 다시 시도해 주세요.", 500)

    # 분석 메타만 노출 — 페르소나 요약·어휘 인용·대화 원문은 미포함 (DR-6/7).
    return JSONResponse({
        "session_id": session.session_id,
        "persona_analyzed": session.persona_analyzed,
    })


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
    return FileResponse(file_path, media_type=MEDIA_TYPES[m.group(1)])


# ──────────────────────────────────────────────
# WebSocket (실시간 작업 완료 알림)
# ──────────────────────────────────────────────

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()
    _ws_connections.setdefault(session_id, set()).add(websocket)
    manager.touch(session_id)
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
