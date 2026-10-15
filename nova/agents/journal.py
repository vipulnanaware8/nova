"""Daily Journal Agent (CE-10): "What did I do today?"

Collects the day's facts - time per app, documents/sites worked on, meetings, emails,
reminders and what Nova did - and hands them to the model to write a short summary.
"""

from __future__ import annotations

import datetime as dt
import logging
import time

from nova.core import storage
from nova.core.activity import day_summary
from nova.core.tools import ToolResult, tool

log = logging.getLogger("nova.journal")
AGENT = "journal"


def _parse_day(day: str) -> dt.date:
    d = (day or "today").strip().lower()
    if d in ("today", ""):
        return dt.date.today()
    if d == "yesterday":
        return dt.date.today() - dt.timedelta(days=1)
    return dt.date.fromisoformat(d)


def _nova_actions(day: dt.date) -> list[str]:
    start = dt.datetime.combine(day, dt.time()).timestamp()
    try:
        rows = storage.query(
            "SELECT ts, tool, result FROM actions WHERE ts >= ? AND ts < ? AND ok = 1 ORDER BY ts",
            (start, start + 86400))
    except Exception:  # action log lives in the same database; absent in some setups
        return []
    return [f"{time.strftime('%H:%M', time.localtime(r['ts']))} {r['tool']}: {r['result'][:80]}" for r in rows]


def _reminders(day: dt.date) -> list[str]:
    start = dt.datetime.combine(day, dt.time()).timestamp()
    rows = storage.query("SELECT text, due_at, kind FROM reminders WHERE due_at >= ? AND due_at < ? ORDER BY due_at",
                         (start, start + 86400))
    return [f"{time.strftime('%H:%M', time.localtime(r['due_at']))} {r['kind']}: {r['text']}" for r in rows]


def _meetings(day: dt.date) -> list[str]:
    out: list[str] = []
    start = day.isoformat()
    end = (day + dt.timedelta(days=1)).isoformat()
    for module, fn in (("nova.agents.google", "gcal_list_events"), ("nova.agents.microsoft", "outlook_list_events")):
        try:
            import importlib

            mod = importlib.import_module(module)
            tool_fn = getattr(mod, fn)
            res = tool_fn(start=start, end=end)
            if res.ok and "No events" not in res.text:
                out += [line.split("] ", 1)[-1] for line in res.text.splitlines()]
        except Exception as e:  # account not linked / offline
            log.info("journal: %s skipped (%s)", fn, e)
    return out


def _emails(day: dt.date) -> list[str]:
    out: list[str] = []
    try:
        from nova.accounts import google_account as ga

        if ga.is_linked():
            after = day.strftime("%Y/%m/%d")
            before = (day + dt.timedelta(days=1)).strftime("%Y/%m/%d")
            gm = ga.service("gmail", "v1").users().messages()
            recv = gm.list(userId="me", q=f"after:{after} before:{before} in:inbox", maxResults=100).execute()
            sent = gm.list(userId="me", q=f"after:{after} before:{before} in:sent", maxResults=100).execute()
            imp = gm.list(userId="me", q=f"after:{after} before:{before} is:important in:inbox", maxResults=5).execute()
            out.append(f"Gmail: {len(recv.get('messages', []))} received, {len(sent.get('messages', []))} sent")
            for m in imp.get("messages", []):
                meta = gm.get(userId="me", id=m["id"], format="metadata", metadataHeaders=["From", "Subject"]).execute()
                h = {x["name"]: x["value"] for x in meta["payload"]["headers"]}
                out.append(f"  important: {h.get('From', '?').split('<')[0].strip()} - {h.get('Subject', '')}")
    except Exception as e:
        log.info("journal: gmail skipped (%s)", e)
    return out


def collect(day: dt.date) -> str:
    s = day_summary(day.isoformat())
    lines = [f"Journal data for {day:%A %d %B %Y}"]
    if s["active_minutes"]:
        first = time.strftime("%H:%M", time.localtime(s["first_active"])) if s["first_active"] else "?"
        lines.append(f"Active at the PC: {s['active_minutes'] // 60} h {s['active_minutes'] % 60} min (first activity {first})")
        lines.append("Time per app: " + ", ".join(f"{a['app']} {a['minutes']} min" for a in s["apps"][:10]
                                                   if a["minutes"]))
        if s["titles"]:
            lines.append("Main documents / pages / windows:")
            lines += [f"  {t['app']}: {t['title']} ({t['minutes']} min)" for t in s["titles"][:12] if t["minutes"]]
    else:
        lines.append("No PC activity recorded.")
    for label, items in (("Meetings / events", _meetings(day)), ("Email", _emails(day)),
                         ("Reminders, alarms and timers", _reminders(day)), ("Things Nova did", _nova_actions(day))):
        if items:
            lines.append(f"{label}:")
            lines += [f"  {i}" for i in items[:25]]
    return "\n".join(lines)


@tool(
    "daily_journal",
    AGENT,
    "Get the facts for the user's daily journal - time spent per app, documents and websites worked on, "
    "meetings, emails, reminders and what Nova did - for 'what did I do today/yesterday?'. Then write a "
    "short, friendly summary (highlights first, then time breakdown; no raw lists when speaking).",
    {"day": {"type": "string", "description": "'today', 'yesterday' or YYYY-MM-DD"}},
    logged=False,
)
def daily_journal(day: str = "today") -> ToolResult:
    try:
        d = _parse_day(day)
    except ValueError:
        return ToolResult("Use 'today', 'yesterday' or a date like 2026-10-11.", ok=False)
    return ToolResult(collect(d))
