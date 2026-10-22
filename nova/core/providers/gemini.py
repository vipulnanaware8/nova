"""Google Gemini via the Gemini API (google-genai SDK)."""

from __future__ import annotations

import logging
import time

import httpx

from google import genai
from google.genai import errors, types

from nova.core.providers.base import Provider, ProviderError, Step, ToolCall
from nova.core.tools import Tool, ToolResult


log = logging.getLogger("nova.gemini")

# Tried in order when the main model is overloaded
# (the 2.5 models were retired: 404 "no longer available"; -latest aliases follow Google's current models)
REQUEST_TIMEOUT_MS = 60_000
FALLBACK_MODELS = ["gemini-flash-lite-latest", "gemini-3.5-flash-lite", "gemini-flash-latest"]
# A request routed to a strong model first tries the other strong ones: the lite models get agent work wrong
STRONG_MODELS = ["gemini-3.5-flash", "gemini-flash-latest"]


class GeminiProvider(Provider):
    name = "gemini"
    # Google Search grounding can't be combined with function calling on every plan/model,
    # so web search stays a Claude feature for now.
    supports_web_search = False
    attachment_caps = {"image", "pdf", "audio", "video"}

    def __init__(self, settings, api_key: str, check_cancel):
        self.settings = settings
        # Without a timeout a stalled reply (seen on the hotspot) hangs Nova forever; ms, must stay >= 10 s
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS))
        self.check_cancel = check_cancel
        self.contents: list[types.Content] = []

    def reset(self) -> None:
        self.contents = []

    @property
    def is_empty(self) -> bool:
        return not self.contents

    def add_user(self, text: str, attachments: list | None = None) -> None:
        parts = []
        if attachments:
            from nova.core import attachments as att_mod

            native, note = att_mod.prepare(self.attachment_caps, attachments)
            for a in native:
                try:
                    parts.append(att_mod.gemini_part(a, self.client))
                except Exception as e:
                    note += f"\n(Couldn't upload {a.name}: {type(e).__name__})"
            text = f"{text}\n\n{note}".strip()
        self.contents.append(types.Content(role="user", parts=parts + [types.Part.from_text(text=text)]))

    def step(self, system: str, tools: list[Tool], computer: bool = False) -> Step:
        # Gemini has no equivalent of Claude's computer toolset here; `computer` is ignored.
        decls = [
            types.FunctionDeclaration(name=t.name, description=t.description, parameters_json_schema=t.schema())
            for t in tools
        ]
        config = types.GenerateContentConfig(
            system_instruction=system,
            tools=[types.Tool(function_declarations=decls)] if decls else None,
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        response = self._generate(config)
        self.check_cancel()

        candidate = (response.candidates or [None])[0]
        if candidate is None or candidate.content is None:
            reason = getattr(candidate, "finish_reason", None) if candidate else None
            blocked = getattr(response.prompt_feedback, "block_reason", None)
            if blocked or (reason and "SAFETY" in str(reason)):
                return Step(refused=True)
            return Step(text="")
        # Append the model turn unchanged: it carries thought signatures Gemini needs back
        self.contents.append(candidate.content)
        calls = []
        for i, part in enumerate(candidate.content.parts or []):
            fc = part.function_call
            if fc:
                calls.append(ToolCall(fc.id or f"call_{len(self.contents)}_{i}", fc.name, dict(fc.args or {})))
        text = "".join(p.text for p in (candidate.content.parts or []) if p.text and not p.thought).strip()
        return Step(text=text, tool_calls=calls)

    def _generate(self, config):
        """Call Gemini, riding out 'overloaded' (503) errors: retry with short pauses, then try
        backup models. Google's free tier returns 503 often at busy times."""
        main = self.model_override or self.settings.gemini_model
        # one quick retry, then the backup models (waiting longer on an overloaded model made replies take ~18 s)
        attempts = [(main, 0), (main, 1)]
        if main in STRONG_MODELS or main == self.settings.gemini_strong_model:
            attempts = [(main, 0)] + [(m, 0) for m in STRONG_MODELS if m != main]
        attempts += [(m, 0) for m in FALLBACK_MODELS if m != main and (m, 0) not in attempts]
        last: Exception | None = None
        dead: set[str] = set()  # models that answered 404 - don't wait and retry them
        for model, pause in attempts:
            if model in dead:
                continue
            if pause:
                time.sleep(pause)
                self.check_cancel()
            try:
                response = self.client.models.generate_content(model=model, contents=self.contents, config=config)
                self._record(model, response)
                return response
            except errors.ClientError as e:
                if e.code in (401, 403):
                    raise ProviderError("auth", str(e)) from e
                if e.code == 429:
                    raise ProviderError("rate_limit", str(e)) from e
                if e.code == 404:
                    last = e  # model retired / not available on this key: try the next one
                    dead.add(model)
                    log.warning("Gemini model %s not available (404); trying the next one", model)
                    continue
                raise ProviderError("other", f"Gemini API error {e.code}") from e
            except errors.ServerError as e:
                last = e  # 500/503: Google is busy - retry
                log.info("Gemini %s busy (%s); retrying", model, e.code)
            except httpx.TimeoutException as e:
                last = e  # Google stalled: treat like "busy" and try again / the next model
                log.info("Gemini %s timed out; retrying", model)
            except (OSError, ConnectionError, httpx.TransportError) as e:
                # httpx network errors (dropped Wi-Fi mid-reply) aren't OSError subclasses
                raise ProviderError("connection", str(e)) from e
        raise ProviderError("overloaded", "Gemini's servers are busy right now") from last

    def _record(self, model: str, response) -> None:
        from nova.core import usage

        meta = getattr(response, "usage_metadata", None)
        if meta is not None:
            out = (meta.candidates_token_count or 0) + (getattr(meta, "thoughts_token_count", 0) or 0)
            usage.record(model, meta.prompt_token_count or 0, out, self.settings)

    def add_tool_results(self, results: list[tuple[ToolCall, ToolResult]]) -> None:
        parts = []
        images = []
        for call, res in results:
            payload = {"result": res.text} if res.ok else {"error": res.text}
            part = types.Part.from_function_response(name=call.name, response=payload)
            if not call.id.startswith("call_"):
                part.function_response.id = call.id
            parts.append(part)
            if res.image_png:
                images.append(types.Part.from_bytes(data=res.image_png, mime_type="image/png"))
        self.contents.append(types.Content(role="user", parts=parts + images))
