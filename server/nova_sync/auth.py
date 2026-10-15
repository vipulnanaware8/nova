"""Password hashing and JWT access tokens."""

from __future__ import annotations

import os
import secrets
import time
from pathlib import Path

import bcrypt
import jwt

TOKEN_TTL_S = 30 * 24 * 3600
ALGORITHM = "HS256"


def _load_secret() -> str:
    if env := os.environ.get("NOVA_SYNC_SECRET"):
        return env
    # Development fallback: generate once and keep it next to the database
    path = Path(os.environ.get("NOVA_SYNC_SECRET_FILE", ".nova_sync_secret"))
    if path.exists():
        return path.read_text().strip()
    value = secrets.token_urlsafe(48)
    path.write_text(value)
    return value


SECRET = _load_secret()


def hash_password(password: str) -> bytes:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt())


def verify_password(password: str, hashed: bytes) -> bool:
    return bcrypt.checkpw(password.encode(), hashed)


def create_token(user_id: int) -> str:
    now = int(time.time())
    return jwt.encode({"sub": str(user_id), "iat": now, "exp": now + TOKEN_TTL_S}, SECRET, ALGORITHM)


def decode_token(token: str) -> int | None:
    try:
        return int(jwt.decode(token, SECRET, algorithms=[ALGORITHM])["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None
