"""Load reference images, identified by content and size-capped (D10)."""

from __future__ import annotations

from pathlib import Path

from audio_build.errors import ImageRejected

MAX_IMAGE_BYTES = 7 * 1024 * 1024


def load_image(path: str | Path) -> tuple[str, bytes]:
    """Return (MIME type, bytes) for a PNG, JPEG or WebP file."""
    source = Path(path)
    if not source.is_file():  # also keeps devices and pipes from blocking the read
        raise ImageRejected(f"Image is not a file: {source}")
    try:
        with source.open("rb") as handle:
            data = handle.read(MAX_IMAGE_BYTES + 1)
    except OSError as exc:
        raise ImageRejected(f"Cannot read image {source}: {exc.strerror}") from exc
    if len(data) > MAX_IMAGE_BYTES:
        raise ImageRejected(f"Image is larger than {MAX_IMAGE_BYTES} bytes: {source}")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", data
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", data
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", data
    raise ImageRejected(f"Image is not PNG, JPEG or WebP: {source}")
