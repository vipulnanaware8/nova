"""Always-on-top confirmation card for "ask" actions (SRS SF-2, SF-3)."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from nova.ui.theme import BORDER, MUTED, PANEL

WIDTH = 420


class ConfirmCard(QWidget):
    answered = Signal(bool)

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(WIDTH)
        frame = QFrame(self)
        frame.setObjectName("popupWarn")
        title = QLabel("Nova needs your permission")
        title.setObjectName("muted")
        title.setStyleSheet("font-size: 9pt;")
        self.question = QLabel()
        self.question.setWordWrap(True)
        self.question.setStyleSheet("font-size: 12pt;")
        hint = QLabel("You can also say \"yes\" or \"no\".")
        hint.setObjectName("muted")
        hint.setStyleSheet("font-size: 9pt;")
        allow = QPushButton("Allow")
        allow.setObjectName("primary")
        deny = QPushButton("Deny")
        allow.clicked.connect(lambda: self._answer(True))
        deny.clicked.connect(lambda: self._answer(False))

        buttons = QHBoxLayout()
        buttons.addWidget(hint)
        buttons.addStretch()
        buttons.addWidget(deny)
        buttons.addWidget(allow)
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(18, 14, 18, 14)
        inner.addWidget(title)
        inner.addWidget(self.question)
        inner.addLayout(buttons)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)

    def ask(self, question: str) -> None:
        self.question.setText(question)
        self.adjustSize()
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.right() - WIDTH - 24, geo.bottom() - self.height() - 24)
        self.show()
        self.raise_()

    def _answer(self, ok: bool) -> None:
        self.hide()
        self.answered.emit(ok)
