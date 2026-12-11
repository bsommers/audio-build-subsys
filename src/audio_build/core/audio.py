"""Measure audio files and write WAV incrementally. Pure Python for WAV (G10)."""

from __future__ import annotations

import math
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from array import array
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from types import TracebackType
from typing import BinaryIO, cast

from audio_build.errors import FileExists, PostProcessError
from audio_build.models import VALID_FORMATS, AudioFormat

_PCM, _FLOAT, _EXTENSIBLE = 1, 3, 0xFFFE
_BLOCK_FRAMES = 65536
_CLIP_RUN = 3  # consecutive full-scale samples in one channel
_MAX_DATA_BYTES = 0xFFFFFFFF - 36
_FFMPEG_TIMEOUT_S = 120


@dataclass(frozen=True)
class AudioInfo:
    """Properties measured from the file itself, never from the request (D5)."""

    fmt: AudioFormat
    duration_s: float
    sample_rate: int
    channels: int
    peak_dbfs: float | None  # None = digital silence
    clipped: bool


def probe_audio(path: Path) -> AudioInfo:
    """Measure `path`. WAV is read directly; other formats are decoded with ffmpeg."""
    fmt = path.suffix.lstrip(".").lower()
    if fmt == "wav":
        return _probe_wav(path)
    if fmt not in VALID_FORMATS:
        raise _invalid(f"Unsupported audio file type: {path.name}")
    with tempfile.TemporaryDirectory() as tmp:
        decoded = Path(tmp) / "decoded.wav"
        run_ffmpeg(path, decoded, ["-c:a", "pcm_s16le"])
        return replace(_probe_wav(decoded), fmt=cast(AudioFormat, fmt))


def run_ffmpeg(source: Path, target: Path, options: Sequence[str]) -> None:
    """Convert `source` to `target`. Arguments are a list, never a shell string (X6)."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise PostProcessError(
            f"ffmpeg is required to convert {source.suffix.lstrip('.')} audio",
            code="ffmpeg_missing",
            hint="Install ffmpeg",
        )
    command = [ffmpeg, "-v", "error", "-nostdin"]
    kind = source.suffix.lstrip(".").lower()
    if kind in VALID_FORMATS:  # never let content sniffing pick a playlist demuxer
        command += ["-f", kind]
    command += ["-i", f"file:{source.resolve()}"]
    command += ["-vn", *options, f"file:{target.resolve()}"]
    try:
        subprocess.run(command, check=True, capture_output=True, timeout=_FFMPEG_TIMEOUT_S)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        raise _invalid(f"ffmpeg could not convert {source.name}") from exc


def _invalid(message: str) -> PostProcessError:
    return PostProcessError(message, code="invalid_audio")


def _probe_wav(path: Path) -> AudioInfo:
    with path.open("rb") as handle:
        tag, channels, rate, bits, size = read_header(handle)
        frame = channels * bits // 8
        remaining = size - size % frame
        frames = remaining // frame
        peak = 0.0
        runs = [0] * channels
        clipped = False
        full = 1.0 if tag == _FLOAT else float(2 ** (bits - 1))
        threshold = 1.0 if tag == _FLOAT else full - 1
        while remaining:
            block = handle.read(min(remaining, _BLOCK_FRAMES * frame))
            if not block:
                raise _invalid("WAV data ended early")
            remaining -= len(block)
            samples = decode_samples(block, tag, bits)
            block_peak = max(max(samples), -min(samples))
            peak = max(peak, block_peak)
            if clipped:
                continue
            if block_peak < threshold:
                runs = [0] * channels
                continue
            for channel in range(channels):
                for value in samples[channel::channels]:
                    runs[channel] = runs[channel] + 1 if abs(value) >= threshold else 0
                    if runs[channel] >= _CLIP_RUN:
                        clipped = True
    return AudioInfo(
        fmt="wav",
        duration_s=frames / rate,
        sample_rate=rate,
        channels=channels,
        peak_dbfs=20 * math.log10(peak / full) if peak else None,
        clipped=clipped,
    )


def read_header(handle: BinaryIO) -> tuple[int, int, int, int, int]:
    """Return (format tag, channels, rate, bits, data bytes), positioned at the data."""
    file_size = os.fstat(handle.fileno()).st_size
    riff = handle.read(12)
    if riff[:4] != b"RIFF" or riff[8:12] != b"WAVE":
        raise _invalid("Not a RIFF/WAVE file")
    fmt: tuple[int, int, int, int] | None = None
    while len(head := handle.read(8)) == 8:
        chunk, size = head[:4], int.from_bytes(head[4:], "little")
        if chunk == b"data":
            if fmt is None:
                break
            # A killed writer can leave more or less data than the header says.
            return (*fmt, min(size, file_size - handle.tell()))
        next_chunk = handle.tell() + size + size % 2
        if chunk == b"fmt " and 16 <= size <= 128:
            body = handle.read(size)
            if len(body) < 16:
                break
            tag, channels, rate, _, _, bits = struct.unpack("<HHIIHH", body[:16])
            if tag == _EXTENSIBLE and len(body) >= 26:
                tag = int.from_bytes(body[24:26], "little")
            supported = {_PCM: (8, 16, 24, 32), _FLOAT: (32, 64)}
            if bits not in supported.get(tag, ()) or not 1 <= channels <= 32 or rate == 0:
                raise _invalid(f"Unsupported WAV encoding: tag={tag} bits={bits}")
            fmt = (tag, channels, rate, bits)
        handle.seek(next_chunk)
    raise _invalid("WAV file has no usable fmt/data chunks")


def decode_samples(block: bytes, tag: int, bits: int) -> Sequence[float]:
    """Decode little-endian samples to signed values at the source bit depth."""
    if tag == _PCM and bits == 8:
        return [value - 128 for value in block]
    if tag == _PCM and bits == 24:
        wide = bytearray(len(block) // 3 * 4)
        for byte in range(3):
            wide[byte + 1 :: 4] = block[byte::3]
        return [value >> 8 for value in _array("i", bytes(wide))]
    if tag == _FLOAT:
        samples = _array("f" if bits == 32 else "d", block)
        if not all(map(math.isfinite, samples)):
            raise _invalid("WAV contains non-finite samples")
        return samples
    return _array("h" if bits == 16 else "i", block)


def _array(code: str, data: bytes) -> array:
    values = array(code, data)
    if sys.byteorder == "big":  # pragma: no cover
        values.byteswap()
    return values


class WavWriter:
    """16-bit PCM WAV written as it arrives, with bounded memory (D6).

    The header is patched at least once per second of audio, so a killed process
    leaves a readable file.
    """

    def __init__(
        self, path: Path | str, *, sample_rate: int, channels: int, overwrite: bool = False
    ) -> None:
        self.path = Path(path)
        self._frame_bytes = channels * 2
        self._patch_every = sample_rate * self._frame_bytes
        self._pending = b""
        self._data_bytes = 0
        self._patched = 0
        if overwrite:
            self.path.unlink(missing_ok=True)  # never write through a symlink
        try:
            self._file = self.path.open("xb")
        except FileExistsError as exc:
            raise FileExists(f"Output already exists: {self.path}") from exc
        self._file.write(
            struct.pack(
                "<4sI4s4sIHHIIHH4sI",
                b"RIFF", 36, b"WAVE", b"fmt ", 16, _PCM, channels, sample_rate,
                sample_rate * self._frame_bytes, self._frame_bytes, 16, b"data", 0,
            )
        )  # fmt: skip
        self._file.flush()

    @property
    def frames(self) -> int:
        return self._data_bytes // self._frame_bytes

    def write(self, chunk: bytes) -> None:
        """Append PCM bytes; a partial frame is held until the rest arrives."""
        data = self._pending + chunk
        aligned = len(data) - len(data) % self._frame_bytes
        self._pending = data[aligned:]
        if self._data_bytes + aligned > _MAX_DATA_BYTES:
            raise PostProcessError("WAV output exceeds 4 GiB", code="audio_too_large")
        self._file.write(data[:aligned])
        self._data_bytes += aligned
        if self._data_bytes - self._patched >= self._patch_every:
            self._patch_header()

    def _patch_header(self) -> None:
        self._file.flush()  # data must reach the file before the header claims it
        for offset, value in ((4, 36 + self._data_bytes), (40, self._data_bytes)):
            self._file.seek(offset)
            self._file.write(value.to_bytes(4, "little"))
        self._file.seek(0, os.SEEK_END)
        self._file.flush()
        self._patched = self._data_bytes

    def close(self) -> None:
        if self._file.closed:
            return
        try:
            self._patch_header()
        finally:
            self._file.close()

    def __enter__(self) -> WavWriter:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()
