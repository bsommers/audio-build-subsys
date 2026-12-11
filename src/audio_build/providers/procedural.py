"""Offline sfxr-style sound effects: free, seed-deterministic, pure Python.

Only +, -, * and / are used on samples (no libm calls), so the bytes are the same on
every OS (G9).
"""

from __future__ import annotations

import hashlib
import io
import random
import re
import sys
import wave
from array import array
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass

from audio_build.errors import Unsupported, ValidationError
from audio_build.models import (
    AudioRequest,
    Capabilities,
    CostEstimate,
    Health,
    RawAudio,
)
from audio_build.providers.base import LiveSession, RunContext

SAMPLE_RATE = 44100
MIN_S, MAX_S = 0.05, 10.0
_AMPLITUDE = 0.5  # about -6 dBFS
_ATTACK_S = 0.002

Curve = Callable[[float], float]  # position 0..1 -> value


@dataclass(frozen=True)
class _Preset:
    seconds: float
    pitch: Curve  # Hz
    duty: float = 0.5  # square wave high fraction
    noise: float = 0.0  # 0 = pure tone, 1 = pure noise
    decay: int = 1  # envelope exponent
    words: tuple[str, ...] = ()


PRESETS: dict[str, _Preset] = {
    "blip": _Preset(0.09, lambda x: 660.0, words=("blip", "beep", "select")),
    "click": _Preset(0.03, lambda x: 1800.0, noise=0.3, decay=3, words=("click", "tick", "tap")),
    "coin": _Preset(
        0.35,
        lambda x: 988.0 if x < 0.25 else 1319.0,
        words=("coin", "pickup", "collect", "gem"),
    ),
    "explosion": _Preset(
        1.2,
        lambda x: 900.0 - 840.0 * x,
        noise=1.0,
        decay=2,
        words=("explosion", "explode", "boom", "blast"),
    ),
    "hit": _Preset(
        0.18,
        lambda x: 400.0 - 320.0 * x,
        noise=0.6,
        decay=2,
        words=("hit", "punch", "damage", "hurt", "impact"),
    ),
    "jump": _Preset(0.3, lambda x: 220.0 + 440.0 * x, duty=0.25, words=("jump", "hop", "bounce")),
    "laser": _Preset(
        0.25,
        lambda x: 200.0 + 1400.0 * (1.0 - x) * (1.0 - x),
        duty=0.125,
        words=("laser", "zap", "shoot", "shot"),
    ),
    "powerup": _Preset(
        0.6,
        lambda x: 330.0 * (1.0 + 0.25 * int(x * 8)),
        words=("powerup", "upgrade", "levelup", "heal"),
    ),
}
_BY_WORD = {word: name for name, preset in PRESETS.items() for word in preset.words}
_PRESET_HINT = f"Name one of these in the prompt or as preset=...: {', '.join(PRESETS)}"


class ProceduralProvider:
    id = "procedural"

    def __init__(self) -> None:
        self._caps = Capabilities(
            kinds=frozenset({"sfx"}),
            formats=frozenset({"wav"}),
            models={"sfx": ("procedural-1",)},
            duration_s={"sfx": (MIN_S, MAX_S)},
            image_input=False,
            lyrics=False,
            seed=True,
            stems=False,
            realtime=False,
            offline=True,
            watermark=None,
            license_ref="procedural",
            auth="none",
        )

    def capabilities(self) -> Capabilities:
        return self._caps

    def validate(self, req: AudioRequest) -> None:
        unknown = sorted(set(req.spec.provider_opts) - {"preset"})
        if unknown:
            raise ValidationError(
                f"procedural has no option {', '.join(unknown)}",
                hint="The only option is preset",
                provider=self.id,
            )
        _choose(req)
        seconds = req.spec.duration_s
        if seconds is not None and not MIN_S <= seconds <= MAX_S:
            raise Unsupported(
                f"procedural makes {MIN_S:g}-{MAX_S:g} s effects, not {seconds:g} s",
                provider=self.id,
            )

    def estimate(self, req: AudioRequest) -> CostEstimate:
        return CostEstimate(usd=0.0, credits=None, basis="free")

    def generate(self, req: AudioRequest, ctx: RunContext) -> list[RawAudio]:
        self.validate(req)
        name, source = _choose(req)
        seed = req.spec.seed
        if seed is None:  # stable per prompt; the recorded seed reproduces the file
            seed = int.from_bytes(hashlib.sha256(req.spec.prompt.encode()).digest()[:4], "big")
        results = []
        for index in range(req.spec.variations):
            effective = (seed + index) % 2**31
            results.append(
                RawAudio(
                    data=_render(name, effective, req.spec.duration_s),
                    fmt="wav",
                    sample_rate=SAMPLE_RATE,
                    channels=1,
                    seed=effective,
                    provider_meta={"note": f"synthesized preset {name!r} ({source})"},
                )
            )
        return results

    def health(self, ctx: RunContext) -> Health:
        return Health(ok=True, configured=True)

    def live(self, ctx: RunContext) -> AbstractAsyncContextManager[LiveSession]:
        raise Unsupported("procedural has no realtime support", provider=self.id)


def _choose(req: AudioRequest) -> tuple[str, str]:
    """(preset, where it came from). An unmatched prompt is refused, never guessed."""
    asked = req.spec.provider_opts.get("preset")
    if asked is not None:
        if asked not in PRESETS:
            raise ValidationError(
                f"Unknown preset {asked!r}", hint=_PRESET_HINT, provider="procedural"
            )
        return str(asked), "from preset"
    text = re.sub(r"\b(power|level)[ -]up\b", r"\1up", req.spec.prompt.lower())
    for word in re.findall(r"[a-z]+", text):
        if word in _BY_WORD:
            return _BY_WORD[word], f"from {word!r} in the prompt"
    raise Unsupported(
        "procedural only makes retro synth effects and none matches this prompt",
        hint=_PRESET_HINT,
        provider="procedural",
    )


def _render(name: str, seed: int, seconds: float | None) -> bytes:
    preset = PRESETS[name]
    rng = random.Random(seed)
    detune = 0.85 + 0.3 * rng.random()  # the seed changes pitch and, a little, length
    stretch = 0.9 + 0.2 * rng.random()
    frames = round((seconds or preset.seconds * stretch) * SAMPLE_RATE)
    attack = max(1, round(_ATTACK_S * SAMPLE_RATE))
    samples = array("h", bytes(2 * frames))
    phase = 0.0
    hiss = 2.0 * rng.random() - 1.0
    for i in range(frames):
        x = i / (frames - 1)
        phase += preset.pitch(x) * detune / SAMPLE_RATE
        if phase >= 1.0:
            phase -= 1.0
            hiss = 2.0 * rng.random() - 1.0  # sample-and-hold noise follows the pitch
        tone = 1.0 if phase < preset.duty else -1.0
        value = tone * (1.0 - preset.noise) + hiss * preset.noise
        envelope = min(1.0, i / attack) * (1.0 - x) ** preset.decay
        samples[i] = int(value * envelope * _AMPLITUDE * 32767)
    if sys.byteorder == "big":  # pragma: no cover
        samples.byteswap()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(SAMPLE_RATE)
        out.writeframes(samples.tobytes())
    return buffer.getvalue()
