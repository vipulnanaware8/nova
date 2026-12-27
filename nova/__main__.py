"""Entry point.

`python -m nova` runs a small supervisor that restarts the app if it crashes
(SRS reliability requirement). `--child` runs the app itself.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from nova.config import APP_DIR, LOG_FILE

# Before anything loads numpy or the speech model. Measured 2026-12-27: Intel's MKL reserves 1.9 GB as soon as Whisper
# "small" opens (2,250 MB, without it 320 MB, same speed) and numpy's OpenBLAS 0.7 GB for 22 threads Nova doesn't need.
os.environ.setdefault("CT2_USE_MKL", "0")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

MAX_RESTARTS = 5
RESTART_CODE = 3  # the app asks to be started again (e.g. after "Sign out")
RESTART_WINDOW_S = 600


class _OpenPerLine(logging.FileHandler):
    """The supervisor's log handler: holds nova.log open only while writing. Windows can't rename an open file,
    so a handle kept here stopped the app from ever rotating the log."""

    def __init__(self, path):
        super().__init__(path, encoding="utf-8", delay=True)

    def emit(self, record: logging.LogRecord) -> None:
        super().emit(record)
        if self.stream:
            self.stream.close()
            self.stream = None


def _setup_logging(child: bool = True) -> None:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [
        RotatingFileHandler(LOG_FILE, maxBytes=2_000_000, backupCount=2, encoding="utf-8") if child
        else _OpenPerLine(LOG_FILE)]
    if sys.stderr:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def supervise() -> int:
    restarts: list[float] = []
    root = Path(__file__).resolve().parent.parent
    while True:
        code = subprocess.call([sys.executable, "-m", "nova", "--child", *sys.argv[1:]], cwd=root)
        if code == 0:
            return 0
        if code == RESTART_CODE:
            continue  # e.g. signed out: start again at the login screen
        now = time.time()
        restarts = [t for t in restarts if now - t < RESTART_WINDOW_S] + [now]
        logging.error("Nova exited with code %s; restart %d/%d", code, len(restarts), MAX_RESTARTS)
        if len(restarts) > MAX_RESTARTS:
            return code
        time.sleep(2)


def _no_console_fixups() -> None:
    """pythonw.exe (no console) sets sys.stdout/stderr to None, and some libraries crash
    when they print or set up console logging. Send that output to a file instead, and
    make sure crashes are written to the log."""
    if sys.stdout is None or sys.stderr is None:
        out = open(APP_DIR / "console.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stdout or out
        sys.stderr = sys.stderr or out

    def log_crash(exc_type, exc, tb):
        logging.critical("Nova crashed", exc_info=(exc_type, exc, tb))

    sys.excepthook = log_crash
    threading.excepthook = lambda a: logging.error(
        "Error in thread %s", a.thread.name if a.thread else "?", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def main() -> int:
    APP_DIR.mkdir(parents=True, exist_ok=True)
    _no_console_fixups()
    _setup_logging(child="--child" in sys.argv)
    if "--child" in sys.argv:
        from nova.app import run

        return run()
    return supervise()


if __name__ == "__main__":
    sys.exit(main())
