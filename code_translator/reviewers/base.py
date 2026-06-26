"""Reviewer plugin contract + the shared strict-review prompt.

A reviewer takes the original source, the current translation, and the validator
diagnostics, and returns a corrected version of the translation. Two implementations are
provided: Claude (via the Claude Agent SDK) and Codex (via the codex CLI). The user picks
which one at the CLI/MCP boundary.
"""

from __future__ import annotations

import abc

from ..validators.base import Diagnostic
from ..ui import ProgressHook

# The rules the reviewer must enforce — mirrors the translator's contract so a "fix" never
# drifts away from the original intent.
_HARNESS_RULES = """You are a meticulous senior engineer reviewing a machine translation of source code into a target language. Apply a very strict standard.

Hard requirements for your output:
- Return ONLY the complete, corrected target-language source file. No prose, no explanations, no Markdown fences.
- Preserve the original program's semantics, symbol names, type intent, memory/lifecycle behavior, and ABI-facing names wherever the target language permits.
- Fix every issue reported by the compiler/linter diagnostics below. The result must compile / pass an AST check in the target language.
- Keep comments that explain behavior, contracts, or exported APIs.
- Prefer idiomatic target-language constructs, but never change observable behavior to do so.
- If the translation is already correct, return it unchanged (still only the code)."""


def build_review_prompt(
    *,
    source_code: str | None,
    translated_code: str,
    target_language: str,
    diagnostics: list[Diagnostic],
) -> str:
    """Construct the strict-review prompt sent to Claude or Codex."""
    parts: list[str] = [_HARNESS_RULES, ""]

    if diagnostics:
        parts.append("Diagnostics that MUST be resolved:")
        for d in diagnostics:
            parts.append(f"  - {d.render()}")
    else:
        parts.append(
            "No compiler/linter diagnostics were reported. Review for correctness, "
            "faithfulness to the source, and idiomatic target-language usage; fix anything wrong."
        )
    parts.append("")

    if source_code:
        parts.append("=== ORIGINAL SOURCE ===")
        parts.append(source_code)
        parts.append("")

    parts.append(f"=== CURRENT {target_language.upper()} TRANSLATION (review and correct this) ===")
    parts.append(translated_code)
    parts.append("")
    parts.append(
        f"Return the corrected {target_language} file now — code only, no fences, no commentary."
    )
    return "\n".join(parts)


def strip_code_fences(text: str) -> str:
    """Defensively remove a wrapping Markdown fence if the model added one."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return text.strip("\n") + "\n" if text else text
    lines = stripped.splitlines()
    lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines).strip("\n") + "\n"


class ReviewerError(RuntimeError):
    """Raised when a reviewer cannot run or fails irrecoverably."""


class Reviewer(abc.ABC):
    """Base class for review providers."""

    #: Identifier used at the CLI/MCP boundary, e.g. ``"claude"`` or ``"codex"``.
    name: str = "reviewer"
    #: Default model used when the caller doesn't override it.
    default_model: str = ""

    @abc.abstractmethod
    def is_available(self) -> bool:
        """Whether this reviewer can run in the current environment."""

    @abc.abstractmethod
    def review_and_fix(
        self,
        *,
        source_code: str | None,
        translated_code: str,
        target_language: str,
        diagnostics: list[Diagnostic],
        model: str | None = None,
        on_progress: ProgressHook | None = None,
    ) -> str:
        """Return a corrected version of ``translated_code`` (code only)."""
