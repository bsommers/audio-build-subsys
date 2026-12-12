# Quickstart

## 1. Prerequisites

- Python 3.11+ (for Lyria and Gemini TTS; core works on 3.10+)
- [uv](https://docs.astral.sh/uv/) for dependency management
- A Google AI Studio key — free tier works; Ultra plan gives $100/month in credits
  (see [docs/ultra-plan.md](ultra-plan.md))

## 2. Install

```bash
# Clone and install with Lyria + Gemini TTS extras
git clone https://github.com/bsommers/audio-build-subsys
cd audio-build-subsys
uv sync --python 3.13 --extra lyria
```

Verify the install:

```bash
uv run audio-build --version
uv run audio-build providers
```

## 3. Set up the API key

Lyria (`lyria`) and speech (`gemini-tts`) require `GEMINI_API_KEY`. Two options:

### Option A: environment variable

```bash
export GEMINI_API_KEY="your-key-here"
```

Add it to your shell profile to persist across sessions.

### Option B: credentials file (recommended)

```bash
mkdir -p ~/.config/audio-build
cat > ~/.config/audio-build/credentials.toml <<'EOF'
GEMINI_API_KEY = "your-key-here"
EOF
chmod 600 ~/.config/audio-build/credentials.toml
```

The file **must** be mode `0600`. audio-build refuses to read a world-readable file and
prints a `chmod 600` hint. Never put the key in an IDE JSON config (see §5 below).

Confirm the key is found:

```bash
uv run audio-build doctor
```

## 4. Generate your first file

```bash
# 30-second ambient track (uses lyria; costs ~$0.08)
uv run audio-build music "Calm forest morning, gentle strings, no percussion" \
    --duration 30 --out forest.wav

# A short speech line (uses gemini-tts; tiny cost)
uv run audio-build speech "Welcome to the game" --out welcome.wav

# Offline SFX — always free
uv run audio-build sfx blip --out click.wav
```

Each output file gets a `.audio.json` sidecar with provenance (provider, model, cost,
watermark, license terms).

## 5. MCP setup (for AI coding agents)

### Claude Code

```bash
claude mcp add audio-build -s user -- \
  uv run --directory /path/to/audio-build-subsys audio-build-mcp
```

The server starts on demand; it lists tools even without a key. Use
`list_audio_providers` as the first tool call — it shows which providers are ready.

For other MCP hosts, see [examples/mcp/](../examples/mcp/):

| File | Host |
|---|---|
| `claude-code.json` | Claude Code (manual config equivalent) |
| `cursor.json` | Cursor |
| `antigravity.json` | Antigravity |
| `grok-build.json` | Grok Build |

**Key rule:** never paste the API key into an IDE JSON file. The key goes in the
environment or in `~/.config/audio-build/credentials.toml`. IDE JSON files are often
stored in version control or synced to cloud settings; a key there becomes public.

## 6. Config file

Optional: `~/.config/audio-build/config.toml` customises routing and allowances.

```toml
# Override the default provider for a kind
[routing]
sfx = ["procedural"]          # already the default; shown for reference
music = ["lyria"]             # already the default

# Monthly allowance for usage warnings
[allowances]
api_credits_usd = 100.0       # warns at 80 %; builds refuse past 100 %

# Per-provider options
[providers.lyria]
enabled = true

[providers.gemini-tts]
enabled = true
```

## 7. Batch builds with audio.toml

```bash
# Preview what would be built and what it would cost (free)
uv run audio-build plan examples/audio.toml

# Build only what is out of date
uv run audio-build build examples/audio.toml

# Rebuild specific assets
uv run audio-build build examples/audio.toml --only menu_theme --only ui_click
```

A lock file (`assets/audio/audio.lock.json`) tracks each built asset. Re-running a
build skips assets whose inputs have not changed.

## 8. Track spend

```bash
uv run audio-build usage          # current month
uv run audio-build usage --month 2026-12
```

See [docs/ultra-plan.md](ultra-plan.md) for how to track Ultra credits.
