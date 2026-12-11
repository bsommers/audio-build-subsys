"""Provenance records and the canonical request hash (G8)."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence
from datetime import datetime, timezone

from audio_build import __version__
from audio_build.errors import ValidationError
from audio_build.models import (
    AudioRequest,
    Capabilities,
    CostEstimate,
    Provenance,
    RawAudio,
)


def request_sha256(
    req: AudioRequest, *, provider: str, model: str, image_hashes: Sequence[str]
) -> str:
    """Hash what determines the audio: not the output path, and image bytes, not names."""
    out = req.out
    payload = {
        "spec": {**req.spec.to_dict(), "images": list(image_hashes)},
        "provider": provider,
        "model": model,
        "out": [
            out.fmt,
            out.sample_rate,
            out.channels,
            out.loudness_lufs,
            out.peak_dbtp,
            out.trim_silence,
        ],
    }
    try:
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValidationError("provider_opts must contain only JSON values") from exc
    return hashlib.sha256(canonical.encode()).hexdigest()


def build_provenance(
    req: AudioRequest,
    raw: RawAudio,
    caps: Capabilities,
    *,
    provider: str,
    model: str,
    digest: str,
    cost: CostEstimate,
    timestamp: float,
    post_chain: tuple[str, ...] = (),
) -> Provenance:
    return Provenance(
        provider=provider,
        model=model,
        kind=req.spec.kind,
        prompt=req.spec.prompt,
        lyrics=raw.lyrics or req.spec.lyrics,
        seed=raw.seed if raw.seed is not None else req.spec.seed,
        request_sha256=digest,
        created_at=datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat(),
        cost=cost,
        watermark=caps.watermark,
        license_ref=caps.license_ref,
        tool_version=__version__,
        post_chain=post_chain,
    )
