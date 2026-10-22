"""Provider interface used by the orchestrator."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from nova.core.tools import Tool, ToolResult


@dataclass
class ToolCall:
    id: str
    name: str
    args: dict[str, Any]
    # "computer" for Claude computer-toolset members (screenshot, left_click, ...)
    toolset: str | None = None


@dataclass
class Step:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    refused: bool = False
    # Server-side work (e.g. web search) paused; call step() again to continue
    paused: bool = False


class ProviderError(Exception):
    """kind: auth | rate_limit | connection | other"""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind


class Provider(ABC):
    name = "base"
    supports_web_search = False
    supports_computer_use = False
    # File kinds the model takes directly (image, pdf, audio, video); others are sent as text
    attachment_caps: set[str] = set()
    # Smart routing: model for the current conversation (None = the configured model)
    model_override: str | None = None

    @abstractmethod
    def reset(self) -> None: ...

    @property
    @abstractmethod
    def is_empty(self) -> bool: ...

    @abstractmethod
    def add_user(self, text: str, attachments: list | None = None) -> None:
        """attachments: nova.core.attachments.Attachment list."""

    @abstractmethod
    def step(self, system: str, tools: list[Tool], computer: bool = False) -> Step:
        """Send the conversation, record the model's reply in history and return it."""

    @abstractmethod
    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None: ...
