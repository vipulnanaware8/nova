"""Microsoft Agent: Outlook mail & calendar, Teams meetings, OneDrive, To Do (agent 5)."""

from __future__ import annotations

import datetime as dt
import webbrowser
from urllib.parse import quote

from nova.accounts import microsoft_account as ms
from nova.agents.timeutil import day_range, fmt, parse_local
from nova.core.tools import ASK, ToolResult, tool

AGENT = "microsoft"
_linked = ms.is_linked


def _guard(fn):
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (ms.NotLinked, ms.GraphError) as e:
            return ToolResult(str(e), ok=False)
    wrapper.__name__ = fn.__name__
    return wrapper


def _utc(d: dt.datetime) -> str:
    return d.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S")


def _from_graph(value: dict) -> dt.datetime:
    """Graph dateTimeTimeZone in UTC -> aware datetime."""
    raw = value["dateTime"][:19]
    return dt.datetime.fromisoformat(raw).replace(tzinfo=dt.timezone.utc)


def _recipients(addrs: list[str]) -> list[dict]:
    return [{"emailAddress": {"address": a.strip()}} for a in addrs if a.strip()]


def _split(value) -> list[str]:
    if isinstance(value, list):
        return value
    return [v for v in (value or "").split(",") if v.strip()]


# ------------------------------------------------------------------ Mail

@tool(
    "outlook_search_mail",
    AGENT,
    "List or search Outlook inbox mail, newest first.",
    {
        "query": {"type": "string", "description": "Words to search for (optional)"},
        "unread_only": {"type": "boolean"},
        "max_results": {"type": "integer", "description": "default 10"},
    },
    logged=False,
    available=_linked,
)
@_guard
def outlook_search_mail(query: str = "", unread_only: bool = False, max_results: int = 10) -> ToolResult:
    params = {"$top": min(max_results, 25),
              "$select": "id,from,subject,receivedDateTime,bodyPreview,isRead,importance"}
    if query:
        params["$search"] = f'"{query}"'  # $search can't be combined with $orderby
    else:
        params["$orderby"] = "receivedDateTime desc"
        if unread_only:
            params["$filter"] = "isRead eq false"
    data = ms.graph("GET", "/me/mailFolders/inbox/messages", params=params)
    msgs = data.get("value", [])
    if query and unread_only:
        msgs = [m for m in msgs if not m["isRead"]]
    if not msgs:
        return ToolResult("No matching emails.")
    return ToolResult("\n".join(
        f"[{m['id']}]{'' if m['isRead'] else ' (unread)'}{' (!)' if m.get('importance') == 'high' else ''} "
        f"{m['receivedDateTime'][:16].replace('T', ' ')} | From: "
        f"{(m.get('from') or {}).get('emailAddress', {}).get('address', '?')} | {m.get('subject', '')} | "
        f"{m.get('bodyPreview', '')[:150]}"
        for m in msgs
    ))


@tool(
    "outlook_read_mail",
    AGENT,
    "Read one Outlook email by id.",
    {"message_id": {"type": "string"}},
    ["message_id"],
    logged=False,
    available=_linked,
)
@_guard
def outlook_read_mail(message_id: str) -> ToolResult:
    m = ms.graph("GET", f"/me/messages/{message_id}",
                 headers={"Prefer": 'outlook.body-content-type="text"'},
                 params={"$select": "subject,from,toRecipients,receivedDateTime,body,hasAttachments"})
    to = ", ".join(r["emailAddress"]["address"] for r in m.get("toRecipients", []))
    head = (f"From: {(m.get('from') or {}).get('emailAddress', {}).get('address', '?')}\nTo: {to}\n"
            f"Date: {m['receivedDateTime']}\nSubject: {m.get('subject', '')}\n"
            f"{'Has attachments' if m.get('hasAttachments') else ''}\n")
    return ToolResult(head + "\n" + m.get("body", {}).get("content", "")[:8000])


@tool(
    "outlook_send_mail",
    AGENT,
    "Send an email from the user's Outlook account, or reply to one (pass reply_to_message_id).",
    {
        "to": {"type": "string", "description": "Recipient address(es), comma separated"},
        "subject": {"type": "string"},
        "body": {"type": "string"},
        "cc": {"type": "string"},
        "reply_to_message_id": {"type": "string"},
    },
    ["to", "subject", "body"],
    level=ASK,
    confirm=lambda a: f"Send Outlook email to {a.get('to')}?\nSubject: {a.get('subject')}\n\n{a.get('body', '')[:300]}",
    available=_linked,
)
@_guard
def outlook_send_mail(to: str, subject: str, body: str, cc: str = "", reply_to_message_id: str = "") -> ToolResult:
    if reply_to_message_id:
        ms.graph("POST", f"/me/messages/{reply_to_message_id}/reply", json={"comment": body})
        return ToolResult("Reply sent.")
    ms.graph("POST", "/me/sendMail", json={"message": {
        "subject": subject,
        "body": {"contentType": "Text", "content": body},
        "toRecipients": _recipients(_split(to)),
        "ccRecipients": _recipients(_split(cc)),
    }})
    return ToolResult(f"Email sent to {to}.")


# -------------------------------------------------------------- Calendar

def upcoming_outlook_events(minutes: int) -> list[dict]:
    """For proactive alerts: events starting within the next `minutes`."""
    if not ms.is_linked():
        return []
    now = dt.datetime.now(dt.timezone.utc)
    data = ms.graph("GET", "/me/calendarView", params={
        "startDateTime": _utc(now), "endDateTime": _utc(now + dt.timedelta(minutes=minutes)),
        "$select": "id,subject,start,isAllDay,onlineMeeting", "$orderby": "start/dateTime"},
        headers={"Prefer": 'outlook.timezone="UTC"'})
    out = []
    for e in data.get("value", []):
        if e.get("isAllDay"):
            continue
        out.append({"id": "m:" + e["id"], "title": e.get("subject", "(no title)"),
                    "start": _from_graph(e["start"]).isoformat(),
                    "link": (e.get("onlineMeeting") or {}).get("joinUrl", "")})
    return out


@tool(
    "outlook_list_events",
    AGENT,
    "List Outlook calendar events between two local times (default: the next 7 days).",
    {
        "start": {"type": "string", "description": "Local 'YYYY-MM-DDTHH:MM' or 'YYYY-MM-DD'"},
        "end": {"type": "string"},
    },
    logged=False,
    available=_linked,
)
@_guard
def outlook_list_events(start: str = "", end: str = "") -> ToolResult:
    s, e = day_range(start or None, end or None)
    data = ms.graph("GET", "/me/calendarView", params={
        "startDateTime": _utc(s), "endDateTime": _utc(e), "$top": 50,
        "$select": "id,subject,start,isAllDay,location,isOnlineMeeting", "$orderby": "start/dateTime"},
        headers={"Prefer": 'outlook.timezone="UTC"'})
    events = data.get("value", [])
    if not events:
        return ToolResult("No events in that period.")
    lines = []
    for ev in events:
        when = "all day " + ev["start"]["dateTime"][:10] if ev.get("isAllDay") else fmt(_from_graph(ev["start"]))
        loc = (ev.get("location") or {}).get("displayName")
        lines.append(f"[{ev['id']}] {when}: {ev.get('subject', '(no title)')}"
                     f"{' @ ' + loc if loc else ''}{' [Teams]' if ev.get('isOnlineMeeting') else ''}")
    return ToolResult("\n".join(lines))


@tool(
    "outlook_create_event",
    AGENT,
    "Create an Outlook calendar event, optionally as a Teams meeting. Invites are sent to attendees.",
    {
        "title": {"type": "string"},
        "start": {"type": "string", "description": "Local 'YYYY-MM-DDTHH:MM'"},
        "end": {"type": "string", "description": "Local 'YYYY-MM-DDTHH:MM' (default start + 1 hour)"},
        "attendees": {"type": "array", "items": {"type": "string"}},
        "location": {"type": "string"},
        "teams_meeting": {"type": "boolean", "description": "Add a Teams link (work/school accounts)"},
    },
    ["title", "start"],
    level=ASK,
    confirm=lambda a: f"Create Outlook event '{a.get('title')}' at {a.get('start')}"
    + (f" and invite {', '.join(a['attendees'])}" if a.get("attendees") else "") + "?",
    available=_linked,
)
@_guard
def outlook_create_event(title: str, start: str, end: str = "", attendees: list[str] | None = None,
                         location: str = "", teams_meeting: bool = False) -> ToolResult:
    s = parse_local(start)
    e = parse_local(end) if end else s + dt.timedelta(hours=1)
    body = {
        "subject": title,
        "start": {"dateTime": _utc(s), "timeZone": "UTC"},
        "end": {"dateTime": _utc(e), "timeZone": "UTC"},
        "attendees": [{"emailAddress": {"address": a}, "type": "required"} for a in attendees or []],
    }
    if location:
        body["location"] = {"displayName": location}
    if teams_meeting:
        body["isOnlineMeeting"] = True
        body["onlineMeetingProvider"] = "teamsForBusiness"
    ev = ms.graph("POST", "/me/events", json=body)
    link = (ev.get("onlineMeeting") or {}).get("joinUrl")
    return ToolResult(f"Created '{title}' on {fmt(s)}.{' Teams link: ' + link if link else ''}",
                      undo={"kind": "outlook_event", "id": ev["id"]})


@tool(
    "outlook_delete_event",
    AGENT,
    "Delete (cancel) an Outlook calendar event by id.",
    {"event_id": {"type": "string"}},
    ["event_id"],
    level=ASK,
    confirm=lambda a: "Delete this Outlook event?",
    available=_linked,
)
@_guard
def outlook_delete_event(event_id: str) -> ToolResult:
    ms.graph("DELETE", f"/me/events/{event_id}")
    return ToolResult("Event deleted.")


# --------------------------------------------------------------- OneDrive

@tool(
    "onedrive_search",
    AGENT,
    "Search OneDrive files by name or content.",
    {"query": {"type": "string"}},
    ["query"],
    logged=False,
    available=_linked,
)
@_guard
def onedrive_search(query: str) -> ToolResult:
    q = query.replace("'", "''")
    data = ms.graph("GET", f"/me/drive/root/search(q='{quote(q)}')",
                    params={"$top": 15, "$select": "id,name,webUrl,lastModifiedDateTime,size,folder"})
    items = data.get("value", [])
    if not items:
        return ToolResult("No matching OneDrive files.")
    return ToolResult("\n".join(
        f"[{i['id']}] {i['name']}{' (folder)' if i.get('folder') else ''}, modified {i['lastModifiedDateTime'][:10]}"
        for i in items
    ))


@tool(
    "onedrive_open",
    AGENT,
    "Open a OneDrive file in the browser by id.",
    {"item_id": {"type": "string"}},
    ["item_id"],
    available=_linked,
)
@_guard
def onedrive_open(item_id: str) -> ToolResult:
    item = ms.graph("GET", f"/me/drive/items/{item_id}", params={"$select": "name,webUrl"})
    webbrowser.open(item["webUrl"])
    return ToolResult(f"Opened {item['name']}.")


# ------------------------------------------------------------------ To Do

def _default_list_id() -> str:
    lists = ms.graph("GET", "/me/todo/lists").get("value", [])
    for lst in lists:
        if lst.get("wellknownListName") == "defaultList":
            return lst["id"]
    if not lists:
        raise ms.GraphError("No Microsoft To Do lists found.")
    return lists[0]["id"]


def _list_id(name: str) -> str:
    if not name:
        return _default_list_id()
    for lst in ms.graph("GET", "/me/todo/lists").get("value", []):
        if lst["displayName"].lower() == name.lower():
            return lst["id"]
    raise ms.GraphError(f"No To Do list called '{name}'.")


@tool(
    "todo_list_tasks",
    AGENT,
    "List open tasks in Microsoft To Do (default list unless a list name is given).",
    {"list_name": {"type": "string"}},
    logged=False,
    available=_linked,
)
@_guard
def todo_list_tasks(list_name: str = "") -> ToolResult:
    lid = _list_id(list_name)
    tasks = ms.graph("GET", f"/me/todo/lists/{lid}/tasks",
                     params={"$filter": "status ne 'completed'", "$top": 50}).get("value", [])
    if not tasks:
        return ToolResult("No open tasks.")
    return ToolResult("\n".join(
        f"[{lid}/{t['id']}] {t['title']}"
        + (f" (due {t['dueDateTime']['dateTime'][:10]})" if t.get("dueDateTime") else "")
        for t in tasks
    ))


@tool(
    "todo_add_task",
    AGENT,
    "Add a task to Microsoft To Do.",
    {
        "title": {"type": "string"},
        "due_date": {"type": "string", "description": "Optional 'YYYY-MM-DD'"},
        "list_name": {"type": "string"},
    },
    ["title"],
    available=_linked,
)
@_guard
def todo_add_task(title: str, due_date: str = "", list_name: str = "") -> ToolResult:
    lid = _list_id(list_name)
    body: dict = {"title": title}
    if due_date:
        body["dueDateTime"] = {"dateTime": f"{due_date[:10]}T00:00:00", "timeZone": "UTC"}
    t = ms.graph("POST", f"/me/todo/lists/{lid}/tasks", json=body)
    return ToolResult(f"Added task '{title}'.", undo={"kind": "todo_task", "path": f"{lid}/{t['id']}"})


@tool(
    "todo_complete_task",
    AGENT,
    "Mark a Microsoft To Do task complete, using the id from todo_list_tasks ('listId/taskId').",
    {"task_id": {"type": "string"}},
    ["task_id"],
    available=_linked,
)
@_guard
def todo_complete_task(task_id: str) -> ToolResult:
    lid, _, tid = task_id.partition("/")
    ms.graph("PATCH", f"/me/todo/lists/{lid}/tasks/{tid}", json={"status": "completed"})
    return ToolResult("Task completed.")


from nova.core.actionlog import register_undo  # noqa: E402


@register_undo("outlook_event")
def _undo_event(data) -> str:
    ms.graph("DELETE", f"/me/events/{data['id']}")
    return "Removed the Outlook event I created."


@register_undo("todo_task")
def _undo_task(data) -> str:
    lid, _, tid = data["path"].partition("/")
    ms.graph("DELETE", f"/me/todo/lists/{lid}/tasks/{tid}")
    return "Removed the task."
