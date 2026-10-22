"""One brain everywhere: website/phone requests reach Nova on the PC through Firebase (nova/core/relay.py)."""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from nova.config import Settings
from nova.core import relay as relay_mod
from nova.core.relay import Relay, RelayError


class FakeHTTP:
    def __init__(self, uid="u1"):
        self.uid = uid
        self.db: dict[str, object] = {}
        self.calls = []

    def post(self, url, data=None, timeout=None):
        return SimpleNamespace(status_code=200, json=lambda: {"id_token": "idt", "expires_in": "3600",
                                                              "user_id": self.uid, "refresh_token": "rt"})

    def _key(self, url):
        return url.split("/nova/", 1)[1].removesuffix(".json")

    def put(self, url, params=None, data=None, timeout=None):
        assert params == {"auth": "idt"}
        self.calls.append(("put", self._key(url), json.loads(data)))
        self.db[self._key(url)] = json.loads(data)
        return SimpleNamespace(status_code=200)

    def get(self, url, params=None, timeout=None, **kw):
        return SimpleNamespace(status_code=200, json=lambda: self.db.get(self._key(url)))

    def delete(self, url, params=None, timeout=None):
        key = self._key(url)
        self.calls.append(("delete", key, None))
        for k in [k for k in self.db if k == key or k.startswith(key + "/")]:  # Firebase deletes children too
            self.db.pop(k)
        return SimpleNamespace(status_code=200)


@pytest.fixture
def relay(monkeypatch):
    store = {relay_mod.REFRESH_NAME: "rt"}
    monkeypatch.setattr(relay_mod.secrets, "get", lambda k: store.get(k))
    monkeypatch.setattr(relay_mod.secrets, "set", lambda k, v: store.__setitem__(k, v))
    monkeypatch.setattr(Settings, "save", lambda self: None)
    s = Settings(firebase_uid="u1", firebase_email="me@x.com", firebase_config={"apiKey": "AIza"})
    got = []
    r = Relay(s, lambda i, t, o: got.append((i, t, o)), session=FakeHTTP())
    return r, got


def test_requests_dispatched_once_and_marked_working(relay):
    r, got = relay
    now = time.time() * 1000
    r._on_event({"path": "/", "data": {"m1": {"text": "weather?", "from": "web", "at": now},
                                       "m2": {"text": "torch on", "from": "phone", "at": now}}})
    r._on_event({"path": "/m1", "data": {"text": "weather?", "from": "web", "at": now}})  # replayed: ignored
    assert got == [("m1", "weather?", "web"), ("m2", "torch on", "phone")]
    assert r.http.db["u1/outbox/m1"]["status"].startswith("Nova on your PC")


def test_stale_requests_dropped(relay):
    r, got = relay
    r._on_event({"path": "/old", "data": {"text": "hi", "at": time.time() * 1000 - 20 * 60_000}})
    assert got == [] and ("delete", "u1/inbox/old", None) in r.http.calls


def test_reply_and_confirm(relay, monkeypatch):
    r, got = relay
    r.reply("m1", "It's 33°C.")
    assert r.http.db["u1/outbox/m1"]["text"] == "It's 33°C." and ("delete", "u1/inbox/m1", None) in r.http.calls
    r.http.db["u1/confirm/m2/answer"] = True  # the user tapped Allow on the website
    monkeypatch.setattr(relay_mod.time, "sleep", lambda s: None)
    assert r.ask("m2", "Send the email?") is True
    assert r.ask("m3", "Delete files?", timeout=0.05) is False


def test_token_must_belong_to_the_linked_account(relay):
    r, _ = relay
    r.http.uid = "someone-else"
    with pytest.raises(RelayError):
        r.token()


def test_link_and_status(relay):
    r, _ = relay
    assert r.linked and "me@x.com" in r.status_text()
    r.settings.firebase_uid = ""
    assert not r.linked and "Not linked" in r.status_text()


def test_website_uses_pc_brain_when_online():
    from pathlib import Path

    src = (Path(__file__).parents[1] / "web" / "public" / "index.html").read_text(encoding="utf-8")
    assert "firebase-database.js" in src and "askPc(text" in src and "pcOnline && !files.length" in src
    assert 'from: "web"' in src and "confirm/${id}/answer" in src and "100000" in src


def test_phone_command_round_trip_and_timeout(relay, monkeypatch):
    r, _ = relay
    monkeypatch.setattr(relay_mod.time, "sleep", lambda s: None)
    real_put = r.http.put

    def put(url, params=None, data=None, timeout=None):
        resp = real_put(url, params=params, data=data, timeout=timeout)
        key = r.http._key(url)
        if key.startswith("u1/phone/") and "/" not in key[len("u1/phone/"):]:
            assert json.loads(data)["action"] == "flashlight"
            r.http.db[key + "/result"] = "Flashlight on."  # the phone ran it
        return resp
    r.http.put = put
    assert r.phone_command("flashlight", {"on": True}) == "Flashlight on."
    assert not any(k.startswith("u1/phone/") and not k.endswith("/result") for k in r.http.db)  # cleaned up
    r.http.put = real_put
    assert r.phone_command("battery", {}, timeout=0.01).startswith("The phone didn't respond")


def test_phone_action_tool(relay, monkeypatch):
    from nova.agents import phone_hands

    r, _ = relay
    monkeypatch.setattr(relay_mod, "ACTIVE", r)
    monkeypatch.setattr(r, "phone_command", lambda action, args, timeout=45: f"did {action} {args}")
    out = phone_hands.phone_action("set_alarm", {"hour": 6, "minute": 0})
    assert out.ok and out.text == "did set_alarm {'hour': 6, 'minute': 0}"
    assert not phone_hands.phone_action("format_phone").ok
    monkeypatch.setattr(relay_mod, "ACTIVE", None)
    assert not phone_hands._available()
