"""Command-line interface.

A pleasant, communicative CLI over the library:

  code-translator translate SOURCE [TARGET] -o OUT
  code-translator review FILE -l LANG --reviewer claude|codex
  code-translator run SOURCE [TARGET] -o OUT --reviewer claude|codex
  code-translator doctor

Every command narrates what it's doing (the project RULE) via colored stage output.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click
from colorama import Fore, Style

from . import translate as do_translate
from . import translate_and_review
from .config import MissingApiKeyError
from .languages import (
    extension_for_language,
    language_for_suffix,
    normalize_language,
    supported_languages,
)
from .review import review as do_review
from .reviewers import ReviewerError, availability as reviewer_availability, reviewer_names
from .translator import DEFAULT_MODEL, output_path_for
from .ui import ConsoleReporter
from .validators import availability as validator_availability
from .validators.dependencies import missing_ast_dependencies, missing_install_hints

REVIEWER_CHOICE = click.Choice(reviewer_names(), case_sensitive=False)


def _fail(message: str) -> None:
    click.echo(f"{Fore.RED}{Style.BRIGHT}✗{Style.RESET_ALL} {message}", err=True)
    sys.exit(1)


def _resolve_target(target: str | None, output: Path | None, source: Path) -> str:
    """Figure out the target language from an explicit value or the output extension."""
    if target:
        return normalize_language(target)
    if output is not None and output.suffix:
        return normalize_language(output.suffix.lstrip("."))
    _fail(
        "Provide a target language (e.g. `zig`) or an --output path whose extension "
        "implies it."
    )
    raise AssertionError  # unreachable; _fail exits


@click.group(context_settings={"help_option_names": ["-h", "--help"]})
@click.version_option(package_name="code-translator", message="%(prog)s %(version)s")
def cli() -> None:
    """Translate code with Gemma, then review/fix with Claude or Codex."""


# --------------------------------------------------------------------------------------
# translate
# --------------------------------------------------------------------------------------
@cli.command()
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("target", required=False)
@click.option("-o", "--output", type=click.Path(dir_okay=False, path_type=Path), help="Output file. Defaults to SOURCE with the target extension.")
@click.option("-m", "--model", default=DEFAULT_MODEL, show_default=True, help="Gemma/Gemini model id.")
def translate(source: Path, target: str | None, output: Path | None, model: str) -> None:
    """Translate SOURCE into TARGET (Gemma only)."""
    reporter = ConsoleReporter()
    lang = _resolve_target(target, output, source)
    out_path = output_path_for(source.resolve(), lang, output)

    click.echo(f"{Fore.CYAN}{Style.BRIGHT}▶{Style.RESET_ALL} Reading {source}")
    code = source.read_text(encoding="utf-8")
    try:
        result = do_translate(
            code,
            lang,
            source_path=source,
            model=model,
            on_progress=reporter,
        )
    except MissingApiKeyError as exc:
        _fail(str(exc))
    except Exception as exc:  # pragma: no cover - surfaced to the user
        _fail(f"Translation failed: {exc}")

    out_path.write_text(result.code, encoding="utf-8")
    click.echo(f"{Fore.GREEN}{Style.BRIGHT}✓{Style.RESET_ALL} Wrote {out_path}")


# --------------------------------------------------------------------------------------
# review
# --------------------------------------------------------------------------------------
@cli.command()
@click.argument("file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("-l", "--language", help="Target language. Inferred from FILE's extension if omitted.")
@click.option("--reviewer", type=REVIEWER_CHOICE, required=True, help="Review provider.")
@click.option("--model", default=None, help="Override the reviewer's model.")
@click.option("--max-iterations", default=3, show_default=True, help="Max review/fix passes.")
@click.option("-s", "--source", type=click.Path(exists=True, dir_okay=False, path_type=Path), help="Original source file (gives the reviewer more context).")
@click.option("-o", "--output", type=click.Path(dir_okay=False, path_type=Path), help="Where to write the result. Defaults to overwriting FILE.")
def review(
    file: Path,
    language: str | None,
    reviewer: str,
    model: str | None,
    max_iterations: int,
    source: Path | None,
    output: Path | None,
) -> None:
    """Validate FILE and have the chosen reviewer fix it."""
    reporter = ConsoleReporter()
    lang = normalize_language(language) if language else language_for_suffix(file.suffix)
    if not lang:
        _fail("Could not infer the language from the file extension. Pass --language.")

    code = file.read_text(encoding="utf-8")
    source_code = source.read_text(encoding="utf-8") if source else None
    out_path = output or file

    try:
        result = do_review(
            code,
            target_language=lang,
            reviewer=reviewer,
            source_code=source_code,
            source_path=source,
            model=model,
            max_iterations=max_iterations,
            on_progress=reporter,
        )
    except ReviewerError as exc:
        _fail(str(exc))
    except Exception as exc:  # pragma: no cover
        _fail(f"Review failed: {exc}")

    out_path.write_text(result.code, encoding="utf-8")
    _report_review(result, out_path)


# --------------------------------------------------------------------------------------
# run (full pipeline)
# --------------------------------------------------------------------------------------
@cli.command()
@click.argument("source", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.argument("target", required=False)
@click.option("-o", "--output", type=click.Path(dir_okay=False, path_type=Path), help="Output file. Defaults to SOURCE with the target extension.")
@click.option("--reviewer", type=REVIEWER_CHOICE, required=True, help="Review provider.")
@click.option("-m", "--translate-model", default=DEFAULT_MODEL, show_default=True, help="Gemma/Gemini model id for translation.")
@click.option("--review-model", default=None, help="Override the reviewer's model.")
@click.option("--max-iterations", default=3, show_default=True, help="Max review/fix passes.")
def run(
    source: Path,
    target: str | None,
    output: Path | None,
    reviewer: str,
    translate_model: str,
    review_model: str | None,
    max_iterations: int,
) -> None:
    """Full pipeline: translate SOURCE, validate, then review/fix and deliver."""
    reporter = ConsoleReporter()
    lang = _resolve_target(target, output, source)
    out_path = output_path_for(source.resolve(), lang, output)

    click.echo(f"{Fore.CYAN}{Style.BRIGHT}▶{Style.RESET_ALL} Reading {source}")
    code = source.read_text(encoding="utf-8")
    try:
        result = translate_and_review(
            code,
            lang,
            reviewer,
            source_path=source,
            translate_model=translate_model,
            review_model=review_model,
            max_iterations=max_iterations,
            on_progress=reporter,
        )
    except MissingApiKeyError as exc:
        _fail(str(exc))
    except ReviewerError as exc:
        _fail(str(exc))
    except Exception as exc:  # pragma: no cover
        _fail(f"Pipeline failed: {exc}")

    out_path.write_text(result.code, encoding="utf-8")
    _report_review(result.review, out_path)


# --------------------------------------------------------------------------------------
# doctor
# --------------------------------------------------------------------------------------
@cli.command()
def doctor() -> None:
    """Show supported languages, available toolchains, and reviewer availability."""
    ok = f"{Fore.GREEN}available{Style.RESET_ALL}"
    no = f"{Fore.YELLOW}missing{Style.RESET_ALL}"

    click.echo(f"{Style.BRIGHT}Reviewers{Style.RESET_ALL}")
    for name, default_model, available in reviewer_availability():
        click.echo(f"  {name:<8} {ok if available else no}  (model: {default_model})")

    click.echo(f"\n{Style.BRIGHT}Target languages & validators{Style.RESET_ALL}")
    for lang in supported_languages():
        rows = validator_availability(lang)
        parts = []
        for vname, tool, avail in rows:
            label = tool or "builtin"
            mark = f"{Fore.GREEN}on{Style.RESET_ALL}" if avail else f"{Fore.YELLOW}off{Style.RESET_ALL}"
            parts.append(f"{vname}={label}:{mark}")
        ext = extension_for_language(lang)
        click.echo(f"  {lang:<11} ({ext})  " + "  ".join(parts))

    # AST coverage: which languages currently have no compiler/AST validation available.
    missing_ast = missing_ast_dependencies()
    if missing_ast:
        langs = ", ".join(sorted({c.language for c in missing_ast}))
        click.echo(
            f"\n{Fore.YELLOW}{Style.BRIGHT}!{Style.RESET_ALL} AST validation unavailable for: {langs} "
            "(toolchain not installed)."
        )
    else:
        click.echo(
            f"\n{Fore.GREEN}{Style.BRIGHT}✓{Style.RESET_ALL} AST validation available for every supported language."
        )

    # Tell the user exactly how to install each missing tool on their platform.
    hints = missing_install_hints()
    if hints:
        click.echo(f"\n{Style.BRIGHT}Install missing toolchains{Style.RESET_ALL}")
        for hint in hints:
            cmd = hint.install_command or "(see the tool's documentation)"
            langs = ", ".join(hint.languages)
            click.echo(
                f"  {Fore.YELLOW}{hint.tool}{Style.RESET_ALL} "
                f"[{hint.kind} for {langs}]\n"
                f"      {Fore.CYAN}{cmd}{Style.RESET_ALL}"
            )

    click.echo(
        f"\n{Fore.BLUE}·{Style.RESET_ALL} Missing toolchains are skipped during validation, "
        "not treated as failures."
    )


def _report_review(result, out_path: Path) -> None:
    """Print a short post-review summary."""
    status = (
        f"{Fore.GREEN}{Style.BRIGHT}✓{Style.RESET_ALL}"
        if result.validation_ok
        else f"{Fore.YELLOW}{Style.BRIGHT}!{Style.RESET_ALL}"
    )
    click.echo(
        f"{status} Reviewed with {result.reviewer} "
        f"({result.iterations} pass(es); "
        f"{'fixed' if result.fixed else 'no changes'}). Wrote {out_path}"
    )
    if not result.validation_ok and result.remaining_errors:
        click.echo(f"{Fore.YELLOW}  Unresolved:{Style.RESET_ALL}")
        for diag in result.remaining_errors[:10]:
            click.echo(f"    {diag.render()}")


def main() -> None:
    # Make the nice glyphs render on Windows consoles whose default codepage can't
    # encode them (e.g. cp1252). Best-effort; ignored where not supported.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
        except Exception:
            pass
    cli()


if __name__ == "__main__":
    main()
