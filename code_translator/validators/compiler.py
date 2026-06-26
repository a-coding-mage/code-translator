"""Compiler / AST validator.

Uses the target language's own compiler (or, for Python, the stdlib compiler) to check
that the translated code is syntactically and structurally valid. This is the strongest
signal that a translation is at least *well-formed* in the target language.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from ..languages import get_toolchain
from .base import Diagnostic, ValidationResult, Validator
from ._runner import fallback_diagnostic, materialized, parse_diagnostics, run_command


class CompilerValidator(Validator):
    name = "compiler"

    def applies_to(self, language: str) -> bool:
        return get_toolchain(language) is not None

    def is_available(self, language: str) -> bool:
        tc = get_toolchain(language)
        if tc is None:
            return False
        if tc.compile_tool is None:
            return True  # in-process (Python) — always available
        return shutil.which(tc.compile_tool) is not None

    def validate(
        self, code: str, *, language: str, path: Path | None = None
    ) -> ValidationResult:
        tc = get_toolchain(language)
        if tc is None:
            return self._skipped(language, f"no compiler configured for '{language}'")

        # Python: check in-process with the standard compiler — no external binary needed.
        if tc.compile_tool is None:
            return self._compile_python(code, language, path)

        if shutil.which(tc.compile_tool) is None:
            return self._skipped(
                language, f"{tc.compile_tool} not found on PATH — install it to enable compile checks"
            )

        with materialized(code, tc.extension) as (file_path, work):
            argv = tc.compile_argv(file_path, work)  # type: ignore[misc]
            output = run_command(argv, cwd=work)

        if output.returncode == 0:
            return ValidationResult(validator=self.name, language=language, ok=True)

        diagnostics = parse_diagnostics(output.combined, tool=tc.compile_tool)
        if not diagnostics:
            diagnostics = [fallback_diagnostic(output, tool=tc.compile_tool)]
        ok = not any(d.severity == "error" for d in diagnostics)
        return ValidationResult(
            validator=self.name, language=language, ok=ok, diagnostics=diagnostics
        )

    def _compile_python(
        self, code: str, language: str, path: Path | None
    ) -> ValidationResult:
        filename = str(path) if path else "<translation>.py"
        try:
            compile(code, filename, "exec")
            return ValidationResult(validator=self.name, language=language, ok=True)
        except SyntaxError as exc:
            diag = Diagnostic(
                message=exc.msg or "syntax error",
                severity="error",
                line=exc.lineno,
                column=exc.offset,
                tool="python-compile",
            )
            return ValidationResult(
                validator=self.name, language=language, ok=False, diagnostics=[diag]
            )
