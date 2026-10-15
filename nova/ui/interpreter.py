"""Always-on-top panel for the live interpreter: what was heard and its translation, in big text."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from nova.ui.theme import ACCENT, MUTED, PANEL, TEXT

WIDTH = 760
NAMES = {"en": "English", "hi": "हिन्दी", "mr": "मराठी"}


class InterpreterPanel(QWidget):
    stop_clicked = Signal()

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(WIDTH)
        frame = QFrame(self)
        frame.setObjectName("popupAccent")
        self.pair = QLabel()
        self.pair.setObjectName("muted")
        self.pair.setStyleSheet("font-size: 10pt;")
        self.status = QLabel("Listening… speak one sentence at a time")
        self.status.setObjectName("muted")
        self.status.setStyleSheet("font-size: 10pt;")
        stop = QPushButton("Stop")
        stop.setObjectName("danger")
        stop.clicked.connect(self.stop_clicked)
        top = QHBoxLayout()
        top.addWidget(self.pair)
        top.addStretch()
        top.addWidget(self.status)
        top.addWidget(stop)

        self.heard = QLabel()
        self.heard.setWordWrap(True)
        self.heard.setObjectName("muted")
        self.heard.setStyleSheet("font-size: 13pt;")
        self.translation = QLabel()
        self.translation.setWordWrap(True)
        self.translation.setStyleSheet("font-size: 22pt; font-weight: 600;")

        inner = QVBoxLayout(frame)
        inner.setContentsMargins(20, 14, 20, 18)
        inner.addLayout(top)
        inner.addWidget(self.heard)
        inner.addWidget(self.translation)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)

    def open(self, a: str, b: str) -> None:
        self.pair.setText(f"Interpreter  ·  {NAMES.get(a, a)} ⇄ {NAMES.get(b, b)}")
        self.heard.setText("")
        self.translation.setText("")
        self.status.setText("Listening… speak one sentence at a time")
        self.adjustSize()
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.center().x() - WIDTH // 2, geo.top() + 40)
        self.show()
        self.raise_()

    def update_text(self, heard: str, translation: str, status: str) -> None:
        if heard:
            self.heard.setText(heard)
        self.translation.setText(translation)
        self.status.setText(status)
        self.adjustSize()
