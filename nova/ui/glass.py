"""Windows 11 glass helpers: acrylic blur behind windows, rounded corners, dark title bar, fades."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import logging
import sys

from PySide6.QtCore import QEasingCurve, QPropertyAnimation
from PySide6.QtWidgets import QGraphicsOpacityEffect, QWidget

log = logging.getLogger("nova.glass")

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMSBT_TRANSIENTWINDOW = 3  # acrylic
DWMWCP_ROUND = 2


class _Margins(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int), ("right", ctypes.c_int), ("top", ctypes.c_int), ("bottom", ctypes.c_int)]


def _supported() -> bool:
    return sys.platform == "win32" and sys.getwindowsversion().build >= 22621  # Windows 11 22H2+


def _set(hwnd: int, attr: int, value: int) -> bool:
    v = ctypes.c_int(value)
    return ctypes.windll.dwmapi.DwmSetWindowAttribute(wt.HWND(hwnd), attr, ctypes.byref(v), ctypes.sizeof(v)) == 0


DWMWA_CAPTION_COLOR = 35
DWMWA_TEXT_COLOR = 36


def _colorref(hex_color: str) -> int:
    r, g, b = int(hex_color[1:3], 16), int(hex_color[3:5], 16), int(hex_color[5:7], 16)
    return (b << 16) | (g << 8) | r


def apply_glass(widget: QWidget, dark: bool, rounded: bool = False) -> bool:
    """Turn on acrylic blur for a top-level window. Returns False if the PC doesn't support it."""
    if not _supported():
        return False
    try:
        hwnd = int(widget.winId())
        _set(hwnd, DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0)
        # Match the title bar to the theme even when Windows tints title bars with the accent colour
        _set(hwnd, DWMWA_CAPTION_COLOR, _colorref("#16161f" if dark else "#f1f1f8"))
        _set(hwnd, DWMWA_TEXT_COLOR, _colorref("#f2f2f8" if dark else "#1b1b2a"))
        if rounded:
            _set(hwnd, DWMWA_WINDOW_CORNER_PREFERENCE, DWMWCP_ROUND)
        m = _Margins(-1, -1, -1, -1)
        ctypes.windll.dwmapi.DwmExtendFrameIntoClientArea(wt.HWND(hwnd), ctypes.byref(m))
        return _set(hwnd, DWMWA_SYSTEMBACKDROP_TYPE, DWMSBT_TRANSIENTWINDOW)
    except Exception as e:  # never let cosmetics break the app
        log.info("glass unavailable: %s", e)
        return False


def set_dark_title(widget: QWidget, dark: bool) -> None:
    if _supported():
        try:
            _set(int(widget.winId()), DWMWA_USE_IMMERSIVE_DARK_MODE, 1 if dark else 0)
        except Exception:
            pass


def fade_in(widget: QWidget, ms: int = 220) -> None:
    """Fade a top-level window in."""
    widget.setWindowOpacity(0.0)
    anim = QPropertyAnimation(widget, b"windowOpacity", widget)
    anim.setDuration(ms)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
    anim.start()
    widget._nova_fade = anim  # keep a reference while it runs


def fade_in_child(widget: QWidget, ms: int = 260) -> None:
    """Fade a child widget in (e.g. a new chat bubble)."""
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    anim = QPropertyAnimation(effect, b"opacity", widget)
    anim.setDuration(ms)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    anim.setEasingCurve(QEasingCurve.Type.OutCubic)
    anim.finished.connect(lambda: widget.setGraphicsEffect(None))  # plain rendering afterwards
    anim.start()
    widget._nova_fade = anim
