from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from audio_build.errors import MissingCredential
from audio_build.secrets import SecretSource, SecretValue


@pytest.mark.security
def test_x2_credentials_file_mode_0644_refused(tmp_path: Path) -> None:
    creds = tmp_path / "credentials.toml"
    creds.write_text('GEMINI_API_KEY = "super-secret-value-123"\n', encoding="utf-8")
    os.chmod(creds, 0o644)

    source = SecretSource(env={}, credentials_path=creds)
    with pytest.raises(MissingCredential) as exc_info:
        source.get("GEMINI_API_KEY", provider="lyria")

    err = exc_info.value
    assert err.code == "insecure_credentials_file"
    assert "chmod 600" in (err.hint or "")
    assert "super-secret-value-123" not in str(err)
    assert "super-secret-value-123" not in repr(err)


@pytest.mark.security
def test_x2_credentials_file_mode_0600_and_redaction(tmp_path: Path) -> None:
    creds = tmp_path / "credentials.toml"
    creds.write_text('GEMINI_API_KEY = "secret-from-file"\n', encoding="utf-8")
    os.chmod(creds, 0o600)

    # Env takes precedence over file
    env_source = SecretSource(
        env={"GEMINI_API_KEY": "secret-from-env"},
        credentials_path=creds,
    )
    val = env_source.get("GEMINI_API_KEY", provider="lyria")
    assert isinstance(val, SecretValue)
    assert val.reveal() == "secret-from-env"
    assert str(val) == "<redacted>"
    assert repr(val) == "<redacted>"
    assert "secret-from-env" not in repr(env_source)
    assert env_source.redact("Error using secret-from-env here") == "Error using <redacted> here"

    # File fallback works with 0600
    file_source = SecretSource(env={}, credentials_path=creds)
    file_val = file_source.get("GEMINI_API_KEY", provider="lyria")
    assert file_val.reveal() == "secret-from-file"


@pytest.mark.security
def test_secrets_lazy_no_io_at_import_or_init(tmp_path: Path) -> None:
    bad_creds = tmp_path / "credentials.toml"
    bad_creds.write_text('GEMINI_API_KEY = "do-not-read-yet"\n', encoding="utf-8")
    os.chmod(bad_creds, 0o644)

    # Instantiation must not touch disk
    source = SecretSource(env={}, credentials_path=bad_creds)
    assert "do-not-read-yet" not in repr(source)

    # Importing audio_build must not touch default credentials or crash when missing
    proc = subprocess.run(
        [sys.executable, "-c", "import audio_build; print(audio_build.__version__)"],
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": os.environ.get("PATH", ""), "HOME": str(tmp_path)},
    )
    assert proc.stdout.strip() == "0.1.0"
