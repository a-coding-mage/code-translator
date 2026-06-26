"""MCP server exposing the translator and reviewer as tools.

Lets any MCP client (Claude Desktop, IDE agents, etc.) use the same pipeline as the CLI:
translate with Gemma, review/fix with Claude or Codex, or run both. Each tool returns a
structured result plus a ``log`` of the stages it went through, so clients can show
progress just like the CLI does.

Run with: ``code-translator-mcp`` or ``python -m code_translator.mcp_server``.
"""

from __future__ import annotations

import sys
from typing import Any, Callable, TypeVar

import anyio
from mcp.server.fastmcp import Context, FastMCP

from . import translate as do_translate
from . import translate_and_review
from .config import load_env
from .languages import supported_languages
from .review import review as do_review
from .reviewers import availability as reviewer_availability
from .translator import DEFAULT_MODEL
from .ui import CollectingReporter, ProgressEvent, ProgressHook
from .validators import availability as validator_availability
from .validators.base import Diagnostic

mcp = FastMCP("code-translator")

T = TypeVar("T")

# ProgressEvent levels -> MCP log levels (which only knows these four).
_LOG_LEVEL = {
    "stage": "info",
    "info": "info",
    "success": "info",
    "warn": "warning",
    "error": "error",
}


def _diag(d: Diagnostic) -> dict[str, Any]:
    return {
        "message": d.message,
        "severity": d.severity,
        "line": d.line,
        "column": d.column,
        "tool": d.tool,
    }


async def _run_with_progress(
    ctx: Context,
    work: Callable[[ProgressHook], T],
) -> tuple[T, CollectingReporter]:
    """Run a blocking pipeline callable, streaming its progress to the MCP client.

    ``work`` receives the progress hook to pass into the pipeline and returns the
    pipeline result. The review tools can run for minutes (Claude/Codex at max effort,
    looped). MCP clients reset their per-call timeout whenever they receive a
    notification for an in-flight request, so forwarding each stage event as a progress
    + log notification both keeps the call alive past the client's default (~120s)
    ceiling and gives the agent live progress instead of silence.

    The pipeline is synchronous, so it runs in a worker thread; the (sync) progress hook
    fires there and bounces each event back onto the event loop to send the notification.
    """
    collector = CollectingReporter()
    step = 0

    async def _notify(event: ProgressEvent) -> None:
        nonlocal step
        step += 1
        text = f"[{event.level}] {event.message}"
        # report_progress is the keepalive for clients that sent a progressToken; the log
        # message reaches the rest. Never let a reporting hiccup break the pipeline.
        try:
            await ctx.report_progress(progress=step, message=text)
        except Exception:
            pass
        try:
            await ctx.log(level=_LOG_LEVEL.get(event.level, "info"), message=event.message)
        except Exception:
            pass

    def hook(event: ProgressEvent) -> None:
        collector(event)
        if event.level == "stream":
            return  # don't flood the client with raw token chunks
        try:
            anyio.from_thread.run(_notify, event)
        except Exception:
            pass

    result = await anyio.to_thread.run_sync(lambda: work(hook))
    return result, collector


@mcp.tool()
async def translate_code(
    source_code: str,
    target_language: str,
    ctx: Context,
    source_language: str | None = None,
    source_path: str | None = None,
    model: str = DEFAULT_MODEL,
) -> dict[str, Any]:
    """Translate source code into a target language with Gemma.

    Returns the translated ``code``, the ``model`` used, and a stage ``log``.
    """
    result, reporter = await _run_with_progress(
        ctx,
        lambda hook: do_translate(
            source_code,
            target_language,
            source_language=source_language,
            source_path=source_path,
            model=model,
            on_progress=hook,
            stream=False,
        ),
    )
    return {
        "code": result.code,
        "model": result.model,
        "target_language": result.target_language,
        "log": reporter.as_log(),
    }


@mcp.tool()
async def review_code(
    code: str,
    target_language: str,
    reviewer: str,
    ctx: Context,
    source_code: str | None = None,
    model: str | None = None,
    max_iterations: int = 3,
) -> dict[str, Any]:
    """Validate code and have a reviewer (``"claude"`` or ``"codex"``) fix it.

    The ``reviewer`` argument is required — the caller chooses the provider.
    """
    result, reporter = await _run_with_progress(
        ctx,
        lambda hook: do_review(
            code,
            target_language=target_language,
            reviewer=reviewer,
            source_code=source_code,
            model=model,
            max_iterations=max_iterations,
            on_progress=hook,
        ),
    )
    return {
        "code": result.code,
        "reviewer": result.reviewer,
        "model": result.model,
        "iterations": result.iterations,
        "fixed": result.fixed,
        "validation_ok": result.validation_ok,
        "remaining": [_diag(d) for d in result.remaining_errors],
        "log": reporter.as_log(),
    }


@mcp.tool()
async def translate_and_review_code(
    source_code: str,
    target_language: str,
    reviewer: str,
    ctx: Context,
    source_language: str | None = None,
    source_path: str | None = None,
    translate_model: str = DEFAULT_MODEL,
    review_model: str | None = None,
    max_iterations: int = 3,
) -> dict[str, Any]:
    """Full pipeline: translate with Gemma, then validate + review/fix with the reviewer."""
    result, reporter = await _run_with_progress(
        ctx,
        lambda hook: translate_and_review(
            source_code,
            target_language,
            reviewer,
            source_language=source_language,
            source_path=source_path,
            translate_model=translate_model,
            review_model=review_model,
            max_iterations=max_iterations,
            on_progress=hook,
        ),
    )
    return {
        "code": result.code,
        "translation_model": result.translation.model,
        "reviewer": result.review.reviewer,
        "review_model": result.review.model,
        "iterations": result.review.iterations,
        "fixed": result.review.fixed,
        "validation_ok": result.review.validation_ok,
        "remaining": [_diag(d) for d in result.review.remaining_errors],
        "log": reporter.as_log(),
    }


@mcp.tool()
def list_supported_languages() -> dict[str, Any]:
    """List supported target languages and which validator toolchains are installed."""
    langs = []
    for lang in supported_languages():
        validators = [
            {"validator": v, "tool": tool, "available": avail}
            for v, tool, avail in validator_availability(lang)
        ]
        langs.append({"language": lang, "validators": validators})
    return {"languages": langs}


@mcp.tool()
def list_reviewers() -> dict[str, Any]:
    """List review providers and whether each is available in this environment."""
    return {
        "reviewers": [
            {"name": name, "default_model": model, "available": available}
            for name, model, available in reviewer_availability()
        ]
    }


def main() -> None:
    """Entry point for the ``code-translator-mcp`` console script (stdio transport)."""
    # Resolve credentials the same way the CLI does, up front, so a missing/loaded ``.env``
    # is reported at startup instead of mid-tool-call. Log to STDERR only — stdout is the
    # MCP stdio protocol channel and must carry nothing but JSON-RPC.
    env_path = load_env()
    if env_path is not None:
        print(f"[code-translator] loaded credentials from {env_path}", file=sys.stderr)
    else:
        print(
            "[code-translator] no .env found; relying on process environment "
            "(set GEMINI_API_KEY for translation)",
            file=sys.stderr,
        )
    mcp.run()


if __name__ == "__main__":
    main()
