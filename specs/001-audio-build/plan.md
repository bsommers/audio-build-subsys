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

**Asset kinds:** `song` (vocals + lyrics), `music` (instrumental: theme, bed, loop), `sfx` (one-shot
effects, UI sounds, foley), `ambience` (long background textures), `live` (real-time stream capture).
Speech/TTS is **out of scope for v1**. It slots in later as kind `speech` without contract changes.

**Providers.** v1 ships with the first five; the rest are later, behind the same contract:

| Provider id | Backend | Kinds | Cost model | Status |
|---|---|---|---|---|
| `lyria` | Gemini API with an AI Studio key: `lyria-3.5`, `lyria-3-clip-preview` | song, music | per track; Ultra plan monthly credits | v1, docs-verified |
| `lyria-live` | Gemini Live Music: `models/lyria-realtime-exp` | live, music, ambience | per session time (unverified) | v1, docs-verified |
| `lyria-vertex` | Vertex AI (`lyria-3-pro-preview`, project-scoped, ADC auth) | song, music | GCP billing | v1, spike |
| `procedural` | built-in sfxr-style synth (pure Python, deterministic, offline, free) | sfx | free | v1; also the reference/test provider |
| `fake` | test double; deterministic tones | all | free | v1 (tests, dry runs, demos) |
| `flow-music` | Google Flow Music via a third-party bridge (useapi.net); no official Google API exists | song, music, stems | Ultra plan Flow credits + bridge fee | **v1.1, opt-in**, see §7 risk R-FLOW |
| `elevenlabs` | ElevenLabs sound-effects and music APIs | sfx, ambience, music | per generation | v1.1, spike |
| `stable-audio` | Stability AI Stable Audio API | music, sfx, ambience | per generation | later |
| `audiocraft` | local MusicGen/AudioGen (GPU, offline) | music, sfx | free (local compute) | later |

"AI Studio" is not a separate provider. It is where the `lyria` key and the Ultra credits come from
(Task 13 documents the claim-credits flow).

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
 │            fake   flow_music  elevenlabs  (registry)  │ └─────────────────┘
 └───────────────────────────────────────────────────────┘
```

Providers are discovered through a registry (built-ins + the `audio_build.providers` entry-point group).
The host never changes when a provider is added (D13). Each provider module is the **only** place its
SDK or HTTP client is imported.

### Layout

```
pyproject.toml   # scripts: audio-build = audio_build.cli:main ; audio-build-mcp = audio_build.mcp_server:main
                 # extras: [lyria] google-genai ; [vertex] google-genai ; [live-audio] sounddevice ;
                 #         [elevenlabs] httpx ; [all]
src/audio_build/
  models.py errors.py config.py secrets.py
  core/{router,generate,live,build,post,provenance,paths,audio,budget}.py
  providers/{base,registry,lyria,lyria_live,lyria_vertex,procedural,fake,flow_music,elevenlabs}.py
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
Kind        = Literal["song", "music", "sfx", "ambience", "live"]
AudioFormat = Literal["wav", "mp3", "ogg", "flac"]

@dataclass(frozen=True)
class AudioSpec:                       # what the caller wants, provider-neutral
    kind: Kind
    prompt: str                        # 1..4000 chars
    duration_s: float | None = None    # hint; providers declare whether they honor it
    lyrics: str | None = None          # song only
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
takes the user's preference list for the kind from config (`[routing] sfx = ["elevenlabs", "procedural"]`),
then the built-in defaults (`song→lyria, music→lyria, live→lyria-live, sfx→procedural,
ambience→lyria-live`). It filters to configured, healthy providers that `validate()` the request, and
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
| Shortcut: song / music / sfx | same | (same tool; `kind` arg) | `audio-build song|music|sfx "prompt"` | — |
| Real-time capture | `live()` | `capture_live_music` (≤ 60 s default) | `audio-build live --record --seconds N` | interactive |
| Plan / build manifest | `plan()` / `build()` | `plan_audio_build`, `run_audio_build` (needs `confirm=true`) | `audio-build plan` / `build` | — |
| Post-process existing file | `post_process()` | `process_audio` | `audio-build process FILE --lufs -16 --loop` | — |
| Inspect | `probe()` | `probe_audio` | `audio-build probe FILE` | — |
| Providers + health | `providers()` | `list_audio_providers` | `audio-build providers` / `doctor` | `--check` |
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
- G5 **Secrets:** each provider reads env vars (`GEMINI_API_KEY`, `ELEVENLABS_API_KEY`,
  `USEAPI_TOKEN`, ADC for Vertex) or `~/.config/audio-build/credentials.toml` (mode 0600 enforced).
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
| RT2 | no provider, sfx, elevenlabs unconfigured | picks `procedural`; reason in warnings |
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
| LV5 | lyria-vertex one track | LV6 | elevenlabs one sfx (v1.1) |
| LV7 | flow-music one clip (v1.1, opt-in) | | |

---

## 6. Tasks

Each task starts from failing tests, ends with `scripts/verify.sh` green, and is one commit.

### Task 1: Provider spikes, timeboxed, recorded in `research.md`
**Produces:** verified API facts + trimmed fixtures in `tests/fixtures/<provider>/`.
- [ ] **lyria:** the Python WAV request shape; whether `output_audio.data` is `str` or `bytes`; realtime
  chunk encoding; whether `v1beta` live works; error shapes for filtered and 429; real song length.
  (~4 generations)
- [ ] **lyria-vertex:** model id, region, auth (ADC), request/response shape, image input.
- [ ] **elevenlabs:** SFX + music endpoints, duration limits, formats, pricing, **commercial-use terms**.
- [ ] **flow-music bridge:** what credentials useapi.net needs (account cookie? OAuth?), whether this
  breaks Google ToS, pricing, endpoints. **Gate:** if it needs your Google session cookie or
  conflicts with Google ToS, the provider stays unimplemented and §7 R-FLOW records why.
- [ ] Update §1.2, §1.3 and the contracts with the results (fix the plan, not the code).

### Task 2: Scaffold + contracts
**Files:** `pyproject.toml`, `models.py`, `errors.py`, `config.py`, `secrets.py`, `providers/base.py`,
`sinks/base.py`, `schemas/*.json`, `scripts/verify.sh`, `tests/unit/test_models.py`,
`tests/security/test_imports.py`
- [ ] M1–M4, X2, X3; `verify.sh` with all tiers; the baseline test count is recorded here

### Task 3: Paths, audio probe, atomic I/O, incremental WAV writer
**Files:** `core/paths.py`, `core/audio.py`; tests P1–P7, L4, L11 (writer level), G4

### Task 4: Registry, router, budget, `fake` provider, contract suite
**Files:** `providers/{registry,fake}.py`, `core/{router,budget}.py`, `tests/contract/test_provider_contract.py`
- [ ] RT1–RT7, C1–C7 (on fake), G6–G7

### Task 5: Generate pipeline + provenance
**Files:** `core/{generate,provenance}.py`; tests G1–G10 (G1 needs Task 6; mark xfail until then)

### Task 6: `procedural` SFX provider
**Files:** `providers/procedural.py` (sfxr-style: blip, coin, jump, hit, explosion, laser, powerup, UI
click; seed-deterministic, pure-Python WAV)
- [ ] C1–C7; G1 deterministic bytes across runs; golden hashes in fixtures

### Task 7: Post-processing chain
**Files:** `core/post.py` (pure-Python: gain, trim, crossfade loop, peak/LUFS measurement
(ITU-R BS.1770 gating); ffmpeg: encode/resample via list-args subprocess)
- [ ] PP1–PP7, X6

### Task 8: `lyria` provider (Gemini API)
**Files:** `providers/lyria.py`; transport-level tests against Task 1 fixtures; C1–C7; LV1–LV3 opt-in

### Task 9: Live engine + `lyria-live` provider + sinks
**Files:** `core/live.py`, `providers/lyria_live.py`, `sinks/*`; L1–L11, LV4

### Task 10: Build/plan + manifest + lock
**Files:** `core/build.py`, `examples/{audio,game-sfx}.toml`; B1–B12, X5

### Task 11: Surfaces: MCP server + CLI + live console
**Files:** `mcp_server.py`, `cli.py`, `live_console.py` (pure `parse_command` + thin async loop)
- [ ] S1–S10. All three call the library API only; no logic lives in the surfaces.

### Task 12: `lyria-vertex` provider. Depends on Task 1; C1–C7; LV5

### Task 13: Docs + IDE wiring
**Files:** `README.md`, `docs/{quickstart,providers,licensing}.md`, `examples/mcp/*.json`
- [ ] Setup: claiming Ultra monthly API credits in AI Studio, creating the key, putting the key in env or
  the credentials file (never in IDE JSON). MCP registration for Claude Code
  (`claude mcp add audio-build -s user -- uv run --directory <repo> audio-build-mcp`), Antigravity,
  Cursor and Grok Build. The Antigravity and Grok config paths come from the transcript and are verified
  in this task.
- [ ] `licensing.md`: per-provider commercial-use terms, the SynthID watermark, and content-filter rules.
  `license_ref` in every sidecar points here.
- [ ] X4

### Task 14 (v1.1): `elevenlabs` provider. C1–C7; LV6
### Task 15 (v1.1, gated by Task 1): `flow-music` provider. C1–C7; LV7; disabled unless `[providers.flow-music] enabled = true`

Dependencies: 1 → (8, 9, 12, 14, 15); 2 → 3 → 4 → 5 → (6, 7) → 10 → 11 → 13. Tasks 8, 9 and 12 can run
in parallel after Tasks 1 and 4. No task depends on a later one.

---

## 7. Threat & failure model

| Threat / failure | Mitigation | Test |
|---|---|---|
| Agent writes outside the project | `OutputRoot` confinement, symlink-aware | P3, P4, X5 |
| Prompt-injected agent loops on paid calls | call budget, cost caps, `confirm` on build, plan-first | G6, G7, B11, S5 |
| Secret leakage (config, logs, sidecars, lock) | env/0600 file, redaction, no secrets in provenance | X1, X2, X4, C6 |
| **R-FLOW:** the Flow Music bridge is unofficial; it may need your Google session, may break Google ToS, and is a third party handling your account | gated spike; off by default; separate credential; documented risk; can be dropped without affecting anything else | Task 1 gate |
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

1. **Which "other tools" go in v1?** Recommendation: `procedural` (free, offline, deterministic, and the
   test reference) in v1, with ElevenLabs in v1.1. Stable Audio and local AudioCraft come later.
2. **Flow Music:** whether it goes ahead depends on the Task 1 gate. The bridge is unofficial and may
   need your Google account session.
3. **Speech/TTS:** out of v1 scope. It's a new `kind` with no contract change if it's wanted later.
