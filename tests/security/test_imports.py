from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "audio_build"

# G2: Vendor SDKs / HTTP clients / audio device libraries are isolated to their modules.
VENDOR_MODULE_ALLOWLIST: dict[str, set[str]] = {
    "google": {
        "providers/lyria.py",
        "providers/lyria_live.py",
        "providers/lyria_vertex.py",
        "providers/gemini_tts.py",
        "assist/draft.py",
        "assist/review.py",
    },
    "httpx": {"providers/flow_music.py"},
    "httpx2": {"providers/flow_music.py"},
    "requests": set(),
    "aiohttp": set(),
    "sounddevice": {"sinks/sounddevice_sink.py"},
    "pyaudio": set(),
    "elevenlabs": {"providers/elevenlabs.py"},
}

CONCRETE_PROVIDER_MODULES = {
    "lyria",
    "lyria_live",
    "lyria_vertex",
    "flow_music",
    "gemini_tts",
    "procedural",
    "fake",
}


def _imported_roots(tree: ast.AST) -> set[str]:
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            roots.add(node.module.split(".")[0])
    return roots


def _imported_full_names(tree: ast.AST) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
            for alias in node.names:
                names.add(f"{node.module}.{alias.name}")
    return names


@pytest.mark.security
def test_x3_vendor_import_isolation_ast() -> None:
    violations: list[str] = []
    for py_file in sorted(SRC_ROOT.rglob("*.py")):
        rel = py_file.relative_to(SRC_ROOT).as_posix()
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        roots = _imported_roots(tree)
        for vendor, allowed in VENDOR_MODULE_ALLOWLIST.items():
            if vendor in roots and rel not in allowed:
                violations.append(f"{rel} imports forbidden module {vendor!r}")

        # Core and top-level contracts must never import concrete provider modules
        if rel.startswith("core/") or "/" not in rel:
            full_names = _imported_full_names(tree)
            for name in full_names:
                for concrete in CONCRETE_PROVIDER_MODULES:
                    if f"providers.{concrete}" in name:
                        violations.append(f"{rel} imports concrete provider {name!r}")

    assert not violations, "\n".join(violations)


@pytest.mark.security
def test_x3_no_vendor_sdks_loaded_on_package_import() -> None:
    code = (
        "import json, sys, audio_build; "
        "loaded = [m for m in sys.modules if m.split('.')[0] in "
        "('google', 'httpx', 'httpx2', 'sounddevice', 'requests', 'aiohttp')]; "
        "print(json.dumps(loaded))"
    )
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True,
        text=True,
        check=True,
        env={"PATH": os.environ.get("PATH", "")},
    )
    assert proc.stdout.strip() == "[]"
