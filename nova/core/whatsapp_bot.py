"""WhatsApp: chat with Nova like a contact, through Meta's official WhatsApp Business Cloud API.

Meta delivers messages to a webhook, so Nova runs a tiny separate server (127.0.0.1:8766) that ONLY serves
/whatsapp/webhook, and a Cloudflare quick tunnel (cloudflared, free, no account) gives it a public https address.
The address changes on every start, so Nova re-registers it with Meta itself (Graph API, app id|app secret).
Every POST must carry Meta's HMAC signature (app secret) and only the owner's own number is answered.
Same interface as the Telegram bot: send / send_owner / ask (Allow-Deny buttons) / send_file.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import random
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable

import requests
from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response

from nova import secrets
from nova.config import APP_DIR

log = logging.getLogger("nova.whatsapp")

GRAPH = "https://graph.facebook.com/v21.0"
TOKEN_NAME = "whatsapp_token"
SECRET_NAME = "whatsapp_app_secret"
PORT = 8766
MAX_MSG = 4000
BIN = APP_DIR / "bin" / "cloudflared.exe"
CLOUDFLARED_URL = "https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe"
FILES_DIR = APP_DIR / "whatsapp"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class WhatsAppError(Exception):
    pass


# the tunnel's own address; cloudflared's error lines also mention https://api.trycloudflare.com (not ours)
RETRY_S = 60  # a failed start (no internet yet) is retried this often
TUNNEL_URL = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com")


def digits(number: str) -> str:
    d = re.sub(r"\D", "", number or "")
    return "91" + d if len(d) == 10 else d  # a 10-digit Indian mobile number without the country code


def signature_ok(body: bytes, header: str, app_secret: str) -> bool:
    if not app_secret or not header.startswith("sha256="):
        return False
    want = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header.removeprefix("sha256="))


class WhatsAppBot:
    def __init__(self, settings, on_message: Callable[[str, str, list[str], bool], None],
                 on_status: Callable[[str], None] = lambda s: None, session=None):
        """on_message(wa_id, text, attachment_paths, is_voice) runs a command from the owner."""
        self.settings = settings
        self.on_message = on_message
        self.on_status = on_status
        self.http = session or requests.Session()
        self.public_url = ""
        self._server = None
        self._tunnel: subprocess.Popen | None = None
        self._asks: dict[str, dict] = {}
        self._lock = threading.Lock()
        self._seen: set[str] = set()  # Meta may deliver a message twice
        self._stopping = False

    # ---------------------------------------------------------------- config
    @property
    def token(self) -> str:
        return secrets.get(TOKEN_NAME) or ""

    @property
    def app_secret(self) -> str:
        return secrets.get(SECRET_NAME) or ""

    @property
    def configured(self) -> bool:
        s = self.settings
        return bool(self.token and self.app_secret and s.whatsapp_phone_number_id and s.whatsapp_app_id
                    and s.whatsapp_owner)

    def status_text(self) -> str:
        if not self.configured:
            return "Not connected"
        if not self.public_url:
            return "Starting… (opening a secure tunnel for Meta)"
        return (f"Connected: message Nova's WhatsApp number from {self.settings.whatsapp_owner}. "
                "Only that number is answered.")

    # ------------------------------------------------------------- Graph API
    def call(self, method: str, path: str, **kw) -> dict:
        kw.setdefault("timeout", 30)
        try:
            r = self.http.request(method, f"{GRAPH}/{path}", headers={"Authorization": f"Bearer {self.token}"}, **kw)
        except requests.RequestException as e:
            raise WhatsAppError(f"network: {e}") from e
        try:
            data = r.json()
        except ValueError:
            raise WhatsAppError(f"HTTP {r.status_code}") from None
        if r.status_code >= 400 or "error" in data:
            err = data.get("error", {})
            raise WhatsAppError(f"{err.get('message', r.status_code)} (code {err.get('code', '?')})")
        return data

    def check(self) -> str:
        """Validate the settings + token; returns the business phone number's display number."""
        info = self.call("GET", f"{self.settings.whatsapp_phone_number_id}",
                         params={"fields": "display_phone_number,verified_name"})
        return info.get("display_phone_number", "")

    def register_webhook(self, url: str) -> None:
        """Point Meta's webhook at this run's tunnel address (it changes on every start)."""
        s = self.settings
        r = self.http.post(f"{GRAPH}/{s.whatsapp_app_id}/subscriptions", timeout=30, data={
            "object": "whatsapp_business_account", "callback_url": url, "fields": "messages",
            "verify_token": s.whatsapp_verify_token, "access_token": f"{s.whatsapp_app_id}|{self.app_secret}"})
        if r.status_code >= 400:
            raise WhatsAppError(f"webhook registration failed: {r.text[:200]}")

    # ------------------------------------------------------------- lifecycle
    def start(self) -> bool:
        if not self.configured:
            return False
        if not self.settings.whatsapp_verify_token:
            self.settings.whatsapp_verify_token = f"{random.SystemRandom().getrandbits(96):x}"
            self.settings.save()
        threading.Thread(target=self._start, name="whatsapp", daemon=True).start()
        return True

    def _public_ready(self, url: str, timeout: float = 90) -> bool:
        """A new trycloudflare address answers 404/405/530 for a while before it reaches this PC; Meta's one-shot
        check fails then (seen: "HTTP Status Code = 405"). Wait until our own verify endpoint answers through it.
        Resolved with Cloudflare's DNS-over-HTTPS because the local resolver caches the early "not found"."""
        host = url.split("//", 1)[1]
        deadline = time.time() + timeout
        while time.time() < deadline and not self._stopping:
            try:
                answers = self.http.get("https://cloudflare-dns.com/dns-query", params={"name": host, "type": "A"},
                                        headers={"accept": "application/dns-json"}, timeout=10).json().get("Answer") or []
                ip = next((a["data"] for a in answers if a.get("type") == 1), None)
                if ip:
                    probe = subprocess.run(
                        ["curl", "-s", "-o", "NUL", "-w", "%{http_code}", "-m", "15", "--resolve", f"{host}:443:{ip}",
                         f"{url}/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=probe&hub.challenge=1"],
                        capture_output=True, text=True, timeout=20, creationflags=NO_WINDOW)
                    if probe.stdout.strip() == "403":  # our server answered (wrong token on purpose)
                        return True
            except Exception as e:
                log.info("tunnel not ready yet: %s", e)
            time.sleep(4)
        return False

    def _start(self) -> None:
        self._stopping = False
        try:
            self._serve()
            last: Exception | None = None
            for attempt in range(3):  # a tunnel that never becomes reachable is replaced by a new one
                url = self._open_tunnel()
                if not self._public_ready(url):
                    log.warning("tunnel %s never became reachable; opening a new one", url)
                    self._close_tunnel()
                    continue
                for _ in range(6):
                    try:
                        self.register_webhook(url + "/whatsapp/webhook")
                        last = None
                        break
                    except WhatsAppError as e:
                        last = e
                        time.sleep(5)
                if last is None:
                    break
                self._close_tunnel()
            else:
                raise last or WhatsAppError("the secure tunnel couldn't be reached from the internet")
            self.public_url = url
            log.info("WhatsApp webhook live at %s", url)
        except Exception as e:  # report every failure in the Accounts tab, and keep trying
            if isinstance(e, (WhatsAppError, requests.RequestException, OSError)):
                log.warning("WhatsApp didn't start (%s); trying again in %d s", e, RETRY_S)
            else:
                log.exception("WhatsApp start failed")
            self.on_status(f"WhatsApp didn't start: {e} — retrying")
            self._close_tunnel()
            if not self._stopping:
                threading.Thread(target=self._retry_later, name="whatsapp-retry", daemon=True).start()
            return
        self.on_status(self.status_text())
        threading.Thread(target=self._watch_tunnel, name="whatsapp-watch", daemon=True).start()

    def _retry_later(self) -> None:
        """Started while offline (or Meta was unreachable): try again until it works or Nova stops."""
        time.sleep(RETRY_S)
        if not self._stopping and not self.public_url:
            self._start()

    def _close_tunnel(self) -> None:
        if self._tunnel and self._tunnel.poll() is None:
            self._tunnel.terminate()
        self._tunnel = None

    def _watch_tunnel(self) -> None:
        """If cloudflared dies (network change, sleep), open a new tunnel and re-register with Meta."""
        while not self._stopping:
            time.sleep(30)
            if self._stopping:
                return
            if self._tunnel is None or self._tunnel.poll() is not None:
                log.warning("WhatsApp tunnel stopped; reconnecting")
                self.public_url = ""
                self.on_status(self.status_text())
                self._start()
                return

    def stop(self) -> None:
        self._stopping = True
        if self._tunnel and self._tunnel.poll() is None:
            self._tunnel.terminate()
        self._tunnel = None
        if self._server is not None:
            self._server.should_exit = True
        self._server = None
        self.public_url = ""

    def make_app(self):
        """The webhook-only web app (nothing else of Nova is reachable through the tunnel).
        Request is imported at module level: with `from __future__ import annotations` FastAPI resolves the
        annotation from the module, and a local import made it a required query parameter (HTTP 422)."""

        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @app.get("/whatsapp/webhook")
        def verify(request: Request):
            q = request.query_params
            if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == self.settings.whatsapp_verify_token:
                return PlainTextResponse(q.get("hub.challenge", ""))
            return Response(status_code=403)

        @app.post("/whatsapp/webhook")
        async def receive(request: Request):
            body = await request.body()
            if not signature_ok(body, request.headers.get("x-hub-signature-256", ""), self.app_secret):
                log.warning("WhatsApp webhook: rejected a POST with a bad signature (is the App secret right?)")
                return Response(status_code=401)
            log.info("WhatsApp webhook: delivery received (%d bytes)", len(body))
            try:
                payload = json.loads(body)
            except ValueError:
                return Response(status_code=400)
            threading.Thread(target=self.handle_payload, args=(payload,), daemon=True).start()
            return Response(status_code=200)  # answer Meta at once; the reply is sent separately

        return app

    def _serve(self) -> None:
        if self._server is not None:
            return
        import uvicorn

        config = uvicorn.Config(self.make_app(), host="127.0.0.1", port=PORT, log_level="warning", log_config=None)
        self._server = uvicorn.Server(config)
        threading.Thread(target=self._server.run, name="whatsapp-webhook", daemon=True).start()

    def _open_tunnel(self) -> str:
        if not BIN.exists():
            self.on_status("Downloading the secure tunnel (cloudflared, ~60 MB, one time)…")
            BIN.parent.mkdir(parents=True, exist_ok=True)
            tmp = BIN.with_suffix(".part")
            with requests.get(CLOUDFLARED_URL, stream=True, timeout=60) as r:
                r.raise_for_status()
                with open(tmp, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            tmp.replace(BIN)
        self._tunnel = subprocess.Popen(
            [str(BIN), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{PORT}"],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=NO_WINDOW, text=True, errors="replace")
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            line = self._tunnel.stdout.readline()
            if not line:
                if self._tunnel.poll() is not None:
                    break
                continue
            m = TUNNEL_URL.search(line)
            if m:
                threading.Thread(target=self._drain, daemon=True).start()
                return m.group(0)
        raise WhatsAppError("the tunnel didn't open (check the internet connection)")

    def _drain(self) -> None:
        for _ in iter(self._tunnel.stdout.readline, ""):
            pass

    # -------------------------------------------------------------- messages
    def handle_payload(self, payload: dict) -> None:
        owner = digits(self.settings.whatsapp_owner)
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                for m in change.get("value", {}).get("messages", []):
                    if m.get("id") in self._seen:
                        continue
                    self._seen.add(m.get("id"))
                    if digits(m.get("from", "")) != owner:
                        log.info("WhatsApp message from a number that isn't the owner's - ignored")
                        continue
                    try:
                        self._handle(m)
                    except Exception:
                        log.exception("WhatsApp message failed")

    def _handle(self, m: dict) -> None:
        wa = m["from"]
        kind = m.get("type")
        if kind == "interactive":
            reply = m.get("interactive", {}).get("button_reply", {})
            verdict, _, key = reply.get("id", "").partition(":")
            with self._lock:
                slot = self._asks.get(key)
            if slot:
                slot["answer"] = verdict == "ok"
                slot["event"].set()
            return
        text, files, voice = "", [], False
        if kind == "text":
            text = m["text"].get("body", "").strip()
        elif kind in ("audio", "voice"):
            files.append(self.download(m[kind]["id"], ".ogg"))
            voice = True
        elif kind in ("image", "document", "video"):
            media = m[kind]
            text = media.get("caption", "").strip()
            files.append(self.download(media["id"], "", media.get("filename")))
        else:
            self.send(wa, "I can read text, voice notes, photos and files.")
            return
        if text.lower() in ("/stop", "stop"):
            self.on_message(wa, "/stop", [], False)
            return
        if text or files:
            self.on_message(wa, text, files, voice)

    def download(self, media_id: str, suffix: str = "", name: str | None = None) -> str:
        info = self.call("GET", media_id)
        try:
            r = self.http.get(info["url"], headers={"Authorization": f"Bearer {self.token}"}, timeout=120)
            r.raise_for_status()
        except requests.RequestException as e:
            raise WhatsAppError(f"download failed: {e}") from e
        ext = {"audio/ogg": ".ogg", "image/jpeg": ".jpg", "image/png": ".png", "application/pdf": ".pdf"}.get(
            info.get("mime_type", "").split(";")[0], suffix)
        FILES_DIR.mkdir(parents=True, exist_ok=True)
        safe = "".join(c for c in (name or "") if c.isalnum() or c in "._- ")[:80]
        path = FILES_DIR / (safe or f"{int(time.time() * 1000)}{ext}")
        path.write_bytes(r.content)
        return str(path)

    def send(self, to: str, text: str) -> None:
        text = text.strip() or "…"
        for i in range(0, len(text), MAX_MSG):
            try:
                self.call("POST", f"{self.settings.whatsapp_phone_number_id}/messages", json={
                    "messaging_product": "whatsapp", "to": to, "type": "text",
                    "text": {"body": text[i:i + MAX_MSG], "preview_url": False}})
            except WhatsAppError as e:
                log.warning("WhatsApp send failed: %s", e)
                return

    def send_owner(self, text: str) -> bool:
        """Note: outside 24 h after the owner's last message Meta only allows template messages."""
        if not (self.configured and self.public_url):
            return False
        try:
            self.call("POST", f"{self.settings.whatsapp_phone_number_id}/messages", json={
                "messaging_product": "whatsapp", "to": digits(self.settings.whatsapp_owner), "type": "text",
                "text": {"body": text[:MAX_MSG]}})
            return True
        except WhatsAppError as e:
            log.warning("WhatsApp delivery failed (24-hour window?): %s", e)
            return False

    def send_file(self, to: str, path: str) -> None:
        kind = "image" if Path(path).suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") else "document"
        try:
            with open(path, "rb") as f:
                up = self.call("POST", f"{self.settings.whatsapp_phone_number_id}/media",
                               data={"messaging_product": "whatsapp"}, files={"file": (Path(path).name, f)})
            body = {"id": up["id"]} | ({"filename": Path(path).name} if kind == "document" else {})
            self.call("POST", f"{self.settings.whatsapp_phone_number_id}/messages",
                      json={"messaging_product": "whatsapp", "to": to, "type": kind, kind: body})
        except (OSError, WhatsAppError) as e:
            log.warning("WhatsApp file send failed: %s", e)

    def ask(self, to: str, question: str, timeout: float = 120) -> bool:
        """Allow / Deny reply buttons; waits for the tap. No answer = deny."""
        key = f"{random.SystemRandom().randrange(10**9):x}"
        slot = {"event": threading.Event(), "answer": False}
        with self._lock:
            self._asks[key] = slot
        try:
            self.call("POST", f"{self.settings.whatsapp_phone_number_id}/messages", json={
                "messaging_product": "whatsapp", "to": to, "type": "interactive", "interactive": {
                    "type": "button", "body": {"text": ("🔐 " + question)[:1000]},
                    "action": {"buttons": [{"type": "reply", "reply": {"id": f"ok:{key}", "title": "Allow"}},
                                           {"type": "reply", "reply": {"id": f"no:{key}", "title": "Deny"}}]}}})
        except WhatsAppError as e:
            log.warning("WhatsApp ask failed: %s", e)
            return False
        slot["event"].wait(timeout)
        with self._lock:
            self._asks.pop(key, None)
        return bool(slot["answer"])
