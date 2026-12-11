"""Core domain models and validation contracts for audio_build."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any, Literal

from audio_build.errors import ValidationError

Kind = Literal["song", "music", "stinger", "sfx", "ambience", "speech", "live"]
AudioFormat = Literal["wav", "mp3", "ogg", "flac"]
AuthKind = Literal["none", "api_key", "adc"]
CostBasis = Literal["per_track", "per_second", "per_token", "free", "unknown"]
MusicGenerationMode = Literal["QUALITY", "DIVERSITY", "VOCALIZATION"]

VALID_KINDS: frozenset[str] = frozenset(
    {"song", "music", "stinger", "sfx", "ambience", "speech", "live"}
)
VALID_FORMATS: frozenset[str] = frozenset({"wav", "mp3", "ogg", "flac"})
VALID_AUTH_KINDS: frozenset[str] = frozenset({"none", "api_key", "adc"})
VALID_COST_BASES: frozenset[str] = frozenset(
    {"per_track", "per_second", "per_token", "free", "unknown"}
)
VALID_MUSIC_MODES: frozenset[str] = frozenset({"QUALITY", "DIVERSITY", "VOCALIZATION"})


def _check_int(
    value: Any,
    name: str,
    *,
    min_val: int,
    max_val: int,
) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValidationError(f"{name} must be an integer between {min_val} and {max_val}")
    if value < min_val or value > max_val:
        raise ValidationError(f"{name} must be between {min_val} and {max_val}, got {value}")
    return value


def _check_float(
    value: Any,
    name: str,
    *,
    min_val: float | None = None,
    max_val: float | None = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValidationError(f"{name} must be a finite number")
    num = float(value)
    if not math.isfinite(num):
        raise ValidationError(f"{name} must be finite")
    if min_val is not None and num < min_val:
        raise ValidationError(f"{name} must be >= {min_val}, got {num}")
    if max_val is not None and num > max_val:
        raise ValidationError(f"{name} must be <= {max_val}, got {num}")
    return num


def _check_non_blank_str(
    value: Any,
    name: str,
    *,
    min_len: int = 1,
    max_len: int | None = None,
) -> str:
    if not isinstance(value, str):
        raise ValidationError(f"{name} must be a string")
    if len(value) < min_len or value.strip() == "":
        raise ValidationError(f"{name} must be non-empty")
    if max_len is not None and len(value) > max_len:
        raise ValidationError(f"{name} length must be <= {max_len}, got {len(value)}")
    return value


@dataclass(frozen=True)
class AudioSpec:
    """Provider-neutral specification of requested audio."""

    kind: Kind
    prompt: str
    duration_s: float | None = None
    lyrics: str | None = None
    voice: str | None = None
    script: str | None = None
    draft: bool = False
    review: bool = False
    instrumental: bool | None = None
    bpm: int | None = None
    key: str | None = None
    loopable: bool = False
    seed: int | None = None
    images: tuple[str, ...] = ()
    variations: int = 1
    provider_opts: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if self.kind not in VALID_KINDS:
            raise ValidationError(f"Unsupported kind: {self.kind!r}")
        _check_non_blank_str(self.prompt, "prompt", min_len=1, max_len=4000)
        if self.duration_s is not None:
            object.__setattr__(
                self,
                "duration_s",
                _check_float(self.duration_s, "duration_s", min_val=0.1, max_val=600.0),
            )
        if self.lyrics is not None:
            if self.kind != "song":
                raise ValidationError("lyrics is only valid when kind == 'song'")
            _check_non_blank_str(self.lyrics, "lyrics", min_len=1, max_len=10000)
        if self.voice is not None:
            if self.kind != "speech":
                raise ValidationError("voice is only valid when kind == 'speech'")
            _check_non_blank_str(self.voice, "voice", min_len=1, max_len=128)
        if self.script is not None:
            if self.kind != "speech":
                raise ValidationError("script is only valid when kind == 'speech'")
            _check_non_blank_str(self.script, "script", min_len=1, max_len=10000)
        if not isinstance(self.draft, bool):
            raise ValidationError("draft must be a bool")
        if not isinstance(self.review, bool):
            raise ValidationError("review must be a bool")
        if self.instrumental is not None and not isinstance(self.instrumental, bool):
            raise ValidationError("instrumental must be a bool or None")
        if self.bpm is not None:
            _check_int(self.bpm, "bpm", min_val=40, max_val=240)
        if self.key is not None:
            _check_non_blank_str(self.key, "key", min_len=1, max_len=64)
        if not isinstance(self.loopable, bool):
            raise ValidationError("loopable must be a bool")
        if self.seed is not None:
            _check_int(self.seed, "seed", min_val=0, max_val=2147483647)

        if not isinstance(self.images, tuple):
            object.__setattr__(self, "images", tuple(self.images))
        if len(self.images) > 10:
            raise ValidationError(f"images count must be <= 10, got {len(self.images)}")
        for idx, img in enumerate(self.images):
            _check_non_blank_str(img, f"images[{idx}]", min_len=1, max_len=1024)

        _check_int(self.variations, "variations", min_val=1, max_val=4)

        if not isinstance(self.provider_opts, Mapping):
            raise ValidationError("provider_opts must be a mapping")
        object.__setattr__(self, "provider_opts", MappingProxyType(dict(self.provider_opts)))

    def to_dict(self) -> dict[str, Any]:
        """Serialize AudioSpec to a JSON-compatible dictionary."""
        return {
            "kind": self.kind,
            "prompt": self.prompt,
            "duration_s": self.duration_s,
            "lyrics": self.lyrics,
            "voice": self.voice,
            "script": self.script,
            "draft": self.draft,
            "review": self.review,
            "instrumental": self.instrumental,
            "bpm": self.bpm,
            "key": self.key,
            "loopable": self.loopable,
            "seed": self.seed,
            "images": list(self.images),
            "variations": self.variations,
            "provider_opts": dict(self.provider_opts),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> AudioSpec:
        """Construct and validate an AudioSpec from a dictionary."""
        return cls(
            kind=data["kind"],
            prompt=data["prompt"],
            duration_s=data.get("duration_s"),
            lyrics=data.get("lyrics"),
            voice=data.get("voice"),
            script=data.get("script"),
            draft=data.get("draft", False),
            review=data.get("review", False),
            instrumental=data.get("instrumental"),
            bpm=data.get("bpm"),
            key=data.get("key"),
            loopable=data.get("loopable", False),
            seed=data.get("seed"),
            images=tuple(data.get("images") or ()),
            variations=data.get("variations", 1),
            provider_opts=data.get("provider_opts") or {},
        )


@dataclass(frozen=True)
class OutputSpec:
    """Output file path and post-processing requirements."""

    path: str
    fmt: AudioFormat = "wav"
    sample_rate: int | None = None
    channels: Literal[1, 2] | None = None
    loudness_lufs: float | None = None
    peak_dbtp: float = -1.0
    trim_silence: bool = False
    overwrite: bool = False

    def __post_init__(self) -> None:
        _check_non_blank_str(self.path, "path", min_len=1, max_len=1024)
        if "\x00" in self.path:
            raise ValidationError("path must not contain NUL bytes")
        if self.fmt not in VALID_FORMATS:
            raise ValidationError(f"Unsupported format: {self.fmt!r}")
        if self.sample_rate is not None:
            _check_int(self.sample_rate, "sample_rate", min_val=8000, max_val=192000)
        if self.channels is not None:
            _check_int(self.channels, "channels", min_val=1, max_val=2)
        if self.loudness_lufs is not None:
            object.__setattr__(
                self,
                "loudness_lufs",
                _check_float(self.loudness_lufs, "loudness_lufs", min_val=-70.0, max_val=-1.0),
            )
        object.__setattr__(
            self,
            "peak_dbtp",
            _check_float(self.peak_dbtp, "peak_dbtp", min_val=-20.0, max_val=0.0),
        )
        if not isinstance(self.trim_silence, bool):
            raise ValidationError("trim_silence must be a bool")
        if not isinstance(self.overwrite, bool):
            raise ValidationError("overwrite must be a bool")


@dataclass(frozen=True)
class AudioRequest:
    """Top-level generation request passed to core.generate."""

    spec: AudioSpec
    out: OutputSpec
    provider: str | None = None
    model: str | None = None
    max_cost_usd: float | None = None

    def __post_init__(self) -> None:
        if self.provider is not None:
            _check_non_blank_str(self.provider, "provider", min_len=1, max_len=64)
        if self.model is not None:
            _check_non_blank_str(self.model, "model", min_len=1, max_len=128)
        if self.max_cost_usd is not None:
            object.__setattr__(
                self,
                "max_cost_usd",
                _check_float(self.max_cost_usd, "max_cost_usd", min_val=0.0),
            )


@dataclass(frozen=True)
class Capabilities:
    """Static capability declaration returned by Provider.capabilities()."""

    kinds: frozenset[Kind]
    formats: frozenset[AudioFormat]
    models: Mapping[Kind, tuple[str, ...]]
    duration_s: Mapping[Kind, tuple[float, float]]
    image_input: bool
    lyrics: bool
    seed: bool
    stems: bool
    realtime: bool
    offline: bool
    watermark: str | None
    license_ref: str
    auth: AuthKind

    def __post_init__(self) -> None:
        if self.auth not in VALID_AUTH_KINDS:
            raise ValidationError(f"Invalid auth kind: {self.auth!r}")
        object.__setattr__(self, "models", MappingProxyType(dict(self.models)))
        object.__setattr__(self, "duration_s", MappingProxyType(dict(self.duration_s)))


@dataclass(frozen=True)
class CostEstimate:
    """Estimated cost of an operation; None means unknown (never coerced to 0)."""

    usd: float | None
    credits: float | None
    basis: CostBasis

    def __post_init__(self) -> None:
        if self.basis not in VALID_COST_BASES:
            raise ValidationError(f"Invalid cost basis: {self.basis!r}")
        if self.usd is not None:
            object.__setattr__(self, "usd", _check_float(self.usd, "usd", min_val=0.0))
        if self.credits is not None:
            object.__setattr__(
                self, "credits", _check_float(self.credits, "credits", min_val=0.0)
            )

    def to_json(self) -> dict[str, Any]:
        return {
            "usd": self.usd,
            "credits": self.credits,
            "basis": self.basis,
        }


@dataclass(frozen=True)
class RawAudio:
    """Unprocessed audio payload returned by a provider."""

    data: bytes
    fmt: AudioFormat
    sample_rate: int | None
    channels: int | None
    lyrics: str | None = None
    seed: int | None = None
    filtered: tuple[str, ...] = ()
    provider_meta: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        if self.fmt not in VALID_FORMATS:
            raise ValidationError(f"Invalid audio format: {self.fmt!r}")
        object.__setattr__(self, "provider_meta", MappingProxyType(dict(self.provider_meta)))


@dataclass(frozen=True)
class Provenance:
    """Full provenance record attached to every generated audio artifact."""

    provider: str
    model: str
    kind: Kind | None  # None: a processed file of unknown origin
    prompt: str | None
    lyrics: str | None
    seed: int | None
    request_sha256: str
    created_at: str
    cost: CostEstimate
    watermark: str | None
    license_ref: str
    tool_version: str
    post_chain: tuple[str, ...]

    def to_json(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "kind": self.kind,
            "prompt": self.prompt,
            "lyrics": self.lyrics,
            "seed": self.seed,
            "request_sha256": self.request_sha256,
            "created_at": self.created_at,
            "cost": self.cost.to_json(),
            "watermark": self.watermark,
            "license_ref": self.license_ref,
            "tool_version": self.tool_version,
            "post_chain": list(self.post_chain),
        }


@dataclass(frozen=True)
class AudioResult:
    """Measured result and provenance for an audio file on disk."""

    path: Path
    fmt: AudioFormat
    duration_s: float
    sample_rate: int
    channels: int
    peak_dbfs: float | None
    loudness_lufs: float | None
    clipped: bool
    provenance: Provenance
    sidecar: Path
    warnings: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        """Return a stable schema-v1 dictionary."""
        return {
            "schema": 1,
            "path": str(self.path),
            "fmt": self.fmt,
            "duration_s": self.duration_s,
            "sample_rate": self.sample_rate,
            "channels": self.channels,
            "peak_dbfs": self.peak_dbfs,
            "loudness_lufs": self.loudness_lufs,
            "clipped": self.clipped,
            "provenance": self.provenance.to_json(),
            "sidecar": str(self.sidecar),
            "warnings": list(self.warnings),
        }

    def to_json_str(self) -> str:
        """Serialize to deterministic key-sorted JSON."""
        return json.dumps(self.to_json(), sort_keys=True, indent=2) + "\n"


@dataclass(frozen=True)
class WeightedPrompt:
    """Weighted steering prompt for realtime music sessions."""

    text: str
    weight: float = 1.0

    def __post_init__(self) -> None:
        _check_non_blank_str(self.text, "text", min_len=1, max_len=1000)
        w = _check_float(self.weight, "weight", min_val=-10.0, max_val=10.0)
        if w == 0.0:
            raise ValidationError("weight must not be 0.0")
        object.__setattr__(self, "weight", w)


@dataclass(frozen=True)
class LiveConfig:
    """Full-replace configuration for realtime music sessions (§1.3 ranges)."""

    bpm: int | None = None
    density: float | None = None
    brightness: float | None = None
    guidance: float | None = None
    temperature: float | None = None
    top_k: int | None = None
    seed: int | None = None
    scale: str | None = None
    mute_bass: bool = False
    mute_drums: bool = False
    only_bass_and_drums: bool = False
    music_generation_mode: MusicGenerationMode | None = None

    def __post_init__(self) -> None:
        if self.bpm is not None:
            _check_int(self.bpm, "bpm", min_val=60, max_val=200)
        if self.density is not None:
            object.__setattr__(
                self, "density", _check_float(self.density, "density", min_val=0.0, max_val=1.0)
            )
        if self.brightness is not None:
            object.__setattr__(
                self,
                "brightness",
                _check_float(self.brightness, "brightness", min_val=0.0, max_val=1.0),
            )
        if self.guidance is not None:
            object.__setattr__(
                self, "guidance", _check_float(self.guidance, "guidance", min_val=0.0, max_val=6.0)
            )
        if self.temperature is not None:
            object.__setattr__(
                self,
                "temperature",
                _check_float(self.temperature, "temperature", min_val=0.0, max_val=3.0),
            )
        if self.top_k is not None:
            _check_int(self.top_k, "top_k", min_val=1, max_val=1000)
        if self.seed is not None:
            _check_int(self.seed, "seed", min_val=0, max_val=2147483647)
        if self.scale is not None:
            _check_non_blank_str(self.scale, "scale", min_len=1, max_len=64)
        if self.music_generation_mode is not None and (
            self.music_generation_mode not in VALID_MUSIC_MODES
        ):
            raise ValidationError(
                f"Invalid music_generation_mode: {self.music_generation_mode!r}"
            )


@dataclass(frozen=True)
class LiveRequest:
    """Request to stream and optionally record a realtime session."""

    prompts: tuple[WeightedPrompt, ...]
    config: LiveConfig = field(default_factory=LiveConfig)
    out: OutputSpec | None = None
    seconds: float = 60.0
    provider: str | None = None
    stall_timeout_s: float = 15.0

    def __post_init__(self) -> None:
        if not self.prompts:
            raise ValidationError("prompts must not be empty")
        object.__setattr__(
            self, "seconds", _check_float(self.seconds, "seconds", min_val=0.1, max_val=3600.0)
        )
        object.__setattr__(
            self,
            "stall_timeout_s",
            _check_float(self.stall_timeout_s, "stall_timeout_s", min_val=0.1, max_val=300.0),
        )


@dataclass(frozen=True)
class PcmChunk:
    """Decoded PCM audio chunk emitted by a LiveSession."""

    data: bytes
    sample_rate: int
    channels: int


@dataclass(frozen=True)
class Filtered:
    """Content-filter notification emitted during a LiveSession."""

    reason: str
    prompt: str | None = None


@dataclass(frozen=True)
class Health:
    """Non-billable health and configuration status of a provider."""

    ok: bool
    configured: bool
    reason: str | None = None


@dataclass(frozen=True)
class ProviderInfo:
    """Summary returned by core.providers()."""

    id: str
    capabilities: Capabilities
    health: Health
    enabled: bool = True


@dataclass(frozen=True)
class RetryPolicy:
    """Bounded retry policy for retryable ProviderError failures."""

    max_attempts: int = 3
    base_delay_s: float = 1.0
    backoff_factor: float = 2.0

    def __post_init__(self) -> None:
        _check_int(self.max_attempts, "max_attempts", min_val=1, max_val=10)
        object.__setattr__(
            self,
            "base_delay_s",
            _check_float(self.base_delay_s, "base_delay_s", min_val=0.0, max_val=60.0),
        )
        object.__setattr__(
            self,
            "backoff_factor",
            _check_float(self.backoff_factor, "backoff_factor", min_val=1.0, max_val=10.0),
        )


@dataclass(frozen=True)
class BuildAssetPlan:
    """Planned build action for one manifest asset."""

    id: str
    action: Literal["generate", "skip"]
    reason: str
    provider: str
    model: str
    estimate: CostEstimate
    outputs: tuple[Path, ...]


@dataclass(frozen=True)
class BuildPlan:
    """Plan computed by core.plan() prior to running generation."""

    manifest: Path
    output_root: Path
    assets: tuple[BuildAssetPlan, ...]
    total_known_usd: float
    has_unknown_costs: bool
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class BuildAssetResult:
    """Outcome of executing a single asset in core.build()."""

    id: str
    status: Literal["generated", "skipped", "failed"]
    results: tuple[AudioResult, ...] = ()
    error: dict[str, Any] | None = None


@dataclass(frozen=True)
class BuildReport:
    """Summary returned by core.build()."""

    schema: int
    manifest: Path
    output_root: Path
    assets: tuple[BuildAssetResult, ...]
    generated_count: int
    skipped_count: int
    failed_count: int
    total_usd: float
    warnings: tuple[str, ...] = ()

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "manifest": str(self.manifest),
            "output_root": str(self.output_root),
            "assets": [
                {
                    "id": a.id,
                    "status": a.status,
                    "results": [r.to_json() for r in a.results],
                    "error": a.error,
                }
                for a in self.assets
            ],
            "generated_count": self.generated_count,
            "skipped_count": self.skipped_count,
            "failed_count": self.failed_count,
            "total_usd": self.total_usd,
            "warnings": list(self.warnings),
        }
