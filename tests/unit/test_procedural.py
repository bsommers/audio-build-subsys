import hashlib
import io
import json
import subprocess
import sys
import wave
from array import array
from pathlib import Path

import pytest

from audio_build.core.audio import probe_audio
from audio_build.errors import Unsupported, ValidationError
from audio_build.models import AudioRequest, AudioSpec, OutputSpec
from audio_build.providers.base import RunContext
from audio_build.providers.procedural import PRESETS, ProceduralProvider
from audio_build.secrets import SecretSource

GOLDEN = Path(__file__).parents[1] / "fixtures" / "procedural" / "golden.json"


def make(prompt="coin", **spec):
    request = AudioRequest(
        spec=AudioSpec(kind="sfx", prompt=prompt, **spec), out=OutputSpec("a")
    )
    provider = ProceduralProvider()
    return provider.generate(request, RunContext(secrets=SecretSource(env={})))


def digest(raw):
    return hashlib.sha256(raw.data).hexdigest()


def test_golden_hashes():
    """A change here means every user's seeded effects change too."""
    got = {name: digest(make(name, seed=1)[0]) for name in PRESETS}
    assert got == json.loads(GOLDEN.read_text())


def test_same_bytes_in_another_process():
    code = (
        "import hashlib\n"
        "from audio_build.providers.procedural import _render\n"
        "print(hashlib.sha256(_render('explosion', 7, None)).hexdigest())\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert out == digest(make("explosion", seed=7)[0])


@pytest.mark.parametrize("name", sorted(PRESETS))
def test_every_preset_is_audible_unclipped_and_ends_quietly(tmp_path, name):
    (raw,) = make(name)
    path = tmp_path / "a.wav"
    path.write_bytes(raw.data)
    info = probe_audio(path)
    assert -12 < info.peak_dbfs <= -5.9
    assert not info.clipped
    assert info.duration_s == pytest.approx(PRESETS[name].seconds, rel=0.11)
    with wave.open(io.BytesIO(raw.data)) as source:
        samples = array("h", source.readframes(source.getnframes()))
    assert samples[0] == 0
    assert samples[-1] == 0


def test_presets_differ():
    assert len({digest(make(name, seed=1)[0]) for name in PRESETS}) == len(PRESETS)


def test_seed_and_variations():
    first, second = make(variations=2)
    assert first.data != second.data
    assert second.seed == first.seed + 1
    assert make(seed=second.seed)[0].data == second.data  # the recorded seed reproduces it
    assert make()[0].data == first.data
    assert make("another coin")[0].data != first.data
    assert make(seed=2**31 - 1, variations=2)[1].seed == 0


def test_duration_is_honoured(tmp_path):
    path = tmp_path / "a.wav"
    path.write_bytes(make(duration_s=2.5)[0].data)
    assert probe_audio(path).duration_s == pytest.approx(2.5)


@pytest.mark.parametrize(
    ("prompt", "preset"),
    [
        ("Soft UI click", "click"),
        ("coin pickup", "coin"),
        ("player Power-Up!", "powerup"),
        ("level up", "powerup"),
        ("laser shot that hits", "laser"),
    ],
)
def test_preset_from_prompt(prompt, preset):
    assert repr(preset) in make(prompt)[0].provider_meta["note"]


def test_explicit_preset_wins():
    note = make("coin", provider_opts={"preset": "hit"})[0].provider_meta["note"]
    assert "'hit' (from preset)" in note


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"prompt": "a dog barking"}, Unsupported),
        ({"prompt": "whiteboard shipping"}, Unsupported),  # no substring matches
        ({"provider_opts": {"preset": "bark"}}, ValidationError),
        ({"provider_opts": {"volume": 2}}, ValidationError),
        ({"duration_s": 30}, Unsupported),
    ],
)
def test_refusals(kwargs, error):
    with pytest.raises(error):
        make(**kwargs)
