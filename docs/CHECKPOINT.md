---
status: IN PROGRESS — needs resume
next: `./scripts/verify.sh`
---

# Checkpoint — audio-build — 2026-12-10

**Status:** IN PROGRESS — needs resume (Tasks 2–4 complete; Lyria RealTime and Flow Music dropped; API key still needed for live spikes; offline Task 5 is next)

- **Repo / Branch:** `origin` → https://github.com/bsommers/audio-build-subsys (public), branch `main`
- **Python / Toolchain:** Python `3.13.7` via `uv` (`.python-version = 3.13`, `.venv/` synced with `uv sync --python 3.13 --group dev`), `ffmpeg` and `gcloud` available on PATH.

## Done (with evidence)
- **Task 1 (web research):** `specs/001-audio-build/research.md` created (`c070b07`). Documented Lyria pricing/API (`lyria-3.5` $0.08, `lyria-3-clip-preview` $0.04, `client.interactions.create`), Gemini TTS model IDs (`gemini-3.8-flash-tts`, etc.), Vertex AI Lyria (`lyria-002`, `lyria-3-clip-preview`, `lyria-3-pro-preview`), and two critical owner gates.
- **Task 2 (scaffold + contracts):** `pyproject.toml`, `uv.lock`, `schemas/{audio-result,error}.v1.json`, `scripts/verify.sh`, `src/audio_build/{__init__,errors,models,config,secrets}.py`, `src/audio_build/providers/base.py`, `src/audio_build/sinks/base.py`, and tests `M1–M4`, `X2`, `X3`.
- **Verification baseline:** `./scripts/verify.sh` → `ruff check src tests` clean, `mypy src` clean (9 source files), `pytest` → **26 passed in 0.97s** (21 unit, 5 security).
- **Task 3 (paths + audio I/O):** `core/paths.py` (`OutputRoot`, `sidecar_path`, `atomic_write`), `core/audio.py` (`probe_audio`, `WavWriter`); P1–P7, L4, G4, L11. `./scripts/verify.sh` → ruff and mypy clean, **77 passed, 1 deselected**; `./scripts/verify.sh --tier stress` → 1 passed.
- **Note for Task 6:** `probe_audio` reads WAV in pure Python but needs ffmpeg for mp3/ogg/flac. Lyria clips are mp3, so either require ffmpeg for them or add an mp3 header parser (D5 vs G10).

- **Owner decision (2026-12-10):** Lyria RealTime (`lyria-live`, live engine and console; plan Task 8) and Flow Music (Task 12) are dropped from v1. Plan, config, extras and tests updated.
- **Task 4 (registry, router, budget, usage, fake):** `providers/{registry,fake}.py`, `core/{router,budget,usage}.py`; RT1–RT7, C1–C7 (on fake), G6–G7. `./scripts/verify.sh` → **119 passed, 1 deselected**.

## Open
- **Awaiting owner:** after asking "what are our options inside Google?" and "do some research.", the owner has the findings (`research.md`, last section). Undecided: whether to add an Omni-based `sfx` spike to the plan. Not added.
- **Live API spikes (Task 1 remaining):** no `GEMINI_API_KEY` or `~/.config/audio-build/credentials.toml` yet.

## Owner decisions and authorizations
- "yes, drop both and start Task 4" (2026-12-10).
- Standing: commit and push straight to `main`, no PRs.

## State
- Working tree clean after this commit; no background jobs. Cost note: no paid API calls have been made.

## Next steps (exact commands, in order)
1. `./scripts/verify.sh` → expect 119 passed, 1 deselected (baseline)
2. Start Task 5 (`core/{generate,provenance}.py`; tests G1–G10 against `fake`; `Budget.check_and_reserve(..., calls=)`, `route()` returns `Route(provider, reason)`), or run Task 1 live spikes once `GEMINI_API_KEY` is configured.
