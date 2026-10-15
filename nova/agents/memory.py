"""Memory Agent: remembers facts, preferences and contact nicknames (SRS 2.3, agent 8)."""

from __future__ import annotations

import contextvars
import time

from nova.core import storage
from nova.core.tools import ToolResult, tool

AGENT = "memory"
CATEGORIES = ["personal", "preference", "contact", "routine", "general"]

# Family profiles: each person's memories are kept apart ("owner", a member id, or "guest")
_profile: contextvars.ContextVar[str] = contextvars.ContextVar("nova_profile", default="owner")


def set_profile(profile: str) -> None:
    _profile.set(profile or "owner")


def current_profile() -> str:
    return _profile.get()


def context_block(limit: int = 60) -> str:
    """Saved memories, injected at the start of each conversation."""
    rows = storage.query("SELECT id, content, category FROM memories WHERE profile = ? ORDER BY id DESC LIMIT ?",
                         (current_profile(), limit))
    if not rows:
        return ""
    lines = [f"- [{r['category']}] {r['content']} (memory #{r['id']})" for r in reversed(rows)]
    return "Things you remember about the user:\n" + "\n".join(lines)


@tool(
    "remember",
    AGENT,
    "Save a fact about the user so you remember it in future conversations: personal details, "
    "preferences, routines, or who people are (e.g. 'Dad is Suresh, dad@example.com, +91...'). "
    "Use when the user says 'remember...' or shares a lasting preference.",
    {
        "content": {"type": "string", "description": "The fact, written as a standalone sentence"},
        "category": {"type": "string", "enum": CATEGORIES},
    },
    ["content", "category"],
)
def remember(content: str, category: str = "general") -> ToolResult:
    cur = storage.execute(
        "INSERT INTO memories (content, category, created_at, profile) VALUES (?,?,?,?)",
        (content.strip(), category if category in CATEGORIES else "general", time.time(), current_profile()),
    )
    return ToolResult(f"Remembered (memory #{cur.lastrowid}).", undo={"kind": "memory", "id": cur.lastrowid})


@tool(
    "recall",
    AGENT,
    "Search saved memories by keywords, e.g. a person's name or a topic.",
    {"query": {"type": "string"}},
    ["query"],
    logged=False,
)
def recall(query: str) -> ToolResult:
    words = [w for w in query.lower().split() if len(w) > 1] or [query.lower()]
    clause = " OR ".join("LOWER(content) LIKE ?" for _ in words)
    rows = storage.query(
        f"SELECT id, content, category FROM memories WHERE profile = ? AND ({clause}) ORDER BY id DESC LIMIT 20",
        (current_profile(), *(f"%{w}%" for w in words)),
    )
    if not rows:
        return ToolResult("Nothing saved about that.")
    return ToolResult("\n".join(f"#{r['id']} [{r['category']}] {r['content']}" for r in rows))


@tool(
    "forget",
    AGENT,
    "Delete a saved memory by its number.",
    {"memory_id": {"type": "integer"}},
    ["memory_id"],
)
def forget(memory_id: int) -> ToolResult:
    cur = storage.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
    return ToolResult("Forgotten." if cur.rowcount else f"No memory #{memory_id}.", ok=bool(cur.rowcount))


from nova.core.actionlog import register_undo  # noqa: E402


@register_undo("memory")
def _undo_memory(data) -> str:
    storage.execute("DELETE FROM memories WHERE id = ?", (data["id"],))
    return "Okay, I've forgotten that."
