"""Claude via the Anthropic API (default provider)."""

from __future__ import annotations

import base64
from typing import Any

import anthropic

from nova.core.providers.base import Provider, ProviderError, Step, ToolCall
from nova.core.tools import Tool, ToolResult

# Claude's computer-use toolset (GA, no beta header); members arrive as tool_use blocks
# named "screenshot", "left_click", ... with toolset_name == "computer".
COMPUTER_TOOLSET = {"type": "computer_toolset_20260801"}

SERVER_TOOLS = [
    {"type": "web_search_20260318", "name": "web_search"},
    {"type": "web_fetch_20260318", "name": "web_fetch"},
]


class ClaudeProvider(Provider):
    name = "claude"
    supports_web_search = True
    supports_computer_use = True
    attachment_caps = {"image", "pdf"}

    def __init__(self, settings, api_key: str, check_cancel):
        self.settings = settings
        self.client = anthropic.Anthropic(api_key=api_key)
        self.check_cancel = check_cancel
        self.messages: list[dict[str, Any]] = []

    def reset(self) -> None:
        self.messages = []

    @property
    def is_empty(self) -> bool:
        return not self.messages

    def add_user(self, text: str, attachments: list | None = None) -> None:
        if not attachments:
            self.messages.append({"role": "user", "content": text})
            return
        from nova.core import attachments as att_mod

        native, note = att_mod.prepare(self.attachment_caps, attachments)
        blocks: list[dict[str, Any]] = []
        for a in native:
            try:
                if a.kind == "pdf":
                    blocks.append({"type": "document", "title": a.name, "source": {
                        "type": "base64", "media_type": "application/pdf", "data": a.b64}})
                else:
                    data, mime = att_mod.image_for_upload(a)
                    blocks.append({"type": "image", "source": {
                        "type": "base64", "media_type": mime, "data": base64.standard_b64encode(data).decode()}})
            except Exception as e:  # e.g. an image format PIL can't open
                note += f"\n(Couldn't open {a.name}: {type(e).__name__})"
        blocks.append({"type": "text", "text": f"{text}\n\n{note}".strip()})
        self.messages.append({"role": "user", "content": blocks})

    def step(self, system: str, tools: list[Tool], computer: bool = False) -> Step:
        defs = [{"name": t.name, "description": t.description, "input_schema": t.schema()} for t in tools]
        extra = SERVER_TOOLS + ([COMPUTER_TOOLSET] if computer else [])
        try:
            message = self._request(system, defs + extra)
        except anthropic.AuthenticationError as e:
            raise ProviderError("auth", str(e)) from e
        except anthropic.RateLimitError as e:
            raise ProviderError("rate_limit", str(e)) from e
        except anthropic.APIConnectionError as e:
            raise ProviderError("connection", str(e)) from e
        except anthropic.APIStatusError as e:
            raise ProviderError("other", f"Claude API error {e.status_code}") from e

        if message.stop_reason == "refusal":
            return Step(refused=True)
        self.messages.append({"role": "assistant", "content": message.content})
        if message.stop_reason == "pause_turn":
            return Step(paused=True)
        calls = [ToolCall(b.id, b.name, dict(b.input or {}), getattr(b, "toolset_name", None))
                 for b in message.content if b.type == "tool_use"]
        text = "".join(b.text for b in message.content if b.type == "text").strip()
        return Step(text=text, tool_calls=calls if message.stop_reason == "tool_use" else [])

    def _request(self, system: str, tools: list[dict[str, Any]]):
        model = self.model_override or self.settings.model
        # The persona, permissions and linked accounts can change the system prompt or tools mid-conversation.
        # Without "drop_block" the API then rejects the earlier thinking blocks with a 400.
        betas = ["thinking-binding-controls-2026-08-01"]
        extra: dict[str, Any] = {}
        if not model.startswith("claude-haiku"):  # Haiku has no server-side fallback
            # Re-run on a fallback model if a safety classifier declines a harmless request
            betas.append("server-side-fallback-2026-07-01")
            extra["fallbacks"] = "default"
        with self.client.beta.messages.stream(
            model=model,
            max_tokens=64000,  # thinking counts towards this
            thinking={"type": "adaptive", "block_binding": {"prefix_mismatch_behavior": "drop_block"}},
            system=system,
            tools=tools,
            messages=self.messages,
            output_config={"effort": self.settings.effort},
            cache_control={"type": "ephemeral"},
            betas=betas,
            **extra,
        ) as stream:
            for _event in stream:
                self.check_cancel()
            message = stream.get_final_message()
        from nova.core import usage

        u = getattr(message, "usage", None)
        if u is not None:
            usage.record(getattr(message, "model", None) or model,
                         getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0, self.settings)
        return message

    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        blocks = []
        for call, res in results:
            content: Any = res.text
            if res.image_png:
                content = [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                 "data": base64.standard_b64encode(res.image_png).decode()}},
                    {"type": "text", "text": res.text},
                ]
            block = {"type": "tool_result", "tool_use_id": call.id, "content": content}
            if call.toolset:
                block["toolset_name"] = call.toolset  # required on every computer-toolset result
            if not res.ok:
                block["is_error"] = True
            blocks.append(block)
        # All results go back in one user message so parallel tool use keeps working
        self.messages.append({"role": "user", "content": blocks})
