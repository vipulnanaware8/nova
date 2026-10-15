"""Nova Python SDK - command your Nova PC assistant from your own scripts (Developer API, CE-14).

    from nova_sdk import Nova
    nova = Nova("nova_xxx...")                      # key from Nova → Settings → Developer API
    print(nova.ask("what's on my calendar today?"))
    nova.speak("Build finished!")
    nova.notify("Backup done")

Only needs `requests`. Default address is this PC; use Nova("key", "http://192.168.x.x:8765") from
another machine on the same Wi-Fi.
"""

from __future__ import annotations

import requests


class NovaError(Exception):
    pass


class Nova:
    def __init__(self, key: str, url: str = "http://127.0.0.1:8765", timeout: float = 180):
        self.url = url.rstrip("/") + "/api/v1"
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers["X-Nova-Key"] = key

    def _req(self, method: str, path: str, **kw):
        r = self.session.request(method, self.url + path, timeout=self.timeout, **kw)
        if r.status_code >= 400:
            try:
                detail = r.json().get("detail")
            except ValueError:
                detail = r.text[:200]
            raise NovaError(f"{r.status_code}: {detail}")
        return r.json()

    def ask(self, text: str, speak: bool = False) -> str:
        """Run a request as if you typed it to Nova; returns her reply."""
        return self._req("POST", "/command", json={"text": text, "speak": speak})["reply"]

    def speak(self, text: str) -> None:
        self._req("POST", "/speak", json={"text": text})

    def notify(self, text: str) -> None:
        self._req("POST", "/notify", json={"text": text})

    def status(self) -> dict:
        return self._req("GET", "/status")

    def history(self, limit: int = 30) -> list[dict]:
        return self._req("GET", "/history", params={"limit": limit})["messages"]

    def usage(self) -> dict:
        return self._req("GET", "/usage")


if __name__ == "__main__":
    import sys

    if len(sys.argv) < 3:
        print('usage: python nova_sdk.py <key> "your request"')
        raise SystemExit(1)
    print(Nova(sys.argv[1]).ask(" ".join(sys.argv[2:])))
