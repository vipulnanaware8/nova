"""Per-user encrypted files (Windows DPAPI) for OAuth tokens, which can exceed Credential
Manager's 2.5 KB limit. Only the same Windows user on the same PC can decrypt them."""

from __future__ import annotations

import json
from typing import Any

import win32crypt

from nova.config import APP_DIR

_DIR = APP_DIR / "secure"
_ENTROPY = b"nova-assistant-v1"


def save(name: str, data: Any) -> None:
    _DIR.mkdir(parents=True, exist_ok=True)
    blob = win32crypt.CryptProtectData(json.dumps(data).encode(), name, _ENTROPY, None, None, 0)
    (_DIR / f"{name}.bin").write_bytes(blob)


def load(name: str) -> Any | None:
    path = _DIR / f"{name}.bin"
    if not path.exists():
        return None
    try:
        _desc, raw = win32crypt.CryptUnprotectData(path.read_bytes(), _ENTROPY, None, None, 0)
        return json.loads(raw)
    except Exception:
        return None


def delete(name: str) -> None:
    (_DIR / f"{name}.bin").unlink(missing_ok=True)


def exists(name: str) -> bool:
    return (_DIR / f"{name}.bin").exists()
