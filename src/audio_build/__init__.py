"""audio_build: multi-provider AI audio toolkit."""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__", "generate", "post_process", "probe", "providers", "usage", "init"]


def __getattr__(name: str) -> object:
    """Load the library API on first use, so importing the package stays cheap (G2)."""
    if name in __all__:
        from audio_build import api

        return getattr(api, name)
    raise AttributeError(f"module 'audio_build' has no attribute {name!r}")
