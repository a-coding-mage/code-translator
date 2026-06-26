"""Validator plugin contract.

A validator inspects translated code for one *kind* of problem (syntax/AST, or style)
in a given target language. Every validator must be able to:

- say which language it handles (``applies_to``),
- report whether its toolchain is actually installed (``is_available``), and
- run and return a structured :class:`ValidationResult`.

Concrete validators (compiler, linter) live alongside this file and are wired together by
``code_translator/validators/__init__.py``.
"""

from __future__ import annotations

import abc
from dataclasses import dataclass, field
from pathlib import Path

Severity = str  # "error" | "warning" | "note"


@dataclass
class Diagnostic:
    """A single problem found in the code."""

    message: str
    severity: Severity = "error"
    line: int | None = None
    column: int | None = None
    tool: str | None = None

    def render(self) -> str:
        loc = ""
        if self.line is not None:
            loc = f":{self.line}" + (f":{self.column}" if self.column is not None else "")
        where = f"{self.tool}{loc}" if self.tool else (loc or "")
        prefix = f"{where} " if where else ""
        return f"{prefix}{self.severity}: {self.message}".strip()


@dataclass
class ValidationResult:
    """Outcome of running one validator."""

    validator: str
    language: str
    ok: bool = True
    skipped: bool = False
    reason: str | None = None  # why it was skipped (e.g. "zig not found on PATH")
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "error"]

    def summary(self) -> str:
        if self.skipped:
            return f"{self.validator}: skipped ({self.reason})"
        if self.ok:
            return f"{self.validator}: passed"
        return f"{self.validator}: {len(self.errors)} error(s)"


class Validator(abc.ABC):
    """Base class all validator plugins implement."""

    #: Short identifier, e.g. ``"compiler"`` or ``"linter"``.
    name: str = "validator"

    @abc.abstractmethod
    def applies_to(self, language: str) -> bool:
        """Whether this validator knows how to handle ``language``."""

    @abc.abstractmethod
    def is_available(self, language: str) -> bool:
        """Whether the underlying toolchain is installed for ``language``."""

    @abc.abstractmethod
    def validate(
        self, code: str, *, language: str, path: Path | None = None
    ) -> ValidationResult:
        """Run the check and return a structured result."""

    # Shared helper so subclasses report skips consistently.
    def _skipped(self, language: str, reason: str) -> ValidationResult:
        return ValidationResult(
            validator=self.name, language=language, ok=True, skipped=True, reason=reason
        )
