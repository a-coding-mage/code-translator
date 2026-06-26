"""Claude reviewer — drives the Claude Agent SDK.

Uses the latest Opus model at the highest effort for the strict review/fix pass. Auth is
handled by the already-logged-in ``claude`` CLI that the SDK spawns; no API key is read
here. We keep it to a single controlled turn with no tools — our own pipeline owns the
validate→fix loop, so the model's only job is to return corrected code.
"""

from __future__ import annotations

import shutil

import anyio

from ..ui import ProgressHook, emit
from ..validators.base import Diagnostic
from .base import Reviewer, ReviewerError, build_review_prompt, strip_code_fences

# Latest Opus model, highest effort — per the project requirement for the review step.
DEFAULT_CLAUDE_MODEL = "claude-opus-4-8"
DEFAULT_EFFORT = "max"

_SYSTEM_PROMPT = (
    "You are a strict code-translation reviewer. You output only the corrected "
    "target-language source file — never explanations, never Markdown fences."
)


class ClaudeReviewer(Reviewer):
    name = "claude"
    default_model = DEFAULT_CLAUDE_MODEL

    def is_available(self) -> bool:
        if shutil.which("claude") is None:
            return False
        try:
            import claude_agent_sdk  # noqa: F401
        except Exception:
            return False
        return True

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
        if shutil.which("claude") is None:
            raise ReviewerError(
                "The 'claude' CLI was not found on PATH. Install Claude Code and run "
                "`claude login`, or choose the codex reviewer."
            )

        chosen_model = model or DEFAULT_CLAUDE_MODEL
        prompt = build_review_prompt(
            source_code=source_code,
            translated_code=translated_code,
            target_language=target_language,
            diagnostics=diagnostics,
        )
        emit(
            on_progress,
            "stage",
            f"Reviewing with Claude ({chosen_model}, effort={DEFAULT_EFFORT})…",
        )
        try:
            text = anyio.run(self._query, prompt, chosen_model)
        except ReviewerError:
            raise
        except Exception as exc:  # SDK/connection errors
            raise ReviewerError(f"Claude review failed: {exc}") from exc

        fixed = strip_code_fences(text)
        if not fixed.strip():
            raise ReviewerError("Claude returned an empty review result.")
        emit(on_progress, "success", "Claude produced a corrected translation.")
        return fixed

    async def _query(self, prompt: str, model: str) -> str:
        from claude_agent_sdk import (
            AssistantMessage,
            ClaudeAgentOptions,
            ResultMessage,
            TextBlock,
            query,
        )

        options = ClaudeAgentOptions(
            model=model,
            system_prompt=_SYSTEM_PROMPT,
            max_turns=1,
            effort=DEFAULT_EFFORT,
            allowed_tools=[],
            setting_sources=[],
        )

        assistant_text: list[str] = []
        result_text: str | None = None
        async for message in query(prompt=prompt, options=options):
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        assistant_text.append(block.text)
            elif isinstance(message, ResultMessage):
                result_text = getattr(message, "result", None)

        return "".join(assistant_text) or (result_text or "")
