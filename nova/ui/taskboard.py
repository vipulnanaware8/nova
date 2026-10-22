"""Live task board (CE-2): shows Nova's steps for multi-step requests, beside the orb."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from nova.ui.theme import ACCENT, BORDER, MUTED, PANEL, TEXT

WIDTH = 340
MAX_ROWS = 8

FRIENDLY = {
    "search_files": "Searching files", "open_app": "Opening app", "open_path": "Opening file",
    "move_or_rename": "Moving file", "set_volume": "Setting volume", "gmail_search": "Checking Gmail",
    "gmail_read": "Reading email", "gmail_send": "Sending email", "gcal_list_events": "Checking calendar",
    "gcal_create_event": "Creating event", "outlook_search_mail": "Checking Outlook",
    "outlook_send_mail": "Sending email", "set_reminder": "Setting reminder", "remember": "Saving to memory",
    "recall": "Checking memory", "look_at_screen": "Looking at the screen", "whatsapp_send": "Sending WhatsApp",
    "telegram_send": "Sending Telegram", "daily_journal": "Gathering today's activity",
    "web_search": "Searching the web", "create_automation": "Creating automation",
    "run_command": "Running a command", "run_python": "Running a Python script",
    "delegate_tasks": "Helpers working in parallel", "deep_research": "Deep Research (about a minute)", "phone_action": "Doing it on your phone", "search_past_chats": "Searching past chats",
}


def step_label(tool_name: str) -> str:
    if tool_name in FRIENDLY:
        return FRIENDLY[tool_name]
    if tool_name.startswith("mcp_"):
        return "Plug-in: " + tool_name.split("_", 2)[-1].replace("_", " ")
    return tool_name.replace("_", " ").capitalize()


class TaskBoard(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedWidth(WIDTH)
        frame = QFrame(self)
        frame.setObjectName("popup")
        self.title = QLabel("Working on it…")
        self.title.setObjectName("muted")
        self.title.setStyleSheet("font-size: 9pt;")
        self.rows = QVBoxLayout()
        self.rows.setSpacing(2)
        inner = QVBoxLayout(frame)
        inner.setContentsMargins(14, 10, 14, 12)
        inner.addWidget(self.title)
        inner.addLayout(self.rows)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(frame)
        self.steps: list[tuple[str, str]] = []  # (label, state: running|done|failed)
        self._hide = QTimer(self, singleShot=True)
        self._hide.timeout.connect(self.hide)

    def reset(self) -> None:
        self.steps = []
        self._hide.stop()
        self.hide()

    def step_started(self, tool_name: str) -> None:
        self.steps.append((step_label(tool_name), "running"))
        self._render()

    def step_finished(self, ok: bool) -> None:
        for i in range(len(self.steps) - 1, -1, -1):
            if self.steps[i][1] == "running":
                self.steps[i] = (self.steps[i][0], "done" if ok else "failed")
                break
        self._render()

    def finished(self) -> None:
        if self.isVisible():
            self.title.setText("Done")
            self._hide.start(4000)

    def _render(self) -> None:
        if len(self.steps) < 2:  # only for multi-step requests
            return
        while self.rows.count():
            w = self.rows.takeAt(0).widget()
            if w:
                w.deleteLater()
        icons = {"running": f"<span style='color:{ACCENT}'>●</span>", "done": "<span style='color:#34d399'>✓</span>",
                 "failed": "<span style='color:#f43f5e'>✗</span>"}
        for label, state in self.steps[-MAX_ROWS:]:
            row = QLabel(f"{icons[state]}&nbsp;&nbsp;{label}")
            row.setTextFormat(Qt.TextFormat.RichText)
            self.rows.addWidget(row)
        self.title.setText(f"Working on it… step {len(self.steps)}")
        self.adjustSize()
        geo = QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.center().x() + 90, geo.bottom() - self.height() - 30)  # right of the orb
        self.show()
