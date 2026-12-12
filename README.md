# audio-build

Multi-provider AI audio toolkit. AI coding agents and humans use the same three surfaces:

- **CLI** `audio-build` — one-shot generation and manifest-driven batch builds
- **MCP server** `audio-build-mcp` — stdio server for Claude Code, Cursor, and other MCP hosts
- **Python library** `audio_build` — the same core in your own scripts

## Providers (v1)

| ID | Kinds | Auth | Offline |
|---|---|---|---|
| `lyria` | song, music, stinger, ambience | `GEMINI_API_KEY` | no |
| `gemini-tts` | speech | `GEMINI_API_KEY` | no |
| `procedural` | sfx | none | yes |
| `fake` | all | none | yes (tests / dry-runs) |
| `lyria-vertex` | song, music | ADC | no (planned; not in v1) |

Default routes: `song/music/stinger/ambience → lyria`, `speech → gemini-tts`,
`sfx → procedural`. Override per request with `--provider` or in
`~/.config/audio-build/config.toml`.

## Install

```bash
# Lyria + Gemini TTS (needs Python 3.11+)
uv sync --extra lyria

# CLI and MCP server only (no paid providers; works on Python 3.10+)
uv sync
```

## Key setup

Lyria and Gemini TTS require a Google AI Studio key. Set `GEMINI_API_KEY` in the
environment **or** add it to `~/.config/audio-build/credentials.toml`:

```toml
# chmod 600 ~/.config/audio-build/credentials.toml
GEMINI_API_KEY = "your-key-here"
```

The file must be mode `0600`; audio-build refuses to read a world-readable credentials
file. Never put the key in an IDE JSON config. See [docs/quickstart.md](docs/quickstart.md).

## CLI quick-start

```bash
# Generate
audio-build song "Calm forest morning ambience, gentle strings" --out forest.wav
audio-build speech "Hello, world" --out hello.wav
audio-build sfx blip --out ui_click.wav

# Post-process an existing file
audio-build process forest.wav --lufs -16 --trim

# Inspect any audio file
audio-build probe forest.wav

# Batch build from a manifest
audio-build plan examples/audio.toml    # preview (free)
audio-build build examples/audio.toml  # generate what is out of date

# Prompt drafting and review (small paid Gemini calls)
audio-build draft "boss fight music"
audio-build review forest.wav "calm forest morning ambience"

# Account
audio-build providers    # which providers are ready
audio-build usage        # this month's spend vs. allowance
audio-build doctor       # check the local setup
```

Shortcut subcommands (`song`, `music`, `stinger`, `sfx`, `ambience`, `speech`) accept
the same flags as `gen --kind <kind>`. Run `audio-build --help` or
`audio-build <command> --help` for all options.

## MCP setup

### Claude Code

```bash
claude mcp add audio-build -s user -- \
  uv run --directory /path/to/audio-build audio-build-mcp
```

### Other hosts

See [examples/mcp/](examples/mcp/) for ready-to-paste configs for Cursor and others.

## MCP tools

| Tool | Description |
|---|---|
| `generate_audio` | Generate song, music, stinger, sfx, ambience, or speech |
| `process_audio` | Normalize, trim, loop, or convert an existing file |
| `plan_audio_build` | Preview a manifest build (free) |
| `run_audio_build` | Build a manifest (needs `confirm=true` to spend money) |
| `draft_music_prompt` | Expand a short idea into a full prompt (small paid call) |
| `review_audio` | Have Gemini judge a file against its brief (small paid call) |
| `probe_audio` | Measure a file: duration, rate, peak, clipping, origin |
| `list_audio_providers` | List providers and their readiness (free; call this first) |
| `audio_usage` | Recorded spend for a month vs. the allowance |

Call `list_audio_providers` first — it is free and shows which kinds can be generated.

## Provenance and licensing

Every generated file gets a `.audio.json` sidecar with provider, model, prompt hash,
cost estimate, watermark flag, and `license_ref`. Google output carries a
[SynthID](https://deepmind.google/technologies/synthid/) watermark.

See [docs/licensing.md](docs/licensing.md) for per-provider commercial-use terms and
content-filter rules.

## Docs

- [docs/quickstart.md](docs/quickstart.md) — full setup and first generation
- [docs/providers.md](docs/providers.md) — provider reference
- [docs/licensing.md](docs/licensing.md) — commercial use, SynthID, content filters
- [docs/ultra-plan.md](docs/ultra-plan.md) — Google AI Ultra credits setup
