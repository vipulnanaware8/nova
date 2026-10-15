"""Developer API (CE-14): your own scripts and apps can command Nova.

Served by the in-app sync server at /api/v1 (same port as the phone link, LAN only). Every call needs
the header  X-Nova-Key: <key>  - create the key in Settings → Developer API (stored in Windows
Credential Manager). Off until enabled. Python SDK: sdk/nova_sdk.py.
"""

from __future__ import annotations

import hmac
import secrets as pysecrets
from typing import Callable

from fastapi import APIRouter, Depends, Header, HTTPException, status
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1", tags=["developer"])

_handlers: dict[str, Callable] = {}
_enabled: Callable[[], bool] = lambda: False


def configure(enabled: Callable[[], bool], **handlers: Callable) -> None:
    """handlers: command(text, speak) -> str, speak(text), notify(text), history(limit) -> list, status() -> dict"""
    global _enabled
    _enabled = enabled
    _handlers.update(handlers)


def new_key() -> str:
    from nova import secrets

    key = "nova_" + pysecrets.token_urlsafe(24)
    secrets.set(secrets.DEV_API_KEY, key)
    return key


def current_key() -> str | None:
    from nova import secrets

    return secrets.get(secrets.DEV_API_KEY)


def require_key(x_nova_key: str = Header(default="")) -> None:
    if not _enabled():
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The developer API is off (Nova → Settings → Developer API).")
    key = current_key()
    if not key or not x_nova_key or not hmac.compare_digest(key, x_nova_key):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or wrong X-Nova-Key.")


def _call(name: str, *args):
    fn = _handlers.get(name)
    if fn is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Nova isn't ready yet.")
    return fn(*args)


class CommandIn(BaseModel):
    text: str = Field(min_length=1, max_length=4000)
    speak: bool = False


class TextIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/status", dependencies=[Depends(require_key)])
def get_status():
    return _call("status")


@router.post("/command", dependencies=[Depends(require_key)])
def command(body: CommandIn):
    """Run a request exactly as if the owner had typed it; returns Nova's reply."""
    return {"reply": _call("command", body.text, body.speak)}


@router.post("/speak", dependencies=[Depends(require_key)])
def speak(body: TextIn):
    _call("speak", body.text)
    return {"ok": True}


@router.post("/notify", dependencies=[Depends(require_key)])
def notify(body: TextIn):
    _call("notify", body.text)
    return {"ok": True}


@router.get("/history", dependencies=[Depends(require_key)])
def history(limit: int = 30):
    return {"messages": _call("history", max(1, min(limit, 200)))}


@router.get("/usage", dependencies=[Depends(require_key)])
def usage_summary():
    from nova.config import Settings
    from nova.core import usage

    return usage.summary(Settings.load())
