"""Google Agent: Gmail, Calendar, Drive, Contacts (agent 4)."""

from __future__ import annotations

import base64
import html
import re
import webbrowser
from email.mime.text import MIMEText

from nova.accounts import google_account as ga
from nova.agents.timeutil import day_range, fmt, parse_local
from nova.core.tools import ASK, ToolResult, tool

AGENT = "google"
_linked = ga.is_linked


def _guard(fn):
    """Turn 'not linked' and Google API errors into readable tool results."""
    def wrapper(*args, **kwargs):
        from googleapiclient.errors import HttpError

        try:
            return fn(*args, **kwargs)
        except ga.NotLinked as e:
            return ToolResult(str(e), ok=False)
        except HttpError as e:
            return ToolResult(f"Google API error {e.resp.status}: {e.reason}", ok=False)
    wrapper.__name__ = fn.__name__
    return wrapper


# ------------------------------------------------------------------ Gmail

def _header(msg, name: str) -> str:
    for h in msg.get("payload", {}).get("headers", []):
        if h["name"].lower() == name.lower():
            return h["value"]
    return ""


def _body_text(payload) -> str:
    """Prefer text/plain; fall back to stripped text/html."""
    plain, rich = [], []

    def walk(part):
        mime = part.get("mimeType", "")
        data = part.get("body", {}).get("data")
        if data:
            text = base64.urlsafe_b64decode(data + "==").decode("utf-8", "replace")
            (plain if mime == "text/plain" else rich if mime == "text/html" else []).append(text)
        for p in part.get("parts", []) or []:
            walk(p)

    walk(payload)
    if plain:
        return "\n".join(plain)
    text = re.sub(r"<(script|style).*?</\1>", " ", "\n".join(rich), flags=re.S | re.I)
    text = re.sub(r"<br\s*/?>|</p>", "\n", text, flags=re.I)
    return html.unescape(re.sub(r"<[^>]+>", " ", text))


@tool(
    "gmail_search",
    AGENT,
    "Search Gmail using Gmail search syntax. Defaults to unread inbox mail. Examples: "
    "'is:unread', 'from:boss@x.com newer_than:2d', 'subject:invoice has:attachment'.",
    {
        "query": {"type": "string", "description": "Gmail search query (default 'is:unread in:inbox')"},
        "max_results": {"type": "integer", "description": "default 10"},
    },
    logged=False,
    available=_linked,
)
@_guard
def gmail_search(query: str = "is:unread in:inbox", max_results: int = 10) -> ToolResult:
    gm = ga.service("gmail", "v1")
    res = gm.users().messages().list(userId="me", q=query, maxResults=min(max_results, 25)).execute()
    ids = [m["id"] for m in res.get("messages", [])]
    if not ids:
        return ToolResult("No matching emails.")
    lines = []
    for mid in ids:
        m = gm.users().messages().get(userId="me", id=mid, format="metadata",
                                      metadataHeaders=["From", "Subject", "Date"]).execute()
        unread = "UNREAD" in m.get("labelIds", [])
        lines.append(f"[{mid}]{' (unread)' if unread else ''} {_header(m, 'Date')} | From: {_header(m, 'From')} | "
                     f"Subject: {_header(m, 'Subject')} | {html.unescape(m.get('snippet', ''))[:160]}")
    return ToolResult("\n".join(lines))


@tool(
    "gmail_read",
    AGENT,
    "Read the full text of one Gmail message by id (from gmail_search).",
    {"message_id": {"type": "string"}},
    ["message_id"],
    logged=False,
    available=_linked,
)
@_guard
def gmail_read(message_id: str) -> ToolResult:
    m = ga.service("gmail", "v1").users().messages().get(userId="me", id=message_id, format="full").execute()
    body = re.sub(r"\n{3,}", "\n\n", _body_text(m.get("payload", {}))).strip()
    attachments = [p.get("filename") for p in m.get("payload", {}).get("parts", []) or [] if p.get("filename")]
    head = (f"From: {_header(m, 'From')}\nTo: {_header(m, 'To')}\nDate: {_header(m, 'Date')}\n"
            f"Subject: {_header(m, 'Subject')}\n")
    if attachments:
        head += f"Attachments: {', '.join(attachments)}\n"
    return ToolResult(head + "\n" + body[:8000])


@tool(
    "gmail_send",
    AGENT,
    "Send an email from the user's Gmail, or reply to a message (pass reply_to_message_id).",
    {
        "to": {"type": "string", "description": "Recipient address(es), comma separated"},
        "subject": {"type": "string"},
        "body": {"type": "string"},
        "cc": {"type": "string"},
        "reply_to_message_id": {"type": "string", "description": "Gmail id of the message being replied to"},
    },
    ["to", "subject", "body"],
    level=ASK,
    confirm=lambda a: f"Send email to {a.get('to')}?\nSubject: {a.get('subject')}\n\n{a.get('body', '')[:300]}",
    available=_linked,
)
@_guard
def gmail_send(to: str, subject: str, body: str, cc: str = "", reply_to_message_id: str = "") -> ToolResult:
    gm = ga.service("gmail", "v1")
    msg = MIMEText(body, "plain", "utf-8")
    msg["To"] = to
    msg["Subject"] = subject
    if cc:
        msg["Cc"] = cc
    payload: dict = {}
    if reply_to_message_id:
        orig = gm.users().messages().get(userId="me", id=reply_to_message_id, format="metadata",
                                         metadataHeaders=["Message-ID"]).execute()
        mid = _header(orig, "Message-ID")
        if mid:
            msg["In-Reply-To"] = mid
            msg["References"] = mid
        payload["threadId"] = orig["threadId"]
    payload["raw"] = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    gm.users().messages().send(userId="me", body=payload).execute()
    return ToolResult(f"Email sent to {to}.")


@tool(
    "gmail_mark_read",
    AGENT,
    "Mark Gmail messages as read.",
    {"message_ids": {"type": "array", "items": {"type": "string"}}},
    ["message_ids"],
    available=_linked,
)
@_guard
def gmail_mark_read(message_ids: list[str]) -> ToolResult:
    ga.service("gmail", "v1").users().messages().batchModify(
        userId="me", body={"ids": message_ids, "removeLabelIds": ["UNREAD"]}).execute()
    return ToolResult(f"Marked {len(message_ids)} email(s) as read.")


# --------------------------------------------------------------- Calendar

def upcoming_google_events(minutes: int) -> list[dict]:
    """For proactive alerts: events starting within the next `minutes`."""
    import datetime as dt

    if not ga.is_linked():
        return []
    now = dt.datetime.now().astimezone()
    res = ga.service("calendar", "v3").events().list(
        calendarId="primary", timeMin=now.isoformat(), timeMax=(now + dt.timedelta(minutes=minutes)).isoformat(),
        singleEvents=True, orderBy="startTime").execute()
    out = []
    for e in res.get("items", []):
        start = e.get("start", {}).get("dateTime")
        if start:
            out.append({"id": "g:" + e["id"], "title": e.get("summary", "(no title)"), "start": start,
                        "link": e.get("hangoutLink", "")})
    return out


@tool(
    "gcal_list_events",
    AGENT,
    "List Google Calendar events between two local times (default: the next 7 days).",
    {
        "start": {"type": "string", "description": "Local 'YYYY-MM-DDTHH:MM' or 'YYYY-MM-DD'"},
        "end": {"type": "string"},
    },
    logged=False,
    available=_linked,
)
@_guard
def gcal_list_events(start: str = "", end: str = "") -> ToolResult:
    import datetime as dt

    s, e = day_range(start or None, end or None)
    res = ga.service("calendar", "v3").events().list(
        calendarId="primary", timeMin=s.isoformat(), timeMax=e.isoformat(),
        singleEvents=True, orderBy="startTime", maxResults=50).execute()
    items = res.get("items", [])
    if not items:
        return ToolResult("No events in that period.")
    lines = []
    for ev in items:
        st = ev["start"].get("dateTime") or ev["start"].get("date")
        when = fmt(dt.datetime.fromisoformat(st)) if "T" in st else f"{st} (all day)"
        extra = f" @ {ev['location']}" if ev.get("location") else ""
        meet = " [Meet]" if ev.get("hangoutLink") else ""
        lines.append(f"[{ev['id']}] {when}: {ev.get('summary', '(no title)')}{extra}{meet}")
    return ToolResult("\n".join(lines))


@tool(
    "gcal_create_event",
    AGENT,
    "Create a Google Calendar event. Invites are emailed to attendees. "
    "Look up attendee emails with gcontacts_search or recall if you only have names.",
    {
        "title": {"type": "string"},
        "start": {"type": "string", "description": "Local 'YYYY-MM-DDTHH:MM'"},
        "end": {"type": "string", "description": "Local 'YYYY-MM-DDTHH:MM' (default start + 1 hour)"},
        "attendees": {"type": "array", "items": {"type": "string"}, "description": "Email addresses"},
        "location": {"type": "string"},
        "description": {"type": "string"},
        "google_meet": {"type": "boolean", "description": "Add a Google Meet link"},
    },
    ["title", "start"],
    level=ASK,
    confirm=lambda a: f"Create calendar event '{a.get('title')}' at {a.get('start')}"
    + (f" and invite {', '.join(a['attendees'])}" if a.get("attendees") else "") + "?",
    available=_linked,
)
@_guard
def gcal_create_event(title: str, start: str, end: str = "", attendees: list[str] | None = None,
                      location: str = "", description: str = "", google_meet: bool = False) -> ToolResult:
    import datetime as dt
    import uuid

    s = parse_local(start)
    e = parse_local(end) if end else s + dt.timedelta(hours=1)
    body = {
        "summary": title,
        "start": {"dateTime": s.isoformat()},
        "end": {"dateTime": e.isoformat()},
        "attendees": [{"email": a} for a in attendees or []],
    }
    if location:
        body["location"] = location
    if description:
        body["description"] = description
    if google_meet:
        body["conferenceData"] = {"createRequest": {"requestId": uuid.uuid4().hex,
                                                    "conferenceSolutionKey": {"type": "hangoutsMeet"}}}
    ev = ga.service("calendar", "v3").events().insert(
        calendarId="primary", body=body, sendUpdates="all" if attendees else "none",
        conferenceDataVersion=1 if google_meet else 0).execute()
    meet = f" Meet link: {ev['hangoutLink']}" if ev.get("hangoutLink") else ""
    return ToolResult(f"Created '{title}' on {fmt(s)}.{meet}",
                      undo={"kind": "gcal_event", "id": ev["id"]})


@tool(
    "gcal_delete_event",
    AGENT,
    "Delete a Google Calendar event by id (from gcal_list_events).",
    {"event_id": {"type": "string"}},
    ["event_id"],
    level=ASK,
    confirm=lambda a: "Delete this calendar event? Attendees will be notified.",
    available=_linked,
)
@_guard
def gcal_delete_event(event_id: str) -> ToolResult:
    ga.service("calendar", "v3").events().delete(calendarId="primary", eventId=event_id, sendUpdates="all").execute()
    return ToolResult("Event deleted.")


# ------------------------------------------------------------------ Drive

@tool(
    "gdrive_search",
    AGENT,
    "Search Google Drive files by name or content.",
    {"query": {"type": "string"}, "max_results": {"type": "integer", "description": "default 10"}},
    ["query"],
    logged=False,
    available=_linked,
)
@_guard
def gdrive_search(query: str, max_results: int = 10) -> ToolResult:
    q = query.replace("\\", "\\\\").replace("'", "\\'")
    res = ga.service("drive", "v3").files().list(
        q=f"(name contains '{q}' or fullText contains '{q}') and trashed = false",
        pageSize=min(max_results, 25), orderBy="modifiedTime desc",
        fields="files(id,name,mimeType,modifiedTime,webViewLink)").execute()
    files = res.get("files", [])
    if not files:
        return ToolResult("No matching files in Drive.")
    return ToolResult("\n".join(
        f"[{f['id']}] {f['name']} ({f['mimeType'].split('.')[-1].split('/')[-1]}), modified {f['modifiedTime'][:10]}"
        for f in files
    ))


@tool(
    "gdrive_open",
    AGENT,
    "Open a Google Drive file in the browser by id.",
    {"file_id": {"type": "string"}},
    ["file_id"],
    available=_linked,
)
@_guard
def gdrive_open(file_id: str) -> ToolResult:
    f = ga.service("drive", "v3").files().get(fileId=file_id, fields="name,webViewLink").execute()
    webbrowser.open(f["webViewLink"])
    return ToolResult(f"Opened {f['name']}.")


# --------------------------------------------------------------- Contacts

@tool(
    "gcontacts_search",
    AGENT,
    "Find a person's email/phone in Google Contacts by name.",
    {"name": {"type": "string"}},
    ["name"],
    logged=False,
    available=_linked,
)
@_guard
def gcontacts_search(name: str) -> ToolResult:
    people = ga.service("people", "v1").people()
    people.searchContacts(query="", readMask="names").execute()  # warm-up required by the API
    res = people.searchContacts(query=name, readMask="names,emailAddresses,phoneNumbers", pageSize=10).execute()
    out = []
    for r in res.get("results", []):
        p = r["person"]
        nm = (p.get("names") or [{}])[0].get("displayName", "?")
        emails = ", ".join(e["value"] for e in p.get("emailAddresses", []))
        phones = ", ".join(x["value"] for x in p.get("phoneNumbers", []))
        out.append(f"{nm}: {emails or '-'} | {phones or '-'}")
    return ToolResult("\n".join(out) if out else "No contact found.")


from nova.core.actionlog import register_undo  # noqa: E402


@register_undo("gcal_event")
def _undo_event(data) -> str:
    ga.service("calendar", "v3").events().delete(calendarId="primary", eventId=data["id"], sendUpdates="all").execute()
    return "Removed the calendar event I created."
