"""One brain everywhere: the website and the phone app send requests to Nova on this PC through Firebase.

Firebase Realtime Database (rules: each signed-in user can only read/write nova/<their uid>) is the mailbox:
  nova/<uid>/pc            {"online": true, "at": <server time>, "name": ...}   heartbeat every 30 s
  nova/<uid>/inbox/<id>    {"text", "from": "web"|"phone", "at"}               a request -> the PC runs it
  nova/<uid>/outbox/<id>   {"text", "at"} / {"status": "..."}                  the reply (and progress)
  nova/<uid>/confirm/<id>  {"question"} -> the client writes {"answer": true|false}
No port on the PC is opened. The PC signs in as the owner with the Firebase refresh token it got when the owner
linked it (Accounts › Use Nova everywhere), kept in Windows Credential Manager.
"""

from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from typing import Callable

import requests

from nova import secrets

log = logging.getLogger("nova.relay")

DB = "https://nova-assistant-1014430-default-rtdb.asia-southeast1.firebasedatabase.app"
REFRESH_NAME = "firebase_refresh_token"
HEARTBEAT_S = 30


class RelayError(Exception):
    pass


ACTIVE: "Relay | None" = None  # the app's relay, for the phone_action tool (nova/agents/phone_hands.py)


class Relay:
    def __init__(self, settings, on_request: Callable[[str, str, str], None],
                 on_status: Callable[[str], None] = lambda s: None, session=None):
        """on_request(msg_id, text, origin) runs a request from the website ("web") or the phone app ("phone")."""
        self.settings = settings
        self.on_request = on_request
        self.on_status = on_status
        self.http = session or requests.Session()
        self._id_token = ""
        self._expires = 0.0
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._seen: set[str] = set()
        self.connected = False

    # ---------------------------------------------------------------- auth
    @property
    def linked(self) -> bool:
        return bool(secrets.get(REFRESH_NAME) and self.settings.firebase_uid and self._api_key())

    def _api_key(self) -> str:
        return (self.settings.firebase_config or {}).get("apiKey", "")

    def link(self, uid: str, email: str, refresh_token: str) -> None:
        secrets.set(REFRESH_NAME, refresh_token)
        self.settings.firebase_uid = uid
        self.settings.firebase_email = email
        self.settings.save()

    def unlink(self) -> None:
        self.stop()
        secrets.delete(REFRESH_NAME)
        self.settings.firebase_uid = ""
        self.settings.firebase_email = ""
        self.settings.save()

    def token(self) -> str:
        if self._id_token and time.time() < self._expires - 120:
            return self._id_token
        r = self.http.post(f"https://securetoken.googleapis.com/v1/token?key={self._api_key()}", timeout=30,
                           data={"grant_type": "refresh_token", "refresh_token": secrets.get(REFRESH_NAME) or ""})
        data = r.json()
        if r.status_code != 200:
            raise RelayError(data.get("error", {}).get("message", f"HTTP {r.status_code}"))
        if data.get("user_id") != self.settings.firebase_uid:
            raise RelayError("the saved sign-in belongs to another account")
        self._id_token, self._expires = data["id_token"], time.time() + int(data.get("expires_in", 3600))
        if data.get("refresh_token") and data["refresh_token"] != secrets.get(REFRESH_NAME):
            secrets.set(REFRESH_NAME, data["refresh_token"])
        return self._id_token

    # ------------------------------------------------------------- database
    def _url(self, path: str) -> str:
        return f"{DB}/nova/{self.settings.firebase_uid}/{path}.json"

    def put(self, path: str, value) -> None:
        r = self.http.put(self._url(path), params={"auth": self.token()}, data=json.dumps(value), timeout=20)
        if r.status_code >= 400:
            raise RelayError(f"write {path}: HTTP {r.status_code}")

    def get(self, path: str):
        r = self.http.get(self._url(path), params={"auth": self.token()}, timeout=20)
        if r.status_code >= 400:
            raise RelayError(f"read {path}: HTTP {r.status_code}")
        return r.json()

    def delete(self, path: str) -> None:
        self.http.delete(self._url(path), params={"auth": self.token()}, timeout=20)

    # ------------------------------------------------------------ lifecycle
    def start(self) -> bool:
        if not self.linked or self._threads:
            return False
        self._stop.clear()
        for fn, name in ((self._heartbeat, "relay-heartbeat"), (self._listen, "relay-listen")):
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)
        return True

    def stop(self) -> None:
        self._stop.set()
        self._threads = []
        try:
            if self.linked:
                self.put("pc", {"online": False, "at": {".sv": "timestamp"}})
        except Exception:
            pass
        self.connected = False

    def status_text(self) -> str:
        if not self.linked:
            return "Not linked: your phone app and the website use their own basic brain."
        return (f"Linked to {self.settings.firebase_email or 'your account'}: the phone app and website use Nova on this "
                f"PC{' (connected)' if self.connected else ' (connecting…)'}.")

    def _heartbeat(self) -> None:
        while not self._stop.is_set():
            try:
                self.put("pc", {"online": True, "at": {".sv": "timestamp"}, "name": self.settings.assistant_name})
            except Exception as e:
                log.info("relay heartbeat failed: %s", e)
            self._stop.wait(HEARTBEAT_S)

    def _listen(self) -> None:
        """Server-sent events on nova/<uid>/inbox; reconnect on token expiry or network errors."""
        backoff = 3
        while not self._stop.is_set():
            try:
                with self.http.get(self._url("inbox"), params={"auth": self.token()}, stream=True, timeout=(15, 90),
                                   headers={"Accept": "text/event-stream"}) as r:
                    if r.status_code != 200:
                        raise RelayError(f"listen: HTTP {r.status_code}")
                    self.connected = True
                    self.on_status(self.status_text())
                    backoff = 3
                    event = None
                    # chunk_size=1: the default 512-byte buffer holds Firebase's small events back indefinitely
                    for line in r.iter_lines(chunk_size=1, decode_unicode=True):
                        if self._stop.is_set():
                            return
                        if line.startswith("event:"):
                            event = line[6:].strip()
                        elif line.startswith("data:") and event in ("put", "patch"):
                            self._on_event(json.loads(line[5:].strip()))
                        elif line.startswith("data:") and event in ("auth_revoked", "cancel"):
                            self._id_token = ""
                            break
            except Exception as e:
                log.info("relay listen: %s", e)
            self.connected = False
            self._stop.wait(backoff)
            backoff = min(backoff * 2, 60)

    def _on_event(self, ev: dict) -> None:
        path, data = ev.get("path", "/"), ev.get("data")
        if data is None:
            return
        items = data.items() if path == "/" else [(path.strip("/").split("/")[0], data)]
        for msg_id, msg in items:
            if not isinstance(msg, dict) or msg_id in self._seen or not msg.get("text"):
                continue
            self._seen.add(msg_id)
            if time.time() * 1000 - float(msg.get("at", 0)) > 10 * 60_000:
                self.delete(f"inbox/{msg_id}")  # stale: sent while the PC was off
                continue
            origin = msg.get("from") if msg.get("from") in ("web", "phone") else "web"
            try:
                self.put(f"outbox/{msg_id}", {"status": "Nova on your PC is working on it…", "at": {".sv": "timestamp"}})
            except Exception:
                pass
            self.on_request(msg_id, str(msg["text"])[:8000], origin)

    # ------------------------------------------------------------- replies
    def reply(self, msg_id: str, text: str, agents: list[str] | None = None) -> None:
        """agents: which of Nova's agents did the work (shown under the answer on the website/phone)."""
        try:
            self.put(f"outbox/{msg_id}", {"text": text or "Stopped.", "agents": agents or [],
                                          "at": {".sv": "timestamp"}})
            self.delete(f"inbox/{msg_id}")
        except Exception as e:
            log.warning("relay reply failed: %s", e)

    def progress(self, msg_id: str, status: str) -> None:
        try:
            self.put(f"outbox/{msg_id}/status", status)
        except Exception:
            pass

    def phone_command(self, action: str, args: dict, timeout: float = 45) -> str:
        """Run an action on the owner's phone (torch, alarm, WhatsApp...). The phone app executes commands in
        nova/<uid>/phone/<id> while it is waiting for an answer from this PC (or while the app is open)."""
        cmd_id = f"c{uuid.uuid4().hex[:16]}"  # unique even for two commands in the same millisecond
        self.put(f"phone/{cmd_id}", {"action": action, "args": args or {}, "at": {".sv": "timestamp"}})
        deadline = time.time() + timeout
        try:
            while time.time() < deadline and not self._stop.is_set():
                result = self.get(f"phone/{cmd_id}/result")
                if isinstance(result, str):
                    return result
                time.sleep(1)
        finally:
            self.delete(f"phone/{cmd_id}")
        return "The phone didn't respond. Open the Nova app on the phone (and check it has internet), then try again."

    def ask(self, msg_id: str, question: str, timeout: float = 120) -> bool:
        """Allow/Deny on the website or phone; no answer = deny."""
        try:
            self.put(f"confirm/{msg_id}", {"question": question, "at": {".sv": "timestamp"}})
            deadline = time.time() + timeout
            while time.time() < deadline and not self._stop.is_set():
                ans = self.get(f"confirm/{msg_id}/answer")
                if isinstance(ans, bool):
                    self.delete(f"confirm/{msg_id}")
                    return ans
                time.sleep(1)
            self.delete(f"confirm/{msg_id}")
        except Exception as e:
            log.warning("relay confirm failed: %s", e)
        return False
