"""Microsoft account linking via MSAL (SRS AC-2, AC-3, AC-4).

Needs the Application (client) ID of an Azure app registration with a
"Mobile and desktop applications" platform and redirect URI http://localhost.
Works with personal (outlook.com) and work/school accounts.
"""

from __future__ import annotations

import threading

import msal
import requests

from nova import secure_store

TOKEN_NAME = "microsoft_token_cache"
AUTHORITY = "https://login.microsoftonline.com/common"
SCOPES = ["User.Read", "Mail.ReadWrite", "Mail.Send", "Calendars.ReadWrite", "Files.Read", "Tasks.ReadWrite"]
GRAPH = "https://graph.microsoft.com/v1.0"

_lock = threading.Lock()


class NotLinked(Exception):
    pass


class GraphError(Exception):
    pass


def _client_id() -> str:
    from nova.config import current

    return current().ms_client_id.strip()


def _app(client_id: str | None = None) -> tuple[msal.PublicClientApplication, msal.SerializableTokenCache]:
    cache = msal.SerializableTokenCache()
    data = secure_store.load(TOKEN_NAME)
    if data and data.get("cache"):
        cache.deserialize(data["cache"])
    cid = client_id or (data or {}).get("client_id") or _client_id()
    if not cid:
        raise NotLinked("Add your Azure app's client ID in Nova Settings > Accounts first.")
    return msal.PublicClientApplication(cid, authority=AUTHORITY, token_cache=cache), cache


def _persist(cache: msal.SerializableTokenCache, client_id: str, username: str) -> None:
    secure_store.save(TOKEN_NAME, {"cache": cache.serialize(), "client_id": client_id, "username": username})


def is_linked() -> bool:
    return secure_store.exists(TOKEN_NAME)


def linked_email() -> str:
    return (secure_store.load(TOKEN_NAME) or {}).get("username", "")


def link(client_id: str) -> str:
    """Opens the browser for sign-in. Blocking; returns the account username."""
    app, cache = _app(client_id)
    result = app.acquire_token_interactive(SCOPES, prompt="select_account")
    if "access_token" not in result:
        raise GraphError(result.get("error_description") or result.get("error") or "Sign-in failed")
    username = (result.get("id_token_claims") or {}).get("preferred_username", "")
    _persist(cache, client_id, username)
    return username


def unlink() -> None:
    secure_store.delete(TOKEN_NAME)


def token() -> str:
    with _lock:
        data = secure_store.load(TOKEN_NAME)
        if not data:
            raise NotLinked("Microsoft account isn't linked. Open Nova Settings > Accounts to connect it.")
        app, cache = _app()
        accounts = app.get_accounts()
        result = app.acquire_token_silent(SCOPES, account=accounts[0]) if accounts else None
        if not result or "access_token" not in result:
            raise NotLinked("Your Microsoft sign-in expired. Reconnect it in Nova Settings > Accounts.")
        if cache.has_state_changed:
            _persist(cache, data["client_id"], data.get("username", ""))
        return result["access_token"]


def graph(method: str, path: str, headers: dict | None = None, **kwargs):
    """Call Microsoft Graph. Returns parsed JSON (or None for 202/204)."""
    h = {"Authorization": f"Bearer {token()}", **(headers or {})}
    r = requests.request(method, GRAPH + path, headers=h, timeout=20, **kwargs)
    if r.status_code >= 400:
        try:
            msg = r.json()["error"]["message"]
        except (ValueError, KeyError):
            msg = r.text[:200]
        raise GraphError(f"Microsoft Graph error {r.status_code}: {msg}")
    return r.json() if r.content else None
