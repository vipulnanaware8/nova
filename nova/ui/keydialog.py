"""After sign-in: "Connect your AI" - paste a key from any AI company; Nova works out which one it is,
checks it online and picks a model (core/aikeys.py)."""

from __future__ import annotations

import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QPushButton, QVBoxLayout

from nova.core import aikeys
from nova.ui import theme
from nova.ui import glass
from nova.ui.login import BUTTON
from nova.ui.widgets import VoiceOrb

COMPANIES = "OpenAI · Claude · Gemini · Groq · NVIDIA · OpenRouter · Grok · DeepSeek · Mistral · " \
            "Together · Fireworks · Perplexity · Cerebras · Hugging Face"


class KeyCheck:
    """Runs aikeys.add in a thread (it calls the provider's API); poll .done / .result / .error."""

    def __init__(self, settings, key: str):
        self.done = False
        self.result: dict | None = None
        self.error = ""

        def work():
            try:
                self.result = aikeys.add(settings, key)
            except aikeys.KeyError_ as e:
                self.error = str(e)
            except Exception as e:  # never leave the dialog stuck on "Checking..."
                self.error = f"Couldn't check the key ({type(e).__name__})."
            self.done = True

        threading.Thread(target=work, daemon=True).start()


class KeyDialog(QDialog):
    """Modal. accept() once a key works (self.added = {"provider", "model", "name"}); reject() = skipped."""

    def __init__(self, settings, dark: bool = True):
        super().__init__()
        self.settings = settings
        self.added: dict | None = None
        self._check: KeyCheck | None = None
        self.setWindowTitle("Nova")
        self.setMinimumSize(440, 560)
        self.setObjectName("loginPage")

        orb = VoiceOrb(120)
        orb.state = "idle"
        title = QLabel("Connect your AI")
        title.setStyleSheet("font-size: 22pt; font-weight: 700;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel("Paste an API key from any AI company. Nova works out which one it is.")
        sub.setObjectName("muted")
        sub.setWordWrap(True)
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        which = QLabel(COMPANIES)
        which.setObjectName("muted")
        which.setWordWrap(True)
        which.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.key = QLineEdit()
        self.key.setEchoMode(QLineEdit.EchoMode.Password)
        self.key.setPlaceholderText("Paste your API key")
        self.key.returnPressed.connect(self._connect)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setStyleSheet(BUTTON.format(bg=theme.ACCENT, fg="white", border="none", hover=theme.ACCENT_HOVER))
        self.connect_btn.clicked.connect(self._connect)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setObjectName("muted")
        note = QLabel("The key is stored in Windows Credential Manager. You can add more keys later in "
                      "Settings; Nova switches to the next one if a service fails.")
        note.setObjectName("muted")
        note.setWordWrap(True)
        note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        skip = QPushButton("Skip for now")
        skip.setFlat(True)
        skip.clicked.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 30, 40, 26)
        lay.setSpacing(12)
        lay.addWidget(orb, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addWidget(which)
        lay.addSpacing(10)
        lay.addWidget(self.key)
        lay.addWidget(self.connect_btn)
        lay.addWidget(self.status)
        lay.addStretch()
        lay.addWidget(note)
        lay.addWidget(skip)

        self._timer = QTimer(self, interval=200, timeout=self._poll)
        glass.apply_glass(self, dark)

    def _connect(self) -> None:
        key = self.key.text().strip()
        if not key or self._check is not None:
            return
        self.connect_btn.setEnabled(False)
        self.status.setText("Checking the key…")
        self._check = KeyCheck(self.settings, key)
        self._timer.start()

    def _poll(self) -> None:
        check = self._check
        if check is None or not check.done:
            return
        self._timer.stop()
        self._check = None
        self.connect_btn.setEnabled(True)
        if check.error:
            self.status.setText(check.error)
            return
        self.added = check.result
        self.status.setText(f"Connected to {check.result['name']}.")
        self.key.clear()
        QTimer.singleShot(700, self.accept)
