"""Offline tests must never see a real key: that would let them spend money."""

import pytest


@pytest.fixture(autouse=True)
def _no_real_credentials(request, monkeypatch, tmp_path_factory):
    if request.node.get_closest_marker("live"):
        return
    # HOME is inherited by CLI and MCP subprocesses, so they are covered too.
    monkeypatch.setenv("HOME", str(tmp_path_factory.mktemp("home")))
    for name in ("GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(name, raising=False)
