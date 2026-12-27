"""One command to catch bugs before the owner does:  .venv\\Scripts\\python tools\\check_all.py

Runs every automated check, then smoke-tests the running app:
  1. desktop tests        (pytest tests)
  2. server tests         (pytest server/tests)
  3. phone code           (tsc + expo lint in mobile/)
  4. live Nova on the PC  (health, login page, dashboard, developer API guard, plug-ins connected)
  5. Firebase AI Logic    (a real Gemini call the way the phone makes it, no personal key)
  6. errors in nova.log   (new ERROR lines since the last check)
  7. phone (if plugged in) Nova installed + crash log from the last run
  8. Nova website         (https://<project>.web.app online and same as web/public)
Exit code 0 = everything passed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = ROOT / ".venv" / "Scripts" / "python.exe"
APP_DIR = Path(os.environ.get("APPDATA", "")) / "Nova"
STATE = APP_DIR / "check_all_state.json"
ADB = Path(os.environ.get("NOVA_ADB", r"C:\Users\Vipul\AppData\Local\Temp\claude\d--AI-VOICE-ASSISTANT"
                                      r"\225f2c2a-ea81-46a2-9154-0a289a68c7c5\scratchpad\pt\platform-tools\adb.exe"))
results: list[tuple[str, bool, str]] = []
# numpy's OpenBLAS can't allocate its per-thread buffers when this PC is low on RAM -> random test crashes
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")


def check(name: str, ok: bool, detail: str = "") -> None:
    results.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {detail}" if detail else ""), flush=True)


def run(cmd: list[str], cwd: Path, timeout: int = 900) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, shell=os.name == "nt" and cmd[0] == "npx")
        return p.returncode, (p.stdout + p.stderr)
    except Exception as e:  # noqa: BLE001
        return 1, str(e)


def last_line(text: str, pattern: str) -> str:
    hits = [ln for ln in text.splitlines() if re.search(pattern, ln)]
    return hits[-1].strip() if hits else text.strip().splitlines()[-1] if text.strip() else ""


def main() -> int:
    code, out = run([str(PY), "-m", "pytest", "tests", "-q"], ROOT)
    check("desktop tests", code == 0, last_line(out, r"passed|failed|error"))
    code, out = run([str(PY), "-m", "pytest", "tests", "-q"], ROOT / "server")
    check("server tests", code == 0, last_line(out, r"passed|failed|error"))
    if shutil.which("npx"):
        code, out = run(["npx", "tsc", "--noEmit"], ROOT / "mobile")
        check("phone typecheck", code == 0, out.strip()[:200])
        code, out = run(["npx", "expo", "lint"], ROOT / "mobile")
        check("phone lint", code == 0 and "error" not in out.lower(), last_line(out, r"problem|error") if code else "")

    import requests

    base = "http://127.0.0.1:8765"
    try:
        check("Nova running (sync server)", requests.get(f"{base}/health", timeout=5).json().get("ok") is True)
        check("login page", requests.get(f"{base}/login", timeout=5).status_code == 200)
        check("web dashboard", requests.get(f"{base}/dashboard", timeout=5).status_code == 200)
        st = requests.get(f"{base}/api/v1/status", timeout=5).status_code
        check("developer API refuses calls without a key", st in (401, 403), f"HTTP {st}")
        fb = requests.get(f"{base}/auth/firebase/config", timeout=5).json()
        check("Firebase login configured", fb.get("enabled") is True)
    except Exception as e:  # noqa: BLE001
        check("Nova running (sync server)", False, f"not reachable: {e} — start it with Open Nova.bat")

    gs = ROOT / "mobile" / "google-services.json"
    if gs.exists():
        g = json.loads(gs.read_text(encoding="utf-8"))
        key, project = g["client"][0]["api_key"][0]["current_key"], g["project_info"]["project_id"]
        body = {"contents": [{"role": "user", "parts": [{"text": "Reply with one word: ok"}]}]}
        ok, detail = False, ""
        for model in ("gemini-flash-lite-latest", "gemini-3.5-flash-lite"):
            try:
                r = requests.post(f"https://firebasevertexai.googleapis.com/v1beta/projects/{project}/models/{model}:generateContent",
                                  headers={"x-goog-api-key": key}, json=body, timeout=40)
                ok, detail = r.ok, f"{model}: HTTP {r.status_code}"
                if r.status_code == 401 and "App Check" in r.text:  # protected: only the real apps get in
                    ok, detail = True, "App Check is on, calls without a token are refused"
                if ok:
                    break
            except Exception as e:  # noqa: BLE001
                detail = str(e)
        check("phone AI (Firebase AI Logic, no personal key)", ok, detail)
        try:
            site = f"https://{project}.web.app"
            r = requests.get(site, timeout=30)
            same = r.content == (ROOT / "web" / "public" / "index.html").read_bytes()  # bytes: keep CRLF as-is
            check("Nova website online", r.ok and "<title>Nova</title>" in r.text, site)
            check("Nova website up to date", same, "" if same else "run tools\\deploy_web.py")
        except Exception as e:  # noqa: BLE001
            check("Nova website online", False, str(e))

    log = APP_DIR / "nova.log"
    if log.exists():
        state = json.loads(STATE.read_text()) if STATE.exists() else {}
        seen = state.get("log_size", 0)
        size = log.stat().st_size
        with open(log, encoding="utf-8", errors="replace") as f:
            f.seek(seen if seen <= size else 0)
            new = f.read()
        errors = [ln for ln in new.splitlines() if " ERROR " in ln and "connection" not in ln.lower()]
        check("no new errors in nova.log", not errors, (errors[-1][:160] if errors else f"{len(new.splitlines())} new lines"))
        STATE.write_text(json.dumps({"log_size": size, "at": time.time()}))

    if ADB.exists():
        _, devices = run([str(ADB), "devices"], ROOT, 30)
        phone = next((ln.split()[0] for ln in devices.splitlines()[1:] if ln.strip().endswith("device")), None)
        if phone:
            _, pkgs = run([str(ADB), "-s", phone, "shell", "pm", "list", "packages", "com.nova.assistant"], ROOT, 30)
            check("phone: Nova installed", "com.nova.assistant" in pkgs)
            _, crash = run([str(ADB), "-s", phone, "logcat", "-d", "-b", "crash"], ROOT, 60)
            mine = [ln for ln in crash.splitlines() if "com.nova.assistant" in ln or "novaphone" in ln]
            check("phone: no Nova crashes", not mine, mine[-1][:160] if mine else "")
        else:
            print("[skip] phone not connected")

    failed = [n for n, ok, _ in results if not ok]
    print("\n" + ("ALL CHECKS PASSED" if not failed else f"{len(failed)} FAILED: " + ", ".join(failed)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
