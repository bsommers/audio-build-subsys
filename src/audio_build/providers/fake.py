"""Deterministic test double: integer square-wave tones, scriptable failures."""

from __future__ import annotations

import hashlib
import io
import struct
import wave
from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager

from audio_build.errors import ContentFiltered, Unsupported
from audio_build.models import (
    VALID_KINDS,
    AudioRequest,
    Capabilities,
    CostEstimate,
    Health,
    RawAudio,
)
from audio_build.providers.base import LiveSession, RunContext, error_for_status

SAMPLE_RATE = 22050


class FakeProvider:
    """`outcomes` are consumed one per generate call: "ok", "empty", "filtered" or an
    HTTP status. `secret_name` makes it require a credential, like a real provider.
    """

    id = "fake"

    def __init__(
        self, *, outcomes: Sequence[str | int] = (), secret_name: str | None = None
    ) -> None:
        self.calls = 0
        self._outcomes = list(outcomes)
        self._secret_name = secret_name
        kinds = frozenset(VALID_KINDS - {"live"})
        self._caps = Capabilities(
            kinds=kinds,  # type: ignore[arg-type]
            formats=frozenset({"wav"}),
            models={kind: ("fake-1",) for kind in kinds},  # type: ignore[misc]
            duration_s={kind: (0.1, 600.0) for kind in kinds},  # type: ignore[misc]
            image_input=True,
            lyrics=True,
            seed=True,
            stems=False,
            realtime=False,
            offline=True,
            watermark=None,
            license_ref="fake",
            auth="api_key" if secret_name else "none",
        )

    def capabilities(self) -> Capabilities:
        return self._caps

    def validate(self, req: AudioRequest) -> None:
        return None

    def estimate(self, req: AudioRequest) -> CostEstimate:
        return CostEstimate(usd=0.0, credits=None, basis="free")

    def generate(self, req: AudioRequest, ctx: RunContext) -> list[RawAudio]:
        secret = (
            ctx.secrets.get(self._secret_name, provider=self.id).reveal()
            if self._secret_name
            else None
        )
        self.calls += 1
        outcome = self._outcomes.pop(0) if self._outcomes else "ok"
        if isinstance(outcome, int):
            # Real upstreams sometimes echo the key back; the mapping must redact it.
            detail = f"simulated failure (key={secret})"
            raise error_for_status(outcome, detail, provider=self.id, secrets=ctx.secrets)
        if outcome == "filtered":
            raise ContentFiltered("Prompt was filtered (simulated)", provider=self.id)
        if outcome == "empty":
            return []
        return [self._tone(req, index) for index in range(req.spec.variations)]

    def _tone(self, req: AudioRequest, index: int) -> RawAudio:
        spec = req.spec
        seed = (spec.seed or 0) + index
        digest = hashlib.sha256(f"{spec.kind}\0{spec.prompt}\0{seed}".encode()).digest()
        half = 10 + digest[0] % 40
        amplitude = 4000 + int.from_bytes(digest[1:3], "big") % 8000
        period = struct.pack("<h", amplitude) * half + struct.pack("<h", -amplitude) * half
        size = round((spec.duration_s or 1.0) * SAMPLE_RATE) * 2
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            out.writeframes((period * (size // len(period) + 1))[:size])
        return RawAudio(
            data=buffer.getvalue(), fmt="wav", sample_rate=SAMPLE_RATE, channels=1, seed=seed
        )

    def health(self, ctx: RunContext) -> Health:
        if self._secret_name and not ctx.secrets.has(self._secret_name):
            return Health(ok=False, configured=False, reason=f"{self._secret_name} is not set")
        return Health(ok=True, configured=True)

    def live(self, ctx: RunContext) -> AbstractAsyncContextManager[LiveSession]:
        raise Unsupported("fake has no realtime support", provider=self.id)
