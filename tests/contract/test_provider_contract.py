"""C1-C7: every built-in provider passes this suite before it is registered."""

import base64
import io
import wave
from collections.abc import Callable
from dataclasses import dataclass

import pytest

from audio_build.errors import ContentFiltered, MissingCredential, ProviderError
from audio_build.models import AudioRequest, AudioSpec, OutputSpec
from audio_build.providers.base import Provider, RunContext
from audio_build.providers.fake import FakeProvider
from audio_build.providers.procedural import ProceduralProvider
from audio_build.providers.registry import default_registry
from audio_build.secrets import SecretSource

SECRET = "sk-test-do-not-leak-123456"


@dataclass(frozen=True)
class Harness:
    """Builds a provider over a recorded transport that plays `outcomes` in order."""

    make: Callable[..., Provider]
    paid_calls: Callable[[Provider], int]
    prompt: str = "a short cue"
    remote: bool = True  # False: no HTTP errors or content filter to map (C4, C5)


def wav_bytes():
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(48000)
        out.writeframes(b"\x00\x10" * 9600)
    return buffer.getvalue()


def lyria(*outcomes):
    from audio_build.providers.lyria import LyriaProvider

    return gemini_api(LyriaProvider, *outcomes)


def gemini_tts(*outcomes):
    from audio_build.providers.gemini_tts import GeminiTtsProvider

    return gemini_api(GeminiTtsProvider, *outcomes)


def gemini_api(provider_class, *outcomes):
    """The real SDK over a mock network, answering in the recorded response shape."""
    pytest.importorskip("google.genai", reason="the Gemini extras need Python 3.11+")
    import httpx2

    queue, requests = list(outcomes), []

    def handle(request):
        requests.append(request)
        outcome = queue.pop(0) if queue else "ok"
        if outcome == "ok":
            audio = {"type": "audio", "mime_type": "audio/wav",
                     "data": base64.b64encode(wav_bytes()).decode()}
            return httpx2.Response(200, json={
                "id": "", "status": "completed", "object": "interaction", "model": "m",
                "steps": [{"type": "model_output", "content": [audio]}],
            })
        if outcome == "filtered":
            return httpx2.Response(
                400, json={"error": {"code": "recitation", "message": "Request blocked"}}
            )
        error = {"code": "x", "message": f"simulated failure (key={SECRET})"}
        return httpx2.Response(outcome, json={"error": error})

    provider = provider_class(transport=httpx2.MockTransport(handle))
    provider.requests = requests
    return provider


HARNESSES = {
    "fake": Harness(
        make=lambda *outcomes: FakeProvider(outcomes=outcomes, secret_name="FAKE_KEY"),
        paid_calls=lambda p: p.calls,
    ),
    "lyria": Harness(make=lyria, paid_calls=lambda p: len(p.requests)),
    "gemini-tts": Harness(make=gemini_tts, paid_calls=lambda p: len(p.requests)),
    "procedural": Harness(
        make=ProceduralProvider, paid_calls=lambda p: 0, prompt="coin pickup", remote=False
    ),
}


def test_every_builtin_provider_has_a_contract_harness():
    assert set(default_registry(entry_points=()).ids()) == set(HARNESSES)


@pytest.fixture(params=sorted(HARNESSES))
def harness(request):
    return HARNESSES[request.param]


@pytest.fixture
def remote(harness):
    if not harness.remote:
        pytest.skip("local provider: no HTTP errors or content filter")
    return harness


@pytest.fixture
def ctx(tmp_path):
    return RunContext(
        secrets=SecretSource(
            env={"FAKE_KEY": SECRET, "GEMINI_API_KEY": SECRET},
            credentials_path=tmp_path / "none.toml",
        )
    )


def request_for(harness, provider, **spec):
    kind = sorted(provider.capabilities().kinds)[0]
    audio = AudioSpec(kind=kind, prompt=harness.prompt, **spec)
    return AudioRequest(spec=audio, out=OutputSpec("a"))


def test_c1_capabilities_are_pure_and_stable(harness, socket_disabled):
    provider = harness.make()
    assert provider.capabilities() is provider.capabilities()
    assert isinstance(provider, Provider)


def test_c2_validate_and_estimate_do_no_io(harness, socket_disabled):
    provider = harness.make()
    req = request_for(harness, provider)
    provider.validate(req)
    provider.estimate(req)
    assert harness.paid_calls(provider) == 0


def test_c3_generate_returns_one_item_per_variation(harness, ctx, socket_disabled):
    provider = harness.make()
    results = provider.generate(request_for(harness, provider, variations=3), ctx)
    assert len(results) == 3
    assert all(r.data and r.fmt in provider.capabilities().formats for r in results)


@pytest.mark.parametrize(
    ("status", "error", "retryable"),
    [
        (429, ProviderError, True),
        (500, ProviderError, True),
        (503, ProviderError, True),
        (400, ProviderError, False),
        (401, MissingCredential, False),
        (403, MissingCredential, False),
    ],
)
def test_c4_c6_http_errors_are_mapped_without_leaking_secrets(
    remote, ctx, status, error, retryable
):
    harness = remote
    provider = harness.make(status)
    with pytest.raises(error) as exc:
        provider.generate(request_for(harness, provider), ctx)
    assert exc.value.retryable is retryable
    assert exc.value.provider == provider.id
    assert SECRET not in f"{exc.value!r} {exc.value.to_dict()} {exc.value.__cause__!r}"


def test_c5_content_filter(remote, ctx):
    harness = remote
    provider = harness.make("filtered")
    with pytest.raises(ContentFiltered) as exc:
        provider.generate(request_for(harness, provider), ctx)
    assert exc.value.message


def test_c6_provider_meta_has_no_secrets(harness, ctx):
    provider = harness.make()
    for item in provider.generate(request_for(harness, provider), ctx):
        assert SECRET not in repr(dict(item.provider_meta))


def test_c7_health_makes_no_paid_call(harness, ctx, socket_disabled):
    provider = harness.make()
    assert provider.health(ctx).ok
    assert harness.paid_calls(provider) == 0
