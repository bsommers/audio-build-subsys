"""What the Gemini-API providers and assist helpers share: the client and error mapping."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

from audio_build.errors import AudioBuildError, ContentFiltered, ProviderError
from audio_build.providers.base import RunContext, error_for_status

if TYPE_CHECKING:
    from google import genai

KEY = "GEMINI_API_KEY"
FILTER_CODES = frozenset({"recitation", "prohibited_content"})


def make_client(key: str, transport: Any = None) -> genai.Client:
    """Lyria and TTS need `v1beta`; one try, because an SDK retry could bill twice."""
    from google import genai  # imported here so the package loads without the extra

    options: dict[str, Any] = {"api_version": "v1beta", "retry_options": {"attempts": 1}}
    if transport is not None:
        options["client_args"] = {"transport": transport}  # tests replace the network
    return genai.Client(api_key=key, vertexai=False, http_options=cast(Any, options))


def map_error(exc: Exception, ctx: RunContext, *, provider: str) -> AudioBuildError:
    """A typed error for anything the SDK raised, with the key removed."""
    if isinstance(exc, AudioBuildError):
        return exc
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    body = getattr(exc, "body", None)
    detail = body.get("error") if isinstance(body, dict) else None
    detail = detail if isinstance(detail, dict) else {}
    message = ctx.secrets.redact(str(detail.get("message") or exc))[:500]
    if status == 400 and detail.get("code") in FILTER_CODES:
        blocked = ContentFiltered(
            f"{provider} blocked the request ({detail['code']}): {message}",
            hint="Reword the prompt; the filter also blocks some original ones",
            provider=provider,
        )
        blocked.may_bill = False
        return blocked
    if isinstance(status, int):
        return error_for_status(status, message, provider=provider, secrets=ctx.secrets)
    # A timeout or dropped connection may follow a billed call: no automatic retry.
    return ProviderError(
        f"{provider} request failed ({type(exc).__name__}): {message}",
        hint="It may still have been billed; check AI Studio before retrying",
        provider=provider,
    )


def sung_words(text: str | None) -> str | None:
    """Lyria's text also carries markers like <instrumental> or [[A0]]; keep real words."""
    lines = [
        line
        for line in (text or "").splitlines()
        if not line.strip().startswith(("[[", "<instrumental"))
    ]
    return "\n".join(lines).strip() or None
