# Changelog

All notable changes to audio-build are recorded here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `lyria-vertex` makes songs, sings given lyrics and takes reference images. Not verified against
  the live service.

## [0.1.0] - 2026-12-25

First release.

### Added

- One core used three ways: the `audio-build` CLI, the `audio-build-mcp` server (9 tools) and
  the `audio_build` Python library.
- Six kinds of audio: song, music, stinger, sound effect, ambience and speech.
- Providers:
  - `lyria`: songs, music, stingers and ambience from Google Lyria through the Gemini API.
  - `gemini-tts`: speech, with one or several voices.
  - `procedural`: free retro sound effects, made offline.
  - `omni-sfx`: realistic sound effects, taken from a short generated video. Only when asked.
  - `lyria-vertex`: instrumental music and ambience from Lyria 3 on Vertex AI. Only when asked.
  - `fake`: a stand-in for tests, off by default.
- Manifest builds: `audio.toml` lists the assets, `plan` previews a build and its cost without
  spending, `build` makes what changed, and `audio.lock.json` pins the results.
- Post-processing with `process`: trim, loudness and peak targets, loops, sample rate, channels
  and conversion between WAV, MP3, OGG and FLAC. `probe` reports what a file contains.
- `draft` writes a prompt and `review` checks a result against one (both paid, small).
- Spending limits: `--max-cost` per request or build, a call limit per process and a monthly
  allowance that warns.
- Records: a `.audio.json` sidecar beside every file, and a ledger of every paid call, failed
  ones included, with the audio each call returned kept beside it.
- `providers`, `doctor`, `usage` and `init` for setup and checks.
- User, system and developer documentation, and a project site.

### Known limits

- `lyria-vertex` has only been tested against recorded replies. No real Vertex call has been
  made, and its prices are unverified.
- `omni-sfx` has only been tried live at 3 seconds.
- Costs are estimates from list prices, not a bill.
- Google output carries a SynthID watermark. See [licensing](docs/licensing.md) before shipping.
- Google providers need Python 3.11 or later. The rest runs on Python 3.10.

[0.1.0]: https://github.com/bilGameForge/audio-build-subsys/releases/tag/v0.1.0
