"""Translation stage — turns source code into a target language with Gemma.

This is a *library* module (no argparse, no ``sys.exit``): the CLI and the MCP server
both call :func:`translate`. Any Gemini/Gemma model id is accepted; the default stays
``gemma-4-26b-a4b-it``.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from google import genai
from google.genai import errors as genai_errors
from google.genai import types
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential

from .config import get_gemini_api_key
from .languages import language_for_suffix, normalize_language
from .ui import ProgressHook, emit

DEFAULT_MODEL = "gemma-4-26b-a4b-it"

# Retry the generation call on transient API failures (5xx, and 429 rate limits).
_MAX_ATTEMPTS = 4


def _is_transient(exc: BaseException) -> bool:
    if isinstance(exc, genai_errors.ServerError):
        return True
    if isinstance(exc, genai_errors.ClientError):
        return getattr(exc, "code", None) == 429
    return False

SYSTEM_INSTRUCTION = """You translate code from one programming language to another while preserving semantics, symbol names, type intent, memory/lifecycle behavior, and performance-sensitive structure.

Rules:
- Output only the translated code.
- Respect the syntax and idioms of the target programming language.
- Preserve ABI-facing names and behavior wherever the target language permits it.
- If the source uses library or kernel symbols, assume equivalent symbols are available in the target unless translation requires a small shim.
- If the target language lacks a source-language feature such as macros, unwrap it into explicit code or a minimal equivalent helper.
- Preserve comments when they explain behavior, contracts, or exported APIs.
- Do not wrap the output in Markdown fences.
"""


@dataclass
class TranslationResult:
    """The outcome of a translation call."""

    code: str
    target_language: str
    model: str
    source_language: str | None = None


def build_prompt(
    *,
    source_code: str,
    target: str,
    source_language: str | None,
    source_path: Path | None,
) -> str:
    """Assemble the user prompt for the translation request."""
    src_lang = source_language or "plain text"
    path_line = f"Source path: {source_path}\n" if source_path else ""
    return f"""Translate this {src_lang} source file to {target}.

{path_line}Target language: {target}

{source_code}
"""


def output_path_for(
    source_path: Path, target: str, explicit_output: Path | None
) -> Path:
    """Derive an output path from the target language unless one is given explicitly."""
    if explicit_output:
        return explicit_output
    suffix = ".go" if target.lower() in {"go", "golang"} else f".{target.lower()}"
    return source_path.with_suffix(suffix)


def translate(
    source_code: str,
    target: str,
    *,
    source_language: str | None = None,
    source_path: Path | str | None = None,
    model: str = DEFAULT_MODEL,
    api_key: str | None = None,
    on_progress: ProgressHook | None = None,
    stream: bool = True,
) -> TranslationResult:
    """Translate ``source_code`` into ``target`` using a Gemma/Gemini model.

    Parameters mirror what both the CLI and MCP server need. ``on_progress`` receives
    streamed token chunks and stage messages so callers can show live progress.
    """
    target = normalize_language(target)
    path = Path(source_path) if source_path is not None else None
    if source_language is None and path is not None:
        source_language = language_for_suffix(path.suffix)

    key = api_key or get_gemini_api_key()

    emit(on_progress, "stage", f"Translating to {target} with {model}…")

    client = genai.Client(api_key=key)
    contents = [
        types.Content(
            role="user",
            parts=[
                types.Part.from_text(
                    text=build_prompt(
                        source_code=source_code,
                        target=target,
                        source_language=source_language,
                        source_path=path,
                    )
                )
            ],
        )
    ]
    config = types.GenerateContentConfig(
        temperature=0,
        system_instruction=[types.Part.from_text(text=SYSTEM_INSTRUCTION)],
    )

    def _generate() -> str:
        if stream:
            chunks: list[str] = []
            for chunk in client.models.generate_content_stream(
                model=model, contents=contents, config=config
            ):
                if text := chunk.text:
                    chunks.append(text)
                    emit(on_progress, "stream", text)
            return "".join(chunks)
        response = client.models.generate_content(
            model=model, contents=contents, config=config
        )
        return response.text or ""

    retryer = Retrying(
        stop=stop_after_attempt(_MAX_ATTEMPTS),
        wait=wait_exponential(multiplier=1, min=2, max=30),
        retry=retry_if_exception(_is_transient),
        reraise=True,
        before_sleep=lambda state: emit(
            on_progress,
            "warn",
            f"Transient API error from the model; retrying "
            f"(attempt {state.attempt_number + 1}/{_MAX_ATTEMPTS})…",
        ),
    )
    code = _strip_code_fences(retryer(_generate))
    emit(on_progress, "success", f"Translation complete ({len(code)} chars).")
    return TranslationResult(
        code=code,
        target_language=target,
        model=model,
        source_language=source_language,
    )


def _strip_code_fences(text: str) -> str:
    """Remove a wrapping Markdown code fence if the model added one anyway."""
    stripped = text.strip()
    if not stripped.startswith("```"):
        return text
    lines = stripped.splitlines()
    # Drop the opening fence (which may carry a language tag) and a closing fence.
    lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines) + ("\n" if text.endswith("\n") else "")
