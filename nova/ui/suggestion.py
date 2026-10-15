"""Self-learning suggestion card: Accept creates the automation, Dismiss never shows it again."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from nova.ui.theme import ACCENT, MUTED, PANEL

WIDTH = 420


class SuggestionCard(QWidget):
    answered = Signal(bool)

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(WIDTH)
        frame = QFrame(self)
        frame.setObjectName("popupAccent")
        title = QLabel("💡 Nova noticed a routine")
        title.setObjectName("muted")
        title.setStyleSheet("font-size: 9pt;")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setStyleSheet("font-size: 11pt;")
        yes = QPushButton("Yes, automate it")
        yes.setObjectName("primary")
        no = QPushButton("No thanks")
        yes.clicked.connect(lambda: self._answer(True))
        no.clicked.connect(lambda: self._answer(False))
        buttons = QHBoxLayout()
        buttons.addStretch()
        buttons.addWidget(no)
        buttons.addWidget(yes)
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(18, 14, 18, 14)
        inner.addWidget(title)
        inner.addWidget(self.text)
        inner.addLayout(buttons)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)

    def ask(self, text: str) -> None:
        self.text.setText(text)
        self.adjustSize()
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.right() - WIDTH - 24, geo.bottom() - self.height() - 24)
        self.show()

    def _answer(self, ok: bool) -> None:
        self.hide()
        self.answered.emit(ok)
