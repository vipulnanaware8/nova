"""Publish web/public to Firebase Hosting (https://<project>.web.app) with the REST API.

Lighter than `firebase deploy` (which crashes when the PC is low on memory). Uses the Firebase CLI's
saved login (`firebase login`).   Usage: .venv\\Scripts\\python tools\\deploy_web.py [project-id]
"""

from __future__ import annotations

import gzip
import hashlib
import json
import sys
from pathlib import Path

import requests

PROJECT = sys.argv[1] if len(sys.argv) > 1 else "nova-assistant-1014430"
PUBLIC = Path(__file__).resolve().parent.parent / "web" / "public"
API = "https://firebasehosting.googleapis.com/v1beta1"


def token() -> str:
    store = json.loads((Path.home() / ".config" / "configstore" / "firebase-tools.json").read_text(encoding="utf-8"))
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "grant_type": "refresh_token", "refresh_token": store["tokens"]["refresh_token"],
        # the Firebase CLI's public OAuth client (published in firebase-tools' source)
        "client_id": "563584335869-fgrhgmd47bqnekij5i8b5pr03ho849e6.apps.googleusercontent.com",
        "client_secret": "j9iVZfS8kkCEFUPaAeJV0sAi"}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def main() -> int:
    h = {"Authorization": f"Bearer {token()}", "Content-Type": "application/json", "X-Goog-User-Project": PROJECT}
    site = f"sites/{PROJECT}"
    r = requests.get(f"{API}/{site}", headers=h, timeout=30)
    if r.status_code == 404:  # first deploy: make the default site
        r = requests.post(f"{API}/projects/{PROJECT}/sites", params={"siteId": PROJECT}, headers=h, json={}, timeout=30)
        print("create site:", r.status_code, r.text[:160])
    cfg = {"config": {
        "rewrites": [{"glob": "**", "path": "/index.html"}],
        "headers": [{"glob": "**", "headers": {"X-Content-Type-Options": "nosniff",
                                               "Referrer-Policy": "strict-origin-when-cross-origin"}}]}}
    v = requests.post(f"{API}/{site}/versions", headers=h, json=cfg, timeout=30)
    v.raise_for_status()
    version = v.json()["name"]
    files, blobs = {}, {}
    for f in PUBLIC.rglob("*"):
        if f.is_file():
            gz = gzip.compress(f.read_bytes(), mtime=0)
            digest = hashlib.sha256(gz).hexdigest()
            files["/" + f.relative_to(PUBLIC).as_posix()] = digest
            blobs[digest] = gz
    p = requests.post(f"{API}/{version}:populateFiles", headers=h, json={"files": files}, timeout=60)
    p.raise_for_status()
    up = p.json()
    for digest in up.get("uploadRequiredHashes", []):
        u = requests.post(f"{up['uploadUrl']}/{digest}", headers={"Authorization": h["Authorization"],
                          "Content-Type": "application/octet-stream"}, data=blobs[digest], timeout=120)
        u.raise_for_status()
    requests.patch(f"{API}/{version}", params={"update_mask": "status"}, headers=h,
                   json={"status": "FINALIZED"}, timeout=30).raise_for_status()
    rel = requests.post(f"{API}/{site}/releases", params={"versionName": version}, headers=h, json={}, timeout=30)
    rel.raise_for_status()
    print(f"published {len(files)} file(s) -> https://{PROJECT}.web.app")
    return 0


if __name__ == "__main__":
    sys.exit(main())
