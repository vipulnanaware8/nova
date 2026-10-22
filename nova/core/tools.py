"""Tool registry shared by all agents.

Each agent module declares its tools with the @tool decorator. The orchestrator
turns the registry into Claude tool definitions and enforces permission levels
(SRS SF-2): "safe" runs immediately, "ask" needs the user's confirmation,
"blocked" never runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

SAFE, ASK, BLOCKED = "safe", "ask", "blocked"


@dataclass
class ToolResult:
    text: str
    ok: bool = True
    # Data for actionlog undo handlers: {"kind": "...", ...}
    undo: dict[str, Any] | None = None
    # Optional image (PNG bytes) to show Claude, e.g. a screenshot
    image_png: bytes | None = None
    # Files the tool made for the user (e.g. a generated picture) - shown in the chat
    files: list[str] | None = None


@dataclass
class Tool:
    name: str
    agent: str
    description: str
    properties: dict[str, Any]
    required: list[str]
    level: str
    fn: Callable[..., ToolResult | str]
    # Builds the question shown/spoken before an "ask" tool runs
    confirm: Callable[[dict[str, Any]], str] | None = None
    # Tools that only read state are never logged
    logged: bool = True
    # Hide the tool when it can't work, e.g. its account isn't linked
    available: Callable[[], bool] | None = None
    # False for permission-only entries (e.g. computer_control) that aren't sent to the model
    model_visible: bool = True

    def schema(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": self.properties,
            "required": self.required,
            "additionalProperties": False,
        }

    def is_available(self) -> bool:
        return self.available is None or self.available()


REGISTRY: dict[str, Tool] = {}


def tool(
    name: str,
    agent: str,
    description: str,
    properties: dict[str, Any] | None = None,
    required: list[str] | None = None,
    level: str = SAFE,
    confirm: Callable[[dict[str, Any]], str] | None = None,
    logged: bool = True,
    available: Callable[[], bool] | None = None,
    model_visible: bool = True,
):
    def deco(fn):
        REGISTRY[name] = Tool(
            name=name,
            agent=agent,
            description=description,
            properties=properties or {},
            required=required or [],
            level=level,
            fn=fn,
            confirm=confirm,
            logged=logged,
            available=available,
            model_visible=model_visible,
        )
        return fn

    return deco


def load_all_agents() -> None:
    """Import every agent module so its tools register themselves."""
    from nova.agents import (  # noqa: F401
        automations, clipboard, demos, files, google, images, interpreter, journal, knowledge, live, media, meetings, memory,
        messaging, microsoft, phone, phone_hands, reminders, screen, skills, smartdevices, smarthome, system,
        terminal, web,
    )
    from nova.core import guardian, history, learned, mcp_host  # noqa: F401 (guardian/history/learned register tools)

    mcp_host.register_tools()
