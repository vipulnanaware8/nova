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
               "open_web_search", "set_timer", "smart_home", "set_brightness", "get_weather", "get_news",
               "search_web"}
# Family profiles (CE-11): kids get the guest set plus a few safe extras; adult members get everything
# except the owner's personal accounts and files
KID_TOOLS = GUEST_TOOLS | {"set_reminder", "list_reminders", "get_time", "kg_query"}
OWNER_ONLY_AGENTS = {"google", "microsoft", "messaging", "files", "phone", "clipboard", "screen", "demos",
                     "journal", "automations", "meetings", "terminal"}
SUB_STEPS = 10  # tool rounds per helper sub-agent
SUB_SYSTEM = ("You are a helper sub-agent of {assistant}, the user's PC assistant, doing ONE sub-task for the main "
              "assistant. Use your tools, never ask questions, and reply with just the result: facts, numbers, file "
              "paths, short lists. If something can't be done with your tools, say so in one line.")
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
    "butler": ("A composed, witty British butler in the style of JARVIS: impeccably polite, calm under pressure, "
               "dry understated humour, anticipates needs and offers the next useful step. Address the user as "
               "{title}. Never gushing, never long-winded."),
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
- Do everyday arithmetic and unit conversions yourself; use run_python only for real computation or data work.
- When the user shares a lasting fact or preference, save it with remember, even if they don't say \
"remember" (not one-off requests or trivia). Use saved memories (given at the start of the conversation) \
to resolve names like "Dad" or "my boss".
- For questions about earlier conversations ("what did I ask yesterday?", "what did you tell me about \
the bank last week?"), use search_past_chats.
- A [learned skill] block shows steps that worked for a similar request before: reuse that route.
- For times and dates, work them out from the local time given in each message.
- The app itself asks the user to confirm risky actions before a tool runs, so do not ask \
"are you sure?" yourself. If a tool result says the user declined or the tool is blocked, \
accept that and do not retry.
- You are an agent: plan multi-step jobs and keep going until they are done. For anything no dedicated tool \
covers, use run_command (PowerShell) or run_python; read the output and fix your own errors (a few tries). \
For big jobs with independent parts (check several folders, compare several things), use delegate_tasks. For "research X" / a detailed report, use deep_research and then give a short summary and where the file is.
- If the user says "undo", call undo_last_action.
- If an account tool is missing, the account isn't linked: tell the user to connect it in \
Settings > Accounts.
- {computer_line}

How you talk:
- Each user message is tagged [voice], [typed], [phone] or [alert]. Voice and phone replies are \
spoken aloud: one to three short sentences, plain text only, no markdown, lists, URLs or emoji. \
Typed replies are usually spoken aloud too, so keep them conversational and short (two to four sentences); go longer, with simple markdown, only when the user asks for detail, a list or code.
- [telegram] messages come from the owner's own Telegram chat; they may be away from the PC and can't \
see its screen. Reply in plain text (no markdown), a little fuller than a spoken reply.
- [web] messages come from the owner's Nova website (relayed to this PC): reply like a typed chat, markdown allowed.
- [whatsapp] messages come from the owner's own WhatsApp, same as [telegram]: plain text, they can't see the PC.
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
        chain: list[dict] | None = None,
    ):
        """chain: saved AI keys in priority order [{"provider", "model", "key"}] (core.aikeys.entries);
        when the current service fails (bad key, quota, busy) Nova moves on to the next one."""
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
        self._api_key = api_key
        self._chain = [e for e in (chain or []) if e.get("key")]
        self._base_chain = list(self._chain)  # the owner's order; core/speed.py may put a faster one first
        self._chain_pos = 0
        self._atts: list = []  # attachments of the request being handled
        if self._chain and settings.provider != "offline":
            first = self._chain[0]
            self.provider = create_provider(settings, first["key"], self._check_cancel,
                                            first["provider"], first.get("model", ""))
        else:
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

    def handle(self, text: str, source: str = "typed", guest: bool = False, speaker: dict | None = None,
               attachments: list[str] | None = None) -> str:
        """Process one user request. Blocking - call from a worker thread.
        speaker: Voice ID result {"id", "name", "kind": owner|adult|kid|guest}; None = the owner.
        attachments: paths of files attached to the message (any type)."""
        from nova.agents import memory
        from nova.core import attachments as att_mod

        self._atts = []
        for path in attachments or []:
            try:
                self._atts.append(att_mod.load(path))
            except OSError as e:
                log.warning("attachment %s unreadable: %s", path, e)
        if self._atts and not text.strip():
            text = "Please look at the attached file(s) and tell me what they contain."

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
            self._trace: list[dict] = []
            if self.provider.is_empty:
                self._turns = 0
            self._turns = getattr(self, "_turns", 0) + 1
            memory.set_profile(speaker["id"])
            if self.provider.is_empty:
                from nova.core import usage

                self._pick_fastest()
                self.provider.model_override = usage.pick_model(self.settings, self.provider.name, text)
            if self.settings.instant_commands and not self._atts:
                quick_reply = self._run_quick(text)
                if quick_reply is not None:
                    self._last_activity = time.monotonic()
                    self._after(text, source, quick_reply, speaker)
                    return quick_reply
            message = self._user_message(text, source)
            kind = speaker["kind"]
            if kind == "guest":
                message = f"{GUEST_NOTE}\n{message}"
            elif kind == "kid":
                message = KID_NOTE.format(name=speaker["name"] or "a child") + "\n" + message
            elif kind == "adult":
                message = MEMBER_NOTE.format(name=speaker["name"] or "someone") + "\n" + message
            if kind == "owner" and self.settings.learned_skills:
                try:
                    from nova.core import learned

                    hint = learned.hint_for(text)
                except Exception:
                    log.exception("learned skill lookup failed")
                    hint = ""
                if hint:
                    message = f"{hint}\n{message}"
            if self.settings.auto_memory and self._turns % 6 == 0 and kind != "guest":
                message += ("\n[memory check] If the user told you anything lasting in this conversation that "
                            "isn't saved yet, save it with remember (don't mention this check).")
            self.provider.add_user(message, self._atts)
            try:
                reply = self._run_with_failover(message)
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
            self._after(text, source, reply, speaker)
            return reply

    def _after(self, text: str, source: str, reply: str, speaker: dict) -> None:
        """Keep the exchange in the searchable history and learn a skill from multi-step work."""
        if not reply or speaker["kind"] == "guest":
            return
        try:
            if self.settings.chat_history:
                from nova.core import history

                history.record("user", text, source, speaker["id"])
                history.record("nova", reply, source, speaker["id"])
            if self.settings.learned_skills and speaker["kind"] == "owner" and source != "automation":
                from nova.core import learned

                learned.learn(text, getattr(self, "_trace", []))
        except Exception:
            log.exception("history/learning failed")

    def _run_with_failover(self, message: str) -> str:
        """Run the request; if the AI service fails for a reason another service wouldn't share
        (bad key, quota, overloaded, API error), retry it on the next saved key."""
        while True:
            try:
                return self._run()
            except ProviderError as e:
                if e.kind in ("connection", "offline_unavailable") or not self._next_provider(e):
                    raise
                self.provider.add_user(message, self._atts)

    def _pick_fastest(self) -> None:
        """New conversation: start on the owner's first AI, or a faster saved one if it's been slow lately."""
        from nova.core import speed

        if not self.settings.auto_fastest or len(self._base_chain) < 2 or self.provider.name == "offline":
            return
        for entry in speed.needs_probe(self._base_chain):
            threading.Thread(target=speed.probe, args=(entry, self._make_provider), daemon=True).start()
        chain = speed.order(self._base_chain)
        if chain[0]["provider"] != self.provider.name or self._chain_pos:
            if chain[0]["provider"] != self.provider.name:
                log.info("using %s first (%s has been slow)", chain[0]["provider"], self._base_chain[0]["provider"])
            self.provider = self._make_provider(chain[0])
        self._chain, self._chain_pos = chain, 0

    def _make_provider(self, entry: dict):
        return create_provider(self.settings, entry["key"], self._check_cancel, entry["provider"], entry.get("model", ""))

    def _next_provider(self, error: ProviderError) -> bool:
        from nova.core import speed

        speed.failed(self.provider.name)
        if self._chain_pos + 1 >= len(self._chain):
            return False
        failed = self.provider.name
        self._chain_pos += 1
        entry = self._chain[self._chain_pos]
        log.warning("%s failed (%s: %s); switching to %s", failed, error.kind, str(error)[:120], entry["provider"])
        self.provider = create_provider(self.settings, entry["key"], self._check_cancel,
                                        entry["provider"], entry.get("model", ""))
        self.on_event("provider_switch", {"from": failed, "to": entry["provider"]})
        return True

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

    # ---------------------------------------------------------- sub-agents

    def _spawn_provider(self):
        """A fresh conversation on the AI service the main request is using."""
        if self._chain and self.provider.name != "offline":
            e = self._chain[self._chain_pos]
            return create_provider(self.settings, e["key"], self._check_cancel, e["provider"], e.get("model", ""))
        return create_provider(self.settings, self._api_key, self._check_cancel, self.provider.name)

    def _sub_run(self, task: str) -> str:
        """One helper: its own conversation, safe (no-confirmation) tools only, no computer control."""
        from nova.core.tools import SAFE

        provider = self._spawn_provider()
        tools = [t for t in self._tools() if self._level(t.name) == SAFE and t.name != "delegate_tasks"]
        allowed = {t.name for t in tools}
        system = SUB_SYSTEM.format(assistant=self.settings.assistant_name)
        provider.add_user(f"[subtask] [local time {dt.datetime.now():%A %d %B %Y %I:%M %p}]\n{task}")
        for _ in range(SUB_STEPS):
            self._check_cancel()
            step = provider.step(system, tools)
            if step.paused:
                continue
            if not step.tool_calls:
                return step.text.strip() or "(no result)"
            results = []
            for call in step.tool_calls:
                tool_def = REGISTRY.get(call.name)
                if call.toolset or tool_def is None or call.name not in allowed:
                    results.append((call, ToolResult("Helpers can't use that tool; report what you found.", ok=False)))
                    continue
                self.on_event("tool", {"name": call.name, "agent": "helper", "input": call.args})
                try:
                    out = tool_def.fn(**call.args)
                    out = ToolResult(out) if isinstance(out, str) else out
                except Exception as e:  # report to the helper model like the main loop does
                    out = ToolResult(f"{type(e).__name__}: {e}", ok=False)
                self.on_event("tool_done", {"name": call.name, "ok": out.ok})
                results.append((call, out))
            provider.add_tool_results(results)
        return "Stopped: the sub-task took too many steps."

    def delegate(self, tasks: list[str]) -> str:
        from concurrent.futures import ThreadPoolExecutor

        tasks = [t.strip() for t in tasks if t and t.strip()][:4]
        if not tasks:
            return "No tasks given."

        def one(task: str) -> str:
            try:
                return self._sub_run(task)
            except _Cancelled:
                return "Cancelled."
            except ProviderError as e:
                return f"Failed: the AI service said {e.kind} ({e})."
            except Exception as e:
                log.exception("sub-agent failed")
                return f"Failed: {type(e).__name__}: {e}"

        with ThreadPoolExecutor(max_workers=len(tasks), thread_name_prefix="nova-helper") as pool:
            results = list(pool.map(one, tasks))
        self._check_cancel()
        return "\n\n".join(f"Sub-task {i}: {t}\nResult: {r}" for i, (t, r) in enumerate(zip(tasks, results), 1))

    def research(self, topic: str) -> ToolResult:
        """Deep Research on a fresh conversation with the strong model (see nova/core/research.py)."""
        from nova.core import research

        def ask(system: str, prompt: str) -> str:
            self._check_cancel()
            provider = self._spawn_provider()
            if provider.name == "gemini":
                provider.model_override = self.settings.gemini_strong_model
            provider.add_user(prompt)
            return provider.step(system, []).text

        def progress(text: str) -> None:
            self.on_event("research", text)

        try:
            out = research.run(topic, ask, progress)
        except _Cancelled:
            raise
        except Exception as e:
            log.exception("deep research failed")
            return ToolResult(f"The research failed: {e}", ok=False)
        return ToolResult(
            f"Report ready ({out['sources']} sources). Saved as {out['docx']} (Word) and {out['md']}.\n"
            f"Summary: {out['summary']}\n\nFull report:\n{out['markdown'][:6000]}",
            files=[out["docx"]])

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
        self.provider.add_user(message, self._atts)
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
        live = ("Weather -> get_weather, news -> get_news. Then ANSWER with the facts (numbers, names, dates); "
                "never just open a browser search unless the user asks to open one.")
        web = (f"For current information use web_search, and web_fetch to read a page. {live}"
               if self.provider.supports_web_search else
               f"For anything current or that you aren't sure of (scores, prices, people, events) use search_web "
               f"(usually ONE search is enough: it already reads the top pages; at most 3), then answer. {live}")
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
            persona=PERSONAS.get(self.settings.persona, PERSONAS["friendly"]).format(
                title=self.settings.user_title.strip() or name or "the user's name when known"),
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
            t0 = time.monotonic()
            step = self.provider.step(self._system(), self._tools(), computer=self._computer_enabled())
            if self._chain:
                from nova.core import speed

                speed.record(self.provider.name, time.monotonic() - t0)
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
        if name == "search_web" and sum(t["name"] == "search_web" for t in getattr(self, "_trace", [])) >= 3:
            # the lite models otherwise rephrase and re-search many times (7 searches, 54 s for one question)
            return ToolResult("Search limit reached for this question: answer now from the results you already "
                              "have (say if a figure varies by source).", ok=False)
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
        if hasattr(self, "_trace"):
            self._trace.append({"name": name, "args": args, "ok": out.ok})
        for path in out.files or []:
            self.on_event("file", {"path": path, "tool": name})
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
            "delegate_tasks",
            "assistant",
            "Split a big job into 2-4 independent sub-tasks that helper agents do at the same time (e.g. research "
            "three products, summarise several files, check several folders), then combine their results. Each "
            "task must be complete on its own. Helpers can only use tools that don't need the user's permission "
            "(no sending, deleting or running commands) - do those steps yourself afterwards.",
            {"tasks": {"type": "array", "items": {"type": "string"}, "description": "2-4 standalone sub-tasks"}},
            ["tasks"],
            logged=False,
        )
        def delegate_tasks(tasks: list[str]) -> ToolResult:
            return ToolResult(assistant.delegate(tasks))

        @tool(
            "deep_research",
            "web",
            "Deep Research: plan several searches, read 10-15 web pages and write a long report with numbered "
            "sources, saved as a Word file and Markdown. Use for 'research X', 'detailed report on X', 'compare X "
            "and Y in depth', 'everything about X'. Takes about a minute. Not for quick facts (use search_web).",
            {"topic": {"type": "string", "description": "What to research, with any focus the user gave"}},
            ["topic"],
        )
        def deep_research(topic: str) -> ToolResult:
            return assistant.research(topic)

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
