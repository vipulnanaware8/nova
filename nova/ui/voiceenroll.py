"""Voice ID setup: the owner reads a few sentences so Nova learns their voice."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

from nova.ui.theme import MUTED
from nova.voice.voiceid import ENROLL_SENTENCES


class VoiceEnrollDialog(QDialog):
    """Shows one sentence at a time; the controller records each and calls next_sentence()."""

    start_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Set up Voice ID")
        self.setMinimumWidth(520)
        self.info = QLabel("Nova will learn your voice so other people can only use harmless commands. "
                           "Read each sentence aloud in your normal voice. Audio stays on this PC.")
        self.info.setWordWrap(True)
        self.info.setObjectName("muted")
        self.sentence = QLabel("")
        self.sentence.setWordWrap(True)
        self.sentence.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.sentence.setStyleSheet("font-size: 16pt; font-weight: 600; padding: 18px;")
        self.status = QLabel("")
        self.status.setObjectName("muted")
        self.button = QPushButton("Start")
        self.button.setObjectName("primary")
        self.button.clicked.connect(self._start)
        layout = QVBoxLayout(self)
        layout.addWidget(self.info)
        layout.addWidget(self.sentence)
        layout.addWidget(self.status)
        layout.addWidget(self.button)

    def _start(self) -> None:
        self.button.setEnabled(False)
        self.start_requested.emit()

    def show_sentence(self, index: int) -> None:
        self.sentence.setText(f"“{ENROLL_SENTENCES[index]}”")
        self.status.setText(f"Sentence {index + 1} of {len(ENROLL_SENTENCES)} — read it now…")

    def show_status(self, text: str, done: bool = False) -> None:
        self.status.setText(text)
        if done:
            self.button.setText("Close")
            self.button.setEnabled(True)
            self.button.clicked.disconnect()
            self.button.clicked.connect(self.accept)
