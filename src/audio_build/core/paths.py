"""Output-root confinement and atomic file writes (G4)."""

from __future__ import annotations

import os
import secrets
from pathlib import Path, PurePath

from audio_build.errors import FileExists, PathEscape, ValidationError
from audio_build.models import VALID_FORMATS, AudioFormat

MAX_PATH_CHARS = 255
MAX_COMPONENT_BYTES = 200  # leaves room for the format and sidecar suffixes


class OutputRoot:
    """The only directory tree generated files may be written into."""

    def __init__(self, root: Path | str) -> None:
        self.path = Path(os.path.realpath(Path(root).expanduser()))

    def resolve(self, rel: str, fmt: AudioFormat, *, overwrite: bool = False) -> Path:
        """Return the absolute target for `rel` with its suffix forced to `fmt`.

        Creates missing parent directories. Raises before touching disk if the target
        would leave the root.
        """
        _check_relative(rel)
        if fmt not in VALID_FORMATS:
            raise ValidationError(f"Unsupported format: {fmt!r}")
        pure = PurePath(rel)
        name = f"{os.path.splitext(pure.name)[0]}.{fmt}"
        candidate = self.path / pure.parent / name
        parent = self._confine(candidate.parent, rel)
        self._confine(candidate, rel)  # the target itself may be a symlink pointing out
        target = parent / name
        try:
            parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise ValidationError(f"Cannot create directory for {rel!r}: {exc.strerror}") from exc
        if target.is_dir():
            raise ValidationError(f"Output path is a directory: {target}")
        if not overwrite and os.path.lexists(target):
            raise FileExists(f"Output already exists: {target}", hint="Set overwrite / --force")
        return target

    def _confine(self, path: Path, rel: str) -> Path:
        real = Path(os.path.realpath(path))
        if not real.is_relative_to(self.path):
            raise PathEscape(f"Output path {rel!r} leaves the output root {self.path}")
        return real


def _check_relative(rel: str) -> None:
    if not rel.strip() or "\x00" in rel:
        raise ValidationError("Output path must be non-empty and contain no NUL bytes")
    if len(rel) > MAX_PATH_CHARS:
        raise ValidationError(f"Output path is longer than {MAX_PATH_CHARS} characters")
    pure = PurePath(rel)
    if pure.is_absolute() or pure.drive or rel.startswith("~") or ".." in pure.parts:
        raise PathEscape(f"Output path must be relative, without '..' or '~': {rel!r}")
    if not pure.parts or rel.endswith(("/", os.sep)):
        raise ValidationError(f"Output path must name a file: {rel!r}")
    try:
        too_long = any(len(part.encode()) > MAX_COMPONENT_BYTES for part in pure.parts)
    except UnicodeEncodeError as exc:
        raise ValidationError("Output path is not valid Unicode") from exc
    if too_long:
        raise ValidationError(f"Output path component exceeds {MAX_COMPONENT_BYTES} bytes")


def sidecar_path(path: Path) -> Path:
    """Provenance sidecar for an audio file (G8)."""
    return path.with_name(path.name + ".audio.json")


def atomic_write(path: Path, data: bytes, *, overwrite: bool = False) -> None:
    """Write `data` so that `path` holds either its old content or all of `data`."""
    tmp = path.with_name(f".{secrets.token_hex(8)}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o666)  # umask applies
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if overwrite:
            os.replace(tmp, path)
        else:
            _publish_new(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _publish_new(tmp: Path, path: Path) -> None:
    """Move `tmp` to `path`, failing if `path` appeared since it was resolved."""
    try:
        os.link(tmp, path)
    except FileExistsError as exc:
        raise FileExists(f"Output already exists: {path}") from exc
    except OSError:  # filesystem without hard links
        if os.path.lexists(path):
            raise FileExists(f"Output already exists: {path}") from None
        os.replace(tmp, path)
