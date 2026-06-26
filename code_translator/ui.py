"""Progress reporting shared by the CLI and the MCP server.

Every stage of the pipeline emits a :class:`ProgressEvent` through an optional hook so
the user always knows what's happening (the project ``RULE``: be communicative). The CLI
renders these as colored lines; the MCP server collects them into a structured log.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Literal

import colorama
from colorama import Fore, Style

colorama.just_fix_windows_console()

ProgressLevel = Literal["stage", "info", "success", "warn", "error", "stream"]

# A hook receives each event. ``None`` means "no reporting" (library use without UI).
ProgressHook = Callable[["ProgressEvent"], None]


@dataclass
class ProgressEvent:
    level: ProgressLevel
    message: str


def emit(hook: ProgressHook | None, level: ProgressLevel, message: str) -> None:
    """Send an event to the hook if one is registered."""
    if hook is not None:
        hook(ProgressEvent(level=level, message=message))


_PREFIX = {
    "stage": (Fore.CYAN + Style.BRIGHT, "▶"),
    "info": (Fore.BLUE, "·"),
    "success": (Fore.GREEN + Style.BRIGHT, "✓"),
    "warn": (Fore.YELLOW + Style.BRIGHT, "!"),
    "error": (Fore.RED + Style.BRIGHT, "✗"),
}


class ConsoleReporter:
    """Renders progress events to the terminal with color."""

    def __init__(self, *, stream_inline: bool = True) -> None:
        # When True, ``stream`` events (token chunks) are written without a newline.
        self.stream_inline = stream_inline
        self._streaming = False
        # Only emit color when attached to a real terminal; piped output stays clean.
        import sys

        self._use_color = bool(getattr(sys.stdout, "isatty", lambda: False)())

    def __call__(self, event: ProgressEvent) -> None:
        if event.level == "stream":
            if self.stream_inline:
                print(event.message, end="", flush=True)
                self._streaming = True
            return
        if self._streaming:
            print()  # close the streamed line
            self._streaming = False
        color, glyph = _PREFIX.get(event.level, (Fore.WHITE, "·"))
        if self._use_color:
            print(f"{color}{glyph}{Style.RESET_ALL} {event.message}")
        else:
            print(f"{glyph} {event.message}")


@dataclass
class CollectingReporter:
    """Collects events into a list (used by the MCP server to return a stage log)."""

    events: list[ProgressEvent] = field(default_factory=list)

    def __call__(self, event: ProgressEvent) -> None:
        self.events.append(event)

    def as_log(self) -> list[str]:
        """Return human-readable lines, omitting raw token-stream chunks."""
        return [
            f"[{e.level}] {e.message}"
            for e in self.events
            if e.level != "stream"
        ]
