"""Reusable glass widgets: sidebar navigation, chat bubbles, animated voice orb, home screen."""

from __future__ import annotations

import html
import math
import random
import time
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import (
    QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy,
    QStackedWidget, QVBoxLayout, QWidget,
)

from nova.ui import particles, theme
from nova.ui.glass import fade_in_child
from nova.ui.icons import IconButton, IconLabel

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

    def addTab(self, widget: QWidget, label: str, icon: str, subtitle: str = "") -> int:
        """icon = a name from nova/ui/icons.py. With a subtitle the page gets the common heading."""
        index = self.stack.addWidget(self._with_heading(widget, label, subtitle) if subtitle else widget)
        button = IconButton(icon, f"  {label}", objectName="nav")
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.group.addButton(button, index)
        self._buttons_box.addWidget(button)
        if index == 0:
            button.setChecked(True)
        return index

    @staticmethod
    def _with_heading(widget: QWidget, title: str, subtitle: str) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 18, 0, 0)
        lay.setSpacing(0)
        for text, name in ((title, "h1"), (subtitle, "muted")):
            label = QLabel(text, objectName=name)
            label.setContentsMargins(22, 0, 22, 0)
            lay.addWidget(label)
        lay.addWidget(widget, 1)
        return page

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

    def add_files(self, who: str, paths: list[str]) -> None:
        """Attached files (user) or created files (Nova): picture previews + file names, click to open."""
        mine = who == "user"
        bubble = QFrame(objectName="bubbleUser" if mine else "bubbleNova")
        b = QVBoxLayout(bubble)
        b.setContentsMargins(10, 10, 10, 10)
        b.setSpacing(6)
        for path in paths:
            b.addWidget(FileTile(path, big=not mine))
        bubble.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        holder = QWidget()
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 0, 0)
        col.addWidget(bubble, 0, Qt.AlignmentFlag.AlignRight if mine else Qt.AlignmentFlag.AlignLeft)
        self.box.insertWidget(self.box.count() - 1, holder)
        fade_in_child(holder)


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}


def file_icon(path: str) -> str:
    """Name of the line icon for this kind of file."""
    from pathlib import Path

    ext = Path(path).suffix.lower()
    for icon, exts in (("image", IMAGE_SUFFIXES | {".heic", ".tif", ".tiff"}),
                       ("text", {".pdf", ".docx", ".doc", ".odt", ".rtf", ".txt", ".md"}),
                       ("table", {".xlsx", ".xls", ".csv", ".ods", ".tsv"}), ("slides", {".pptx", ".ppt", ".odp"}),
                       ("music", {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac", ".opus"}),
                       ("video", {".mp4", ".mov", ".avi", ".mkv", ".webm"})):
        if ext in exts:
            return icon
    return "file"


class FileTile(QWidget):
    """A picture preview (or icon + name) that opens the file when clicked."""

    def __init__(self, path: str, big: bool = False):
        super().__init__()
        from pathlib import Path

        from PySide6.QtGui import QPixmap

        self.path = path
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"{path}\nClick to open")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        p = Path(path)
        pix = QPixmap(path) if p.suffix.lower() in IMAGE_SUFFIXES else QPixmap()
        if not pix.isNull():
            side = 380 if big else 200
            img = QLabel()
            img.setPixmap(pix.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                                     Qt.TransformationMode.SmoothTransformation))
            lay.addWidget(img)
        size = p.stat().st_size if p.exists() else 0
        name = QLabel(p.name + (f"   · {size / 1024 / 1024:.1f} MB" if size > 1_000_000
                                                          else f"   · {size // 1024 or 1} KB" if size else ""))
        name.setObjectName("bubbleMeta")
        line = QHBoxLayout()
        line.addWidget(IconLabel(file_icon(path), color="" if big else "#ffffff"))  # small tiles sit in the blue bubble
        line.addWidget(name, 1)
        lay.addLayout(line)
        if big:
            folder = QPushButton("Show in folder")
            folder.setCursor(Qt.CursorShape.PointingHandCursor)
            folder.clicked.connect(self._show_in_folder)
            lay.addWidget(folder, 0, Qt.AlignmentFlag.AlignLeft)

    def mouseReleaseEvent(self, _e) -> None:
        import os

        try:
            os.startfile(self.path)  # noqa: S606 - opens with the user's default app
        except OSError:
            pass

    def _show_in_folder(self) -> None:
        import subprocess

        subprocess.Popen(["explorer", "/select,", self.path])  # noqa: S603,S607


class ChatInput(QLineEdit):
    """Chat line that also accepts pasted files and pictures (Ctrl+V)."""

    files_pasted = Signal(list)

    def keyPressEvent(self, e) -> None:
        from PySide6.QtGui import QKeySequence
        from PySide6.QtWidgets import QApplication

        if e.matches(QKeySequence.StandardKey.Paste):
            mime = QApplication.clipboard().mimeData()
            files = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()] if mime.hasUrls() else []
            if files:
                self.files_pasted.emit(files)
                return
            if mime.hasImage() and not mime.hasText():
                self.files_pasted.emit([save_pasted_image(mime.imageData())])
                return
        super().keyPressEvent(e)


def save_pasted_image(image) -> str:
    """Pasted screenshots become a PNG in %APPDATA%\\Nova\\attachments."""
    from nova.config import APP_DIR

    folder = APP_DIR / "attachments"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"pasted_{time.strftime('%Y%m%d_%H%M%S')}.png"
    image.save(str(path), "PNG")
    return str(path)


class DropArea(QWidget):
    """A page that accepts files dragged in from Explorer."""

    files_dropped = Signal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasUrls() or e.mimeData().hasImage():
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        mime = e.mimeData()
        files = [u.toLocalFile() for u in mime.urls() if u.isLocalFile()]
        if not files and mime.hasImage():
            files = [save_pasted_image(mime.imageData())]
        if files:
            self.files_dropped.emit(files)
            e.acceptProposedAction()


class AttachmentBar(QWidget):
    """Chips for the files waiting to be sent with the next message (× removes one)."""

    changed = Signal()

    def __init__(self):
        super().__init__()
        self.files: list[str] = []
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(4, 0, 4, 0)
        self.row.setSpacing(6)
        self.row.addStretch()
        self.setVisible(False)

    def add(self, paths: list[str]) -> None:
        from pathlib import Path

        for p in paths:
            if Path(p).is_file() and p not in self.files:
                self.files.append(p)
        self._rebuild()

    def take(self) -> list[str]:
        files, self.files = self.files, []
        self._rebuild()
        return files

    def _rebuild(self) -> None:
        from pathlib import Path

        while self.row.count() > 1:
            w = self.row.takeAt(0).widget()
            if w:
                w.deleteLater()
        for p in self.files:
            chip = IconButton(file_icon(p), f"{Path(p).name[:28]}   ×", size=16, objectName="chip")
            chip.setToolTip(f"{p}\nClick to remove")
            chip.clicked.connect(lambda _=False, path=p: self._remove(path))
            self.row.insertWidget(self.row.count() - 1, chip)
        self.setVisible(bool(self.files))
        self.changed.emit()

    def _remove(self, path: str) -> None:
        self.files.remove(path)
        self._rebuild()


# --------------------------------------------------------------- voice orb


class VoiceOrb(QWidget):
    """Nova's particle core (nova/ui/particles.py), or a glowing orb with a ring of bars when the graphics card
    can't draw it. Both move with the voice.
    level_source() should return 0..1 (mic while listening, Nova's audio while speaking)."""

    clicked = Signal()

    def __init__(self, size: int = 180, compact: bool = False, wide: bool = False):
        super().__init__()
        if wide:  # fills the row, so orbits and dust have room around the core
            self.setMinimumHeight(size)
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            self.setFixedSize(size, size)
        self.motion = particles.Motion()
        self.compact = compact
        self.state = "idle"  # idle | listening | thinking | speaking
        self.level_source: Callable[[], float] = lambda: 0.0
        self._levels = [0.0] * 48
        self._t0 = time.monotonic()
        self._timer = QTimer(self, interval=33, timeout=self._tick)  # runs only while the orb is on the screen
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_state(self, state: str) -> None:
        self.state = state

    def showEvent(self, e) -> None:
        self._timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:
        self._timer.stop()
        particles.release(self.motion)
        super().hideEvent(e)

    def _tick(self) -> None:
        # Smooth while something happens, calmer when idle, slow behind other windows
        interval = 16 if self.state != "idle" else 33 if self.isActiveWindow() else 66
        if self._timer.interval() != interval:
            self._timer.setInterval(interval)
        self.update()

    def _paint_particles(self) -> bool:
        r = particles.renderer()
        if r is None:
            return False
        ratio = self.devicePixelRatioF()
        h = max(1, round(self.height() * ratio))
        w = max(1, min(round(self.width() * ratio), round(h * 2.2)))  # nothing to see further out
        light = self.palette().color(self.foregroundRole()).lightness() < 128  # dark text = light theme
        level = self.level_source() if self.state in ("listening", "speaking") else 0.0
        self.motion.step(self.state, level, light)
        radius = min(w, h) * 0.27
        try:
            image = r.render(QSize(w, h), QPointF(w / 2, h / 2), radius, self.motion, light=light)
        except Exception as e:
            particles.fail(e)
            return False
        p = QPainter(self)
        c = QPointF(self.width() / 2, self.height() / 2)
        glow_r = radius / ratio * (1.75 + self.motion.energy * 0.3)
        glow = QRadialGradient(c, glow_r)
        color = QColor.fromRgbF(*(float(x) for x in self.motion.a))
        for at, strength in ((0.0, 0.34), (0.45, 0.13), (1.0, 0.0)):
            color.setAlphaF(min(1.0, strength * (0.8 + self.motion.energy) * (0.6 if light else 1.0)))
            glow.setColorAt(at, color)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(c, glow_r, glow_r)
        p.drawImage(QRectF(c.x() - w / ratio / 2, 0, w / ratio, self.height()), image)
        p.end()
        return True

    def mousePressEvent(self, _e) -> None:
        self.clicked.emit()

    def paintEvent(self, _e) -> None:
        if not self.compact and self._paint_particles():
            return
        t = time.monotonic() - self._t0
        w = min(self.width(), self.height())
        c = QPointF(self.width() / 2, self.height() / 2)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = {"listening": ("#5fd4ff", "#2a6ff0"), "thinking": ("#bf5af2", "#5e5ce6"),
                  "speaking": ("#30d158", "#64d2ff")}.get(self.state, ("#5fd4ff", "#2a6ff0"))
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
    ("calendar", "My day", "What's on my calendar today and do I have any reminders?"),
    ("list", "What did I do today?", "What did I do today?"),
    ("music", "Play music", "Play some relaxing music on YouTube"),
    ("pause", "Pause / play", "pause"),
    ("lock", "Lock PC", "lock my pc"),
    ("wave", "Live talk", "live mode"),
    ("moon", "Dark mode", "dark mode on"),
    ("clock", "10-min timer", "set a timer for 10 minutes"),
]


class HomePage(QWidget):
    """Greeting, live orb, today's summary and one-tap quick actions."""

    action = Signal(str)
    orb_clicked = Signal()
    asked = Signal()  # typed on the Home page: show the chat, where the answer appears

    def __init__(self, user_name: Callable[[], str], hint: Callable[[], str] = lambda: "Tap the core to talk"):
        """hint() = how to wake Nova, shown while there is no status to show."""
        super().__init__()
        self.user_name, self.hint = user_name, hint
        self._status = ""
        outer = QVBoxLayout(self)
        outer.setContentsMargins(28, 12, 28, 20)
        outer.setSpacing(10)

        self.orb = VoiceOrb(230, wide=True)
        self.orb.clicked.connect(self.orb_clicked)
        outer.addWidget(self.orb, 1)
        self.greeting = QLabel(objectName="h1")
        self.status = QLabel("", objectName="muted")
        for label in (self.greeting, self.status):
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            outer.addWidget(label)
        ask = QHBoxLayout()
        self.ask = QLineEdit(objectName="chatInput", placeholderText="Ask Nova anything…")
        self.ask.setMaximumWidth(620)
        self.ask.returnPressed.connect(self._ask)
        mic = IconButton("mic", objectName="round")
        mic.setProperty("primary", True)
        mic.setToolTip("Talk to Nova")
        mic.clicked.connect(self.orb_clicked)
        ask.addStretch(1)
        ask.addWidget(self.ask, 6)
        ask.addWidget(mic)
        ask.addStretch(1)
        outer.addLayout(ask)

        # today card
        today = QFrame(objectName="card")
        tl = QHBoxLayout(today)
        tl.setContentsMargins(18, 12, 18, 12)
        tl.setSpacing(24)
        left = QVBoxLayout()
        left.setSpacing(0)
        left.addWidget(QLabel("TODAY", objectName="h2"))
        self.active = QLabel("–", objectName="big")
        self.active_note = QLabel("active at the PC", objectName="muted")
        self.next_reminder = QLabel("", objectName="muted")
        for label in (self.active, self.active_note, self.next_reminder):
            left.addWidget(label)
        left.addStretch()
        tl.addLayout(left)
        self.bars = QVBoxLayout()
        self.bars.setSpacing(4)
        tl.addLayout(self.bars, 1)
        outer.addWidget(today)

        # quick actions
        outer.addWidget(QLabel("QUICK ACTIONS", objectName="h2"))
        grid = QGridLayout()
        grid.setSpacing(10)
        for i, (icon, label, command) in enumerate(QUICK_ACTIONS):
            b = IconButton(icon, f"  {label}", objectName="quick")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=command: self.action.emit(c))
            grid.addWidget(b, i // 4, i % 4)
        outer.addLayout(grid)

        self._timer = QTimer(self, interval=60_000, timeout=self.refresh)
        self._timer.start()
        self.refresh()

    def refresh(self) -> None:
        import datetime as dt

        from nova.core import storage
        from nova.core.activity import day_summary

        hour = dt.datetime.now().hour
        part = "evening" if hour < 4 else "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
        name = self.user_name().strip()
        self.greeting.setText(f"Good {part}{', ' + name if name else ''}")
        self.set_status(self._status)  # the wake settings may have changed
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
            f"Next: {rows[0]['text']} at {time.strftime('%I:%M %p', time.localtime(rows[0]['due_at'])).lstrip('0')}"
            if rows else "")
        self.next_reminder.setVisible(bool(rows))

    def set_status(self, text: str) -> None:
        self._status = text
        self.status.setText(text or self.hint())

    def _ask(self) -> None:
        text = self.ask.text().strip()
        if text:
            self.ask.clear()
            self.action.emit(text)
            self.asked.emit()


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
        grad.setColorAt(0, QColor(theme.ACCENT_2))
        grad.setColorAt(1, QColor(theme.ACCENT))
        p.setBrush(grad)
        p.drawRoundedRect(fill, 4, 4)
        p.setPen(text_color)
        p.drawText(QRectF(track.right() + 10, 0, 70, self.height()), Qt.AlignmentFlag.AlignVCenter,
                   f"{self.minutes} min")
        p.end()


class SpaceBackground(QWidget):
    """Deep blue sky with faint stars behind every page (pale blue in the light theme). Drawn once per size."""

    def __init__(self):
        super().__init__()
        self._sky: tuple | None = None  # (what it was drawn for, picture)

    def paintEvent(self, _e) -> None:
        ratio = self.devicePixelRatioF()
        key = (self.width(), self.height(), ratio, theme.current, theme.glass_on)
        if self._sky is None or self._sky[0] != key:
            self._sky = (key, self._draw(ratio))
        p = QPainter(self)
        p.drawPixmap(0, 0, self._sky[1])
        p.end()

    def _draw(self, ratio: float):
        from PySide6.QtGui import QLinearGradient, QPixmap

        w, h, dark = self.width(), self.height(), theme.current == "dark"
        pix = QPixmap(QSize(max(1, round(w * ratio)), max(1, round(h * ratio))))
        pix.setDevicePixelRatio(ratio)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        area = QRectF(0, 0, w, h)
        base = QLinearGradient(0, 0, w * 0.4, h)
        for at, color in ((0, "#0a1430"), (0.5, "#060b1a"), (1, "#03060f")) if dark else (
                (0, "#e6efff"), (1, "#f5f8fd")):
            c = QColor(color)
            c.setAlphaF(0.90 if theme.glass_on else 1.0)  # Windows' blur shows through a little
            base.setColorAt(at, c)
        p.fillRect(area, base)
        for x, y, r, color, strength in ((0.62, 0.18, 0.55, "#1c62c8", 0.26), (0.05, 0.95, 0.50, "#3b3fc4", 0.20),
                                         (1.0, 0.85, 0.40, "#0f8bb0", 0.14)):
            cloud = QRadialGradient(QPointF(w * x, h * y), max(w, h) * r)
            c = QColor(color)
            c.setAlphaF(strength if dark else strength * 0.45)
            cloud.setColorAt(0, c)
            c.setAlpha(0)
            cloud.setColorAt(1, c)
            p.fillRect(area, cloud)
        if dark:
            rng = random.Random(4)  # the same sky every time
            p.setPen(Qt.PenStyle.NoPen)
            for _ in range(w * h // 5200):
                r = 0.4 + rng.random() ** 3 * 1.1
                p.setBrush(QColor(200, 225, 255, int(30 + rng.random() ** 2 * 150)))
                p.drawEllipse(QPointF(rng.random() * w, rng.random() * h), r, r)
        p.end()
        return pix


def random_level() -> float:
    """Fallback 'speaking' level when Nova's audio level isn't known."""
    return 0.35 + random.random() * 0.4
