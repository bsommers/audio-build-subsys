"""Choose a provider for a request. Never falls back past an explicit choice (D7)."""

from __future__ import annotations

from dataclasses import dataclass

from audio_build.config import DEFAULT_ROUTING, AppConfig
from audio_build.errors import MissingCredential, Unsupported, ValidationError
from audio_build.models import AudioRequest, Capabilities, Health, ProviderInfo
from audio_build.providers.base import Provider, RunContext
from audio_build.providers.registry import ProviderRegistry


@dataclass(frozen=True)
class Route:
    provider: Provider
    reason: str  # recorded in the result's warnings


def route(
    req: AudioRequest, registry: ProviderRegistry, config: AppConfig, ctx: RunContext
) -> Route:
    if req.provider is not None:
        return _explicit(req, req.provider, registry, config)

    kind = req.spec.kind
    candidates = dict.fromkeys((*config.routing.get(kind, ()), *DEFAULT_ROUTING.get(kind, ())))
    skipped: list[str] = []
    hints: list[str] = []
    unconfigured: str | None = None
    for provider_id in candidates:
        if not _enabled(config, provider_id):
            skipped.append(f"{provider_id}: disabled")
            continue
        try:
            provider = registry.get(provider_id)
            gap = _gap(req, provider.capabilities())
            if gap:
                skipped.append(f"{provider_id}: no {gap}")
                continue
            health = provider.health(ctx)
            if not health.ok or not health.configured:
                skipped.append(f"{provider_id}: {health.reason or 'unhealthy'}")
                if not health.configured:
                    unconfigured = unconfigured or health.reason
                continue
            provider.validate(req)
        except (Unsupported, ValidationError) as exc:
            skipped.append(f"{provider_id}: {exc.message}")
            if exc.hint:
                hints.append(exc.hint)
            continue
        reason = f"routed to {provider_id} for {kind}"
        if skipped:
            reason += f" (skipped {'; '.join(skipped)})"
        return Route(provider, reason)

    message = f"No usable provider for {kind}: {'; '.join(skipped) or 'none is configured'}"
    if unconfigured:
        raise MissingCredential(message, hint=unconfigured)
    raise Unsupported(message, hint="; ".join(hints) or None)


def _explicit(
    req: AudioRequest, provider_id: str, registry: ProviderRegistry, config: AppConfig
) -> Route:
    if not _enabled(config, provider_id):
        raise Unsupported(
            f"Provider {provider_id!r} is disabled",
            hint=f"Set enabled = true under [providers.{provider_id}]",
            provider=provider_id,
        )
    provider = registry.get(provider_id)
    gap = _gap(req, provider.capabilities())
    if gap:
        capable = [i.id for i in _loadable(registry) if not _gap(req, i.capabilities())]
        raise Unsupported(
            f"Provider {provider_id!r} has no {gap}",
            hint=f"Providers that can: {', '.join(capable) or 'none'}",
            provider=provider_id,
        )
    provider.validate(req)
    return Route(provider, f"{provider_id} was requested")


def _gap(req: AudioRequest, caps: Capabilities) -> str | None:
    """What the request needs that `caps` lacks; nothing is silently dropped."""
    spec = req.spec
    if spec.kind not in caps.kinds:
        return f"{spec.kind} support"
    if spec.images and not caps.image_input:
        return "image input"
    if spec.lyrics is not None and not caps.lyrics:
        return "lyrics support"
    if spec.seed is not None and not caps.seed:
        return "seed support"
    return None


def _enabled(config: AppConfig, provider_id: str) -> bool:
    settings = config.providers.get(provider_id)
    return settings is None or settings.enabled


def _loadable(registry: ProviderRegistry) -> list[Provider]:
    loaded = []
    for provider_id in registry.ids():
        try:
            loaded.append(registry.get(provider_id))
        except Unsupported:
            continue
    return loaded


def provider_infos(
    registry: ProviderRegistry, config: AppConfig, ctx: RunContext
) -> list[ProviderInfo]:
    """Every registered provider with its health; unloadable ones are reported, not hidden."""
    infos = []
    for provider_id in registry.ids():
        try:
            provider = registry.get(provider_id)
            caps, health = provider.capabilities(), provider.health(ctx)
        except Unsupported as exc:
            caps = _NO_CAPABILITIES
            reason = f"{exc.message}. {exc.hint}" if exc.hint else exc.message
            health = Health(ok=False, configured=False, reason=reason)
        infos.append(ProviderInfo(provider_id, caps, health, _enabled(config, provider_id)))
    return infos


_NO_CAPABILITIES = Capabilities(
    kinds=frozenset(),
    formats=frozenset(),
    models={},
    duration_s={},
    image_input=False,
    lyrics=False,
    seed=False,
    stems=False,
    realtime=False,
    offline=False,
    watermark=None,
    license_ref="",
    auth="none",
)
