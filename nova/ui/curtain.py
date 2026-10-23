"""Face curtain: covers the screen while nobody is at the PC and lifts when the camera recognises the owner.

This is privacy, not security. Windows only lets its own lock screen sign you in, so a normal app can never
unlock the PC with a face. The curtain hides what's on screen when you walk away and gets out of the way by
itself when you come back; after `curtain_lock_after_min` the camera guard hands over to the real Windows
lock screen (fingerprint / PIN), which is the part that actually protects the PC.

Escape hatches, so a dark room or a busy camera can never trap the user: Esc (or any click) dismisses it,
and core/sentry.py lifts it if the camera can't be read for BLIND_LIFT_S.
"""

from __future__ import annotations

import datetime as dt
import math
import time
from typing import Callable

from PySide6.QtCore import Qt, QRectF, QPointF, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from nova.ui.hud import CYAN, DIM, TEXT, _font

HINT = "Press Esc to dismiss"


class Curtain(QWidget):
    """Full-screen cover over every monitor, with a breathing ring and the clock."""

    dismissed = Signal()  # the user pressed Esc / clicked instead of being recognised

    def __init__(self, name: Callable[[], str], status: Callable[[], str] | None = None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.name = name
        self.status = status or (lambda: "")
        self._t0 = 0.0
        self._lifting = 0.0  # monotonic time the lift animation started (0 = not lifting)
        self.anim = QTimer(self)
        self.anim.timeout.connect(self.update)

    # ------------------------------------------------------------- show/hide

    def raise_curtain(self) -> None:
        if self.isVisible():
            return
        area = QGuiApplication.primaryScreen().virtualGeometry()  # cover every monitor
        self.setGeometry(area)
        self._t0, self._lifting = time.monotonic(), 0.0
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.OtherFocusReason)
        self.grabKeyboard()  # Esc must work even though nothing else has focus
        self.anim.start(40)

    def lift(self) -> None:
        """Fade out (the face was recognised), then hide."""
        if not self.isVisible() or self._lifting:
            return
        self._lifting = time.monotonic()

    def hide_now(self) -> None:
        self.anim.stop()
        self.releaseKeyboard()
        self._lifting = 0.0
        self.hide()

    # --------------------------------------------------------------- events

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.hide_now()
            self.dismissed.emit()

    def mousePressEvent(self, _e) -> None:
        self.hide_now()
        self.dismissed.emit()

    # -------------------------------------------------------------- drawing

    def paintEvent(self, _e) -> None:
        now = time.monotonic()
        if self._lifting:
            gone = (now - self._lifting) / 0.45
            if gone >= 1:
                self.hide_now()
                return
            self.setWindowOpacity(1 - gone)
        else:
            self.setWindowOpacity(min(1.0, (now - self._t0) / 0.4))
        t = now - self._t0
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(3, 7, 14))
        screen = QGuiApplication.primaryScreen().geometry()  # centre on the main monitor, not across both
        cx = screen.center().x() - self.x()
        cy = screen.center().y() - self.y()
        unit = min(screen.width(), screen.height())
        self._rings(p, cx, cy, unit * 0.11, t)
        p.setPen(TEXT)
        p.setFont(_font(unit * 0.055, True, mono=True))
        p.drawText(QRectF(cx - 400, cy - unit * 0.05, 800, unit * 0.08), Qt.AlignmentFlag.AlignCenter,
                   dt.datetime.now().strftime("%H:%M"))
        p.setPen(DIM)
        p.setFont(_font(unit * 0.014))
        p.drawText(QRectF(cx - 400, cy + unit * 0.035, 800, unit * 0.03), Qt.AlignmentFlag.AlignCenter,
                   dt.datetime.now().strftime("%A, %d %B").upper())
        p.setPen(CYAN)
        p.setFont(_font(unit * 0.016, True))
        p.drawText(QRectF(cx - 500, cy + unit * 0.19, 1000, unit * 0.04), Qt.AlignmentFlag.AlignCenter,
                   self.status() or f"{self.name().upper()} — LOOKING FOR YOU")
        p.setPen(QColor(120, 150, 180))
        p.setFont(_font(unit * 0.012))
        p.drawText(QRectF(cx - 500, cy + unit * 0.235, 1000, unit * 0.03), Qt.AlignmentFlag.AlignCenter, HINT)
        p.end()

    def _rings(self, p: QPainter, cx: float, cy: float, r: float, t: float) -> None:
        p.setBrush(Qt.BrushStyle.NoBrush)
        for i, (scale, width, speed, span) in enumerate(((1.0, 3, 0.25, 110), (1.18, 2, -0.4, 60),
                                                         (1.36, 1, 0.15, 200))):
            rr = r * scale * (1 + 0.012 * math.sin(t * 1.6 + i))  # slow breathing
            colour = QColor(CYAN)
            colour.setAlpha(150 - i * 35)
            p.setPen(QPen(colour, width))
            start = (t * speed * 360) % 360
            p.drawArc(QRectF(cx - rr, cy - rr, rr * 2, rr * 2), int(start * 16), int(span * 16))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(5, 0, -1):  # soft glow where a face would appear
            c = QColor(CYAN)
            c.setAlpha(6 + i * 3)
            p.setBrush(c)
            p.drawEllipse(QPointF(cx, cy), r * 0.5 * i / 2.5, r * 0.5 * i / 2.5)
