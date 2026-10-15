"""Reminder & Scheduler Agent: reminders, alarms, timers, recurring reminders (agent 6).

The app's scheduler thread calls due_items() every few seconds and announces them.
"""

from __future__ import annotations

import datetime as dt
import time

from nova.core import storage
from nova.core.tools import ToolResult, tool

AGENT = "reminders"
REPEATS = ["none", "hourly", "daily", "weekdays", "weekly", "monthly"]


def _parse_when(when: str) -> float:
    """Accepts local ISO datetime ('2026-10-09T18:30', '2026-10-09 18:30') or 'HH:MM' for today/tomorrow."""
    when = when.strip().replace(" ", "T", 1) if len(when.strip()) > 5 else when.strip()
    if len(when) <= 5 and ":" in when:
        h, m = map(int, when.split(":"))
        target = dt.datetime.now().replace(hour=h, minute=m, second=0, microsecond=0)
        if target <= dt.datetime.now():
            target += dt.timedelta(days=1)
        return target.timestamp()
    # Naive datetimes are local time; aware ones convert correctly either way
    return dt.datetime.fromisoformat(when).timestamp()


def _fmt(ts: float) -> str:
    d = dt.datetime.fromtimestamp(ts)
    today = dt.date.today()
    day = "today" if d.date() == today else "tomorrow" if d.date() == today + dt.timedelta(days=1) \
        else d.strftime("%a %d %b")
    return f"{day} at {d.strftime('%I:%M %p').lstrip('0')}"


def next_occurrence(ts: float, repeat: str) -> float | None:
    d = dt.datetime.fromtimestamp(ts)
    now = dt.datetime.now()
    step = {
        "hourly": dt.timedelta(hours=1),
        "daily": dt.timedelta(days=1),
        "weekly": dt.timedelta(weeks=1),
    }.get(repeat)
    if repeat == "none":
        return None
    while d <= now:
        if step:
            d += step
        elif repeat == "weekdays":
            d += dt.timedelta(days=1)
            while d.weekday() >= 5:
                d += dt.timedelta(days=1)
        elif repeat == "monthly":
            month = d.month % 12 + 1
            year = d.year + (d.month == 12)
            d = d.replace(year=year, month=month, day=min(d.day, 28))
        else:
            return None
    return d.timestamp()


def due_items() -> list[dict]:
    """Return reminders that are due now and reschedule/deactivate them."""
    now = time.time()
    rows = storage.query("SELECT * FROM reminders WHERE active = 1 AND due_at <= ?", (now,))
    out = []
    for r in rows:
        out.append(dict(r))
        nxt = next_occurrence(r["due_at"], r["repeat"])
        if nxt:
            storage.execute("UPDATE reminders SET due_at = ? WHERE id = ?", (nxt, r["id"]))
        else:
            storage.execute("UPDATE reminders SET active = 0 WHERE id = ?", (r["id"],))
    return out


def _add(text: str, due: float, repeat: str, kind: str) -> int:
    return storage.execute(
        "INSERT INTO reminders (text, due_at, repeat, kind, created_at) VALUES (?,?,?,?,?)",
        (text, due, repeat if repeat in REPEATS else "none", kind, time.time()),
    ).lastrowid


@tool(
    "set_reminder",
    AGENT,
    "Set a reminder or alarm for a specific local date/time, optionally repeating. "
    "Work out the exact time from the current local time given in the user's message.",
    {
        "text": {"type": "string", "description": "What to remind about, e.g. 'Call Dad'"},
        "when": {"type": "string", "description": "Local time as ISO 'YYYY-MM-DDTHH:MM', or 'HH:MM'"},
        "repeat": {"type": "string", "enum": REPEATS},
        "alarm": {"type": "boolean", "description": "true for a wake-up style alarm"},
    },
    ["text", "when"],
)
def set_reminder(text: str, when: str, repeat: str = "none", alarm: bool = False) -> ToolResult:
    try:
        due = _parse_when(when)
    except ValueError:
        return ToolResult(f"I couldn't understand the time '{when}'. Use YYYY-MM-DDTHH:MM.", ok=False)
    if due < time.time() - 60 and repeat == "none":
        return ToolResult("That time is in the past.", ok=False)
    rid = _add(text, due, repeat, "alarm" if alarm else "reminder")
    rep = "" if repeat == "none" else f", repeating {repeat}"
    return ToolResult(f"{'Alarm' if alarm else 'Reminder'} #{rid} set for {_fmt(due)}{rep}.",
                      undo={"kind": "reminder", "id": rid})


@tool(
    "set_timer",
    AGENT,
    "Start a countdown timer.",
    {
        "minutes": {"type": "number", "description": "Duration in minutes (can be fractional)"},
        "label": {"type": "string", "description": "Optional label, e.g. 'pasta'"},
    },
    ["minutes"],
)
def set_timer(minutes: float, label: str = "") -> ToolResult:
    due = time.time() + minutes * 60
    rid = _add(f"Timer{': ' + label if label else ''} ({minutes:g} min) is done", due, "none", "timer")
    return ToolResult(f"Timer #{rid} set for {minutes:g} minutes.", undo={"kind": "reminder", "id": rid})


@tool(
    "list_reminders",
    AGENT,
    "List upcoming reminders, alarms and timers.",
    logged=False,
)
def list_reminders() -> ToolResult:
    rows = storage.query("SELECT * FROM reminders WHERE active = 1 ORDER BY due_at LIMIT 30")
    if not rows:
        return ToolResult("No upcoming reminders.")
    return ToolResult("\n".join(
        f"#{r['id']} {r['kind']}: {r['text']} - {_fmt(r['due_at'])}"
        + ("" if r["repeat"] == "none" else f" (repeats {r['repeat']})")
        for r in rows
    ))


@tool(
    "cancel_reminder",
    AGENT,
    "Cancel a reminder, alarm or timer by its number.",
    {"reminder_id": {"type": "integer"}},
    ["reminder_id"],
)
def cancel_reminder(reminder_id: int) -> ToolResult:
    cur = storage.execute("UPDATE reminders SET active = 0 WHERE id = ? AND active = 1", (reminder_id,))
    if not cur.rowcount:
        return ToolResult(f"No active reminder #{reminder_id}.", ok=False)
    return ToolResult(f"Cancelled #{reminder_id}.", undo={"kind": "reminder_restore", "id": reminder_id})


from nova.core.actionlog import register_undo  # noqa: E402


@register_undo("reminder")
def _undo_reminder(data) -> str:
    storage.execute("UPDATE reminders SET active = 0 WHERE id = ?", (data["id"],))
    return f"Removed reminder #{data['id']}."


@register_undo("reminder_restore")
def _undo_cancel(data) -> str:
    storage.execute("UPDATE reminders SET active = 1 WHERE id = ?", (data["id"],))
    return f"Restored reminder #{data['id']}."
