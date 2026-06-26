"""Review stage — validate, then have Claude or Codex fix until validators pass.

This is the module the root TODO describes: take generated code, apply a strict review
with the user's chosen provider, drive the validator plugins, handle fixes, and deliver a
proper translation. Every stage is announced through the progress hook.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import validators as validators_pkg
from .reviewers import ReviewerError, get_reviewer
from .languages import normalize_language
from .ui import ProgressHook, emit
from .validators import Diagnostic, ValidationReport


@dataclass
class ReviewResult:
    """Outcome of the review/fix pipeline."""

    code: str
    target_language: str
    reviewer: str
    model: str | None
    iterations: int = 0
    fixed: bool = False
    validation_ok: bool = True
    final_report: ValidationReport | None = None

    @property
    def remaining_errors(self) -> list[Diagnostic]:
        return self.final_report.error_diagnostics if self.final_report else []


def review(
    translated_code: str,
    *,
    target_language: str,
    reviewer: str,
    source_code: str | None = None,
    source_path: Path | str | None = None,
    model: str | None = None,
    max_iterations: int = 3,
    on_progress: ProgressHook | None = None,
) -> ReviewResult:
    """Validate ``translated_code`` and iteratively fix it with the chosen reviewer.

    The reviewer (``"claude"`` or ``"codex"``) is supplied by the caller — there is no
    silent default, matching how the CLI and MCP expose it.
    """
    language = normalize_language(target_language)
    path = Path(source_path) if source_path is not None else None

    # Resolve the reviewer up front so a bad choice fails fast with a clear message.
    provider = get_reviewer(reviewer)
    if not provider.is_available():
        raise ReviewerError(
            f"Reviewer '{reviewer}' is not available in this environment. "
            f"Run `code-translator doctor` to see what's installed."
        )

    original = translated_code
    current_code = translated_code

    # Initial validation pass — this is the diagnostic the reviewer will work from.
    report = validators_pkg.run_all(
        current_code, language, path=path, on_progress=on_progress
    )

    iterations = 0
    if max_iterations < 1:
        emit(on_progress, "warn", "max_iterations < 1 — skipping the review pass.")
        return ReviewResult(
            code=current_code,
            target_language=language,
            reviewer=provider.name,
            model=model or provider.default_model,
            iterations=0,
            fixed=False,
            validation_ok=report.ok,
            final_report=report,
        )

    for attempt in range(1, max_iterations + 1):
        iterations = attempt
        emit(on_progress, "stage", f"Review pass {attempt}/{max_iterations}…")

        fixed_code = provider.review_and_fix(
            source_code=source_code,
            translated_code=current_code,
            target_language=language,
            diagnostics=report.error_diagnostics,
            model=model,
            on_progress=on_progress,
        )

        changed = fixed_code.strip() != current_code.strip()
        current_code = fixed_code

        # Re-validate the corrected code.
        report = validators_pkg.run_all(
            current_code, language, path=path, on_progress=on_progress
        )

        if report.ok:
            if report.ran:
                emit(on_progress, "success", "Validators pass after review.")
            else:
                emit(
                    on_progress,
                    "info",
                    "No validator toolchains available — delivering the reviewed translation.",
                )
            break

        if not changed:
            emit(
                on_progress,
                "warn",
                "Reviewer made no further changes but issues remain — stopping.",
            )
            break

        if attempt < max_iterations:
            emit(
                on_progress,
                "info",
                f"{len(report.error_diagnostics)} issue(s) remain — sending back for another pass.",
            )

    fixed = current_code.strip() != original.strip()
    if not report.ok and report.ran:
        emit(
            on_progress,
            "warn",
            f"Delivered with {len(report.error_diagnostics)} unresolved issue(s) after {iterations} pass(es).",
        )

    return ReviewResult(
        code=current_code,
        target_language=language,
        reviewer=provider.name,
        model=model or provider.default_model,
        iterations=iterations,
        fixed=fixed,
        validation_ok=report.ok,
        final_report=report,
    )
