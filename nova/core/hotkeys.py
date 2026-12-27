"""Global hotkeys through Windows' own RegisterHotKey.

The `keyboard` package used before installs a low-level hook: Windows then waits for Nova on EVERY key press in every
program, so typing froze across the whole PC whenever Nova was busy or swapped out of memory. A registered hotkey costs
nothing until it is pressed.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import threading
from typing import Callable

log = logging.getLogger("nova.hotkeys")

MODIFIERS = {"alt": 1, "ctrl": 2, "control": 2, "shift": 4, "windows": 8, "win": 8}
KEYS = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08, "delete": 0x2E,
        "insert": 0x2D, "home": 0x24, "end": 0x23, "page up": 0x21, "page down": 0x22, "left": 0x25, "up": 0x26,
        "right": 0x27, "down": 0x28, "pause": 0x13, **{f"f{i}": 0x6F + i for i in range(1, 25)}}
NO_REPEAT = 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012


def parse(text: str) -> tuple[int, int]:
    """'ctrl+alt+x' -> (modifiers, virtual key). Raises ValueError for anything else."""
    mods = key = 0
    for part in (p.strip().lower() for p in text.split("+")):
        if part in MODIFIERS:
            mods |= MODIFIERS[part]
            continue
        code = KEYS.get(part) or (ord(part.upper()) if len(part) == 1 and part.isascii() and part.isalnum() else 0)
        if key or not code:
            raise ValueError(f"unknown hotkey: {text}")
        key = code
    if not key or not mods:
        raise ValueError(f"a hotkey needs Ctrl, Alt, Shift or Windows and one key: {text}")
    return mods, key


class Hotkeys:
    """Hotkeys belong to the thread that registers them, so one small thread registers and waits."""

    def __init__(self, bindings: list[tuple[str, Callable[[], None]]]):
        self.bindings = bindings
        self.failed: list[str] = []  # already used by another program, or misspelt
        self.moved: dict[str, str] = {}  # already used by another program -> Ctrl+Alt+same key instead
        self._ready = threading.Event()
        self._thread_id = 0
        self._thread = threading.Thread(target=self._run, name="hotkeys", daemon=True)

    def start(self) -> list[str]:
        """Returns the hotkeys that couldn't be registered."""
        self._thread.start()
        self._ready.wait(5)
        return self.failed

    def stop(self) -> None:
        if self._thread.is_alive():
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
            self._thread.join(2)

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        msg = wt.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)  # creates the queue, so stop() always arrives
        actions = {}
        taken = set()
        for text, _ in self.bindings:
            try:
                taken.add(parse(text))
            except ValueError:
                pass
        for i, (text, action) in enumerate(self.bindings, 1):
            try:
                mods, key = parse(text)
            except ValueError as e:
                log.warning("%s", e)
                self.failed.append(text)
                continue
            spare = "ctrl+alt+" + text.split("+")[-1].strip()
            if user32.RegisterHotKey(None, i, mods | NO_REPEAT, key):
                actions[i] = action
            elif (parse(spare) not in taken and user32.RegisterHotKey(None, i, parse(spare)[0] | NO_REPEAT, key)):
                log.info("hotkey %s is used by another program, using %s", text, spare)
                actions[i] = action
                self.moved[text] = spare
            else:
                log.warning("hotkey %s is used by another program", text)
                self.failed.append(text)
        self._ready.set()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and msg.wParam in actions:
                try:
                    actions[msg.wParam]()
                except Exception:
                    log.exception("hotkey action failed")
        for i in actions:
            user32.UnregisterHotKey(None, i)
