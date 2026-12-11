"""Lyria: request shape, response parsing and spend safety, over the real SDK."""

import base64
import io
import json
import struct
import wave
from pathlib import Path

import pytest

pytest.importorskip("google.genai")  # the lyria extra needs Python 3.11+
httpx2 = pytest.importorskip("httpx2")

from audio_build.errors import ContentFiltered, ProviderError, ValidationError  # noqa: E402
from audio_build.models import AudioRequest, AudioSpec, OutputSpec  # noqa: E402
from audio_build.providers.base import RunContext  # noqa: E402
from audio_build.providers.lyria import CLIP, SONG, LyriaProvider  # noqa: E402
from audio_build.secrets import SecretSource  # noqa: E402

FIXTURES = Path(__file__).parents[1] / "fixtures" / "lyria"
RATE = 8000


def tone(seconds, *, silent_tail=0.0):
    """A rising tone, so the position of a cut can be read from its level."""
    frames = round(seconds * RATE)
    loud = [round(1000 + 20000 * i / frames) * (1 if i % 8 < 4 else -1) for i in range(frames)]
    samples = loud + [0] * round(silent_tail * RATE)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    return buffer.getvalue()


def recorded(name, data=b""):
    """A recorded response or error, with audio put back where it was trimmed."""
    fixture = json.loads((FIXTURES / f"{name}.json").read_text())
    if "error" in fixture:
        body = fixture["error"]["body"]
        code = body.split("'code': '")[1].split("'")[0]
        return fixture["error"]["status"], {"error": {"code": code, "message": "blocked"}}
    response = fixture["response"]
    encoded = base64.b64encode(data).decode()
    for step in response["steps"]:
        for part in step["content"]:
            if part["type"] == "audio":
                part["data"] = encoded
    response.pop("output_audio")  # the SDK derives these from the steps
    response.pop("output_text")
    response["created"] = response["updated"] = "2026-12-10T00:00:00Z"
    return 200, response


class Network:
    def __init__(self, *replies):
        self.replies, self.sent, self.urls = list(replies), [], []

    def provider(self):
        return LyriaProvider(transport=httpx2.MockTransport(self._handle))

    def _handle(self, request):
        self.sent.append(json.loads(request.content))
        self.urls.append(str(request.url))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return httpx2.Response(reply[0], json=reply[1])


@pytest.fixture
def ctx(tmp_path):
    return RunContext(
        secrets=SecretSource(env={"GEMINI_API_KEY": "k"}, credentials_path=tmp_path / "x")
    )


def request(kind="music", fmt="wav", model=None, prompt="calm theme", **spec):
    return AudioRequest(
        spec=AudioSpec(kind=kind, prompt=prompt, **spec),
        out=OutputSpec("a", fmt=fmt),
        model=model,
    )


def seconds_and_samples(data):
    with wave.open(io.BytesIO(data)) as audio:
        frames = audio.readframes(audio.getnframes())
        samples = struct.unpack(f"<{len(frames) // 2}h", frames)
        return audio.getnframes() / audio.getframerate(), samples


def test_request_uses_v1beta_without_storing(ctx):
    net = Network(recorded("song_wav", tone(0.5)))
    [raw] = net.provider().generate(
        request(bpm=80, key="D minor", images=()), ctx
    )
    sent = net.sent[0]
    assert "/v1beta/interactions" in net.urls[0]
    assert sent["model"] == SONG and sent["store"] is False
    assert sent["response_format"] == {"type": "audio", "mime_type": "audio/wav"}
    assert sent["input"].splitlines() == [
        "calm theme", "Tempo: 80 BPM.", "Key: D minor.", "Instrumental only, no vocals.",
    ]
    assert raw.fmt == "wav" and raw.lyrics is None  # only section markers came back


def test_mp3_is_the_default_response_and_song_keeps_vocals(ctx):
    net = Network(recorded("clip_mp3", b"ID3fake"))
    [raw] = net.provider().generate(
        request("song", fmt="mp3", model=CLIP, lyrics="la la"), ctx
    )
    assert "response_format" not in net.sent[0]
    assert "Instrumental" not in net.sent[0]["input"]
    assert net.sent[0]["input"].endswith("Lyrics:\nla la")
    assert (raw.fmt, raw.data) == ("mp3", b"ID3fake")


def test_images_go_before_the_text(ctx, tmp_path):
    image = tmp_path / "a.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\nrest")
    net = Network(recorded("image_input", b"ID3"))
    net.provider().generate(request(fmt="mp3", images=(str(image),)), ctx)
    [turn] = net.sent[0]["input"]  # the SDK wraps the parts in one user turn
    assert [part["type"] for part in turn["content"]] == ["image", "text"]
    assert turn["content"][0]["mime_type"] == "image/png"


@pytest.mark.parametrize("name", ["error_recitation", "error_prohibited"])
def test_recorded_blocks_are_content_filtered(ctx, name):
    net = Network(recorded(name))
    with pytest.raises(ContentFiltered, match="blocked"):
        net.provider().generate(request(), ctx)


@pytest.mark.parametrize(
    "failure", [httpx2.ConnectError("down"), httpx2.ReadTimeout("slow")], ids=["down", "slow"]
)
def test_a_dropped_request_is_never_resent(ctx, failure):
    net = Network(failure)
    with pytest.raises(ProviderError) as exc:
        net.provider().generate(request(), ctx)
    assert len(net.sent) == 1 and not exc.value.retryable
    assert "billed" in exc.value.hint


def test_the_sdk_does_not_retry_a_503(ctx):
    net = Network((503, {"error": {"message": "busy"}}))
    with pytest.raises(ProviderError):
        net.provider().generate(request(), ctx)
    assert len(net.sent) == 1


def test_paid_tracks_survive_a_later_failure(ctx):
    net = Network(recorded("song_wav", tone(0.2)), (500, {"error": {"message": "boom"}}))
    results = net.provider().generate(request(variations=3), ctx)
    assert len(results) == 1 and len(net.sent) == 2  # stops, and does not raise
    assert "stopped after 1" in results[0].provider_meta["note"]


def test_a_blocked_variation_does_not_stop_the_rest(ctx):
    ok = recorded("song_wav", tone(0.2))
    net = Network(recorded("error_recitation"), ok)
    results = net.provider().generate(request(variations=2), ctx)
    assert len(results) == 1 and "recitation" in results[0].filtered[0]


def test_stinger_is_the_audible_end_of_a_clip(ctx):
    net = Network(recorded("clip_mp3", tone(8, silent_tail=2)))
    # the fixture says mp3; the request asks for wav, so say so
    net.replies[0][1]["steps"][1]["content"][0]["mime_type"] = "audio/wav"
    [raw] = net.provider().generate(request("stinger", duration_s=3), ctx)
    assert net.sent[0]["model"] == CLIP
    assert "seconds long" not in net.sent[0]["input"]
    seconds, samples = seconds_and_samples(raw.data)
    assert seconds == pytest.approx(3, abs=0.01)
    assert samples[0] == 0 and samples[-1] == 0  # faded in and out
    # taken from the loud end, not the quiet start or the silence after it
    middle = samples[len(samples) // 2 : len(samples) // 2 + 80]
    assert max(map(abs, middle)) > 15000
    assert "last 3 s" in raw.provider_meta["note"]


@pytest.mark.parametrize(
    "bad",
    [
        request("stinger", duration_s=30),
        request("stinger", model=SONG),
        request(model="lyria-9"),
        request(provider_opts={"x": 1}),
    ],
    ids=["long-stinger", "stinger-model", "unknown-model", "options"],
)
def test_bad_requests_are_refused_before_spending(ctx, bad):
    net = Network()
    with pytest.raises(ValidationError):
        net.provider().generate(bad, ctx)
    assert net.sent == []


def test_estimate_is_per_track():
    estimate = LyriaProvider().estimate(request(variations=3))
    assert (estimate.usd, estimate.basis) == (pytest.approx(0.24), "per_track")
