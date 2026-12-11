"""G1-G10: the generate pipeline, against the fake provider."""

import io
import json
import logging
import os
import shutil
import wave
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

import jsonschema
import pytest

from audio_build.config import AppConfig
from audio_build.core.budget import Budget
from audio_build.core.generate import generate
from audio_build.core.usage import UsageLedger
from audio_build.errors import (
    BudgetExceeded,
    FileExists,
    ImageRejected,
    MissingCredential,
    NoAudioReturned,
    PostProcessError,
    ProviderError,
    Unsupported,
    ValidationError,
)
from audio_build.models import AudioRequest, AudioSpec, CostEstimate, OutputSpec, RawAudio
from audio_build.providers.base import RunContext
from audio_build.providers.fake import FakeProvider
from audio_build.providers.registry import ProviderRegistry
from audio_build.secrets import SecretSource

SCHEMA = json.loads(
    (Path(__file__).parents[2] / "schemas" / "audio-result.v1.json").read_text()
)
SECRET = "sk-test-do-not-leak-123456"


class Paid(FakeProvider):
    def __init__(self, usd=0.08, **kwargs):
        super().__init__(**kwargs)
        self.usd = usd

    def estimate(self, req):
        return CostEstimate(usd=self.usd, credits=None, basis="per_track")


class Run:
    def __init__(self, tmp_path, provider=None, **budget):
        self.root = tmp_path / "out"
        self.provider = provider or FakeProvider()
        self.registry = ProviderRegistry()
        self.registry.register("fake", lambda: self.provider, source="test")
        self.slept = []
        self.ledger = UsageLedger(tmp_path / "usage.jsonl")
        self.ctx = RunContext(
            secrets=SecretSource(env={"K": SECRET}, credentials_path=tmp_path / "none.toml"),
            budget=Budget(**{"max_calls": 50, **budget}),
            clock=lambda: 0.0,
            sleep=self.slept.append,
            log=logging.getLogger("test"),
        )

    def __call__(self, path="a", *, out=None, max_cost_usd=None, **spec):
        request = AudioRequest(
            spec=AudioSpec(**{"kind": "sfx", "prompt": "blip", **spec}),
            out=OutputSpec(path, **(out or {})),
            provider="fake",
            max_cost_usd=max_cost_usd,
        )
        return generate(
            request,
            registry=self.registry,
            root=self.root,
            ctx=self.ctx,
            config=AppConfig(providers=MappingProxyType({})),
            ledger=self.ledger,
        )

    def files(self):
        return sorted(p.name for p in self.root.rglob("*") if p.is_file())


def test_g1_writes_file_and_sidecar_with_measured_values(tmp_path):
    run = Run(tmp_path)
    (result,) = run("sfx/blip.wav", duration_s=0.5, seed=3)
    assert result.path == run.root.resolve() / "sfx" / "blip.wav"
    assert (result.duration_s, result.sample_rate, result.channels) == (0.5, 22050, 1)
    assert result.clipped is False and result.peak_dbfs < 0
    sidecar = json.loads(result.sidecar.read_text())
    assert sidecar == result.to_json()
    jsonschema.validate(sidecar, SCHEMA)
    prov = result.provenance
    assert (prov.provider, prov.model, prov.seed) == ("fake", "fake-1", 3)
    assert prov.created_at.startswith("1970-01-01T00:00:00")
    assert len(prov.request_sha256) == 64
    assert any("fake was requested" in w for w in result.warnings)

    (again,) = Run(tmp_path / "second").__call__("b", duration_s=0.5, seed=3)
    assert again.path.read_bytes() == result.path.read_bytes()
    assert again.provenance.request_sha256 == prov.request_sha256  # path is not hashed


def test_g2_variations(tmp_path):
    run = Run(tmp_path, Paid(usd=0.3))
    results = run("ui/click.wav", variations=3)
    assert [r.path.name for r in results] == ["click_1.wav", "click_2.wav", "click_3.wav"]
    assert len(run.files()) == 6
    assert [r.provenance.cost.usd for r in results] == pytest.approx([0.1, 0.1, 0.1])
    assert run.ctx.budget.calls == 3


@pytest.mark.parametrize("variations", [1, 3])
def test_existing_target_fails_before_spending(tmp_path, variations):
    run = Run(tmp_path, Paid())
    run.root.mkdir(parents=True)
    name = "a.wav.audio.json" if variations == 1 else "a_3.wav"
    (run.root / name).write_text("keep")
    with pytest.raises(FileExists):
        run(variations=variations)
    assert run.provider.calls == 0 and run.ctx.budget.calls == 0


def test_g3_empty_audio_leaves_nothing_but_is_still_billed(tmp_path):
    run = Run(tmp_path, Paid(outcomes=["empty"]))
    with pytest.raises(NoAudioReturned):
        run()
    assert run.files() == []
    assert run.ledger.path.read_text().count("\n") == 1


def test_short_batch_keeps_what_was_paid_for(tmp_path):
    class Short(FakeProvider):
        def generate(self, req, ctx):
            return super().generate(req, ctx)[:1]

    (result,) = Run(tmp_path, Short())(variations=2)
    assert result.path.name == "a_1.wav"
    assert any("1 of 2" in w for w in result.warnings)


def test_g4_crash_mid_write_leaves_no_files(tmp_path, monkeypatch):
    run = Run(tmp_path)
    real_fsync, calls = os.fsync, []

    def fail_on_sidecar(fd):
        calls.append(fd)
        if len(calls) == 2:
            raise OSError("disk gone")
        real_fsync(fd)

    monkeypatch.setattr(os, "fsync", fail_on_sidecar)
    with pytest.raises(OSError):
        run()
    assert run.files() == []


def test_g5_retries_with_backoff(tmp_path):
    run = Run(tmp_path, Paid(outcomes=[429, 429]), max_cost_usd=0.1)
    run()
    assert run.provider.calls == 3
    assert run.slept == [1.0, 2.0]
    assert (run.ctx.budget.calls, run.ctx.budget.spent_usd) == (3, pytest.approx(0.08))


@pytest.mark.parametrize(("outcomes", "calls"), [([429, 429, 429], 3), ([400], 1)])
def test_g5_gives_up(tmp_path, outcomes, calls):
    run = Run(tmp_path, FakeProvider(outcomes=outcomes))
    with pytest.raises(ProviderError):
        run()
    assert run.provider.calls == calls and run.files() == []


@pytest.mark.parametrize("usd", [0.08, None])
def test_g6_cost_cap(tmp_path, usd):
    run = Run(tmp_path, Paid(usd=usd))
    with pytest.raises(BudgetExceeded):
        run(max_cost_usd=0.05)
    assert run.provider.calls == 0


def test_g7_call_budget(tmp_path):
    run = Run(tmp_path, max_calls=1)
    run("a")
    with pytest.raises(BudgetExceeded):
        run("b")
    assert run.provider.calls == 1


def test_free_calls_are_not_in_the_ledger(tmp_path):
    run = Run(tmp_path)
    run()
    assert not run.ledger.path.exists()


def test_unwritable_ledger_does_not_lose_paid_audio(tmp_path):
    run = Run(tmp_path, Paid())
    run.ledger = UsageLedger(tmp_path)  # a directory
    (result,) = run()
    assert result.path.exists()
    assert any("usage" in w for w in result.warnings)


def test_g8_clipped_audio_is_flagged(tmp_path):
    class Loud(FakeProvider):
        def generate(self, req, ctx):
            (item,) = super().generate(req, ctx)
            return [replace(item, data=item.data[:44] + b"\xff\x7f" * 100)]

    (result,) = Run(tmp_path, Loud())()
    assert result.clipped is True
    assert any("clipped" in w for w in result.warnings)


def test_undecodable_audio_leaves_nothing(tmp_path):
    class Junk(FakeProvider):
        def generate(self, req, ctx):
            return [RawAudio(data=b"junk", fmt="wav", sample_rate=None, channels=None)]

    run = Run(tmp_path, Junk())
    with pytest.raises(PostProcessError):
        run()
    assert run.files() == []


PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 16
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"0" * 8
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 16


@pytest.mark.parametrize(
    ("content", "error"),
    [
        (PNG, None),
        (WEBP, None),
        (JPEG, None),
        (b"not a png", ImageRejected),
        (PNG + b"0" * (8 * 1024 * 1024), ImageRejected),
        (None, ImageRejected),  # missing
        ("dir", ImageRejected),
    ],
    ids=["png", "webp", "jpeg", "fake", "huge", "missing", "dir"],
)
def test_g9_images(tmp_path, content, error):
    image = tmp_path / "ref.png"
    if content == "dir":
        image.mkdir()
    elif content is not None:
        image.write_bytes(content)
    run = Run(tmp_path)
    if error is None:
        assert run(images=(str(image),))
    else:
        with pytest.raises(error):
            run(images=(str(image),))
        assert run.provider.calls == 0


def test_g9_image_count_and_content_hash(tmp_path):
    image = tmp_path / "ref.png"
    image.write_bytes(PNG)
    run = Run(tmp_path)
    first = run("a", images=(str(image),) * 10)[0].provenance.request_sha256
    with pytest.raises(ValidationError):
        run("b", images=(str(image),) * 11)
    image.write_bytes(PNG + b"changed")
    assert run("c", images=(str(image),) * 10)[0].provenance.request_sha256 != first


def test_g10_missing_credential_on_first_use(tmp_path):
    run = Run(tmp_path, FakeProvider(secret_name="ABSENT"))
    with pytest.raises(MissingCredential):
        run()


def test_secret_in_prompt_is_redacted_from_sidecar_and_result(tmp_path):
    run = Run(tmp_path, FakeProvider(secret_name="K"))
    (result,) = run(prompt=f"blip {SECRET}")
    assert SECRET not in result.sidecar.read_text()
    assert SECRET not in result.to_json_str()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"draft": True},
        {"review": True},
    ],
)
def test_unimplemented_processing_is_refused_not_ignored(tmp_path, kwargs):
    run = Run(tmp_path)
    with pytest.raises(Unsupported):
        run(**kwargs)
    assert run.provider.calls == 0


def test_compressed_output_without_ffmpeg_fails_before_spending(tmp_path, monkeypatch):
    class Mp3(Paid):
        def __init__(self):
            super().__init__()
            self._caps = replace(self.capabilities(), formats=frozenset({"mp3"}))

    monkeypatch.setattr(shutil, "which", lambda name: None)
    run = Run(tmp_path, Mp3())
    with pytest.raises(PostProcessError) as exc:
        run(out={"fmt": "mp3"})
    assert exc.value.code == "ffmpeg_missing" and run.provider.calls == 0


def test_default_context_uses_a_process_wide_call_budget(tmp_path, monkeypatch):
    from audio_build.core import generate as module

    monkeypatch.setattr(module, "_process_budget", None)
    request = AudioRequest(
        spec=AudioSpec(kind="sfx", prompt="x"), out=OutputSpec("a"), provider="fake"
    )
    config = AppConfig(max_calls=1)
    generate(request, root=tmp_path, config=config)
    with pytest.raises(BudgetExceeded):
        generate(replace(request, out=OutputSpec("b")), root=tmp_path, config=config)


def test_pp7_post_processing_reaches_file_and_sidecar(tmp_path):
    out = {"channels": 2, "loudness_lufs": -20}
    (result,) = Run(tmp_path)(out=out, loopable=True, duration_s=3.0)
    steps = [step.split(":")[0] for step in result.provenance.post_chain]
    assert steps == ["channels", "loop_crossfade", "loudness"]
    assert (result.channels, result.duration_s) == (2, pytest.approx(2.25, abs=0.01))
    assert result.loudness_lufs == pytest.approx(-20, abs=0.5)
    sidecar = json.loads(result.sidecar.read_text())
    assert sidecar["provenance"]["post_chain"] == list(result.provenance.post_chain)
    jsonschema.validate(sidecar, SCHEMA)


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_provider_without_the_format_is_converted(tmp_path):
    (result,) = Run(tmp_path)(out={"fmt": "ogg"})
    assert result.path.suffix == ".ogg"
    assert result.path.read_bytes().startswith(b"OggS")
    assert result.provenance.post_chain == ("encode:ogg",)


@pytest.mark.parametrize("out", [{"fmt": "ogg"}, {"sample_rate": 44100}])
def test_pp5_processing_without_ffmpeg_fails_before_spending(tmp_path, monkeypatch, out):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    run = Run(tmp_path)
    with pytest.raises(PostProcessError) as error:
        run(out=out)
    assert error.value.code == "ffmpeg_missing"
    assert run.provider.calls == 0


def test_clipping_in_the_source_is_still_reported_after_normalizing(tmp_path):
    class Clipped(FakeProvider):
        def generate(self, req, ctx):
            buffer = io.BytesIO()
            with wave.open(buffer, "wb") as out:
                out.setnchannels(1)
                out.setsampwidth(2)
                out.setframerate(22050)
                out.writeframes((b"\xff\x7f" * 20 + b"\x01\x80" * 20) * 600)
            return [RawAudio(data=buffer.getvalue(), fmt="wav", sample_rate=22050, channels=1)]

    (result,) = Run(tmp_path, provider=Clipped())(out={"loudness_lufs": -23})
    assert result.peak_dbfs < -1
    assert result.clipped
    assert "audio is clipped at full scale" in result.warnings
