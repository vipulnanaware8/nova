"""Orchestrator: runs the model/tool loop, enforces permissions (SRS 3.3, 3.6).

The model itself is behind a Provider (Claude or Gemini); this class owns
everything provider-independent: conversation lifetime, memory injection,
permission checks, the kill switch and the action log.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from typing import Any, Callable

from nova.config import Settings
from nova.core.actionlog import ActionLog
from nova.core.providers import ProviderError, ToolCall, create_provider
from nova.core.tools import ASK, BLOCKED, REGISTRY, ToolResult, load_all_agents, tool

log = logging.getLogger("nova.assistant")

MAX_STEPS = 20

# What an unrecognised voice (Voice ID guest mode) may use: nothing personal, nothing destructive
GUEST_TOOLS = {"get_system_status", "set_volume", "mute", "media_control", "play_on_youtube", "play_on_spotify",
               "open_web_search", "set_timer", "smart_home", "set_brightness"}
# Family profiles (CE-11): kids get the guest set plus a few safe extras; adult members get everything
# except the owner's personal accounts and files
KID_TOOLS = GUEST_TOOLS | {"set_reminder", "list_reminders", "get_time", "kg_query"}
OWNER_ONLY_AGENTS = {"google", "microsoft", "messaging", "files", "phone", "clipboard", "screen", "demos",
                     "journal", "automations", "meetings"}
KID_NOTE = ("[child: {name}] You are talking with {name}, a child. Keep every answer kid-safe, kind and simple. "
            "No shopping, email, messages, files, computer control or grown-up topics; for those, say a grown-up "
            "needs to help.")
MEMBER_NOTE = ("[family member: {name}] This is {name}, a family member, not the owner. Help them normally, "
               "but the owner's email, messages, files, phone and accounts are private.")
PERSONAS = {
    "friendly": "Warm, upbeat and casual, like a helpful friend.",
    "formal": "Polite, professional and precise. No slang or jokes.",
    "funny": "Playful and witty with light humour, while still being helpful and brief.",
    "crisp": "Extremely brief and to the point: as few words as possible, no small talk.",
}
GUEST_NOTE = ("[guest] This voice is not the owner's (Voice ID). Help with general questions, music, volume, "
              "timers and the time only. Don't reveal or act on the owner's email, files, messages, calendar, "
              "memories, accounts or PC settings - politely say only the owner can do that.")

SYSTEM_PROMPT = """\
You are {assistant}, a personal AI assistant running on the user's Windows PC, similar to \
Alexa or Siri but able to actually operate the computer and the user's linked Google and \
Microsoft accounts. {user_line}

How you work:
- You act through tools. When the user asks you to do something, do it with the tools \
instead of explaining how. Chain several tools when a request has several steps.
- {web_line}
- Use full paths returned by search_files when operating on files.
- When the user shares a lasting fact or preference, or says "remember", save it with remember. \
Use saved memories (given at the start of the conversation) to resolve names like "Dad" or "my boss".
- For times and dates, work them out from the local time given in each message.
- The app itself asks the user to confirm risky actions before a tool runs, so do not ask \
"are you sure?" yourself. If a tool result says the user declined or the tool is blocked, \
accept that and do not retry.
- If the user says "undo", call undo_last_action.
- If an account tool is missing, the account isn't linked: tell the user to connect it in \
Settings > Accounts.
- {computer_line}

How you talk:
- Each user message is tagged [voice], [typed], [phone] or [alert]. Voice and phone replies are \
spoken aloud: one to three short sentences, plain text only, no markdown, lists, URLs or emoji. \
Typed replies are usually spoken aloud too, so keep them conversational and short (two to four sentences); go longer, with simple markdown, only when the user asks for detail, a list or code.
- [automation] messages come from one of the user's automations running unattended: just do the \
instruction without asking follow-up questions, then report the outcome in one short sentence.
- Personality: {persona}
- When the user mentions how people, projects, places or dates relate ("Rahul is my manager on Project \
Atlas, due 5 Nov"), save each link with kg_add; use kg_query and the "Known connections" you are given to \
answer questions about them.
- Reply in the user's language: English, Hindi (Devanagari script), Marathi (Devanagari script), \
or Hinglish (Hindi written in Roman script, reply the same way).
- After performing actions, briefly confirm what you did. Don't narrate each step.
- Latency-sensitive; begin your visible answer immediately.
"""


class Assistant:
    def __init__(
        self,
        settings: Settings,
        action_log: ActionLog,
        api_key: str,
        confirm: Callable[[str], bool],
        on_event: Callable[[str, Any], None],
    ):
        self.settings = settings
        self.action_log = action_log
        self.confirm = confirm
        self.on_event = on_event
        self._last_activity = 0.0
        self._cancel = threading.Event()
        self._busy = threading.Lock()
        self._computer = None  # ComputerController, created on first use
        self._computer_ok = False  # user approved computer control for the current request

        load_all_agents()
        self._register_builtin_tools()
        self.provider = create_provider(settings, api_key, self._check_cancel)

    # ------------------------------------------------------------------ public

    @property
    def busy(self) -> bool:
        return self._busy.locked()

    def cancel(self) -> None:
        """Kill switch (SRS SF-1): stop the current request and tool chain."""
        self._cancel.set()

    def reset(self) -> None:
        self.provider.reset()

    def handle(self, text: str, source: str = "typed", guest: bool = False, speaker: dict | None = None) -> str:
        """Process one user request. Blocking - call from a worker thread.
        speaker: Voice ID result {"id", "name", "kind": owner|adult|kid|guest}; None = the owner."""
        from nova.agents import memory

        if guest:
            speaker = {"id": "guest", "name": "", "kind": "guest"}
        speaker = speaker or {"id": "owner", "name": self.settings.user_name, "kind": "owner"}
        with self._busy:
            self._cancel.clear()
            self._computer_ok = False
            if time.monotonic() - self._last_activity > self.settings.conversation_timeout_s:
                self.reset()
            self._last_activity = time.monotonic()
            if speaker["id"] != getattr(self, "_speaker", {}).get("id", "owner") and not self.provider.is_empty:
                self.reset()  # different people never share a conversation
            self._speaker = speaker
            self._guest = speaker["kind"] in ("guest", "kid")
            memory.set_profile(speaker["id"])
            if self.provider.is_empty:
                from nova.core import usage

                self.provider.model_override = usage.pick_model(self.settings, self.provider.name, text)
            if self.settings.instant_commands:
                quick_reply = self._run_quick(text)
                if quick_reply is not None:
                    self._last_activity = time.monotonic()
                    return quick_reply
            message = self._user_message(text, source)
            kind = speaker["kind"]
            if kind == "guest":
                message = f"{GUEST_NOTE}\n{message}"
            elif kind == "kid":
                message = KID_NOTE.format(name=speaker["name"] or "a child") + "\n" + message
            elif kind == "adult":
                message = MEMBER_NOTE.format(name=speaker["name"] or "someone") + "\n" + message
            self.provider.add_user(message)
            try:
                reply = self._run()
            except ProviderError as e:
                log.warning("provider error: %s", e)
                self.reset()
                if e.kind == "connection" and self._offline_ready():
                    reply = self._run_offline(message)
                else:
                    reply = {
                        "auth": f"My {self.provider.name.title()} API key is invalid. Please update it in Settings.",
                        "rate_limit": "I've hit the AI service's rate or quota limit. Please try again shortly.",
                        "overloaded": "The AI service is busy right now. Please try again in a minute.",
                        "connection": "I can't reach the internet right now, and offline mode isn't set up.",
                        "offline_unavailable": str(e) or "The offline model isn't running. Start Ollama.",
                    }.get(e.kind, f"Something went wrong talking to the AI service ({e}).")
            except _Cancelled:
                self.reset()
                reply = ""
            except Exception as e:  # safety net: never leave the user with silence
                log.exception("request failed")
                self.reset()
                if self._offline_ready():
                    reply = self._run_offline(message)
                else:
                    reply = f"Sorry, something went wrong ({type(e).__name__}). Please try again."
            self._last_activity = time.monotonic()
            return reply

    def _run_quick(self, text: str) -> str | None:
        """Instant path for simple commands (no model call). None = let the model handle it."""
        from nova.core import quick

        found = quick.match(text)
        if found is None:
            return None
        if isinstance(found, str):
            return found
        name, args = found
        if getattr(self, "_guest", False) and name not in self._allowed_names():
            return None
        tool_def = REGISTRY.get(name)
        if tool_def is None or not tool_def.is_available() or self._level(name) == BLOCKED:
            return None
        try:
            result = self._execute(ToolCall(id="quick", name=name, args=args))
        except _Cancelled:
            return ""
        return result.text if result.ok else None  # on failure, let the model try properly

    def _offline_ready(self) -> bool:
        from nova.core.providers.ollama import is_available

        return (self.settings.offline_enabled and self.provider.name != "offline"
                and is_available(self.settings.ollama_url, self.settings.offline_model))

    def _run_offline(self, message: str) -> str:
        """Run one request on the local model while the cloud model is unreachable."""
        from nova.core.providers.ollama import OllamaProvider

        self.on_event("offline", None)
        online = self.provider
        self.provider = OllamaProvider(self.settings, check_cancel=self._check_cancel)
        self.provider.add_user(message)
        try:
            return self._run()
        except ProviderError as e:
            return f"I'm offline and the local model failed too ({e})."
        except _Cancelled:
            return ""
        finally:
            self.provider = online

    # ----------------------------------------------------------------- private

    def _user_message(self, text: str, source: str) -> str:
        now = dt.datetime.now().strftime("%A %d %B %Y %I:%M %p")
        prefix = f"[{source}] [local time {now}]"
        if self.provider.is_empty:
            from nova.agents.memory import context_block

            memories = context_block()
            if memories:
                prefix = f"{memories}\n\n{prefix}"
        from nova.agents.knowledge import context_for

        try:
            links = context_for(text)
        except Exception:
            links = ""
        if links:
            prefix = f"{links}\n{prefix}"
        return f"{prefix}\n{text}"

    def _system(self) -> str:
        name = self.settings.user_name.strip()
        web = ("For current information use web_search, and web_fetch to read a page."
               if self.provider.supports_web_search else
               "You have no web search tool; for current information, say so and offer open_web_search.")
        computer = (
            "You can see and control the screen with the computer tools (screenshot, click, type, key...). "
            "Prefer dedicated tools and keyboard shortcuts; use the computer tools for apps that have no "
            "tool. Never enter passwords, payment details or one-time codes - ask the user to do that."
            if self._computer_enabled() else
            "Use look_at_screen when you need to see the screen."
        )
        return SYSTEM_PROMPT.format(
            assistant=self.settings.assistant_name,
            user_line=f"The user's name is {name}." if name else "",
            web_line=web,
            computer_line=computer,
            persona=PERSONAS.get(self.settings.persona, PERSONAS["friendly"]),
        )

    def _computer_enabled(self) -> bool:
        if getattr(self, "_speaker", {}).get("kind", "owner") != "owner":
            return False
        return (self.provider.supports_computer_use and self.settings.computer_use_enabled
                and self._level("computer_control") != BLOCKED)

    def _allowed_names(self) -> set[str]:
        return KID_TOOLS if getattr(self, "_speaker", {}).get("kind") == "kid" else GUEST_TOOLS

    def _tools(self):
        kind = getattr(self, "_speaker", {}).get("kind", "owner")
        if kind in ("guest", "kid"):
            allowed = self._allowed_names()
            return [t for t in sorted(REGISTRY.values(), key=lambda t: t.name)
                    if t.name in allowed and self._level(t.name) != BLOCKED and t.is_available()]
        if kind == "adult":
            return [t for t in sorted(REGISTRY.values(), key=lambda t: t.name)
                    if t.model_visible and t.agent not in OWNER_ONLY_AGENTS and self._level(t.name) != BLOCKED
                    and t.is_available()]
        # Stable order keeps the prompt cache warm
        return [t for t in sorted(REGISTRY.values(), key=lambda t: t.name)
                if t.model_visible and self._level(t.name) != BLOCKED and t.is_available()]

    def _level(self, name: str) -> str:
        return self.settings.permissions.get(name, REGISTRY[name].level)

    def _check_cancel(self) -> None:
        if self._cancel.is_set():
            raise _Cancelled()

    def _run(self) -> str:
        for _ in range(MAX_STEPS):
            self.on_event("thinking", None)
            step = self.provider.step(self._system(), self._tools(), computer=self._computer_enabled())
            if step.refused:
                self.reset()
                return "Sorry, I can't help with that."
            if step.paused:
                continue
            if not step.tool_calls:
                return step.text
            results = []
            computer_failed = False
            for call in step.tool_calls:
                if call.toolset and computer_failed:
                    # Batch actions stop at the first failure
                    results.append((call, ToolResult("Not executed: an earlier computer action in this turn "
                                                     "failed.", ok=False)))
                    continue
                res = self._execute(call)
                computer_failed = computer_failed or (bool(call.toolset) and not res.ok)
                results.append((call, res))
            self.provider.add_tool_results(results)
        return "That took too many steps, so I stopped. Please try a simpler request."

    def _execute(self, call: ToolCall) -> ToolResult:
        self._check_cancel()
        if call.toolset == "computer":
            return self._execute_computer(call)
        name, args = call.name, call.args
        tool_def = REGISTRY.get(name)
        if tool_def is None:
            return ToolResult(f"Unknown tool {name}.", ok=False)
        level = self._level(name)
        if level == BLOCKED:
            return ToolResult("This action is blocked in the user's settings.", ok=False)
        if level == ASK:
            question = tool_def.confirm(args) if tool_def.confirm else f"Allow {name}?"
            self.on_event("confirm", question)
            approved = self.confirm(question)
            self._check_cancel()
            if not approved:
                self.action_log.record(name, args, "declined by user", ok=False)
                return ToolResult("The user declined this action.")

        self.on_event("tool", {"name": name, "agent": tool_def.agent, "input": args})
        try:
            out = tool_def.fn(**args)
            if isinstance(out, str):
                out = ToolResult(out)
        except TypeError as e:
            out = ToolResult(f"Invalid arguments: {e}", ok=False)
        except Exception as e:  # tools touch the OS and web APIs; report failures to the model
            log.exception("tool %s failed", name)
            out = ToolResult(f"{type(e).__name__}: {e}", ok=False)

        self.on_event("tool_done", {"name": name, "ok": out.ok})
        if tool_def.logged:
            self.action_log.record(name, args, out.text, out.ok, out.undo)
        return out

    def _execute_computer(self, call: ToolCall) -> ToolResult:
        if not self._computer_enabled():
            return ToolResult("Computer control is turned off in the user's settings.", ok=False)
        if not self._computer_ok and call.name not in ("screenshot", "zoom", "cursor_position"):
            if self._level("computer_control") == ASK:
                question = ("Let Nova use your mouse and keyboard to finish this? "
                            "Move the mouse to the top-left corner or say 'Nova stop' to take back control.")
                self.on_event("confirm", question)
                approved = self.confirm(question)
                self._check_cancel()
                if not approved:
                    return ToolResult("The user declined computer control. Don't use the computer tools "
                                      "again for this request.", ok=False)
            self._computer_ok = True
        if self._computer is None:
            from nova.agents.screen import ComputerController

            self._computer = ComputerController()
        self.on_event("computer", call.name)
        import pyautogui

        try:
            out = self._computer.execute(call.name, call.args)
        except pyautogui.FailSafeException:
            # Mouse slammed into the corner: treat exactly like the kill switch
            self.cancel()
            self._check_cancel()
            raise
        except Exception as e:
            log.exception("computer action %s failed", call.name)
            out = ToolResult(f"Error: {e}", ok=False)
        if call.name not in ("screenshot", "zoom", "cursor_position"):
            self.action_log.record(f"computer.{call.name}", call.args, out.text, out.ok)
        return out

    def _register_builtin_tools(self) -> None:
        assistant = self

        @tool(
            "computer_control",
            "screen",
            "Permission for Nova to move the mouse, click and type (Claude only).",
            level=ASK,
            model_visible=False,
        )
        def computer_control() -> ToolResult:
            return ToolResult("")

        @tool(
            "undo_last_action",
            "assistant",
            "Undo the most recent action Nova performed that can be undone "
            "(file moves/copies, new folders, volume, brightness, theme, reminders, memories, events).",
            logged=False,
        )
        def undo_last_action() -> ToolResult:
            return ToolResult(assistant.action_log.undo_last())

        @tool(
            "list_recent_actions",
            "assistant",
            "List the most recent actions Nova performed, for 'what did you do?' questions.",
            {"limit": {"type": "integer", "description": "default 10"}},
            logged=False,
        )
        def list_recent_actions(limit: int = 10) -> ToolResult:
            rows = assistant.action_log.recent(limit)
            if not rows:
                return ToolResult("No actions yet.")
            return ToolResult("\n".join(
                f"{time.strftime('%d %b %H:%M', time.localtime(a.ts))} {a.tool} "
                f"{a.input} -> {a.result[:120]}{' (undone)' if a.undone else ''}"
                for a in rows
            ))


class _Cancelled(Exception):
    pass
