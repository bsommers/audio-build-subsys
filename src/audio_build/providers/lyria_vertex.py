"""Google Lyria 3 through Vertex AI, authenticated with ADC. Not yet verified live.

The request and response shapes follow Google's Lyria 3 REST guide; see research.md section 7.
The models are in preview, run only in the `global` location, and take no seed.
"""

from __future__ import annotations

import base64
import os
import re
from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

from audio_build.config import load_config
from audio_build.core.images import load_image
from audio_build.errors import (
    AudioBuildError,
    ContentFiltered,
    MissingCredential,
    Unsupported,
    ValidationError,
)
from audio_build.models import (
    AudioFormat,
    AudioRequest,
    Capabilities,
    CostEstimate,
    Health,
    Kind,
    RawAudio,
)
from audio_build.providers._gemini import map_error, sung_words
from audio_build.providers.base import LiveSession, RunContext, mime_suffix, unusable

CLIP = "lyria-3-clip-preview"  # 30 s
SONG = "lyria-3-pro-preview"  # up to 184 s
PRICE_USD = {CLIP: 0.04, SONG: 0.08}  # list price per request; not checked against a bill
LOCATION = "global"  # the only one Lyria 3 is served from
_FORMATS: dict[str, AudioFormat] = {"audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/wav": "wav"}
_LOGIN_HINT = (
    "Run `gcloud auth application-default login` and check that the project has the "
    "Vertex AI API enabled"
)
# It goes into the request URL, so keep it plain.
_PROJECT = re.compile(r"[a-z0-9][a-z0-9.:-]*")
_FILTER_WORDS = re.compile(r"blocked|safety|recitation|prohibited|responsible ai|sensitive", re.I)


class LyriaVertexProvider:
    id = "lyria-vertex"

    def __init__(
        self,
        *,
        transport: Any = None,
        credentials: Any = None,
        settings: Mapping[str, Any] | None = None,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._transport = transport  # tests replace the network, not the SDK
        self._credentials = credentials  # None: the SDK resolves ADC on first request
        self._settings = settings  # None: [providers.lyria-vertex] in config.toml
        self._env = env
        kinds: tuple[Kind, ...] = ("song", "music", "ambience")
        self._caps = Capabilities(
            kinds=frozenset(kinds),
            formats=frozenset({"mp3"}),
            models={"song": (SONG, CLIP), "music": (CLIP, SONG), "ambience": (CLIP, SONG)},
            duration_s={kind: (1.0, 600.0) for kind in kinds},
            image_input=True,
            lyrics=True,
            seed=False,
            stems=False,
            realtime=False,
            offline=False,
            watermark="SynthID",
            license_ref="https://cloud.google.com/terms",
            auth="adc",
        )

    def capabilities(self) -> Capabilities:
        return self._caps

    def validate(self, req: AudioRequest) -> None:
        spec = req.spec
        if spec.kind not in self._caps.kinds:
            raise Unsupported(f"lyria-vertex has no {spec.kind} support", provider=self.id)
        if req.model is not None and req.model not in (CLIP, SONG):
            raise ValidationError(
                f"lyria-vertex cannot use model {req.model!r}",
                hint=f"Models: {CLIP}, {SONG}",
                provider=self.id,
            )
        if spec.provider_opts:
            raise ValidationError(
                "lyria-vertex takes no provider options: "
                f"{', '.join(sorted(spec.provider_opts))}",
                provider=self.id,
            )

    def estimate(self, req: AudioRequest) -> CostEstimate:
        usd = PRICE_USD[self._model(req)] * req.spec.variations
        return CostEstimate(usd=usd, credits=None, basis="per_track")

    def generate(self, req: AudioRequest, ctx: RunContext) -> list[RawAudio]:
        self.validate(req)
        project = self._target()
        if not project:
            raise MissingCredential(
                "No Google Cloud project for lyria-vertex",
                hint="Set GOOGLE_CLOUD_PROJECT, or `project` under [providers.lyria-vertex]",
                provider=self.id,
            )
        client = self._client(project, ctx)
        body = self._body(req)
        results: list[RawAudio] = []
        filtered: list[str] = []
        stopped: str | None = None
        blocked: ContentFiltered | None = None
        # One track per request. Once one is paid for, return it rather than lose it.
        for _ in range(req.spec.variations):
            try:
                response = client.interactions.create(timeout=ctx.http_timeout_s, **body)
                item = self._parse(req, response)
            except Exception as exc:  # the SDK boundary
                error = self._map_error(exc, ctx, client)
                if isinstance(error, ContentFiltered):
                    blocked = error
                    filtered.append(error.message)
                    continue
                if not results:
                    raise error from None  # the SDK error may echo the token
                stopped = f"stopped after {len(results)}: {error.message}"
                break
            if item is not None:
                results.append(item)
                if not item.data:  # a reply nobody can use would only be paid for again
                    break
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
        """Local checks only: no token is fetched and no credential file is opened."""
        try:
            project = self._target()
        except AudioBuildError as exc:
            return Health(ok=False, configured=False, reason=exc.message)
        if not project:
            return Health(ok=False, configured=False, reason="GOOGLE_CLOUD_PROJECT is not set")
        if self._credentials is None and not _adc_file(self._environ()):
            return Health(
                ok=False,
                configured=False,
                reason="no Application Default Credentials file found",
            )
        return Health(ok=True, configured=True)

    def live(self, ctx: RunContext) -> AbstractAsyncContextManager[LiveSession]:
        raise Unsupported("lyria-vertex has no realtime support", provider=self.id)

    def _model(self, req: AudioRequest) -> str:
        return req.model or self._caps.models[req.spec.kind][0]

    def _environ(self) -> Mapping[str, str]:
        return self._env if self._env is not None else os.environ

    def _target(self) -> str | None:
        """The project: config first, then the environment."""
        settings = self._settings
        if settings is None:
            configured = load_config().providers.get(self.id)
            settings = configured.options if configured else {}
        project = str(
            settings.get("project") or self._environ().get("GOOGLE_CLOUD_PROJECT") or ""
        )
        if project and not _PROJECT.fullmatch(project):
            raise ValidationError(f"Invalid Google Cloud project {project!r}", provider=self.id)
        return project or None

    def _client(self, project: str, ctx: RunContext) -> Any:
        from google import genai  # imported here so the package loads without the extra

        options: dict[str, Any] = {
            "api_version": "v1",
            "retry_options": {"attempts": 1},  # an SDK retry could bill twice
        }
        if self._transport is not None:
            options["client_args"] = {"transport": self._transport}
        return genai.Client(
            vertexai=True,
            project=project,
            location=LOCATION,
            credentials=self._credentials,
            http_options=cast(Any, options),
        )

    def _body(self, req: AudioRequest) -> dict[str, Any]:
        spec = req.spec
        model = self._model(req)
        parts = [spec.prompt]
        if spec.bpm:
            parts.append(f"Tempo: {spec.bpm} BPM.")
        if spec.key:
            parts.append(f"Key: {spec.key}.")
        if not _sings(req):
            parts.append("Instrumental only, no vocals.")
        if spec.duration_s and model == SONG:
            parts.append(f"About {spec.duration_s:g} seconds long.")
        if spec.lyrics:
            parts.append(f"Lyrics:\n{spec.lyrics}")
        content: list[dict[str, str]] = [{"type": "text", "text": "\n".join(parts)}]
        for source in spec.images:
            mime, data = load_image(source)
            encoded = base64.b64encode(data).decode()
            content.append({"type": "image", "mime_type": mime, "data": encoded})
        turn = {"type": "user_input", "content": content}
        return {"model": model, "input": [turn], "store": False}

    def _parse(self, req: AudioRequest, response: Any) -> RawAudio | None:
        audio = response.output_audio
        if audio is None or not audio.data:
            return None
        data = base64.b64decode(audio.data)
        fmt = _FORMATS.get(audio.mime_type or "")
        if fmt is None:  # paid for all the same: keep it
            odd = f"{self.id} returned {str(audio.mime_type)[:100]!r}, which is not MP3 or WAV"
            return unusable(data, mime_suffix(audio.mime_type), odd)
        note = None
        if req.spec.duration_s:
            note = (
                "lyria treats the duration as a hint; the model chose the length"
                if self._model(req) == SONG
                else f"{CLIP} makes a fixed clip of about 30 s"
            )
        return RawAudio(
            data=data,
            fmt=fmt,
            sample_rate=None,
            channels=None,
            lyrics=sung_words(_first_text(response)) if _sings(req) else None,
            provider_meta={"note": note} if note else {},
        )

    def _map_error(self, exc: Exception, ctx: RunContext, client: Any) -> AudioBuildError:
        from google.auth import exceptions as auth_errors

        error = map_error(exc, ctx, provider=self.id)
        if error is not exc:
            # The secret source never sees the ADC token, so remove it here.
            token = getattr(client._api_client._credentials, "token", None)
            if token:
                error.message = error.message.replace(token, "<redacted>")
                error.args = (error.message,)
        if isinstance(exc, (auth_errors.DefaultCredentialsError, auth_errors.RefreshError)):
            return MissingCredential(error.message, hint=_LOGIN_HINT, provider=self.id)
        if getattr(exc, "status_code", None) == 400 and _FILTER_WORDS.search(error.message):
            blocked = ContentFiltered(error.message, hint="Reword the prompt", provider=self.id)
            blocked.may_bill = False
            return blocked
        if isinstance(error, MissingCredential):
            error.hint = _LOGIN_HINT
        elif error.hint and "AI Studio" in error.hint:
            error.hint = "It may still have been billed; check Cloud Billing before retrying"
        return error


def _sings(req: AudioRequest) -> bool:
    """Given lyrics are always sung; otherwise a song sings unless asked not to."""
    spec = req.spec
    if spec.lyrics:
        return True
    return spec.kind == "song" if spec.instrumental is None else not spec.instrumental


def _first_text(response: Any) -> str | None:
    """The reply lists the lyrics, then a description; `output_text` would join the two."""
    for step in response.steps or []:
        for block in getattr(step, "content", None) or []:
            text = getattr(block, "text", None)
            if text:
                return str(text)
    return None


def _adc_file(env: Mapping[str, str]) -> bool:
    """Whether an ADC file is where google-auth looks. A metadata server is not probed."""
    explicit = env.get("GOOGLE_APPLICATION_CREDENTIALS")
    if explicit:
        return Path(explicit).is_file()
    base = env.get("CLOUDSDK_CONFIG") or (
        Path(env.get("APPDATA", "")) / "gcloud" if os.name == "nt" else "~/.config/gcloud"
    )
    return (Path(base).expanduser() / "application_default_credentials.json").is_file()
