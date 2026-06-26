"""Reviewer registry.

The user selects a reviewer by name (``claude`` or ``codex``) at the CLI/MCP boundary.
This module resolves that name to a concrete :class:`Reviewer` and reports availability.
"""

from __future__ import annotations

from .base import Reviewer, ReviewerError
from .claude import ClaudeReviewer
from .codex import CodexReviewer

_REVIEWERS: dict[str, Reviewer] = {
    "claude": ClaudeReviewer(),
    "codex": CodexReviewer(),
}


def reviewer_names() -> list[str]:
    return list(_REVIEWERS)


def get_reviewer(name: str) -> Reviewer:
    """Resolve a reviewer by name, raising a clear error for unknown names."""
    key = (name or "").strip().lower()
    if key not in _REVIEWERS:
        choices = ", ".join(_REVIEWERS)
        raise ReviewerError(f"Unknown reviewer '{name}'. Choose one of: {choices}.")
    return _REVIEWERS[key]


def availability() -> list[tuple[str, str, bool]]:
    """For ``doctor``: (name, default_model, available?) per reviewer."""
    return [
        (name, rev.default_model, rev.is_available())
        for name, rev in _REVIEWERS.items()
    ]


__all__ = [
    "Reviewer",
    "ReviewerError",
    "get_reviewer",
    "reviewer_names",
    "availability",
]
