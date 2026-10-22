"""ChatGPT-style login page (/login) served by the in-app sync server.

Firebase Authentication does the actual sign-in (Google, Microsoft, email + password, phone OTP) in the
browser; the page hands Firebase's ID token to /auth/firebase and gets a Nova token back.
- Web page: the token goes to sessionStorage and the browser continues to ?next= (the dashboard).
- Desktop app: it opens /login?desktop=<nonce> in the browser and waits for that nonce to complete.
"""

from __future__ import annotations

import json
import re
import secrets as pysecrets
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

router = APIRouter()
PAGE = Path(__file__).with_name("login.html")
NONCE_TTL_S = 600

_config: dict = {}
_lock = threading.Lock()
_pending: dict[str, dict] = {}  # nonce -> {"created": t, "result": {...} | None}

# Fields of Firebase's web config (Project settings → Your apps → Web app → SDK setup → Config)
CONFIG_KEYS = ("apiKey", "authDomain", "projectId", "storageBucket", "messagingSenderId", "appId", "measurementId")


def parse_config(text: str) -> dict:
    """Accepts the JSON or the JavaScript snippet Firebase shows (const firebaseConfig = {...})."""
    out = {}
    for key in CONFIG_KEYS:
        m = re.search(rf'["\']?{key}["\']?\s*:\s*["\']([^"\']+)["\']', text)
        if m:
            out[key] = m.group(1).strip()
    if not out.get("apiKey") or not out.get("projectId"):
        raise ValueError("That doesn't look like a Firebase config (it needs apiKey and projectId).")
    out.setdefault("authDomain", f"{out['projectId']}.firebaseapp.com")
    return out


def configure(config: dict) -> None:
    """Called by the desktop app with settings.firebase_config."""
    import os

    _config.clear()
    _config.update(config or {})
    os.environ["NOVA_FIREBASE_PROJECT_ID"] = _config.get("projectId", "")


def begin_desktop_login() -> str:
    nonce = pysecrets.token_urlsafe(24)
    with _lock:
        now = time.time()
        for k in [k for k, v in _pending.items() if now - v["created"] > NONCE_TTL_S]:
            _pending.pop(k, None)
        _pending[nonce] = {"created": now, "result": None}
    return nonce


def desktop_result(nonce: str) -> dict | None:
    with _lock:
        entry = _pending.get(nonce)
        if entry and entry["result"]:
            _pending.pop(nonce, None)
            return entry["result"]
    return None


@router.get("/login", response_class=HTMLResponse, include_in_schema=False)
def page():
    html = PAGE.read_text(encoding="utf-8")
    public = {k: v for k, v in _config.items() if k in CONFIG_KEYS}  # Firebase web config is public by design
    inject = f"<script>window.NOVA_FIREBASE = {json.dumps(public) if public else 'null'};</script>\n"
    return html.replace('<script type="module">', inject + '<script type="module">', 1)


class DesktopDone(BaseModel):
    nonce: str
    token: str
    name: str = ""
    email: str = ""
    uid: str = ""  # Firebase user + refresh token: lets the PC answer the owner's website/phone (relay.py)
    refresh_token: str = ""


@router.post("/api/login/desktop", include_in_schema=False)
def desktop_done(body: DesktopDone, request: Request):
    # only the PC's own browser may finish the desktop app's login
    if request.client is None or request.client.host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Finish the desktop login on the PC itself.")
    with _lock:
        entry = _pending.get(body.nonce)
        if entry is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "This login link has expired. Start again in Nova.")
        entry["result"] = {"token": body.token, "name": body.name, "email": body.email, "uid": body.uid,
                           "refresh_token": body.refresh_token}
    return {"ok": True}
