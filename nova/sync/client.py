"""Connects this PC to NOVA Sync so the phone app can send it commands (SRS MD-2).

- sign_in()/register(): get an account token (stored in Credential Manager) and
  register this PC as a device
- SyncClient: keeps a WebSocket open, runs incoming commands through the
  assistant and sends the result back; confirmations for risky actions are
  asked on the phone that sent the command
"""

from __future__ import annotations

import json
import logging
import platform
import threading
import time
import uuid
from typing import Callable

import requests
from websockets.exceptions import ConnectionClosed, InvalidMessage, InvalidStatus
from websockets.sync.client import connect

from nova import secrets
from nova.config import Settings

log = logging.getLogger("nova.sync")


class SyncError(Exception):
    pass


def _api(settings: Settings, method: str, path: str, token: str | None = None, **kwargs):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.request(method, settings.sync_server_url.rstrip("/") + path, headers=headers,
                             timeout=10, **kwargs)
    except requests.RequestException as e:
        raise SyncError(f"Can't reach the sync server at {settings.sync_server_url}: {e}") from e
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail")
        except ValueError:
            detail = r.text[:200]
        raise SyncError(str(detail))
    return r.json() if r.content else None


def _register_device(settings: Settings, token: str) -> None:
    dev = _api(settings, "POST", "/devices", token,
               json={"name": platform.node() or "My PC", "platform": "windows"})
    settings.sync_device_id = dev["id"]
    settings.save()


def register(settings: Settings, email: str, name: str, password: str) -> str:
    data = _api(settings, "POST", "/auth/register", json={"email": email, "name": name, "password": password})
    secrets.set(secrets.SYNC_TOKEN, data["token"])
    _register_device(settings, data["token"])
    return data["name"]


def sign_in(settings: Settings, email: str, password: str) -> str:
    data = _api(settings, "POST", "/auth/login", json={"email": email, "password": password})
    secrets.set(secrets.SYNC_TOKEN, data["token"])
    _register_device(settings, data["token"])
    return data["name"]


GOOGLE_SIGNIN_SCOPES = [
    "openid",
    "https://www.googleapis.com/auth/userinfo.email",
    "https://www.googleapis.com/auth/userinfo.profile",
]


def sign_in_google(settings: Settings, id_token: str | None = None) -> str:
    """"Continue with Google": browser consent with the PC's Desktop OAuth client, then the server
    checks Google's ID token and signs in (or creates) the account with that Gmail address.
    id_token: reuse a token from the desktop login instead of asking again."""
    if id_token:
        data = _api(settings, "POST", "/auth/google", json={"id_token": id_token})
        secrets.set(secrets.SYNC_TOKEN, data["token"])
        _register_device(settings, data["token"])
        return data["name"]
    import os

    from google_auth_oauthlib.flow import InstalledAppFlow

    from nova.accounts.google_account import CLIENT_FILE

    if not CLIENT_FILE.exists():
        raise SyncError("Add your Google client file first (Accounts › Google › Import client file).")
    os.environ.setdefault("OAUTHLIB_RELAX_TOKEN_SCOPE", "1")  # Google may reorder/expand the scopes
    flow = InstalledAppFlow.from_client_secrets_file(str(CLIENT_FILE), GOOGLE_SIGNIN_SCOPES)
    try:
        creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=300,
                                      success_message="Nova is signed in with Google. You can close this tab.")
    except Exception as e:
        raise SyncError(f"Google sign-in was cancelled or failed ({e}).") from e
    token = getattr(creds, "id_token", None)
    if not token:
        raise SyncError("Google didn't return a sign-in token.")
    data = _api(settings, "POST", "/auth/google", json={"id_token": token})
    secrets.set(secrets.SYNC_TOKEN, data["token"])
    _register_device(settings, data["token"])
    return data["name"]


def sign_out(settings: Settings) -> None:
    token = secrets.get(secrets.SYNC_TOKEN)
    if token and settings.sync_device_id:
        try:
            _api(settings, "DELETE", f"/devices/{settings.sync_device_id}", token)
        except SyncError:
            pass
    secrets.delete(secrets.SYNC_TOKEN)
    settings.sync_device_id = ""
    settings.save()


def is_signed_in(settings: Settings) -> bool:
    return bool(secrets.get(secrets.SYNC_TOKEN) and settings.sync_device_id)


class SyncClient:
    def __init__(
        self,
        settings: Settings,
        on_command: Callable[[str, str, str], None],
        on_status: Callable[[str], None],
        on_audio: Callable[..., None] | None = None,
        on_phone_event: Callable[[dict], None] | None = None,
    ):
        """on_command(text, from_device, message_id) runs a typed phone command.
        on_audio(base64_audio, extension, from_device, message_id, wake) runs a spoken one; wake=True means
        hands-free audio that only counts if it starts with "Hey Nova"."""
        self.settings = settings
        self.on_command = on_command
        self.on_status = on_status
        self.on_audio = on_audio
        self.on_phone_event = on_phone_event
        self._pending: dict[str, tuple[threading.Event, list]] = {}
        self._ws = None
        self._send_lock = threading.Lock()
        self._running = False
        self._answers: dict[str, tuple[threading.Event, list]] = {}

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        threading.Thread(target=self._loop, name="sync", daemon=True).start()

    def stop(self) -> None:
        self._running = False
        if self._ws:
            try:
                self._ws.close()
            except Exception:
                pass

    @property
    def connected(self) -> bool:
        return self._ws is not None

    def send(self, payload: dict) -> bool:
        ws = self._ws
        if ws is None:
            return False
        try:
            with self._send_lock:
                ws.send(json.dumps(payload))
            return True
        except Exception:
            return False

    def send_result(self, to: str, message_id: str, text: str) -> None:
        self.send({"type": "result", "to": to, "id": message_id, "text": text})

    def send_transcript(self, to: str, message_id: str, text: str) -> None:
        """Tell the phone what the PC heard in its voice message."""
        self.send({"type": "event", "subtype": "transcript", "to": to, "id": message_id, "text": text})

    # ------------------------------------------------------------ phone actions

    def phones(self) -> list[dict]:
        token = secrets.get(secrets.SYNC_TOKEN)
        if not token:
            return []
        try:
            devices = _api(self.settings, "GET", "/devices", token)
        except SyncError:
            return []
        return [d for d in devices if d["platform"] == "android"]

    def request_phone(self, to: str, action: str, params: dict | None = None, timeout: float = 30) -> dict:
        """Ask the phone app to do something (ring, send SMS...). Returns its reply dict."""
        rid = uuid.uuid4().hex
        ev, box = threading.Event(), []
        self._pending[rid] = (ev, box)
        try:
            if not self.send({"type": "event", "to": to, "subtype": "phone_action", "id": rid,
                              "action": action, "params": params or {}}):
                return {"ok": False, "error": "The PC isn't connected to the sync server."}
            if not ev.wait(timeout):
                return {"ok": False, "error": "The phone didn't respond. Is the Nova app running on it?"}
            return box[0]
        finally:
            self._pending.pop(rid, None)

    def upload_file(self, path: str) -> dict:
        from pathlib import Path

        token = secrets.get(secrets.SYNC_TOKEN)
        p = Path(path)
        with open(p, "rb") as f:
            r = requests.post(self.settings.sync_server_url.rstrip("/") + "/files", params={"name": p.name},
                              data=f, headers={"Authorization": f"Bearer {token}"}, timeout=300)
        if r.status_code >= 400:
            raise SyncError(r.text[:200])
        return r.json()

    def download_file(self, file_id: str, dest_dir) -> str:
        from pathlib import Path

        token = secrets.get(secrets.SYNC_TOKEN)
        r = requests.get(self.settings.sync_server_url.rstrip("/") + f"/files/{file_id}",
                         headers={"Authorization": f"Bearer {token}"}, timeout=300, stream=True)
        if r.status_code >= 400:
            raise SyncError(r.text[:200])
        from urllib.parse import unquote

        name = "download"
        cd = r.headers.get("content-disposition", "")
        if "filename*=" in cd:  # RFC 5987, used for non-ASCII names
            name = unquote(cd.split("filename*=")[-1].split("''", 1)[-1].strip('"; '))
        elif "filename=" in cd:
            name = cd.split("filename=")[-1].split(";")[0].strip('" ')
        name = Path(name).name or "download"
        dest = Path(dest_dir)
        dest.mkdir(parents=True, exist_ok=True)
        target = dest / name
        n = 1
        while target.exists():
            target = dest / f"{Path(name).stem} ({n}){Path(name).suffix}"
            n += 1
        with open(target, "wb") as f:
            for chunk in r.iter_content(1 << 16):
                f.write(chunk)
        return str(target)

    def ask_phone(self, to: str, question: str, timeout: float = 90) -> bool:
        """Ask the phone that sent a command to confirm a risky action."""
        qid = uuid.uuid4().hex
        ev, box = threading.Event(), []
        self._answers[qid] = (ev, box)
        try:
            if not self.send({"type": "event", "to": to, "subtype": "confirm", "id": qid, "question": question}):
                return False
            ev.wait(timeout)
            return bool(box and box[0])
        finally:
            self._answers.pop(qid, None)

    # ----------------------------------------------------------------- loop

    def _loop(self) -> None:
        delay = 2.0
        wrong_server = False  # already logged
        while self._running:
            token = secrets.get(secrets.SYNC_TOKEN)
            device = self.settings.sync_device_id
            if not token or not device:
                self.on_status("not signed in")
                time.sleep(5)
                continue
            base = self.settings.sync_server_url.rstrip("/").replace("https://", "wss://").replace("http://", "ws://")
            try:
                with connect(f"{base}/ws?token={token}&device_id={device}", open_timeout=10,
                             ping_interval=25, max_size=16 * 1024 * 1024) as ws:  # room for voice clips
                    self._ws = ws
                    delay = 2.0
                    wrong_server = False
                    self.on_status("connected")
                    for raw in ws:
                        self._handle(json.loads(raw))
            except InvalidStatus as e:
                self.on_status(f"rejected ({e.response.status_code})")
            except InvalidMessage:
                self.on_status("offline")
                if not wrong_server:
                    log.warning("%s isn't answering as a Nova sync server (is another program using its port?)", base)
                    wrong_server = True
            except (OSError, ConnectionClosed, TimeoutError) as e:
                self.on_status("offline")
                log.info("sync connection lost: %s", e)
            except Exception:
                log.exception("sync loop error")
            finally:
                self._ws = None
            if self._running:
                time.sleep(delay)
                delay = min(delay * 2, 60)

    def _handle(self, msg: dict) -> None:
        kind = msg.get("type")
        if kind == "command" and msg.get("audio_b64") and self.on_audio:
            # wake: False, True (app's hands-free listener) or "kws" (phone's background listener)
            self.on_audio(msg["audio_b64"], msg.get("audio_ext", "m4a"), msg.get("from", ""), msg.get("id", ""),
                          msg.get("wake") or False)
        elif kind == "command" and msg.get("text"):
            self.on_command(msg["text"], msg.get("from", ""), msg.get("id", ""))
        elif kind == "event" and msg.get("subtype") == "phone_action_result":
            entry = self._pending.get(msg.get("id", ""))
            if entry:
                entry[1].append({"ok": bool(msg.get("ok")), "result": msg.get("result"), "error": msg.get("error")})
                entry[0].set()
        elif kind == "event" and msg.get("subtype") in ("notification", "file", "phone_status"):
            if self.on_phone_event:
                self.on_phone_event(msg)
        elif kind == "event" and msg.get("subtype") == "confirm_answer":
            entry = self._answers.get(msg.get("id", ""))
            if entry:
                entry[1].append(bool(msg.get("approved")))
                entry[0].set()
