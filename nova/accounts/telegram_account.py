"""Telegram as the user (Telethon), so Nova can message any of the user's contacts.

Needs an API ID and hash from https://my.telegram.org (free). Login is phone
number -> code sent by Telegram -> optional 2-step password. The session is
stored encrypted with Windows DPAPI.
"""

from __future__ import annotations

import asyncio
import threading

from nova import secure_store

SESSION_NAME = "telegram_session"

_loop: asyncio.AbstractEventLoop | None = None
_client = None
_lock = threading.Lock()
_pending: dict = {}  # login in progress: {"phone", "hash", "api_id", "api_hash"}


class NotLinked(Exception):
    pass


def _ensure_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _lock:
        if _loop is None:
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, name="telegram", daemon=True).start()
        return _loop


def run(coro, timeout: float = 60):
    """Run a coroutine on Telethon's event loop from any thread."""
    return asyncio.run_coroutine_threadsafe(coro, _ensure_loop()).result(timeout)


def is_linked() -> bool:
    return secure_store.exists(SESSION_NAME)


def linked_name() -> str:
    return (secure_store.load(SESSION_NAME) or {}).get("name", "")


def _new_client(api_id: int, api_hash: str, session: str = ""):
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    return TelegramClient(StringSession(session), api_id, api_hash, loop=_ensure_loop(),
                          device_model="Nova Assistant", app_version="Nova")


def send_code(api_id: int, api_hash: str, phone: str) -> None:
    async def go():
        client = _new_client(api_id, api_hash)
        await client.connect()
        sent = await client.send_code_request(phone)
        _pending.update(client=client, phone=phone, hash=sent.phone_code_hash, api_id=api_id, api_hash=api_hash)
    run(go())


def verify(code: str, password: str = "") -> str:
    """Finish login. Returns the account's display name."""
    from telethon.errors import SessionPasswordNeededError

    if not _pending:
        raise NotLinked("Request a login code first.")

    async def go():
        client = _pending["client"]
        try:
            await client.sign_in(_pending["phone"], code, phone_code_hash=_pending["hash"])
        except SessionPasswordNeededError:
            if not password:
                raise NotLinked("This account has 2-step verification. Enter your Telegram password too.")
            await client.sign_in(password=password)
        me = await client.get_me()
        name = " ".join(x for x in (me.first_name, me.last_name) if x) or me.username or "Telegram"
        secure_store.save(SESSION_NAME, {"session": client.session.save(), "api_id": _pending["api_id"],
                                         "api_hash": _pending["api_hash"], "name": name})
        global _client
        _client = client
        return name
    name = run(go())
    _pending.clear()
    return name


def unlink() -> None:
    global _client
    if _client is not None:
        try:
            run(_client.log_out(), timeout=15)
        except Exception:
            pass
        _client = None
    secure_store.delete(SESSION_NAME)


def client():
    """Connected client for the linked account (reconnects as needed)."""
    global _client
    data = secure_store.load(SESSION_NAME)
    if not data:
        raise NotLinked("Telegram isn't linked. Open Nova Settings > Accounts to connect it.")
    if _client is None:
        _client = _new_client(int(data["api_id"]), data["api_hash"], data["session"])

    async def connect():
        if not _client.is_connected():
            await _client.connect()
        if not await _client.is_user_authorized():
            raise NotLinked("Telegram sign-in expired. Reconnect it in Settings > Accounts.")
    run(connect())
    return _client
