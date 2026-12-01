"""A run's result as text for people: the note above the transcript, each pane, and Copy all."""

from __future__ import annotations

from .languages import language_name
from .pipeline import Result


def format_summary(result: Result) -> str:
    """What is found about the recording: language, accent and notes."""
    parts = []
    if result.language:
        parts.append("LANGUAGE\n" + result.language)
    if result.accent.strip():
        parts.append("ACCENT\n" + result.accent.strip())
    if result.notes or result.translation_notes:
        parts.append("\n".join(result.notes + result.translation_notes))
    return "\n\n".join(parts) + ("\n" if parts else "")


def format_transcript(result: Result) -> str:
    return result.transcript.rstrip() + "\n" if result.transcript.strip() else ""


def format_translation(result: Result) -> str:
    if not result.translation.strip():
        return ""
    return result.translation.rstrip() + "\n"


def format_result(result: Result) -> str:
    """Everything as one text (Copy all): summary, transcript, then the translation."""
    parts = [format_summary(result).rstrip()]
    if result.transcript.strip():
        parts.append("TRANSCRIPT\n" + format_transcript(result).rstrip())
    if result.translation.strip():
        name = language_name(result.translated_to) if result.translated_to else ""
        parts.append(f"TRANSLATION{' (' + name + ')' if name else ''}\n" + format_translation(result).rstrip())
    return "\n\n".join(p for p in parts if p) + "\n"
