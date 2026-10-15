"""Web dashboard (CE-15), served by the in-app sync server at http://<pc>:8765/dashboard.

Only the Nova account this PC is signed in with can use it (same login as the phone app).
Reachable from this PC and the home Wi-Fi.
"""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Depends, Header, HTTPException, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from nova.core import storage

router = APIRouter()
_command_handler: Callable[[str], str] | None = None
PAGE = Path(__file__).with_name("dashboard.html")


def set_command_handler(fn: Callable[[str], str]) -> None:
    global _command_handler
    _command_handler = fn


_history_provider: Callable[[int], list] = lambda n: []

# One-time sign-in codes for the web page on other devices (shown in the desktop app)
CODE_TTL_S = 300
MAX_CODE_TRIES = 5
_code: dict = {"value": "", "expires": 0.0, "tries": 0}


def new_login_code() -> str:
    """6-digit code, valid 5 minutes, single use, 5 wrong tries and it's gone."""
    import secrets as pysecrets

    _code.update(value=f"{pysecrets.randbelow(1_000_000):06d}", expires=time.time() + CODE_TTL_S, tries=0)
    return _code["value"]


def _check_code(code: str) -> bool:
    import hmac

    if not _code["value"] or time.time() > _code["expires"]:
        return False
    _code["tries"] += 1
    if _code["tries"] > MAX_CODE_TRIES:
        _code["value"] = ""
        return False
    ok = hmac.compare_digest(_code["value"], code.strip())
    if ok:
        _code["value"] = ""  # single use
    return ok


def set_history_provider(fn: Callable[[int], list]) -> None:
    """Recent conversation, so a chat started on the PC can be continued from the phone (device handoff)."""
    global _history_provider
    _history_provider = fn


def _pc_user() -> int | None:
    from nova import secrets
    from nova_sync import auth

    token = secrets.get(secrets.SYNC_TOKEN)
    return auth.decode_token(token) if token else None


def owner_only(authorization: str = Header(default="")) -> int:
    from nova_sync import auth

    user = auth.decode_token(authorization.removeprefix("Bearer ").strip()) if authorization else None
    pc_user = _pc_user()
    if pc_user is None:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "This PC isn't signed in to Nova Sync yet (Nova → Accounts → Phone link).")
    if user is None or user != pc_user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in with the account this PC uses.")
    return user


class CodeIn(BaseModel):
    code: str


@router.post("/api/dash/code")
def code_login(body: CodeIn):
    """Sign in to the web page with the code shown in the desktop app (no password)."""
    from nova_sync import auth

    pc_user = _pc_user()
    if pc_user is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This PC isn't signed in yet.")
    if not _check_code(body.code):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong or expired code. Get a new one in Nova on the PC.")
    from nova.config import Settings

    return {"token": auth.create_token(pc_user), "name": Settings.load().user_name or "you"}


@router.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
def page():
    return PAGE.read_text(encoding="utf-8")


@router.get("/api/dash/summary")
def summary(day: str = "", _user: int = Depends(owner_only)):
    from nova.agents.automations import all_automations, describe
    from nova.core.activity import day_summary

    d = day or dt.date.today().isoformat()
    s = day_summary(d)
    start = dt.datetime.combine(dt.date.fromisoformat(d), dt.time()).timestamp()
    try:
        actions = storage.query("SELECT ts, tool, input, result, ok FROM actions WHERE ts >= ? AND ts < ? "
                                "ORDER BY ts DESC LIMIT 50", (start, start + 86400))
    except Exception:
        actions = []
    reminders = storage.query("SELECT id, text, due_at, repeat, kind FROM reminders WHERE active = 1 "
                              "ORDER BY due_at LIMIT 20")
    return {
        "day": d,
        "active_minutes": s["active_minutes"],
        "apps": s["apps"][:10],
        "titles": s["titles"][:10],
        "actions": [{"time": time.strftime("%H:%M", time.localtime(a["ts"])), "tool": a["tool"],
                     "result": a["result"][:160], "ok": bool(a["ok"])} for a in actions],
        "reminders": [{"id": r["id"], "text": r["text"], "kind": r["kind"], "repeat": r["repeat"],
                       "when": time.strftime("%a %d %b %H:%M", time.localtime(r["due_at"]))} for r in reminders],
        "automations": [{"id": a["id"], "name": a["name"], "when": describe(a["trigger"]),
                         "instruction": a["instruction"], "enabled": bool(a["enabled"]),
                         "last_result": a["last_result"]} for a in all_automations()],
        "memories": [dict(r) for r in storage.query(
            "SELECT id, content, category FROM memories ORDER BY id DESC LIMIT 50")],
        "usage": _usage(),
        "knowledge": _knowledge(),
        "conversation": [{"who": m["who"], "text": m["text"][:600],
                          "time": time.strftime("%H:%M", time.localtime(m["at"]))} for m in _history_provider(20)],
    }


def _usage() -> dict:
    from nova.config import Settings
    from nova.core import usage

    try:
        return usage.summary(Settings.load())
    except Exception:
        return {}


def _knowledge() -> list[str]:
    try:
        rows = storage.query(
            "SELECT f.id, s.name AS s, f.relation, o.name AS o, f.detail FROM kg_facts f "
            "JOIN kg_entities s ON s.id = f.subject_id JOIN kg_entities o ON o.id = f.object_id ORDER BY f.id DESC LIMIT 40")
    except Exception:
        return []
    return [f"{r['s']} —{r['relation']}→ {r['o']}" + (f" ({r['detail']})" if r["detail"] else "") for r in rows]


class Toggle(BaseModel):
    enabled: bool


@router.post("/api/dash/automations/{automation_id}")
def toggle_automation(automation_id: int, body: Toggle, _user: int = Depends(owner_only)):
    from nova.agents.automations import set_automation_enabled

    res = set_automation_enabled(automation_id, body.enabled)
    if not res.ok:
        raise HTTPException(404, res.text)
    return {"ok": True}


@router.delete("/api/dash/memories/{memory_id}")
def delete_memory(memory_id: int, _user: int = Depends(owner_only)):
    storage.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
    return {"ok": True}


@router.delete("/api/dash/reminders/{reminder_id}")
def cancel_reminder(reminder_id: int, _user: int = Depends(owner_only)):
    storage.execute("UPDATE reminders SET active = 0 WHERE id = ?", (reminder_id,))
    return {"ok": True}


class Command(BaseModel):
    text: str


@router.post("/api/dash/command")
def command(body: Command, _user: int = Depends(owner_only)):
    if _command_handler is None:
        raise HTTPException(503, "Nova isn't ready.")
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "Empty command")
    return {"reply": _command_handler(text[:2000])}
