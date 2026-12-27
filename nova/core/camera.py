"""Webcam access through a helper process, so a crashing camera driver can't take Nova down.

`Camera()` has the parts of cv2.VideoCapture Nova uses (isOpened, read, release). One user at a time:
a second Camera() reports "not open" until the first is released.
"""

from __future__ import annotations

import atexit
import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

from nova.core.camera_worker import HEADER

log = logging.getLogger("nova.camera")

ROOT = Path(__file__).resolve().parent.parent.parent
TIMEOUT_S = 20.0  # a hung driver: end the helper instead of waiting forever
MAX_CRASHES = 3  # within CRASH_WINDOW_S -> leave the camera alone until the window has passed
CRASH_WINDOW_S = 600


class HelperGone(Exception):
    """The helper process crashed, hung, or is resting after repeated crashes."""


class Helper:
    def __init__(self):
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._crashes: list[float] = []

    def ask(self, command: bytes, reply):
        """Send one command and return reply(read), where read(n) returns exactly n bytes."""
        with self._lock:
            proc = self._start()
            watchdog = threading.Timer(TIMEOUT_S, proc.kill)
            watchdog.daemon = True
            watchdog.start()
            try:
                proc.stdin.write(command)
                proc.stdin.flush()
                return reply(lambda n: self._read(proc, n))
            except (OSError, EOFError) as e:
                self._failed(proc)
                raise HelperGone(str(e)) from e
            finally:
                watchdog.cancel()

    def close(self) -> None:
        with self._lock:
            if self._proc is not None:
                self._proc.kill()
                self._proc = None

    def _start(self) -> subprocess.Popen:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        if self._proc is not None:
            self._failed(self._proc)  # died between two commands
        now = time.monotonic()
        self._crashes = [t for t in self._crashes if now - t < CRASH_WINDOW_S]
        if len(self._crashes) >= MAX_CRASHES:
            raise HelperGone("resting after repeated crashes")
        try:
            self._proc = subprocess.Popen(
                [sys.executable, "-m", "nova.core.camera_worker", str(os.getpid())], cwd=ROOT,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
                | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
        except OSError as e:  # e.g. Windows is out of memory
            raise HelperGone(f"couldn't start: {e}") from e
        return self._proc

    def _failed(self, proc: subprocess.Popen) -> None:
        proc.kill()
        code = proc.wait()
        self._proc = None
        self._crashes.append(time.monotonic())
        log.warning("camera helper stopped (code %s); Nova keeps running", code)
        if len(self._crashes) == MAX_CRASHES:
            log.warning("camera helper keeps failing: camera features rest for %d minutes", CRASH_WINDOW_S // 60)

    @staticmethod
    def _read(proc: subprocess.Popen, n: int) -> bytes:
        data = proc.stdout.read(n)
        if len(data) != n:
            raise EOFError("the camera helper stopped answering")
        return data


HELPER = Helper()
atexit.register(HELPER.close)
_in_use = threading.Lock()


def _flag(read) -> bool:
    return read(1) == b"\1"


class Camera:
    def __init__(self):
        self._mine = _in_use.acquire(blocking=False)
        self._open = False
        if self._mine:
            try:
                self._open = HELPER.ask(b"o", _flag)
            except HelperGone as e:
                log.info("camera not available: %s", e)

    def isOpened(self) -> bool:  # noqa: N802 - same name as cv2.VideoCapture
        return self._open

    def read(self) -> tuple[bool, np.ndarray | None]:
        if not self._open:
            return False, None
        try:
            return HELPER.ask(b"r", self._frame)
        except HelperGone:
            self._open = False
            return False, None

    def release(self) -> None:
        if not self._mine:
            return
        try:
            if self._open:
                HELPER.ask(b"c", _flag)
        except HelperGone:
            pass  # the camera was released with the helper
        finally:
            self._open = self._mine = False
            _in_use.release()

    @staticmethod
    def _frame(read) -> tuple[bool, np.ndarray | None]:
        ok, h, w = HEADER.unpack(read(HEADER.size))
        if not ok:
            return False, None
        return True, np.frombuffer(bytearray(read(h * w * 3)), dtype=np.uint8).reshape(h, w, 3)


def media_playing() -> bool:
    """True when another app (Spotify, YouTube in a browser, VLC...) is playing sound right now."""
    try:
        return HELPER.ask(b"m", _flag)
    except HelperGone:
        return False
