"""Sync backend tests: accounts, devices, isolation, relay and offline queue, sync docs."""

from __future__ import annotations

import os

import pytest

os.environ.setdefault("NOVA_SYNC_SECRET", "test-secret-that-is-long-enough-for-hs256-0123456789")

from fastapi.testclient import TestClient  # noqa: E402

from nova_sync.main import create_app  # noqa: E402


@pytest.fixture
def client(tmp_path):
    return TestClient(create_app(str(tmp_path / "sync.db")))


def register(client, email="a@example.com", name="Vipul"):
    r = client.post("/auth/register", json={"email": email, "name": name, "password": "password123"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["token"]


def add_device(client, headers, name, platform):
    r = client.post("/devices", json={"name": name, "platform": platform}, headers=headers)
    assert r.status_code == 201
    return r.json()["id"]


def test_register_login_me(client):
    h, _ = register(client)
    assert client.get("/me", headers=h).json()["email"] == "a@example.com"
    assert client.post("/auth/register", json={"email": "A@example.com", "name": "x",
                                                "password": "password123"}).status_code == 409
    assert client.post("/auth/login", json={"email": "a@example.com", "password": "wrongpass"}).status_code == 401
    assert client.post("/auth/login", json={"email": "a@example.com", "password": "password123"}).status_code == 200
    assert client.get("/me", headers={"Authorization": "Bearer junk"}).status_code == 401


def test_devices_are_private_per_user(client):
    h1, _ = register(client, "a@example.com")
    h2, _ = register(client, "b@example.com")
    pc = add_device(client, h1, "Laptop", "windows")
    assert [d["id"] for d in client.get("/devices", headers=h1).json()] == [pc]
    assert client.get("/devices", headers=h2).json() == []
    assert client.delete(f"/devices/{pc}", headers=h2).status_code == 404


def test_relay_live_and_queued(client):
    h, token = register(client)
    pc = add_device(client, h, "Laptop", "windows")
    phone = add_device(client, h, "Phone", "android")

    # PC offline: command is queued
    with client.websocket_connect(f"/ws?token={token}&device_id={phone}") as ph:
        ph.send_json({"type": "command", "to": pc, "text": "lock the pc"})
        ack = ph.receive_json()
        assert ack["type"] == "ack" and ack["queued"] and not ack["delivered"]
        ph.send_json({"type": "command", "to": pc, "text": "spoken", "live_only": True})
        ack = ph.receive_json()
        assert not ack["queued"] and not ack["delivered"]

    # PC connects: gets the queued command, then a live one
    with client.websocket_connect(f"/ws?token={token}&device_id={pc}") as ws_pc:
        queued = ws_pc.receive_json()
        assert queued["text"] == "lock the pc" and queued["from"] == phone
        with client.websocket_connect(f"/ws?token={token}&device_id={phone}") as ph:
            assert ws_pc.receive_json() == {"type": "presence", "device": phone, "online": True}
            ph.send_json({"type": "command", "to": pc, "id": "c2", "text": "volume 20"})
            # TestClient processes a session's frames when that session is read, so read the ack first
            assert ph.receive_json()["delivered"] is True
            live = ws_pc.receive_json()
            assert live["text"] == "volume 20" and live["id"] == "c2"
            ws_pc.send_json({"type": "result", "to": phone, "id": "c2", "text": "Volume set to 20%."})
            assert ws_pc.receive_json()["type"] == "ack"
            assert ph.receive_json()["text"] == "Volume set to 20%."


def test_second_connection_falls_back_to_first(client):
    """Phone app + background "Hey Nova" listener share one device id."""
    h, token = register(client)
    pc = add_device(client, h, "Laptop", "windows")
    phone = add_device(client, h, "Phone", "android")
    with client.websocket_connect(f"/ws?token={token}&device_id={pc}") as ws_pc:
        with client.websocket_connect(f"/ws?token={token}&device_id={phone}") as app:
            assert ws_pc.receive_json()["online"] is True
            with client.websocket_connect(f"/ws?token={token}&device_id={phone}") as listener:
                assert ws_pc.receive_json()["online"] is True
                ws_pc.send_json({"type": "result", "to": phone, "id": "r1", "text": "for the listener"})
                assert ws_pc.receive_json()["delivered"] is True
                assert listener.receive_json()["text"] == "for the listener"
            # listener closed: the app's socket is used again and the phone stays online
            ws_pc.send_json({"type": "result", "to": phone, "id": "r2", "text": "for the app"})
            ack = ws_pc.receive_json()
            assert ack["type"] == "ack" and ack["delivered"] is True
            assert app.receive_json()["text"] == "for the app"


def test_google_sign_in(client, monkeypatch):
    from nova_sync import google_signin

    assert client.get("/auth/google/config").json() == {"enabled": False, "web_client_id": ""}
    assert client.post("/auth/google", json={"id_token": "x" * 40}).status_code == 503

    monkeypatch.setenv("NOVA_GOOGLE_WEB_CLIENT_ID", "web-123.apps.googleusercontent.com")
    assert client.get("/auth/google/config").json()["enabled"] is True

    def fake_verify(token):
        if token != "good" * 10:
            raise ValueError("bad token")
        return {"email": "a@example.com", "name": "Vipul G"}

    monkeypatch.setattr(google_signin, "verify", fake_verify)
    assert client.post("/auth/google", json={"id_token": "bad" * 10}).status_code == 401
    # existing email/password account: Google signs in to the same account
    h, _ = register(client, "a@example.com", "Vipul")
    r = client.post("/auth/google", json={"id_token": "good" * 10})
    assert r.status_code == 200 and r.json()["name"] == "Vipul"
    token = r.json()["token"]
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()["email"] == "a@example.com"


def test_google_sign_in_creates_account(client, monkeypatch):
    from nova_sync import google_signin

    monkeypatch.setenv("NOVA_GOOGLE_CLIENT_IDS", "desktop-1")
    monkeypatch.setattr(google_signin, "verify", lambda t: {"email": "new@example.com", "name": "New Person"})
    r = client.post("/auth/google", json={"id_token": "t" * 40})
    assert r.status_code == 200 and r.json()["name"] == "New Person"
    # nobody can sign in to it with a password
    assert client.post("/auth/login", json={"email": "new@example.com", "password": "password123"}).status_code == 401


def test_google_verify_checks_audience(monkeypatch):
    from nova_sync import google_signin

    monkeypatch.setenv("NOVA_GOOGLE_WEB_CLIENT_ID", "mine")
    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", lambda *a, **k: {
        "aud": "someone-else", "iss": "accounts.google.com", "email": "x@example.com", "email_verified": True})
    with pytest.raises(ValueError):
        google_signin.verify("token")
    monkeypatch.setattr("google.oauth2.id_token.verify_oauth2_token", lambda *a, **k: {
        "aud": "mine", "iss": "accounts.google.com", "email": "X@Example.com", "email_verified": True, "name": "X"})
    assert google_signin.verify("token") == {"email": "x@example.com", "name": "X"}


def test_firebase_login(client, monkeypatch):
    from nova_sync import firebase_auth

    assert client.post("/auth/firebase", json={"id_token": "x" * 40}).status_code == 503
    monkeypatch.setenv("NOVA_FIREBASE_PROJECT_ID", "nova-123")
    assert client.get("/auth/firebase/config").json() == {"enabled": True}
    monkeypatch.setattr(firebase_auth, "verify", lambda t: {"uid": "u1", "email": "", "phone": "+919876543210",
                                                              "name": "+919876543210", "provider": "phone"})
    r = client.post("/auth/firebase", json={"id_token": "t" * 40})
    assert r.status_code == 200
    token = r.json()["token"]
    assert client.get("/me", headers={"Authorization": f"Bearer {token}"}).json()["email"] == "919876543210@phone.nova"
    # same email as an existing account -> same account
    h, _ = register(client, "a@example.com", "Vipul")
    monkeypatch.setattr(firebase_auth, "verify", lambda t: {"uid": "u2", "email": "a@example.com", "phone": "",
                                                              "name": "V", "provider": "microsoft.com"})
    assert client.post("/auth/firebase", json={"id_token": "t" * 40}).json()["name"] == "Vipul"


def test_firebase_verify_checks_issuer(monkeypatch):
    from nova_sync import firebase_auth

    monkeypatch.setenv("NOVA_FIREBASE_PROJECT_ID", "nova-123")
    monkeypatch.setattr("google.oauth2.id_token.verify_firebase_token", lambda *a, **k: {
        "iss": "https://securetoken.google.com/other", "sub": "u", "email": "x@example.com", "email_verified": True})
    with pytest.raises(ValueError):
        firebase_auth.verify("t")
    monkeypatch.setattr("google.oauth2.id_token.verify_firebase_token", lambda *a, **k: {
        "iss": "https://securetoken.google.com/nova-123", "sub": "u", "email": "X@example.com", "email_verified": True,
        "name": "X", "firebase": {"sign_in_provider": "google.com"}})
    assert firebase_auth.verify("t")["email"] == "x@example.com"


def test_ws_rejects_foreign_device(client):
    _, token1 = register(client, "a@example.com")
    h2, _ = register(client, "b@example.com")
    other = add_device(client, h2, "Their PC", "windows")
    from starlette.websockets import WebSocketDisconnect

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws?token={token1}&device_id={other}") as ws:
            ws.receive_json()


def test_sync_last_write_wins(client):
    h, _ = register(client)
    r = client.put("/sync/memory/fav_color", json={"data": {"v": "blue"}, "updated_at": 100}, headers=h)
    assert r.json()["applied"]
    r = client.put("/sync/memory/fav_color", json={"data": {"v": "old"}, "updated_at": 50}, headers=h)
    assert not r.json()["applied"]
    docs = client.get("/sync/memory", headers=h).json()
    assert docs == [{"id": "fav_color", "data": {"v": "blue"}, "updated_at": 100, "deleted": False}]
    assert client.get("/sync/memory?since=100", headers=h).json() == []
    client.delete("/sync/memory/fav_color", headers=h)
    assert client.get("/sync/memory", headers=h).json()[0]["deleted"] is True
    assert client.get("/sync/Bad-Name", headers=h).status_code == 400


def test_file_upload_download_isolated(client):
    h1, _ = register(client, "a@example.com")
    h2, _ = register(client, "b@example.com")
    r = client.post("/files?name=../../evil name.txt", content=b"hello phone", headers=h1)
    assert r.status_code == 201
    meta = r.json()
    assert ".." not in meta["name"].replace("_", "") or "/" not in meta["name"]
    assert meta["size"] == 11
    got = client.get(f"/files/{meta['id']}", headers=h1)
    assert got.content == b"hello phone"
    assert client.get(f"/files/{meta['id']}", headers=h2).status_code == 404
    assert client.get("/files/../../etc", headers=h1).status_code == 404
    assert client.delete(f"/files/{meta['id']}", headers=h1).status_code == 204
    assert client.get(f"/files/{meta['id']}", headers=h1).status_code == 404
