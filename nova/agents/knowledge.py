"""Knowledge graph (CE-16): memory as connected facts - people ↔ projects ↔ places ↔ dates.

"Rahul is my manager on Project Atlas, deadline 5 Nov" becomes
  Rahul -manager of-> me,  Rahul -works on-> Project Atlas,  Project Atlas -deadline-> 5 Nov.
When a message mentions a known name, its connections are added to the context automatically.
"""

from __future__ import annotations

import re
import time

from nova.core import storage
from nova.core.tools import ToolResult, tool

AGENT = "memory"
TYPES = ["person", "project", "place", "organization", "event", "date", "thing"]


def _entity(name: str, etype: str = "thing") -> int:
    name = name.strip()
    rows = storage.query("SELECT id, type FROM kg_entities WHERE name = ?", (name,))
    if rows:
        if etype != "thing" and rows[0]["type"] == "thing":
            storage.execute("UPDATE kg_entities SET type = ? WHERE id = ?", (etype, rows[0]["id"]))
        return rows[0]["id"]
    cur = storage.execute("INSERT INTO kg_entities (name, type, created_at) VALUES (?,?,?)",
                          (name, etype if etype in TYPES else "thing", time.time()))
    return cur.lastrowid


def add_fact(subject: str, relation: str, obj: str, subject_type: str = "thing", object_type: str = "thing",
             detail: str = "") -> int:
    s, o = _entity(subject, subject_type), _entity(obj, object_type)
    rel = relation.strip().lower()
    existing = storage.query("SELECT id FROM kg_facts WHERE subject_id = ? AND relation = ? AND object_id = ?",
                             (s, rel, o))
    if existing:
        if detail:
            storage.execute("UPDATE kg_facts SET detail = ? WHERE id = ?", (detail, existing[0]["id"]))
        return existing[0]["id"]
    cur = storage.execute("INSERT INTO kg_facts (subject_id, relation, object_id, detail, created_at) "
                          "VALUES (?,?,?,?,?)", (s, rel, o, detail.strip(), time.time()))
    return cur.lastrowid


def facts_about(name: str, hops: int = 2) -> list[str]:
    """Facts connected to an entity, up to `hops` links away."""
    start = storage.query("SELECT id FROM kg_entities WHERE name = ?", (name.strip(),))
    if not start:
        return []
    seen_entities = {start[0]["id"]}
    frontier = {start[0]["id"]}
    facts: dict[int, str] = {}
    for _ in range(hops):
        if not frontier:
            break
        marks = ",".join("?" * len(frontier))
        rows = storage.query(
            f"SELECT f.id, f.relation, f.detail, f.subject_id, f.object_id, s.name AS sname, o.name AS oname "
            f"FROM kg_facts f JOIN kg_entities s ON s.id = f.subject_id JOIN kg_entities o ON o.id = f.object_id "
            f"WHERE f.subject_id IN ({marks}) OR f.object_id IN ({marks})", tuple(frontier) * 2)
        nxt = set()
        for r in rows:
            facts[r["id"]] = f"{r['sname']} —{r['relation']}→ {r['oname']}" + (f" ({r['detail']})" if r["detail"] else "") \
                + f" [fact #{r['id']}]"
            for e in (r["subject_id"], r["object_id"]):
                if e not in seen_entities:
                    seen_entities.add(e)
                    nxt.add(e)
        frontier = nxt
    return list(facts.values())


def context_for(text: str, limit: int = 15) -> str:
    """Connections for names mentioned in a message (added to what the model sees)."""
    names = [r["name"] for r in storage.query("SELECT name FROM kg_entities")]
    low = text.lower()
    hits = [n for n in names if len(n) > 2 and re.search(r"(?<!\w)" + re.escape(n.lower()) + r"(?!\w)", low)]
    lines: list[str] = []
    for n in hits[:5]:
        for f in facts_about(n, hops=1):
            if f not in lines:
                lines.append(f)
    return ("Known connections:\n" + "\n".join(f"- {x}" for x in lines[:limit])) if lines else ""


def graph(limit: int = 300) -> dict:
    """Everything, for the dashboard."""
    ents = storage.query("SELECT id, name, type FROM kg_entities ORDER BY id LIMIT ?", (limit,))
    facts = storage.query("SELECT id, subject_id, relation, object_id, detail FROM kg_facts ORDER BY id LIMIT ?", (limit,))
    return {"entities": [dict(e) for e in ents], "facts": [dict(f) for f in facts]}


@tool(
    "kg_add",
    AGENT,
    "Save how people, projects, places, organizations, events and dates are connected, as a link "
    "'subject -relation-> object'. Use it whenever the user mentions such a relationship, e.g. "
    "('Rahul', 'is manager of', 'me'), ('Project Atlas', 'deadline', '5 Nov 2026'), ('Priya', 'lives in', 'Pune'). "
    "Use 'me' for the user.",
    {
        "subject": {"type": "string"},
        "relation": {"type": "string", "description": "short verb phrase, e.g. 'works on', 'sister of', 'deadline'"},
        "object": {"type": "string"},
        "subject_type": {"type": "string", "enum": TYPES},
        "object_type": {"type": "string", "enum": TYPES},
        "detail": {"type": "string", "description": "optional extra detail"},
    },
    ["subject", "relation", "object"],
    logged=False,
)
def kg_add(subject: str, relation: str, object: str, subject_type: str = "thing", object_type: str = "thing",
           detail: str = "") -> ToolResult:
    fid = add_fact(subject, relation, object, subject_type, object_type, detail)
    return ToolResult(f"Saved: {subject} —{relation}→ {object} (fact #{fid}).")


@tool(
    "kg_query",
    AGENT,
    "Look up everything connected to a person, project, place or date in the knowledge graph "
    "(two links deep), e.g. to answer 'who works with Rahul?' or 'what's due this week on Atlas?'.",
    {"name": {"type": "string"}},
    ["name"],
    logged=False,
)
def kg_query(name: str) -> ToolResult:
    facts = facts_about(name)
    if not facts:
        rows = storage.query("SELECT name FROM kg_entities WHERE name LIKE ? LIMIT 5", (f"%{name.strip()}%",))
        if rows:
            facts = [f for r in rows for f in facts_about(r["name"])]
    return ToolResult("\n".join(facts) if facts else f"Nothing known about {name} yet.")


@tool(
    "kg_forget",
    AGENT,
    "Delete one link from the knowledge graph by its fact number.",
    {"fact_id": {"type": "integer"}},
    ["fact_id"],
)
def kg_forget(fact_id: int) -> ToolResult:
    cur = storage.execute("DELETE FROM kg_facts WHERE id = ?", (int(fact_id),))
    return ToolResult("Forgotten." if cur.rowcount else f"There's no fact #{fact_id}.", ok=bool(cur.rowcount))
