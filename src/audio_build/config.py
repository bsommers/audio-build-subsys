"""Configuration loader and Google-first routing defaults."""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import Any

from audio_build.errors import ValidationError
from audio_build.models import VALID_KINDS, Kind

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - Python < 3.11
    import tomli as tomllib


DEFAULT_CONFIG_PATH = Path("~/.config/audio-build/config.toml")

DEFAULT_ROUTING: Mapping[Kind, tuple[str, ...]] = MappingProxyType(
    {
        "song": ("lyria", "flow-music"),
        "music": ("lyria", "flow-music"),
        "stinger": ("lyria",),
        "live": ("lyria-live",),
        "ambience": ("lyria-live", "lyria"),
        "speech": ("gemini-tts",),
        "sfx": ("procedural",),
    }
)


@dataclass(frozen=True)
class AllowancesConfig:
    """Monthly Google AI Ultra allowance targets for usage tracking."""

    api_credits_usd: float = 100.0
    flow_credits: float | None = None

    def __post_init__(self) -> None:
        if isinstance(self.api_credits_usd, bool) or self.api_credits_usd < 0:
            raise ValidationError("api_credits_usd must be >= 0")
        if self.flow_credits is not None and (
            isinstance(self.flow_credits, bool) or self.flow_credits < 0
        ):
            raise ValidationError("flow_credits must be >= 0")


@dataclass(frozen=True)
class ProviderConfig:
    """Per-provider enablement and static options."""

    enabled: bool = True
    options: Mapping[str, Any] = field(default_factory=lambda: MappingProxyType({}))

    def __post_init__(self) -> None:
        object.__setattr__(self, "options", MappingProxyType(dict(self.options)))


@dataclass(frozen=True)
class AppConfig:
    """Application-level configuration."""

    routing: Mapping[Kind, tuple[str, ...]] = field(default_factory=lambda: DEFAULT_ROUTING)
    allowances: AllowancesConfig = field(default_factory=AllowancesConfig)
    providers: Mapping[str, ProviderConfig] = field(
        default_factory=lambda: MappingProxyType(
            {
                "lyria": ProviderConfig(enabled=True),
                "lyria-live": ProviderConfig(enabled=True),
                "flow-music": ProviderConfig(enabled=False),
                "gemini-tts": ProviderConfig(enabled=True),
                "lyria-vertex": ProviderConfig(enabled=True),
                "procedural": ProviderConfig(enabled=True),
                "fake": ProviderConfig(enabled=True),
            }
        )
    )
    max_calls: int = 50
    lyria_live_api_version: str = "v1beta"

    def __post_init__(self) -> None:
        if isinstance(self.max_calls, bool) or self.max_calls < 1:
            raise ValidationError(f"max_calls must be a positive integer, got {self.max_calls!r}")
        object.__setattr__(self, "routing", MappingProxyType(dict(self.routing)))
        object.__setattr__(self, "providers", MappingProxyType(dict(self.providers)))


def load_config(
    path: Path | None = None,
    *,
    env: Mapping[str, str] | None = None,
) -> AppConfig:
    """Load AppConfig from config.toml (if present) and environment overrides."""
    effective_env = env if env is not None else os.environ
    effective_path = (path if path is not None else DEFAULT_CONFIG_PATH).expanduser()

    raw: dict[str, Any] = {}
    if effective_path.exists():
        raw = tomllib.loads(effective_path.read_text(encoding="utf-8"))

    routing: dict[Kind, tuple[str, ...]] = dict(DEFAULT_ROUTING)
    raw_routing = raw.get("routing", {})
    if not isinstance(raw_routing, Mapping):
        raise ValidationError("[routing] in config must be a table")
    for k, v in raw_routing.items():
        if k not in VALID_KINDS:
            raise ValidationError(f"Unknown kind in [routing]: {k!r}")
        if not isinstance(v, list) or not all(isinstance(item, str) and item for item in v):
            raise ValidationError(f"routing.{k} must be a list of provider ids")
        routing[k] = tuple(v)

    raw_allowances = raw.get("allowances", {})
    if not isinstance(raw_allowances, Mapping):
        raise ValidationError("[allowances] in config must be a table")
    allowances = AllowancesConfig(
        api_credits_usd=float(raw_allowances.get("api_credits_usd", 100.0)),
        flow_credits=(
            float(raw_allowances["flow_credits"])
            if raw_allowances.get("flow_credits") is not None
            else None
        ),
    )

    providers: dict[str, ProviderConfig] = {
        "lyria": ProviderConfig(enabled=True),
        "lyria-live": ProviderConfig(enabled=True),
        "flow-music": ProviderConfig(enabled=False),
        "gemini-tts": ProviderConfig(enabled=True),
        "lyria-vertex": ProviderConfig(enabled=True),
        "procedural": ProviderConfig(enabled=True),
        "fake": ProviderConfig(enabled=True),
    }
    raw_providers = raw.get("providers", {})
    if not isinstance(raw_providers, Mapping):
        raise ValidationError("[providers] in config must be a table")
    for pid, pdata in raw_providers.items():
        if not isinstance(pdata, Mapping):
            raise ValidationError(f"[providers.{pid}] must be a table")
        default_enabled = pid != "flow-music"
        enabled = bool(pdata.get("enabled", default_enabled))
        opts = {k: v for k, v in pdata.items() if k != "enabled"}
        providers[str(pid)] = ProviderConfig(enabled=enabled, options=opts)

    max_calls = int(raw.get("max_calls", 50))
    if "AUDIO_BUILD_MAX_CALLS" in effective_env:
        raw_max = effective_env["AUDIO_BUILD_MAX_CALLS"]
        try:
            max_calls = int(raw_max)
        except ValueError as exc:
            raise ValidationError(
                f"AUDIO_BUILD_MAX_CALLS must be an integer, got {raw_max!r}"
            ) from exc

    lyria_live_api_version = str(raw.get("lyria_live_api_version", "v1beta"))
    return AppConfig(
        routing=routing,
        allowances=allowances,
        providers=providers,
        max_calls=max_calls,
        lyria_live_api_version=lyria_live_api_version,
    )
