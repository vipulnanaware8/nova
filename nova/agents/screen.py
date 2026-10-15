"""Screen Vision (agent 11) and Computer-Use (agent 12).

Screen Vision: `look_at_screen` sends a screenshot to the model (Claude or Gemini).

Computer-Use (Claude only): the orchestrator adds Claude's computer toolset
(`computer_toolset_20260801`) and routes each member call (screenshot, left_click,
type, key, scroll, ...) to `ComputerController.execute`. Screenshots are scaled
down and Claude's coordinates are scaled back up to the real screen.
"""

from __future__ import annotations

import ctypes
import io
import math
import time

from nova.core.tools import ToolResult, tool

AGENT = "screen"

# Keep screenshots small: faster uploads, fewer tokens, and within the API's
# stricter per-image limits once a request carries many images.
MAX_LONG_EDGE = 1366


def _grab():
    from PIL import ImageGrab

    return ImageGrab.grab()  # primary monitor, physical pixels (the app is DPI-aware)


def _encode(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def scaled_screenshot() -> tuple[bytes, float]:
    """Returns (png_bytes, scale) where scale = sent_px / screen_px."""
    from PIL import Image

    img = _grab()
    w, h = img.size
    scale = min(1.0, MAX_LONG_EDGE / max(w, h), math.sqrt(4784 * 784 / (w * h)))
    if scale < 1.0:
        img = img.resize((int(w * scale), int(h * scale)), Image.Resampling.LANCZOS)
    return _encode(img), scale


def active_window_title() -> str:
    hwnd = ctypes.windll.user32.GetForegroundWindow()
    length = ctypes.windll.user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    ctypes.windll.user32.GetWindowTextW(hwnd, buf, length + 1)
    return buf.value


@tool(
    "look_at_screen",
    AGENT,
    "Take a screenshot of the user's screen so you can see it. Use for 'what's on my screen', "
    "'read this', 'explain this error', 'help me with this window', or to read messages in an app "
    "(e.g. WhatsApp) after opening it.",
    logged=False,
)
def look_at_screen() -> ToolResult:
    png, _scale = scaled_screenshot()
    title = active_window_title()
    return ToolResult(f"Screenshot attached. Active window: {title or 'unknown'}.", image_png=png)


# ------------------------------------------------------------ computer use

_KEY_ALIASES = {
    "return": "enter", "enter": "enter", "esc": "esc", "escape": "esc", "super": "win", "cmd": "win",
    "meta": "win", "windows": "win", "control": "ctrl", "page_up": "pageup", "page_down": "pagedown",
    "pgup": "pageup", "pgdn": "pagedown", "backspace": "backspace", "delete": "delete", "del": "delete",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right", "space": "space",
    "tab": "tab", "home": "home", "end": "end", "plus": "+", "minus": "-",
}


def _keys(spec: str) -> list[str]:
    """'ctrl+s' / 'alt+Tab' / 'Return' -> pyautogui key names."""
    out = []
    for part in spec.replace(" ", "").split("+"):
        p = part.lower()
        out.append(_KEY_ALIASES.get(p, p))
    return out


class ComputerController:
    """Executes Claude computer-toolset members on the real desktop."""

    def __init__(self):
        import pyautogui

        pyautogui.FAILSAFE = True  # slam the mouse into the top-left corner to abort
        pyautogui.PAUSE = 0.05
        self.pg = pyautogui
        self.scale = 1.0

    def _xy(self, coord) -> tuple[int, int]:
        x, y = coord
        return int(round(x / self.scale)), int(round(y / self.scale))

    def _with_modifiers(self, text: str | None, action) -> None:
        mods = _keys(text) if text else []
        for m in mods:
            self.pg.keyDown(m)
        try:
            action()
        finally:
            for m in reversed(mods):
                self.pg.keyUp(m)

    def screenshot(self) -> ToolResult:
        png, self.scale = scaled_screenshot()
        return ToolResult("Screenshot", image_png=png)

    def execute(self, member: str, args: dict) -> ToolResult:
        pg = self.pg
        coord = args.get("coordinate")
        mods = args.get("text") if member.endswith("click") or member in ("scroll", "left_click_drag") else None

        if member == "screenshot":
            return self.screenshot()
        if member == "zoom":
            from PIL import Image

            x0, y0, x1, y1 = args["region"]
            real = [int(round(v / self.scale)) for v in (x0, y0, x1, y1)]
            img = _grab().crop(tuple(real))
            w, h = img.size
            fit = min(1.0, MAX_LONG_EDGE / max(w, h, 1))
            if fit < 1.0:
                img = img.resize((int(w * fit), int(h * fit)), Image.Resampling.LANCZOS)
            return ToolResult("Zoomed", image_png=_encode(img))
        if member == "cursor_position":
            x, y = pg.position()
            return ToolResult(f"[{round(x * self.scale)}, {round(y * self.scale)}]")
        if member == "mouse_move":
            pg.moveTo(*self._xy(coord), duration=0.1)
            return ToolResult("OK")

        clicks = {"left_click": ("left", 1), "right_click": ("right", 1), "middle_click": ("middle", 1),
                  "double_click": ("left", 2), "triple_click": ("left", 3)}
        if member in clicks:
            button, n = clicks[member]
            target = self._xy(coord) if coord else pg.position()
            self._with_modifiers(mods, lambda: pg.click(*target, clicks=n, interval=0.08, button=button))
            return ToolResult("OK")
        if member == "left_click_drag":
            sx, sy = self._xy(args["start_coordinate"])
            ex, ey = self._xy(coord)

            def drag():
                pg.moveTo(sx, sy, duration=0.1)
                pg.dragTo(ex, ey, duration=0.4, button="left")
            self._with_modifiers(mods, drag)
            return ToolResult("OK")
        if member == "left_mouse_down":
            pg.mouseDown(button="left")
            return ToolResult("OK")
        if member == "left_mouse_up":
            pg.mouseUp(button="left")
            return ToolResult("OK")
        if member == "scroll":
            amount = int(args.get("scroll_amount", 3))
            direction = args.get("scroll_direction", "down")
            if coord:
                pg.moveTo(*self._xy(coord), duration=0.05)

            def do_scroll():
                if direction in ("up", "down"):
                    pg.scroll(120 * amount * (1 if direction == "up" else -1))
                else:
                    pg.hscroll(120 * amount * (1 if direction == "right" else -1))
            self._with_modifiers(mods, do_scroll)
            return ToolResult("OK")
        if member == "type":
            _type_text(args.get("text", ""))
            return ToolResult("OK")
        if member == "key":
            keys = _keys(args["text"])
            for _ in range(max(1, min(int(args.get("repeat", 1)), 100))):
                pg.hotkey(*keys) if len(keys) > 1 else pg.press(keys[0])
            return ToolResult("OK")
        if member == "hold_key":
            keys = _keys(args["text"])
            for k in keys:
                pg.keyDown(k)
            time.sleep(min(float(args.get("duration", 1)), 10))
            for k in reversed(keys):
                pg.keyUp(k)
            return ToolResult("OK")
        if member == "wait":
            time.sleep(min(float(args.get("duration", 1)), 10))
            return ToolResult("OK")
        return ToolResult(f"Unsupported action {member}", ok=False)


def _type_text(text: str) -> None:
    """Type any Unicode text (Hindi/Marathi too) via the clipboard-free `keyboard.write`."""
    import keyboard

    keyboard.write(text, delay=0.01)
