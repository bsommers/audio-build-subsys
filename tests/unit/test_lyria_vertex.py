"""Lyria on Vertex AI: request shape, parsing and auth errors, over the real SDK."""

import base64
import io
import json
import shutil
import wave

import pytest

pytest.importorskip("google.genai")  # the vertex extra needs Python 3.11+
httpx2 = pytest.importorskip("httpx2")

from google.oauth2.credentials import Credentials  # noqa: E402

from audio_build.core.generate import generate  # noqa: E402
from audio_build.core.usage import UsageLedger  # noqa: E402
from audio_build.errors import (  # noqa: E402
    MissingCredential,
    ProviderError,
    Unsupported,
    ValidationError,
)
from audio_build.models import AudioRequest, AudioSpec, OutputSpec  # noqa: E402
from audio_build.providers.base import RunContext  # noqa: E402
from audio_build.providers.lyria_vertex import LyriaVertexProvider  # noqa: E402
from audio_build.providers.registry import ProviderRegistry  # noqa: E402
from audio_build.secrets import SecretSource  # noqa: E402


def wav_bytes():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(48000)
        out.writeframes(b"\x00\x10" * 9600)
    return buffer.getvalue()


def reply(data=b"ID3", mime="audio/mpeg"):
    audio = {"type": "audio", "mime_type": mime, "data": base64.b64encode(data).decode()}
    return (200, {
        "id": "", "status": "completed", "object": "interaction", "model": "m",
        "steps": [{"type": "model_output", "content": [audio]}],
    })


OK = reply()
EMPTY = (200, {"id": "", "status": "completed", "object": "interaction", "model": "m"})


def prompt_text(net):
    return net.sent[0]["input"][0]["content"][0]["text"]


def sung(*texts):
    status, body = reply()
    said = [{"type": "model_output", "content": [{"type": "text", "text": t}]} for t in texts]
    return (status, {**body, "steps": said + body["steps"]})


class Network:
    def __init__(self, *replies):
        self.replies, self.sent, self.requests = list(replies), [], []

    def provider(self, settings=None, env=None):
        return LyriaVertexProvider(
            transport=httpx2.MockTransport(self._handle),
            credentials=Credentials(token="tok"),
            settings=settings or {},
            env={"GOOGLE_CLOUD_PROJECT": "proj-1"} if env is None else env,
        )

    def _handle(self, request):
        self.requests.append(request)
        self.sent.append(json.loads(request.content))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx2.Response(reply[0], json=reply[1])


@pytest.fixture
def ctx(tmp_path):
    return RunContext(secrets=SecretSource(env={}, credentials_path=tmp_path / "x"))


def request(kind="music", model=None, **spec):
    return AudioRequest(
        spec=AudioSpec(kind=kind, prompt="calm theme", **spec),
        out=OutputSpec("a"),
        model=model,
    )


def test_request_goes_to_the_global_interactions_endpoint_with_adc(ctx):
    net = Network(OK, OK)
    results = net.provider().generate(request(bpm=80, seed=7, variations=2), ctx)
    assert str(net.requests[0].url) == (
        "https://aiplatform.googleapis.com/v1/projects/proj-1/locations/global/interactions"
    )
    assert net.requests[0].headers["authorization"] == "Bearer tok"
    text = "calm theme\nTempo: 80 BPM.\nInstrumental only, no vocals."
    assert net.sent[0] == {
        "model": "lyria-3-clip-preview",
        "input": [{"type": "user_input", "content": [{"type": "text", "text": text}]}],
        "store": False,
    }
    assert [(r.data, r.fmt) for r in results] == [(b"ID3", "mp3")] * 2


def test_the_pro_model_is_asked_for_a_length(ctx):
    net = Network(OK)
    asked = request(model="lyria-3-pro-preview", duration_s=90)
    [item] = net.provider().generate(asked, ctx)
    assert net.sent[0]["model"] == "lyria-3-pro-preview"
    assert "About 90 seconds long." in prompt_text(net)
    assert "hint" in item.provider_meta["note"]


def test_config_wins_over_the_environment_and_the_location_is_always_global(ctx):
    net = Network(OK)
    env = {"GOOGLE_CLOUD_PROJECT": "proj-1", "GOOGLE_CLOUD_LOCATION": "us-central1"}
    net.provider({"project": "other", "location": "europe-west4"}, env).generate(request(), ctx)
    assert "/projects/other/locations/global/" in str(net.requests[0].url)


@pytest.mark.parametrize("settings", [{"project": "a/b"}, {"project": "p?x=1"}])
def test_values_that_would_change_the_url_are_refused(ctx, settings):
    net = Network()
    with pytest.raises(ValidationError):
        net.provider(settings).generate(request(), ctx)
    assert net.sent == []


def test_no_project_is_a_missing_credential(ctx):
    provider = Network().provider(env={})
    assert not provider.health(ctx).configured
    with pytest.raises(MissingCredential, match="project"):
        provider.generate(request(), ctx)


def test_health_needs_an_adc_file(ctx, tmp_path):
    env = {"GOOGLE_CLOUD_PROJECT": "p", "CLOUDSDK_CONFIG": str(tmp_path)}
    provider = LyriaVertexProvider(settings={}, env=env)
    assert not provider.health(ctx).configured
    (tmp_path / "application_default_credentials.json").write_text("{}")
    assert provider.health(ctx).ok


def test_missing_adc_at_request_time(ctx, monkeypatch):
    import google.auth
    from google.auth.exceptions import DefaultCredentialsError

    def no_adc(**_):
        raise DefaultCredentialsError("none found")

    monkeypatch.setattr(google.auth, "default", no_adc)
    provider = LyriaVertexProvider(settings={"project": "p"}, env={})
    with pytest.raises(MissingCredential) as exc:
        provider.generate(request(), ctx)
    assert "application-default login" in exc.value.hint


def test_an_empty_200_returns_nothing(ctx):
    assert Network(EMPTY).provider().generate(request(), ctx) == []


def test_an_unexpected_audio_type_is_kept_not_used(ctx):
    net = Network(reply(b"OggS", "audio/ogg"), OK)
    [item] = net.provider().generate(request(variations=2), ctx)
    assert item.data == b"" and item.source == (b"OggS", "ogg")
    assert "audio/ogg" in item.provider_meta["note"]
    assert len(net.sent) == 1  # the same answer is not paid for twice


def test_a_dropped_request_is_never_resent(ctx):
    net = Network(httpx2.ReadTimeout("slow"))
    with pytest.raises(ProviderError) as exc:
        net.provider().generate(request(), ctx)
    assert len(net.sent) == 1 and not exc.value.retryable
    assert "Cloud Billing" in exc.value.hint


def test_paid_tracks_survive_a_later_failure(ctx):
    net = Network(OK, (500, {"error": {"message": "boom"}}))
    results = net.provider().generate(request(variations=3), ctx)
    assert len(results) == 1 and len(net.sent) == 2
    assert "stopped after 1" in results[0].provider_meta["note"]


@pytest.mark.parametrize(
    "bad",
    [
        request("stinger"),
        request(model="lyria-9"),
        request(provider_opts={"x": 1}),
    ],
    ids=["stinger", "model", "options"],
)
def test_bad_requests_are_refused_before_spending(ctx, bad):
    net = Network()
    with pytest.raises((Unsupported, ValidationError)):
        net.provider().generate(bad, ctx)
    assert net.sent == []


def test_estimate_is_per_track():
    estimate = LyriaVertexProvider().estimate(request(variations=3))
    assert (estimate.usd, estimate.basis) == (pytest.approx(0.12), "per_track")


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is needed")
def test_a_wav_reply_is_still_finished(ctx, tmp_path):
    """The docs disagree on the format, so a paid WAV reply must not be refused."""
    net = Network(reply(wav_bytes(), "audio/wav"))
    asked = AudioRequest(
        spec=AudioSpec(kind="music", prompt="calm theme"),
        out=OutputSpec("a", fmt="wav"),
        provider="lyria-vertex",
        max_cost_usd=0.10,
    )
    registry = ProviderRegistry()
    provider = net.provider()
    registry.register("lyria-vertex", lambda: provider, source="test")
    [result] = generate(
        asked, root=tmp_path, registry=registry, ctx=ctx,
        ledger=UsageLedger(tmp_path / "usage.json"),
    )
    assert result.fmt == "wav"


def test_a_song_sings_the_given_lyrics_on_the_pro_model(ctx):
    net = Network(sung("[[A0]]\nwe sail at dawn", "A slow sea shanty"))
    [item] = net.provider().generate(request("song", lyrics="we sail at dawn"), ctx)
    assert net.sent[0]["model"] == "lyria-3-pro-preview"
    assert prompt_text(net) == "calm theme\nLyrics:\nwe sail at dawn"
    assert item.lyrics == "we sail at dawn"  # not the description that follows


@pytest.mark.parametrize(
    ("kind", "instrumental", "sings"),
    [("song", None, True), ("song", True, False), ("music", None, False), ("music", False, True)],
)
def test_who_sings(ctx, kind, instrumental, sings):
    net = Network(sung("la la"))
    [item] = net.provider().generate(request(kind, instrumental=instrumental), ctx)
    assert ("no vocals" not in prompt_text(net)) is sings
    assert item.lyrics == ("la la" if sings else None)


def test_images_go_with_the_prompt(ctx, tmp_path):
    png = b"\x89PNG\r\n\x1a\nfake"
    (tmp_path / "art.png").write_bytes(png)
    net = Network(OK)
    net.provider().generate(request(images=(str(tmp_path / "art.png"),)), ctx)
    image = net.sent[0]["input"][0]["content"][1]
    assert image == {
        "type": "image",
        "mime_type": "image/png",
        "data": base64.b64encode(png).decode(),
    }


def test_the_estimate_follows_the_model_for_the_kind():
    assert LyriaVertexProvider().estimate(request("song")).usd == pytest.approx(0.08)
