"""NOVA Sync API.

- Accounts: register / login (bcrypt + JWT), or sign in with Google
- Devices: each PC/phone registers once and gets a device id
- Relay: devices hold a WebSocket; a command sent to an offline device is queued
  and delivered when it reconnects ("Nova, shut down my laptop" from the phone)
- Sync: last-write-wins documents per collection (memory, reminders, automations...)

Run: uvicorn nova_sync.main:app --host 0.0.0.0 --port 8765
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
import uuid
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, EmailStr, Field

from nova_sync import auth, firebase_auth, google_signin
from nova_sync.db import Database, default_path

COLLECTION_PATTERN = r"^[a-z][a-z0-9_]{0,39}$"
MAX_FILE_BYTES = 100 * 1024 * 1024
FILE_TTL_S = 24 * 3600


class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=8, max_length=128)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class GoogleIn(BaseModel):
    id_token: str = Field(min_length=20, max_length=8000)


class TokenOut(BaseModel):
    token: str
    user_id: int
    name: str


class DeviceIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    platform: str = Field(pattern=r"^(windows|android|macos|linux|web)$")


class DocIn(BaseModel):
    data: dict[str, Any]
    updated_at: float | None = None


class Hub:
    """Live WebSocket connections, keyed by device id.

    A device may hold several connections at once (e.g. the phone app and the phone's background
    "Hey Nova" listener). Messages go to the newest; when it closes, the previous one takes over."""

    def __init__(self):
        self.sockets: dict[str, tuple[int, WebSocket]] = {}
        self._older: dict[str, list[WebSocket]] = {}

    def online(self, device_id: str) -> bool:
        return device_id in self.sockets

    def add(self, device_id: str, user_id: int, websocket: WebSocket) -> None:
        current = self.sockets.get(device_id)
        if current:
            self._older.setdefault(device_id, []).append(current[1])
        self.sockets[device_id] = (user_id, websocket)

    def remove(self, device_id: str, websocket: WebSocket) -> None:
        """Forget a closed connection; returns with the previous one (if any) active again."""
        older = self._older.get(device_id, [])
        if websocket in older:
            older.remove(websocket)
        entry = self.sockets.get(device_id)
        if entry and entry[1] is websocket:
            if older:
                self.sockets[device_id] = (entry[0], older.pop())
            else:
                self.sockets.pop(device_id, None)
        if not older:
            self._older.pop(device_id, None)

    async def send(self, device_id: str, payload: dict) -> bool:
        while (entry := self.sockets.get(device_id)):
            try:
                await entry[1].send_json(payload)
                return True
            except Exception:
                self.remove(device_id, entry[1])  # dead - try the previous connection
        return False

    async def broadcast(self, user_id: int, payload: dict, exclude: str | None = None) -> None:
        for dev, (uid, _ws) in list(self.sockets.items()):
            if uid == user_id and dev != exclude:
                await self.send(dev, payload)


def create_app(db_path: str | None = None) -> FastAPI:
    db = Database(db_path or default_path())
    # Uploaded files live next to the database, one folder per user
    files_dir = Path(os.environ.get("NOVA_SYNC_FILES") or f"{Path(db_path or default_path()).with_suffix('')}_files")
    files_dir.mkdir(parents=True, exist_ok=True)
    hub = Hub()
    app = FastAPI(title="NOVA Sync", version="0.1.0")
    app.state.db = db
    app.state.hub = hub

    def current_user(authorization: str = Header(default="")) -> int:
        token = authorization.removeprefix("Bearer ").strip()
        user_id = auth.decode_token(token) if token else None
        if user_id is None or not db.one("SELECT 1 FROM users WHERE id = ?", (user_id,)):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
        return user_id

    # ------------------------------------------------------------ accounts

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.post("/auth/register", response_model=TokenOut, status_code=201)
    def register(body: RegisterIn):
        email = body.email.lower()
        if db.one("SELECT 1 FROM users WHERE email = ?", (email,)):
            raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")
        cur = db.execute(
            "INSERT INTO users (email, name, password_hash, created_at) VALUES (?,?,?,?)",
            (email, body.name, auth.hash_password(body.password), time.time()),
        )
        return TokenOut(token=auth.create_token(cur.lastrowid), user_id=cur.lastrowid, name=body.name)

    @app.post("/auth/login", response_model=TokenOut)
    def login(body: LoginIn):
        row = db.one("SELECT id, name, password_hash FROM users WHERE email = ?", (body.email.lower(),))
        if not row or not auth.verify_password(body.password, row["password_hash"]):
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Wrong email or password")
        return TokenOut(token=auth.create_token(row["id"]), user_id=row["id"], name=row["name"])

    @app.get("/auth/google/config")
    def google_config():
        """Lets the phone know whether "Continue with Google" is set up, and with which client ID."""
        web = google_signin.web_client_id()
        return {"enabled": bool(web), "web_client_id": web}

    @app.post("/auth/google", response_model=TokenOut)
    def google_login(body: GoogleIn):
        if not google_signin.allowed_client_ids():
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Google sign-in isn't set up on the PC yet")
        try:
            info = google_signin.verify(body.id_token)
        except Exception as e:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Google sign-in failed: {e}") from e
        # same verified email = same Nova account (also links an existing email/password account)
        row = db.one("SELECT id, name FROM users WHERE email = ?", (info["email"],))
        if row:
            return TokenOut(token=auth.create_token(row["id"]), user_id=row["id"], name=row["name"])
        cur = db.execute(
            "INSERT INTO users (email, name, password_hash, created_at) VALUES (?,?,?,?)",
            # Google-only account: a random password nobody knows
            (info["email"], info["name"], auth.hash_password(secrets.token_urlsafe(32)), time.time()),
        )
        return TokenOut(token=auth.create_token(cur.lastrowid), user_id=cur.lastrowid, name=info["name"])

    @app.get("/auth/firebase/config")
    def firebase_config():
        """Is Firebase login set up? (The web login page also gets its public config from the desktop app.)"""
        return {"enabled": bool(firebase_auth.project_id())}

    @app.post("/auth/firebase", response_model=TokenOut)
    def firebase_login(body: GoogleIn):
        """Firebase ID token (Google / Microsoft / email / phone) -> Nova account (same email = same account)."""
        if not firebase_auth.project_id():
            raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Firebase login isn't set up on the PC yet")
        try:
            info = firebase_auth.verify(body.id_token)
        except Exception as e:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Login failed: {e}") from e
        email = firebase_auth.account_email(info)
        row = db.one("SELECT id, name FROM users WHERE email = ?", (email,))
        if row:
            return TokenOut(token=auth.create_token(row["id"]), user_id=row["id"], name=row["name"])
        cur = db.execute(
            "INSERT INTO users (email, name, password_hash, created_at) VALUES (?,?,?,?)",
            (email, info["name"], auth.hash_password(secrets.token_urlsafe(32)), time.time()),
        )
        return TokenOut(token=auth.create_token(cur.lastrowid), user_id=cur.lastrowid, name=info["name"])

    @app.get("/me")
    def me(user_id: int = Depends(current_user)):
        row = db.one("SELECT id, email, name FROM users WHERE id = ?", (user_id,))
        return dict(row)

    # ------------------------------------------------------------- devices

    @app.post("/devices", status_code=201)
    def add_device(body: DeviceIn, user_id: int = Depends(current_user)):
        device_id = uuid.uuid4().hex
        db.execute(
            "INSERT INTO devices (id, user_id, name, platform, created_at) VALUES (?,?,?,?,?)",
            (device_id, user_id, body.name, body.platform, time.time()),
        )
        return {"id": device_id, "name": body.name, "platform": body.platform}

    @app.get("/devices")
    def list_devices(user_id: int = Depends(current_user)):
        rows = db.all("SELECT id, name, platform, last_seen FROM devices WHERE user_id = ? ORDER BY created_at",
                      (user_id,))
        return [{**dict(r), "online": hub.online(r["id"])} for r in rows]

    @app.delete("/devices/{device_id}", status_code=204)
    def remove_device(device_id: str, user_id: int = Depends(current_user)):
        cur = db.execute("DELETE FROM devices WHERE id = ? AND user_id = ?", (device_id, user_id))
        if cur.rowcount == 0:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such device")

    # --------------------------------------------------------------- files
    # Raw-body upload (no multipart dependency): POST /files?name=photo.jpg

    def _cleanup_files() -> None:
        cutoff = time.time() - FILE_TTL_S
        for f in files_dir.glob("*/*"):
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)

    @app.post("/files", status_code=201)
    async def upload_file(request: Request, name: str, user_id: int = Depends(current_user)):
        clean = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", name).strip(" .") or "file"
        size = int(request.headers.get("content-length") or 0)
        if size > MAX_FILE_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large (100 MB max)")
        _cleanup_files()
        file_id = uuid.uuid4().hex
        folder = files_dir / str(user_id)
        folder.mkdir(exist_ok=True)
        path = folder / f"{file_id}__{clean[:150]}"
        written = 0
        with open(path, "wb") as f:
            async for chunk in request.stream():
                written += len(chunk)
                if written > MAX_FILE_BYTES:
                    f.close()
                    path.unlink(missing_ok=True)
                    raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "File too large (100 MB max)")
                f.write(chunk)
        return {"id": file_id, "name": clean, "size": written}

    def _find_file(user_id: int, file_id: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{32}", file_id):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file")
        matches = list((files_dir / str(user_id)).glob(f"{file_id}__*"))
        if not matches:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No such file")
        return matches[0]

    @app.get("/files/{file_id}")
    def download_file(file_id: str, user_id: int = Depends(current_user)):
        path = _find_file(user_id, file_id)
        return FileResponse(path, filename=path.name.split("__", 1)[1])

    @app.delete("/files/{file_id}", status_code=204)
    def delete_file(file_id: str, user_id: int = Depends(current_user)):
        _find_file(user_id, file_id).unlink(missing_ok=True)

    # ---------------------------------------------------------------- sync

    @app.get("/sync/{collection}")
    def get_docs(collection: str, since: float = 0, user_id: int = Depends(current_user)):
        _check_collection(collection)
        rows = db.all(
            "SELECT doc_id, data, updated_at, deleted FROM sync_docs "
            "WHERE user_id = ? AND collection = ? AND updated_at > ? ORDER BY updated_at",
            (user_id, collection, since),
        )
        return [{"id": r["doc_id"], "data": json.loads(r["data"]), "updated_at": r["updated_at"],
                 "deleted": bool(r["deleted"])} for r in rows]

    @app.put("/sync/{collection}/{doc_id}")
    async def put_doc(collection: str, doc_id: str, body: DocIn, user_id: int = Depends(current_user)):
        _check_collection(collection)
        ts = body.updated_at or time.time()
        existing = db.one("SELECT updated_at FROM sync_docs WHERE user_id=? AND collection=? AND doc_id=?",
                          (user_id, collection, doc_id))
        if existing and existing["updated_at"] >= ts:
            return {"applied": False, "updated_at": existing["updated_at"]}  # last write wins
        db.execute(
            "INSERT INTO sync_docs (user_id, collection, doc_id, data, updated_at, deleted) VALUES (?,?,?,?,?,0) "
            "ON CONFLICT(user_id, collection, doc_id) DO UPDATE SET data=excluded.data, "
            "updated_at=excluded.updated_at, deleted=0",
            (user_id, collection, doc_id, json.dumps(body.data), ts),
        )
        await hub.broadcast(user_id, {"type": "sync", "collection": collection, "id": doc_id, "updated_at": ts})
        return {"applied": True, "updated_at": ts}

    @app.delete("/sync/{collection}/{doc_id}")
    async def delete_doc(collection: str, doc_id: str, user_id: int = Depends(current_user)):
        _check_collection(collection)
        ts = time.time()
        db.execute("UPDATE sync_docs SET deleted=1, data='{}', updated_at=? "
                   "WHERE user_id=? AND collection=? AND doc_id=?", (ts, user_id, collection, doc_id))
        await hub.broadcast(user_id, {"type": "sync", "collection": collection, "id": doc_id, "updated_at": ts})
        return {"deleted": True}

    # --------------------------------------------------------------- relay

    @app.websocket("/ws")
    async def ws(websocket: WebSocket, token: str, device_id: str):
        user_id = auth.decode_token(token)
        device = db.one("SELECT id, name FROM devices WHERE id = ? AND user_id = ?", (device_id, user_id)) \
            if user_id is not None else None
        if device is None:
            await websocket.close(code=4401)
            return
        await websocket.accept()
        hub.add(device_id, user_id, websocket)
        db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (time.time(), device_id))
        await hub.broadcast(user_id, {"type": "presence", "device": device_id, "online": True}, exclude=device_id)

        # Deliver anything queued while this device was offline
        for row in db.all("SELECT id, payload FROM pending_messages WHERE to_device = ? ORDER BY id", (device_id,)):
            if await hub.send(device_id, json.loads(row["payload"])):
                db.execute("DELETE FROM pending_messages WHERE id = ?", (row["id"],))

        try:
            while True:
                msg = await websocket.receive_json()
                await _route(msg, user_id, device_id, websocket)
        except WebSocketDisconnect:
            pass
        finally:
            hub.remove(device_id, websocket)
            db.execute("UPDATE devices SET last_seen = ? WHERE id = ?", (time.time(), device_id))
            if not hub.online(device_id):
                await hub.broadcast(user_id, {"type": "presence", "device": device_id, "online": False})

    async def _route(msg: dict, user_id: int, sender: str, websocket: WebSocket) -> None:
        kind = msg.get("type")
        if kind == "ping":
            await websocket.send_json({"type": "pong"})
            return
        if kind not in ("command", "result", "event"):
            await websocket.send_json({"type": "error", "error": f"unknown type {kind!r}"})
            return
        target = msg.get("to")
        if not target or not db.one("SELECT 1 FROM devices WHERE id = ? AND user_id = ?", (target, user_id)):
            await websocket.send_json({"type": "error", "error": "unknown target device", "id": msg.get("id")})
            return
        payload = {**msg, "from": sender, "id": msg.get("id") or uuid.uuid4().hex, "sent_at": time.time()}
        delivered = await hub.send(target, payload)
        # live_only: a spoken "Hey Nova" request makes no sense hours later, so don't queue it
        queue = not delivered and kind == "command" and not msg.get("live_only")
        if queue:
            db.execute("INSERT INTO pending_messages (user_id, to_device, payload, created_at) VALUES (?,?,?,?)",
                       (user_id, target, json.dumps(payload), time.time()))
        await websocket.send_json({"type": "ack", "id": payload["id"], "delivered": delivered,
                                   "queued": queue})

    return app


def _check_collection(name: str) -> None:
    if not re.match(COLLECTION_PATTERN, name):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid collection name")


app = create_app()
