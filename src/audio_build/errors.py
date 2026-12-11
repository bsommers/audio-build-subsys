"""Typed error hierarchy for audio_build."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any


class AudioBuildError(Exception):
    """Base error for all audio_build failures with structured code, hint, and exit code."""

    default_code: str = "audio_build_error"
    exit_code: int = 1

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        hint: str | None = None,
        provider: str | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code
        self.hint = hint
        self.provider = provider
        self.retryable = retryable

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-serializable error dictionary matching schemas/error.v1.json."""
        return {
            "code": self.code,
            "message": self.message,
            "hint": self.hint,
            "provider": self.provider,
        }


class ValidationError(AudioBuildError):
    default_code = "validation_error"
    exit_code = 2


class Unsupported(AudioBuildError):
    default_code = "unsupported_capability"
    exit_code = 2


class PathEscape(AudioBuildError):
    default_code = "path_escape"
    exit_code = 2


class FileExists(AudioBuildError):
    default_code = "file_exists"
    exit_code = 2


class ImageRejected(AudioBuildError):
    default_code = "image_rejected"
    exit_code = 2


class ManifestError(AudioBuildError):
    default_code = "manifest_error"
    exit_code = 2


class RegistryError(AudioBuildError):
    default_code = "registry_error"
    exit_code = 2


class MissingCredential(AudioBuildError):
    default_code = "missing_credential"
    exit_code = 3


class ContentFiltered(AudioBuildError):
    default_code = "content_filtered"
    exit_code = 4


class NoAudioReturned(AudioBuildError):
    default_code = "no_audio_returned"
    exit_code = 5


class ProviderError(AudioBuildError):
    default_code = "provider_error"
    exit_code = 5


class PostProcessError(AudioBuildError):
    default_code = "post_process_error"
    exit_code = 5


class StreamStalled(AudioBuildError):
    default_code = "stream_stalled"
    exit_code = 6


class BudgetExceeded(AudioBuildError):
    default_code = "budget_exceeded"
    exit_code = 7


def error_json(exc: BaseException, redact: Callable[[str], str]) -> dict[str, Any]:
    """Any failure as an error.v1 object, with `redact` applied to its text."""
    if isinstance(exc, AudioBuildError):
        data = exc.to_dict()
    else:
        data = {
            "code": "internal_error",
            "message": f"{type(exc).__name__}: {exc}",
            "hint": None,
            "provider": None,
        }
    for key in ("message", "hint"):
        if data[key] is not None:
            data[key] = redact(data[key])
    return data
