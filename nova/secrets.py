"""API keys and tokens live in Windows Credential Manager, never in plain files (SRS AC-3)."""

from __future__ import annotations

import os

import keyring

SERVICE = "Nova"
ANTHROPIC = "anthropic_api_key"
GEMINI = "gemini_api_key"
NVIDIA = "nvidia_api_key"
SYNC_TOKEN = "sync_token"
DEV_API_KEY = "developer_api_key"


def get(name: str) -> str | None:
    return keyring.get_password(SERVICE, name)


def set(name: str, value: str) -> None:  # noqa: A001 - mirrors keyring's API
    keyring.set_password(SERVICE, name, value)


def delete(name: str) -> None:
    try:
        keyring.delete_password(SERVICE, name)
    except keyring.errors.PasswordDeleteError:
        pass


def get_anthropic_key() -> str | None:
    return get(ANTHROPIC) or os.environ.get("ANTHROPIC_API_KEY")


def set_anthropic_key(key: str) -> None:
    set(ANTHROPIC, key)


def get_gemini_key() -> str | None:
    return get(GEMINI) or os.environ.get("GEMINI_API_KEY")


def get_nvidia_key() -> str | None:
    return get(NVIDIA) or os.environ.get("NVIDIA_API_KEY")


def provider_key(provider: str) -> str | None:
    if provider == "offline":
        return "local"  # Ollama needs no key
    if provider == "nvidia":
        return get_nvidia_key()
    return get_gemini_key() if provider == "gemini" else get_anthropic_key()
