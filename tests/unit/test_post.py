import io
import json
import math
import random
import re
import shutil
import struct
import subprocess
import wave
from array import array

import pytest

from audio_build.core import post
from audio_build.errors import PostProcessError
from audio_build.models import OutputSpec

RATE = 48000
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")


def wav(*channels, rate=RATE):
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(len(channels))
        out.setsampwidth(2)
        out.setframerate(rate)
        frames = [round(v * 32767) for frame in zip(*channels, strict=True) for v in frame]
        out.writeframes(struct.pack(f"<{len(frames)}h", *frames))
    return buffer.getvalue()


def read(data):
    with wave.open(io.BytesIO(data)) as source:
        count = source.getnchannels()
        values = array("h", source.readframes(source.getnframes()))
        return [[v / 32768 for v in values[i::count]] for i in range(count)], source.getframerate()


def sine(seconds, amplitude=0.1, hz=997, rate=RATE):
    return [
        amplitude * math.sin(2 * math.pi * hz * i / rate) for i in range(round(seconds * rate))
    ]


def noise(seconds, amplitude=0.1, seed=1):
    rng = random.Random(seed)
    return [rng.uniform(-amplitude, amplitude) for _ in range(round(seconds * RATE))]


def floats(*channels):
    return [array("f", c) for c in channels]


def run(data, *, fmt="wav", source="wav", loopable=False, bpm=None, **out):
    return post.process(
        data, source, OutputSpec("a", fmt=fmt, **out), loopable=loopable, bpm=bpm
    )


@pytest.mark.parametrize("rate", [44100, 48000])
def test_full_scale_sine_reads_minus_3_lufs(rate):
    tone = floats(sine(2, amplitude=1.0, rate=rate))
    assert post.integrated_loudness(tone, rate) == pytest.approx(-3.01, abs=0.1)


def test_gate_ignores_silence():
    tone = sine(3)
    padded = floats(tone + [0.0] * (5 * RATE))
    assert post.integrated_loudness(padded, RATE) == pytest.approx(
        post.integrated_loudness(floats(tone), RATE), abs=0.3
    )  # blocks straddling the end of the tone still pass the gate


@needs_ffmpeg
def test_loudness_agrees_with_ffmpeg(tmp_path):
    left = noise(2, 0.3) + noise(2, 0.02, seed=2)
    right = sine(4, 0.2, hz=100)
    path = tmp_path / "a.wav"
    path.write_bytes(wav(left, right))
    log = subprocess.run(
        ["ffmpeg", "-nostdin", "-i", str(path), "-af", "ebur128", "-f", "null", "-"],
        capture_output=True,
        text=True,
        check=True,
    ).stderr
    reference = float(re.findall(r"I:\s+(-?[\d.]+) LUFS", log)[-1])
    ours = post.integrated_loudness(floats(left, right), RATE)
    assert ours == pytest.approx(reference, abs=0.2)


def test_true_peak_sees_between_samples():
    # A quarter-rate sine sampled 45 degrees off its crests: samples reach only 0.707.
    tone = [math.sin(math.pi / 2 * i + math.pi / 4) for i in range(4000)]
    assert post.true_peak(floats(tone)) == pytest.approx(1.0, abs=0.03)


@pytest.mark.parametrize("target", [-16.0, -23.0])
def test_pp1_loudness_target_and_peak_ceiling(target):
    result = run(wav(sine(3, 0.03)), loudness_lufs=target)
    channels, rate = read(result.data)
    measured = post.integrated_loudness(floats(*channels), rate)
    assert measured == pytest.approx(target, abs=0.5)
    assert result.loudness_lufs == pytest.approx(target, abs=0.5)
    assert 20 * math.log10(post.true_peak(floats(*channels))) <= -1.0
    assert result.warnings == ()


def test_pp1_ceiling_wins_over_target():
    spiky = sine(2, 0.01)
    spiky[1000] = 0.9
    result = run(wav(spiky), loudness_lufs=-16)
    channels, _ = read(result.data)
    assert 20 * math.log10(post.true_peak(floats(*channels))) <= -0.99
    assert result.loudness_lufs < -30
    assert "peak ceiling" in result.warnings[0]


@pytest.mark.parametrize("samples", [[0.0] * RATE, sine(0.2)], ids=["silent", "short"])
def test_unmeasurable_loudness_warns_instead_of_failing(samples):
    result = run(wav(samples), loudness_lufs=-16)
    assert result.loudness_lufs is None
    assert "not normalized" in result.warnings[0]
    assert result.chain == ()


def test_pp2_trim_silence():
    quiet = [0.0003] * RATE  # about -70 dBFS
    result = run(wav(quiet + sine(1, 0.5) + quiet), trim_silence=True)
    (samples,), _ = read(result.data)
    pad = RATE // 100
    assert len(samples) == pytest.approx(RATE + 2 * pad, abs=4)
    assert max(map(abs, samples[: pad - 2])) < 0.001
    assert result.chain == ("trim_silence",)


def test_pp2_silent_clip_is_kept():
    result = run(wav([0.0] * 1000), trim_silence=True)
    assert len(read(result.data)[0][0]) == 1000
    assert result.warnings == ("audio is silent; not trimmed",)


@pytest.mark.parametrize("bpm", [None, 120, 97])
def test_pp3_loop_is_continuous(bpm):
    tone = sine(4.3, 0.4, hz=220.7)
    result = run(wav(tone), loopable=True, bpm=bpm)
    (samples,), _ = read(result.data)
    step = max(abs(b - a) for a, b in zip(tone, tone[1:], strict=False))
    # The jump across the loop point is no bigger than an ordinary sample-to-sample step.
    assert abs(samples[0] - samples[-1]) <= step * 1.5
    assert max(abs(b - a) for a, b in zip(samples, samples[1:], strict=False)) <= step * 2.5
    if bpm:
        beat = 60 * RATE / bpm
        assert len(samples) / beat == pytest.approx(round(len(samples) / beat), abs=1e-3)
        assert abs(len(tone) - len(samples)) <= beat + RATE / 100
    else:
        assert len(samples) == len(tone) - RATE


def test_pp3_tiny_clip_is_not_looped():
    result = run(wav([0.1] * 4), loopable=True)
    assert len(read(result.data)[0][0]) == 4
    assert result.warnings == ("audio is too short to loop",)


@needs_ffmpeg
@pytest.mark.parametrize("fmt", ["ogg", "mp3", "flac"])
def test_pp4_encodes_compressed_formats(fmt):
    result = run(wav(sine(2), sine(2, hz=500)), fmt=fmt)
    assert result.info.fmt == fmt
    assert result.info.duration_s == pytest.approx(2.0, abs=0.05)
    assert result.info.channels == 2
    assert result.chain == (f"encode:{fmt}",)


@needs_ffmpeg
def test_decodes_a_compressed_source():
    ogg = run(wav(sine(1)), fmt="ogg").data
    result = run(ogg, source="ogg")
    assert result.info.fmt == "wav"
    assert result.info.duration_s == pytest.approx(1.0, abs=0.05)
    assert result.chain == ("encode:wav",)


def test_pp5_no_ffmpeg(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(PostProcessError) as error:
        run(wav(sine(0.1)), fmt="ogg")
    assert error.value.code == "ffmpeg_missing"
    assert error.value.hint


@needs_ffmpeg
def test_pp6_resample_and_downmix():
    result = run(wav(sine(1), sine(1)), sample_rate=44100, channels=1)
    assert (result.info.sample_rate, result.info.channels) == (44100, 1)
    assert result.info.duration_s == pytest.approx(1.0, abs=0.005)
    assert result.chain == ("resample:44100", "channels:1")


def test_pp6_upmix_needs_no_ffmpeg(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    result = run(wav(sine(0.1)), channels=2)
    left, right = read(result.data)[0]
    assert left == right


def test_pcm16_survives_a_pass_unchanged():
    data = wav([0.5, -1.0, 0.999, 0.0, 1 / 32767])
    assert read(run(data, channels=1).data) == read(data)


def test_pp7_chain_is_recorded_in_order():
    result = run(
        wav([0.0] * 100 + sine(3), [0.0] * 100 + sine(3)),
        channels=1,
        trim_silence=True,
        loopable=True,
        loudness_lufs=-20,
    )
    assert [step.split(":")[0] for step in result.chain] == [
        "channels",
        "trim_silence",
        "loop_crossfade",
        "loudness",
    ]
    json.dumps(result.chain)


def test_oversized_audio_is_refused(monkeypatch):
    monkeypatch.setattr(post, "MAX_SAMPLES", 100)
    with pytest.raises(PostProcessError) as error:
        run(wav([0.1] * 200), trim_silence=True)
    assert error.value.code == "audio_too_large"
