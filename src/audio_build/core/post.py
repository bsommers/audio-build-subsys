"""Post-processing: resample, remix, trim, loop, normalize loudness and encode.

Pure Python on 32-bit float samples; ffmpeg is used only to resample and to read or
write compressed formats (G10). Processed WAV output is 16-bit PCM.
"""

from __future__ import annotations

import math
import sys
import tempfile
from array import array
from dataclasses import dataclass, replace
from pathlib import Path

from audio_build.core.audio import (
    AudioInfo,
    WavWriter,
    decode_samples,
    probe_audio,
    read_header,
    run_ffmpeg,
)
from audio_build.errors import PostProcessError
from audio_build.models import AudioFormat, OutputSpec

Channels = list["array[float]"]

# About 10 minutes of 48 kHz stereo (230 MB as float32): the memory bound for a clip (G7).
MAX_SAMPLES = 60_000_000
_BLOCK_FRAMES = 65536
_SILENCE = 10 ** (-60 / 20)
_TRIM_PAD_S = 0.01
_MIN_FADE_S = 0.01
_DEFAULT_FADE_S = 1.0
_TAIL_SILENCE = 10 ** (-45 / 20)  # a generated clip fades out rather than stopping
_TAIL_PAD_S = 0.2
_FADE_IN_S = 0.02
_FADE_OUT_S = 0.1
_ENCODERS: dict[str, tuple[str, ...]] = {
    "mp3": ("-c:a", "libmp3lame", "-q:a", "2"),
    "ogg": ("-c:a", "libvorbis", "-q:a", "6"),
    "flac": ("-c:a", "flac"),
}


@dataclass(frozen=True)
class PostResult:
    data: bytes
    info: AudioInfo  # measured from the encoded output
    loudness_lufs: float | None  # of the PCM before encoding; None if not normalized
    chain: tuple[str, ...]  # steps applied, in order
    warnings: tuple[str, ...]


def needs_processing(out: OutputSpec, source_fmt: AudioFormat, *, loopable: bool) -> bool:
    return (
        loopable
        or out.trim_silence
        or out.loudness_lufs is not None
        or out.sample_rate is not None
        or out.channels is not None
        or out.fmt != source_fmt
    )


def process(
    data: bytes,
    source_fmt: AudioFormat,
    out: OutputSpec,
    *,
    loopable: bool = False,
    bpm: int | None = None,
) -> PostResult:
    """Apply the processing `out` asks for to encoded audio `data`."""
    chain: list[str] = []
    warnings: list[str] = []
    loudness = None
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / f"source.{source_fmt}"
        source.write_bytes(data)
        channels, rate = _load(source, out.sample_rate, chain, Path(tmp))

        if out.channels is not None and out.channels != len(channels):
            channels = _remix(channels, out.channels)
            chain.append(f"channels:{out.channels}")
        if out.trim_silence:
            channels = _trim(channels, rate, chain, warnings)
        if loopable:
            channels = _loop(channels, rate, bpm, chain, warnings)
            if out.fmt == "mp3":
                warnings.append("mp3 adds encoder padding, so the loop will not be gapless")
        if out.loudness_lufs is not None:
            loudness = _normalize(
                channels, rate, out.loudness_lufs, out.peak_dbtp, chain, warnings
            )

        processed = Path(tmp) / "processed.wav"
        _write_wav(processed, channels, rate)
        result = processed
        if out.fmt != "wav":
            result = Path(tmp) / f"result.{out.fmt}"
            run_ffmpeg(processed, result, _ENCODERS[out.fmt])
        if out.fmt != source_fmt or out.fmt != "wav":  # lossy re-encodes are recorded
            chain.append(f"encode:{out.fmt}")
        return PostResult(
            data=result.read_bytes(),
            info=probe_audio(result),
            loudness_lufs=loudness,
            chain=tuple(chain),
            warnings=tuple(warnings),
        )


def finish(
    data: bytes,
    source_fmt: AudioFormat,
    out: OutputSpec,
    *,
    loopable: bool = False,
    bpm: int | None = None,
) -> PostResult:
    """Measure `data`, and process it only if `out` asks for something."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"source.{source_fmt}"
        path.write_bytes(data)
        source = probe_audio(path)
    if not needs_processing(out, source_fmt, loopable=loopable):
        return PostResult(data, source, None, (), ())
    done = process(data, source_fmt, out, loopable=loopable, bpm=bpm)
    if source.clipped:  # processing can hide clipping but not undo it (D11)
        done = replace(done, info=replace(done.info, clipped=True))
    return done


def tail(data: bytes, source_fmt: AudioFormat, seconds: float, out_fmt: AudioFormat) -> bytes:
    """The last `seconds` of the audible part of `data`, with short fades (a stinger)."""
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / f"source.{source_fmt}"
        source.write_bytes(data)
        channels, rate = _load(source, None, [], Path(tmp))
        end = len(channels[0])
        while end and all(abs(c[end - 1]) < _TAIL_SILENCE for c in channels):
            end -= 1
        end = min(len(channels[0]), (end or len(channels[0])) + round(_TAIL_PAD_S * rate))
        channels = [c[max(0, end - round(seconds * rate)) : end] for c in channels]
        frames = len(channels[0])
        for samples in channels:
            for length, edge, step in ((_FADE_IN_S, 0, 1), (_FADE_OUT_S, frames - 1, -1)):
                fade = min(round(length * rate), frames)
                for i in range(fade):
                    samples[edge + step * i] *= i / fade
        result = Path(tmp) / "tail.wav"
        _write_wav(result, channels, rate)
        if out_fmt != "wav":
            encoded = Path(tmp) / f"result.{out_fmt}"
            run_ffmpeg(result, encoded, _ENCODERS[out_fmt])
            result = encoded
        return result.read_bytes()


def integrated_loudness(channels: Channels, rate: int) -> float | None:
    """ITU-R BS.1770-4 gated loudness in LUFS for mono or stereo.

    None if the clip is shorter than one 400 ms block or everything is gated out.
    """
    hop = round(rate / 10)
    hops = len(channels[0]) // hop
    energy = [0.0] * hops
    shelf, highpass = _k_weighting(rate)
    for samples in channels:
        b0, b1, b2, a1, a2 = shelf
        c0, c1, c2, d1, d2 = highpass
        s1 = s2 = t1 = t2 = 0.0
        for index in range(hops):
            total = 0.0
            for x in samples[index * hop : (index + 1) * hop]:
                y = b0 * x + s1
                s1 = b1 * x - a1 * y + s2
                s2 = b2 * x - a2 * y
                z = c0 * y + t1
                t1 = c1 * y - d1 * z + t2
                t2 = c2 * y - d2 * z
                total += z * z
            energy[index] += total
    blocks = [sum(energy[i : i + 4]) / (4 * hop) for i in range(hops - 3)]
    gated = [b for b in blocks if b > 0 and _lufs(b) > -70.0]
    if not gated:
        return None
    relative = _lufs(sum(gated) / len(gated)) - 10.0
    gated = [b for b in gated if _lufs(b) > relative]
    return _lufs(sum(gated) / len(gated))


def true_peak(channels: Channels) -> float:
    """Largest absolute value of the 4x oversampled signal (linear)."""
    phases = [_interpolator(p / 4) for p in (1, 2, 3)]
    headroom = max(sum(map(abs, taps)) for taps in phases)
    best = max((max(max(c), -min(c)) for c in channels if c), default=0.0)
    for samples in channels:
        padded = array("f", bytes(4 * 5)) + samples + array("f", bytes(4 * 6))
        for start in range(0, len(samples), 64):
            window = padded[start : start + 64 + 11]
            if max(max(window), -min(window)) * headroom <= best:
                continue  # no interpolated value here can exceed the best so far
            for first in range(len(window) - 11):
                part = window[first : first + 12]
                for taps in phases:
                    value = abs(sum(map(float.__mul__, taps, part)))
                    if value > best:
                        best = value
    return best


def _interpolator(offset: float) -> list[float]:
    """Hann-windowed sinc taps for the point `offset` samples after taps[5]."""
    taps = []
    for k in range(-5, 7):
        t = offset - k
        window = 0.5 + 0.5 * math.cos(math.pi * t / 6)
        taps.append(math.sin(math.pi * t) / (math.pi * t) * window)
    gain = sum(taps)
    return [tap / gain for tap in taps]


def _lufs(mean_square: float) -> float:
    return -0.691 + 10 * math.log10(mean_square)


def _k_weighting(rate: int) -> tuple[tuple[float, ...], tuple[float, ...]]:
    """The two BS.1770 biquads (b0, b1, b2, a1, a2) re-derived for any sample rate."""
    k = math.tan(math.pi * 1681.974450955533 / rate)
    q = 0.7071752369554196
    vh = 10 ** (3.999843853973347 / 20)
    vb = vh**0.4996667741545416
    a0 = 1 + k / q + k * k
    shelf = (
        (vh + vb * k / q + k * k) / a0,
        2 * (k * k - vh) / a0,
        (vh - vb * k / q + k * k) / a0,
        2 * (k * k - 1) / a0,
        (1 - k / q + k * k) / a0,
    )
    k = math.tan(math.pi * 38.13547087602444 / rate)
    q = 0.5003270373238773
    a0 = 1 + k / q + k * k
    highpass = (1.0, -2.0, 1.0, 2 * (k * k - 1) / a0, (1 - k / q + k * k) / a0)
    return shelf, highpass


def _load(
    source: Path, sample_rate: int | None, chain: list[str], tmp: Path
) -> tuple[Channels, int]:
    """Read `source` as per-channel floats in [-1, 1], resampled if asked."""
    path = source
    if source.suffix != ".wav":
        path = tmp / "decoded.wav"
        run_ffmpeg(source, path, ["-c:a", "pcm_f32le"])
    with path.open("rb") as handle:
        rate = read_header(handle)[2]
    if sample_rate is not None and sample_rate != rate:
        resampled = tmp / "resampled.wav"
        run_ffmpeg(path, resampled, ["-ar", str(int(sample_rate)), "-c:a", "pcm_f32le"])
        path = resampled
        chain.append(f"resample:{sample_rate}")

    with path.open("rb") as handle:
        tag, count, rate, bits, size = read_header(handle)
        frame = count * bits // 8
        remaining = size - size % frame
        if remaining // (bits // 8) > MAX_SAMPLES:
            raise PostProcessError("Audio is too long to post-process", code="audio_too_large")
        if count > 2:
            raise PostProcessError(
                f"Cannot post-process {count}-channel audio", code="invalid_audio"
            )
        full = 1.0 if tag == 3 else float(2 ** (bits - 1))  # tag 3 = IEEE float
        channels: Channels = [array("f") for _ in range(count)]
        while remaining:
            block = handle.read(min(remaining, _BLOCK_FRAMES * frame))
            if not block:
                raise PostProcessError("WAV data ended early", code="invalid_audio")
            remaining -= len(block)
            samples = decode_samples(block, tag, bits)
            for index, channel in enumerate(channels):
                channel.extend([value / full for value in samples[index::count]])
    if not channels[0]:
        raise PostProcessError("Audio has no samples", code="invalid_audio")
    return channels, rate


def _remix(channels: Channels, count: int) -> Channels:
    if count == 1:
        return [array("f", [(a + b) / 2 for a, b in zip(*channels, strict=True)])]
    return [channels[0], array("f", channels[0])]


def _trim(channels: Channels, rate: int, chain: list[str], warnings: list[str]) -> Channels:
    """Cut leading and trailing audio below -60 dBFS, keeping a 10 ms margin."""
    frames = len(channels[0])

    def loud(index: int) -> bool:
        return any(abs(c[index]) >= _SILENCE for c in channels)

    first = next((i for i in range(frames) if loud(i)), None)
    if first is None:
        warnings.append("audio is silent; not trimmed")
        return channels
    last = next(i for i in range(frames - 1, -1, -1) if loud(i))
    pad = math.ceil(_TRIM_PAD_S * rate)
    start, end = max(0, first - pad), min(frames, last + 1 + pad)
    chain.append("trim_silence")
    return [c[start:end] for c in channels]


def _loop(
    channels: Channels, rate: int, bpm: int | None, chain: list[str], warnings: list[str]
) -> Channels:
    """Fade the tail into the head, so the last sample runs straight into the first.

    The loop keeps the original downbeat; with `bpm` its length is a whole number of beats.
    """
    frames = len(channels[0])
    minimum = math.ceil(_MIN_FADE_S * rate)
    length = 0
    if bpm:
        beat = 60 * rate / bpm
        length = round(math.floor((frames - minimum) / beat) * beat)
    if length > 0:
        fade = min(frames - length, length)
    else:
        fade = min(round(_DEFAULT_FADE_S * rate), frames // 4)
        length = frames - fade
    if fade < 2:
        warnings.append("audio is too short to loop")
        return channels
    gains = [
        (math.sin(math.pi / 2 * i / fade), math.cos(math.pi / 2 * i / fade)) for i in range(fade)
    ]
    looped = []
    for samples in channels:
        out = samples[:length]
        for i, (head, tail) in enumerate(gains):
            out[i] = samples[i] * head + samples[length + i] * tail
        looped.append(out)
    chain.append(f"loop_crossfade:{fade / rate:.3f}s")
    return looped


def _normalize(
    channels: Channels,
    rate: int,
    target: float,
    ceiling_dbtp: float,
    chain: list[str],
    warnings: list[str],
) -> float | None:
    """Apply one static gain toward `target`, never past the true-peak ceiling."""
    measured = integrated_loudness(channels, rate)
    if measured is None:
        warnings.append("loudness not normalized: audio is silent or shorter than 400 ms")
        return None
    gain_db = target - measured
    limit_db = ceiling_dbtp - 20 * math.log10(true_peak(channels))
    if gain_db > limit_db:
        gain_db = limit_db
        warnings.append(
            f"loudness is {measured + gain_db:.1f} LUFS, not {target:g}: "
            f"limited by the {ceiling_dbtp:g} dBTP peak ceiling"
        )
    gain = 10 ** (gain_db / 20)
    for samples in channels:  # in place, a block at a time, to bound memory
        for start in range(0, len(samples), _BLOCK_FRAMES):
            block = samples[start : start + _BLOCK_FRAMES]
            samples[start : start + _BLOCK_FRAMES] = array("f", [v * gain for v in block])
    chain.append(f"loudness:{target:g}LUFS:gain={gain_db:+.2f}dB")
    return measured + gain_db


def _write_wav(path: Path, channels: Channels, rate: int) -> None:
    count = len(channels)
    with WavWriter(path, sample_rate=rate, channels=count) as writer:
        for start in range(0, len(channels[0]), _BLOCK_FRAMES):
            parts = [c[start : start + _BLOCK_FRAMES] for c in channels]
            block = array("h", bytes(2 * count * len(parts[0])))
            for index, part in enumerate(parts):
                block[index::count] = array(
                    "h", [max(-32768, min(32767, round(v * 32768))) for v in part]
                )
            if sys.byteorder == "big":  # pragma: no cover
                block.byteswap()
            writer.write(block.tobytes())
