<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-06-08 | Updated: 2026-06-08 -->

# templates

## Purpose
Jinja2 HTML templates rendered by `server.py` via `Jinja2Templates`. Two pages drive the entire UX: the upload/setup page (landing) and the video-call page. Both are mobile-first, Korean-language, and link the shared dark-theme stylesheet from `static/`.

## Key Files
| File | Description |
|------|-------------|
| `upload.html` | Landing page (`GET /`). Form for photo + voice sample + chat history; submits `multipart/form-data` to `POST /api/session`, shows a "준비 중" loading state during idle-video generation, then redirects to `/call/{session_id}`. Contains its own inline `<script>` (preview + submit). |
| `call.html` | Video-call page (`GET /call/{session_id}`). Defines the video buffers (`video-idle-a/b`, `video-response`), chat area, message input, and status bar. Injects `SESSION_ID` from the server, then loads `static/call.js`. |

## For AI Agents

### Working In This Directory
- `call.html` receives `session_id` from the server and exposes it to JS as `const SESSION_ID = "{{ session_id }}"`. The call-screen logic lives in `static/call.js`, not here — keep behavior there and structure here.
- `upload.html` keeps its small form logic inline (it is page-specific and runs before any session exists). Don't move it to `call.js`.
- Stylesheet and script links are **cache-busted** with query strings (`style.css?v=2`, `call.js?v=4`). Bump the version number when you change the corresponding `static/` file, or the browser may serve a stale copy.
- All copy is in Korean — match it.

### Testing Requirements
- Render through the running server (templates use Jinja context like `{{ session_id }}`); opening the raw `.html` file will not substitute variables.
- Verify the upload→redirect→call flow end-to-end in a browser.

### Common Patterns
- Mobile viewport lock (`maximum-scale=1, user-scalable=no`) and body class hooks (`upload-page`, `call-page`) that select page-specific CSS in `static/style.css`.
- Element IDs in the markup are the contract `static/call.js` binds to (`msg-input`, `send-btn`, `video-response`, …). Renaming an ID here requires the matching change in the JS.

## Dependencies

### Internal
- `static/style.css` — shared styling (linked by both pages)
- `static/call.js` — call-page behavior (loaded by `call.html`)
- `server.py` — renders these templates and provides the `session_id` context

### External
- **Jinja2** — templating engine

<!-- MANUAL: Add page-specific notes below this line -->
