"""L11: a WAV stays readable when the writing process is killed."""

import subprocess
import sys

import pytest

from audio_build.core.audio import probe_audio

pytestmark = pytest.mark.stress

CHILD = """
import sys, time
from audio_build.core.audio import WavWriter
writer = WavWriter(sys.argv[1], sample_rate=8000, channels=1)
writer.write(b"\\x01\\x00" * 20000)
print("ready", flush=True)
time.sleep(60)
"""


def test_l11_kill_9_leaves_readable_wav(tmp_path):
    path = tmp_path / "a.wav"
    with subprocess.Popen(
        [sys.executable, "-c", CHILD, str(path)], stdout=subprocess.PIPE, text=True
    ) as child:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "ready"
        child.kill()
    assert probe_audio(path).duration_s >= 2.0
