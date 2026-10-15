"""Sign in with Google: check a Google ID token and return the verified email and name.

Configured with environment variables (the desktop app sets them from its settings):
- NOVA_GOOGLE_WEB_CLIENT_ID: the "Web application" OAuth client ID. The phone app asks for its
  Google token with this ID, so tokens from the phone carry it as their audience.
- NOVA_GOOGLE_CLIENT_IDS: comma-separated extra client IDs to accept (e.g. the PC's Desktop client).
"""

from __future__ import annotations

import os

ISSUERS = {"accounts.google.com", "https://accounts.google.com"}


def web_client_id() -> str:
    return os.environ.get("NOVA_GOOGLE_WEB_CLIENT_ID", "").strip()


def allowed_client_ids() -> set[str]:
    extra = {c.strip() for c in os.environ.get("NOVA_GOOGLE_CLIENT_IDS", "").split(",") if c.strip()}
    return extra | ({web_client_id()} if web_client_id() else set())


def verify(token: str) -> dict:
    """Returns {"email", "name"}; raises ValueError if the token isn't a valid Google sign-in for this Nova."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    info = id_token.verify_oauth2_token(token, google_requests.Request(), audience=None, clock_skew_in_seconds=60)
    if info.get("aud") not in allowed_client_ids():
        raise ValueError("token was issued for a different app")
    if info.get("iss") not in ISSUERS:
        raise ValueError("token wasn't issued by Google")
    if not info.get("email") or not info.get("email_verified"):
        raise ValueError("Google account email isn't verified")
    email = info["email"].lower()
    return {"email": email, "name": info.get("name") or email.split("@")[0]}
