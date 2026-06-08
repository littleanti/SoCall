<!-- Generated: 2026-06-08 | Updated: 2026-06-08 -->

# SoCall

## Purpose
SoCall (Social Call) is an **AI video-call companion service for social welfare** — it helps elderly users who miss a deceased family member or friend by recreating that person's face, voice, and speaking style for a video-call-style conversation. A user uploads a photo, a voice sample, and chat history; the app builds a persona, generates spoken responses with a cloned voice, and animates the photo into a talking-head video.

The backend is a **FastAPI** server orchestrating a three-stage AI pipeline (LLM → TTS → talking-head video). The frontend is a mobile-first dark-themed web UI (vanilla JS + Jinja2 templates) that streams idle/response videos and uses WebSocket (with polling fallback) for real-time job completion.

## Key Files
| File | Description |
|------|-------------|
| `backend/server.py` | FastAPI entry point. Serves upload + call pages, REST API, media files, and the WebSocket notification endpoint. Run with `python backend/server.py` from the repo root. |
| `backend/config.py` | Single source of truth for all paths (`SESSION_DIR`, `SADTALKER_DIR`, etc.) and model/server settings. `BASE_DIR` is `backend/`; `REPO_ROOT` is its parent. Vendored/generated resources (`SadTalker/`, `output/`) resolve against `REPO_ROOT`; source-adjacent resources (`templates/`, `static/`) against `BASE_DIR`. Auto-creates required directories on import. |
| `backend/pipeline.py` | UI-agnostic AI pipeline: LLM response (`generate_response`), TTS voice cloning (`synthesize_voice`), SadTalker talking-head video (`animate_avatar`), and idle-video generation. All models loaded as cached singletons. Applies PyTorch 2.11+ compatibility patches. |
| `backend/session_manager.py` | Session lifecycle + background jobs. `SessionManager` serializes GPU work via a `ThreadPoolExecutor(max_workers=1)` and auto-cleans expired sessions. |
| `backend/requirements.txt` | Python dependencies. Note: PyTorch (CUDA) and Coqui `TTS` are installed separately — see README. |
| `README.md` | Full project documentation (architecture diagram, API table, install/run, config reference). Keep in sync with code changes. |
| `app.py` | **Deprecated** — old Streamlit single-file app, being removed (deleted in working tree). Do not extend; the current architecture is the FastAPI server. |

## Subdirectories
| Directory | Purpose |
|-----------|---------|
| `backend/templates/` | Jinja2 HTML templates for the upload and call pages (see `backend/templates/AGENTS.md`) |
| `backend/static/` | CSS and JS served at `/static` — the call-screen state machine lives here (see `backend/static/AGENTS.md`) |
| `assets/` | Sample input data for testing (photo, voice, chat) (see `assets/AGENTS.md`) |
| `SadTalker/` | **Vendored** talking-head engine, cloned separately (`git clone OpenTalker/SadTalker`). Not part of this repo's source. |
| `gfpgan/` | **Vendored** face-restoration weights/cache used by SadTalker. Not edited directly. |
| `output/` | **Generated** (gitignored): `output/sessions/` per-session media, `output/results/` SadTalker temp output. |

## For AI Agents

### Working In This Directory
- **Architecture has moved on from Streamlit.** The live app is the FastAPI server (`backend/server.py` + `backend/session_manager.py` + `backend/pipeline.py`). Ignore/remove `app.py`; the project memory references `socall.py`/Streamlit/LivePortrait, which are stale — the current talking-head engine is **SadTalker**, not LivePortrait.
- **All configuration goes through `backend/config.py`.** Never hardcode paths, ports, or model names elsewhere — add a constant to `backend/config.py` and import it.
- **`backend/pipeline.py` must stay UI-agnostic.** It raises exceptions (e.g. `AvatarError`); the server/session layer handles them. Do not import FastAPI or any web framework into `backend/pipeline.py`.
- **GPU work is serialized** through `SessionManager`'s single-worker executor. Long-running model calls (TTS, SadTalker) must run inside that executor or via `run_in_executor`, never directly on the event loop.
- Models are expensive singletons (`get_tts_model`, `get_llm`, `get_sadtalker_models`). Reuse the getters; don't reload models per request.

### Testing Requirements
- No automated test suite exists. Verify changes by running the full app and exercising the flow end-to-end.
- Prerequisites: CUDA GPU, `ollama serve` with the configured model pulled (`qwen3:4b`), ffmpeg, SadTalker cloned with checkpoints, and Coqui `TTS` installed.
- Use files in `assets/` as test inputs for the upload form.
- The pipeline degrades gracefully when optional deps are missing (`TTS`/SadTalker import guards) — a code change that imports them unconditionally will break that fallback.

### Common Patterns
- Korean-language docstrings, comments, and user-facing strings throughout. Match this convention.
- Module-level singletons guarded by `global` + `None` checks for model/preprocessing caches.
- Dataclasses (`Session`, `Job`) for state; status strings flow `pending → processing → done | error`.

## Dependencies

### External
- **FastAPI + Uvicorn** — web server and ASGI runtime
- **LangChain + langchain-ollama** — LLM access (Ollama, `qwen3:4b`)
- **Coqui TTS (`xtts_v2`)** — multilingual voice cloning (installed separately)
- **SadTalker** — photo + audio → talking-head video (cloned separately)
- **PyTorch / torchaudio (CUDA 12.8+, 2.11+)** — model runtime; pipeline applies compatibility patches
- Pinned for compatibility: `numpy<2.0.0`, `transformers==4.36.2`

<!-- MANUAL: Add project-specific notes below this line -->
