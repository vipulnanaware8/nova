"""First screen of the desktop app (ChatGPT-style): Log in / Sign up opens Nova's login page in the
browser (Google, Microsoft, phone OTP or email + password via Firebase), then Nova opens.
Remembered until tray › Sign out."""

from __future__ import annotations

import webbrowser

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QDialog, QInputDialog, QLabel, QPushButton, QVBoxLayout

from nova.ui import theme
from nova.ui import glass
from nova.ui.widgets import VoiceOrb

BUTTON = ("QPushButton {{ background: {bg}; color: {fg}; border: {border}; border-radius: 22px; font-size: 15px; "
          "font-weight: 600; padding: 12px 18px; }} QPushButton:hover {{ background: {hover}; }}")


class LoginDialog(QDialog):
    """Modal. accept() once logged in; self.result_info = {"email", "name", "token"} (token = Nova Sync token)
    or {"skipped": True}."""

    def __init__(self, settings, dark: bool = True, port: int = 8765):
        super().__init__()
        self.settings = settings
        self.port = port
        self.result_info: dict | None = None
        self._nonce: str | None = None
        self.setWindowTitle("Nova")
        self.setMinimumSize(420, 600)
        self.setObjectName("loginPage")

        orb = VoiceOrb(150)
        orb.state = "idle"
        title = QLabel("Welcome to Nova")
        title.setObjectName("hello")
        title.setStyleSheet("font-size: 24pt; font-weight: 700;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub = QLabel("Log in or sign up to continue")
        sub.setObjectName("muted")
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.login_btn = QPushButton("Log in")
        self.login_btn.setStyleSheet(BUTTON.format(bg=theme.ACCENT, fg="white", border="none", hover=theme.ACCENT_HOVER))
        self.login_btn.clicked.connect(lambda: self._open("login"))
        self.signup_btn = QPushButton("Sign up for free")
        self.signup_btn.setStyleSheet(BUTTON.format(bg="transparent", fg="palette(text)", border="1px solid rgba(128,128,128,0.35)",
                                                    hover="rgba(118,118,128,0.15)"))
        self.signup_btn.clicked.connect(lambda: self._open("signup"))
        how = QLabel("Google · Microsoft · Phone · Email")
        how.setObjectName("muted")
        how.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setObjectName("muted")
        self.setup_btn = QPushButton("Set up login (paste Firebase config)…")
        self.setup_btn.clicked.connect(self._setup)
        self.skip_btn = QPushButton("Continue without an account")
        self.skip_btn.setFlat(True)
        self.skip_btn.clicked.connect(self._skip)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 34, 40, 30)
        lay.setSpacing(12)
        lay.addWidget(orb, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addWidget(title)
        lay.addWidget(sub)
        lay.addSpacing(16)
        lay.addWidget(self.login_btn)
        lay.addWidget(self.signup_btn)
        lay.addWidget(how)
        lay.addWidget(self.status)
        lay.addStretch()
        lay.addWidget(self.setup_btn)
        lay.addWidget(self.skip_btn)

        self._timer = QTimer(self, interval=1000, timeout=self._poll)
        self._refresh()
        glass.apply_glass(self, dark)

    def _refresh(self) -> None:
        ready = bool(self.settings.firebase_config.get("apiKey"))
        self.login_btn.setEnabled(ready)
        self.signup_btn.setEnabled(ready)
        self.setup_btn.setVisible(not ready)
        if not ready:
            self.status.setText("Login needs a free Firebase project first (one-time, 5 minutes).")

    def _setup(self) -> None:
        from nova.sync import login_page

        text, ok = QInputDialog.getMultiLineText(
            self, "Firebase config",
            "Firebase console → Project settings → Your apps → Web app → SDK setup → Config.\n"
            "Paste the whole  const firebaseConfig = { … }  block:")
        if not ok or not text.strip():
            return
        try:
            cfg = login_page.parse_config(text)
        except ValueError as e:
            self.status.setText(str(e))
            return
        self.settings.firebase_config = cfg
        self.settings.save()
        login_page.configure(cfg)
        self._refresh()
        self.status.setText(f"Login is set up (project {cfg['projectId']}). Click Log in.")

    def _open(self, mode: str) -> None:
        from nova.sync import login_page

        self._nonce = login_page.begin_desktop_login()
        webbrowser.open(f"http://localhost:{self.port}/login?desktop={self._nonce}&mode={mode}")
        self.status.setText("Finish logging in in your browser…")
        self._timer.start()

    def _poll(self) -> None:
        from nova.sync import login_page

        if not self._nonce:
            return
        result = login_page.desktop_result(self._nonce)
        if not result:
            return
        self._timer.stop()
        owner = (self.settings.owner_email or "").lower()
        if owner and result.get("email", "").lower() not in (owner, ""):
            self.status.setText(f"{result['email']} can't open this Nova — it belongs to {self.settings.owner_email}.")
            return
        self.result_info = result
        self.accept()

    def _skip(self) -> None:
        self.result_info = {"skipped": True, "email": "", "name": ""}
        self.accept()
