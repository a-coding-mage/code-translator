"""Configuration and environment discovery.

Keeps secret/key handling in one place so the translator, reviewers, CLI, and MCP
server all resolve credentials the same way. We never hard-code keys; ``GEMINI_API_KEY``
is read from the environment or a discovered ``.env`` file.
"""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import find_dotenv, load_dotenv

# Where this package lives; ``parent.parent`` is the repo root for both editable installs
# and source checkouts, so a repo-root ``.env`` is found no matter the working directory.
_REPO_ROOT = Path(__file__).resolve().parent.parent


def _env_candidates() -> list[Path]:
    """Ordered ``.env`` locations to load (most authoritative first).

    The repo-root/package-relative files come first so the project's own ``.env`` wins
    even when the server is launched from an unrelated working directory (as an MCP
    client does). Current-directory locations follow, and finally a walk *up* from the
    cwd via :func:`find_dotenv`, mirroring how the CLI is normally run from the repo.
    """
    candidates = [
        _REPO_ROOT / ".env",
        _REPO_ROOT / "src" / ".env",
        Path.cwd() / ".env",
        Path.cwd() / "src" / ".env",
    ]
    walked = find_dotenv(usecwd=True)
    if walked:
        candidates.append(Path(walked))
    return candidates


_loaded = False
_loaded_from: Path | None = None


def load_env() -> Path | None:
    """Load every ``.env`` we can find (de-duplicated). Idempotent across calls.

    Returns the first/most-authoritative path that was loaded, or ``None`` if no file
    was found (the process environment may still provide the keys).
    """
    global _loaded, _loaded_from
    if _loaded:
        return _loaded_from
    found: Path | None = None
    seen: set[Path] = set()
    for candidate in _env_candidates():
        resolved = candidate.resolve()
        if resolved in seen or not resolved.is_file():
            continue
        seen.add(resolved)
        # ``override=False`` so a real environment variable always wins over the file,
        # and so the first (most authoritative) file wins over later ones.
        load_dotenv(resolved, override=False)
        if found is None:
            found = resolved
    _loaded = True
    _loaded_from = found
    return found


def get_gemini_api_key() -> str:
    """Return the Gemini/Gemma API key or raise a clear, actionable error."""
    if not _loaded:
        load_env()
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise MissingApiKeyError(
            "GEMINI_API_KEY is not set. Add it to src/.env (or a .env in the project "
            "root), or export it in your shell, then try again."
        )
    return key


class MissingApiKeyError(RuntimeError):
    """Raised when a required API key is missing."""
