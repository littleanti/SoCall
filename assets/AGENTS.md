<!-- Parent: ../AGENTS.md -->
<!-- Generated: 2026-06-08 | Updated: 2026-06-08 -->

# assets

## Purpose
Sample input data for testing the upload flow. These correspond to the three inputs the upload form expects (photo, voice sample, chat history) and let you exercise the full pipeline without sourcing real user data.

## Key Files
| File | Description |
|------|-------------|
| `sample_photo.png` | Sample portrait image for the "인물 사진" upload field. |
| `sample_chat.txt` | Sample chat-export text for the "대화 내역" field; used by `build_persona()` to construct the persona prompt. |
| `sample_voice.wav` | Sample voice clip for the "목소리 샘플" field (voice cloning reference). |

## For AI Agents

### Working In This Directory
- These are **test fixtures**, not application code. Nothing in `server.py`/`pipeline.py` loads them automatically — they are uploaded manually through the form or used in ad-hoc scripts.
- Keep samples small and non-sensitive. Do not commit real personal photos, voices, or private conversations.
- The chat sample should reflect a realistic Korean chat-export format, since `build_persona` reproduces the speaker's tone and word choice from it.

### Testing Requirements
- Use these as inputs when manually verifying the upload → session → call flow.

## Dependencies

### Internal
- Consumed (manually) by the upload form in `templates/upload.html` → `POST /api/session` in `server.py`.

<!-- MANUAL: Add notes below this line -->
