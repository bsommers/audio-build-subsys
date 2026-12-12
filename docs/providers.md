# Provider Reference

## `lyria` — Google Lyria via Gemini API

**Kinds:** song, music, stinger, ambience  
**Auth:** `GEMINI_API_KEY` (env or `~/.config/audio-build/credentials.toml`)  
**Offline:** no  
**Watermark:** SynthID (all output)  
**License:** [Gemini API Terms of Service](https://ai.google.dev/gemini-api/terms)

### Models

| Model ID | Use | List price |
|---|---|---|
| `lyria-3.5` | Full songs and long music | $0.08 / request |
| `lyria-3-clip-preview` | Short clips, stingers (1–15 s) | $0.04 / request |

Default model per kind: `lyria-3-clip-preview` for stingers; `lyria-3.5` for
song/music/ambience.

### Supported features

- Reference images (up to 10 per request, magic-byte MIME check, 7 MiB cap)
- Lyrics
- Stinger mode: clip output is trimmed and fade-tailed by post-processing
- `instrumental` flag
- `bpm`, `key` hints (passed in the prompt; Lyria does not expose numeric controls)

### Notes

- Output is 48 kHz PCM16 WAV or MP3; duration is steered by the prompt, not an exact
  parameter — actual length varies.
- A `recitation` or `prohibited_content` filter response raises `ContentFiltered`; try
  rewording the prompt.
- SynthID watermark is embedded in every output by Google; it cannot be disabled.

---

## `gemini-tts` — Gemini Text-to-Speech via Gemini API

**Kinds:** speech  
**Auth:** `GEMINI_API_KEY`  
**Offline:** no  
**Watermark:** SynthID  
**License:** [Gemini API Terms of Service](https://ai.google.dev/gemini-api/terms)

### Models

| Model ID | List price (audio out per 1M tokens) |
|---|---|
| `gemini-3.8-flash-tts` | $18.00 (doubles 2027-01-01) |
| `gemini-3.8-flash-lite-tts` | $12.00 (doubles 2027-01-01) |

Default model: `gemini-3.8-flash-tts`.

### Usage

Pass the spoken text in `--script` and delivery/style in the prompt:

```bash
audio-build speech "Warm and calm narrator" --script "Welcome to the game" --out welcome.wav
```

Multi-speaker synthesis (up to 2 speakers) is supported via
`Speaker: text` lines in `--script`.

### Voices

Default voice: `Kore`. Pass any Gemini TTS voice name via `--voice`.

---

## `procedural` — Offline sfxr-style SFX synth

**Kinds:** sfx  
**Auth:** none  
**Offline:** yes  
**Watermark:** none  
**License:** public domain (see [docs/licensing.md](licensing.md#procedural))

### Presets

| Preset | Description |
|---|---|
| `blip` | Short UI blip |
| `coin` | Coin pick-up |
| `jump` | Jump sound |
| `hit` | Impact / hit |
| `explosion` | Explosion |
| `laser` | Laser shot |
| `powerup` | Power-up |
| `click` | UI click |

The preset is chosen from `--provider-opt preset=<name>` or a matching whole word in
the prompt. If neither matches a preset, the request raises `Unsupported`.

Output is deterministic: the same prompt + seed always produces byte-identical WAV.

---

## `fake` — Test double

**Kinds:** all (except `live`)  
**Auth:** none  
**Offline:** yes  
**Watermark:** none  
**License:** N/A (test use only)

Generates a deterministic sine-tone WAV. Used in tests and dry-runs. Set
`AUDIO_BUILD_FAKE=1` or pass `--provider fake` to force it.

---

## `lyria-vertex` — Google Lyria via Vertex AI (planned)

**Status: not yet implemented (Task 14). Documentation placeholder.**

**Kinds:** song, music  
**Auth:** Application Default Credentials (ADC) — `gcloud auth application-default login`  
**Offline:** no  
**Watermark:** SynthID  
**License:** [Google Cloud Terms of Service](https://cloud.google.com/terms)

This provider will use the `lyria-3-pro-preview` model on Vertex AI. It is project-scoped
(requires a GCP project with the Vertex AI API enabled) and bills to GCP. Ultra credits
may apply if the billing account is linked to the same AI Studio subscription — verify
in the Google Cloud console.

To enable once implemented:

```toml
# ~/.config/audio-build/config.toml
[providers.lyria-vertex]
enabled = true
```

---

## Routing

The router picks the first enabled, healthy provider that can handle the request:

```
Default routes:
  song, music, stinger, ambience  →  lyria
  speech                          →  gemini-tts
  sfx                             →  procedural
```

Override per request:

```bash
audio-build music "..." --provider lyria
```

Override globally in `~/.config/audio-build/config.toml`:

```toml
[routing]
music = ["lyria-vertex", "lyria"]   # prefer Vertex, fall back to Gemini API
```

## Health check

```bash
audio-build doctor      # checks every configured provider
audio-build providers   # lists providers and their status
```
