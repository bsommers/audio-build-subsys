"""C1-C7: every built-in provider passes this suite before it is registered."""

from collections.abc import Callable
from dataclasses import dataclass

import pytest

from audio_build.errors import ContentFiltered, MissingCredential, ProviderError
from audio_build.models import AudioRequest, AudioSpec, OutputSpec
from audio_build.providers.base import Provider, RunContext
from audio_build.providers.fake import FakeProvider
from audio_build.providers.registry import default_registry
from audio_build.secrets import SecretSource

SECRET = "sk-test-do-not-leak-123456"


@dataclass(frozen=True)
class Harness:
    """Builds a provider over a recorded transport that plays `outcomes` in order."""

    make: Callable[..., Provider]
    paid_calls: Callable[[Provider], int]


HARNESSES = {
    "fake": Harness(
        make=lambda *outcomes: FakeProvider(outcomes=outcomes, secret_name="FAKE_KEY"),
        paid_calls=lambda p: p.calls,
    ),
}


def test_every_builtin_provider_has_a_contract_harness():
    assert set(default_registry(entry_points=()).ids()) == set(HARNESSES)


@pytest.fixture(params=sorted(HARNESSES))
def harness(request):
    return HARNESSES[request.param]


@pytest.fixture
def ctx(tmp_path):
    return RunContext(
        secrets=SecretSource(env={"FAKE_KEY": SECRET}, credentials_path=tmp_path / "none.toml")
    )


def request_for(provider, **spec):
    kind = sorted(provider.capabilities().kinds)[0]
    audio = AudioSpec(kind=kind, prompt="a short cue", **spec)
    return AudioRequest(spec=audio, out=OutputSpec("a"))


def test_c1_capabilities_are_pure_and_stable(harness, socket_disabled):
    provider = harness.make()
    assert provider.capabilities() is provider.capabilities()
    assert isinstance(provider, Provider)


def test_c2_validate_and_estimate_do_no_io(harness, socket_disabled):
    provider = harness.make()
    req = request_for(provider)
    provider.validate(req)
    provider.estimate(req)
    assert harness.paid_calls(provider) == 0


def test_c3_generate_returns_one_item_per_variation(harness, ctx, socket_disabled):
    provider = harness.make()
    results = provider.generate(request_for(provider, variations=3), ctx)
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
    harness, ctx, status, error, retryable
):
    provider = harness.make(status)
    with pytest.raises(error) as exc:
        provider.generate(request_for(provider), ctx)
    assert exc.value.retryable is retryable
    assert exc.value.provider == provider.id
    assert SECRET not in f"{exc.value!r} {exc.value.to_dict()} {exc.value.__cause__!r}"


def test_c5_content_filter(harness, ctx):
    provider = harness.make("filtered")
    with pytest.raises(ContentFiltered) as exc:
        provider.generate(request_for(provider), ctx)
    assert exc.value.message


def test_c6_provider_meta_has_no_secrets(harness, ctx):
    provider = harness.make()
    for item in provider.generate(request_for(provider), ctx):
        assert SECRET not in repr(dict(item.provider_meta))


def test_c7_health_makes_no_paid_call(harness, ctx, socket_disabled):
    provider = harness.make()
    assert provider.health(ctx).ok
    assert harness.paid_calls(provider) == 0
