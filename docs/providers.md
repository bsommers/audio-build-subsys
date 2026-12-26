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
- Stinger mode: clip output is trimmed and fade-tailed by post-processing; the whole clip
  is kept beside the ledger in `audio/`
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

For two speakers, pass `--provider-opt 'speakers={"A":"Kore","B":"Puck"}'` and start every
`--script` line with `A:` or `B:` ([example](how-to.md)).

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

## `omni-sfx` — Realistic sound effects via Gemini Omni

**Status: three real 3 s effects built on 2026-12-19; other lengths untried.**

**Kinds:** sfx
**Auth:** `GEMINI_API_KEY`; needs `ffmpeg`
**Watermark:** SynthID
**License:** [Gemini API terms](https://ai.google.dev/gemini-api/terms)

`gemini-omni-1.2-flash` makes a 720p video and its audio track is kept as 48 kHz WAV. About
$0.07 per second of video, so $0.21 for the default 3 s; `--duration` takes 3 to 15 (only 3
was tried live). One request took over 4 minutes in the spike. Never a default route: ask with
`--provider omni-sfx`. The video is kept beside the ledger in `audio/`. In the spike the
results varied (rain was good, others sounded like something else), so listen before using.

```bash
audio-build sfx "a heavy iron door slams" --provider omni-sfx --out door.wav
```

---

## `fake` — Test double

**Kinds:** all (except `live`)  
**Auth:** none  
**Offline:** yes  
**Watermark:** none  
**License:** N/A (test use only)

Generates a deterministic square-wave WAV. Used in tests and dry-runs. It is off and
not listed by default; to use it, add this to `~/.config/audio-build/config.toml`:

```toml
[providers.fake]
enabled = true
```

---

## `lyria-vertex` — Google Lyria 3 via Vertex AI

**Status: available, needs ADC; unverified live.** Built and tested against a mocked network
only; no real Vertex call has been made. Google lists both models as preview.

**Kinds:** song, music, ambience  
**Auth:** Application Default Credentials (ADC) — `gcloud auth application-default login`  
**Offline:** no  
**Watermark:** SynthID  
**License:** [Google Cloud Terms of Service](https://cloud.google.com/terms)

| Model ID | Output | List price (unverified) |
|---|---|---|
| `lyria-3-clip-preview` (default for music, ambience) | clip of 30 s, MP3 | $0.04 / clip |
| `lyria-3-pro-preview` (default for song) | up to 184 s, MP3 | $0.08 / track |

The pipeline converts the MP3 to the format you ask for, so WAV output needs `ffmpeg`.

Install with `uv sync --extra vertex` (Python 3.11+). It needs a GCP project with the
Vertex AI API enabled, and bills to that project. It is never a default route.

The project comes from the config file first, then `GOOGLE_CLOUD_PROJECT`. The location is
always `global`, the only one that serves Lyria 3; a configured location is ignored.

```toml
# ~/.config/audio-build/config.toml
[providers.lyria-vertex]
project = "my-project"
```

```bash
audio-build music "calm theme" --provider lyria-vertex --out theme.wav
```

- A `song` is sung unless `instrumental` is true; `music` and `ambience` are instrumental unless
  it is false. `lyrics` (songs only) go into the prompt, as do the vocal style and language you
  describe. The lyrics the model reports are saved with the result.
- Up to 10 reference images. Google's guide shows inline data for PNG only, so JPEG and WebP
  are untested.
- No `seed`.
- The clip model has a fixed length. The pro model takes the duration as a hint in the
  prompt, as do `bpm` and `key`.
- `providers`/`doctor` only check for a project and an ADC file. On a machine that gets
  credentials from a metadata server it reports "not configured", and
  `--provider lyria-vertex` still works.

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
