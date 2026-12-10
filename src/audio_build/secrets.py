"""Lazy credential loading and redaction utilities (no I/O at import or init)."""

from __future__ import annotations

import os
import stat
import sys
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from audio_build.errors import MissingCredential

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - Python < 3.11
    import tomli as tomllib


DEFAULT_CREDENTIALS_PATH = Path("~/.config/audio-build/credentials.toml")


class SecretValue:
    """Wrapper around a sensitive string that never reveals its value via str/repr."""

    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        """Return the underlying secret string."""
        return self._value

    def __str__(self) -> str:
        return "<redacted>"

    def __repr__(self) -> str:
        return "<redacted>"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, SecretValue):
            return self._value == other._value
        return False


class SecretSource:
    """Lazy secret resolver checking environment variables before a 0600 credentials TOML file."""

    def __init__(
        self,
        *,
        env: Mapping[str, str] | None = None,
        credentials_path: Path | None = None,
    ) -> None:
        self._env = env
        self._credentials_path = credentials_path
        self._loaded_file: dict[str, str] | None = None
        self._seen: set[str] = set()

    def _effective_env(self) -> Mapping[str, str]:
        return self._env if self._env is not None else os.environ

    def _effective_path(self) -> Path:
        raw = (
            self._credentials_path
            if self._credentials_path is not None
            else DEFAULT_CREDENTIALS_PATH
        )
        return raw.expanduser()

    def _load_file(self) -> dict[str, str]:
        if self._loaded_file is not None:
            return self._loaded_file

        path = self._effective_path()
        if not path.exists():
            self._loaded_file = {}
            return self._loaded_file

        mode = stat.S_IMODE(os.stat(path).st_mode)
        if mode & 0o077 != 0:
            raise MissingCredential(
                f"Refusing to read insecure credentials file {path} (mode {oct(mode)})",
                code="insecure_credentials_file",
                hint=f"Run: chmod 600 {path}",
            )

        raw_data: dict[str, Any] = tomllib.loads(path.read_text(encoding="utf-8"))
        parsed: dict[str, str] = {}
        for k, v in raw_data.items():
            if isinstance(v, str) and v != "":
                parsed[k] = v
                self._seen.add(v)
        self._loaded_file = parsed
        return self._loaded_file

    def get(self, key: str, *, provider: str | None = None) -> SecretValue:
        """Return a SecretValue for key, or raise MissingCredential if absent."""
        env_val = self._effective_env().get(key)
        if env_val:
            self._seen.add(env_val)
            return SecretValue(env_val)

        file_data = self._load_file()
        file_val = file_data.get(key)
        if file_val:
            self._seen.add(file_val)
            return SecretValue(file_val)

        raise MissingCredential(
            f"Missing credential {key}",
            provider=provider,
            hint=(
                f"Set {key} in the environment or in "
                "~/.config/audio-build/credentials.toml (chmod 600)"
            ),
        )

    def has(self, key: str) -> bool:
        """Return True if key is present without raising MissingCredential (still enforces 0600)."""
        if self._effective_env().get(key):
            return True
        return bool(self._load_file().get(key))

    def known_values(self) -> tuple[str, ...]:
        """Return all observed non-empty secret strings for redaction."""
        return tuple(sorted(self._seen, key=len, reverse=True))

    def redact(self, text: str) -> str:
        """Replace any known loaded secret values in text with '<redacted>'."""
        out = text
        for secret in sorted(self._seen, key=len, reverse=True):
            if secret:
                out = out.replace(secret, "<redacted>")
        return out

    def __repr__(self) -> str:
        return f"SecretSource(credentials_path={self._effective_path()!s})"
