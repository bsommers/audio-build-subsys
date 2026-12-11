"""Provider and LiveSession protocol definitions plus RunContext."""

from __future__ import annotations

import logging
import time
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from audio_build.errors import AudioBuildError, MissingCredential, ProviderError
from audio_build.models import (
    AudioRequest,
    Capabilities,
    CostEstimate,
    Filtered,
    Health,
    LiveConfig,
    PcmChunk,
    RawAudio,
    RetryPolicy,
    WeightedPrompt,
)
from audio_build.secrets import SecretSource


@runtime_checkable
class BudgetProtocol(Protocol):
    """Process- and build-wide spend and call counter."""

    def check_and_reserve(
        self, estimate: CostEstimate, *, max_cost_usd: float | None = None, calls: int = 1
    ) -> None: ...


@runtime_checkable
class LiveSession(Protocol):
    """Bidirectional streaming music session protocol."""

    async def set_prompts(self, p: Sequence[WeightedPrompt]) -> None: ...

    async def set_config(self, c: LiveConfig) -> None: ...

    async def play(self) -> None: ...

    async def pause(self) -> None: ...

    async def stop(self) -> None: ...

    async def reset_context(self) -> None: ...

    def events(self) -> AsyncIterator[PcmChunk | Filtered]: ...


@runtime_checkable
class Provider(Protocol):
    """Protocol every built-in and plugin audio provider implements."""

    id: str

    def capabilities(self) -> Capabilities: ...

    def validate(self, req: AudioRequest) -> None: ...

    def estimate(self, req: AudioRequest) -> CostEstimate: ...

    def generate(self, req: AudioRequest, ctx: RunContext) -> list[RawAudio]: ...

    def health(self, ctx: RunContext) -> Health: ...

    def live(self, ctx: RunContext) -> AbstractAsyncContextManager[LiveSession]: ...


@dataclass(frozen=True)
class RunContext:
    """Explicit runtime dependencies injected into providers and core pipelines."""

    secrets: SecretSource
    http_timeout_s: float = 120.0
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    budget: BudgetProtocol | None = None
    log: logging.Logger = field(default_factory=lambda: logging.getLogger("audio_build"))
    clock: Callable[[], float] = time.time
    sleep: Callable[[float], None] = time.sleep


def error_for_status(
    status: int, detail: str, *, provider: str, secrets: SecretSource
) -> AudioBuildError:
    """Map an upstream HTTP status to a typed error with secrets redacted (C4, C6)."""
    message = secrets.redact(f"{provider} returned HTTP {status}: {detail}")
    if status in (401, 403):
        return MissingCredential(message, provider=provider, hint="Check the key and its access")
    return ProviderError(message, provider=provider, retryable=status == 429 or status >= 500)
