<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-06-08 | Updated: 2026-06-08 -->

# static

## Purpose
Static assets served by FastAPI at `/static`: the call-screen client logic and the shared dark-theme stylesheet. `call.js` implements the entire call-page state machine — idle-video cycling, message submission, response playback, and real-time job notification.

## Key Files
| File | Description |
|------|-------------|
| `call.js` | Call-screen state machine: `LOADING → IDLE ⇄ WAITING → PLAYING → IDLE`. Preloads idle videos as Blob URLs, double-buffers them (`idleA`/`idleB`), sends messages to `POST /api/message`, and plays the response. Uses **WebSocket** (`/ws/{session_id}`) for completion, with `pollJobStatus` polling `/api/status/...` as fallback. |
| `style.css` | Mobile-first dark theme for both pages. Page styles are scoped under `.upload-page` / `.call-page` body classes. |

## For AI Agents

### Working In This Directory
- **Video is always `muted`** to satisfy browser autoplay policy. Audio is played separately via the **Web Audio API** (`AudioContext`), which is unlocked inside a user gesture (`ensureAudioContext()` called from `sendMessage`). Do not attach audio to the `<video>` element or unmute it — that re-introduces the autoplay block.
- The DOM contract is the element IDs defined in `templates/call.html` (`video-response`, `msg-input`, `send-btn`, `loading-overlay`, …). `call.js` looks them up at module load; renaming requires updating the template too.
- WebSocket and polling are **mutually exclusive per job**: polling starts only when the WebSocket is not open. Keep that guard (`if (!ws || ws.readyState !== WebSocket.OPEN)`) so a response isn't played twice.
- `currentJobId` acts as a re-entrancy lock — `sendMessage` returns early while a job is in flight. Preserve this when changing send logic.
- When you change a file here, bump its cache-bust version in `templates/*.html` (`call.js?v=4`, `style.css?v=2`).

### Testing Requirements
- No unit tests. Exercise in a real browser through the running server: send a message, confirm the loading dots → response video + cloned audio → return to idle.
- Console logs are prefixed `[SoCall]` — use them to trace the playback path.
- Test the polling fallback by blocking/closing the WebSocket; both paths call `playResponse`.

### Common Patterns
- Korean user-facing status strings (`'연결 중...'`, `'말하는 중...'`).
- Idle videos cycle via `ended` listeners + double-buffering (`swapToStandby`); response playback hides both idle buffers and restores them on `ended`.
- Defensive `.catch(() => {})` around `video.play()` calls (autoplay can reject).

## Dependencies

### Internal
- `templates/call.html` — defines the DOM elements and injects `SESSION_ID`; loads this script
- `server.py` — backing API: `/api/idle`, `/api/message`, `/api/status`, `/api/history`, `/media/...`, `/ws/...`

### External
- Browser APIs only — no build step, no bundler, no npm packages. Plain ES (modules-free) JavaScript.

<!-- MANUAL: Add notes below this line -->
