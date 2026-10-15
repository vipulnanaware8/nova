"""Runs the NOVA Sync server inside the desktop app so the phone can reach this PC
over Wi-Fi without any cloud setup."""

from __future__ import annotations

import logging
import os
import socket
import sys
import threading
from pathlib import Path

from nova.config import APP_DIR

log = logging.getLogger("nova.sync.host")

PORT = 8765
SERVER_DIR = Path(__file__).resolve().parents[2] / "server"


def lan_ip() -> str:
    """Best guess at this PC's Wi-Fi/LAN address (no packets are sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def configure_google(web_client_id: str) -> None:
    """Tell the in-app sync server which Google OAuth clients may sign in: the Web client the phone
    uses, plus this PC's Desktop client (google_client_secret.json) for signing in on the PC."""
    import json

    os.environ["NOVA_GOOGLE_WEB_CLIENT_ID"] = web_client_id.strip()
    ids = []
    try:
        from nova.accounts.google_account import CLIENT_FILE

        ids.append(json.loads(CLIENT_FILE.read_text(encoding="utf-8"))["installed"]["client_id"])
    except (OSError, ValueError, KeyError):
        pass
    os.environ["NOVA_GOOGLE_CLIENT_IDS"] = ",".join(ids)


_thread: threading.Thread | None = None


def start() -> threading.Thread | None:
    """Start the in-app server once (safe to call again: the login screen starts it early)."""
    global _thread
    if _thread is not None and _thread.is_alive():
        return _thread
    try:
        import uvicorn
    except ImportError:
        log.warning("uvicorn not installed; sync server not started")
        return None
    APP_DIR.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("NOVA_SYNC_DB", str(APP_DIR / "nova_sync.db"))
    os.environ.setdefault("NOVA_SYNC_SECRET_FILE", str(APP_DIR / ".nova_sync_secret"))
    if str(SERVER_DIR) not in sys.path:
        sys.path.insert(0, str(SERVER_DIR))
    from nova_sync.main import app

    from nova.sync.dashboard import router as dashboard_router

    if not any(getattr(r, "path", "") == "/dashboard" for r in app.routes):
        from nova.sync.devapi import router as dev_router

        from nova.sync.login_page import router as login_router

        app.include_router(dashboard_router)  # web dashboard at /dashboard
        app.include_router(login_router)  # ChatGPT-style login page at /login (Firebase)
        app.include_router(dev_router)  # developer API at /api/v1 (off until enabled, needs the key)

    # log_config=None: use Nova's logging (uvicorn's own config needs a console, which pythonw lacks)
    config = uvicorn.Config(app, host="0.0.0.0", port=PORT, log_level="warning", log_config=None)
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None  # not on the main thread
    t = threading.Thread(target=server.run, name="sync-server", daemon=True)
    t.start()
    _thread = t
    log.info("Sync server on http://%s:%d", lan_ip(), PORT)
    return t
