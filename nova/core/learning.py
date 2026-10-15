"""Self-learning suggestions (CE-5): notice routines and offer to automate them.

Looks at the last two weeks of app usage. If the user starts the same apps at about the same
time on most weekdays, Nova suggests a scheduled automation that opens them. At most one
suggestion a day; a dismissed suggestion is never offered again.
"""

from __future__ import annotations

import datetime as dt
import json
import statistics
from dataclasses import dataclass

from nova.core import storage
from nova.core.activity import friendly

LOOKBACK_DAYS = 14
MIN_DAYS = 4  # app must start in the same window on at least this many weekdays
WINDOW_MIN = 45  # ...within this many minutes of its usual time
SKIP = {"explorer", "pythonw", "python", "cmd", "powershell", "windowsterminal", "taskmgr", "systemsettings",
        "lockapp", "searchapp", "searchhost"}


@dataclass
class Suggestion:
    key: str
    text: str
    name: str
    trigger: dict
    instruction: str


def _first_starts(today: dt.date) -> dict[str, list[tuple[dt.date, int]]]:
    """app -> [(day, minutes after midnight of first use)] for weekdays in the lookback window."""
    since = (today - dt.timedelta(days=LOOKBACK_DAYS)).isoformat()
    rows = storage.query("SELECT day, app, MIN(first_seen) AS first FROM app_usage WHERE day >= ? AND day < ? "
                         "GROUP BY day, app", (since, today.isoformat()))
    out: dict[str, list[tuple[dt.date, int]]] = {}
    for r in rows:
        d = dt.date.fromisoformat(r["day"])
        if d.weekday() >= 5 or r["app"] in SKIP:
            continue
        t = dt.datetime.fromtimestamp(r["first"])
        out.setdefault(r["app"], []).append((d, t.hour * 60 + t.minute))
    return out


def morning_routine(today: dt.date | None = None) -> Suggestion | None:
    today = today or dt.date.today()
    starts = _first_starts(today)
    regular: list[tuple[str, int]] = []
    for app, items in starts.items():
        if len(items) < MIN_DAYS:
            continue
        median = statistics.median(m for _, m in items)
        close = [m for _, m in items if abs(m - median) <= WINDOW_MIN / 2]
        if len(close) >= MIN_DAYS:
            regular.append((app, int(statistics.median(close))))
    if not regular:
        return None
    # Group apps that start within WINDOW_MIN of the earliest regular one
    regular.sort(key=lambda x: x[1])
    anchor = regular[0][1]
    group = [(a, m) for a, m in regular if m - anchor <= WINDOW_MIN][:4]
    if len(group) < 2:
        return None
    at = max(0, anchor - 5)
    at -= at % 5
    hhmm = f"{at // 60:02d}:{at % 60:02d}"
    names = [friendly(a) for a, _ in group]
    listed = ", ".join(names[:-1]) + f" and {names[-1]}"
    return Suggestion(
        key="morning:" + ",".join(sorted(a for a, _ in group)),
        text=f"You usually open {listed} around {hhmm} on weekdays. Want me to open them for you automatically?",
        name=f"Weekday start: {', '.join(names)}",
        trigger={"type": "schedule", "time": hhmm, "days": ["mon", "tue", "wed", "thu", "fri"]},
        instruction=f"Open {listed}.",
    )


def _dismissed() -> set[str]:
    try:
        return set(json.loads(storage.get_kv("dismissed_suggestions", "[]")))
    except ValueError:
        return set()


def dismiss(key: str) -> None:
    keys = _dismissed() | {key}
    storage.set_kv("dismissed_suggestions", json.dumps(sorted(keys)))


def next_suggestion(today: dt.date | None = None) -> Suggestion | None:
    """The suggestion to show now, or None (nothing new, already suggested today, or dismissed)."""
    today = today or dt.date.today()
    if storage.get_kv("last_suggestion_day") == today.isoformat():
        return None
    s = morning_routine(today)
    if s is None or s.key in _dismissed():
        return None
    # Don't suggest what's already automated
    existing = storage.query("SELECT instruction FROM automations")
    if any(s.instruction.lower() == r["instruction"].lower() for r in existing):
        return None
    storage.set_kv("last_suggestion_day", today.isoformat())
    return s


def accept(s: Suggestion) -> str:
    from nova.agents.automations import create_automation

    return create_automation(s.name, s.trigger, s.instruction, False).text
