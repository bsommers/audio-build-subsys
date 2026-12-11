"""Audio probe and the incremental WAV writer (L4, D5, D6, D11)."""

import math
import shutil
import struct
import subprocess
import wave

import pytest

from audio_build.core.audio import WavWriter, probe_audio
from audio_build.errors import FileExists, PostProcessError


def pcm16(*samples):
    return struct.pack(f"<{len(samples)}h", *samples)


def write_wav(path, data, *, rate=8000, channels=1, width=2):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(data)
    return path


def raw_wav(path, tag, bits, data, channels=1, rate=8000):
    block = channels * bits // 8
    fmt = struct.pack("<HHIIHH", tag, channels, rate, rate * block, block, bits)
    body = b"WAVEfmt " + struct.pack("<I", 16) + fmt + b"data" + struct.pack("<I", len(data))
    path.write_bytes(b"RIFF" + struct.pack("<I", len(body) + len(data)) + body + data)
    return path


def test_probe_measures_duration_rate_channels_and_peak(tmp_path):
    data = pcm16(*([0, 0] * 3999 + [16384, -16384]))
    info = probe_audio(write_wav(tmp_path / "a.wav", data, channels=2))
    assert (info.fmt, info.sample_rate, info.channels) == ("wav", 8000, 2)
    assert info.duration_s == pytest.approx(0.5)
    assert info.peak_dbfs == pytest.approx(20 * math.log10(0.5))
    assert info.clipped is False


def test_probe_silence_has_no_peak(tmp_path):
    assert probe_audio(write_wav(tmp_path / "a.wav", pcm16(0, 0))).peak_dbfs is None


@pytest.mark.parametrize(
    ("samples", "channels", "clipped"),
    [
        ((32767, 32767, 32767), 1, True),
        ((-32768, -32768, -32768), 1, True),
        ((32767, 32767, 0, 32767), 1, False),
        ((32767, 0, 32767, 0, 32767, 0), 2, True),
        ((32767, 32767, 32767, 32767, 0, 0), 2, False),
    ],
)
def test_clipping_is_three_consecutive_full_scale_samples_per_channel(
    tmp_path, samples, channels, clipped
):
    path = write_wav(tmp_path / "a.wav", pcm16(*samples), channels=channels)
    assert probe_audio(path).clipped is clipped


def test_clipping_run_spanning_read_blocks(tmp_path):
    samples = [0] * 65535 + [32767] * 3
    assert probe_audio(write_wav(tmp_path / "a.wav", pcm16(*samples))).clipped is True


@pytest.mark.parametrize(
    ("tag", "bits", "data"),
    [
        (1, 8, bytes([128, 192])),
        (1, 24, b"\x00\x00\x00" + (4194304).to_bytes(3, "little")),
        (1, 32, struct.pack("<2i", 0, -(2**30))),
        (3, 32, struct.pack("<2f", 0.0, -0.5)),
        (3, 64, struct.pack("<2d", 0.0, 0.5)),
    ],
)
def test_probe_other_sample_formats(tmp_path, tag, bits, data):
    info = probe_audio(raw_wav(tmp_path / "a.wav", tag, bits, data))
    assert info.peak_dbfs == pytest.approx(20 * math.log10(0.5))
    assert info.duration_s == pytest.approx(2 / 8000)


@pytest.mark.parametrize(
    "content",
    [b"", b"not audio", b"RIFF\x04\x00\x00\x00WAVE"],
)
def test_probe_rejects_malformed_wav(tmp_path, content):
    path = tmp_path / "a.wav"
    path.write_bytes(content)
    with pytest.raises(PostProcessError) as exc:
        probe_audio(path)
    assert exc.value.code == "invalid_audio"


def test_probe_rejects_non_finite_float(tmp_path):
    with pytest.raises(PostProcessError):
        probe_audio(raw_wav(tmp_path / "a.wav", 3, 32, struct.pack("<f", float("nan"))))


def test_probe_non_wav_without_ffmpeg(tmp_path, monkeypatch):
    (tmp_path / "a.mp3").write_bytes(b"ID3")
    monkeypatch.setattr(shutil, "which", lambda name: None)
    with pytest.raises(PostProcessError) as exc:
        probe_audio(tmp_path / "a.mp3")
    assert exc.value.code == "ffmpeg_missing"


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_probe_decodes_compressed_audio_with_ffmpeg(tmp_path):
    src = write_wav(tmp_path / "a.wav", pcm16(*([8000, -8000] * 4000)))
    subprocess.run(
        ["ffmpeg", "-v", "error", "-nostdin", "-i", str(src), str(tmp_path / "a.flac")],
        check=True,
    )
    info = probe_audio(tmp_path / "a.flac")
    assert (info.fmt, info.sample_rate, info.channels) == ("flac", 8000, 1)
    assert info.duration_s == pytest.approx(1.0)


def test_l4_odd_length_chunks_stay_frame_aligned(tmp_path):
    data = pcm16(*range(100))  # 50 stereo frames
    path = tmp_path / "a.wav"
    with WavWriter(path, sample_rate=48000, channels=2) as writer:
        for start in range(0, len(data), 7):
            writer.write(data[start : start + 7])
        writer.write(b"\x01")  # trailing partial frame is dropped
    assert writer.frames == 50
    with wave.open(str(path), "rb") as w:
        assert w.getnframes() == 50
        assert w.readframes(50) == data


def test_writer_header_is_readable_before_close(tmp_path):
    path = tmp_path / "a.wav"
    writer = WavWriter(path, sample_rate=8000, channels=1)
    writer.write(pcm16(*([1] * 12000)))  # 1.5 s
    assert probe_audio(path).duration_s >= 1.0
    writer.close()
    writer.close()  # idempotent
    assert probe_audio(path).duration_s == pytest.approx(1.5)


def test_writer_refuses_existing_file(tmp_path):
    path = tmp_path / "a.wav"
    path.write_bytes(b"keep")
    with pytest.raises(FileExists):
        WavWriter(path, sample_rate=8000, channels=1)
    assert path.read_bytes() == b"keep"
    WavWriter(path, sample_rate=8000, channels=1, overwrite=True).close()
    assert probe_audio(path).duration_s == 0
