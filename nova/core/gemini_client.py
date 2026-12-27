"""The one place that opens a Gemini client.

google-genai 3 talks to API version v1 by default, where the "-latest" models, file uploads for them and live voice don't
exist: everything Nova uses is on v1beta. It also moved from httpx to httpx2, so a dropped Wi-Fi raises that package's
errors."""

from __future__ import annotations

import httpx2

TIMEOUTS = httpx2.TimeoutException
NETWORK_ERRORS = (OSError, httpx2.TransportError)  # not OSError subclasses
API_VERSION = "v1beta"


def client(api_key: str, timeout_ms: int | None = None):
    from google import genai
    from google.genai import types

    return genai.Client(api_key=api_key, http_options=types.HttpOptions(api_version=API_VERSION, timeout=timeout_ms))
