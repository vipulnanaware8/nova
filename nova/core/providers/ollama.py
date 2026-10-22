"""Local model via Ollama (SRS 3.11, offline mode).

Used automatically when the cloud model can't be reached, or as the main model if
the user picks "Local (offline)". Only tools that work without internet are offered,
which also keeps the small model accurate.
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import requests

from nova.core.providers.base import Provider, ProviderError, Step, ToolCall
from nova.core.tools import Tool, ToolResult

OFFLINE_AGENTS = {"system", "files", "media", "reminders", "memory", "clipboard", "assistant",
                  "automations", "smarthome", "meetings"}


def is_available(url: str, model: str, timeout: float = 1.5) -> bool:
    try:
        tags = requests.get(url.rstrip("/") + "/api/tags", timeout=timeout).json()
    except (requests.RequestException, ValueError):
        return False
    names = {m.get("name", "") for m in tags.get("models", [])}
    return model in names or f"{model}:latest" in names


class OllamaProvider(Provider):
    name = "offline"

    def __init__(self, settings, api_key: str = "", check_cancel=lambda: None):
        self.settings = settings
        self.check_cancel = check_cancel
        self.messages: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.messages = []

    @property
    def is_empty(self) -> bool:
        return not self.messages

    def add_user(self, text: str, attachments: list | None = None) -> None:
        if attachments:
            from nova.core import attachments as att_mod

            _, note = att_mod.prepare(set(), attachments)
            text = f"{text}\n\n{note}".strip()
        self.messages.append({"role": "user", "content": text})

    def step(self, system: str, tools: list[Tool], computer: bool = False) -> Step:
        offered = [t for t in tools if t.agent in OFFLINE_AGENTS]
        body = {
            "model": self.settings.offline_model,
            "messages": [{"role": "system", "content": system}] + self.messages,
            "tools": [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                        "parameters": t.schema()}} for t in offered],
            "stream": False,
            "keep_alive": "5m",  # unload soon after use: the PC is short on memory
            "options": {"temperature": 0.2, "num_ctx": 8192},
        }
        try:
            r = requests.post(self.settings.ollama_url.rstrip("/") + "/api/chat", json=body, timeout=180)
        except requests.ConnectionError as e:
            raise ProviderError("offline_unavailable", "The offline model (Ollama) isn't running.") from e
        except requests.Timeout as e:
            raise ProviderError("other", "The offline model took too long.") from e
        if r.status_code == 404 and "not found" in r.text:
            raise ProviderError("offline_unavailable",
                                f"The offline model isn't downloaded yet. Run: ollama pull {self.settings.offline_model}")
        if r.status_code >= 400:
            raise ProviderError("other", f"Offline model error: {r.text[:200]}")
        self.check_cancel()
        msg = r.json().get("message", {})
        self.messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            calls.append(ToolCall(c.get("id") or uuid.uuid4().hex, fn.get("name", ""), args))
        return Step(text=(msg.get("content") or "").strip(), tool_calls=calls)

    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        for call, res in results:
            self.messages.append({"role": "tool", "tool_name": call.name,
                                  "content": res.text if res.ok else f"Error: {res.text}"})
