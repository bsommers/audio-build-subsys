"""gemini-tts: request shape, response parsing and pre-spend refusals, over the real SDK."""

import pytest

pytest.importorskip("google.genai")  # the speech extra needs Python 3.11+

from _gemini_net import Network, audio_reply, error_reply, text_reply, wav  # noqa: E402

from audio_build.errors import ContentFiltered, ProviderError, Unsupported, ValidationError  # noqa: E402
from audio_build.models import AudioRequest, AudioSpec, OutputSpec  # noqa: E402
from audio_build.providers.base import RunContext  # noqa: E402
from audio_build.providers.gemini_tts import FLASH, LITE, GeminiTtsProvider  # noqa: E402
from audio_build.secrets import SecretSource  # noqa: E402


@pytest.fixture
def ctx(tmp_path):
    secrets = SecretSource(env={"GEMINI_API_KEY": "k-test"}, credentials_path=tmp_path / "n.toml")
    return RunContext(secrets=secrets)


def request(**spec):
    spec.setdefault("prompt", "Say calmly")
    spec.setdefault("script", "Welcome back.")
    model = spec.pop("model", None)
    return AudioRequest(spec=AudioSpec(kind="speech", **spec), out=OutputSpec("a"), model=model)


def run(net, req, ctx):
    return GeminiTtsProvider(transport=net.transport).generate(req, ctx)


def test_single_voice_request_shape(ctx):
    net = Network(audio_reply())
    [item] = run(net, request(voice="Puck"), ctx)
    body = net.sent[0]
    assert body["model"] == FLASH
    assert body["input"] == "Say calmly\nWelcome back."
    assert body["generation_config"]["speech_config"] == [{"voice": "Puck"}]
    assert body["response_format"] == {"type": "audio", "mime_type": "audio/wav"}
    assert body["store"] is False
    assert item.fmt == "wav"
    assert item.data == wav()


def test_the_prompt_alone_is_spoken_when_there_is_no_script(ctx):
    net = Network(audio_reply())
    run(net, request(script=None, prompt="Hello there"), ctx)
    assert net.sent[0]["input"] == "Hello there"
    assert net.sent[0]["generation_config"]["speech_config"] == [{"voice": "Kore"}]


def test_two_speakers_become_annotated_turns(ctx):
    net = Network(audio_reply())
    req = request(
        script="Ada: Did it pass?\nBen: Every test.",
        provider_opts={"speakers": {"Ada": "Kore", "Ben": "Puck"}},
    )
    run(net, req, ctx)
    body = net.sent[0]
    [turn] = body["input"]  # the SDK wraps the parts in one user turn
    turns = turn["content"]
    assert [(t["text"], t["annotations"][0]["speaker"]) for t in turns] == [
        ("Say calmly\nDid it pass?", "Ada"),
        ("Every test.", "Ben"),
    ]
    assert body["generation_config"]["speech_config"] == [
        {"speaker": "Ada", "voice": "Kore"},
        {"speaker": "Ben", "voice": "Puck"},
    ]


@pytest.mark.parametrize(
    ("spec", "error"),
    [
        ({"provider_opts": {"speed": 2}}, ValidationError),
        ({"provider_opts": {"speakers": {"A": "Kore"}}}, ValidationError),  # needs exactly two
        (
            {"provider_opts": {"speakers": {"A": "Kore", "B": "Puck"}}, "script": "A: hi\nC: no"},
            ValidationError,
        ),
        (
            {"provider_opts": {"speakers": {"A": "Kore", "B": "Puck"}}, "voice": "Kore"},
            ValidationError,
        ),
        ({"images": ("x.png",)}, Unsupported),
        ({"model": "gemini-2.5-pro-preview-tts"}, ValidationError),
    ],
)
def test_refusals_happen_before_any_request(ctx, spec, error):
    net = Network()
    with pytest.raises(error):
        run(net, request(**spec), ctx)
    assert net.sent == []


def test_other_kinds_are_unsupported():
    req = AudioRequest(spec=AudioSpec(kind="song", prompt="x"), out=OutputSpec("a"))
    with pytest.raises(Unsupported):
        GeminiTtsProvider().validate(req)


def test_estimate_is_small_and_grows_with_text_and_variations():
    short = GeminiTtsProvider().estimate(request(script="Hi."))
    long = GeminiTtsProvider().estimate(request(script="word " * 400, variations=2))
    assert 0 < short.usd < 0.01 < long.usd
    lite = GeminiTtsProvider().estimate(request(model=LITE))
    assert lite.usd < GeminiTtsProvider().estimate(request()).usd


def test_a_block_is_reported_when_nothing_was_made(ctx):
    net = Network(error_reply(400, "prohibited_content"))
    with pytest.raises(ContentFiltered):
        run(net, request(), ctx)


def test_a_failure_after_a_paid_track_returns_that_track(ctx):
    net = Network(audio_reply(), error_reply(503))
    items = run(net, request(variations=2), ctx)
    assert len(items) == 1
    assert "stopped after 1" in items[0].provider_meta["note"]


def test_a_dropped_connection_is_not_resent(ctx):
    import httpx2

    net = Network(httpx2.ReadTimeout("slow"))
    with pytest.raises(ProviderError) as exc:
        run(net, request(), ctx)
    assert not exc.value.retryable
    assert len(net.sent) == 1


def test_a_reply_without_audio_gives_no_track(ctx):
    assert run(Network(text_reply("I cannot")), request(), ctx) == []


def test_an_unexpected_audio_type_is_an_error(ctx):
    with pytest.raises(ProviderError):
        run(Network(audio_reply(mime="audio/mpeg")), request(), ctx)
