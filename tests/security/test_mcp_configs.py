"""X4: every examples/mcp/*.json parses and contains no secret-looking values."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

MCP_DIR = Path(__file__).resolve().parents[2] / "examples" / "mcp"

# Patterns that look like real secrets.
_SECRET_PATTERNS = [
    re.compile(r"AIza[0-9A-Za-z_\-]{35,}"),          # Google API key
    re.compile(r"ya29\.[0-9A-Za-z_\-]{40,}"),          # Google OAuth access token
    re.compile(r"[0-9a-f]{64}"),                        # 64-char hex token (generic)
    re.compile(r"sk-[A-Za-z0-9]{20,}"),                 # OpenAI-style key
    re.compile(r"[A-Za-z0-9+/]{40,}={0,2}"),            # long base64 blob (40+ chars)
]

# Key names whose *presence with a non-placeholder value* is a red flag.
# A value is a placeholder if it matches one of the safe patterns below.
_SENSITIVE_KEY_NAMES = re.compile(
    r"(api_key|secret|token|password|credential|auth)",
    re.IGNORECASE,
)

# Values that are clearly placeholders, not real secrets.
_PLACEHOLDER_PATTERNS = [
    re.compile(r"^/path/to/"),
    re.compile(r"<.*>"),
    re.compile(r"^\.\.\.$"),
    re.compile(r"^your-"),
]


def _is_placeholder(value: str) -> bool:
    return any(p.search(value) for p in _PLACEHOLDER_PATTERNS)


def _all_string_values(obj: object) -> list[str]:
    """Recursively collect every string value in a JSON object."""
    result: list[str] = []
    if isinstance(obj, str):
        result.append(obj)
    elif isinstance(obj, dict):
        for v in obj.values():
            result.extend(_all_string_values(v))
    elif isinstance(obj, list):
        for item in obj:
            result.extend(_all_string_values(item))
    return result


def _all_key_value_pairs(obj: object) -> list[tuple[str, object]]:
    """Recursively collect (key, value) pairs from a JSON object."""
    result: list[tuple[str, object]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            result.append((k, v))
            result.extend(_all_key_value_pairs(v))
    elif isinstance(obj, list):
        for item in obj:
            result.extend(_all_key_value_pairs(item))
    return result


def _config_files() -> list[Path]:
    if not MCP_DIR.exists():
        return []
    return sorted(MCP_DIR.glob("*.json"))


@pytest.mark.parametrize("config_file", _config_files(), ids=lambda p: p.name)
@pytest.mark.security
def test_x4_mcp_config_parses(config_file: Path) -> None:
    """Every examples/mcp/*.json must be valid JSON."""
    text = config_file.read_text(encoding="utf-8")
    parsed = json.loads(text)  # raises json.JSONDecodeError if invalid
    assert isinstance(parsed, dict), f"{config_file.name}: top-level must be a JSON object"


@pytest.mark.parametrize("config_file", _config_files(), ids=lambda p: p.name)
@pytest.mark.security
def test_x4_mcp_config_no_secret_patterns(config_file: Path) -> None:
    """No string value in any MCP config file may match a known secret pattern."""
    text = config_file.read_text(encoding="utf-8")
    parsed = json.loads(text)
    violations: list[str] = []
    for value in _all_string_values(parsed):
        for pattern in _SECRET_PATTERNS:
            if pattern.search(value):
                msg = f"{config_file.name}: {value!r} matches {pattern.pattern!r}"
                violations.append(msg)
    assert not violations, "\n".join(violations)


@pytest.mark.parametrize("config_file", _config_files(), ids=lambda p: p.name)
@pytest.mark.security
def test_x4_mcp_config_no_sensitive_key_with_real_value(config_file: Path) -> None:
    """Keys named api_key, secret, token, etc. must not have non-placeholder string values."""
    text = config_file.read_text(encoding="utf-8")
    parsed = json.loads(text)
    violations: list[str] = []
    for key, value in _all_key_value_pairs(parsed):
        if (
            _SENSITIVE_KEY_NAMES.search(key)
            and isinstance(value, str)
            and value
            and not _is_placeholder(value)
        ):
            violations.append(
                f"{config_file.name}: key {key!r} has a non-placeholder value"
            )
    assert not violations, "\n".join(violations)


@pytest.mark.security
def test_x4_mcp_configs_directory_exists() -> None:
    """The examples/mcp directory must exist and contain at least one JSON file."""
    assert MCP_DIR.exists(), f"examples/mcp directory not found at {MCP_DIR}"
    files = list(MCP_DIR.glob("*.json"))
    assert files, "examples/mcp/ contains no .json files"


@pytest.mark.security
def test_x4_mcp_configs_expected_files_present() -> None:
    """The four canonical MCP config files must all be present."""
    expected = {"claude-code.json", "cursor.json", "antigravity.json", "grok-build.json"}
    present = {p.name for p in MCP_DIR.glob("*.json")}
    missing = expected - present
    assert not missing, f"Missing MCP config files: {missing}"
