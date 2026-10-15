"""Phone Link Agent (agent 20): talk to the user's Android phone through NOVA Sync.

The desktop app calls set_client() with its SyncClient. Tools are only offered
when the PC is connected and a phone is registered on the same account.
"""

from __future__ import annotations

import time
from pathlib import Path

from nova.core import storage
from nova.core.tools import ASK, ToolResult, tool

AGENT = "phone"
DOWNLOAD_DIR = Path.home() / "Downloads" / "Nova from Phone"
MAX_NOTIFICATIONS = 300

_client = None
_phones_cache: tuple[float, list[dict]] = (0.0, [])


def set_client(client) -> None:
    global _client
    _client = client


def _phones() -> list[dict]:
    global _phones_cache
    if _client is None or not _client.connected:
        return []
    ts, cached = _phones_cache
    if time.monotonic() - ts > 60:
        cached = _client.phones()
        _phones_cache = (time.monotonic(), cached)
    return cached


def _available() -> bool:
    return bool(_phones())


def _phone_id() -> str | None:
    phones = _phones()
    online = [p for p in phones if p.get("online")]
    return (online or phones or [{}])[0].get("id")


def _do(action: str, params: dict | None = None, timeout: float = 30) -> ToolResult:
    pid = _phone_id()
    if not pid:
        return ToolResult("No phone is linked. Sign in to the Nova app on your phone.", ok=False)
    reply = _client.request_phone(pid, action, params, timeout)
    if not reply.get("ok"):
        return ToolResult(reply.get("error") or "The phone couldn't do that.", ok=False)
    result = reply.get("result")
    return ToolResult(result if isinstance(result, str) else str(result or "Done."))


# ----------------------------------------------- events pushed by the phone

def record_notification(app: str, title: str, text: str) -> None:
    storage.execute("INSERT INTO phone_notifications (app, title, text, posted_at) VALUES (?,?,?,?)",
                    (app[:80], title[:200], text[:1000], time.time()))
    storage.execute("DELETE FROM phone_notifications WHERE id NOT IN "
                    "(SELECT id FROM phone_notifications ORDER BY id DESC LIMIT ?)", (MAX_NOTIFICATIONS,))


def receive_file(file_id: str) -> str:
    """Download a file the phone sent; returns the saved path."""
    return _client.download_file(file_id, DOWNLOAD_DIR)


# ------------------------------------------------------------------- tools

@tool(
    "phone_notifications",
    AGENT,
    "Show recent notifications from the user's phone (WhatsApp, SMS, calls, apps), newest first.",
    {
        "app": {"type": "string", "description": "Filter by app name, e.g. 'WhatsApp' (optional)"},
        "limit": {"type": "integer", "description": "default 15"},
    },
    logged=False,
    available=_available,
)
def phone_notifications(app: str = "", limit: int = 15) -> ToolResult:
    rows = storage.query(
        "SELECT app, title, text, posted_at FROM phone_notifications "
        "WHERE (? = '' OR LOWER(app) LIKE ?) ORDER BY id DESC LIMIT ?",
        (app, f"%{app.lower()}%", min(limit, 50)),
    )
    if not rows:
        return ToolResult("No phone notifications received yet (turn on notification sync in the phone app).")
    return ToolResult("\n".join(
        f"{time.strftime('%d %b %H:%M', time.localtime(r['posted_at']))} [{r['app']}] {r['title']}: {r['text']}"
        for r in rows
    ))


@tool(
    "find_my_phone",
    AGENT,
    "Make the user's phone ring loudly (even on silent) so they can find it.",
    available=_available,
)
def find_my_phone() -> ToolResult:
    return _do("ring", {"seconds": 30})


@tool(
    "phone_status",
    AGENT,
    "Get the phone's battery level and charging state.",
    logged=False,
    available=_available,
)
def phone_status() -> ToolResult:
    return _do("status")


@tool(
    "send_file_to_phone",
    AGENT,
    "Send a file from the PC to the user's phone.",
    {"path": {"type": "string", "description": "Full path of the file on the PC"}},
    ["path"],
    available=_available,
)
def send_file_to_phone(path: str) -> ToolResult:
    from nova.agents.files import resolve

    p = resolve(path)
    if not p.is_file():
        return ToolResult(f"{p} isn't a file.", ok=False)
    if p.stat().st_size > 100 * 1024 * 1024:
        return ToolResult("That file is over 100 MB.", ok=False)
    meta = _client.upload_file(str(p))
    return _do("receive_file", {"file_id": meta["id"], "name": meta["name"], "size": meta["size"]}, timeout=120)


@tool(
    "send_sms",
    AGENT,
    "Send an SMS text message from the user's phone.",
    {"number": {"type": "string"}, "message": {"type": "string"}},
    ["number", "message"],
    level=ASK,
    confirm=lambda a: f"Send SMS from your phone to {a.get('number')}?\n\n{a.get('message', '')[:300]}",
    available=_available,
)
def send_sms(number: str, message: str) -> ToolResult:
    return _do("send_sms", {"number": number, "message": message})


@tool(
    "read_sms",
    AGENT,
    "Read recent SMS messages on the user's phone (e.g. OTPs, bank alerts, messages from someone).",
    {
        "from_contains": {"type": "string", "description": "Only messages whose sender contains this (optional)"},
        "limit": {"type": "integer", "description": "default 10"},
    },
    logged=False,
    available=_available,
)
def read_sms(from_contains: str = "", limit: int = 10) -> ToolResult:
    return _do("read_sms", {"from": from_contains, "limit": min(limit, 50)})


@tool(
    "call_number",
    AGENT,
    "Place a phone call from the user's phone.",
    {"number": {"type": "string"}},
    ["number"],
    level=ASK,
    confirm=lambda a: f"Call {a.get('number')} from your phone?",
    available=_available,
)
def call_number(number: str) -> ToolResult:
    return _do("call", {"number": number})
