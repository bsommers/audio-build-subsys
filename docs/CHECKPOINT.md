---
status: IN PROGRESS — needs resume
next: `./scripts/verify.sh`
---

# Checkpoint — audio-build — 2026-12-09

**Status:** IN PROGRESS — needs resume (Task 1 web research + Task 2 scaffold/contracts complete; awaiting owner gates & API key for Task 1 live spikes, or ready for offline Task 3)

- **Repo / Branch:** `origin` → https://github.com/bsommers/audio-build-subsys (public), branch `main`
- **Python / Toolchain:** Python `3.13.7` via `uv` (`.python-version = 3.13`, `.venv/` synced with `uv sync --python 3.13 --group dev`), `ffmpeg` and `gcloud` available on PATH.

## Done (with evidence)
- **Task 1 (web research):** `specs/001-audio-build/research.md` created (`c070b07`). Documented Lyria pricing/API (`lyria-3.5` $0.08, `lyria-3-clip-preview` $0.04, `client.interactions.create`), Gemini TTS model IDs (`gemini-3.8-flash-tts`, etc.), Vertex AI Lyria (`lyria-002`, `lyria-3-clip-preview`, `lyria-3-pro-preview`), and two critical owner gates.
- **Task 2 (scaffold + contracts):** `pyproject.toml`, `uv.lock`, `schemas/{audio-result,error}.v1.json`, `scripts/verify.sh`, `src/audio_build/{__init__,errors,models,config,secrets}.py`, `src/audio_build/providers/base.py`, `src/audio_build/sinks/base.py`, and tests `M1–M4`, `X2`, `X3`.
- **Verification baseline:** `./scripts/verify.sh` → `ruff check src tests` clean, `mypy src` clean (9 source files), `pytest` → **26 passed in 0.97s** (21 unit, 5 security).

## Owner Gates & Decisions Needed
1. **`lyria-live` shutdown (2026-12-15):** Google AI Studio / Gemini API release notes announce `lyria-realtime-exp`, `BidiGenerateMusic`, and `live.music.connect` shut down on December 15, 2026 with no direct replacement. Decide whether to drop `providers/lyria_live.py` & `live_console.py` and route `ambience` -> `lyria` (keeping generic `LiveSession`/`AudioSink` contracts), or still build Task 8/live engine against `fake` only.
2. **`flow-music` gate (§7 R-FLOW):** No official Google Flow Music API exists; `useapi.net` requires a Google Flow browser refresh token + paid useapi.net plan ($8–$64/mo) and carries ToS/account-flag risk (useapi.net recommends a dedicated secondary Google account). Decide whether to drop `flow-music` or proceed under a secondary account.
3. **Live API spikes (Task 1 remaining):** No `GEMINI_API_KEY`, `USEAPI_TOKEN`, or `~/.config/audio-build/credentials.toml` present yet. Provide `GEMINI_API_KEY` when ready to run Task 1 live spikes, or proceed directly with offline Tasks 3–5 & 7.

## Next steps (exact commands, in order)
1. `./scripts/verify.sh` → expect 26 passed (baseline)
2. Start Task 3 (`src/audio_build/core/paths.py`, `src/audio_build/core/audio.py`, tests `P1–P7`, `L4`, `L11`, `G4`) or run Task 1 live spikes once `GEMINI_API_KEY` is configured.
