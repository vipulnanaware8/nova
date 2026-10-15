"""Sign in with Firebase Authentication (Google, Microsoft, email + password, phone OTP).

The login page / phone app signs in with Firebase and sends us Firebase's ID token; we check it
(Google's public keys, audience = the Firebase project id) and map it to a Nova account.
Configured with NOVA_FIREBASE_PROJECT_ID (the desktop app sets it from its settings).
"""

from __future__ import annotations

import os


def project_id() -> str:
    return os.environ.get("NOVA_FIREBASE_PROJECT_ID", "").strip()


def verify(token: str) -> dict:
    """Returns {"uid", "email", "phone", "name", "provider"}; raises ValueError if the token is bad."""
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token

    pid = project_id()
    if not pid:
        raise ValueError("Firebase login isn't set up on the PC yet")
    info = id_token.verify_firebase_token(token, google_requests.Request(), audience=pid, clock_skew_in_seconds=60)
    if not info or info.get("iss") != f"https://securetoken.google.com/{pid}":
        raise ValueError("token wasn't issued for this Nova")
    email = (info.get("email") or "").lower()
    if email and not info.get("email_verified", False) and info.get("firebase", {}).get("sign_in_provider") != "password":
        raise ValueError("email address isn't verified")
    phone = info.get("phone_number") or ""
    if not email and not phone:
        raise ValueError("the account has no email or phone number")
    return {
        "uid": info["sub"],
        "email": email,
        "phone": phone,
        "name": info.get("name") or (email.split("@")[0] if email else phone),
        "provider": info.get("firebase", {}).get("sign_in_provider", ""),
    }


def account_email(info: dict) -> str:
    """Nova accounts are keyed by email; phone-only logins get a stable placeholder address."""
    return info["email"] or f"{info['phone'].lstrip('+')}@phone.nova"
