"""Language metadata + toolchain table shared across the package.

One place that knows, per supported language: its file extension, how to *compile/AST-
check* it, and how to *lint* it. Validators consult this table and detect at runtime
whether each tool is actually installed (``shutil.which``), skipping gracefully when not.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# --- canonicalization -------------------------------------------------------------

# Aliases the user (or an --output extension) might supply -> canonical language key.
_ALIASES = {
    "py": "python",
    "python3": "python",
    "c++": "cpp",
    "cxx": "cpp",
    "cc": "cpp",
    "h": "c",
    "hpp": "cpp",
    "golang": "go",
    "rs": "rust",
    "js": "javascript",
    "node": "javascript",
    "mjs": "javascript",
    "ts": "typescript",
    "kt": "kotlin",
}

# canonical language -> the file extension we write when materializing a file.
_EXTENSION = {
    "python": ".py",
    "c": ".c",
    "cpp": ".cpp",
    "zig": ".zig",
    "go": ".go",
    "rust": ".rs",
    "javascript": ".js",
    "typescript": ".ts",
    "java": ".java",
}

# file extension -> canonical language (for inferring the *source* language).
_SUFFIX_TO_LANG = {
    ".py": "python",
    ".c": "c",
    ".h": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".zig": "zig",
    ".go": "go",
    ".rs": "rust",
    ".js": "javascript",
    ".mjs": "javascript",
    ".ts": "typescript",
    ".java": "java",
}


def normalize_language(name: str) -> str:
    """Return the canonical language key for ``name`` (lower-cased, alias-resolved)."""
    key = name.strip().lower().lstrip(".")
    return _ALIASES.get(key, key)


def language_for_suffix(suffix: str) -> str | None:
    """Infer the canonical language from a file suffix like ``.c`` (or ``None``)."""
    return _SUFFIX_TO_LANG.get(suffix.lower())


def extension_for_language(language: str) -> str:
    """Return the file extension to use for a canonical language."""
    return _EXTENSION.get(normalize_language(language), f".{normalize_language(language)}")


# --- toolchain table --------------------------------------------------------------

# An argv builder receives (file_path, work_dir) and returns the command to run.
ArgvBuilder = Callable[[Path, Path], list[str]]


@dataclass(frozen=True)
class Toolchain:
    language: str
    extension: str
    # Compile / AST check. ``compile_tool is None`` means an in-process check exists
    # (Python), so no external binary is required.
    compile_tool: str | None
    compile_argv: ArgvBuilder | None
    # Style / lint check (optional; skipped if the tool isn't installed).
    lint_tool: str | None
    lint_argv: ArgvBuilder | None


LANGUAGE_TOOLCHAINS: dict[str, Toolchain] = {
    "python": Toolchain(
        language="python",
        extension=".py",
        compile_tool=None,  # handled in-process with the stdlib compiler
        compile_argv=None,
        lint_tool="ruff",
        lint_argv=lambda f, _w: ["ruff", "check", "--quiet", str(f)],
    ),
    "c": Toolchain(
        language="c",
        extension=".c",
        compile_tool="clang",
        compile_argv=lambda f, _w: ["clang", "-fsyntax-only", "-Wall", str(f)],
        lint_tool="clang-format",
        lint_argv=lambda f, _w: ["clang-format", "--dry-run", "-Werror", str(f)],
    ),
    "cpp": Toolchain(
        language="cpp",
        extension=".cpp",
        compile_tool="clang++",
        compile_argv=lambda f, _w: ["clang++", "-fsyntax-only", "-std=c++17", "-Wall", str(f)],
        lint_tool="clang-format",
        lint_argv=lambda f, _w: ["clang-format", "--dry-run", "-Werror", str(f)],
    ),
    "zig": Toolchain(
        language="zig",
        extension=".zig",
        compile_tool="zig",
        compile_argv=lambda f, _w: ["zig", "ast-check", str(f)],
        lint_tool="zig",
        lint_argv=lambda f, _w: ["zig", "fmt", "--check", str(f)],
    ),
    "go": Toolchain(
        language="go",
        extension=".go",
        compile_tool="gofmt",
        compile_argv=lambda f, _w: ["gofmt", "-e", str(f)],
        lint_tool="staticcheck",
        lint_argv=lambda f, _w: ["staticcheck", str(f)],
    ),
    "rust": Toolchain(
        language="rust",
        extension=".rs",
        compile_tool="rustc",
        compile_argv=lambda f, w: [
            "rustc", "--edition", "2021", "--crate-type", "lib",
            "--emit=metadata", "--out-dir", str(w), str(f),
        ],
        lint_tool="rustfmt",
        lint_argv=lambda f, _w: ["rustfmt", "--check", "--edition", "2021", str(f)],
    ),
    "javascript": Toolchain(
        language="javascript",
        extension=".js",
        compile_tool="node",
        compile_argv=lambda f, _w: ["node", "--check", str(f)],
        lint_tool="eslint",
        lint_argv=lambda f, _w: ["eslint", "--no-eslintrc", str(f)],
    ),
    "typescript": Toolchain(
        language="typescript",
        extension=".ts",
        compile_tool="tsc",
        compile_argv=lambda f, _w: ["tsc", "--noEmit", "--skipLibCheck", str(f)],
        lint_tool="eslint",
        lint_argv=lambda f, _w: ["eslint", "--no-eslintrc", str(f)],
    ),
    "java": Toolchain(
        language="java",
        extension=".java",
        compile_tool="javac",
        compile_argv=lambda f, w: ["javac", "-d", str(w), str(f)],
        lint_tool=None,
        lint_argv=None,
    ),
}


def supported_languages() -> list[str]:
    """Canonical languages we know how to validate."""
    return sorted(LANGUAGE_TOOLCHAINS)


def get_toolchain(language: str) -> Toolchain | None:
    """Return the toolchain for a canonical/aliased language name, or ``None``."""
    return LANGUAGE_TOOLCHAINS.get(normalize_language(language))
