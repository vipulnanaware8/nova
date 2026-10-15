"""Messaging Agent (agent 13): WhatsApp (via WhatsApp Desktop) and Telegram (as the user).

WhatsApp has no API for personal accounts, so sending opens the chat in WhatsApp
Desktop with the message filled in and presses Enter. Reading WhatsApp works by
opening the chat and using look_at_screen.
"""

from __future__ import annotations

import ctypes
import os
import re
import time
from urllib.parse import quote

from nova.accounts import telegram_account as tg
from nova.core.tools import ASK, ToolResult, tool

AGENT = "messaging"


def normalize_phone(number: str, default_cc: str = "91") -> str:
    """'+91 98765-43210' / '09876543210' / '9876543210' -> '919876543210'."""
    digits = re.sub(r"\D", "", number)
    if number.strip().startswith("+"):
        return digits
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        return default_cc + digits
    return digits


def _foreground_title() -> str:
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    n = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def _wait_for_whatsapp(timeout: float = 10) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if "whatsapp" in _foreground_title().lower():
            return True
        time.sleep(0.25)
    return False


def _cc() -> str:
    from nova.config import current

    return current().default_country_code


# ------------------------------------------------------------------ WhatsApp

@tool(
    "whatsapp_send",
    AGENT,
    "Send a WhatsApp message using WhatsApp Desktop. Needs the recipient's phone number (look it up "
    "with recall or gcontacts_search if you only have a name).",
    {
        "phone": {"type": "string", "description": "Phone number, with country code if not Indian"},
        "message": {"type": "string"},
    },
    ["phone", "message"],
    level=ASK,
    confirm=lambda a: f"Send WhatsApp message to {a.get('phone')}?\n\n{a.get('message', '')[:300]}",
)
def whatsapp_send(phone: str, message: str) -> ToolResult:
    import keyboard

    number = normalize_phone(phone, _cc())
    if len(number) < 10:
        return ToolResult(f"'{phone}' doesn't look like a full phone number.", ok=False)
    try:
        os.startfile(f"whatsapp://send?phone={number}&text={quote(message)}")
    except OSError:
        return ToolResult("WhatsApp Desktop isn't installed. Install it from the Microsoft Store.", ok=False)
    if not _wait_for_whatsapp():
        return ToolResult("WhatsApp didn't open in time; the message was not sent.", ok=False)
    time.sleep(2.0)  # let the chat load and the text fill in
    if "whatsapp" not in _foreground_title().lower():
        return ToolResult("WhatsApp lost focus; the message was not sent.", ok=False)
    keyboard.send("enter")
    return ToolResult(f"Sent WhatsApp message to +{number}.")


@tool(
    "whatsapp_open_chat",
    AGENT,
    "Open a WhatsApp chat in WhatsApp Desktop (without sending). Use look_at_screen afterwards to read it.",
    {"phone": {"type": "string"}},
    ["phone"],
)
def whatsapp_open_chat(phone: str) -> ToolResult:
    number = normalize_phone(phone, _cc())
    try:
        os.startfile(f"whatsapp://send?phone={number}")
    except OSError:
        return ToolResult("WhatsApp Desktop isn't installed.", ok=False)
    _wait_for_whatsapp()
    time.sleep(1.5)
    return ToolResult(f"Opened the chat with +{number}.")


# ------------------------------------------------------------------ Telegram

def _guard(fn):
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except tg.NotLinked as e:
            return ToolResult(str(e), ok=False)
    wrapper.__name__ = fn.__name__
    return wrapper


async def _resolve(client, who: str):
    """Find a chat by @username, phone number, or (partial) name among recent chats."""
    who = who.strip()
    if who.startswith("@") or re.fullmatch(r"\+?[\d\s-]{8,}", who):
        return await client.get_entity(who if who.startswith("@") else "+" + normalize_phone(who, _cc()))
    target = who.lower()
    best = None
    async for d in client.iter_dialogs(limit=200):
        name = (d.name or "").lower()
        if name == target:
            return d.entity
        if best is None and target in name:
            best = d.entity
    if best is None:
        raise tg.NotLinked(f"No Telegram chat matching '{who}'.")
    return best


@tool(
    "telegram_send",
    AGENT,
    "Send a Telegram message as the user to a contact, group or channel (by name, @username or phone).",
    {"to": {"type": "string"}, "message": {"type": "string"}},
    ["to", "message"],
    level=ASK,
    confirm=lambda a: f"Send Telegram message to {a.get('to')}?\n\n{a.get('message', '')[:300]}",
    available=tg.is_linked,
)
@_guard
def telegram_send(to: str, message: str) -> ToolResult:
    client = tg.client()

    async def go():
        entity = await _resolve(client, to)
        await client.send_message(entity, message)
        return getattr(entity, "first_name", None) or getattr(entity, "title", None) or to
    name = tg.run(go())
    return ToolResult(f"Sent to {name} on Telegram.")


@tool(
    "telegram_unread",
    AGENT,
    "List Telegram chats that have unread messages, with the latest message of each.",
    logged=False,
    available=tg.is_linked,
)
@_guard
def telegram_unread() -> ToolResult:
    client = tg.client()

    async def go():
        out = []
        async for d in client.iter_dialogs(limit=100):
            if d.unread_count and not d.archived:
                text = (d.message.message or "[media]") if d.message else ""
                out.append(f"{d.name} ({d.unread_count} unread): {text[:150]}")
        return out
    lines = tg.run(go())
    return ToolResult("\n".join(lines) if lines else "No unread Telegram messages.")


@tool(
    "telegram_read",
    AGENT,
    "Read the most recent messages in a Telegram chat.",
    {"chat": {"type": "string"}, "limit": {"type": "integer", "description": "default 15"}},
    ["chat"],
    logged=False,
    available=tg.is_linked,
)
@_guard
def telegram_read(chat: str, limit: int = 15) -> ToolResult:
    client = tg.client()

    async def go():
        entity = await _resolve(client, chat)
        msgs = []
        async for m in client.iter_messages(entity, limit=min(limit, 50)):
            sender = "Me" if m.out else (getattr(m.sender, "first_name", None) or getattr(m.chat, "title", "") or "?")
            msgs.append(f"{m.date.astimezone():%d %b %H:%M} {sender}: {m.message or '[media]'}")
        await client.send_read_acknowledge(entity)
        return list(reversed(msgs))
    lines = tg.run(go())
    return ToolResult("\n".join(lines) if lines else "No messages.")
