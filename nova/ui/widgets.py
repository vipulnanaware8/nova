"""Reusable glass widgets: sidebar navigation, chat bubbles, animated voice orb, home screen."""

from __future__ import annotations

import html
import math
import random
import time
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton, QScrollArea, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget,
)

from nova.ui.glass import fade_in_child

# --------------------------------------------------------------- navigation


class NavTabs(QWidget):
    """Sidebar + page stack with a QTabWidget-like API (addTab, setCurrentIndex, currentChanged)."""

    currentChanged = Signal(int)

    def __init__(self, footer: QWidget | None = None):
        super().__init__()
        self.sidebar = QWidget(objectName="sidebar")
        self.sidebar.setFixedWidth(196)
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(12, 16, 12, 14)
        side.setSpacing(4)
        brand = QHBoxLayout()
        dot = VoiceOrb(size=30, compact=True)
        brand.addWidget(dot)
        name = QLabel("Nova", objectName="brand")
        brand.addWidget(name)
        brand.addStretch()
        side.addLayout(brand)
        side.addSpacing(14)
        self._buttons_box = QVBoxLayout()
        self._buttons_box.setSpacing(2)
        side.addLayout(self._buttons_box)
        side.addStretch()
        if footer is not None:
            side.addWidget(footer)
        self.stack = QStackedWidget()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.group.idClicked.connect(self.setCurrentIndex)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.stack, 1)

    def addTab(self, widget: QWidget, label: str, icon: str = "") -> int:
        index = self.stack.addWidget(widget)
        button = QPushButton(f"{icon}   {label}" if icon else label, objectName="nav")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.group.addButton(button, index)
        self._buttons_box.addWidget(button)
        if index == 0:
            button.setChecked(True)
        return index

    def setCurrentIndex(self, index: int) -> None:
        if index == self.stack.currentIndex():
            return
        self.stack.setCurrentIndex(index)
        self.group.button(index).setChecked(True)
        fade_in_child(self.stack.currentWidget(), 180)
        self.currentChanged.emit(index)

    def currentIndex(self) -> int:
        return self.stack.currentIndex()


# ------------------------------------------------------------------- chat


class ChatView(QScrollArea):
    """Rounded chat bubbles that fade in; user on the right, Nova on the left."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        self.box = QVBoxLayout(inner)
        self.box.setContentsMargins(18, 14, 18, 14)
        self.box.setSpacing(10)
        self.box.addStretch()
        self.setWidget(inner)
        self.verticalScrollBar().rangeChanged.connect(lambda lo, hi: self.verticalScrollBar().setValue(hi))

    def add(self, who: str, text: str, meta: str) -> None:
        mine = who == "user"
        bubble = QFrame(objectName="bubbleUser" if mine else "bubbleNova")
        b = QVBoxLayout(bubble)
        b.setContentsMargins(14, 10, 14, 10)
        label = QLabel(html.escape(text).replace("\n", "<br>"))
        label.setTextFormat(Qt.TextFormat.RichText)
        label.setWordWrap(True)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        # Size the bubble to its text (up to 520 px), then let long text wrap inside it.
        # Polish first so the stylesheet's font size is applied before measuring.
        bubble.ensurePolished()
        label.ensurePolished()
        widest = max((label.fontMetrics().horizontalAdvance(line) for line in text.splitlines() or [""]), default=0)
        label.setMinimumWidth(min(520, int(widest * 1.04) + 10))
        b.addWidget(label)
        bubble.setMaximumWidth(560)
        bubble.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        meta_label = QLabel(meta, objectName="bubbleMeta")
        col = QVBoxLayout()
        col.setSpacing(3)
        col.addWidget(meta_label, 0, Qt.AlignmentFlag.AlignRight if mine else Qt.AlignmentFlag.AlignLeft)
        col.addWidget(bubble, 0, Qt.AlignmentFlag.AlignRight if mine else Qt.AlignmentFlag.AlignLeft)
        holder = QWidget()
        holder.setLayout(col)
        self.box.insertWidget(self.box.count() - 1, holder)
        fade_in_child(holder)
        if not mine and len(text) > 2:
            self._type_out(label, text)

    def _type_out(self, label: QLabel, text: str) -> None:
        """Nova's replies appear word by word (the bubble is already sized for the full text)."""
        import re

        from PySide6.QtCore import QTimer

        words = re.split(r"(\s+)", text)
        state = {"n": 0}
        timer = QTimer(label)

        def tick():
            state["n"] = min(len(words), state["n"] + 2)
            label.setText(html.escape("".join(words[:state["n"]])).replace("\n", "<br>"))
            if state["n"] >= len(words):
                timer.stop()

        label.setText("")
        timer.timeout.connect(tick)
        timer.start(28)


# --------------------------------------------------------------- voice orb


class VoiceOrb(QWidget):
    """Glowing orb with a ring of bars that move with the voice.
    level_source() should return 0..1 (mic while listening, Nova's audio while speaking)."""

    clicked = Signal()

    def __init__(self, size: int = 180, compact: bool = False):
        super().__init__()
        self.setFixedSize(size, size)
        self.compact = compact
        self.state = "idle"  # idle | listening | thinking | speaking
        self.level_source: Callable[[], float] = lambda: 0.0
        self._levels = [0.0] * 48
        self._t0 = time.monotonic()
        self._timer = QTimer(self, interval=33, timeout=self.update)
        self._timer.start()
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_state(self, state: str) -> None:
        self.state = state

    def mousePressEvent(self, _e) -> None:
        self.clicked.emit()

    def paintEvent(self, _e) -> None:
        t = time.monotonic() - self._t0
        w = self.width()
        c = QPointF(w / 2, w / 2)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = {"listening": ("#64d2ff", "#5e5ce6"), "thinking": ("#bf5af2", "#5e5ce6"),
                  "speaking": ("#30d158", "#64d2ff")}.get(self.state, ("#64d2ff", "#5e5ce6"))
        base = w * (0.30 if not self.compact else 0.40)
        breathe = math.sin(t * 2.0) * (w * 0.012)
        r = base + breathe

        # waveform ring
        if not self.compact and self.state in ("listening", "speaking"):
            level = max(0.0, min(1.0, self.level_source()))
            self._levels = self._levels[1:] + [level]
            pen = QPen(QColor(colors[0]))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setWidthF(max(2.0, w / 70))
            p.setPen(pen)
            n = len(self._levels)
            for i, lv in enumerate(self._levels):
                angle = 2 * math.pi * i / n - math.pi / 2
                wobble = 0.5 + 0.5 * math.sin(t * 7 + i * 0.7)
                length = w * 0.03 + w * 0.13 * lv * (0.55 + 0.45 * wobble)
                inner = r + w * 0.05
                p.drawLine(QPointF(c.x() + math.cos(angle) * inner, c.y() + math.sin(angle) * inner),
                           QPointF(c.x() + math.cos(angle) * (inner + length), c.y() + math.sin(angle) * (inner + length)))
        # glow
        glow = QRadialGradient(c, r * 1.8)
        g = QColor(colors[0])
        g.setAlpha(90)
        glow.setColorAt(0, g)
        g.setAlpha(0)
        glow.setColorAt(1, g)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, r * 1.8, r * 1.8)
        # core
        core = QRadialGradient(QPointF(c.x() - r * 0.35, c.y() - r * 0.35), r * 1.5)
        core.setColorAt(0, QColor("#ffffff"))
        core.setColorAt(0.25, QColor(colors[0]))
        core.setColorAt(1, QColor(colors[1]))
        p.setBrush(core)
        p.drawEllipse(c, r, r)
        if self.state == "thinking" and not self.compact:
            pen = QPen(QColor(255, 255, 255, 200), max(2.0, w / 80))
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rr = r + w * 0.06
            p.drawArc(QRectF(c.x() - rr, c.y() - rr, rr * 2, rr * 2), int(-t * 360 * 16) % (360 * 16), 90 * 16)
        p.end()


# ------------------------------------------------------------------- home


QUICK_ACTIONS = [
    ("📅", "My day", "What's on my calendar today and do I have any reminders?"),
    ("📝", "What did I do today?", "What did I do today?"),
    ("🎵", "Play music", "Play some relaxing music on YouTube"),
    ("⏸", "Pause / play", "pause"),
    ("🔒", "Lock PC", "lock my pc"),
    ("📸", "Screenshot", "take a screenshot"),
    ("🌙", "Dark mode", "dark mode on"),
    ("⏰", "10-min timer", "set a timer for 10 minutes"),
]


class HomePage(QWidget):
    """Greeting, live orb, today's summary and one-tap quick actions."""

    action = Signal(str)
    orb_clicked = Signal()

    def __init__(self, user_name: Callable[[], str]):
        super().__init__()
        self.user_name = user_name
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 24, 28, 24)
        outer.setSpacing(18)

        top = QHBoxLayout()
        left = QVBoxLayout()
        self.greeting = QLabel(objectName="h1")
        self.subtitle = QLabel("Say “Hey Nova” or tap the orb", objectName="muted")
        left.addStretch()
        left.addWidget(self.greeting)
        left.addWidget(self.subtitle)
        self.status = QLabel("", objectName="muted")
        left.addWidget(self.status)
        left.addStretch()
        top.addLayout(left, 1)
        self.orb = VoiceOrb(190)
        self.orb.clicked.connect(self.orb_clicked)
        top.addWidget(self.orb)
        outer.addLayout(top)

        # today card
        today = QFrame(objectName="card")
        tl = QVBoxLayout(today)
        tl.setContentsMargins(18, 14, 18, 16)
        tl.addWidget(QLabel("TODAY", objectName="h2"))
        row = QHBoxLayout()
        self.active = QLabel("–", objectName="big")
        row.addWidget(self.active)
        row.addSpacing(10)
        self.active_note = QLabel("active at the PC", objectName="muted")
        row.addWidget(self.active_note, 0, Qt.AlignmentFlag.AlignBottom)
        row.addStretch()
        self.next_reminder = QLabel("", objectName="muted")
        row.addWidget(self.next_reminder, 0, Qt.AlignmentFlag.AlignBottom)
        tl.addLayout(row)
        self.bars = QVBoxLayout()
        self.bars.setSpacing(6)
        tl.addLayout(self.bars)
        outer.addWidget(today)

        # quick actions
        outer.addWidget(QLabel("QUICK ACTIONS", objectName="h2"))
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (icon, label, command) in enumerate(QUICK_ACTIONS):
            b = QPushButton(f"{icon}  {label}", objectName="quick")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=command: self.action.emit(c))
            grid.addWidget(b, i // 4, i % 4)
        outer.addLayout(grid)
        outer.addStretch()

        self._timer = QTimer(self, interval=60_000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def refresh(self) -> None:
        import datetime as dt

        from nova.core import storage
        from nova.core.activity import day_summary

        hour = dt.datetime.now().hour
        part = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
        name = self.user_name().strip()
        self.greeting.setText(f"Good {part}{', ' + name if name else ''}")
        try:
            s = day_summary(dt.date.today().isoformat())
        except Exception:
            return
        m = s["active_minutes"]
        self.active.setText(f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min")
        while self.bars.count():
            item = self.bars.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        apps = [a for a in s["apps"] if a["minutes"]][:4]
        top = max([a["minutes"] for a in apps] or [1])
        for a in apps:
            self.bars.addWidget(_Bar(a["app"], a["minutes"], a["minutes"] / top))
        if not apps:
            self.bars.addWidget(QLabel("Your day's activity will show up here.", objectName="muted"))
        rows = storage.query("SELECT text, due_at FROM reminders WHERE active = 1 ORDER BY due_at LIMIT 1")
        self.next_reminder.setText(
            f"⏰ Next: {rows[0]['text']} at {time.strftime('%I:%M %p', time.localtime(rows[0]['due_at'])).lstrip('0')}"
            if rows else "")

    def set_status(self, text: str) -> None:
        self.status.setText(text)


class _Bar(QWidget):
    def __init__(self, label: str, minutes: int, fraction: float):
        super().__init__()
        self.label, self.minutes, self.fraction = label, minutes, max(0.03, fraction)
        self.setFixedHeight(22)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        text_color = self.palette().windowText().color()
        p.setPen(text_color)
        p.drawText(QRectF(0, 0, 130, self.height()), Qt.AlignmentFlag.AlignVCenter, self.label)
        track = QRectF(140, 7, max(10, self.width() - 220), 8)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(127, 127, 160, 50))
        p.drawRoundedRect(track, 4, 4)
        fill = QRectF(track.x(), track.y(), track.width() * self.fraction, track.height())
        from PySide6.QtGui import QLinearGradient

        grad = QLinearGradient(fill.topLeft(), fill.topRight())
        grad.setColorAt(0, QColor("#64d2ff"))
        grad.setColorAt(1, QColor("#5e5ce6"))
        p.setBrush(grad)
        p.drawRoundedRect(fill, 4, 4)
        p.setPen(text_color)
        p.drawText(QRectF(track.right() + 10, 0, 70, self.height()), Qt.AlignmentFlag.AlignVCenter,
                   f"{self.minutes} min")
        p.end()


def random_level() -> float:
    """Fallback 'speaking' level when Nova's audio level isn't known."""
    return 0.35 + random.random() * 0.4
