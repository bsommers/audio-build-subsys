# 001 — audio-build: Task 1 Provider Research & Spikes

**Date:** 2026-12-09
**Status:** Web research complete; owner gates resolved; Gemini API spikes run 2026-12-10 (see "Live spike results"); Vertex still pending.

---

## Owner Gates (Resolved 2026-12-10)

**Decision:** both `lyria-live` (with the live engine and console) and `flow-music` are dropped from
v1. The findings below are kept as the record of why.

### Gate 1: `lyria-live` (`models/lyria-realtime-exp`) Shutdown — Dec 15, 2026
- **Finding (Web-verified 2026-12-09):** Official Google AI Studio / Gemini API release notes state that `lyria-realtime-exp`, the `BidiGenerateMusic` endpoint (Live Music API), and `live.music.connect` are **deprecated and shut down on December 15, 2026** — 6 days from today.
- **Post-shutdown behavior:** No automatic rerouting; live WebSocket sessions fail with close errors and REST requests return HTTP `4xx`. There is **no direct drop-in replacement** for bidirectional streaming music generation.
- **Plan impact:**
  - Task 8 (`providers/lyria_live.py`) and Task 9 (`live_console.py`) target an endpoint being permanently retired on 2026-12-15.
  - Default routing (`plan.md` §3.1) maps `ambience` -> `lyria-live` and `live` -> `lyria-live`.
- **Decision required before Task 8:**
  1. Drop `providers/lyria_live.py` and `live_console.py`, keep generic `LiveSession`/`AudioSink` contracts in `providers/base.py` & `sinks/base.py` for future providers, and route `ambience` -> `lyria`; OR
  2. Still implement `core/live.py` + `live_console.py` against `fake` only (and skip `lyria-live`).

### Gate 2: `flow-music` (`§7 R-FLOW`) — No Official API
- **Finding (Web-verified 2026-12-09):**
  - Google provides **no official Flow Music API** or programmatic export endpoint.
  - The third-party `useapi.net` bridge (`https://api.useapi.net/v1/google-flow`) requires:
    1. A Google Flow Music account (`flowmusic.app`).
    2. Extracting the account's **browser refresh token** and registering it via `POST /accounts` on `useapi.net`.
    3. A paid `useapi.net` subscription: Free, Starter ($8/mo), Plus ($24/mo), or Member ($64/mo; ~$0.011/track on Member).
    4. `Authorization: Bearer <USEAPI_TOKEN>`.
  - **ToS & Account Risk:** `useapi.net` is unaffiliated with Google and automates a consumer Google Labs session using user credentials. `useapi.net` itself warns users to use a **dedicated secondary Google account** rather than a primary account due to session invalidation and account-flag risk.
- **Decision required before Task 12:**
  - **BLOCKED:** Owner must decide whether to drop `flow-music` or explicitly accept the ToS/account risk (recommended: dedicated secondary Google account if enabled).

---

## Provider Findings

### 1. AI Studio / Google AI Ultra 20x
- **Web-verified (2026-12-09):**
  - Google AI Ultra subscribers can claim monthly promotional Google Cloud / Gemini API credits via the AI Studio billing flow.
  - Google AI Ultra bundles the Google Flow Music Member tier.
- **Pending live API spike (requires `GEMINI_API_KEY`):**
  - Confirm exact claimed monthly USD credit amount (transcript assumed `$100/mo`), expiry schedule, and AI Studio usage dashboard view.
  - Confirm real Flow credit allowance on Ultra 20x (transcript's `"30,000"` remains unverified).

### 2. `lyria` (Gemini API via `google-genai`)
- **Web-verified (2026-12-09):**
  - **Models:**
    - `lyria-3.5`: **$0.08** per full-length song generation (up to ~3 minutes), 44.1 kHz stereo audio + structured lyrics/notes in `interaction.output_text`.
    - `lyria-3-clip-preview`: **$0.04** per fixed 30-second clip, 44.1 kHz stereo audio.
  - **API surface:** `client.interactions.create(model=..., input=..., response_format=...)`.
  - **Payload:** `interaction.output_audio.data` is base64-encoded (`base64.b64decode(generated_audio.data)` in Python docs).
  - **Watermarking:** All outputs contain an imperceptible **SynthID** audio watermark.
- **Pending live API spike (~4 generations, requires `GEMINI_API_KEY`):**
  - Verify exact Python `response_format` parameter shape for `audio/wav` vs default MP3.
  - Confirm whether `interaction.output_audio.data` is `str` or `bytes` in installed `google-genai` SDK.
  - Capture exact exception/payload shapes for `ContentFiltered` (`filtered_prompt`) and HTTP `429`.
  - Measure real latency and `lyria-3.5` song duration distribution.
  - Verify whether a 30 s `lyria-3-clip-preview` output trims cleanly into a 1–10 s stinger.
  - Save trimmed fixtures under `tests/fixtures/lyria/`.

### 3. `lyria-live` (`models/lyria-realtime-exp`)
- **Web-verified (2026-12-09):**
  - **Deprecated & shutting down 2026-12-15** (see Gate 1 above).
  - Historical shape: `v1alpha` bidirectional WebSocket (`BidiGenerateMusic` / `live.music.connect`), 48 kHz stereo PCM chunks.
- **Pending live API spike:** Deferred/skipped unless owner overrides Gate 1 before 2026-12-15.

### 4. `flow-music`
- **Web-verified (2026-12-09):**
  - No official API; `useapi.net` bridge only (see Gate 2 above).
  - Capabilities exposed by bridge: full songs, covers, remixes, lyrics replacement, stem splitting.

### 5. `gemini-tts` (Gemini API)
- **Web-verified (2026-12-09):**
  - **Model IDs:**
    - `gemini-3.8-flash-tts` (primary default)
    - `gemini-3.8-flash-lite-tts`
    - `gemini-3.1-flash-tts` / `gemini-3.1-flash-tts-preview`
    - `gemini-2.5-flash-tts`
    - `gemini-2.5-pro-preview-tts`
  - **Capabilities:**
    - 30 prebuilt studio voices (e.g., `Zephyr`, `Puck`, `Kore`, `Fenrir`) + Extended Voice Library (`client.voices.list()`).
    - 130+ languages with auto-detection.
    - Natural-language style steering + inline vocal tags (`<laugh>`, `<sigh>`).
    - Native multi-speaker dialogue (`speech_config.speakers`).
  - **Pricing (token-billed; audio ~25 tokens/s):**
    - `gemini-3.8-flash-tts`: $0.50 / 1M input text tokens, $9.00 / 1M output audio tokens (scheduled to double 2027-01-01 to $1.00 / $18.00).
    - `gemini-3.8-flash-lite-tts`: $0.50 / 1M input text tokens, $6.00 / 1M output audio tokens (scheduled to double 2027-01-01 to $1.00 / $12.00).
- **Pending live API spike (requires `GEMINI_API_KEY`):**
  - Confirm exact SDK call signature and returned audio container/PCM format (sample rate, channels, bit depth).
  - Save trimmed fixture under `tests/fixtures/gemini_tts/`.

### 6. `assist` (`draft`, `review`)
- **Web-verified (2026-12-09):**
  - Gemini multimodal audio understanding supports up to **1 hour** continuous audio per request via the Files API (**30 minutes** when speaker diarization or word-level timestamps are enabled).
- **Pending live API spike (requires `GEMINI_API_KEY`):**
  - Verify preferred Gemini text/multimodal model ID under AI Studio key and structured JSON output adherence for `assist.draft` and `assist.review`.

### 7. `lyria-vertex` (Vertex AI)
- **Web-verified (2026-12-09):**
  - **Model IDs:** `lyria-002` (30 s 48 kHz instrumental), `lyria-3-clip-preview` ($0.04/clip), `lyria-3-pro-preview` ($0.08/song, up to 184 s, BPM/duration controls).
  - **Regions:** `us-central1` / global preview endpoints.
  - **Billing:** Charged only on HTTP `200 OK` (safety-filtered calls unbilled). Claimed AI Studio promotional Cloud credits offset Vertex AI usage when linked to the same GCP billing account.
- **Pending live API spike (requires GCP ADC + project):**
  - Verify `gcloud auth application-default login`, project ID, region availability, and credit application.

---

## Google audio options after the drops (web-checked 2026-12-10)

Sources: `aistudio.google.com/docs/{models,pricing,music-generation,changelog,deprecations,omni}`.
Some details came from page summaries, not verbatim text; confirm in the Task 1 spikes.

| Need | Google option | Notes |
|---|---|---|
| Songs, music | `lyria-3.5` (GA, $0.08/song), `lyria-3-clip-preview` (30 s, $0.04) | No free tier; no shutdown announced |
| Speech | `gemini-3.8-flash-tts`, `gemini-3.8-flash-lite-tts` (GA) | Audio output price doubles 2027-01-01. The 2.5 and 3.1 preview TTS models shut down 2026-12-18: do not use them |
| Sound effects, foley | No audio-only model. `gemini-omni-1.2-flash` makes video with a native audio track (about $0.07/s, up to 15 s) | **Untested idea:** generate, then extract the audio with ffmpeg |
| Real-time music | None after 2026-12-15 | `gemini-4-live` is conversational voice, not music |
| Flow Music | No official API | Manual use of the web app; downloaded files can go through post-processing |

---

## Live spike results (2026-12-10, `google-genai` 3.9.0)

These replace the "pending live API spike" notes above. Trimmed response shapes are in
`tests/fixtures/{lyria,gemini_tts,assist}/` (audio data removed).

### Client setup (applies to every Gemini provider)
- **API version `v1beta` is required.** The SDK defaults to `v1`, where Lyria, TTS and Omni are 404.
- **Turn SDK retries off for generation** (`http_options={"retry_options": {"attempts": 1}}`). The
  default is 5 attempts on timeouts, connection errors, 408, 429 and 5xx, which can bill twice
  (read from SDK source; not provoked).
- Call shape: `client.interactions.create(model=..., input=..., store=False, timeout=...)`.
- `output_audio.data` is a base64 **str**; `output_audio.mime_type` says what came back.

### lyria
| Call | Result | Latency |
|---|---|---|
| `lyria-3-clip-preview`, default | `audio/mpeg`, 44.1 kHz stereo, 30.5 s, ~194 kb/s | 16 s |
| `lyria-3.5`, `response_format={"type":"audio","mime_type":"audio/wav"}` | PCM16 WAV, **48 kHz** stereo, **64.8 s** although the prompt asked for ~30 s | 14 s |
| `lyria-3-clip-preview`, text + PNG input | `audio/mpeg`, 27.8 s | 10 s |

- Input with an image: `[{"type":"image","data":<b64>,"mime_type":"image/png"}, {"type":"text",...}]`.
- Clip length varies (27.8-30.5 s). Song length is not reliably steered by the prompt.
- Content blocks are `BadRequestError` (400) with `error.code` `recitation` or `prohibited_content`.
  `recitation` also blocked **2 ordinary, original prompts** out of 5 non-adversarial requests.
  The provider should map both codes to `ContentFiltered` and suggest rewording.
- `output_text` holds `<instrumental>` or section markers such as `[[A0]]`.
- Stinger: the fanfare clip stayed loud until ~29 s, then faded, and peaked at 0 dBFS. Cut a stinger
  from the **end** of the clip with a short fade-in, not from the start. Not yet judged by ear.
- Not tested: HTTP 429.

### gemini-tts
- `response_format={"type":"audio"}` returns PCM16 WAV, **24 kHz mono**; ~25 output tokens/s; 2-3 s latency.
- Single voice: `generation_config={"speech_config":[{"voice":"Kore"}]}`.
- Multi-speaker: `speech_config=[{"speaker":..,"voice":..}, ...]` **and** one text item per turn with
  `annotations=[{"type":"speech_metadata","speaker":..}]`. A single "Name: line" string is rejected
  (`invalid_request`).

### assist
- `gemini-3.8-flash` with `response_format={"type":"text","mime_type":"application/json","schema":..}`
  returned valid JSON for a prompt draft (8 s) and for review of the MP3 clip passed inline (13 s;
  764 input audio tokens for 30 s).

### omni-sfx (LV9)
`gemini-omni-1.2-flash`, `response_format={"type":"video","duration":"3s","resolution":"720p"}`;
audio extracted with ffmpeg. MP4 with AAC 48 kHz stereo, 3.03 s. 3 s was the only duration tried.

| Effect | Latency | Loudness / true peak | Gemini's blind description of the audio |
|---|---|---|---|
| door slam | 251 s | -17.8 LUFS / -3.5 dBFS | "whooshing, then a loud explosion and rumble" |
| gravel footsteps | 151 s | -35.5 / -9.7 | "wrapping paper being crinkled" |
| glass break | 86 s | -22.1 / -2.8 (1.1 s leading silence) | "coins clinking into a container" |
| rain | 24 s | -29.0 / -7.2 (steady) | "steady heavy rain" |
| UI whoosh | 21 s | -35.4 / -21.5 | "a person speaks briefly" |

- No clipping; no music detected. Cost: 17,376 video tokens each, ~$0.21 per effect.
- The blind descriptions are one model's opinion, not a listening test. **The owner listens and
  decides** whether an Omni `sfx` provider is added.

### Cost of these spikes
About **$1.20**, estimated from list prices (Omni $1.04, Lyria $0.16, TTS and Gemini a few cents);
not checked against the billing page. Whether blocked requests are billed is unverified.
Prices read 2026-12-10 from `aistudio.google.com/docs/pricing` (page summary): Lyria $0.08/song,
$0.04/clip; Omni video output $12 per 1M tokens (~$0.07/s at 720p).
