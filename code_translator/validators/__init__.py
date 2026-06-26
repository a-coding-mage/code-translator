"""Validator registry and aggregation.

Exposes the set of validator plugins and a :func:`run_all` entry point that the review
orchestrator calls. Each plugin run is announced through the progress hook so the user
can see validation happening stage by stage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..languages import get_toolchain, normalize_language
from ..ui import ProgressHook, emit
from .base import Diagnostic, ValidationResult, Validator
from .compiler import CompilerValidator
from .linter import LinterValidator

# The ordered set of validator plugins. Adding a new plugin here makes it part of the
# pipeline automatically.
_PLUGINS: list[Validator] = [CompilerValidator(), LinterValidator()]


@dataclass
class ValidationReport:
    """Aggregated outcome across all validators for one language."""

    language: str
    results: list[ValidationResult] = field(default_factory=list)

    @property
    def ran(self) -> list[ValidationResult]:
        return [r for r in self.results if not r.skipped]

    @property
    def skipped(self) -> list[ValidationResult]:
        return [r for r in self.results if r.skipped]

    @property
    def ok(self) -> bool:
        """True when nothing that actually ran reported a blocking error."""
        return all(r.ok for r in self.results)

    @property
    def error_diagnostics(self) -> list[Diagnostic]:
        out: list[Diagnostic] = []
        for r in self.results:
            out.extend(r.errors)
        return out

    @property
    def all_diagnostics(self) -> list[Diagnostic]:
        out: list[Diagnostic] = []
        for r in self.results:
            out.extend(r.diagnostics)
        return out

    def summaries(self) -> list[str]:
        return [r.summary() for r in self.results]


def get_validators_for(language: str) -> list[Validator]:
    """All validator plugins that apply to ``language``."""
    return [p for p in _PLUGINS if p.applies_to(language)]


def run_all(
    code: str,
    language: str,
    *,
    path: Path | None = None,
    on_progress: ProgressHook | None = None,
) -> ValidationReport:
    """Run every applicable validator and aggregate the results."""
    language = normalize_language(language)
    report = ValidationReport(language=language)

    validators = get_validators_for(language)
    if not validators:
        emit(
            on_progress,
            "warn",
            f"No validators configured for '{language}' — skipping validation.",
        )
        return report

    emit(on_progress, "stage", f"Validating {language} translation…")
    for plugin in validators:
        result = plugin.validate(code, language=language, path=path)
        report.results.append(result)
        if result.skipped:
            emit(on_progress, "warn", result.summary())
        elif result.ok and not result.diagnostics:
            emit(on_progress, "success", result.summary())
        elif result.ok:
            emit(on_progress, "info", f"{result.summary()} (warnings only)")
        else:
            emit(on_progress, "error", result.summary())
            for diag in result.errors[:10]:
                emit(on_progress, "info", f"    {diag.render()}")

    return report


def availability(language: str) -> list[tuple[str, str | None, bool]]:
    """For ``doctor``: (validator_name, tool, installed?) for each applicable plugin."""
    language = normalize_language(language)
    tc = get_toolchain(language)
    rows: list[tuple[str, str | None, bool]] = []
    for plugin in _PLUGINS:
        if not plugin.applies_to(language):
            continue
        tool = None
        if tc is not None:
            tool = tc.compile_tool if plugin.name == "compiler" else tc.lint_tool
        rows.append((plugin.name, tool, plugin.is_available(language)))
    return rows


__all__ = [
    "Diagnostic",
    "ValidationResult",
    "ValidationReport",
    "Validator",
    "run_all",
    "get_validators_for",
    "availability",
]
