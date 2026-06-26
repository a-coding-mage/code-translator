"""code_translator — translate code with Gemma, then review/fix with Claude or Codex.

Public library API:

- :func:`translate` — Gemma translation (stage 1).
- :func:`review` — validate + reviewer fix-loop (stage 2/3).
- :func:`translate_and_review` — the full pipeline.

The CLI (``code_translator.cli``) and MCP server (``code_translator.mcp_server``) are thin
front-ends over these functions.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .config import MissingApiKeyError
from .review import ReviewResult, review
from .reviewers import ReviewerError
from .translator import DEFAULT_MODEL, TranslationResult, translate
from .ui import ProgressEvent, ProgressHook

__all__ = [
    "translate",
    "review",
    "translate_and_review",
    "TranslationResult",
    "ReviewResult",
    "PipelineResult",
    "DEFAULT_MODEL",
    "ProgressEvent",
    "ProgressHook",
    "MissingApiKeyError",
    "ReviewerError",
]


@dataclass
class PipelineResult:
    """Result of the full translate → review pipeline."""

    code: str
    translation: TranslationResult
    review: ReviewResult


def translate_and_review(
    source_code: str,
    target_language: str,
    reviewer: str,
    *,
    source_language: str | None = None,
    source_path: Path | str | None = None,
    translate_model: str = DEFAULT_MODEL,
    review_model: str | None = None,
    max_iterations: int = 3,
    on_progress: ProgressHook | None = None,
) -> PipelineResult:
    """Translate with Gemma, then validate and review/fix with the chosen reviewer."""
    translation = translate(
        source_code,
        target_language,
        source_language=source_language,
        source_path=source_path,
        model=translate_model,
        on_progress=on_progress,
    )
    review_result = review(
        translation.code,
        target_language=translation.target_language,
        reviewer=reviewer,
        source_code=source_code,
        source_path=source_path,
        model=review_model,
        max_iterations=max_iterations,
        on_progress=on_progress,
    )
    return PipelineResult(
        code=review_result.code,
        translation=translation,
        review=review_result,
    )
