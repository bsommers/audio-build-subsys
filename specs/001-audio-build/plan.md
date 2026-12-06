# 001 — audio-build: Multi-Provider AI Audio Toolkit: Implementation Plan

Source: `specs/Google_Lyria_Music_Generation.mhtml` (a Google AI Mode chat transcript, 2026-12-06; the
raw file is git-ignored because it contains personal data). Lyria API facts were checked against
`aistudio.google.com/docs/music-generation` and `.../realtime-music-generation` on 2026-12-06. API facts
for the other providers are **unverified** until their spike task (Task 1) runs.

---

## 1. Goal

Ship `audio-build`, a toolkit that **AI coding agents and humans** both use to generate audio
(songs, instrumental music and loops, sound effects, ambience, live/real-time music) for games, repos,
programs, projects and entertainment. It calls Google Lyria (Gemini API / AI Studio key, and Vertex
AI), Google Flow Music, and other generators through **one provider-neutral core** that has four
surfaces:

1. **MCP server** (stdio), for Claude Code, Antigravity, Cursor and Grok Build;
2. **CLI** `audio-build`, with one-shot commands and a manifest-driven `build`;
3. **Python library** `audio_build`, which the other three surfaces are built on;
4. **Live console** (`audio-build live`), for interactive real-time steering.

**Priority: Google first.** The owner has a Google AI Ultra 20x plan ($100/month in Gemini API credits
via AI Studio, plus the plan's Flow Music allowance). v1 gets the most out of those tools: Lyria
(song, clip, RealTime), Flow Music, and AI Studio's Gemini models for speech, prompt/lyrics drafting
and audio review. Google providers are the default route for every kind they can serve. Non-Google
providers are fallbacks (offline/free `procedural`) or come later.

Every output gets a provenance record (provider, model, prompt, seed, cost estimate, watermark, license
terms), so audio placed in a repo or a shipped game can be traced and checked.

Done means: `scripts/verify.sh` passes offline (no keys, network or audio device); each enabled
provider passes its opt-in live smoke test; and an agent in Claude Code can go from "make a menu theme
and three UI click sounds for this game" to files on disk with no human editing of config.

### 1.1 Motivation (measured)

No usage metrics yet; this is a greenfield project. The transcript's single-provider script has these
observed defects, which the design must not repeat:

| # | Defect in transcript code | Consequence |
|---|---|---|
| D1 | The realtime client uses `v1alpha`; the docs say `v1beta` | Connect may fail |
| D2 | The SDK client is built at import time with `api_key=None` | The server dies before listing tools when the key is missing |
| D3 | `output_path` is used verbatim | An agent can write anywhere on disk |
| D4 | No timeout on the realtime receive loop | The tool call hangs forever |
| D5 | Duration is reported as requested, not as measured | The metadata is false |
| D6 | The live session is buffered entirely in RAM | About 690 MB per hour; a crash loses everything |
| D7 | Clip + WAV is silently coerced to MP3 | The caller's intent is hidden |
| D8 | The API key is pasted into four IDE JSON files | The secret spreads |
| D9 | Verification uses `mcp._tool_manager` (private) | Breaks on upgrade |
| D10 | Unknown image MIME defaults to JPEG; no size cap | Bad payloads, wasted credits |
| D11 | Lyria 3.5 output reportedly hard-clipped at full scale | Clipped assets ship |
| D12 | DJ `quit` blocks on `input()` and on the next message | Shutdown hangs |
| D13 | Hard-wired to one vendor SDK | Adding Flow, SFX or local tools means a rewrite |

### 1.2 Scope

**Asset kinds:** `song` (vocals + lyrics), `music` (instrumental: theme, bed, loop), `stinger`
(short musical cue, 1–10 s), `sfx` (one-shot effects, UI sounds, foley), `ambience` (long background
textures), `speech` (voice lines, narration), `live` (real-time stream capture).

**Providers, in priority order.** All of v1 is Google except the offline fallback and the test double:

| # | Provider id | Backend | Kinds | Paid from | Status |
|---|---|---|---|---|---|
| 1 | `lyria` | Gemini API with an AI Studio key: `lyria-3.5`, `lyria-3-clip-preview` | song, music, stinger (clip → trim/fade) | Ultra monthly API credits | **v1**, docs-verified |
| 2 | `lyria-live` | Gemini Live Music: `models/lyria-realtime-exp` | live, music, ambience | Ultra monthly API credits | **v1**, docs-verified |
| 3 | `flow-music` | Google Flow Music (Lyria 3.5 + stems/remix/covers). Google has **no official API**; access is through the useapi.net bridge | song, music, stems | Ultra plan Flow allowance (+ bridge fee) | **v1**, behind the Task 1 gate (§7 R-FLOW) |
| 4 | `gemini-tts` | Gemini API text-to-speech models (AI Studio key) | speech | Ultra monthly API credits | **v1**, spike |
| 5 | `lyria-vertex` | Vertex AI `lyria-3-pro-preview` (project-scoped, ADC auth) | song, music | GCP billing (Ultra credits apply if linked to the same billing account; verify) | v1, spike |
| 6 | `procedural` | built-in sfxr-style synth (pure Python, deterministic, offline, free) | sfx | free | v1 (offline fallback for `sfx`; reference provider) |
| 7 | `fake` | test double; deterministic tones | all | free | v1 (tests, dry runs, demos) |
| — | `elevenlabs`, `stable-audio`, `audiocraft` | non-Google | sfx, music, ambience | per generation | **later**; only if Google can't cover a need |

**AI Studio, beyond Lyria.** AI Studio is the key and credit source for providers 1, 2 and 4, and it
also powers two **assist** features in the core (not providers). Both are opt-in per request and charged
to the same credits:
- `assist.draft`: a Gemini text model expands a short ask ("boss fight music") into a structured Lyria
  prompt (genre, BPM, key, instruments, `[0:00–0:10]` section timeline) and lyrics, following the Lyria
  prompt guide. The output is shown and recorded; it's never sent silently.
- `assist.review`: Gemini audio understanding listens to a generated file and returns a JSON critique
  (matches prompt? clipping/artifacts? loop seam? 1–5 score). Builds can use it to pick the best of N
  `variations`.

**Gap honestly stated:** Google has no dedicated sound-effects model. `sfx` routes to `procedural` by
default. Musical stingers use `lyria` clip + trim. Realistic foley is the first reason to add a non-Google
provider later.

**Ultra credit tracking:** every paid call is appended to `~/.local/share/audio-build/usage.jsonl`
(provider, model, estimated USD/credits, timestamp). `audio-build usage` shows the month so far
against the configured allowances (default `api_credits_usd = 100`; `flow_credits` set by the user
after Task 1 confirms the real figure; the transcript's "30,000" is unverified).

### 1.3 Spec corrections for Lyria (transcript → docs, 2026-12-06)

| Topic | Transcript | Docs | Plan uses |
|---|---|---|---|
| Realtime API version | `v1alpha` | `v1beta` | config, default `v1beta` |
| Realtime config | bpm, density, brightness, mute_* | also `guidance` 0–6, `scale`, `only_bass_and_drums`, `music_generation_mode`, `temperature` 0–3, `top_k` 1–1000, `seed` | full set |
| Config semantics | partial update | **setting config replaces all fields**; a bpm or scale change needs `reset_context()` | always send the full config |
| WAV from Python | `response_format={"type":"audio","mime_type":"audio/wav"}` | only the REST example shows `mime_type: audio/wav` | spike (Task 1) |
| Realtime chunk encoding (Python) | raw bytes | JS example base64-decodes; Python unstated | spike |
| Song length | "multi-minute" | "a couple of minutes", steered by the prompt | measured, not assumed |
| Watermark | — | all output SynthID-watermarked | recorded in provenance |
| Filtering | — | `filtered_prompt`; artist voices and copyrighted lyrics blocked | `ContentFiltered` |

---

## 2. Architecture

```
 humans ─┐                         agents ─┐
         ▼                                 ▼
 ┌─ surfaces (thin; no provider logic) ─────────────────────────────────┐
 │  cli.py (audio-build)   mcp_server.py   live_console.py   library API │
 └──────┬──────────────────────┬──────────────────────┬──────────────────┘
        │ AudioRequest          │ BuildManifest        │ LiveRequest/LiveControl
 ┌──────▼──────────────────────▼──────────────────────▼──────────────────┐
 │ core/  router.py (kind+prefs → provider)  generate.py  live.py         │
 │        build.py (manifest, lock, budget)  post.py (normalize/trim/loop/│
 │        convert)  provenance.py  paths.py (OutputRoot)  audio.py (probe)│
 └──────┬─────────────────────────────────────────────────────┬──────────┘
        │ Provider (Protocol) + Capabilities                   │ AudioSink
 ┌──────▼───────────────────────────────────────────────┐ ┌────▼────────────┐
 │ providers/ lyria  lyria_live  lyria_vertex  procedural│ │ sounddevice/Null│
 │            fake   flow_music  gemini_tts  (registry)  │ └─────────────────┘
 └───────────────────────────────────────────────────────┘
```

Providers are discovered through a registry (built-ins + the `audio_build.providers` entry-point group).
The host never changes when a provider is added (D13). Each provider module is the **only** place its
SDK or HTTP client is imported.

### Layout

```
pyproject.toml   # scripts: audio-build = audio_build.cli:main ; audio-build-mcp = audio_build.mcp_server:main
                 # extras: [lyria] google-genai ; [vertex] google-genai ; [live-audio] sounddevice ;
                 #         [flow] httpx ; [all]
src/audio_build/
  models.py errors.py config.py secrets.py
  core/{router,generate,live,build,post,provenance,paths,audio,budget,usage}.py
  assist/{draft,review}.py         # Gemini text + audio-understanding helpers (AI Studio key)
  providers/{base,registry,lyria,lyria_live,lyria_vertex,procedural,fake,flow_music,gemini_tts}.py
  sinks/{base,sounddevice_sink,null_sink}.py
  cli.py mcp_server.py live_console.py
tests/{unit,integration,system,security,perf,stress,contract,live}/  tests/fixtures/
scripts/verify.sh
examples/{audio.toml, game-sfx.toml, mcp/{claude,cursor,antigravity,grok}.json}
docs/{providers.md, licensing.md, quickstart.md}
```

---

## 3. Contracts

Written in Task 2, before any logic. All types are frozen dataclasses in `models.py`.

```python
Kind        = Literal["song", "music", "stinger", "sfx", "ambience", "speech", "live"]
AudioFormat = Literal["wav", "mp3", "ogg", "flac"]

@dataclass(frozen=True)
class AudioSpec:                       # what the caller wants, provider-neutral
    kind: Kind
    prompt: str                        # 1..4000 chars
    duration_s: float | None = None    # hint; providers declare whether they honor it
    lyrics: str | None = None          # song only
    voice: str | None = None           # speech only: provider voice name
    script: str | None = None          # speech only: text to speak (prompt = delivery/style)
    draft: bool = False                # run assist.draft on prompt first (paid, recorded)
    review: bool = False               # run assist.review on output; with variations>1, pick best
    instrumental: bool | None = None
    bpm: int | None = None             # 40..240 (provider may narrow)
    key: str | None = None             # e.g. "D minor"
    loopable: bool = False             # → post-process loop crossfade if provider can't
    seed: int | None = None
    images: tuple[str, ...] = ()       # reference images (only providers with cap.image_input)
    variations: int = 1                # 1..4
    provider_opts: Mapping[str, Any] = {}   # passthrough, validated by provider.validate()

@dataclass(frozen=True)
class OutputSpec:
    path: str                          # relative to OutputRoot; suffix forced to fmt
    fmt: AudioFormat = "wav"
    sample_rate: int | None = None     # resample in post if set
    channels: Literal[1, 2] | None = None
    loudness_lufs: float | None = None # e.g. -16 for games, -14 for streaming; None = untouched
    peak_dbtp: float = -1.0            # true-peak ceiling applied when loudness_lufs set
    trim_silence: bool = False
    overwrite: bool = False

@dataclass(frozen=True)
class AudioRequest:
    spec: AudioSpec
    out: OutputSpec
    provider: str | None = None        # None → router picks (§3.2)
    model: str | None = None           # None → provider default for kind
    max_cost_usd: float | None = None  # per-request cap; refuse if estimate exceeds

@dataclass(frozen=True)
class Capabilities:
    kinds: frozenset[Kind]
    formats: frozenset[AudioFormat]    # native; others via post.convert
    models: Mapping[Kind, tuple[str, ...]]
    duration_s: Mapping[Kind, tuple[float, float]]   # (min, max) honored; fixed → (30, 30)
    image_input: bool
    lyrics: bool
    seed: bool
    stems: bool
    realtime: bool
    offline: bool
    watermark: str | None              # "synthid" | None
    license_ref: str                   # key into docs/licensing.md
    auth: Literal["none", "api_key", "adc", "bridge_token"]

@dataclass(frozen=True)
class CostEstimate:
    usd: float | None                  # None = unknown (never guessed as 0)
    credits: float | None
    basis: str                         # "per_track" | "per_second" | "free" | "unknown"

@dataclass(frozen=True)
class RawAudio:                        # what a provider returns, before post-processing
    data: bytes
    fmt: AudioFormat
    sample_rate: int | None
    channels: int | None
    lyrics: str | None = None
    seed: int | None = None
    filtered: tuple[str, ...] = ()
    provider_meta: Mapping[str, Any] = {}   # request ids etc.; no secrets

@dataclass(frozen=True)
class Provenance:
    provider: str; model: str; kind: Kind; prompt: str; lyrics: str | None
    seed: int | None; request_sha256: str; created_at: str  # ISO-8601 UTC
    cost: CostEstimate; watermark: str | None; license_ref: str
    tool_version: str; post_chain: tuple[str, ...]

@dataclass(frozen=True)
class AudioResult:
    path: Path                         # absolute, inside OutputRoot
    fmt: AudioFormat
    duration_s: float                  # MEASURED (D5)
    sample_rate: int
    channels: int
    peak_dbfs: float | None
    loudness_lufs: float | None
    clipped: bool                      # (D11)
    provenance: Provenance
    sidecar: Path                      # <file>.audio.json — provenance + result
    warnings: tuple[str, ...] = ()
    def to_json(self) -> dict: ...     # stable, versioned: {"schema": 1, ...}

# providers/base.py
class Provider(Protocol):
    id: str
    def capabilities(self) -> Capabilities: ...
    def validate(self, req: AudioRequest) -> None: ...          # raises Unsupported/ValidationError; no I/O
    def estimate(self, req: AudioRequest) -> CostEstimate: ...  # no I/O
    def generate(self, req: AudioRequest, ctx: "RunContext") -> list[RawAudio]: ...  # len == variations
    def health(self, ctx: "RunContext") -> "Health": ...       # auth/config check; no paid call
    def live(self, ctx: "RunContext") -> AsyncContextManager["LiveSession"]: ...  # only if cap.realtime

class LiveSession(Protocol):           # shape from Lyria RealTime; others adapt or don't implement
    async def set_prompts(self, p: Sequence[WeightedPrompt]) -> None: ...
    async def set_config(self, c: LiveConfig) -> None: ...      # full-replace semantics
    async def play(self) -> None: ...
    async def pause(self) -> None: ...
    async def stop(self) -> None: ...
    async def reset_context(self) -> None: ...
    def events(self) -> AsyncIterator["PcmChunk | Filtered"]: ...

@dataclass(frozen=True)
class RunContext:
    secrets: "SecretSource"            # lazy; raises MissingCredential on first use (D2)
    http_timeout_s: float
    retry: "RetryPolicy"
    budget: "Budget"                   # process- and build-wide call/cost caps
    log: logging.Logger                # stderr only
    clock: Callable[[], float]; sleep: Callable[[float], None]   # injectable for tests

# LiveConfig/WeightedPrompt: as Lyria RealTime (§1.3 ranges), validated in models.py.

# core/*.py public API (the library surface)
def generate(req: AudioRequest, *, registry=None, root=None, ctx=None) -> list[AudioResult]
async def live(req: LiveRequest, *, sink=None, cancel=None, ...) -> AudioResult
def build(manifest: Path, *, only=None, force=False, dry_run=False, jobs=2, max_cost_usd=None) -> BuildReport
def plan(manifest: Path) -> BuildPlan                      # what build would do, with cost
def providers() -> list[ProviderInfo]                      # id, caps, health, configured?
def probe(path: Path) -> AudioResult                       # inspect any audio file
def post_process(path: Path, out: OutputSpec) -> AudioResult

# errors.py: LyriaError renamed AudioBuildError(.code, .hint, .provider)
MissingCredential ValidationError Unsupported(code="unsupported_capability") PathEscape FileExists
ImageRejected ContentFiltered NoAudioReturned StreamStalled BudgetExceeded
ProviderError(retryable) ManifestError PostProcessError(code="ffmpeg_missing" | ...)
```

### 3.1 Routing (`core/router.py`)

If `provider` is set, that provider is used. A provider that can't do the request raises `Unsupported`
naming the providers that can; there is no silent fallback (D7). If `provider` is `None`, the router
takes the user's preference list for the kind from config (`[routing] song = ["flow-music", "lyria"]`),
then the built-in Google-first defaults (`song→[lyria, flow-music], music→[lyria, flow-music],
stinger→lyria, live→lyria-live, ambience→lyria-live, speech→gemini-tts, sfx→procedural`). It filters to configured, healthy providers that `validate()` the request, and
picks the first. The decision and the reason are recorded in `warnings` and shown on every surface.

### 3.2 Build manifest (`audio.toml`), schema 1

```toml
schema = 1
output_root = "assets/audio"
max_cost_usd = 5.00                  # build refuses to start if the plan's known cost exceeds this

[defaults]
fmt = "ogg"
loudness_lufs = -16
[defaults.music]  provider = "lyria"
[defaults.sfx]    provider = "procedural"
[defaults.speech] provider = "gemini-tts"

[[asset]]
id = "menu_theme"                    # ^[a-z0-9_]{1,64}$, unique
kind = "music"
prompt = "Warm orchestral menu theme, D major, gentle strings, loopable"
bpm = 90
loopable = true
duration_s = 60
images = ["art/menu_bg.png"]
out = "music/menu_theme.ogg"

[[asset]]
id = "ui_click"
kind = "sfx"
prompt = "soft UI click"
variations = 3                       # → ui_click_1.ogg … ui_click_3.ogg
out = "sfx/ui_click.ogg"
provider_opts = { preset = "blip" }  # procedural-specific
```

**Lock and incremental build:** `<output_root>/audio.lock.json`, one entry per asset id:
`{hash, files, provenance}`. The hash covers the canonical request, image bytes, provider id + model and
the post chain. An asset is regenerated only when its hash changed, a file is missing, or `--force`
is given. Writes are atomic, and the lock is updated after each asset, so an interrupted build resumes.
Generation costs money, so **skipping is the default**.

### 3.3 Surfaces (uniform; `designing-uniform-surfaces`)

| Capability | Library | MCP tool | CLI | Live console |
|---|---|---|---|---|
| Generate (any kind) | `generate()` | `generate_audio` | `audio-build gen --kind … "prompt"` | — |
| Shortcuts per kind | same | (same tool; `kind` arg) | `audio-build song|music|stinger|sfx|speech "prompt"` | — |
| Real-time capture | `live()` | `capture_live_music` (≤ 60 s default) | `audio-build live --record --seconds N` | interactive |
| Plan / build manifest | `plan()` / `build()` | `plan_audio_build`, `run_audio_build` (needs `confirm=true`) | `audio-build plan` / `build` | — |
| Post-process existing file | `post_process()` | `process_audio` | `audio-build process FILE --lufs -16 --loop` | — |
| Inspect | `probe()` | `probe_audio` | `audio-build probe FILE` | — |
| Providers + health | `providers()` | `list_audio_providers` | `audio-build providers` / `doctor` | `--check` |
| Draft a prompt/lyrics | `assist.draft()` | `draft_music_prompt` | `audio-build draft "boss fight"` | `draft <ask>` |
| Review a file | `assist.review()` | `review_audio` | `audio-build review FILE` | — |
| Credit usage this month | `usage()` | `audio_usage` | `audio-build usage` | status line |
| Init project | `init()` | — (human-only: writes config) | `audio-build init` (writes `audio.toml` + MCP snippets) | — |

All surfaces return `AudioResult.to_json()` / `BuildReport.to_json()` or an `AudioBuildError` as
`{code, message, hint, provider}`. CLI exit codes: 0 ok, 2 validation/unsupported, 3 credential,
4 filtered, 5 provider, 6 stalled, 7 budget. `--json` sends machine output to stdout and human output to stderr.
**Agent ergonomics:** tool descriptions state kinds, cost basis, limits, watermarking and the
`confirm` requirement. `list_audio_providers` is cheap and is the recommended first call.

---

## 4. Global constraints

- G1 **Offline by default:** `scripts/verify.sh` needs no keys, no network, no audio device and no
  ffmpeg. Tests for post-processing paths that need ffmpeg skip with a reason. Live tests need
  `AUDIO_BUILD_LIVE=1` plus a per-provider key.
- G2 **Provider isolation:** a vendor SDK or HTTP client is imported only in its provider module. The
  core imports no provider. Missing extras give `Unsupported(hint="pip install audio-build[lyria]")`,
  never an ImportError at startup. Enforced by import lint.
- G3 **MCP stdout purity:** only protocol frames go to stdout; logs go to stderr. The server starts and
  lists tools with zero credentials (D2).
- G4 **Path confinement:** no write outside `OutputRoot`; symlink-aware; atomic writes; no overwrite
  without `overwrite`/`--force` (D3).
- G5 **Secrets:** each provider reads env vars (`GEMINI_API_KEY`, `USEAPI_TOKEN`, ADC for Vertex) or `~/.config/audio-build/credentials.toml` (mode 0600 enforced).
  Secrets never appear in logs, errors, results, sidecars, lockfiles or repr (D8).
- G6 **Spend is explicit:** every paid path estimates cost first; unknown cost is shown as unknown, never
  as 0. A process-wide `AUDIO_BUILD_MAX_CALLS` (default 50) and a per-build `max_cost_usd` apply. The
  MCP `run_audio_build` needs `confirm=true`; without it, it returns the plan.
- G7 **Bounded resources:** live capture streams to disk with a ≤ 1 s memory buffer (D6). Each provider
  has a stall timeout (D4). MCP calls have wall-clock caps (generate 300 s; live `seconds + 30`).
- G8 **Provenance always:** every written file gets a `.audio.json` sidecar. Provenance is never optional
  and never contains secrets.
- G9 **Determinism where possible:** `procedural` and `fake` give byte-identical output for the same
  request + seed on every OS. Sidecar JSON is key-sorted. The lockfile is stable-ordered.
- G10 **Dependencies:** the core uses stdlib + `mcp` + `tomli` (py<3.11 only). Each provider's
  dependencies sit behind an extra. ffmpeg is optional: the post chain uses pure-Python WAV operations
  and calls ffmpeg only for ogg/mp3/flac encoding and resampling.

---

## 5. Pre-build test matrix

Tiers map to `scripts/verify.sh --tier <t>`. "F" means it runs against the `fake` or `procedural` provider.

### 5.1 Models and validation (unit)
| ID | Case | Expect |
|---|---|---|
| M1 | each numeric field at min-1, min, max, max+1 | reject/ok/ok/reject |
| M2 | `lyrics` with kind≠song; `variations` 0/5 | `ValidationError` |
| M3 | `AudioResult.to_json()` | matches JSON Schema `schemas/audio-result.v1.json`; keys sorted |
| M4 | hypothesis round-trip `AudioSpec` ↔ dict | identity |

### 5.2 Paths (unit + security)
| P1 | `music/a.wav` → inside root, parent created | P2 | suffix rewritten to `fmt` |
|---|---|---|---|
| P3 | `../x`, `/etc/x`, `~/x`, `a/../../x` → `PathEscape` | P4 | symlinked dir escaping root → `PathEscape` |
| P5 | existing, overwrite F/T → `FileExists`/ok | P6 | empty, `.`, NUL, 300-char → `ValidationError` |
| P7 | hypothesis random paths → always inside root or raise | | |

### 5.3 Registry and router (unit)
| ID | Case | Expect |
|---|---|---|
| RT1 | explicit provider lacks kind | `Unsupported` listing capable providers |
| RT2 | no provider, song, flow-music not enabled | picks `lyria`; reason in warnings |
| RT3 | config preference order respected | yes |
| RT4 | missing extra for chosen provider | `Unsupported` with pip hint; no ImportError |
| RT5 | entry-point provider registered | appears in `providers()` |
| RT6 | two providers with the same id | registry error at load, names both |
| RT7 | `images` set, provider lacks `image_input` | `Unsupported` (no silent drop) |

### 5.4 Provider contract suite (contract; parametrized over **every** registered provider using recorded fixtures)
| ID | Case | Expect |
|---|---|---|
| C1 | `capabilities()` is pure and stable | same object twice; no I/O (socket blocked) |
| C2 | `validate()` and `estimate()` do no I/O | socket blocked |
| C3 | `generate()` returns `variations` items, non-empty data, declared fmt | yes |
| C4 | HTTP 429/5xx → `ProviderError(retryable=True)`; 400/401/403 → non-retryable / `MissingCredential` | mapping |
| C5 | filter response → `ContentFiltered` with reason | yes |
| C6 | secret value absent from every exception string and `provider_meta` | yes |
| C7 | `health()` makes no paid call | asserted on recorded transport |

New providers pass C1–C7 before they're registered as built-ins.

### 5.5 Generate pipeline (unit/integration F)
| ID | Case | Expect |
|---|---|---|
| G1 | sfx via procedural, wav | file + sidecar; duration measured; deterministic bytes |
| G2 | variations 3 | `_1.._3` files, 3 sidecars |
| G3 | empty audio from provider | `NoAudioReturned`; no files left |
| G4 | crash mid-write | no final file; temp removed |
| G5 | 429 ×2 then ok | 3 calls; backoff 1 s, 2 s (injected sleep) |
| G6 | `max_cost_usd` below estimate / estimate unknown + cap set | `BudgetExceeded` / `BudgetExceeded(hint="cost unknown")` |
| G7 | process call budget exhausted | `BudgetExceeded` |
| G8 | clipped fixture | `clipped=True`; warning |
| G9 | images: 10/11, missing, dir, 8 MiB, fake PNG, real webp | ok/err/`ImageRejected`×4/ok |
| G10 | `MissingCredential` raised on first use, not import | yes |

### 5.6 Post-processing (unit; ffmpeg-dependent cases skip without ffmpeg)
| ID | Case | Expect |
|---|---|---|
| PP1 | loudness to -16 LUFS on a fixture | measured within ±0.5 LU; true peak ≤ -1 dBTP |
| PP2 | `trim_silence` | leading/trailing silence < -60 dBFS removed; ≥ 10 ms kept |
| PP3 | `loopable` crossfade | sample-continuous at the loop point (|Δ| below threshold); length ±1 beat if bpm known |
| PP4 | wav→ogg/mp3/flac with ffmpeg | decodable; duration ±50 ms |
| PP5 | ogg requested, no ffmpeg | `PostProcessError(code="ffmpeg_missing")` with hint |
| PP6 | resample 48 k→44.1 k, stereo→mono | correct header; duration preserved |
| PP7 | post chain recorded in provenance | in order |

### 5.7 Live (integration F)
| ID | Case | Expect |
|---|---|---|
| L1 | 2 s emitted, 1 s requested | exactly 48000 frames; `stop()` called |
| L2 | stream ends early | measured duration; warning |
| L3 | stall | `StreamStalled`; partial WAV valid |
| L4 | odd-length chunk | frame-aligned output |
| L5 | `Filtered` event | recorded; continues |
| L6 | `set_config` always full; bpm/scale change → `reset_context` | asserted |
| L7 | cancel mid-stream | stops ≤ 1 chunk; valid WAV |
| L8 | slow sink (200 ms) | recording not starved; playback may drop |
| L9 | no audio device | NullSink fallback + note |
| L10 | 300 s stream (perf) | RSS growth < 20 MB |
| L11 | kill -9 mid-stream (stress) | WAV readable to last header patch |

### 5.8 Build (integration F)
| B1 | clean 3-asset build → 3 calls, lock + sidecars | B2 | rerun → 0 calls |
|---|---|---|---|
| B3 | edit one prompt / image bytes / provider / post option → 1 call | B4 | delete one output → 1 call |
| B5 | `--force` / `--only` → all / 1 | B6 | `plan` → 0 calls; costs; reasons |
| B7 | dup id, bad id, unknown key, schema 2, escaping out, unknown provider → `ManifestError` naming asset | B8 | one asset fails → others done; exit 5; summary |
| B9 | Ctrl-C mid-build → resume does the rest only | B10 | `jobs=2` → ≤ 2 concurrent; lock single-writer |
| B11 | plan cost > `max_cost_usd` → refuse before any call | B12 | mixed providers in one manifest → each routed |

### 5.9 Surfaces (system)
| ID | Case | Expect |
|---|---|---|
| S1 | spawn MCP server, no creds | `list_tools` = §3.3 set (public client API; D9) |
| S2 | `generate_audio` kind=sfx (procedural) end-to-end over stdio | result JSON; file + sidecar |
| S3 | paid tool, no creds | tool error `missing_credential`; server alive |
| S4 | stdout purity during S2 | only JSON-RPC frames |
| S5 | `run_audio_build` without `confirm` | returns plan; 0 calls |
| S6 | CLI every command with `--json` | schema-valid; exit codes per §3.3 |
| S7 | CLI and MCP give identical `to_json()` for the same request (fake, fixed clock) | byte-equal |
| S8 | `audio-build init` in empty dir / existing `audio.toml` | creates / refuses without `--force` |
| S9 | live console parser: `bpm 120`, `bpm x`, `blend acid bass 0.7`, `clear`, `drums`, `q` | state + actions; errors non-fatal |
| S10 | live console `quit` with silent provider | exits ≤ 1 s (D12) |

### 5.10 Security
| X1 | every error path with secrets set → secret absent everywhere (logs, results, sidecars, lock) |
|---|---|
| X2 | credentials file mode 0644 → refuse, `chmod 600` hint |
| X3 | import lint (G2) |
| X4 | `examples/mcp/*.json` contain no secret values |
| X5 | manifest `images`/`out` cannot escape the manifest dir / output root |
| X6 | `provider_opts` is not forwarded verbatim to the shell (ffmpeg args built as a list, never a string) |

### 5.11 Live provider smoke (opt-in, costs credits; `AUDIO_BUILD_LIVE=1`)
| LV1 | lyria clip mp3 ~30 s 44.1 kHz | LV2 | lyria-3.5 wav short |
|---|---|---|---|
| LV3 | lyria-3.5 + 1 image | LV4 | lyria-live 5 s capture, 48 kHz |
| LV5 | lyria-vertex one track | LV6 | gemini-tts one voice line |
| LV7 | flow-music one song (if Task 1 gate passed) | LV8 | assist.draft + assist.review on LV2 output |

---

## 6. Tasks

Each task starts from failing tests, ends with `scripts/verify.sh` green, and is one commit.

### Task 1: Google provider spikes, timeboxed, recorded in `research.md`
**Produces:** verified API facts + trimmed fixtures in `tests/fixtures/<provider>/`. Order = priority.
- [ ] **AI Studio account:** claim Ultra monthly API credits, link billing, create the key; record the
  real credit amount, expiry and how usage shows in AI Studio. Confirm per-track Lyria pricing.
- [ ] **lyria:** the Python WAV request shape; whether `output_audio.data` is `str` or `bytes`; error
  shapes for filtered and 429; real song length and latency; does a 30 s clip trim cleanly into a
  stinger. (~4 generations)
- [ ] **lyria-live:** whether `v1beta` works; Python chunk encoding; session length limit; cost basis.
- [ ] **flow-music:** (a) does Google offer any official Flow Music API or export path now? If yes, use
  it and drop the bridge. (b) Otherwise, the useapi.net bridge: what credentials it needs (Google session
  cookie? OAuth?), whether that conflicts with Google ToS or risks the Ultra account, bridge pricing,
  endpoints (songs, covers, stems), the real Flow credit allowance on Ultra 20x. **Gate:** if it needs
  the Google session cookie or breaks ToS, stop and ask the owner before Task 12. They decide
  whether to accept the risk; the plan does not decide for them.
- [ ] **gemini-tts:** current TTS model ids, voices, multi-speaker support, formats, pricing.
- [ ] **assist:** best Gemini model for prompt drafting; audio-understanding input limits for review.
- [ ] **lyria-vertex:** model id, region, ADC auth, and whether Ultra credits apply to Vertex billing.
- [ ] Update §1.2, §1.3 and the contracts with the results (fix the plan, not the code).

### Task 2: Scaffold + contracts
**Files:** `pyproject.toml`, `models.py`, `errors.py`, `config.py`, `secrets.py`, `providers/base.py`,
`sinks/base.py`, `schemas/*.json`, `scripts/verify.sh`, `tests/unit/test_models.py`,
`tests/security/test_imports.py`
- [ ] M1–M4, X2, X3; `verify.sh` with all tiers; the baseline test count is recorded here

### Task 3: Paths, audio probe, atomic I/O, incremental WAV writer
**Files:** `core/paths.py`, `core/audio.py`; tests P1–P7, L4, L11 (writer level), G4

### Task 4: Registry, router, budget, usage ledger, `fake` provider, contract suite
**Files:** `providers/{registry,fake}.py`, `core/{router,budget,usage}.py`, `tests/contract/test_provider_contract.py`
- [ ] RT1–RT7, C1–C7 (on fake), G6–G7; usage ledger append is atomic per line and monthly rollup is
  correct across a month boundary (injected clock)

### Task 5: Generate pipeline + provenance
**Files:** `core/{generate,provenance}.py`; tests G1–G10 (run against `fake`)

### Task 6: `lyria` provider (Gemini API): **first real provider**
**Files:** `providers/lyria.py`; transport-level tests against Task 1 fixtures; C1–C7; LV1–LV3 opt-in.
Includes `stinger` (clip + trim/fade, which needs the Task 7 trim; until then it returns `Unsupported`).

### Task 7: Post-processing chain
**Files:** `core/post.py` (pure-Python: gain, trim, crossfade loop, peak/LUFS measurement
(ITU-R BS.1770 gating); ffmpeg: encode/resample via list-args subprocess)
- [ ] PP1–PP7, X6

### Task 8: Live engine + `lyria-live` provider + sinks
**Files:** `core/live.py`, `providers/lyria_live.py`, `sinks/*`; L1–L11, LV4

### Task 9: Surfaces: MCP server + CLI + live console
**Files:** `mcp_server.py`, `cli.py`, `live_console.py` (pure `parse_command` + thin async loop)
- [ ] S1–S10. All three call the library API only; no logic lives in the surfaces.
- [ ] Milestone: an agent in Claude Code can generate Lyria songs, clips and live captures end-to-end.

### Task 10: AI Studio assist (`draft`, `review`) + `gemini-tts` provider
**Files:** `assist/{draft,review}.py`, `providers/gemini_tts.py`
- [ ] Draft output validates against a schema (prompt, bpm, key, sections, lyrics); review output
  validates against `schemas/review.v1.json`; malformed model JSON → one retry then `ProviderError`
- [ ] best-of-N selection is deterministic for equal scores (lowest variation index wins)
- [ ] C1–C7 for gemini-tts; LV6, LV8

### Task 11: Build/plan + manifest + lock
**Files:** `core/build.py`, `examples/{audio,game-sfx}.toml`; B1–B12, X5

### Task 12: `flow-music` provider, **gated by the Task 1 decision**
**Files:** `providers/flow_music.py` (official path if one exists; otherwise the bridge). Off until
`[providers.flow-music] enabled = true`; uses its own credential (`USEAPI_TOKEN`), never the Gemini key
- [ ] C1–C7; stems come back as multiple files sharing one sidecar group id; LV7

### Task 13: `procedural` SFX provider (offline fallback)
**Files:** `providers/procedural.py` (sfxr-style: blip, coin, jump, hit, explosion, laser, powerup, UI
click; seed-deterministic, pure-Python WAV)
- [ ] C1–C7; deterministic bytes across runs; golden hashes in fixtures

### Task 14: `lyria-vertex` provider. C1–C7; LV5

### Task 15: Docs + IDE wiring
**Files:** `README.md`, `docs/{quickstart,providers,licensing,ultra-plan}.md`, `examples/mcp/*.json`
- [ ] `ultra-plan.md`: claiming the Ultra monthly API credits in AI Studio, creating the key, Flow
  Music allowance, and reading `audio-build usage` against both
- [ ] Key in env or the credentials file (never in IDE JSON). MCP registration for Claude Code
  (`claude mcp add audio-build -s user -- uv run --directory <repo> audio-build-mcp`), Antigravity,
  Cursor and Grok Build. The Antigravity and Grok config paths come from the transcript and are
  verified in this task.
- [ ] `licensing.md`: per-provider commercial-use terms (Lyria, Flow Music, Gemini TTS), the SynthID
  watermark, and content-filter rules. `license_ref` in every sidecar points here.
- [ ] X4

Later (not v1): non-Google providers (`elevenlabs` for realistic foley first, then `stable-audio`,
`audiocraft`), only for needs Google can't cover.

Dependencies: 1 → (6, 8, 10, 12, 14); 2 → 3 → 4 → 5 → 6 → 7 → 8 → 9 → (10, 11) → 12 → 13 → 14 → 15.
The order is priority, not a hard chain: 10–14 only need 5 (and 1), so they can run in parallel after 9. No task depends on a later one.

---

## 7. Threat & failure model

| Threat / failure | Mitigation | Test |
|---|---|---|
| Agent writes outside the project | `OutputRoot` confinement, symlink-aware | P3, P4, X5 |
| Prompt-injected agent loops on paid calls | call budget, cost caps, `confirm` on build, plan-first | G6, G7, B11, S5 |
| Secret leakage (config, logs, sidecars, lock) | env/0600 file, redaction, no secrets in provenance | X1, X2, X4, C6 |
| **R-FLOW:** without an official API, Flow Music goes through a third-party bridge that may need your Google session, may break Google ToS (risking the Ultra account), and hands your account to a third party | Task 1 checks for an official path first; owner decides on the bridge with the facts; off until enabled; separate credential; removable without affecting other providers | Task 1 gate |
| Ultra credits run out mid-month | usage ledger + monthly rollup; `doctor` and `plan` warn at 80%; builds refuse past the configured allowance unless `--allow-overage` | Task 4 |
| Assist model hallucinates a bad prompt or a wrong review | draft is shown and recorded, never sent silently; review is advisory, with the raw score in the sidecar | Task 10 |
| Unclear license / commercial-use rights for generated audio | `license_ref` + watermark in every sidecar; `licensing.md` per provider | G1 sidecar check |
| Network stall / WebSocket hang | per-provider stall timeout; wall-clock caps | L3 |
| Half-written outputs / interrupted builds | atomic replace; incremental WAV; per-asset lock updates | G4, L11, B9 |
| Quota / 429 | bounded retry with backoff → typed error | G5, C4 |
| Content filtering | `ContentFiltered` with reason; realtime continues | C5, L5 |
| Clipped model output (D11) | `clipped` flag; loudness normalization with true-peak ceiling when requested | G8, PP1 |
| Malicious/huge reference images | magic-byte MIME, 7 MiB cap, count cap | G9 |
| ffmpeg argument injection | list-arg subprocess; fixed codec allowlist | X6 |
| Preview/experimental models change or vanish | isolated in one provider module; contract fixtures; `doctor` reports | C1–C7 |
| Headless / no audio device | NullSink fallback | L9 |
| A new provider silently violates the contract | contract suite is a registration gate | §5.4 |

---

## 8. Verification plan

```
scripts/verify.sh                      # smoke, unit, contract, integration, system, security; offline; < 90 s
scripts/verify.sh --tier perf          # L10
scripts/verify.sh --tier stress        # L11, B9
AUDIO_BUILD_LIVE=1 scripts/verify.sh --tier live --provider lyria   # LV1–LV4, spends ~5 generations
```

Expected default output: all tiers `passed`, `0 failed`. Tests that need ffmpeg or live access skip with
named reasons. The test count is recorded after Task 2 and must never drop.

## 9. Open decisions

1. **Flow Music bridge:** if Task 1 finds no official Google path, you decide whether to accept the
   useapi.net bridge's account and ToS risk, with the spike's facts in front of you.
2. **Foley/realistic SFX:** Google has no SFX model. v1 uses the offline `procedural` synth and Lyria
   stingers. Add ElevenLabs later only if those fall short.

Settled (2026-12-06): Google tools first (Lyria, Lyria RealTime, Flow Music, AI Studio Gemini for TTS,
draft and review); non-Google providers deferred; speech is in v1 via `gemini-tts`.
