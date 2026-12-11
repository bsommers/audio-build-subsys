"""Have Gemini listen to a file and judge it against the request. Advisory only."""

from __future__ import annotations

import base64
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from audio_build.assist._ask import MODEL, ask_json
from audio_build.core.usage import UsageLedger
from audio_build.errors import ValidationError
from audio_build.providers.base import RunContext

MAX_BYTES = 15 * 1024 * 1024  # inline audio; the request limit is 20 MB with the base64 growth
_MIME = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".ogg": "audio/ogg", ".flac": "audio/flac"}
SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "score": {"type": "integer"},
        "matches": {"type": "boolean"},
        "has_vocals": {"type": "boolean"},
        "artifacts": {"type": "boolean"},
        "issues": {"type": "array", "items": {"type": "string"}},
        "summary": {"type": "string"},
    },
    "required": ["score", "matches", "has_vocals", "artifacts", "issues", "summary"],
}


@dataclass(frozen=True)
class Review:
    score: int  # 1 (unusable) to 5 (matches well)
    matches: bool
    has_vocals: bool
    artifacts: bool  # clipping, glitches, abrupt cuts
    issues: tuple[str, ...]
    summary: str
    model: str

    def to_json(self) -> dict[str, Any]:
        return {
            "schema": 1,
            "score": self.score,
            "matches": self.matches,
            "has_vocals": self.has_vocals,
            "artifacts": self.artifacts,
            "issues": list(self.issues),
            "summary": self.summary,
            "model": self.model,
        }


def review(
    path: Path | str,
    request: str,
    ctx: RunContext,
    *,
    loopable: bool = False,
    model: str = MODEL,
    ledger: UsageLedger | None = None,
    transport: Any = None,
) -> Review:
    """One paid call (two if the first answer is malformed). The score is an opinion."""
    source = Path(path)
    mime = _MIME.get(source.suffix.lower())
    if mime is None:
        raise ValidationError(f"Cannot review {source.suffix or 'a file with no suffix'}")
    if not source.is_file() or source.stat().st_size > MAX_BYTES:
        raise ValidationError(f"Not a file, or over {MAX_BYTES} bytes: {source}")
    data = base64.b64encode(source.read_bytes()).decode()
    seam = " Also say in `issues` if the start and end would not loop cleanly." if loopable else ""
    instructions = (
        "Listen to the audio and judge it against the request below. score is 1 (unusable) to "
        "5 (matches well). matches: it fits the request. has_vocals: a voice is heard. "
        "artifacts: clipping, glitches or an abrupt cut. issues: short problems, empty if none. "
        f"Reply as JSON.{seam}\nRequest: {request.strip()}"
    )
    result: Review = ask_json(
        ctx,
        input=[
            {"type": "audio", "data": data, "mime_type": mime},
            {"type": "text", "text": instructions},
        ],
        schema=SCHEMA,
        check=lambda value: _check(value, model),
        model=model,
        ledger=ledger,
        transport=transport,
    )
    return result


def select_best(reviews: Sequence[Review]) -> int:
    """Index of the highest score; the lowest index wins a tie, so the pick is repeatable."""
    if not reviews:
        raise ValueError("nothing to choose from")
    return max(range(len(reviews)), key=lambda i: (reviews[i].score, -i))


def _check(data: Any, model: str) -> Review:
    if not isinstance(data, dict):
        raise TypeError("the answer is not an object")
    score = data["score"]
    if isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 5:
        raise ValueError("score must be an integer from 1 to 5")
    flags = {}
    for name in ("matches", "has_vocals", "artifacts"):
        if not isinstance(data[name], bool):
            raise ValueError(f"{name} must be true or false")
        flags[name] = data[name]
    issues, summary = data["issues"], data["summary"]
    if not isinstance(issues, list) or not all(isinstance(i, str) for i in issues):
        raise ValueError("issues must be a list of strings")
    if not isinstance(summary, str):
        raise ValueError("summary must be a string")
    return Review(
        score=score,
        issues=tuple(issues),
        summary=summary,
        model=model,
        **flags,
    )
