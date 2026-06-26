"""Dependency checks for validator toolchains.

Scans the system (``shutil.which``) for the compiler/AST checker and linter each supported
language needs, reports which are missing, and — crucially — tells the user the command to
install each missing tool for their platform.

Python's AST check is built in (no external tool), so every language always has *some* AST
validation available; the rest light up as you install their toolchains.
"""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass
from typing import Iterable, Literal

from ..languages import get_toolchain, normalize_language, supported_languages

DependencyKind = Literal["ast", "linter"]


def _platform_key() -> str:
    if sys.platform.startswith("win"):
        return "win32"
    if sys.platform == "darwin":
        return "darwin"
    return "linux"


# Per-tool installation commands, keyed by platform. ``default`` is used when a tool is
# installed the same way everywhere (e.g. via pip/npm/go). These are best-effort hints;
# the exact package may vary by distro.
_INSTALL_COMMANDS: dict[str, dict[str, str]] = {
    "clang": {
        "win32": "winget install --id LLVM.LLVM",
        "darwin": "brew install llvm",
        "linux": "sudo apt install clang",
    },
    "clang++": {
        "win32": "winget install --id LLVM.LLVM",
        "darwin": "brew install llvm",
        "linux": "sudo apt install clang",
    },
    "clang-format": {
        "win32": "winget install --id LLVM.LLVM",
        "darwin": "brew install clang-format",
        "linux": "sudo apt install clang-format",
    },
    "zig": {
        "win32": "winget install --id zig.zig",
        "darwin": "brew install zig",
        "linux": "snap install zig --classic",
    },
    "gofmt": {  # ships with the Go toolchain
        "win32": "winget install --id GoLang.Go",
        "darwin": "brew install go",
        "linux": "sudo apt install golang-go",
    },
    "staticcheck": {
        "default": "go install honnef.co/go/tools/cmd/staticcheck@latest",
    },
    "rustc": {  # installed via rustup
        "win32": "winget install --id Rustlang.Rustup",
        "darwin": "brew install rustup-init && rustup-init -y",
        "linux": "curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh",
    },
    "rustfmt": {
        "default": "rustup component add rustfmt",
    },
    "node": {
        "win32": "winget install --id OpenJS.NodeJS",
        "darwin": "brew install node",
        "linux": "sudo apt install nodejs npm",
    },
    "tsc": {
        "default": "npm install -g typescript",
    },
    "eslint": {
        "default": "npm install -g eslint",
    },
    "javac": {  # JDK
        "win32": "winget install --id Microsoft.OpenJDK.21",
        "darwin": "brew install openjdk",
        "linux": "sudo apt install default-jdk",
    },
    "ruff": {
        "default": "pip install ruff",
    },
}


def install_command(tool: str | None) -> str | None:
    """Return the install command for ``tool`` on the current platform, if known."""
    if tool is None:
        return None
    table = _INSTALL_COMMANDS.get(tool)
    if not table:
        return None
    return table.get(_platform_key()) or table.get("default")


@dataclass(frozen=True, slots=True)
class DependencyCheck:
    """Availability of one compiler/AST checker or linter."""

    language: str
    kind: DependencyKind
    tool: str | None
    available: bool

    @property
    def display_tool(self) -> str:
        return self.tool or "builtin"

    @property
    def install_command(self) -> str | None:
        """How to install this tool on the current platform (``None`` if builtin/unknown)."""
        return install_command(self.tool)


class MissingValidatorDependencies(RuntimeError):
    """Raised when one or more supported validator tools are missing."""

    def __init__(self, missing: Iterable[DependencyCheck]) -> None:
        self.missing = tuple(missing)
        super().__init__(_format_missing(self.missing))


def dependency_checks(languages: Iterable[str] | None = None) -> tuple[DependencyCheck, ...]:
    """Return fast availability checks for each configured AST checker and linter."""
    names = supported_languages() if languages is None else languages
    which_cache: dict[str, bool] = {}
    checks: list[DependencyCheck] = []

    for language in names:
        language = normalize_language(language)
        tc = get_toolchain(language)
        if tc is None:
            continue

        checks.append(
            DependencyCheck(
                language=language,
                kind="ast",
                tool=tc.compile_tool,
                available=_is_available(tc.compile_tool, which_cache),
            )
        )
        if tc.lint_tool is not None:
            checks.append(
                DependencyCheck(
                    language=language,
                    kind="linter",
                    tool=tc.lint_tool,
                    available=_is_available(tc.lint_tool, which_cache),
                )
            )

    return tuple(checks)


def missing_dependencies(languages: Iterable[str] | None = None) -> tuple[DependencyCheck, ...]:
    """Return configured validator dependencies that are not available on PATH."""
    return tuple(check for check in dependency_checks(languages) if not check.available)


def missing_ast_dependencies(
    languages: Iterable[str] | None = None,
) -> tuple[DependencyCheck, ...]:
    """Missing *AST/compiler* checkers specifically (the languages without AST validation)."""
    return tuple(
        check
        for check in dependency_checks(languages)
        if check.kind == "ast" and not check.available
    )


@dataclass(frozen=True, slots=True)
class InstallHint:
    """A unique missing tool plus how to install it and which languages need it."""

    tool: str
    kind: DependencyKind
    install_command: str | None
    languages: tuple[str, ...]


def missing_install_hints(languages: Iterable[str] | None = None) -> tuple[InstallHint, ...]:
    """Deduplicate missing tools across languages into per-tool install hints.

    ``clang`` flagged for both C and C++, for example, collapses into a single hint listing
    both languages — so the report has one line per tool to install, not one per language.
    """
    by_tool: dict[str, dict[str, object]] = {}
    for check in missing_dependencies(languages):
        if check.tool is None:
            continue
        entry = by_tool.setdefault(
            check.tool,
            {"kind": check.kind, "cmd": check.install_command, "langs": []},
        )
        langs = entry["langs"]
        assert isinstance(langs, list)
        if check.language not in langs:
            langs.append(check.language)

    return tuple(
        InstallHint(
            tool=tool,
            kind=info["kind"],  # type: ignore[arg-type]
            install_command=info["cmd"],  # type: ignore[arg-type]
            languages=tuple(info["langs"]),  # type: ignore[arg-type]
        )
        for tool, info in sorted(by_tool.items())
    )


def all_dependencies_available(languages: Iterable[str] | None = None) -> bool:
    """Whether every configured validator dependency is available."""
    return not missing_dependencies(languages)


def ensure_dependencies(
    languages: Iterable[str] | None = None,
) -> tuple[DependencyCheck, ...]:
    """Raise if any configured AST checker or linter is unavailable."""
    checks = dependency_checks(languages)
    missing = tuple(check for check in checks if not check.available)
    if missing:
        raise MissingValidatorDependencies(missing)
    return checks


ensure_available = ensure_dependencies
ensure_all_available = ensure_dependencies


def _is_available(tool: str | None, cache: dict[str, bool]) -> bool:
    if tool is None:
        return True
    available = cache.get(tool)
    if available is None:
        available = shutil.which(tool) is not None
        cache[tool] = available
    return available


def _format_missing(missing: Iterable[DependencyCheck]) -> str:
    rows = tuple(missing)
    if not rows:
        return "All validator dependencies are available."
    lines = ["Missing validator dependencies (install to enable their checks):"]
    for row in rows:
        cmd = row.install_command or "see the tool's documentation"
        lines.append(f"  - {row.language} {row.kind} '{row.display_tool}'  ->  {cmd}")
    return "\n".join(lines)


__all__ = [
    "DependencyCheck",
    "InstallHint",
    "MissingValidatorDependencies",
    "all_dependencies_available",
    "dependency_checks",
    "ensure_all_available",
    "ensure_available",
    "ensure_dependencies",
    "install_command",
    "missing_ast_dependencies",
    "missing_dependencies",
    "missing_install_hints",
]
