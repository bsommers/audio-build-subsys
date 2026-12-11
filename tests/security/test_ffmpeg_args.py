import io
import shutil
import subprocess
import wave

import pytest

from audio_build.core import post
from audio_build.errors import PostProcessError
from audio_build.models import OutputSpec


def test_x6_ffmpeg_gets_a_fixed_argument_list(monkeypatch):
    calls = []

    def record(command, **kwargs):
        calls.append((command, kwargs))
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(shutil, "which", lambda name: "/usr/bin/ffmpeg")
    monkeypatch.setattr(subprocess, "run", record)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(8000)
        out.writeframes(bytes(200))
    with pytest.raises(PostProcessError):
        post.process(buffer.getvalue(), "wav", OutputSpec("a; rm -rf x", fmt="ogg"))
    ((command, kwargs),) = calls
    assert isinstance(command, list)
    assert not kwargs.get("shell")
    assert kwargs["timeout"] > 0
    # Caller-chosen names never reach ffmpeg: it only sees our temporary files.
    assert not any("rm -rf" in part for part in command)
