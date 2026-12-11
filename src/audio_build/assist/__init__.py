"""Optional Gemini helpers: draft a prompt, review a result. Paid, opt-in, never silent."""

from audio_build.assist.draft import Draft, Section, draft
from audio_build.assist.review import Review, review, select_best

__all__ = ["Draft", "Review", "Section", "draft", "review", "select_best"]
