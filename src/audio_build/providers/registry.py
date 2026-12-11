"""Lazy provider registry: built-ins plus the `audio_build.providers` entry points."""

from __future__ import annotations

import importlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib import metadata
from typing import Any

from audio_build.errors import RegistryError, Unsupported
from audio_build.providers.base import Provider

ENTRY_POINT_GROUP = "audio_build.providers"

# id -> (module, class, extra). Add a provider only once it passes the contract suite.
BUILTINS: dict[str, tuple[str, str, str | None]] = {
    "fake": ("audio_build.providers.fake", "FakeProvider", None),
    "gemini-tts": ("audio_build.providers.gemini_tts", "GeminiTtsProvider", "speech"),
    "lyria": ("audio_build.providers.lyria", "LyriaProvider", "lyria"),
    "procedural": ("audio_build.providers.procedural", "ProceduralProvider", None),
}


@dataclass(frozen=True)
class _Registration:
    factory: Callable[[], Provider]
    source: str
    extra: str | None


class ProviderRegistry:
    def __init__(self) -> None:
        self._registrations: dict[str, _Registration] = {}
        self._instances: dict[str, Provider] = {}

    def register(
        self,
        provider_id: str,
        factory: Callable[[], Provider],
        *,
        source: str,
        extra: str | None = None,
    ) -> None:
        existing = self._registrations.get(provider_id)
        if existing is not None:
            raise RegistryError(
                f"Duplicate provider id {provider_id!r}: {existing.source} and {source}"
            )
        self._registrations[provider_id] = _Registration(factory, source, extra)

    def ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._registrations))

    def get(self, provider_id: str) -> Provider:
        """Load on first use, so a missing SDK never breaks startup (G2)."""
        if provider_id in self._instances:
            return self._instances[provider_id]
        registration = self._registrations.get(provider_id)
        if registration is None:
            raise Unsupported(
                f"Unknown provider {provider_id!r}", hint=f"Known: {', '.join(self.ids())}"
            )
        try:
            provider = registration.factory()
        except ImportError as exc:
            hint = (
                f"pip install 'audio-build[{registration.extra}]'"
                if registration.extra
                else f"Install the dependencies of {registration.source}"
            )
            raise Unsupported(
                f"Provider {provider_id!r} cannot be loaded: {exc}",
                hint=hint,
                provider=provider_id,
            ) from exc
        if provider.id != provider_id:
            raise RegistryError(
                f"{registration.source} registered as {provider_id!r} but is {provider.id!r}"
            )
        self._instances[provider_id] = provider
        return provider


def default_registry(entry_points: Iterable[Any] | None = None) -> ProviderRegistry:
    registry = ProviderRegistry()
    for provider_id, (module, name, extra) in BUILTINS.items():
        registry.register(provider_id, _builtin(module, name), source="builtin", extra=extra)
    if entry_points is None:
        entry_points = metadata.entry_points(group=ENTRY_POINT_GROUP)
    for entry in sorted(entry_points, key=lambda e: (e.name, e.value)):
        registry.register(entry.name, _plugin(entry), source=f"entry point {entry.value}")
    return registry


def _builtin(module: str, name: str) -> Callable[[], Provider]:
    def factory() -> Provider:
        provider: Provider = getattr(importlib.import_module(module), name)()
        return provider

    return factory


def _plugin(entry: Any) -> Callable[[], Provider]:
    def factory() -> Provider:
        provider: Provider = entry.load()()
        return provider

    return factory
