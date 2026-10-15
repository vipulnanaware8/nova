"""Teach by demonstration (CE-4): "Nova, watch me" -> record clicks and typing -> replay on command.

Exact replay: the same clicks at the same screen positions and the same keys, with the same
pauses (long pauses shortened). Works best when windows are in the same place as during
recording. Replay stops on the kill switch or when the mouse is moved into the top-left corner.
"""

from __future__ import annotations

import json
import threading
import time
from typing import Any, Callable

from nova.core import storage
from nova.core.tools import ASK, ToolResult, tool

AGENT = "teach"
MAX_GAP_S = 2.0  # long pauses during recording are shortened on replay
MOVE_EVERY_S = 0.05

_recorder: "Recorder | None" = None
_stop_replay = threading.Event()
_notify: Callable[[str], None] = lambda msg: None


def set_notifier(fn: Callable[[str], None]) -> None:
    global _notify
    _notify = fn


def stop_replay() -> None:
    """Kill switch hook."""
    _stop_replay.set()


def _key_to_str(key) -> str:
    from pynput.keyboard import Key

    if isinstance(key, Key):
        return "Key." + key.name
    char = getattr(key, "char", None)
    if char is not None:
        return "c:" + char
    vk = getattr(key, "vk", None)
    return f"vk:{vk}"


def _str_to_key(s: str):
    from pynput.keyboard import Key, KeyCode

    if s.startswith("Key."):
        return getattr(Key, s[4:])
    if s.startswith("c:"):
        return s[2:]
    return KeyCode.from_vk(int(s[3:]))


class Recorder:
    def __init__(self, name: str, stop_hotkey: str):
        self.name = name
        self.stop_hotkey = stop_hotkey
        self.events: list[dict[str, Any]] = []
        self.t0 = time.monotonic()
        self._last_move = 0.0
        self._buttons_down = 0
        self._listeners = []

    def _t(self) -> float:
        return round(time.monotonic() - self.t0, 3)

    def start(self) -> None:
        from pynput import keyboard, mouse

        def on_move(x, y):
            now = time.monotonic()
            if self._buttons_down and now - self._last_move >= MOVE_EVERY_S:  # only drags matter
                self._last_move = now
                self.events.append({"t": self._t(), "type": "move", "x": x, "y": y})

        def on_click(x, y, button, pressed):
            self._buttons_down += 1 if pressed else -1
            self.events.append({"t": self._t(), "type": "down" if pressed else "up", "x": x, "y": y,
                                "button": button.name})

        def on_scroll(x, y, dx, dy):
            self.events.append({"t": self._t(), "type": "scroll", "x": x, "y": y, "dx": dx, "dy": dy})

        def on_press(key):
            self.events.append({"t": self._t(), "type": "key_down", "key": _key_to_str(key)})

        def on_release(key):
            self.events.append({"t": self._t(), "type": "key_up", "key": _key_to_str(key)})

        self._listeners = [mouse.Listener(on_move=on_move, on_click=on_click, on_scroll=on_scroll),
                           keyboard.Listener(on_press=on_press, on_release=on_release)]
        for listener in self._listeners:
            listener.start()

    def stop(self) -> list[dict[str, Any]]:
        for listener in self._listeners:
            listener.stop()
        return strip_hotkey(self.events, self.stop_hotkey)


def strip_hotkey(events: list[dict], hotkey: str) -> list[dict]:
    """Remove the stop-hotkey keystrokes (e.g. Ctrl+Alt+R) from the end of a recording."""
    parts = {p.strip().lower() for p in hotkey.split("+")}
    names = set()
    for p in parts:
        if p in ("ctrl", "alt", "shift"):
            names |= {f"Key.{p}", f"Key.{p}_l", f"Key.{p}_r", f"Key.{p}_gr"}
        else:
            names |= {f"c:{p}", f"c:{p.upper()}"}
    out = list(events)
    while out and out[-1]["type"] in ("key_down", "key_up") and (
            out[-1]["key"] in names or out[-1]["key"].startswith("vk:")):
        out.pop()
    return out


def save(name: str, events: list[dict]) -> None:
    duration = events[-1]["t"] if events else 0.0
    storage.execute("INSERT INTO demos (name, events, duration, created_at) VALUES (?,?,?,?) "
                    "ON CONFLICT(name) DO UPDATE SET events = excluded.events, duration = excluded.duration, "
                    "created_at = excluded.created_at", (name.lower(), json.dumps(events), duration, time.time()))


def finish_recording() -> str:
    """Called by the stop hotkey."""
    global _recorder
    if _recorder is None:
        return "I wasn't recording anything."
    rec, _recorder = _recorder, None
    events = rec.stop()
    actions = sum(1 for e in events if e["type"] in ("down", "key_down", "scroll"))
    if not actions:
        return "I didn't see any clicks or typing, so nothing was saved."
    save(rec.name, events)
    msg = f"Learned '{rec.name}' ({actions} steps). Say \"Nova, do {rec.name}\" to repeat it."
    _notify(msg)
    return msg


def replay(events: list[dict], speed: float = 1.0) -> str:
    from pynput import keyboard, mouse

    m, k = mouse.Controller(), keyboard.Controller()
    _stop_replay.clear()
    pressed_keys, pressed_buttons = set(), set()
    prev_t = 0.0
    try:
        for e in events:
            gap = min(e["t"] - prev_t, MAX_GAP_S) / max(speed, 0.1)
            prev_t = e["t"]
            if gap > 0 and _stop_replay.wait(gap):
                return "Stopped."
            if _stop_replay.is_set():
                return "Stopped."
            if m.position == (0, 0):
                return "Stopped: mouse moved to the corner."
            kind = e["type"]
            if kind in ("move", "down", "up", "scroll"):
                m.position = (e["x"], e["y"])
            if kind == "down":
                b = getattr(mouse.Button, e["button"])
                m.press(b)
                pressed_buttons.add(b)
            elif kind == "up":
                b = getattr(mouse.Button, e["button"])
                m.release(b)
                pressed_buttons.discard(b)
            elif kind == "scroll":
                m.scroll(e["dx"], e["dy"])
            elif kind == "key_down":
                key = _str_to_key(e["key"])
                k.press(key)
                pressed_keys.add(key)
            elif kind == "key_up":
                key = _str_to_key(e["key"])
                k.release(key)
                pressed_keys.discard(key)
        return "Done."
    finally:
        for key in pressed_keys:  # never leave a key or button held down
            k.release(key)
        for b in pressed_buttons:
            m.release(b)


def _names() -> list[str]:
    return [r["name"] for r in storage.query("SELECT name FROM demos ORDER BY name")]


@tool(
    "start_teaching",
    AGENT,
    "Start watching the user so Nova can learn a task by demonstration ('Nova, watch me', 'learn how to "
    "...'). Records clicks and typing until the user presses the stop hotkey. Give the task a short name.",
    {"name": {"type": "string", "description": "Short task name, e.g. 'attendance form'"}},
    ["name"],
)
def start_teaching(name: str) -> ToolResult:
    global _recorder
    from nova.config import current

    if _recorder is not None:
        return ToolResult(f"I'm already watching '{_recorder.name}'.", ok=False)
    hotkey = current().hotkey_teach_stop
    _recorder = Recorder(name.strip(), hotkey)
    _recorder.start()
    return ToolResult(f"Watching now. Do the task, then press {hotkey.title()} to finish. "
                      "Don't type passwords while I'm watching.")


@tool(
    "list_taught_tasks",
    AGENT,
    "List the tasks the user has taught Nova by demonstration.",
    logged=False,
)
def list_taught_tasks() -> ToolResult:
    names = _names()
    return ToolResult(", ".join(names) if names else "You haven't taught me any tasks yet.")


@tool(
    "do_taught_task",
    AGENT,
    "Repeat a task the user taught by demonstration (replays their clicks and typing).",
    {
        "name": {"type": "string"},
        "times": {"type": "integer", "description": "How many times to repeat, default 1"},
    },
    ["name"],
    level=ASK,
    confirm=lambda a: f"Replay '{a.get('name')}' with your mouse and keyboard? "
                      "Move the mouse to the top-left corner to stop.",
)
def do_taught_task(name: str, times: int = 1) -> ToolResult:
    rows = storage.query("SELECT events FROM demos WHERE name = ?", (name.lower().strip(),))
    if not rows:
        known = _names()
        return ToolResult(f"I don't know '{name}'." + (f" I know: {', '.join(known)}." if known else ""), ok=False)
    events = json.loads(rows[0]["events"])
    time.sleep(0.5)  # let Nova's own windows settle
    result = "Done."
    for _ in range(max(1, min(times, 20))):
        result = replay(events)
        if result != "Done.":
            break
    return ToolResult(f"{result} ('{name}')", ok=result == "Done.")


@tool(
    "forget_taught_task",
    AGENT,
    "Delete a task taught by demonstration.",
    {"name": {"type": "string"}},
    ["name"],
)
def forget_taught_task(name: str) -> ToolResult:
    cur = storage.execute("DELETE FROM demos WHERE name = ?", (name.lower().strip(),))
    return ToolResult(f"Forgot '{name}'." if cur.rowcount else f"I don't know '{name}'.", ok=bool(cur.rowcount))
