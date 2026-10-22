"""Past conversations (Hermes-style cross-session recall).

Every request and reply is kept in table chat_log (full-text indexed by chat_fts), per Voice ID profile,
so Nova can answer "what did I ask about the bank last week?". Stays on this PC; 365-day retention.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import sqlite3
import time

from nova.core import storage
from nova.core.tools import ASK, ToolResult, tool

log = logging.getLogger("nova.history")

AGENT = "memory"
KEEP_DAYS = 365
MAX_TEXT = 4000
_STOP = {"the", "and", "for", "what", "did", "you", "about", "with", "that", "this", "was", "were", "have", "from",
         "ask", "asked", "tell", "said", "say", "when", "last", "week", "yesterday", "today", "kya", "tha", "maine"}


def record(who: str, text: str, source: str = "", profile: str = "owner") -> None:
    """who: "user" or "nova"."""
    text = (text or "").strip()
    if not text:
        return
    try:
        cur = storage.execute("INSERT INTO chat_log (at, profile, source, who, text) VALUES (?,?,?,?,?)",
                              (time.time(), profile, source, who, text[:MAX_TEXT]))
        try:
            storage.execute("INSERT INTO chat_fts (rowid, text) VALUES (?, ?)", (cur.lastrowid, text[:MAX_TEXT]))
        except sqlite3.OperationalError:
            pass  # no FTS5: search falls back to LIKE
    except Exception:
        log.exception("chat not recorded")


def prune(days: int = KEEP_DAYS) -> None:
    cutoff = time.time() - days * 86400
    old = storage.query("SELECT id, text FROM chat_log WHERE at < ?", (cutoff,))
    for r in old:
        try:
            storage.execute("INSERT INTO chat_fts (chat_fts, rowid, text) VALUES ('delete', ?, ?)", (r["id"], r["text"]))
        except sqlite3.OperationalError:
            pass
    storage.execute("DELETE FROM chat_log WHERE at < ?", (cutoff,))


def _words(query: str) -> list[str]:
    words = [w for w in re.findall(r"\w+", query.lower()) if len(w) > 2 and w not in _STOP]
    return words[:8]


def _day_range(day: str) -> tuple[float, float] | None:
    day = (day or "").strip().lower()
    if not day:
        return None
    today = dt.date.today()
    d = {"today": today, "yesterday": today - dt.timedelta(days=1)}.get(day)
    if d is None:
        try:
            d = dt.date.fromisoformat(day)
        except ValueError:
            return None
    start = dt.datetime.combine(d, dt.time()).timestamp()
    return start, start + 86400


def search(query: str = "", day: str = "", days: int = 0, profile: str = "owner", limit: int = 12) -> list[dict]:
    """Matching messages, newest first. day: 'today' | 'yesterday' | YYYY-MM-DD; days: only the last N days."""
    where, params = ["c.profile = ?"], [profile]
    span = _day_range(day)
    if span:
        where.append("c.at >= ? AND c.at < ?")
        params += list(span)
    elif days:
        where.append("c.at >= ?")
        params.append(time.time() - days * 86400)
    words = _words(query)
    rows = []
    if words:
        match = " OR ".join(f'"{w}"*' for w in words)
        try:
            rows = storage.query(
                f"SELECT c.* FROM chat_fts f JOIN chat_log c ON c.id = f.rowid WHERE chat_fts MATCH ? AND "
                f"{' AND '.join(where)} ORDER BY bm25(chat_fts), c.at DESC LIMIT ?", (match, *params, limit))
        except sqlite3.OperationalError:
            like = " OR ".join("LOWER(c.text) LIKE ?" for _ in words)
            rows = storage.query(f"SELECT c.* FROM chat_log c WHERE ({like}) AND {' AND '.join(where)} "
                                 f"ORDER BY c.at DESC LIMIT ?", (*(f"%{w}%" for w in words), *params, limit))
    elif span or days:
        rows = storage.query(f"SELECT c.* FROM chat_log c WHERE {' AND '.join(where)} ORDER BY c.at DESC LIMIT ?",
                             (*params, limit * 2))
    return [dict(r) for r in rows]


def _fmt(r: dict) -> str:
    when = time.strftime("%a %d %b %Y %H:%M", time.localtime(r["at"]))
    who = "User" if r["who"] == "user" else "Nova"
    text = r["text"] if len(r["text"]) < 400 else r["text"][:400] + "…"
    return f"[{when}] {who}{' (' + r['source'] + ')' if r['source'] else ''}: {text}"


@tool(
    "search_past_chats",
    AGENT,
    "Search the user's earlier conversations with you (all past days, not just this chat). Use for questions "
    "like 'what did I ask about the bank last week?', 'what did you tell me yesterday?', 'when did I mention "
    "Rahul?'. Give keywords and/or a day.",
    {
        "query": {"type": "string", "description": "Keywords to look for (names, topics). Empty = everything that day"},
        "day": {"type": "string", "description": "'today', 'yesterday' or YYYY-MM-DD (optional)"},
        "last_days": {"type": "integer", "description": "Only the last N days (optional)"},
    },
    logged=False,
)
def search_past_chats(query: str = "", day: str = "", last_days: int = 0) -> ToolResult:
    from nova.agents.memory import current_profile

    if not query.strip() and not day.strip() and not last_days:
        return ToolResult("Give some keywords or a day to search.", ok=False)
    rows = search(query, day, last_days, current_profile())
    if not rows:
        return ToolResult("Nothing found in past chats.")
    rows.sort(key=lambda r: r["at"])
    return ToolResult("\n".join(_fmt(r) for r in rows))


@tool(
    "clear_chat_history",
    AGENT,
    "Delete the saved history of past conversations (all of it, or only the last N days).",
    {"last_days": {"type": "integer", "description": "Only delete the last N days; omit to delete everything"}},
    level=ASK,
    confirm=lambda a: (f"Delete the last {a['last_days']} days of chat history?" if a.get("last_days")
                       else "Delete ALL saved chat history?"),
)
def clear_chat_history(last_days: int = 0) -> ToolResult:
    from nova.agents.memory import current_profile

    cutoff = time.time() - last_days * 86400 if last_days else 0
    rows = storage.query("SELECT id, text FROM chat_log WHERE profile = ? AND at >= ?", (current_profile(), cutoff))
    for r in rows:
        try:
            storage.execute("INSERT INTO chat_fts (chat_fts, rowid, text) VALUES ('delete', ?, ?)", (r["id"], r["text"]))
        except sqlite3.OperationalError:
            pass
    storage.execute("DELETE FROM chat_log WHERE profile = ? AND at >= ?", (current_profile(), cutoff))
    return ToolResult(f"Deleted {len(rows)} saved messages.")
