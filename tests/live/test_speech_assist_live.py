"""LV6 (gemini-tts) and LV8 (assist draft + review): real calls, a few cents.

Run with AUDIO_BUILD_LIVE=1. Spends a little of the owner's credit, so ask first.
"""

import os

import pytest

from audio_build.assist import draft, review
from audio_build.core.generate import generate
from audio_build.core.usage import UsageLedger
from audio_build.models import AudioRequest, AudioSpec, OutputSpec
from audio_build.providers.base import RunContext
from audio_build.secrets import SecretSource

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.environ.get("AUDIO_BUILD_LIVE") != "1", reason="costs credits"),
]


def test_lv6_one_voice_line(tmp_path):
    spec = AudioSpec(kind="speech", prompt="Say calmly", script="Welcome back. Build passed.")
    [result] = generate(
        AudioRequest(spec=spec, out=OutputSpec("line")),
        root=tmp_path,
        ledger=UsageLedger(tmp_path / "usage.jsonl"),
    )
    assert result.provenance.provider == "gemini-tts"
    assert 1.0 < result.duration_s < 10.0
    assert not result.clipped


def test_lv8_draft_then_review(tmp_path):
    ctx = RunContext(secrets=SecretSource())
    ledger = UsageLedger(tmp_path / "usage.jsonl")
    drafted = draft("short victory fanfare for a puzzle game", ctx, kind="stinger", ledger=ledger)
    assert drafted.prompt
    spec = AudioSpec(kind="speech", prompt="Say proudly", script="You win!")
    [made] = generate(
        AudioRequest(spec=spec, out=OutputSpec("win")), root=tmp_path, ledger=ledger
    )
    judged = review(made.path, "a voice saying 'You win!' proudly", ctx, ledger=ledger)
    assert 1 <= judged.score <= 5
    assert judged.has_vocals
