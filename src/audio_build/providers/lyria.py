"""Google Lyria through the Gemini API (verified 2026-12-10, see specs research.md)."""

from __future__ import annotations

import base64
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from typing import Any

from google import genai

from audio_build.core.images import load_image
from audio_build.core.post import tail
from audio_build.errors import (
    AudioBuildError,
    ContentFiltered,
    ProviderError,
    Unsupported,
    ValidationError,
)
from audio_build.models import (
    AudioFormat,
    AudioRequest,
    Capabilities,
    CostEstimate,
    Health,
    RawAudio,
)
from audio_build.providers.base import LiveSession, RunContext, error_for_status

KEY = "GEMINI_API_KEY"
SONG = "lyria-3.5"
CLIP = "lyria-3-clip-preview"
PRICE_USD = {SONG: 0.08, CLIP: 0.04}  # list price per request, read 2026-12-10
STINGER_S = (1.0, 15.0)
_DEFAULT_STINGER_S = 5.0
_MAX_IMAGES = 10
_FILTER_CODES = {"recitation", "prohibited_content"}
_FORMATS: dict[str, AudioFormat] = {"audio/wav": "wav", "audio/mpeg": "mp3"}


class LyriaProvider:
    id = "lyria"

    def __init__(self, *, transport: Any = None) -> None:
        self._transport = transport  # tests replace the network, not the SDK
        full = (SONG, CLIP)
        self._caps = Capabilities(
            kinds=frozenset({"song", "music", "ambience", "stinger"}),
            formats=frozenset({"wav", "mp3"}),
            models={"song": full, "music": full, "ambience": full, "stinger": (CLIP,)},
            duration_s={
                "song": (1.0, 600.0),
                "music": (1.0, 600.0),
                "ambience": (1.0, 600.0),
                "stinger": STINGER_S,
            },
            image_input=True,
            lyrics=True,
            seed=False,
            stems=False,
            realtime=False,
            offline=False,
            watermark="SynthID",
            license_ref="https://ai.google.dev/gemini-api/terms",
            auth="api_key",
        )

    def capabilities(self) -> Capabilities:
        return self._caps

    def validate(self, req: AudioRequest) -> None:
        spec = req.spec
        models = self._caps.models.get(spec.kind)
        if models is None:
            raise Unsupported(f"lyria has no {spec.kind} support", provider=self.id)
        if req.model is not None and req.model not in models:
            raise ValidationError(
                f"lyria cannot use model {req.model!r} for {spec.kind}",
                hint=f"Models: {', '.join(models)}",
                provider=self.id,
            )
        if spec.provider_opts:
            raise ValidationError(
                f"lyria takes no provider options: {', '.join(sorted(spec.provider_opts))}",
                provider=self.id,
            )
        if len(spec.images) > _MAX_IMAGES:
            raise ValidationError(f"lyria takes at most {_MAX_IMAGES} images", provider=self.id)
        low, high = STINGER_S
        if spec.kind == "stinger" and spec.duration_s and not low <= spec.duration_s <= high:
            raise ValidationError(
                f"A stinger must be {low:g} to {high:g} s", provider=self.id
            )

    def estimate(self, req: AudioRequest) -> CostEstimate:
        usd = PRICE_USD[self._model(req)] * req.spec.variations
        return CostEstimate(usd=usd, credits=None, basis="per_track")

    def generate(self, req: AudioRequest, ctx: RunContext) -> list[RawAudio]:
        self.validate(req)
        key = ctx.secrets.get(KEY, provider=self.id).reveal()
        client = genai.Client(api_key=key, vertexai=False, http_options=self._http_options())
        body = self._body(req)
        results: list[RawAudio] = []
        filtered: list[str] = []
        stopped: str | None = None
        blocked: ContentFiltered | None = None
        # One track per request. Once one is paid for, return it rather than lose it.
        for _ in range(req.spec.variations):
            try:
                response: Any = client.interactions.create(timeout=ctx.http_timeout_s, **body)
                item = self._parse(req, response)
            except Exception as exc:  # the SDK boundary
                error = self._error(exc, ctx)
                if isinstance(error, ContentFiltered):
                    blocked = error
                    filtered.append(error.message)
                    continue
                if not results:
                    raise error from None  # the SDK error may echo the key
                stopped = f"stopped after {len(results)}: {error.message}"
                break
            if item is not None:
                results.append(item)
        if not results:
            if blocked is not None:
                raise blocked from None
            return []
        if filtered or stopped:
            last = results[-1]
            meta = dict(last.provider_meta)
            if stopped:
                meta["note"] = "; ".join(filter(None, [meta.get("note"), stopped]))
            results[-1] = replace(last, filtered=tuple(filtered), provider_meta=meta)
        return results

    def health(self, ctx: RunContext) -> Health:
        if not ctx.secrets.has(KEY):
            return Health(ok=False, configured=False, reason=f"{KEY} is not set")
        return Health(ok=True, configured=True)

    def live(self, ctx: RunContext) -> AbstractAsyncContextManager[LiveSession]:
        raise Unsupported("lyria has no realtime support", provider=self.id)

    def _model(self, req: AudioRequest) -> str:
        return req.model or self._caps.models[req.spec.kind][0]

    def _http_options(self) -> Any:
        options: dict[str, Any] = {
            "api_version": "v1beta",  # Lyria is not on v1
            "retry_options": {"attempts": 1},  # an SDK retry could bill twice
        }
        if self._transport is not None:
            options["client_args"] = {"transport": self._transport}
        return options

    def _body(self, req: AudioRequest) -> dict[str, Any]:
        spec = req.spec
        parts = [spec.prompt]
        if spec.bpm:
            parts.append(f"Tempo: {spec.bpm} BPM.")
        if spec.key:
            parts.append(f"Key: {spec.key}.")
        instrumental = spec.instrumental
        if instrumental is None:
            instrumental = spec.kind != "song"
        if instrumental and not spec.lyrics:
            parts.append("Instrumental only, no vocals.")
        if spec.duration_s and spec.kind != "stinger":
            parts.append(f"About {spec.duration_s:g} seconds long.")
        if spec.lyrics:
            parts.append(f"Lyrics:\n{spec.lyrics}")
        text = "\n".join(parts)
        content: Any = text
        if spec.images:
            content = []
            for source in spec.images:
                mime, data = load_image(source)
                encoded = base64.b64encode(data).decode()
                content.append({"type": "image", "data": encoded, "mime_type": mime})
            content.append({"type": "text", "text": text})
        body: dict[str, Any] = {"model": self._model(req), "input": content, "store": False}
        # A stinger is cut from WAV, so the cut needs no decoder.
        if req.out.fmt == "wav" or spec.kind == "stinger":
            body["response_format"] = {"type": "audio", "mime_type": "audio/wav"}
        return body

    def _parse(self, req: AudioRequest, response: Any) -> RawAudio | None:
        audio = response.output_audio
        if audio is None or not audio.data:
            return None
        fmt = _FORMATS.get(audio.mime_type or "")
        if fmt is None:
            raise ProviderError(f"lyria returned {audio.mime_type!r}", provider=self.id)
        data = base64.b64decode(audio.data)
        spec = req.spec
        note = None
        if spec.kind == "stinger":
            seconds = spec.duration_s or _DEFAULT_STINGER_S
            data = tail(data, fmt, seconds, req.out.fmt)
            fmt = req.out.fmt
            note = f"stinger cut from the last {seconds:g} s of a lyria clip"
        elif spec.duration_s:
            note = "lyria treats the duration as a hint; the model chose the length"
        return RawAudio(
            data=data,
            fmt=fmt,
            sample_rate=None,
            channels=None,
            lyrics=_lyrics(response.output_text),
            provider_meta={"note": note} if note else {},
        )

    def _error(self, exc: Exception, ctx: RunContext) -> AudioBuildError:
        if isinstance(exc, AudioBuildError):
            return exc
        status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
        body = getattr(exc, "body", None)
        detail = body.get("error") if isinstance(body, dict) else None
        detail = detail if isinstance(detail, dict) else {}
        message = ctx.secrets.redact(str(detail.get("message") or exc))[:500]
        if status == 400 and detail.get("code") in _FILTER_CODES:
            return ContentFiltered(
                f"lyria blocked the request ({detail['code']}): {message}",
                hint="Reword the prompt; the filter also blocks some original ones",
                provider=self.id,
            )
        if isinstance(status, int):
            return error_for_status(status, message, provider=self.id, secrets=ctx.secrets)
        # A timeout or dropped connection may follow a billed generation: no automatic retry.
        return ProviderError(
            f"lyria request failed ({type(exc).__name__}): {message}",
            hint="It may still have been billed; check AI Studio before retrying",
            provider=self.id,
        )


def _lyrics(text: str | None) -> str | None:
    """`output_text` also carries markers like <instrumental> or [[A0]]; keep real words."""
    lines = [
        line
        for line in (text or "").splitlines()
        if not line.strip().startswith(("[[", "<instrumental"))
    ]
    return "\n".join(lines).strip() or None
