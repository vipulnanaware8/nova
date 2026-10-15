"""Google account linking via OAuth 2.0 installed-app flow (SRS AC-1, AC-3, AC-4).

Needs an OAuth client JSON ("Desktop app") from Google Cloud Console, imported once in
Settings > Accounts. Scopes are the minimum for the Google agent's tools.
"""

from __future__ import annotations

import json
import shutil
import threading
from pathlib import Path

import requests

from nova import secure_store
from nova.config import APP_DIR

CLIENT_FILE = APP_DIR / "google_client_secret.json"
TOKEN_NAME = "google_token"
SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/gmail.modify",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/contacts.readonly",
]

_lock = threading.Lock()
_services: dict[tuple[str, str], object] = {}


class NotLinked(Exception):
    pass


def has_client_file() -> bool:
    return CLIENT_FILE.exists()


def import_client_file(path: str | Path) -> None:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "installed" not in data:
        raise ValueError("This isn't a Desktop-app OAuth client file (it needs an 'installed' section).")
    APP_DIR.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(path, CLIENT_FILE)


SIGNIN_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


def sign_in_identity() -> dict:
    """"Continue with Google" for the desktop login: browser consent (email + profile only).
    Returns {"email", "name", "id_token"}. Blocking."""
    import os

    from google_auth_oauthlib.flow import InstalledAppFlow

    if not has_client_file():
        raise NotLinked("Import your Google OAuth client file first.")
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), SIGNIN_SCOPES)
    creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=300,
                                  success_message="You're signed in to Nova. You can close this tab.")
    info = requests.get("https://openidconnect.googleapis.com/v1/userinfo",
                        headers={"Authorization": f"Bearer {creds.token}"}, timeout=15).json()
    if not info.get("email"):
        raise NotLinked("Google didn't share your email address.")
    return {"email": info["email"], "name": info.get("name") or info.get("given_name") or "",
            "id_token": getattr(creds, "id_token", None)}


def is_linked() -> bool:
    return secure_store.exists(TOKEN_NAME)


def linked_email() -> str:
    data = secure_store.load(TOKEN_NAME) or {}
    return data.get("_email", "")


def link() -> str:
    """Opens the browser for consent. Blocking; returns the account email."""
    from google_auth_oauthlib.flow import InstalledAppFlow

    if not has_client_file():
        raise NotLinked("Import your Google OAuth client file first.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), SCOPES)
    creds = flow.run_local_server(
        port=0, open_browser=True, prompt="consent",
        success_message="Nova is linked to your Google account. You can close this tab.",
    )
    email = ""
    try:
        info = requests.get("https://openidconnect.googleapis.com/v1/userinfo",
                            headers={"Authorization": f"Bearer {creds.token}"}, timeout=10).json()
        email = info.get("email", "")
    except requests.RequestException:
        pass
    _save(creds, email)
    return email


def unlink() -> None:
    data = secure_store.load(TOKEN_NAME) or {}
    token = data.get("refresh_token") or data.get("token")
    if token:
        try:
            requests.post("https://oauth2.googleapis.com/revoke", params={"token": token}, timeout=10)
        except requests.RequestException:
            pass
    secure_store.delete(TOKEN_NAME)
    _services.clear()


def _save(creds, email: str) -> None:
    data = json.loads(creds.to_json())
    data["_email"] = email
    secure_store.save(TOKEN_NAME, data)


def credentials():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    with _lock:
        data = secure_store.load(TOKEN_NAME)
        if not data:
            raise NotLinked("Google account isn't linked. Open Nova Settings > Accounts to connect it.")
        email = data.pop("_email", "")
        creds = Credentials.from_authorized_user_info(data, SCOPES)
        if not creds.valid:
            creds.refresh(Request())
            _save(creds, email)
        return creds


def service(name: str, version: str):
    from googleapiclient.discovery import build

    creds = credentials()
    key = (name, version)
    cached = _services.get(key)
    if cached is not None and cached[0] == creds.token:
        return cached[1]
    svc = build(name, version, credentials=creds, cache_discovery=False)
    _services[key] = (creds.token, svc)
    return svc
