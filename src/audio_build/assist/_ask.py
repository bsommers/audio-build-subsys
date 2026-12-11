"""One structured question to a Gemini text model: JSON out, checked, retried once."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from audio_build.core.usage import UsageLedger
from audio_build.errors import ProviderError
from audio_build.models import CostEstimate
from audio_build.providers._gemini import KEY, make_client, map_error
from audio_build.providers.base import RunContext

MODEL = "gemini-3.8-flash"
PROVIDER = "assist"
# The text-model price was not read, so the cost is recorded as unknown, never as zero.
UNKNOWN = CostEstimate(usd=None, credits=None, basis="unknown")
_FREE = CostEstimate(usd=0.0, credits=None, basis="free")  # counts the call only


def ask_json(
    ctx: RunContext,
    *,
    input: Any,
    schema: dict[str, Any],
    check: Callable[[Any], Any],
    model: str = MODEL,
    ledger: UsageLedger | None = None,
    transport: Any = None,
) -> Any:
    """Return `check(parsed JSON)`; a malformed answer is asked for once more, then fails."""
    key = ctx.secrets.get(KEY, provider=PROVIDER).reveal()
    client = make_client(key, transport)
    problem = ""
    for _ in range(2):
        if ctx.budget is not None:
            ctx.budget.check_and_reserve(_FREE)
        try:
            response: Any = client.interactions.create(
                model=model,
                input=input,
                store=False,
                timeout=ctx.http_timeout_s,
                response_format={"type": "text", "mime_type": "application/json", "schema": schema},
            )
        except Exception as exc:  # the SDK boundary
            raise map_error(exc, ctx, provider=PROVIDER) from None
        if ledger is not None:
            ledger.record(PROVIDER, model, UNKNOWN)
        try:
            return check(json.loads(response.output_text or ""))
        except (ValueError, TypeError, KeyError) as exc:
            problem = str(exc)[:200]
    raise ProviderError(
        f"The assist model returned unusable JSON twice: {ctx.secrets.redact(problem)}",
        provider=PROVIDER,
    )
