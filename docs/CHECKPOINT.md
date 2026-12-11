---
status: IN PROGRESS — needs resume
next: `./scripts/verify.sh`
---

# Checkpoint — audio-build — 2026-12-11

**Status:** IN PROGRESS — needs resume (Tasks 1–7, 9–11, 13 complete; Task 1 spikes done except Vertex; next is Task 14 or 15)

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

- **Task 6 (lyria):** `providers/lyria.py`, `post.tail` (stinger), registered; `./scripts/verify.sh` → **264 passed, 7 skipped, 4 deselected**. `tests/conftest.py` hides the real key and HOME from all non-live tests. One real stinger made through the CLI ($0.04). `tests/live/test_lyria_live.py` (LV1–LV3, ~$0.16) not yet run.

- **Task 10 (assist + gemini-tts):** `assist/{draft,review}.py`, `providers/{_gemini,gemini_tts}.py`, `schemas/{draft,review}.v1.json`; CLI `draft`/`review`, MCP `draft_music_prompt`/`review_audio`. `./scripts/verify.sh` → **318 passed, 7 skipped, 6 deselected**. Not run live: `tests/live/test_speech_assist_live.py` (LV6, LV8, a few cents; needs a go-ahead). `generate(draft=True/review=True)` still refused until Task 11. Assist cost is recorded as unknown.

- **Task 11 (build/plan):** `core/build.py`, `examples/{audio,game-sfx}.toml`, CLI `plan`/`build`, MCP `plan_audio_build`/`run_audio_build` (`confirm`). B1–B12, X5, S5. `./scripts/verify.sh` → **358 passed, 7 skipped, 6 deselected**. The offline example was built by hand twice (second run all skipped); `plan examples/audio.toml` estimates about $0.12 and was not built.

## Open
- **Task 1:** Gemini spikes done 2026-12-10 (`research.md` "Live spike results"). Left: Vertex (needs ADC and a project) and the owner's real credit amount/expiry from AI Studio.
- **Owner to decide:** whether to add an Omni `sfx` provider, after listening to the five effects (copies are in the session scratchpad, which a cleanup can remove).

## Owner decisions and authorizations
- "yes, drop both and start Task 4" (2026-12-10).
- "yes, add the Omni test and start Task 5" (2026-12-10).
- Standing: commit and push straight to `main`, no PRs.

## State
- Key is in `~/.config/audio-build/credentials.toml`; never print it. `.venv` synced with `--group dev --extra lyria`.
- Paid calls so far: about $1.30 (estimate from list prices). No background jobs.

## Dead ends and gotchas (learned 2026-12-10/11)
- Gemini audio models exist only on API `v1beta`; the SDK default `v1` returns 404.
- SDK default retries (5 attempts, incl. timeouts) can double-bill: the provider sets `attempts: 1`.
- The `recitation` filter blocks some ordinary prompts; both filter codes map to `ContentFiltered`.
- `google-genai` 3.9 needs Python 3.11+: the extra and dev group carry a marker; the package stays 3.10+.
- Full verify also passed on a second Linux machine (264 passed).

## Authorizations
- Standing: commit and push straight to `main`, no PRs.
- Live spending was approved step by step by the owner. The live tests LV1–LV3 (~$0.16) and any new paid calls need a fresh go-ahead.

## Next steps (exact commands, in order)
1. `./scripts/verify.sh` → expect 264 passed, 7 skipped, 4 deselected (baseline)
2. Task 11 (build/manifest + lock, S5, plan/build surfaces), or Task 10 (assist + gemini-tts) if speech matters more to the owner.
