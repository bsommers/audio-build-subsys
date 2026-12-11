---
status: IN PROGRESS — needs resume
next: `./scripts/verify.sh`
---

# Checkpoint — audio-build — 2026-12-10

**Status:** IN PROGRESS — needs resume (Tasks 2–5, 7, 9 and 13 complete; API key needed for live spikes and Task 6; offline work next is Task 11)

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

- **Task 5 (generate + provenance):** `core/{generate,provenance,images}.py`; G1–G10 on `fake`. `./scripts/verify.sh` → **156 passed, 1 deselected**. `generate()` refuses (`Unsupported`) draft, review, loopable and all post options until Tasks 7/10; compressed output requires ffmpeg (settles the Task 3 note).

- **Task 7 (post-processing):** `core/post.py` wired into `generate()`; PP1–PP7, X6. `./scripts/verify.sh` → **182 passed, 1 deselected**. Loudness matches ffmpeg `ebur128` within 0.2 LU. A 3-min 48 kHz stereo clip with trim+loop+loudness took 7.4 s, 252 MB peak. Only `draft`/`review` are still refused. Processed WAV is 16-bit; clips over 60 M samples (~10 min stereo) are refused.
- **Left for later:** stinger fade → Task 6.
- **Task 9 (surfaces):** `api.py`, `cli.py`, `mcp_server.py` (tools: `generate_audio`, `process_audio`, `probe_audio`, `list_audio_providers`, `audio_usage`); S1–S4, S6–S8. `./scripts/verify.sh` → **206 passed, 1 deselected**; installed `audio-build` run by hand. `mcp` pinned `>=2,<3`. `plan`/`build` (S5) → Task 11, `draft`/`review` → Task 10. Not yet tried from a real MCP host.
- **Task 13 (procedural sfx):** `providers/procedural.py`, 8 presets, default route for `sfx`; golden hashes in `tests/fixtures/procedural/`. `./scripts/verify.sh` → **236 passed, 7 skipped, 1 deselected**. Nobody has listened to the presets yet.

## Open
- **Omni SFX spike:** added to plan Task 1 (LV9); needs the API key. The owner listens and decides on a provider.
- **Live API spikes (Task 1 remaining):** no `GEMINI_API_KEY` or `~/.config/audio-build/credentials.toml` yet.

## Owner decisions and authorizations
- "yes, drop both and start Task 4" (2026-12-10).
- "yes, add the Omni test and start Task 5" (2026-12-10).
- Standing: commit and push straight to `main`, no PRs.

## State
- Working tree clean after this commit; no background jobs. Cost note: no paid API calls have been made.

- 2026-12-10: owner asked for the credentials file; `~/.config/audio-build/credentials.toml` (0600) created with an empty `GEMINI_API_KEY` for the owner to fill in. Check presence without printing it: `uv run python -c "from audio_build.secrets import SecretSource as S; print(S().has('GEMINI_API_KEY'))"`. The env var alone does not show it.

## Next steps (exact commands, in order)
1. `./scripts/verify.sh` → expect 236 passed, 7 skipped, 1 deselected (baseline)
2. With `GEMINI_API_KEY`: Task 1 live spikes (incl. omni-sfx), then Task 6 (`providers/lyria.py`). Without it: Task 11 (build/manifest + lock, S5).
