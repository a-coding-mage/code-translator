"""Shared plumbing for validators that shell out to a compiler/linter.

Handles: writing the code to a temp file with the right extension, running a command with
a timeout, and parsing typical ``file:line:col: severity: message`` diagnostics emitted by
clang, rustc, zig, tsc, node, javac, and friends.
"""

from __future__ import annotations

import contextlib
import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .base import Diagnostic

# Matches "path:line:col: severity: message" and "path:line: severity: message".
# The optional leading "[A-Za-z]:" tolerates Windows drive letters (C:\...:line:col:).
_DIAG_RE = re.compile(
    r"^(?P<path>(?:[A-Za-z]:)?[^:\n]+):(?P<line>\d+):(?:(?P<col>\d+):)?\s*"
    r"(?P<sev>error|warning|note)\b[:\s]+(?P<msg>.*)$",
    re.IGNORECASE,
)


@dataclass
class CommandOutput:
    returncode: int
    stdout: str
    stderr: str

    @property
    def combined(self) -> str:
        return (self.stdout + "\n" + self.stderr).strip()


@contextlib.contextmanager
def materialized(code: str, extension: str, *, stem: str = "translation") -> Iterator[tuple[Path, Path]]:
    """Write ``code`` into a temp directory and yield ``(file_path, work_dir)``."""
    with tempfile.TemporaryDirectory(prefix="ct_validate_") as tmp:
        work = Path(tmp)
        file_path = work / f"{stem}{extension}"
        file_path.write_text(code, encoding="utf-8")
        yield file_path, work


def run_command(argv: list[str], *, cwd: Path | None = None, timeout: int = 60) -> CommandOutput:
    """Run ``argv``; never raises for tool/runtime errors — encodes them in the result."""
    try:
        proc = subprocess.run(
            argv,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
        return CommandOutput(proc.returncode, proc.stdout or "", proc.stderr or "")
    except FileNotFoundError:
        return CommandOutput(127, "", f"{argv[0]}: command not found")
    except subprocess.TimeoutExpired:
        return CommandOutput(124, "", f"{argv[0]}: timed out after {timeout}s")


def parse_diagnostics(text: str, *, tool: str) -> list[Diagnostic]:
    """Extract structured diagnostics; fall back to raw lines if nothing matches."""
    diagnostics: list[Diagnostic] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = _DIAG_RE.match(line)
        if m:
            diagnostics.append(
                Diagnostic(
                    message=m.group("msg").strip(),
                    severity=m.group("sev").lower(),
                    line=int(m.group("line")),
                    column=int(m.group("col")) if m.group("col") else None,
                    tool=tool,
                )
            )
    return diagnostics


def fallback_diagnostic(output: CommandOutput, *, tool: str) -> Diagnostic:
    """When the tool failed but emitted no parseable diagnostic, keep the raw message."""
    text = output.combined or f"{tool} exited with code {output.returncode}"
    # Keep it to a few lines so reports stay readable.
    snippet = "\n".join(text.splitlines()[:8])
    return Diagnostic(message=snippet, severity="error", tool=tool)
