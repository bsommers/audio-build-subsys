"""Gemini text-to-speech through the Gemini API (verified 2026-12-10, see specs research.md)."""

from __future__ import annotations

import base64
import re
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from typing import Any

from audio_build.errors import ContentFiltered, ProviderError, Unsupported, ValidationError
from audio_build.models import (
    AudioRequest,
    Capabilities,
    CostEstimate,
    Health,
    RawAudio,
)
from audio_build.providers._gemini import KEY, make_client, map_error
from audio_build.providers.base import LiveSession, RunContext

FLASH = "gemini-3.8-flash-tts"
LITE = "gemini-3.8-flash-lite-tts"
# List prices per 1M tokens, read 2026-12-10. The audio price doubles on 2027-01-01, so the
# doubled figure is used: an estimate that is too high is safe, and the amounts are tiny.
PRICE_TEXT_IN = 0.50
PRICE_AUDIO_OUT = {FLASH: 18.0, LITE: 12.0}
TOKENS_PER_AUDIO_S = 25
CHARS_PER_S = 12  # a slow reading pace, so the estimate errs high
DEFAULT_VOICE = "Kore"
_MAX_SPEAKERS = 2
_SPEAKER_LINE = re.compile(r"^([^:\n]{1,40}):\s*(\S.*)$")


class GeminiTtsProvider:
    id = "gemini-tts"

    def __init__(self, *, transport: Any = None) -> None:
        self._transport = transport  # tests replace the network, not the SDK
        self._caps = Capabilities(
            kinds=frozenset({"speech"}),
            formats=frozenset({"wav"}),
            models={"speech": (FLASH, LITE)},
            duration_s={"speech": (0.5, 600.0)},
            image_input=False,
            lyrics=False,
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
        if spec.kind != "speech":
            raise Unsupported(f"gemini-tts has no {spec.kind} support", provider=self.id)
        models = self._caps.models["speech"]
        if req.model is not None and req.model not in models:
            raise ValidationError(
                f"gemini-tts cannot use model {req.model!r}",
                hint=f"Models: {', '.join(models)}",
                provider=self.id,
            )
        if spec.images:
            raise Unsupported("gemini-tts takes no images", provider=self.id)
        extra = set(spec.provider_opts) - {"speakers"}
        if extra:
            raise ValidationError(
                f"gemini-tts takes no provider option {', '.join(sorted(extra))}",
                hint="The only option is speakers: {name: voice}",
                provider=self.id,
            )
        speakers = self._speakers(req)
        if speakers:
            if spec.voice is not None:
                raise ValidationError(
                    "Give either voice or speakers, not both", provider=self.id
                )
            self._turns(req, speakers)

    def estimate(self, req: AudioRequest) -> CostEstimate:
        model = self._model(req)
        text = self._text(req)
        seconds = max(1.0, len(text) / CHARS_PER_S)
        tokens_in = len(text) / 3 + 10
        per_track = (
            tokens_in * PRICE_TEXT_IN + seconds * TOKENS_PER_AUDIO_S * PRICE_AUDIO_OUT[model]
        ) / 1e6
        return CostEstimate(usd=per_track * req.spec.variations, credits=None, basis="per_second")

    def generate(self, req: AudioRequest, ctx: RunContext) -> list[RawAudio]:
        self.validate(req)
        key = ctx.secrets.get(KEY, provider=self.id).reveal()
        client = make_client(key, self._transport)
        body = self._body(req)
        results: list[RawAudio] = []
        filtered: list[str] = []
        stopped: str | None = None
        blocked: ContentFiltered | None = None
        for _ in range(req.spec.variations):
            try:
                response: Any = client.interactions.create(timeout=ctx.http_timeout_s, **body)
                item = self._parse(response)
            except Exception as exc:  # the SDK boundary
                error = map_error(exc, ctx, provider=self.id)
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
                meta["note"] = stopped
            results[-1] = replace(last, filtered=tuple(filtered), provider_meta=meta)
        return results

    def health(self, ctx: RunContext) -> Health:
        if not ctx.secrets.has(KEY):
            return Health(ok=False, configured=False, reason=f"{KEY} is not set")
        return Health(ok=True, configured=True)

    def live(self, ctx: RunContext) -> AbstractAsyncContextManager[LiveSession]:
        raise Unsupported("gemini-tts has no realtime support", provider=self.id)

    def _model(self, req: AudioRequest) -> str:
        return req.model or FLASH

    @staticmethod
    def _speakers(req: AudioRequest) -> dict[str, str]:
        raw = req.spec.provider_opts.get("speakers") or {}
        if not isinstance(raw, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and k and v for k, v in raw.items()
        ):
            raise ValidationError("speakers must map each speaker name to a voice name")
        if raw and len(raw) != _MAX_SPEAKERS:
            raise ValidationError(
                f"speakers needs exactly {_MAX_SPEAKERS} names", provider="gemini-tts"
            )
        return dict(raw)

    @staticmethod
    def _text(req: AudioRequest) -> str:
        """What is spoken: the script, with the prompt as delivery style; else the prompt."""
        spec = req.spec
        if spec.script is None:
            return spec.prompt
        return f"{spec.prompt}\n{spec.script}"

    def _turns(self, req: AudioRequest, speakers: dict[str, str]) -> list[tuple[str, str]]:
        """Split a 'Name: line' script into turns; every line must name a known speaker."""
        spec = req.spec
        if spec.script is None:
            raise ValidationError("speakers needs a script of 'Name: line' lines", provider=self.id)
        turns: list[tuple[str, str]] = []
        for line in spec.script.splitlines():
            if not line.strip():
                continue
            match = _SPEAKER_LINE.match(line.strip())
            if match is None or match.group(1) not in speakers:
                raise ValidationError(
                    f"Script line does not start with a known speaker: {line.strip()[:40]!r}",
                    hint=f"Speakers: {', '.join(speakers)}",
                    provider=self.id,
                )
            turns.append((match.group(1), match.group(2)))
        return turns

    def _body(self, req: AudioRequest) -> dict[str, Any]:
        spec = req.spec
        speakers = self._speakers(req)
        if speakers:
            turns = self._turns(req, speakers)
            style = f"{spec.prompt}\n" if spec.script is not None else ""
            content: list[dict[str, Any]] = [
                {
                    "type": "text",
                    "text": (style if index == 0 else "") + text,
                    "annotations": [{"type": "speech_metadata", "speaker": who}],
                }
                for index, (who, text) in enumerate(turns)
            ]
            speech: list[dict[str, str]] = [
                {"speaker": name, "voice": voice} for name, voice in speakers.items()
            ]
        else:
            content = [{"type": "text", "text": self._text(req)}]
            speech = [{"voice": spec.voice or DEFAULT_VOICE}]
        return {
            "model": self._model(req),
            "input": content if speakers else content[0]["text"],
            "store": False,
            "response_format": {"type": "audio", "mime_type": "audio/wav"},
            "generation_config": {"speech_config": speech},
        }

    def _parse(self, response: Any) -> RawAudio | None:
        audio = response.output_audio
        if audio is None or not audio.data:
            return None
        if audio.mime_type not in ("audio/wav", "audio/x-wav", "audio/wave"):
            raise ProviderError(f"gemini-tts returned {audio.mime_type!r}", provider=self.id)
        return RawAudio(
            data=base64.b64decode(audio.data), fmt="wav", sample_rate=None, channels=None
        )
