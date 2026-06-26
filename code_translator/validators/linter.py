"""Linter / style validator.

Runs the target language's linter or formatter in *check* mode to surface style and
minor correctness issues the compiler may not flag. Linters are optional tooling, so a
missing linter is a graceful skip — never a hard failure.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from ..languages import get_toolchain
from .base import ValidationResult, Validator
from ._runner import fallback_diagnostic, materialized, parse_diagnostics, run_command


class LinterValidator(Validator):
    name = "linter"

    def applies_to(self, language: str) -> bool:
        tc = get_toolchain(language)
        return tc is not None and tc.lint_tool is not None

    def is_available(self, language: str) -> bool:
        tc = get_toolchain(language)
        if tc is None or tc.lint_tool is None:
            return False
        return shutil.which(tc.lint_tool) is not None

    def validate(
        self, code: str, *, language: str, path: Path | None = None
    ) -> ValidationResult:
        tc = get_toolchain(language)
        if tc is None or tc.lint_tool is None or tc.lint_argv is None:
            return self._skipped(language, f"no linter configured for '{language}'")

        if shutil.which(tc.lint_tool) is None:
            return self._skipped(
                language, f"{tc.lint_tool} not found on PATH — install it to enable lint checks"
            )

        with materialized(code, tc.extension) as (file_path, work):
            argv = tc.lint_argv(file_path, work)
            output = run_command(argv, cwd=work)

        if output.returncode == 0:
            return ValidationResult(validator=self.name, language=language, ok=True)

        diagnostics = parse_diagnostics(output.combined, tool=tc.lint_tool)
        if not diagnostics:
            diagnostics = [fallback_diagnostic(output, tool=tc.lint_tool)]
        # Lint findings are *advisory* — style/formatting must never block the pipeline or
        # the compiler-driven fix loop. Surface everything as warnings and stay "ok"; the
        # compiler/AST validator is the only hard gate.
        for diag in diagnostics:
            diag.severity = "warning"
        return ValidationResult(
            validator=self.name, language=language, ok=True, diagnostics=diagnostics
        )
