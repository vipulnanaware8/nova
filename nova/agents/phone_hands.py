"""Phone Hands: Nova on the PC acting on the owner's phone (torch, alarm, timer, WhatsApp...) through the Firebase relay.

The phone app (Kotlin PcRelay) executes these with its own PhoneTools while it is waiting for an answer from the PC
or while the app is open, so "turn on my torch" asked on the phone works when the PC is the brain.
"""

from __future__ import annotations

from nova.core import relay
from nova.core.tools import ToolResult, tool

AGENT = "phone"
ACTIONS = {
    "flashlight": "on (boolean)",
    "set_alarm": "hour (0-23), minute, label",
    "set_timer": "seconds, label",
    "add_reminder": "text, when (local yyyy-MM-ddTHH:mm)",
    "open_app": "name (e.g. Instagram, Camera)",
    "set_volume": "percent (0-100)",
    "navigate": "destination",
    "play_media": "query (plays on YouTube)",
    "send_whatsapp": "who (contact name or number), message",
    "find_contact": "name",
    "battery": "(no arguments)",
    "call": "who (full build only)",
    "send_sms": "who, message (full build only)",
    "calendar_events": "days",
    "calendar_add": "title, start, end (local yyyy-MM-ddTHH:mm)",
}


def _available() -> bool:
    return relay.ACTIVE is not None and relay.ACTIVE.linked


@tool(
    "phone_action",
    AGENT,
    "Do something ON THE USER'S PHONE (the Nova phone app runs it). Actions and their args: "
    + "; ".join(f"{k}: {v}" for k, v in ACTIONS.items())
    + ". Use for requests about the phone: 'turn on my torch', 'set an alarm on my phone', 'open Instagram'.",
    {"action": {"type": "string", "enum": list(ACTIONS)},
     "args": {"type": "object", "description": "Arguments for the action, e.g. {\"on\": true}"}},
    ["action"],
    available=_available,
)
def phone_action(action: str, args: dict | None = None) -> ToolResult:
    if not _available():
        return ToolResult("The phone isn't linked: link this PC in Accounts › Use Nova everywhere.", ok=False)
    if action not in ACTIONS:
        return ToolResult(f"Unknown phone action {action}.", ok=False)
    result = relay.ACTIVE.phone_command(action, args or {})
    return ToolResult(result, ok=not result.startswith("The phone didn't respond"))
