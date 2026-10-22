"""Automation Agent (agent 19): create and manage if-this-then-that automations by voice.

An automation is a trigger plus a plain-language instruction that Nova runs when
the trigger fires ("open Spotify", "back up D:\\Projects to OneDrive").
"""

from __future__ import annotations

import json
import time

from nova.core import storage
from nova.core.tools import ToolResult, tool

AGENT = "automations"
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
DELIVER = ["pc", "telegram", "whatsapp"]
TRIGGER_TYPES = [
    "once", "schedule", "interval", "app_opened", "app_closed", "audio_device", "usb_drive",
    "wifi_connected", "wifi_disconnected", "battery_below", "charger_connected",
    "charger_disconnected", "email_from", "phone_notification", "nova_started",
]

TRIGGER_SCHEMA = {
    "type": "object",
    "description": (
        "When to run. Fields by type: once -> date 'YYYY-MM-DD' + time (runs one time, then switches off); schedule -> time 'HH:MM' + optional days; interval -> minutes; "
        "app_opened/app_closed -> app (e.g. 'chrome'); audio_device -> device (part of the speaker/headphones "
        "name, e.g. 'headphones', 'boAt'); usb_drive -> nothing; wifi_connected/wifi_disconnected -> optional "
        "ssid; battery_below -> percent; charger_connected/charger_disconnected -> nothing; email_from -> "
        "sender (email or name); phone_notification -> app_name and/or contains; nova_started -> nothing."
    ),
    "properties": {
        "type": {"type": "string", "enum": TRIGGER_TYPES},
        "time": {"type": "string", "description": "HH:MM, 24-hour local time"},
        "date": {"type": "string", "description": "YYYY-MM-DD, for a once trigger"},
        "days": {"type": "array", "items": {"type": "string", "enum": DAYS},
                 "description": "Days for a schedule; omit for every day"},
        "minutes": {"type": "integer"},
        "app": {"type": "string"},
        "device": {"type": "string"},
        "ssid": {"type": "string"},
        "percent": {"type": "integer"},
        "sender": {"type": "string"},
        "app_name": {"type": "string"},
        "contains": {"type": "string"},
    },
    "required": ["type"],
    "additionalProperties": False,
}


def describe(trigger: dict) -> str:
    t = trigger.get("type", "?")
    if t == "once":
        return f"once on {trigger.get('date', '?')} at {trigger.get('time', '?')}"
    if t == "schedule":
        days = trigger.get("days") or []
        when = "every day" if not days or len(days) == 7 else ", ".join(d.title() for d in days)
        return f"{when} at {trigger.get('time', '?')}"
    return {
        "interval": f"every {trigger.get('minutes', '?')} min",
        "app_opened": f"when {trigger.get('app', '?')} opens",
        "app_closed": f"when {trigger.get('app', '?')} closes",
        "audio_device": f"when '{trigger.get('device', '?')}' audio connects",
        "usb_drive": "when a USB drive is plugged in",
        "wifi_connected": f"when Wi-Fi connects{' to ' + trigger['ssid'] if trigger.get('ssid') else ''}",
        "wifi_disconnected": f"when Wi-Fi disconnects{' from ' + trigger['ssid'] if trigger.get('ssid') else ''}",
        "battery_below": f"when battery drops below {trigger.get('percent', '?')}%",
        "charger_connected": "when the charger is plugged in",
        "charger_disconnected": "when the charger is unplugged",
        "email_from": f"when email arrives from {trigger.get('sender', '?')}",
        "phone_notification": "when a phone notification"
                              + (f" from {trigger['app_name']}" if trigger.get("app_name") else "")
                              + (f" contains '{trigger['contains']}'" if trigger.get("contains") else "") + " arrives",
        "nova_started": "when Nova starts",
    }.get(t, t)


def validate(trigger: dict) -> str | None:
    """Returns an error message, or None if the trigger is usable."""
    t = trigger.get("type")
    if t not in TRIGGER_TYPES:
        return f"Unknown trigger type {t!r}."
    needs = {"once": "date", "schedule": "time", "interval": "minutes", "app_opened": "app", "app_closed": "app",
             "audio_device": "device", "battery_below": "percent", "email_from": "sender"}
    if t in needs and not trigger.get(needs[t]):
        return f"A {t} trigger needs '{needs[t]}'."
    if t in ("schedule", "once"):
        try:
            h, m = map(int, str(trigger.get("time", "")).split(":"))
            assert 0 <= h < 24 and 0 <= m < 60
        except (ValueError, AssertionError):
            return "Schedule time must be HH:MM."
    if t == "once":
        import datetime as dt

        try:
            dt.date.fromisoformat(trigger["date"])
        except ValueError:
            return "A once trigger needs date YYYY-MM-DD."
    if t == "interval" and int(trigger["minutes"]) < 5:
        return "Intervals must be at least 5 minutes."
    if t == "phone_notification" and not (trigger.get("app_name") or trigger.get("contains")):
        return "A phone_notification trigger needs app_name or contains."
    return None


def all_automations(enabled_only: bool = False) -> list[dict]:
    rows = storage.query("SELECT * FROM automations" + (" WHERE enabled = 1" if enabled_only else "")
                         + " ORDER BY id")
    out = []
    for r in rows:
        d = dict(r)
        d["trigger"] = json.loads(d["trigger"])
        out.append(d)
    return out


def mark_run(automation_id: int, result: str) -> None:
    storage.execute("UPDATE automations SET last_run = ?, last_result = ? WHERE id = ?",
                    (time.time(), result[:500], automation_id))


@tool(
    "create_automation",
    AGENT,
    "Create an automation that runs an instruction automatically when a trigger happens, e.g. 'when I "
    "connect headphones, open Spotify' or 'every Friday at 6 pm back up D:\\\\Projects to OneDrive'. "
    "The instruction is run by you later, so write it as a complete standalone request.",
    {
        "name": {"type": "string", "description": "Short name, e.g. 'Headphones → Spotify'"},
        "trigger": TRIGGER_SCHEMA,
        "instruction": {"type": "string", "description": "What to do when it fires, as a full request"},
        "speak_result": {"type": "boolean", "description": "Say the result out loud when it runs"},
        "deliver": {"type": "string", "enum": DELIVER,
                    "description": "Where the result goes: pc (show on the PC, default), telegram or whatsapp (send it "
                                   "to the owner's Telegram / WhatsApp - use when they say 'send me', 'on my "
                                   "phone', 'on Telegram' or 'on WhatsApp')"},
    },
    ["name", "trigger", "instruction"],
)
def create_automation(name: str, trigger: dict, instruction: str, speak_result: bool = False,
                      deliver: str = "pc") -> ToolResult:
    trigger = {k: v for k, v in trigger.items() if v not in (None, "", [])}
    if trigger.get("app"):
        trigger["app"] = trigger["app"].lower()
    error = validate(trigger)
    if error:
        return ToolResult(error, ok=False)
    deliver = deliver if deliver in DELIVER else "pc"
    cur = storage.execute(
        "INSERT INTO automations (name, trigger, instruction, speak, deliver, created_at) VALUES (?,?,?,?,?,?)",
        (name, json.dumps(trigger), instruction, int(speak_result), deliver, time.time()),
    )
    note = f" (result sent to {deliver.title().replace('app', 'App')})" if deliver != "pc" else ""
    return ToolResult(f"Automation #{cur.lastrowid} '{name}' created: {describe(trigger)} → {instruction}{note}",
                      undo={"kind": "automation", "id": cur.lastrowid})


@tool(
    "list_automations",
    AGENT,
    "List the user's automations.",
    logged=False,
)
def list_automations() -> ToolResult:
    autos = all_automations()
    if not autos:
        return ToolResult("No automations yet.")
    return ToolResult("\n".join(
        f"#{a['id']} {'' if a['enabled'] else '(paused) '}{a['name']}: {describe(a['trigger'])} → {a['instruction']}"
        + (f" [sent to {a['deliver']}]" if a.get("deliver", "pc") != "pc" else "")
        for a in autos
    ))


@tool(
    "set_automation_enabled",
    AGENT,
    "Pause or resume an automation.",
    {"automation_id": {"type": "integer"}, "enabled": {"type": "boolean"}},
    ["automation_id", "enabled"],
)
def set_automation_enabled(automation_id: int, enabled: bool) -> ToolResult:
    cur = storage.execute("UPDATE automations SET enabled = ? WHERE id = ?", (int(enabled), automation_id))
    if not cur.rowcount:
        return ToolResult(f"No automation #{automation_id}.", ok=False)
    return ToolResult(f"Automation #{automation_id} {'resumed' if enabled else 'paused'}.")


@tool(
    "delete_automation",
    AGENT,
    "Delete an automation.",
    {"automation_id": {"type": "integer"}},
    ["automation_id"],
)
def delete_automation(automation_id: int) -> ToolResult:
    rows = storage.query("SELECT * FROM automations WHERE id = ?", (automation_id,))
    if not rows:
        return ToolResult(f"No automation #{automation_id}.", ok=False)
    storage.execute("DELETE FROM automations WHERE id = ?", (automation_id,))
    return ToolResult(f"Deleted automation '{rows[0]['name']}'.",
                      undo={"kind": "automation_restore", "row": dict(rows[0])})


from nova.core.actionlog import register_undo  # noqa: E402


@register_undo("automation")
def _undo_create(data) -> str:
    storage.execute("DELETE FROM automations WHERE id = ?", (data["id"],))
    return "Removed the automation."


@register_undo("automation_restore")
def _undo_delete(data) -> str:
    r = data["row"]
    storage.execute(
        "INSERT INTO automations (id, name, trigger, instruction, speak, enabled, last_run, last_result, created_at, "
        "deliver) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (r["id"], r["name"], r["trigger"], r["instruction"], r["speak"], r["enabled"], r["last_run"],
         r["last_result"], r["created_at"], r.get("deliver", "pc")),
    )
    return f"Restored automation '{r['name']}'."
