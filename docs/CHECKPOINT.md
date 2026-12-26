---
status: v0.1.0 released 2026-12-25; lyria-vertex on Lyria 3 is unverified live
next: nothing queued; the owner picks
---

# Checkpoint — audio-build — 2026-12-25

- **Repo:** https://github.com/bilGameForge/audio-build-subsys (public), branch `main`.
- **Baseline:** `./scripts/verify.sh` → ruff and mypy clean, **475 passed, 7 skipped, 8 deselected**.
- **Toolchain:** Python 3.13 via `uv`; `uv sync --python 3.13 --group dev --extra lyria --extra vertex`.

## Next
1. Nothing is queued. Offered on 2026-12-25 and not yet chosen by the owner: run it end to end from
   game-pipeline's `audio_bank` and `tts_speech` stages (not checked from this repo).
2. `lyria-vertex` on Lyria 3: to try it, `docs/setup-checklist.md`, then LV5 (about $0.04, needs a go-ahead).
3. "Imperial thought agents": set aside by the owner on 2026-12-20. The description is not in any transcript, memory or repo file; ask for it again if they raise it.

## Handbook and game-skills
- Handbook: the release change is pull request #10 in game-factory-handbook
  (https://github.com/bilGameForge/game-factory-handbook/pull/10), pushed on 2026-12-26 at the owner's
  request and merged as 3c2d89b6. It sets the catalog status to `released`, updates the page and index row,
  and re-renders the ecosystem map. `npm run verify` and `npm test` were green on it after a rebase onto
  the handbook's `main`. Nothing else is owed for the release.
- game-skills: nothing to update. The two audio skills are still planned, and the release changed no
  command, flag, format or paid behaviour.

## Open
- **v0.1.0 released (2026-12-25, owner's request):** annotated tag `v0.1.0` at `3ad1688`, published at
  https://github.com/bilGameForge/audio-build-subsys/releases/tag/v0.1.0, with `CHANGELOG.md` (PR #5).
  Checked first: the full verify, `uv build`, and the wheel in a clean environment (`--help`, `sfx blip`).
  No wheel or sdist is attached, nothing is on PyPI, and the live tier was not run.
  The repo has **no LICENSE file** and no `license` field in `pyproject.toml`; that is the owner's call.
- **`main` is protected (found 2026-12-25):** a direct push is refused, admins included. Changes go through
  a pull request; no approval is required, so the author can merge once conversations are resolved. This
  overrides the older standing decision below. Tags are not protected.
- **Leftover remote branches (2026-12-25):** `docs/game-bootstrap` has 3 commits that are not in `main`
  (older handbook-bootstrap wording with the old repository links; `main` has a newer block). Not merged
  and not deleted here. The other four remote branches hold nothing `main` lacks.
- **Live tests pass (2026-12-14, after the owner fixed billing):** `AUDIO_BUILD_LIVE=1 ./scripts/verify.sh --tier live` → 5 passed, 1 skipped (LV1–LV3, LV6, LV8 passed).
- **LV5 (`lyria-vertex`) skipped:** no ADC or project. Unverified: that the service accepts the SDK's request,
  the reply format (MP3 documented, one note says WAV), the filtered-reply shape, the $0.04/$0.08 prices.
  Vocals, lyrics and images added 2026-12-25 (mocked only). Also unverified: the `user_input` request shape
  with an image, inline JPEG/WebP (the guide shows PNG), and that the first reply text block is the lyrics.
- **MCP config paths (checked 2026-12-14, docs):** all three now sourced. Grok global config: 9 tools listed by `grok mcp doctor`. Antigravity global: listed by `agy mcp list`, server not started. Not run in Cursor (`cursor-agent` here is a link to Grok's binary) or with a project config in any host.
- **MCP host test passed (2026-12-14):** headless Claude Code 2.1.347, stdio, no credentials; all 9 tools listed and called. Online providers and the `claude mcp add` install command not exercised.
- **Listening (2026-12-14):** owner says "they all sound good so far". All 8 presets were played (`~/audio-build-samples/2026-12-14-presets/`); how many of the live samples were heard is not confirmed (`~/audio-build-samples/2026-12-14-live/`; its records were lost, `RECONSTRUCTED.md` there).
- **Record gaps closed (2026-12-14):** failed, empty and assist calls are recorded; paid audio is kept in `audio/` beside the ledger; assist cost comes from token counts (doubled 2027 price). Not exercised with a real call. The data folder is backed up daily (below); `audio/` is never pruned.
- **Last two record gaps closed (2026-12-25, owner's request):** a stinger's whole clip is kept as its `source`
  (in `audio/`, named in the call's usage line and the file's history line, as the `omni-sfx` video already was).
  A reply in an unexpected format, or a clip that cannot be cut, is kept the same way instead of raising:
  `unusable()` in `providers/base.py`; the call is recorded `no_audio` at its estimated cost, the error says
  where the file is, and no further variation is requested. This changes that error from `provider_error` to
  `no_audio_returned` (exit code 5 either way). Tested with recorded replies only; no real call returned an
  odd format. Not covered: a reply whose base64 cannot be decoded.
- **`omni-sfx` added (2026-12-19, owner's request):** three real 3 s calls in the trial build, judged good by ear; LV9 live test is `tests/live/test_omni_sfx_live.py`.
- **Vertex spike and real credit amount/expiry** (Task 1 leftovers).

- **Trial build accepted (2026-12-19):** after playing `projects/last-light/assets/` (11 sounds, 8 paid, about $0.84) the
  owner said "they all sound good". Nothing to redo, including those flagged clipped at source (`theme`, `storm_bed`,
  `lamp_lit`) or below -16 LUFS (`iron_door`, `rain_window`, `keeper_intro`). Usage for 2026-12: $0.88, 9 paid calls
  (list-price estimate). No further paid call is approved.

- **Pages site (2026-12-19, owner's request):** `docs/index.html`, built by `site-src/` (`npm ci && npm run build`,
  `gen_index.py`, `gen_art.py`); `tests/unit/test_pages_site.py` keeps counts in step. GitHub Pages **enabled** 2026-12-19
  (owner: "yes, enable GitHub Pages"), from `main` `/docs`: https://bilgameforge.github.io/audio-build-subsys/ (the address changed when the repo moved; checked 2026-12-25) `npm audit`: 2 low (KaTeX).

- **Docs suite (2026-12-19):** user, system and developer docs under `docs/` (index `docs/README.md`), diagrams in
  `docs/diagrams/`. A new doc must be listed in `DOCS` in `site-src/gen_index.py` (a test checks).

- **Daily backup (2026-12-19, owner's request):** a systemd user timer on the owner's machine (`audio-build-backup.timer`,
  outside this repo) copies the data folder, `~/audio-build-samples/` and `projects/` to a second machine, deleting nothing.
  Verified by checksum (13, 22 and 27 files). A project outside this repo is not covered.
- **Vertex walkthrough given (2026-12-19):** owner has not run it. A third-party listing says `lyria-002` shuts down
  2027-01-28; no Google notice found. Check before spending time on Vertex.
  Rechecked 2026-12-24: two third-party listings give that date (announced 2026-12-14, replacement Lyria 3);
  Google's model, deprecation and release-note pages read show no notice.

## Owner decisions
- 2026-12-25: "add vocals and image input to lyria-vertex". Done on branch `feat/lyria-vertex-vocals-images`.
- 2026-12-25 (later): "move the lyria-vertex provider to Lyria 3". Replaces the parking below.
- 2026-12-25: Vertex parked ("fix the record-keeping gaps and park Vertex"). Reason given to the owner:
  `lyria-vertex` only offers `lyria-002`, reported to shut down 2027-01-28, and `lyria` already covers music.
- 2026-12-14: keep a full record of everything built (sidecars, prompts, model, cost). Rule in `AGENTS.md`. Verbatim: "make sure we save the .audio.json files, the prompts, model, cost data going forward. record this into the process in a durable way so that we have a full record of what is built going forward".
- Standing (until 2026-12-25): commit and push straight to `main`, no PRs. No longer possible: see the
  protection note under Open.
- 2026-12-10: Lyria RealTime (`lyria-live`, Task 8) and Flow Music (Task 12) dropped from v1.
- Paid calls need a go-ahead each session. About $1.50 spent up to 2026-12-14 (list-price estimate).

## State
- API key is in `~/.config/audio-build/credentials.toml`; never print it.
- No background jobs from this project apart from the daily backup timer.

## Gotchas and dead ends
- Gemini audio models exist only on API `v1beta`; the SDK default `v1` returns 404.
- SDK default retries can double-bill: providers set `attempts: 1`.
- The `recitation` filter blocks some ordinary prompts; both filter codes map to `ContentFiltered`.
- `google-genai` 3.9 needs Python 3.11+ (marker on the extra); the package stays 3.10+.
- `cvm` (Docker backend) exited 0 with no output or changes on 2026-12-13, even for a trivial task; it had worked for Task 15. Suspected expired agent login, unconfirmed.

## History
Per-task detail is in `git log` and earlier versions of this file.
