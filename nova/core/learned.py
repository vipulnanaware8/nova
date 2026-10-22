"""Self-made skills (Hermes-style learning loop).

After Nova finishes a multi-step request (two or more successful tool calls) it saves the steps as a
learned skill. When a similar request comes later, the steps that worked are handed to the model as a
hint, so it repeats the proven route instead of working it out again. Each new successful run of a
similar request refines the skill (latest working steps, more keywords, use count).
No extra AI calls: matching is keyword overlap.
"""

from __future__ import annotations

import json
import logging
import re
import time

from nova.core import storage
from nova.core.tools import ToolResult, tool

log = logging.getLogger("nova.learned")

AGENT = "memory"
MIN_STEPS = 2
MATCH_SCORE = 0.5
# Tools that are bookkeeping, not part of how a task gets done
IGNORED = {"remember", "recall", "forget", "search_past_chats", "clear_chat_history", "list_learned_skills",
           "forget_learned_skill", "undo_last_action", "list_recent_actions", "kg_add", "kg_query", "kg_forget"}
_STOP = {"the", "and", "for", "with", "that", "this", "please", "can", "you", "nova", "hey", "then", "also", "from",
         "into", "all", "my", "me", "kar", "karo", "do", "a", "an", "to", "of", "in", "on", "it", "is", "and",
         "aur", "ko", "ka", "ki", "ke", "hai", "mujhe", "mera", "meri", "now", "just", "want", "would", "like"}


def keywords(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-zऀ-ॿ]+", text.lower()) if len(w) > 2 and w not in _STOP}


def _short(value, limit: int = 120):
    if isinstance(value, str):
        return value if len(value) <= limit else value[:limit] + "…"
    if isinstance(value, dict):
        return {k: _short(v, limit) for k, v in list(value.items())[:12]}
    if isinstance(value, list):
        return [_short(v, limit) for v in value[:12]]
    return value


def clean_trace(trace: list[dict]) -> list[dict]:
    """trace: [{"name", "args", "ok"}] in order -> the successful, task-relevant steps."""
    return [{"tool": t["name"], "args": _short(t.get("args") or {})}
            for t in trace if t.get("ok") and t["name"] not in IGNORED]


def _score(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    common = len(a & b)
    return 0.0 if common < 2 and min(len(a), len(b)) > 1 else common / len(a | b)


def all_skills() -> list[dict]:
    rows = storage.query("SELECT * FROM learned_skills ORDER BY uses DESC, updated_at DESC")
    out = []
    for r in rows:
        d = dict(r)
        d["steps"] = json.loads(d["steps"])
        d["words"] = set(d["words"].split())
        out.append(d)
    return out


def best_match(text: str) -> dict | None:
    words = keywords(text)
    best, best_score = None, 0.0
    for s in all_skills():
        sc = _score(words, s["words"])
        if sc > best_score:
            best, best_score = s, sc
    return best if best_score >= MATCH_SCORE else None


def learn(request: str, trace: list[dict]) -> int | None:
    """Save or refine a skill from a finished request. Returns the skill id, or None if not worth keeping."""
    steps = clean_trace(trace)
    if len(steps) < MIN_STEPS or (trace and not trace[-1].get("ok")):
        return None
    words = keywords(request)
    if len(words) < 2:
        return None
    now = time.time()
    match = best_match(request)
    if match is None:  # same tools in the same order + some shared words also counts as the same skill
        seq = [s["tool"] for s in steps]
        match = next((s for s in all_skills() if [x["tool"] for x in s["steps"]] == seq
                      and len(words & s["words"]) >= 1), None)
    if match:
        storage.execute("UPDATE learned_skills SET steps = ?, words = ?, uses = uses + 1, updated_at = ? WHERE id = ?",
                        (json.dumps(steps), " ".join(sorted(match["words"] | words)), now, match["id"]))
        return match["id"]
    name = re.sub(r"\s+", " ", request).strip()[:60]
    cur = storage.execute(
        "INSERT INTO learned_skills (name, request, words, steps, uses, created_at, updated_at) VALUES (?,?,?,?,1,?,?)",
        (name, request[:500], " ".join(sorted(words)), json.dumps(steps), now, now))
    log.info("learned a new skill #%s: %s", cur.lastrowid, name)
    return cur.lastrowid


def hint_for(text: str) -> str:
    """Context block for a request that resembles a learned skill ('' if none)."""
    s = best_match(text)
    if not s:
        return ""
    lines = [f"{i}. {st['tool']}({json.dumps(st['args'], ensure_ascii=False)})" for i, st in enumerate(s["steps"], 1)]
    return (f"[learned skill #{s['id']} \"{s['name']}\", used {s['uses']}x] A similar request worked before with "
            f"these steps - reuse them, adapting the arguments to this request (skip any that don't fit):\n"
            + "\n".join(lines))


@tool(
    "list_learned_skills",
    AGENT,
    "List the skills you have learned by yourself from the user's multi-step requests.",
    logged=False,
)
def list_learned_skills() -> ToolResult:
    skills = all_skills()
    if not skills:
        return ToolResult("No learned skills yet. I learn one each time I finish a task that takes several steps.")
    return ToolResult("\n".join(f"#{s['id']} {s['name']} ({len(s['steps'])} steps, used {s['uses']}x): "
                                + " → ".join(st["tool"] for st in s["steps"]) for s in skills))


@tool(
    "forget_learned_skill",
    AGENT,
    "Delete a learned skill by its number (e.g. when it does the task the wrong way).",
    {"skill_id": {"type": "integer"}},
    ["skill_id"],
)
def forget_learned_skill(skill_id: int) -> ToolResult:
    cur = storage.execute("DELETE FROM learned_skills WHERE id = ?", (skill_id,))
    return ToolResult("Forgotten that skill." if cur.rowcount else f"No learned skill #{skill_id}.", ok=bool(cur.rowcount))
