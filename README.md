![audio-build](docs/assets/logo.svg)

# audio-build

> **Bootstrap first.** Before using Game Factory tools in any game, read the [Game Factory Handbook](https://github.com/bilGameForge/game-factory-handbook#readme) and its [agent instructions](https://github.com/bilGameForge/game-factory-handbook/blob/main/AGENTS.md). Use its catalog to select tools, then follow the local setup instructions.

<!-- game-skills:start -->
## Game skills: everything stays coordinated

This applies to people and AI agents alike. Skills for this game factory live in [game-skills](https://github.com/bilGameForge/game-skills). Planned skills: `generate-game-audio` and `paid-generation-safety`.

When you change a command, flag, format, paid behaviour or workflow here, update the skills that describe it in [game-skills](https://github.com/bilGameForge/game-skills) and this repo's [handbook](https://github.com/bilGameForge/game-factory-handbook) page in the same working session. If you cannot, write "game-skills update needed" or "Handbook update needed" in your pull request or checkpoint.

Check the [skill catalog](https://github.com/bilGameForge/game-skills/blob/HEAD/docs/CATALOG.md) before writing a new skill. New game skills go in game-skills, not here.
<!-- game-skills:end -->

> **Part of the Game Factory ecosystem** — see the [Game Factory Handbook](https://github.com/bilGameForge/game-factory-handbook) ([this repo's page](https://github.com/bilGameForge/game-factory-handbook/blob/HEAD/handbook/02-repos/audio-build-subsys.md)) for how this repo fits with the others.

Music, sound effects and speech for your project. AI coding agents and people use the same core
three ways: the `audio-build` CLI, the `audio-build-mcp` server and the `audio_build` Python
library.

Project site: <https://bilgameforge.github.io/audio-build-subsys/>

## Quick start

```bash
git clone https://github.com/bilGameForge/audio-build-subsys
cd audio-build-subsys
uv sync                                               # offline features; no key needed
uv run audio-build sfx blip --out click.wav           # free
uv run audio-build plan examples/audio.toml           # free preview of a paid build
```

For Google's models, install the extra and set a key (see the
[quickstart](docs/quickstart.md)):

```bash
uv sync --python 3.13 --extra lyria
uv run audio-build music "Calm forest morning, gentle strings" --max-cost 0.25 --out forest.wav
```

## Providers

| ID | Kinds | Needs |
|---|---|---|
| `lyria` | song, music, stinger, ambience | `GEMINI_API_KEY` |
| `gemini-tts` | speech | `GEMINI_API_KEY` |
| `procedural` | retro sfx | nothing |
| `omni-sfx` | realistic sfx, only when asked | `GEMINI_API_KEY`, `ffmpeg` |
| `lyria-vertex` | song, music, ambience, only when asked (unverified live) | Google Cloud project and ADC |
| `fake` | all, for tests; off by default | nothing |

## Money and records

Builds can be previewed free, requests can be capped with `--max-cost`, and each process has a call
limit. The monthly allowance only warns. Every file gets a `.audio.json` sidecar, and every paid
call is recorded in `~/.local/share/audio-build/`; back that folder up.
[Details](docs/subsystems/records-and-costs.md).

Google output carries a SynthID watermark. Check [licensing](docs/licensing.md) before shipping.

## Documentation

| For | Start here |
|---|---|
| Users | [Quickstart](docs/quickstart.md), [How-to](docs/how-to.md), [Providers](docs/providers.md) |
| System and operations | [Running](docs/running.md), [Architecture](docs/architecture.md), [MCP server](docs/subsystems/mcp-server.md) |
| Developers | [Developer guide](docs/developer.md), [Python API](docs/subsystems/python-api.md), [Testing](docs/TESTING.md) |

The [documentation index](docs/README.md) lists everything.
