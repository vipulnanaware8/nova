"""Floating orb shown while Nova listens, thinks or speaks (SRS OUT-4), with a live voice waveform."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QVBoxLayout, QWidget

from nova.ui.glass import fade_in
from nova.ui.widgets import VoiceOrb

SIZE = 200


class OrbOverlay(QWidget):
    clicked = Signal()

    def __init__(self, speaking_level: Callable[[], float] = lambda: 0.0):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(SIZE, SIZE)
        self.setToolTip("Click to stop Nova")
        self.state = "hidden"
        self.level = 0.0
        self.speaking_level = speaking_level
        self.orb = VoiceOrb(SIZE)
        self.orb.level_source = self._current_level
        self.orb.clicked.connect(self.clicked)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.orb)
        self.home_orb: VoiceOrb | None = None  # the Home screen's orb mirrors this one

    def _current_level(self) -> float:
        return self.speaking_level() if self.state == "speaking" else self.level

    def mirror(self, orb: VoiceOrb) -> None:
        self.home_orb = orb
        orb.level_source = self._current_level

    def set_state(self, state: str) -> None:
        self.state = state
        shown = {"controlling": "thinking", "confirm": "thinking"}.get(state, state)
        self.orb.set_state(shown)
        if self.home_orb is not None:
            self.home_orb.set_state("idle" if state == "hidden" else shown)
        if state == "hidden":
            self.hide()
            return
        if not self.isVisible():
            self.place()
            self.show()
            fade_in(self, 160)

    def place(self) -> QPoint:
        """Move to the bottom centre of the screen. Returns the orb's centre there."""
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.center().x() - SIZE // 2, geo.bottom() - SIZE - 16)
        return self.geometry().center()

    def set_level(self, level: float) -> None:
        self.level = level
