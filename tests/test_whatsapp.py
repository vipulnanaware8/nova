"""WhatsApp (official Cloud API): signed webhook, owner-only, Allow/Deny buttons, sending."""

from __future__ import annotations

import hashlib
import hmac
import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from nova.config import Settings
from nova.core import whatsapp_bot as wa_mod
from nova.core.whatsapp_bot import WhatsAppBot, digits, signature_ok

SECRET = "app-secret-123"


class FakeHTTP:
    def __init__(self):
        self.calls = []

    def request(self, method, url, headers=None, json=None, params=None, data=None, files=None, timeout=None):
        self.calls.append((method, url.rsplit("/", 1)[-1], json))
        result = {"messages": [{"id": "wamid.1"}]} if url.endswith("/messages") else {
            "display_phone_number": "+1 555 0100", "url": "https://media", "mime_type": "audio/ogg"}
        return SimpleNamespace(status_code=200, json=lambda: result)

    def get(self, url, headers=None, timeout=None):
        return SimpleNamespace(content=b"OggS", raise_for_status=lambda: None)

    def sent(self):
        return [j for m, path, j in self.calls if path == "messages"]


@pytest.fixture
def bot(monkeypatch, tmp_path):
    store = {wa_mod.TOKEN_NAME: "EAAG-token", wa_mod.SECRET_NAME: SECRET}
    monkeypatch.setattr(wa_mod.secrets, "get", lambda name: store.get(name))
    monkeypatch.setattr(wa_mod, "FILES_DIR", tmp_path / "wa")
    monkeypatch.setattr(Settings, "save", lambda self: None)
    s = Settings(whatsapp_phone_number_id="1234", whatsapp_app_id="99", whatsapp_owner="919876543210",
                 whatsapp_verify_token="vt")
    got = []
    b = WhatsAppBot(s, lambda wa, text, files, voice: got.append((wa, text, files, voice)), session=FakeHTTP())
    return b, got


def signed(payload: dict) -> tuple[bytes, dict]:
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return body, {"x-hub-signature-256": sig, "content-type": "application/json"}


def message(frm: str, **m) -> dict:
    return {"entry": [{"changes": [{"value": {"messages": [{"from": frm, "id": f"id{time.time_ns()}", **m}]}}]}]}


def test_digits_and_signature():
    assert digits("98765 43210") == "919876543210" and digits("+91-98765-43210") == "919876543210"
    body = b'{"a":1}'
    good = "sha256=" + hmac.new(b"s", body, hashlib.sha256).hexdigest()
    assert signature_ok(body, good, "s") and not signature_ok(body, good, "other") and not signature_ok(body, "", "s")


def test_webhook_verify_and_signature_required(bot):
    b, got = bot
    c = TestClient(b.make_app())
    ok = c.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "vt", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert c.get("/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "bad"}).status_code == 403
    body = json.dumps(message("919876543210", type="text", text={"body": "hi"})).encode()
    assert c.post("/whatsapp/webhook", content=body, headers={"x-hub-signature-256": "sha256=00"}).status_code == 401
    # only the webhook is served: nothing else of Nova is reachable through the tunnel
    assert c.get("/dashboard").status_code == 404 and c.get("/api/v1/status").status_code == 404


def test_only_owner_is_answered(bot):
    b, got = bot
    c = TestClient(b.make_app())
    for frm in ("911111111111", "919876543210"):
        body, headers = signed(message(frm, type="text", text={"body": "weather in Pune?"}))
        assert c.post("/whatsapp/webhook", content=body, headers=headers).status_code == 200
    for _ in range(100):
        if got:
            break
        time.sleep(0.02)
    time.sleep(0.1)
    assert got == [("919876543210", "weather in Pune?", [], False)]


def test_voice_note_downloaded_and_duplicates_ignored(bot):
    b, got = bot
    m = message("919876543210", type="audio", audio={"id": "MEDIA1"})
    b.handle_payload(m)
    b.handle_payload(m)  # Meta re-delivers sometimes
    assert len(got) == 1
    wa, text, files, voice = got[0]
    assert voice and open(files[0], "rb").read() == b"OggS" and files[0].endswith(".ogg")


def test_ask_buttons_and_long_replies(bot):
    b, got = bot
    answer = {}
    t = threading.Thread(target=lambda: answer.setdefault("v", b.ask("919876543210", "Send the email?", timeout=5)))
    t.start()
    for _ in range(100):
        if b._asks:
            break
        time.sleep(0.02)
    key = next(iter(b._asks))
    sent = b.http.sent()[-1]
    assert sent["type"] == "interactive" and [x["reply"]["title"] for x in sent["interactive"]["action"]["buttons"]] == ["Allow", "Deny"]
    b.handle_payload(message("911111111111", type="interactive", interactive={"button_reply": {"id": f"ok:{key}"}}))
    assert t.is_alive()  # someone else can't approve
    b.handle_payload(message("919876543210", type="interactive", interactive={"button_reply": {"id": f"ok:{key}"}}))
    t.join(2)
    assert answer["v"] is True
    b.send("919876543210", "x" * 9000)
    assert [len(m["text"]["body"]) for m in b.http.sent()[-3:]] == [4000, 4000, 1000]


def test_automation_can_deliver_to_whatsapp():
    from nova.agents import automations as autos

    res = autos.create_automation("brief", {"type": "schedule", "time": "08:00"}, "brief me", deliver="whatsapp")
    assert res.ok and "WhatsApp" in res.text and autos.all_automations()[0]["deliver"] == "whatsapp"


def test_start_while_offline_keeps_retrying(monkeypatch):
    # regression: Nova restarted during a 2-hour internet outage; WhatsApp failed once and never came back
    import threading as _threading

    from nova.config import Settings
    from nova.core import whatsapp_bot as wb

    bot = wb.WhatsAppBot(Settings(), lambda *a: None, lambda s: None)
    monkeypatch.setattr(bot, "_serve", lambda: None)
    attempts = {"n": 0}

    def tunnel():
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise wb.WhatsAppError("the tunnel didn't open (check the internet connection)")
        return "https://good-tunnel-name.trycloudflare.com"

    monkeypatch.setattr(bot, "_open_tunnel", tunnel)
    monkeypatch.setattr(bot, "_public_ready", lambda url: True)
    monkeypatch.setattr(bot, "register_webhook", lambda url: None)
    monkeypatch.setattr(wb, "RETRY_S", 0)
    started, real_thread = [], _threading.Thread
    monkeypatch.setattr(wb.threading, "Thread", lambda target, **kw: started.append(target) or
                        real_thread(target=lambda: None))
    bot._start()
    assert bot.public_url == "" and started == [bot._retry_later]
    bot._retry_later()  # the retry runs once the internet is back
    assert bot.public_url == "https://good-tunnel-name.trycloudflare.com" and attempts["n"] == 2


def test_tunnel_url_ignores_cloudflare_api_address():
    # regression: an error line naming https://api.trycloudflare.com was taken as the tunnel (webhook 70 s late)
    from nova.core.whatsapp_bot import TUNNEL_URL

    assert TUNNEL_URL.search('ERR failed to request quick Tunnel error="Post https://api.trycloudflare.com/tunnel"') is None
    assert TUNNEL_URL.search("|  https://python-cottage-patient.trycloudflare.com  |").group(0) == \
        "https://python-cottage-patient.trycloudflare.com"
