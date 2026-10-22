"""Any OpenAI-compatible chat API: OpenAI, NVIDIA, Groq, OpenRouter, xAI, DeepSeek, Mistral, Together,
Fireworks, Perplexity, Cerebras, Hugging Face (see nova.core.aikeys.SPECS)."""

from __future__ import annotations

import base64
import json
import logging
import time
import uuid
from typing import Any

import requests

from nova.core.providers.base import Provider, ProviderError, Step, ToolCall
from nova.core.tools import Tool, ToolResult

log = logging.getLogger("nova.openai_compat")


class OpenAICompatProvider(Provider):
    def __init__(self, settings, api_key: str, check_cancel=lambda: None, spec=None, model: str = ""):
        from nova.core.aikeys import SPECS

        self.spec = spec or SPECS["openai"]
        self.name = self.spec.id
        self.model = model or (self.spec.models[0] if self.spec.models else "")
        self.settings = settings
        self.api_key = api_key
        self.check_cancel = check_cancel
        self.messages: list[dict[str, Any]] = []
        self.attachment_caps = {"image"} if self.spec.vision else set()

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
        content: list[dict[str, Any]] = [{"type": "text", "text": f"{text}\n\n{note}".strip()}]
        for a in native:
            try:
                data, mime = att_mod.image_for_upload(a)
            except Exception as e:
                content[0]["text"] += f"\n(Couldn't open {a.name}: {type(e).__name__})"
                continue
            url = f"data:{mime};base64," + base64.b64encode(data).decode()
            content.append({"type": "image_url", "image_url": {"url": url}})
        self.messages.append({"role": "user", "content": content if len(content) > 1 else content[0]["text"]})

    def step(self, system: str, tools: list[Tool], computer: bool = False) -> Step:
        body: dict[str, Any] = {
            "messages": [{"role": "system", "content": system}] + self.messages,
            "temperature": 0.2,
            "max_tokens": 2048,
        }
        if tools and self.spec.tools:
            body["tools"] = [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                               "parameters": t.schema()}} for t in tools]
            body["tool_choice"] = "auto"
        data = self._post(body)
        self.check_cancel()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        if choice.get("finish_reason") == "content_filter":
            return Step(refused=True)
        kept: dict[str, Any] = {"role": "assistant", "content": msg.get("content") or ""}
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args) if args.strip() else {}
                except ValueError:
                    args = {}
            if not isinstance(args, dict):
                args = {}
            cid = c.get("id") or "call_" + uuid.uuid4().hex[:12]
            calls.append(ToolCall(cid, fn.get("name", ""), args))
            kept.setdefault("tool_calls", []).append(
                {"id": cid, "type": "function", "function": {"name": fn.get("name", ""), "arguments": json.dumps(args)}})
        self.messages.append(kept)
        return Step(text=(msg.get("content") or "").strip(), tool_calls=calls)

    def _post(self, body: dict) -> dict:
        main = self.model_override or self.model
        # one quick retry, then the provider's other preferred models (missing ones answer 404 and are skipped)
        attempts = [(main, 0), (main, 1)] + [(m, 0) for m in self.spec.models if m != main]
        headers = {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}
        dead: set[str] = set()
        last = ""
        for model, pause in attempts:
            if model in dead:
                continue
            if pause:
                time.sleep(pause)
                self.check_cancel()
            try:
                r = requests.post(self.spec.base_url + "/chat/completions", json={**body, "model": model},
                                  headers=headers, timeout=60)
            except requests.Timeout:
                last = f"{model} timed out"
                log.info("%s %s timed out; trying again", self.name, model)
                continue
            except requests.RequestException as e:
                raise ProviderError("connection", str(e)) from e
            if r.status_code == 200:
                data = r.json()
                self._record(model, data)
                return data
            if r.status_code in (401, 403):
                raise ProviderError("auth", r.text[:200])
            if r.status_code in (402, 429):  # 402 = out of credits
                raise ProviderError("rate_limit", r.text[:200])
            low = r.text.lower()
            if r.status_code in (404, 410) or (r.status_code == 400 and "model" in low and "not" in low):
                dead.add(model)  # model not offered to this key: try the next one
                log.warning("%s model %s not available (%s); trying the next one", self.name, model, r.status_code)
                last = r.text[:200]
                continue
            if r.status_code >= 500:
                last = r.text[:200]
                log.info("%s %s busy (%s); retrying", self.name, model, r.status_code)
                continue
            raise ProviderError("other", f"{self.spec.name} API error {r.status_code}: {r.text[:200]}")
        raise ProviderError("overloaded", f"{self.spec.name}'s servers are busy right now ({last})")

    def _record(self, model: str, data: dict) -> None:
        from nova.core import usage

        u = data.get("usage") or {}
        usage.record(model, u.get("prompt_tokens") or 0, u.get("completion_tokens") or 0, self.settings)

    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        for call, res in results:
            text = res.text if res.ok else f"Error: {res.text}"
            if res.image_png:
                text += "\n(A screenshot was taken, but this model can't see images.)"
            self.messages.append({"role": "tool", "tool_call_id": call.id, "content": text})
