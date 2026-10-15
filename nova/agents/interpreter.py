"""Live Interpreter (agent 16): face-to-face translation between two languages.

The desktop app registers start/stop callbacks; while the interpreter is on, Nova
listens without a wake word, translates each sentence and speaks it.
"""

from __future__ import annotations

from typing import Callable

from nova.core.tools import ToolResult, tool

AGENT = "interpreter"
LANGS = ["en", "hi", "mr"]
NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi"}

_start: Callable[[str, str], None] | None = None
_stop: Callable[[], None] | None = None


def set_controls(start: Callable[[str, str], None], stop: Callable[[], None]) -> None:
    global _start, _stop
    _start, _stop = start, stop


@tool(
    "start_interpreter",
    AGENT,
    "Start the live interpreter for a face-to-face conversation between two languages "
    "(English, Hindi, Marathi). Nova then listens continuously, translates each sentence into the other "
    "language and speaks it, until someone says 'stop interpreter'.",
    {
        "language_a": {"type": "string", "enum": LANGS},
        "language_b": {"type": "string", "enum": LANGS},
    },
    ["language_a", "language_b"],
    available=lambda: _start is not None,
)
def start_interpreter(language_a: str, language_b: str) -> ToolResult:
    if language_a == language_b:
        return ToolResult("Pick two different languages.", ok=False)
    _start(language_a, language_b)
    return ToolResult(f"Interpreter on: {NAMES[language_a]} ⇄ {NAMES[language_b]}. "
                      "Tell the user to speak one sentence at a time and say 'stop interpreter' to finish.")


@tool(
    "stop_interpreter",
    AGENT,
    "Stop the live interpreter.",
    available=lambda: _stop is not None,
)
def stop_interpreter() -> ToolResult:
    _stop()
    return ToolResult("Interpreter off.")
