"""
SoCall FastAPI 서버

업로드 페이지, 통화 페이지, REST API, WebSocket을 모두 제공합니다.
"""

import asyncio
import os
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, File, Form, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from config import (
    FASTAPI_HOST, FASTAPI_PORT,
    SESSION_DIR, STATIC_DIR, TEMPLATES_DIR,
)
from session_manager import SessionManager

manager = SessionManager()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 세션 정리 백그라운드 태스크
    async def cleanup_loop():
        while True:
            await asyncio.sleep(600)
            manager.cleanup_expired(ttl=3600)

    task = asyncio.create_task(cleanup_loop())
    yield
    task.cancel()


app = FastAPI(title="SoCall", lifespan=lifespan)

# 정적 파일 (css, js)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

templates = Jinja2Templates(directory=TEMPLATES_DIR)

# WebSocket 연결 저장 (session_id → set of websockets)
_ws_connections: dict[str, set[WebSocket]] = {}


# ──────────────────────────────────────────────
# 페이지
# ──────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def upload_page(request: Request):
    """업로드/설정 페이지"""
    return templates.TemplateResponse(request, "upload.html")


@app.get("/call/{session_id}", response_class=HTMLResponse)
async def call_page(request: Request, session_id: str):
    """영상통화 페이지"""
    session = manager.get_session(session_id)
    if session is None:
        return HTMLResponse("<h1>세션을 찾을 수 없습니다</h1>", status_code=404)
    return templates.TemplateResponse(request, "call.html", {"session_id": session_id})


# ──────────────────────────────────────────────
# API
# ──────────────────────────────────────────────

@app.post("/api/session")
async def create_session(
    photo: UploadFile = File(...),
    audio: UploadFile = File(...),
    chat_history: str = Form(...),
    api_key: str | None = Form(None),  # 선택 입력: Gemini 키 (in-memory 전용, 미응답)
):
    """세션 생성 + idle 영상 생성"""
    photo_data = await photo.read()
    audio_data = await audio.read()

    # 주의: api_key 는 manager 로만 전달되어 Session 에 in-memory 보관됨.
    # 응답·로그·디스크에 절대 포함하지 않음 (DR-3).
    session = manager.create_session(photo_data, audio_data, chat_history, api_key=api_key)

    # idle 영상 생성 (동기, GPU 작업이므로 스레드에서 실행)
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(None, manager.generate_idle, session.session_id)

    return JSONResponse({"session_id": session.session_id})


@app.get("/api/idle/{session_id}")
async def get_idle_videos(session_id: str):
    """idle 영상 URL 목록"""
    session = manager.get_session(session_id)
    if session is None:
        return JSONResponse({"error": "Session not found"}, status_code=404)

    idle_urls = [
        f"/media/{session_id}/{os.path.basename(v)}"
        for v in session.idle_videos
    ]
    return JSONResponse({"idle_videos": idle_urls})


@app.post("/api/message")
async def send_message(request: Request):
    """사용자 메시지 제출 → 백그라운드 파이프라인 시작"""
    body = await request.json()
    session_id = body.get("session_id")
    text = body.get("text", "").strip()

    if not session_id or not text:
        return JSONResponse({"error": "session_id and text required"}, status_code=400)

    session = manager.get_session(session_id)
    if session is None:
        return JSONResponse({"error": "Session not found"}, status_code=404)

    job_id = manager.submit_message(session_id, text)

    # 작업 완료 시 WebSocket 알림을 보내는 모니터 시작
    asyncio.create_task(_monitor_job(session_id, job_id))

    return JSONResponse({"job_id": job_id})


@app.get("/api/status/{session_id}/{job_id}")
async def get_status(session_id: str, job_id: str):
    """작업 상태 폴링"""
    job = manager.get_job(session_id, job_id)
    if job is None:
        return JSONResponse({"error": "Job not found"}, status_code=404)

    result = {"status": job.status}
    if job.status == "done":
        result["video_url"] = f"/media/{session_id}/{job.video_filename}"
        result["audio_url"] = f"/media/{session_id}/{job.audio_filename}"
        result["response_text"] = job.response_text
        if job.llm_provider:  # 사용 제공자 표시 (선택). 키는 절대 미포함.
            result["llm_provider"] = job.llm_provider
    elif job.status == "error":
        result["error"] = job.error
    return JSONResponse(result)


@app.get("/api/history/{session_id}")
async def get_history(session_id: str):
    """대화 기록"""
    session = manager.get_session(session_id)
    if session is None:
        return JSONResponse({"error": "Session not found"}, status_code=404)
    return JSONResponse({"messages": session.conversation_history})


# ──────────────────────────────────────────────
# 미디어 파일 서빙
# ──────────────────────────────────────────────

@app.get("/media/{session_id}/{filename}")
async def serve_media(session_id: str, filename: str):
    """세션별 미디어 파일 (mp4, wav) 서빙"""
    file_path = os.path.join(SESSION_DIR, session_id, filename)
    if not os.path.exists(file_path):
        return JSONResponse({"error": "File not found"}, status_code=404)

    if filename.endswith(".mp4"):
        media_type = "video/mp4"
    elif filename.endswith(".wav"):
        media_type = "audio/wav"
    else:
        media_type = "application/octet-stream"

    return FileResponse(file_path, media_type=media_type)


# ──────────────────────────────────────────────
# WebSocket (실시간 작업 완료 알림)
# ──────────────────────────────────────────────

@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str):
    await websocket.accept()

    if session_id not in _ws_connections:
        _ws_connections[session_id] = set()
    _ws_connections[session_id].add(websocket)

    try:
        while True:
            # 클라이언트 keepalive (ping 수신)
            await websocket.receive_text()
    except WebSocketDisconnect:
        _ws_connections[session_id].discard(websocket)


async def _monitor_job(session_id: str, job_id: str):
    """작업 완료를 모니터링하고 WebSocket으로 알립니다."""
    while True:
        await asyncio.sleep(1)
        job = manager.get_job(session_id, job_id)
        if job is None:
            break
        if job.status in ("done", "error"):
            msg = {"type": "job_complete", "job_id": job_id, "status": job.status}
            if job.status == "done":
                msg["video_url"] = f"/media/{session_id}/{job.video_filename}"
                msg["audio_url"] = f"/media/{session_id}/{job.audio_filename}"
                msg["response_text"] = job.response_text
            else:
                msg["error"] = job.error

            for ws in list(_ws_connections.get(session_id, [])):
                try:
                    await ws.send_json(msg)
                except Exception:
                    _ws_connections[session_id].discard(ws)
            break


# ──────────────────────────────────────────────
# 실행
# ──────────────────────────────────────────────

if __name__ == "__main__":
    uvicorn.run(app, host=FASTAPI_HOST, port=FASTAPI_PORT)
