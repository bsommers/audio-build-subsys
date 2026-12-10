"""AudioSink protocol for realtime playback."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class AudioSink(Protocol):
    """Non-blocking PCM audio output sink."""

    def start(self, sample_rate: int, channels: int) -> None: ...

    def write(self, pcm: bytes) -> None: ...

    def close(self) -> None: ...
