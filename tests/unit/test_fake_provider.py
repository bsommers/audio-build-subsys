"""The fake provider is deterministic (G9) and scriptable."""

import io
import wave

import pytest

from audio_build.errors import MissingCredential, Unsupported
from audio_build.models import AudioRequest, AudioSpec, OutputSpec
from audio_build.providers.base import RunContext
from audio_build.providers.fake import FakeProvider
from audio_build.secrets import SecretSource


def req(**spec):
    base = {"kind": "music", "prompt": "theme"}
    return AudioRequest(spec=AudioSpec(**{**base, **spec}), out=OutputSpec("a"))


@pytest.fixture
def ctx(tmp_path):
    return RunContext(secrets=SecretSource(env={}, credentials_path=tmp_path / "none.toml"))


def test_deterministic_per_request_seed_and_variation(ctx):
    first = FakeProvider().generate(req(seed=7, variations=2), ctx)
    again = FakeProvider().generate(req(seed=7, variations=2), ctx)
    assert [r.data for r in first] == [r.data for r in again]
    assert first[0].data != first[1].data
    assert FakeProvider().generate(req(seed=8), ctx)[0].data != first[0].data


def test_honors_duration(ctx):
    item = FakeProvider().generate(req(duration_s=2.5), ctx)[0]
    with wave.open(io.BytesIO(item.data)) as w:
        assert w.getnframes() / w.getframerate() == pytest.approx(2.5)
        assert (w.getframerate(), w.getnchannels()) == (item.sample_rate, item.channels)


def test_outcomes_play_in_order_then_succeed(ctx):
    provider = FakeProvider(outcomes=["empty", "ok"])
    assert provider.generate(req(), ctx) == []
    assert provider.generate(req(), ctx)[0].data
    assert provider.generate(req(), ctx)[0].data
    assert provider.calls == 3


def test_missing_credential_raised_on_use_not_construction(ctx):
    provider = FakeProvider(secret_name="ABSENT")
    assert provider.health(ctx).configured is False
    with pytest.raises(MissingCredential):
        provider.generate(req(), ctx)


def test_live_is_unsupported(ctx):
    with pytest.raises(Unsupported):
        FakeProvider().live(ctx)
