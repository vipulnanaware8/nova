"""Clipboard Agent: clipboard history, recall and paste (agent 17).

The app calls record() whenever the clipboard text changes.
"""

from __future__ import annotations

import re
import time

import keyboard
import win32clipboard

from nova.core import storage
from nova.core.tools import ToolResult, tool

AGENT = "clipboard"
MAX_ITEMS = 300
MAX_LEN = 20000

# Things that look like passwords, API keys or tokens are never stored
_SECRET_PATTERNS = [
    re.compile(r"^(sk-|sk_|ghp_|gho_|xox[bap]-|AKIA|AIza|AQ\.)\S{10,}$"),
    re.compile(r"^eyJ[\w-]+\.[\w-]+\.[\w-]+$"),  # JWT
    re.compile(r"^(?=\S*[a-z])(?=\S*[A-Z])(?=\S*\d)(?=\S*[^\w\s])\S{8,64}$"),  # password-like
]


def looks_secret(text: str) -> bool:
    t = text.strip()
    return any(p.match(t) for p in _SECRET_PATTERNS)


def record(text: str) -> None:
    text = (text or "").strip()
    if not text or len(text) > MAX_LEN or looks_secret(text):
        return
    last = storage.query("SELECT text FROM clipboard ORDER BY id DESC LIMIT 1")
    if last and last[0]["text"] == text:
        return
    storage.execute("INSERT INTO clipboard (text, copied_at) VALUES (?,?)", (text, time.time()))
    storage.execute(
        "DELETE FROM clipboard WHERE id NOT IN (SELECT id FROM clipboard ORDER BY id DESC LIMIT ?)", (MAX_ITEMS,)
    )


def _set_clipboard(text: str) -> None:
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardText(text, win32clipboard.CF_UNICODETEXT)
    finally:
        win32clipboard.CloseClipboard()


def _ago(ts: float) -> str:
    s = int(time.time() - ts)
    if s < 60:
        return f"{s}s ago"
    if s < 3600:
        return f"{s // 60} min ago"
    if s < 86400:
        return f"{s // 3600} h ago"
    return f"{s // 86400} d ago"


@tool(
    "clipboard_history",
    AGENT,
    "Show recently copied text (newest first), optionally filtered by words. Item 1 is the latest copy.",
    {
        "query": {"type": "string", "description": "Optional words to filter by"},
        "limit": {"type": "integer", "description": "default 10"},
    },
    logged=False,
)
def clipboard_history(query: str = "", limit: int = 10) -> ToolResult:
    rows = storage.query("SELECT id, text, copied_at FROM clipboard ORDER BY id DESC LIMIT ?", (MAX_ITEMS,))
    words = query.lower().split()
    items = [(i + 1, r) for i, r in enumerate(rows) if all(w in r["text"].lower() for w in words)][:limit]
    if not items:
        return ToolResult("Nothing matching in clipboard history.")
    return ToolResult("\n".join(
        f"{n}. ({_ago(r['copied_at'])}) {r['text'][:200]}{'...' if len(r['text']) > 200 else ''}"
        for n, r in items
    ))


@tool(
    "paste_from_history",
    AGENT,
    "Put a clipboard history item back on the clipboard and optionally paste it into the active window. "
    "item 1 = most recent copy, 2 = the one before, etc.",
    {
        "item": {"type": "integer"},
        "paste": {"type": "boolean", "description": "Also press Ctrl+V in the active window (default true)"},
    },
    ["item"],
)
def paste_from_history(item: int, paste: bool = True) -> ToolResult:
    rows = storage.query("SELECT text FROM clipboard ORDER BY id DESC LIMIT 1 OFFSET ?", (max(0, item - 1),))
    if not rows:
        return ToolResult(f"There's no item {item} in clipboard history.", ok=False)
    _set_clipboard(rows[0]["text"])
    if paste:
        time.sleep(0.15)
        keyboard.send("ctrl+v")
    return ToolResult("Pasted." if paste else "Copied to clipboard.")


@tool(
    "copy_text",
    AGENT,
    "Copy the given text to the clipboard (e.g. an answer, address or code the user wants to paste).",
    {"text": {"type": "string"}},
    ["text"],
)
def copy_text(text: str) -> ToolResult:
    _set_clipboard(text)
    return ToolResult("Copied to clipboard.")


@tool(
    "clear_clipboard_history",
    AGENT,
    "Delete all saved clipboard history.",
    level="ask",
    confirm=lambda a: "Delete all clipboard history?",
)
def clear_clipboard_history() -> ToolResult:
    storage.execute("DELETE FROM clipboard")
    return ToolResult("Clipboard history cleared.")
