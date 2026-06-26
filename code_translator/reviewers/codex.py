"""Codex reviewer — drives the ``codex`` CLI non-interactively.

Runs ``codex exec`` at the highest reasoning effort, reading the strict-review prompt from
stdin and capturing the agent's final message via ``--output-last-message``. The model
defaults to Codex's configured latest; auth is handled by the codex CLI's own login.
"""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

from ..ui import ProgressHook, emit
from ..validators.base import Diagnostic
from .base import Reviewer, ReviewerError, build_review_prompt, strip_code_fences

# Highest reasoning effort for the review pass. Model is left to the codex default (its
# latest) unless the caller overrides it.
DEFAULT_REASONING_EFFORT = "high"
_TIMEOUT_SECONDS = 900


class CodexReviewer(Reviewer):
    name = "codex"
    default_model = "(codex default)"

    def is_available(self) -> bool:
        return shutil.which("codex") is not None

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
        codex = shutil.which("codex")
        if codex is None:
            raise ReviewerError(
                "The 'codex' CLI was not found on PATH. Install it and run `codex login`, "
                "or choose the claude reviewer."
            )

        prompt = build_review_prompt(
            source_code=source_code,
            translated_code=translated_code,
            target_language=target_language,
            diagnostics=diagnostics,
        )

        model_label = model or "codex default (latest)"
        emit(
            on_progress,
            "stage",
            f"Reviewing with Codex ({model_label}, reasoning effort={DEFAULT_REASONING_EFFORT})…",
        )

        with tempfile.TemporaryDirectory(prefix="ct_codex_") as tmp:
            out_file = Path(tmp) / "last_message.txt"
            argv = [
                codex,
                "exec",
                "-c",
                f"model_reasoning_effort={DEFAULT_REASONING_EFFORT}",
                "--sandbox",
                "read-only",
                "--skip-git-repo-check",
                "--ephemeral",
                "--color",
                "never",
                "-o",
                str(out_file),
            ]
            if model:
                argv += ["-m", model]
            argv.append("-")  # read the prompt from stdin

            try:
                proc = subprocess.run(
                    argv,
                    input=prompt,
                    capture_output=True,
                    text=True,
                    # Force UTF-8 both ways — codex requires a UTF-8 prompt on stdin, and
                    # the default Windows codepage (cp1252) would corrupt it.
                    encoding="utf-8",
                    errors="replace",
                    timeout=_TIMEOUT_SECONDS,
                )
            except subprocess.TimeoutExpired as exc:
                raise ReviewerError(
                    f"Codex review timed out after {_TIMEOUT_SECONDS}s."
                ) from exc

            output = ""
            if out_file.is_file():
                output = out_file.read_text(encoding="utf-8")

        if not output.strip():
            # Fall back to stdout if the last-message file wasn't written.
            output = proc.stdout or ""

        if not output.strip():
            detail = (proc.stderr or "").strip().splitlines()
            tail = "\n".join(detail[-8:]) if detail else f"exit code {proc.returncode}"
            raise ReviewerError(f"Codex returned no output.\n{tail}")

        fixed = strip_code_fences(output)
        emit(on_progress, "success", "Codex produced a corrected translation.")
        return fixed
