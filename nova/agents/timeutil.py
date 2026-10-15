"""Date/time helpers shared by calendar agents."""

from __future__ import annotations

import datetime as dt


def local_tz():
    return dt.datetime.now().astimezone().tzinfo


def parse_local(value: str) -> dt.datetime:
    """Parse 'YYYY-MM-DDTHH:MM[:SS]' (local) or 'YYYY-MM-DD' into an aware datetime."""
    value = value.strip().replace(" ", "T", 1)
    d = dt.datetime.fromisoformat(value)
    if d.tzinfo is None:
        d = d.replace(tzinfo=local_tz())
    return d


def day_range(start: str | None, end: str | None, default_days: int = 7) -> tuple[dt.datetime, dt.datetime]:
    s = parse_local(start) if start else dt.datetime.now(local_tz())
    e = parse_local(end) if end else s + dt.timedelta(days=default_days)
    if e <= s:
        e = s + dt.timedelta(days=1)
    return s, e


def fmt(d: dt.datetime) -> str:
    d = d.astimezone(local_tz())
    return d.strftime("%a %d %b %I:%M %p").replace(" 0", " ")
