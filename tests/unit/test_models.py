from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import jsonschema
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from audio_build.config import AppConfig, load_config
from audio_build.errors import (
    AudioBuildError,
    BudgetExceeded,
    ContentFiltered,
    FileExists,
    ImageRejected,
    ManifestError,
    MissingCredential,
    NoAudioReturned,
    PathEscape,
    PostProcessError,
    ProviderError,
    RegistryError,
    StreamStalled,
    Unsupported,
    ValidationError,
)
from audio_build.models import (
    VALID_FORMATS,
    VALID_KINDS,
    AudioRequest,
    AudioResult,
    AudioSpec,
    CostEstimate,
    LiveConfig,
    OutputSpec,
    Provenance,
    WeightedPrompt,
)

SCHEMAS_DIR = Path(__file__).resolve().parents[2] / "schemas"


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field_name", "min_val", "max_val", "is_int"),
    [
        ("duration_s", 0.1, 600.0, False),
        ("bpm", 40, 240, True),
        ("seed", 0, 2147483647, True),
        ("variations", 1, 4, True),
    ],
)
def test_m1_audio_spec_numeric_boundaries(
    field_name: str,
    min_val: float | int,
    max_val: float | int,
    is_int: bool,
) -> None:
    step = 1 if is_int else 0.01
    below = min_val - step
    above = max_val + step

    ok_min = AudioSpec(kind="music", prompt="calm piano", **{field_name: min_val})
    ok_max = AudioSpec(kind="music", prompt="calm piano", **{field_name: max_val})
    assert getattr(ok_min, field_name) == min_val
    assert getattr(ok_max, field_name) == max_val

    with pytest.raises(ValidationError):
        AudioSpec(kind="music", prompt="calm piano", **{field_name: below})
    with pytest.raises(ValidationError):
        AudioSpec(kind="music", prompt="calm piano", **{field_name: above})
    with pytest.raises(ValidationError):
        AudioSpec(kind="music", prompt="calm piano", **{field_name: True})
    if not is_int:
        for bad_float in (math.nan, math.inf, -math.inf):
            with pytest.raises(ValidationError):
                AudioSpec(kind="music", prompt="calm piano", **{field_name: bad_float})


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field_name", "min_val", "max_val", "is_int"),
    [
        ("sample_rate", 8000, 192000, True),
        ("channels", 1, 2, True),
        ("loudness_lufs", -70.0, -1.0, False),
        ("peak_dbtp", -20.0, 0.0, False),
    ],
)
def test_m1_output_spec_numeric_boundaries(
    field_name: str,
    min_val: float | int,
    max_val: float | int,
    is_int: bool,
) -> None:
    step = 1 if is_int else 0.1
    below = min_val - step
    above = max_val + step

    ok_min = OutputSpec(path="out.wav", **{field_name: min_val})
    ok_max = OutputSpec(path="out.wav", **{field_name: max_val})
    assert getattr(ok_min, field_name) == min_val
    assert getattr(ok_max, field_name) == max_val

    with pytest.raises(ValidationError):
        OutputSpec(path="out.wav", **{field_name: below})
    with pytest.raises(ValidationError):
        OutputSpec(path="out.wav", **{field_name: above})
    with pytest.raises(ValidationError):
        OutputSpec(path="out.wav", **{field_name: False})
    if not is_int:
        for bad_float in (math.nan, math.inf, -math.inf):
            with pytest.raises(ValidationError):
                OutputSpec(path="out.wav", **{field_name: bad_float})


@pytest.mark.unit
def test_m1_audio_request_max_cost_boundaries() -> None:
    spec = AudioSpec(kind="sfx", prompt="click")
    out = OutputSpec(path="click.wav")
    assert AudioRequest(spec=spec, out=out, max_cost_usd=0.0).max_cost_usd == 0.0
    assert AudioRequest(spec=spec, out=out, max_cost_usd=10.5).max_cost_usd == 10.5
    with pytest.raises(ValidationError):
        AudioRequest(spec=spec, out=out, max_cost_usd=-0.01)
    with pytest.raises(ValidationError):
        AudioRequest(spec=spec, out=out, max_cost_usd=True)
    with pytest.raises(ValidationError):
        AudioRequest(spec=spec, out=out, max_cost_usd=math.nan)


@pytest.mark.unit
@pytest.mark.parametrize(
    ("field_name", "min_val", "max_val", "is_int"),
    [
        ("bpm", 60, 200, True),
        ("density", 0.0, 1.0, False),
        ("brightness", 0.0, 1.0, False),
        ("guidance", 0.0, 6.0, False),
        ("temperature", 0.0, 3.0, False),
        ("top_k", 1, 1000, True),
        ("seed", 0, 2147483647, True),
    ],
)
def test_m1_live_config_numeric_boundaries(
    field_name: str,
    min_val: float | int,
    max_val: float | int,
    is_int: bool,
) -> None:
    step = 1 if is_int else 0.01
    assert getattr(LiveConfig(**{field_name: min_val}), field_name) == min_val
    assert getattr(LiveConfig(**{field_name: max_val}), field_name) == max_val

    with pytest.raises(ValidationError):
        LiveConfig(**{field_name: min_val - step})
    with pytest.raises(ValidationError):
        LiveConfig(**{field_name: max_val + step})
    with pytest.raises(ValidationError):
        LiveConfig(**{field_name: True})
    if not is_int:
        for bad_float in (math.nan, math.inf, -math.inf):
            with pytest.raises(ValidationError):
                LiveConfig(**{field_name: bad_float})


@pytest.mark.unit
def test_m1_weighted_prompt_boundaries() -> None:
    assert WeightedPrompt(text="piano", weight=-10.0).weight == -10.0
    assert WeightedPrompt(text="piano", weight=10.0).weight == 10.0
    with pytest.raises(ValidationError):
        WeightedPrompt(text="piano", weight=-10.01)
    with pytest.raises(ValidationError):
        WeightedPrompt(text="piano", weight=10.01)
    with pytest.raises(ValidationError):
        WeightedPrompt(text="piano", weight=0.0)
    with pytest.raises(ValidationError):
        WeightedPrompt(text="piano", weight=True)
    with pytest.raises(ValidationError):
        WeightedPrompt(text="   ", weight=1.0)


@pytest.mark.unit
def test_m2_kind_specific_and_count_validations() -> None:
    # lyrics only allowed with kind == "song"
    ok_song = AudioSpec(kind="song", prompt="indie rock", lyrics="la la la")
    assert ok_song.lyrics == "la la la"
    for kind in VALID_KINDS:
        if kind != "song":
            with pytest.raises(ValidationError):
                AudioSpec(kind=kind, prompt="test prompt", lyrics="forbidden")

    # voice / script only allowed with kind == "speech"
    ok_speech = AudioSpec(kind="speech", prompt="warm narrator", voice="Kore", script="Hello")
    assert ok_speech.voice == "Kore"
    for kind in VALID_KINDS:
        if kind != "speech":
            with pytest.raises(ValidationError):
                AudioSpec(kind=kind, prompt="test prompt", voice="Kore")
            with pytest.raises(ValidationError):
                AudioSpec(kind=kind, prompt="test prompt", script="Hello")

    # variations 0 and 5 rejected
    with pytest.raises(ValidationError):
        AudioSpec(kind="sfx", prompt="blip", variations=0)
    with pytest.raises(ValidationError):
        AudioSpec(kind="sfx", prompt="blip", variations=5)

    # images: 10 ok, 11 rejected
    ok_imgs = AudioSpec(
        kind="music",
        prompt="ambient",
        images=tuple(f"img_{i}.png" for i in range(10)),
    )
    assert len(ok_imgs.images) == 10
    with pytest.raises(ValidationError):
        AudioSpec(
            kind="music",
            prompt="ambient",
            images=tuple(f"img_{i}.png" for i in range(11)),
        )


@pytest.mark.unit
def test_m3_audio_result_and_error_json_schemas() -> None:
    result_schema = json.loads((SCHEMAS_DIR / "audio-result.v1.json").read_text(encoding="utf-8"))
    error_schema = json.loads((SCHEMAS_DIR / "error.v1.json").read_text(encoding="utf-8"))

    result = AudioResult(
        path=Path("/tmp/out/sfx/click.wav"),
        fmt="wav",
        duration_s=0.42,
        sample_rate=44100,
        channels=1,
        peak_dbfs=-1.5,
        loudness_lufs=-16.0,
        clipped=False,
        provenance=Provenance(
            provider="procedural",
            model="sfxr-v1",
            kind="sfx",
            prompt="soft UI click",
            lyrics=None,
            seed=42,
            request_sha256="a" * 64,
            created_at="2026-12-09T16:15:00Z",
            cost=CostEstimate(usd=0.0, credits=0.0, basis="free"),
            watermark=None,
            license_ref="procedural-cc0",
            tool_version="0.1.0",
            post_chain=("trim_silence", "loudness(-16.0)"),
        ),
        sidecar=Path("/tmp/out/sfx/click.wav.audio.json"),
        warnings=("Routed sfx -> procedural (offline default)",),
    )

    payload = result.to_json()
    jsonschema.validate(instance=payload, schema=result_schema)

    serialized = result.to_json_str()
    reparsed = json.loads(serialized)
    assert list(reparsed.keys()) == sorted(reparsed.keys())

    errors: list[tuple[AudioBuildError, int]] = [
        (ValidationError("bad field"), 2),
        (Unsupported("not supported", provider="lyria"), 2),
        (PathEscape("escaped"), 2),
        (FileExists("exists"), 2),
        (ImageRejected("too big"), 2),
        (ManifestError("bad toml"), 2),
        (RegistryError("dup id"), 2),
        (MissingCredential("no key", provider="lyria"), 3),
        (ContentFiltered("blocked", provider="lyria"), 4),
        (NoAudioReturned("empty", provider="lyria"), 5),
        (ProviderError("rate limit", retryable=True, provider="lyria"), 5),
        (PostProcessError("no ffmpeg", code="ffmpeg_missing"), 5),
        (StreamStalled("timeout", provider="lyria-live"), 6),
        (BudgetExceeded("cap hit"), 7),
    ]
    for err, expected_exit in errors:
        assert err.exit_code == expected_exit
        err_dict = err.to_dict()
        jsonschema.validate(instance=err_dict, schema=error_schema)


@st.composite
def audio_spec_strategy(draw: st.DrawFn) -> AudioSpec:
    kind = draw(st.sampled_from(sorted(VALID_KINDS)))
    prompt = draw(
        st.text(
            alphabet=st.characters(
                blacklist_categories=("Cs",), min_codepoint=32, max_codepoint=126
            ),
            min_size=1,
            max_size=120,
        ).filter(lambda s: s.strip() != "")
    )
    duration_s = draw(
        st.none() | st.floats(min_value=0.1, max_value=600.0, allow_nan=False, allow_infinity=False)
    )
    lyrics = (
        draw(
            st.none()
            | st.text(min_size=1, max_size=200).filter(lambda s: s.strip() != "")
        )
        if kind == "song"
        else None
    )
    voice = (
        draw(
            st.none()
            | st.text(min_size=1, max_size=40).filter(lambda s: s.strip() != "")
        )
        if kind == "speech"
        else None
    )
    script = (
        draw(
            st.none()
            | st.text(min_size=1, max_size=200).filter(lambda s: s.strip() != "")
        )
        if kind == "speech"
        else None
    )
    draft = draw(st.booleans())
    review = draw(st.booleans())
    instrumental = draw(st.none() | st.booleans())
    bpm = draw(st.none() | st.integers(min_value=40, max_value=240))
    key = draw(
        st.none() | st.text(min_size=1, max_size=24).filter(lambda s: s.strip() != "")
    )
    loopable = draw(st.booleans())
    seed = draw(st.none() | st.integers(min_value=0, max_value=2147483647))
    images = tuple(
        draw(
            st.lists(
                st.text(min_size=1, max_size=40).filter(lambda s: s.strip() != ""),
                min_size=0,
                max_size=10,
            )
        )
    )
    variations = draw(st.integers(min_value=1, max_value=4))
    provider_opts: dict[str, Any] = draw(
        st.dictionaries(
            keys=st.text(min_size=1, max_size=16),
            values=st.one_of(st.integers(-100, 100), st.booleans(), st.text(max_size=20)),
            max_size=5,
        )
    )
    return AudioSpec(
        kind=kind,
        prompt=prompt,
        duration_s=duration_s,
        lyrics=lyrics,
        voice=voice,
        script=script,
        draft=draft,
        review=review,
        instrumental=instrumental,
        bpm=bpm,
        key=key,
        loopable=loopable,
        seed=seed,
        images=images,
        variations=variations,
        provider_opts=provider_opts,
    )


@pytest.mark.unit
@given(spec=audio_spec_strategy())
@settings(max_examples=75, deadline=None)
def test_m4_audio_spec_roundtrip(spec: AudioSpec) -> None:
    rebuilt = AudioSpec.from_dict(spec.to_dict())
    assert rebuilt == spec


@pytest.mark.unit
def test_config_defaults_and_env_override(tmp_path: Path) -> None:
    cfg = load_config(tmp_path / "missing.toml", env={})
    assert isinstance(cfg, AppConfig)
    assert cfg.allowances.api_credits_usd == 100.0
    assert cfg.allowances.flow_credits is None
    assert cfg.max_calls == 50
    assert cfg.lyria_live_api_version == "v1beta"
    assert cfg.providers["flow-music"].enabled is False
    assert cfg.providers["lyria"].enabled is True
    assert set(VALID_FORMATS) == {"wav", "mp3", "ogg", "flac"}

    cfg_env = load_config(tmp_path / "missing.toml", env={"AUDIO_BUILD_MAX_CALLS": "12"})
    assert cfg_env.max_calls == 12

    with pytest.raises(ValidationError):
        load_config(tmp_path / "missing.toml", env={"AUDIO_BUILD_MAX_CALLS": "0"})
