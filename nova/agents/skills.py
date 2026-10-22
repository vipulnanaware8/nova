"""Skill marketplace (CE-12): share and install skills as .nova files, plus a built-in starter catalog.

A skill bundles automations (trigger + instruction) and taught tasks (teach-by-demo recordings).
Imported automations arrive switched OFF so nothing runs until the owner has looked at them.
Also: usage_report (CE-9 cost dashboard by voice).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from nova.core import storage
from nova.core.tools import ToolResult, tool

AGENT = "skills"
FORMAT = "nova-skill"

CATALOG: list[dict] = [
    {
        "name": "Morning briefing",
        "description": "Every weekday at 8:00: weather, today's meetings and important email, spoken.",
        "automations": [{"name": "Morning briefing", "trigger": {"type": "schedule", "time": "08:00", "days": ["mon", "tue", "wed", "thu", "fri"]},
                         "instruction": "Give me a short spoken morning briefing: today's weather, my meetings today and any important unread email.",
                         "speak": True}],
    },
    {
        "name": "Focus mode",
        "description": "When VS Code opens: mute notifications' sound and play focus music.",
        "automations": [{"name": "Focus mode", "trigger": {"type": "app_opened", "app": "code"},
                         "instruction": "Set volume to 25 and play lo-fi focus music on YouTube.", "speak": False}],
    },
    {
        "name": "Headphones → music",
        "description": "When headphones connect: resume music.",
        "automations": [{"name": "Headphones music", "trigger": {"type": "audio_device", "device": "headphones"},
                         "instruction": "Resume my music.", "speak": False}],
    },
    {
        "name": "Low battery saver",
        "description": "Battery under 20%: lower brightness and warn me.",
        "automations": [{"name": "Battery saver", "trigger": {"type": "battery_below", "percent": 20},
                         "instruction": "Set brightness to 30 and tell me the battery is low.", "speak": True}],
    },
    {
        "name": "Friday backup",
        "description": "Fridays at 18:00: copy Documents to OneDrive.",
        "automations": [{"name": "Friday backup", "trigger": {"type": "schedule", "time": "18:00", "days": ["fri"]},
                         "instruction": "Back up my Documents folder to OneDrive and tell me when it's done.", "speak": True}],
    },
    {
        "name": "Evening wind-down",
        "description": "Every day at 22:30: remind me to sleep and summarise tomorrow.",
        "automations": [{"name": "Wind-down", "trigger": {"type": "schedule", "time": "22:30"},
                         "instruction": "Tell me it's time to wind down and summarise tomorrow's calendar in two sentences.", "speak": True}],
    },
]


def export_skill(path: str | Path, name: str, description: str = "", automation_ids: list[int] | None = None,
                 demo_names: list[str] | None = None) -> dict:
    """Write automations and taught tasks into a .nova file. None = all of them."""
    autos = storage.query("SELECT id, name, trigger, instruction, speak, deliver FROM automations ORDER BY id")
    if automation_ids is not None:
        autos = [a for a in autos if a["id"] in set(automation_ids)]
    demos = storage.query("SELECT name, events, duration FROM demos ORDER BY name")
    if demo_names is not None:
        demos = [d for d in demos if d["name"] in set(demo_names)]
    bundle = {
        "format": FORMAT, "version": 1, "name": name, "description": description, "created": time.time(),
        "automations": [{"name": a["name"], "trigger": json.loads(a["trigger"]), "instruction": a["instruction"],
                         "speak": bool(a["speak"]), "deliver": a["deliver"]} for a in autos],
        "demos": [{"name": d["name"], "events": json.loads(d["events"]), "duration": d["duration"]} for d in demos],
    }
    Path(path).write_text(json.dumps(bundle, indent=1), encoding="utf-8")
    return bundle


def read_skill(path: str | Path) -> dict:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("format") != FORMAT:
        raise ValueError("This isn't a Nova skill file.")
    return data


def install(bundle: dict, enabled: bool = False) -> str:
    """Add a skill's automations (off by default) and taught tasks."""
    from nova.agents.automations import validate

    added, skipped = [], []
    for a in bundle.get("automations", []):
        trigger = a.get("trigger") or {}
        if not a.get("name") or not a.get("instruction") or validate(trigger):
            skipped.append(a.get("name") or "?")
            continue
        storage.execute(
            "INSERT INTO automations (name, trigger, instruction, speak, deliver, enabled, created_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (a["name"][:80], json.dumps(trigger), a["instruction"][:2000], int(bool(a.get("speak"))),
             a.get("deliver") if a.get("deliver") in ("pc", "telegram", "whatsapp") else "pc", int(enabled), time.time()),
        )
        added.append(a["name"])
    for d in bundle.get("demos", []):
        if not d.get("name") or not isinstance(d.get("events"), list):
            continue
        name = d["name"]
        if storage.query("SELECT 1 FROM demos WHERE name = ?", (name,)):
            name = f"{name} (imported)"
        storage.execute("INSERT INTO demos (name, events, duration, created_at) VALUES (?,?,?,?)",
                        (name, json.dumps(d["events"]), float(d.get("duration", 0)), time.time()))
        added.append(f"taught task '{name}'")
    msg = f"Installed {bundle.get('name', 'skill')}: " + (", ".join(added) if added else "nothing")
    if skipped:
        msg += f" (skipped invalid: {', '.join(skipped)})"
    if bundle.get("automations") and not enabled:
        msg += ". Automations are off until you switch them on in the Automations tab."
    return msg


def install_from_catalog(name: str, enabled: bool = True) -> str:
    for s in CATALOG:
        if s["name"].lower() == name.strip().lower():
            return install(s, enabled=enabled)
    raise KeyError(name)


@tool(
    "list_skills",
    AGENT,
    "List the starter skills that can be installed (ready-made automations like a morning briefing).",
    logged=False,
)
def list_skills() -> ToolResult:
    return ToolResult("\n".join(f"- {s['name']}: {s['description']}" for s in CATALOG))


@tool(
    "install_skill",
    AGENT,
    "Install a starter skill from the catalog by name (see list_skills).",
    {"name": {"type": "string"}},
    ["name"],
)
def install_skill(name: str) -> ToolResult:
    try:
        return ToolResult(install_from_catalog(name))
    except KeyError:
        return ToolResult(f"There's no starter skill called {name}.", ok=False)


@tool(
    "usage_report",
    AGENT,
    "How much the AI models cost this month (estimated, in rupees), per model, and the monthly cap.",
    logged=False,
)
def usage_report() -> ToolResult:
    from nova.config import Settings
    from nova.core import usage

    s = usage.summary(Settings.load())
    lines = [f"{s['month']}: about ₹{s['cost_inr']:.2f}" + (f" of your ₹{s['cap_inr']:.0f} cap" if s["cap_inr"] else " (no cap)")]
    lines += [f"- {m['model']}: {m['calls']} calls, {m['tokens']} tokens, ₹{m['cost_inr']:.2f}" for m in s["models"]]
    return ToolResult("\n".join(lines))
