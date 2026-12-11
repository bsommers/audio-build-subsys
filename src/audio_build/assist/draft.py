"""Expand a short ask into a structured Lyria prompt. The result is shown, never sent on."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from audio_build.assist._ask import MODEL, ask_json
from audio_build.core.usage import UsageLedger
from audio_build.errors import ValidationError
from audio_build.providers.base import RunContext

_S: dict[str, Any] = {"type": "string"}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "prompt": _S,
        "bpm": {"type": "integer"},
        "key": _S,
        "tags": {"type": "array", "items": _S},
        "sections": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"time": _S, "text": _S},
                "required": ["time", "text"],
            },
        },
        "lyrics": _S,
    },
    "required": ["prompt"],
}
_GUIDE = (
    "You write prompts for Lyria, a music-generation model. Turn the request below into one "
    "vivid, original prompt: genre, mood, instruments and tempo, in plain prose, without "
    "naming real artists or songs. Also give bpm (40-240) and key when they fit, short tags, "
    "and `sections`: a timeline like time '0:00-0:10' with what happens. "
    "Give `lyrics` only for a song with vocals. Reply as JSON.\n\n"
)


@dataclass(frozen=True)
class Section:
    time: str
    text: str


@dataclass(frozen=True)
class Draft:
    prompt: str
    bpm: int | None
    key: str | None
    tags: tuple[str, ...]
    sections: tuple[Section, ...]
    lyrics: str | None
    model: str

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": 1,
            "prompt": self.prompt,
            "bpm": self.bpm,
            "key": self.key,
            "tags": list(self.tags),
            "sections": [{"time": s.time, "text": s.text} for s in self.sections],
            "lyrics": self.lyrics,
            "model": self.model,
        }

    def full_prompt(self) -> str:
        """The prompt with its section timeline, as one block of text for a provider."""
        lines = [self.prompt, *(f"[{s.time}] {s.text}" for s in self.sections)]
        return "\n".join(lines)


def draft(
    ask: str,
    ctx: RunContext,
    *,
    kind: str = "song",
    instrumental: bool | None = None,
    model: str = MODEL,
    ledger: UsageLedger | None = None,
    transport: Any = None,
) -> Draft:
    """One paid call (two if the first answer is malformed)."""
    if not ask.strip():
        raise ValidationError("ask must not be blank")
    vocals = "" if instrumental is None else ("Instrumental." if instrumental else "With vocals.")
    text = f"{_GUIDE}Kind: {kind}. {vocals}\nRequest: {ask.strip()}"
    result: Draft = ask_json(
        ctx,
        input=text,
        schema=SCHEMA,
        check=lambda data: _check(data, model),
        model=model,
        ledger=ledger,
        transport=transport,
    )
    return result


def _check(data: Any, model: str) -> Draft:
    if not isinstance(data, dict):
        raise TypeError("the answer is not an object")
    prompt = data["prompt"]
    if not isinstance(prompt, str) or not 1 <= len(prompt.strip()) <= 4000:
        raise ValueError("prompt must be 1 to 4000 characters")
    bpm = data.get("bpm")
    if bpm is not None and (
        isinstance(bpm, bool) or not isinstance(bpm, int) or not 40 <= bpm <= 240
    ):
        raise ValueError("bpm must be an integer from 40 to 240")
    key = data.get("key")
    if key is not None and (not isinstance(key, str) or len(key) > 40):
        raise ValueError("key must be a short string")
    tags = data.get("tags") or []
    if not isinstance(tags, list) or not all(isinstance(t, str) for t in tags):
        raise ValueError("tags must be a list of strings")
    sections = []
    for item in data.get("sections") or []:
        if not isinstance(item, dict) or not all(
            isinstance(item[k], str) for k in ("time", "text")
        ):
            raise ValueError("each section needs a time and a text")
        sections.append(Section(item["time"], item["text"]))
    lyrics = data.get("lyrics")
    if lyrics is not None and not isinstance(lyrics, str):
        raise ValueError("lyrics must be a string")
    return Draft(
        prompt=prompt.strip(),
        bpm=bpm,
        key=key or None,
        tags=tuple(tags),
        sections=tuple(sections),
        lyrics=lyrics.strip() or None if lyrics else None,
        model=model,
    )
