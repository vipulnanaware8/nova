"""Floating command bar opened with the global hotkey (SRS IN-2)."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeyEvent
from PySide6.QtWidgets import QFrame, QLabel, QLineEdit, QVBoxLayout, QWidget

from nova.ui.theme import ACCENT, BORDER, MUTED, PANEL, TEXT

WIDTH = 640


class QuickInput(QWidget):
    submitted = Signal(str)

    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(WIDTH)

        frame = QFrame(self)
        frame.setObjectName("popup")
        self.input = QLineEdit()
        self.input.setPlaceholderText("Ask Nova anything...  (Enter to send, Esc to close)")
        self.input.setObjectName("bare")
        self.reply = QLabel()
        self.reply.setWordWrap(True)
        self.reply.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.reply.setStyleSheet("padding: 10px 14px; font-size: 11pt;")
        self.reply.hide()
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setStyleSheet("padding: 0 14px 8px;")
        self.status.hide()

        inner = QVBoxLayout(frame)
        inner.setContentsMargins(4, 4, 4, 4)
        inner.setSpacing(0)
        inner.addWidget(self.input)
        inner.addWidget(self.reply)
        inner.addWidget(self.status)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)

        self.input.returnPressed.connect(self._submit)
        self._hide_timer = QTimer(self, singleShot=True, timeout=self.hide)

    def open(self) -> None:
        self._hide_timer.stop()
        self.input.clear()
        self.reply.hide()
        self.status.hide()
        self.adjustSize()
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.center().x() - WIDTH // 2, geo.top() + int(geo.height() * 0.22))
        self.show()
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def set_status(self, text: str) -> None:
        if not self.isVisible():
            return
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.adjustSize()

    def show_reply(self, text: str) -> None:
        if not self.isVisible():
            return
        self.status.hide()
        self.reply.setText(text)
        self.reply.setVisible(bool(text))
        self.adjustSize()
        self.input.setFocus()
        # Close after a while unless the user keeps typing
        self._hide_timer.start(max(8000, len(text) * 70))

    def _submit(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self._hide_timer.stop()
        self.input.clear()
        self.reply.hide()
        self.set_status("Thinking...")
        self.submitted.emit(text)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.hide()
        else:
            super().keyPressEvent(e)
            self._hide_timer.stop()

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
