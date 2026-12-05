<!-- Generated: 2026-06-08 | Updated: 2026-12-05 -->

# SoCall

## Purpose
SoCall (Social Call) is an **AI video-call companion service for social welfare** — it helps elderly users who miss a deceased family member or friend by recreating that person's face, voice, and speaking style for a video-call-style conversation. A user starts as a cookie-based **guest** (no sign-up), saves a **contact** (photo, voice sample, optional chat history) once, and calls it any time; the app builds a persona, generates spoken responses with a cloned voice, and animates the photo into a talking-head video.

The backend is a **FastAPI** server orchestrating a three-stage AI pipeline (LLM → TTS → talking-head video). The LLM stage is **Google Gemini only** (`gemini-3.1-flash-lite`, REST via `requests` in `backend/llm.py`): the server holds a key pool in `backend/.env` (`GEMINI_API_KEYS`, gitignored) and rotates to the next key on 429 / timeout / 5xx (LOG D22). There is no user key input and no Ollama fallback. The frontend is a mobile-first dark-themed **React 18 + TypeScript + Vite + Tailwind SPA** (`frontend/`); FastAPI serves its build output (`frontend/dist/`) and falls back to `index.html` for SPA deep-links. Real-time job completion uses WebSocket (with polling fallback).

## Key Files
| File | Description |
|------|-------------|
| `backend/server.py` | FastAPI entry point. Serves the REST API, media files, the WebSocket notification endpoint, and the React SPA (`frontend/dist/` via `/assets` mount + a catch-all `index.html` fallback for deep-links). Run with `python backend/server.py` from the repo root (build the frontend first). |
| `backend/config.py` | Single source of truth for all paths (`SESSION_DIR`, `SADTALKER_DIR`, `DIST_DIR`, etc.) and model/server settings. `BASE_DIR` is `backend/`; `REPO_ROOT` is its parent. Vendored/generated resources (`SadTalker/`, `output/`) and `frontend/dist` resolve against `REPO_ROOT`. Auto-creates required directories on import. |
| `backend/pipeline.py` | One-turn orchestrator: `run_turn(..., on_stage, on_segment, should_stop)` runs `generate_response` (Gemini via `llm.py`) → `split_segments` (cuts only between words — sentence end `.!?…。！？`, comma `,，、`, or a space; the last character is read after stripping closing quotes/brackets `_CLOSERS`; a deterministic DP picks the split with the lowest cost = first-segment ready time + per-segment overhead + cut penalty + squared predicted gap over 1s, from the measured model audio ≈ 1.0 + 0.125×chars s and ready ≈ 1.22×audio; first segment ≤ 24 chars, segments 12–40 chars, constants `SEGMENT_*` in `pipeline.py`) → per segment `tts.synthesize_voice` (a `tts-ahead` thread runs ahead of video, queue 2) → `avatar.animate_avatar`, calling `on_stage("llm"|"tts"|"video", text)` before the first segment and `on_segment(Segment)` as each segment's wav+mp4 (`response_<job>_<nn>`) is ready (LOG D30). `should_stop()` is checked before the LLM call, before each TTS segment and before each video segment; once it is true no further segments are made. A `BaseException` in the TTS thread is re-raised as `RuntimeError`. UI-agnostic; a failure before the first segment raises `LLMError` / `TTSError` / `AvatarError`, a failure after it returns only the delivered segments. |
| `backend/persona.py` | Persona analysis, torch-free: `parse_kakao_chat_tail` → `analyze_persona` → `build_call_persona_prompt` / `extract_json`; `PersonaAnalysis`, `PERSONA_FIELDS`, `ANALYSIS_SYSTEM`. Entry point `resolve_persona(chat, name, my_name)` never raises — falls back to static `build_persona`. |
| `backend/tts.py` / `avatar.py` / `media.py` / `compat.py` | XTTS v2 voice cloning / SadTalker talking-head + idle videos (`FaceNotFoundError`) / ffmpeg H.264 transcode / PyTorch 2.11+ patches. `TTS` and SadTalker are imported lazily on first use (after `compat.apply()`), so importing `server` does not load torch. |
| `backend/render.py` | Fast facerender path (LOG D30) used first by `avatar.animate_avatar`: per-photo cached source features, fp16 autocast, batch 8, `RENDER_FRAME_STEP` 3 (one frame in three generated, the rest lerped, output stays 25fps; also applies to idle videos; set 2 to trade speed for quality), GPU feathered paste + low-frequency colour fix, single ffmpeg rawvideo-pipe H.264 encode (ffmpeg stderr goes to a temp file so the pipe cannot block; on failure the process is killed and reaped and the log tail goes into `RenderError`). Any exception falls back to the stock SadTalker path; `SOCALL_FAST_RENDER=0` disables it, and it is not attempted at all when SadTalker's `keypoint_transformation` import failed (stock path only). Imports torch only inside functions; models are passed in by `avatar`. |
| `backend/session_manager.py` | Contact preparation + call sessions + jobs (LOG D26). `create_contact` normalizes uploads into the contact dir and returns immediately in state `preparing`; persona analysis runs on an I/O pool (4) and idle generation on the GPU queue in parallel, **once per contact**, then `ready` (or `error` with a user-facing message, e.g. no face). `start_call(guest_id, contact_id)` creates a session: instantly `ready` for a ready contact, mirroring progress for a preparing one, re-running idle generation for a failed one. One GPU queue (`ThreadPoolExecutor(max_workers=1)`) serializes **both** idle generation and reply turns; `submit_message` raises `SessionNotReady` (→ 409) until ready. Job/session listeners (set by `server`) are called from worker threads — the server pushes WS `job_stage`/`job_segment`/`job_complete`/`session_state` from them (job listener signature `(sid, job, segment|None)`, `Job.segments`, LOG D30). A failed turn removes the history entries it added (by identity); a turn that fails after its first segment ends `done` with the assistant entry rewritten to the delivered text. `end_call(sid)` (from `POST /api/session/{sid}/end`, sent once by the frontend on hang-up/leaving the call page) sets `Job.cancelled` on the session's active jobs; a turn's `should_stop` is `job.cancelled` or the session no longer being registered (contact/guest deleted), so remaining segments are skipped and the turn ends `done` with what was delivered (stopped before the first segment → the normal error path with rollback). The session and its files are kept. Sessions are owned by a guest (`get_session(sid, owner=gid)`; other guests get None → 404/4404) and expire by `last_active` (1h); guests expire after 30 days unused (`cleanup_guests`). Lock order: `SessionManager._lock` → `GuestStore._lock`. Raw chat and the static fallback prompt stay in memory only (DR-6/7). |
| `backend/guest_store.py` | Guest accounts + contacts on disk (`output/guests/<gid>/contacts/<cid>/`: `contact.json`, `source.jpg`, `ref_audio.wav`, `idle_N.mp4`) with an in-memory cache and one lock. Atomic JSON writes; ids are regex-checked before any path is built; a `deleted` flag blocks late writes from background jobs. Persists persona analysis fields only — never raw chat or prompts. GPU/LLM-free. |
| `frontend/src/lib/speech.ts` | **Phase 6 voice mode** — wraps `SpeechRecognition`/`webkitSpeechRecognition` (ko-KR, interimResults, `continuous=false` for turn-taking VAD). Exposes `isSpeechSupported()` and a `SpeechHandle` with idempotent `start`/`stop`/`abort`. Used by `hooks/useVoiceInput` for the voice/text toggle (ambient types in `frontend/src/types/speech.d.ts`); unsupported browsers fall back to text mode. |
| `backend/requirements.txt` | Python dependencies. Note: PyTorch (CUDA) and Coqui `TTS` are installed separately — see README. |
| `frontend/` | React 18 + TS + Vite + Tailwind SPA. Build with `cd frontend && npm install && npm run build` → `frontend/dist/` (gitignored). Dev: `npm run dev` (Vite HMR, proxies `/api`·`/media`·`/ws` → `:8000`). See `frontend/AGENTS.md` if present. |
| `README.md` | Full project documentation (architecture diagram, API table, build/run, config reference). Keep in sync with code changes. |

## Subdirectories
| Directory | Purpose |
|-----------|---------|
| `frontend/` | React SPA source + tooling. `frontend/dist/` is the built UI FastAPI serves (gitignored — always `npm run build`). |
| `assets/` | Sample input data for testing (photo, voice, chat) (see `assets/AGENTS.md`) |
| `SadTalker/` | **Vendored** talking-head engine, cloned separately (`git clone OpenTalker/SadTalker`). Not part of this repo's source. |
| `gfpgan/` | **Vendored** face-restoration weights/cache used by SadTalker. Not edited directly. |
| `output/` | **Generated** (gitignored): `output/guests/` per-guest contacts (30-day expiry), `output/sessions/` per-call response media (1h), `output/results/` SadTalker temp output. |

## For AI Agents

### Working In This Directory
- **작업 규칙**: 루트 `CLAUDE.md` GR-1/GR-2 — 모든 작업 명령은 `docs/PRD.md`·`TRD.md`·`PLAN.md`·`LOG.md` 갱신으로 시작하고 끝낸다. 보조 문서: `docs/WIREFRAMES.md`·`PERSONA.md`·`RUNBOOK.md`·`VOICE_TROUBLESHOOTING.md`.
- **Architecture is FastAPI backend + React SPA frontend.** The live app is the FastAPI server (`backend/server.py` + `session_manager.py` + `pipeline.py` and its stage modules) serving the React build (`frontend/dist/`). The old Jinja2 templates + vanilla-JS UI (`backend/templates/`, `backend/static/`) and the Streamlit `socall.py`/`app.py` are **retired/removed** — do not reintroduce them. Project memory references to Streamlit/LivePortrait are stale; the current talking-head engine is **SadTalker**.
- **Frontend lives in `frontend/` and must be built before serving.** `frontend/dist` is gitignored; run `cd frontend && npm install && npm run build` after cloning or changing frontend code. The backend serves whatever is in `dist`.
- **All configuration goes through `backend/config.py`.** Never hardcode paths, ports, or model names elsewhere — add a constant to `backend/config.py` and import it.
- **`pipeline.py` and its stage modules (`llm`, `persona`, `tts`, `avatar`, `render`, `media`) must stay UI-agnostic.** They raise exceptions (`LLMError`, `TTSError`, `AvatarError`); the server/session layer handles them. Do not import FastAPI or any web framework into them. Persona helpers in `persona.py` must remain side-effect free (no disk writes, no logging of raw text) and torch-free.
- **Never run GPU work outside the session manager's GPU queue** (`_prepare_idle` via `create_contact`/`start_call`, `submit_message`) and never call blocking work (LLM, GPU, file trees) directly in an `async` handler — use `run_in_threadpool` / `asyncio.wrap_future`. A blocked event loop stalls every user and WS keepalive.
- **Phase 6 voice mode is entirely frontend-side.** `frontend/src/lib/speech.ts` wraps the browser Web Speech API; the backend is unchanged (recognized text goes through the existing `POST /api/message`). The call state machine (`CallPage` + `hooks/useVoiceInput`) gains a `LISTENING` state: `IDLE→LISTENING→WAITING→PLAYING→LISTENING` (auto-re-listen after response ends, 400ms re-listen delay). Half-duplex: mic is stopped while a job is running or a response is playing to prevent echo/feedback. Guard rails: mic-permission denial (`not-allowed`) and 8 consecutive silent cycles both fall back to text mode with a toast; unsupported browsers (notably iOS Safari) never show the toggle (`isSpeechSupported()`). The recognizer is created once on mount with callbacks delegated through refs (StrictMode-safe; cleanup aborts it).
- **GPU work is serialized** through `SessionManager`'s single-worker executor. Long-running model calls (TTS, SadTalker) must run inside that executor or via `run_in_executor`, never directly on the event loop.
- Models are expensive singletons (`get_tts_model`, `get_llm`, `get_sadtalker_models`). Reuse the getters; don't reload models per request.

### Testing Requirements
- No automated test suite exists. Verify changes by running the full app and exercising the flow end-to-end.
- **Frontend gate**: `cd frontend && npm run build` must pass (`tsc --noEmit` + `vite build`) and produce `frontend/dist/index.html` + `frontend/dist/assets/` before serving.
- **Backend static check**: `python -m py_compile backend/*.py` should pass.
- Prerequisites: Node.js (frontend build), CUDA GPU, `backend/.env` with `GEMINI_API_KEYS` (copy `backend/.env.example`), ffmpeg, SadTalker cloned with checkpoints, and Coqui `TTS` installed.
- Use files in `assets/` as test inputs for the upload form.
- The pipeline degrades gracefully when optional deps are missing (lazy `TTS`/SadTalker imports in `tts.py`/`avatar.py`) — importing them at module top would break that and make `server` import torch.
- Tests: `.venv/Scripts/python.exe -m unittest discover -s backend/tests` (no GPU/network; pipeline is faked).

### Common Patterns
- Korean-language docstrings, comments, and user-facing strings throughout. Match this convention.
- Module-level singletons guarded by `global` + `None` checks for model/preprocessing caches.
- Dataclasses (`Session`, `Job`) for state; status strings flow `pending → processing → done | error`.

## Dependencies

### External
- **FastAPI + Uvicorn** — web server and ASGI runtime (also serves the React `dist/`)
- **React 18 + TypeScript + Vite + Tailwind** — frontend SPA (`frontend/`, Node toolchain, built separately from the Python venv)
- **Gemini REST** — LLM access via `requests` (`backend/llm.py`, key pool rotation). No LangChain.
- **Coqui TTS (`xtts_v2`)** — multilingual voice cloning (installed separately)
- **SadTalker** — photo + audio → talking-head video (cloned separately)
- **PyTorch / torchaudio (CUDA 12.8+, 2.11+)** — model runtime; `compat.py` applies compatibility patches
- Pinned for compatibility: `numpy<2.0.0`, `transformers==4.36.2`

<!-- MANUAL: Add project-specific notes below this line -->
