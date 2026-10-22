"""JARVIS-style HUD: a full-screen holographic status display and a small always-on corner widget.

Full screen (hotkey / "show HUD" / tray): rotating rings with the clock in the middle (they pulse while Nova
speaks), gauges for CPU, memory, disk and battery, network speed, internet + camera status, weather,
headlines, reminders and the guardian's latest warnings. Esc, a click or the hotkey closes it.
Corner widget: clock, CPU / memory bars, network speed, internet + camera status; drag to move,
double-click for the full HUD, right-click to hide.
"""

from __future__ import annotations

import datetime as dt
import math
import threading
import time
from typing import Callable

import psutil
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QMenu, QWidget

CYAN = QColor(100, 210, 255)
INDIGO = QColor(94, 92, 230)
AMBER = QColor(255, 159, 10)
RED = QColor(255, 69, 58)
GREEN = QColor(48, 209, 88)
TEXT = QColor(220, 240, 255)
DIM = QColor(140, 170, 200)


def level_color(pct: float) -> QColor:
    return RED if pct >= 90 else AMBER if pct >= 75 else CYAN


def rate(bps: float) -> str:
    if bps >= 2**20:
        return f"{bps / 2**20:.1f} MB/s"
    return f"{bps / 1024:.0f} KB/s"


class Stats:
    """Live numbers for both views, sampled once a second."""

    def __init__(self):
        self.cpu = self.ram = self.disk = 0.0
        self.disk_free = 0.0
        self.battery: tuple[float, bool] | None = None
        self.down = self.up = 0.0
        self._net = psutil.net_io_counters()
        self._at = time.monotonic()
        psutil.cpu_percent(None)
        self.timer = QTimer()
        self.timer.timeout.connect(self.sample)
        self.timer.start(1000)
        self.sample()

    def sample(self) -> None:
        self.cpu = psutil.cpu_percent(None)
        self.ram = psutil.virtual_memory().percent
        try:
            d = psutil.disk_usage("C:\\")
            self.disk, self.disk_free = d.percent, d.free / 2**30
        except OSError:
            pass
        bat = psutil.sensors_battery()
        self.battery = (bat.percent, bat.power_plugged) if bat else None
        net, now = psutil.net_io_counters(), time.monotonic()
        dt_s = max(0.2, now - self._at)
        self.down = (net.bytes_recv - self._net.bytes_recv) / dt_s
        self.up = (net.bytes_sent - self._net.bytes_sent) / dt_s
        self._net, self._at = net, now


class Feeds:
    """Slow data (weather, headlines), fetched in the background every 15 minutes while the HUD is used."""

    def __init__(self):
        self.weather = "Weather loading…"
        self.news: list[str] = []
        self._at = 0.0
        self._busy = False

    def refresh(self, force: bool = False) -> None:
        if self._busy or (not force and time.monotonic() - self._at < 900 and self._at):
            return
        self._busy = True
        threading.Thread(target=self._fetch, daemon=True).start()

    def _fetch(self) -> None:
        from nova.agents import live

        try:
            text = live.get_weather("", 1).text
            first = text.splitlines()[0]
            place = first.split(" (")[0].replace("Weather in ", "").split(",")[0]
            self.weather = place + ": " + first.split("): ", 1)[-1].split(", wind")[0]
            today = next((ln for ln in text.splitlines() if ln.startswith("Today:")), "")
            if today:
                self.weather += "\n" + today.replace("Today: ", "Today ").split(", sunrise")[0]
        except Exception as e:
            self.weather = f"Weather unavailable ({type(e).__name__})"
        try:
            lines = live.get_news("").text.splitlines()[1:6]
            self.news = [ln.split(". ", 1)[-1].rsplit(" (", 1)[0] for ln in lines if ln.strip()]
        except Exception:
            self.news = []
        self._at = time.monotonic()
        self._busy = False


def _font(size: float, bold: bool = False, mono: bool = False) -> QFont:
    f = QFont("Consolas" if mono else "Segoe UI")
    f.setPointSizeF(size)
    f.setBold(bold)
    return f


class HudOverlay(QWidget):
    """Full-screen holographic display."""

    closed = Signal()

    def __init__(self, stats: Stats, feeds: Feeds, extra: Callable[[], dict], level: Callable[[], float],
                 name: Callable[[], str]):
        """extra() -> {"internet": bool, "camera": str, "alerts": [str], "reminders": [str], "provider": str}"""
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("Nova HUD")
        self.stats, self.feeds, self.extra, self.level, self.name = stats, feeds, extra, level, name
        self._info: dict = {}
        self._t0 = time.monotonic()
        self._pulse = 0.0
        self.anim = QTimer(self)
        self.anim.timeout.connect(self.update)
        self.slow = QTimer(self)
        self.slow.timeout.connect(self._refresh_info)

    def toggle(self) -> None:
        self.close_hud() if self.isVisible() else self.open_hud()

    def open_hud(self) -> None:
        screen = QGuiApplication.primaryScreen().geometry()
        self.setGeometry(screen)
        self.feeds.refresh()
        self._refresh_info()
        self._t0 = time.monotonic()
        self.setWindowOpacity(0.0)
        self.show()
        self.raise_()
        self.activateWindow()
        self.anim.start(33)
        self.slow.start(3000)

    def close_hud(self) -> None:
        self.anim.stop()
        self.slow.stop()
        self.hide()
        self.closed.emit()

    def _refresh_info(self) -> None:
        try:
            self._info = self.extra()
        except Exception as e:
            self._info = {"alerts": [f"status unavailable: {e}"]}

    def keyPressEvent(self, e) -> None:
        if e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Space, Qt.Key.Key_Return):
            self.close_hud()

    def mousePressEvent(self, e) -> None:
        self.close_hud()

    # ---------------------------------------------------------------- drawing

    def paintEvent(self, _e) -> None:
        t = time.monotonic() - self._t0
        if self.windowOpacity() < 1.0:
            self.setWindowOpacity(min(1.0, t / 0.35))
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(2, 8, 18, 222))
        self._grid(p, w, h, t)
        unit = min(w, h)
        cx, cy = w / 2, h / 2
        self._rings(p, cx, cy, unit * 0.18, t)
        self._clock(p, cx, cy, unit)
        s = self.stats
        gauges = [("CPU", s.cpu, f"{s.cpu:.0f}%"), ("MEMORY", s.ram, f"{s.ram:.0f}%"),
                  ("DISK C: FREE", s.disk, f"{s.disk_free:.0f}GB")]
        if s.battery:
            pct, plugged = s.battery
            gauges.append(("BATTERY" + (" ⚡" if plugged else ""), 100 - pct if not plugged else 0, f"{pct:.0f}%",
                           pct))
        step = h * 0.6 / len(gauges)  # gauges stay above the headlines panel
        r = min(unit * 0.062, step * 0.33)
        x = w * 0.12
        for i, g in enumerate(gauges):
            self._gauge(p, x, h * 0.1 + step * (i + 0.5), r, *g, t=t)
        self._right(p, w, h, unit)
        self._bottom(p, w, h)
        p.end()

    def _grid(self, p: QPainter, w: int, h: int, t: float) -> None:
        pen = QPen(QColor(100, 210, 255, 14), 1)
        p.setPen(pen)
        step = 48
        for x in range(0, w, step):
            p.drawLine(x, 0, x, h)
        for y in range(0, h, step):
            p.drawLine(0, y, w, y)
        y = (t * 90) % h  # scan line
        p.setPen(QPen(QColor(100, 210, 255, 40), 2))
        p.drawLine(0, int(y), w, int(y))

    def _rings(self, p: QPainter, cx: float, cy: float, r: float, t: float) -> None:
        try:
            lvl = max(0.0, min(1.0, float(self.level())))
        except Exception:
            lvl = 0.0
        self._pulse = self._pulse * 0.8 + lvl * 0.2
        glow = r * (0.55 + 0.25 * self._pulse + 0.03 * math.sin(t * 2))
        for i in range(6, 0, -1):  # soft core glow
            c = QColor(CYAN)
            c.setAlpha(int(10 + 8 * i * (0.5 + self._pulse)))
            p.setBrush(c)
            p.setPen(Qt.PenStyle.NoPen)
            rr = glow * (0.4 + i * 0.12)
            p.drawEllipse(QPointF(cx, cy), rr, rr)
        p.setBrush(Qt.BrushStyle.NoBrush)
        rings = [(1.00, 18, 6, 0.35, 70), (1.12, 4, 2, -0.6, 200), (1.25, 10, 3, 0.25, 120),
                 (1.40, 2, 1, -0.15, 300), (1.55, 6, 4, 0.5, 40)]
        for k, (scale, width, segs, speed, span) in enumerate(rings):
            rr = r * scale
            color = QColor(CYAN if k % 2 == 0 else INDIGO)
            color.setAlpha(170 if k != 1 else 220)
            p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            start = (t * speed * 360) % 360
            for sgm in range(segs):
                a = start + sgm * 360 / segs
                p.drawArc(QRectF(cx - rr, cy - rr, rr * 2, rr * 2), int(a * 16), int(min(span, 360 / segs - 6) * 16))
        p.setPen(QPen(QColor(100, 210, 255, 120), 1))
        rr = r * 1.7
        for i in range(120):  # tick ring
            a = math.radians(i * 3 + t * 6)
            inner = rr - (8 if i % 10 == 0 else 3)
            p.drawLine(QPointF(cx + inner * math.cos(a), cy + inner * math.sin(a)),
                       QPointF(cx + rr * math.cos(a), cy + rr * math.sin(a)))

    def _clock(self, p: QPainter, cx: float, cy: float, unit: float) -> None:
        now = dt.datetime.now()
        p.setPen(TEXT)
        p.setFont(_font(unit * 0.045, True, mono=True))
        p.drawText(QRectF(cx - 300, cy - unit * 0.05, 600, unit * 0.07), Qt.AlignmentFlag.AlignCenter,
                   now.strftime("%H:%M:%S"))
        p.setPen(DIM)
        p.setFont(_font(unit * 0.014))
        p.drawText(QRectF(cx - 300, cy + unit * 0.025, 600, unit * 0.03), Qt.AlignmentFlag.AlignCenter,
                   now.strftime("%A, %d %B %Y").upper())
        p.setPen(CYAN)
        p.setFont(_font(unit * 0.016, True))
        p.drawText(QRectF(cx - 300, cy - unit * 0.1, 600, unit * 0.04), Qt.AlignmentFlag.AlignCenter,
                   self.name().upper())

    def _gauge(self, p: QPainter, cx: float, cy: float, r: float, label: str, pct: float, value: str,
               shown: float | None = None, t: float = 0.0) -> None:
        rect = QRectF(cx - r, cy - r, r * 2, r * 2)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(100, 210, 255, 40), r * 0.16, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
        p.drawArc(rect, 225 * 16, -270 * 16)
        shown_pct = shown if shown is not None else pct
        grow = min(1.0, t / 0.8)  # sweep in when opened
        p.setPen(QPen(level_color(pct), r * 0.16, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 225 * 16, int(-270 * 16 * max(0.0, min(100.0, shown_pct)) / 100 * grow))
        p.setPen(TEXT)
        p.setFont(_font(r * 0.24, True, mono=True))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, value.split(" ")[0])
        p.setPen(DIM)
        p.setFont(_font(r * 0.13))
        p.drawText(QRectF(cx - r * 1.5, cy + r * 0.62, r * 3, r * 0.4), Qt.AlignmentFlag.AlignCenter,
                   label + ("  " + " ".join(value.split(" ")[1:]) if " " in value else ""))

    def _panel(self, p: QPainter, x: float, y: float, w: float, title: str, lines: list[tuple[str, QColor]],
               line_h: float) -> float:
        h = line_h * (len(lines) + 1.6)
        path = QPainterPath()
        path.addRoundedRect(QRectF(x, y, w, h), 10, 10)
        p.setPen(QPen(QColor(100, 210, 255, 90), 1))
        p.setBrush(QColor(10, 30, 50, 120))
        p.drawPath(path)
        p.setPen(CYAN)
        p.setFont(_font(line_h * 0.42, True))
        p.drawText(QRectF(x + 14, y + 6, w - 28, line_h), Qt.AlignmentFlag.AlignVCenter, title.upper())
        p.setFont(_font(line_h * 0.42))
        fm = p.fontMetrics()
        for i, (text, color) in enumerate(lines):
            p.setPen(color)
            p.drawText(QRectF(x + 14, y + 6 + line_h * (i + 1), w - 28, line_h), Qt.AlignmentFlag.AlignVCenter,
                       fm.elidedText(text, Qt.TextElideMode.ElideRight, int(w - 28)))
        return y + h + line_h * 0.6

    def _right(self, p: QPainter, w: int, h: int, unit: float) -> None:
        info, s = self._info, self.stats
        x, pw, lh = w * 0.68, w * 0.29, max(22.0, unit * 0.03)
        y = h * 0.08
        online = info.get("internet", True)
        y = self._panel(p, x, y, pw, "Systems", [
            ("Internet  " + ("ONLINE" if online else "OFFLINE"), GREEN if online else RED),
            (f"Network  ↓ {rate(s.down)}   ↑ {rate(s.up)}", TEXT),
            (info.get("camera", "camera guard off").capitalize(), TEXT),
            ("AI  " + info.get("provider", ""), DIM),
        ], lh)
        y = self._panel(p, x, y, pw, "Weather", [(ln, TEXT) for ln in self.feeds.weather.splitlines()[:2]], lh)
        rem = info.get("reminders") or ["Nothing scheduled"]
        y = self._panel(p, x, y, pw, "Reminders", [(r, TEXT) for r in rem[:3]], lh)
        alerts = info.get("alerts") or ["All quiet"]
        self._panel(p, x, y, pw, "Guardian", [(a, AMBER if a != "All quiet" else GREEN) for a in alerts[-3:]], lh)

    def _bottom(self, p: QPainter, w: int, h: int) -> None:
        news = self.feeds.news[:4]
        if news:
            lh = max(20.0, min(w, h) * 0.026)
            self._panel(p, w * 0.04, h * 0.74, w * 0.5, "Headlines", [(n, TEXT) for n in news], lh)
        p.setPen(DIM)
        p.setFont(_font(10))
        p.drawText(QRectF(0, h - 34, w, 24), Qt.AlignmentFlag.AlignCenter, "Esc or click to close")


class HudWidget(QWidget):
    """Small always-on panel in the top-right corner."""

    open_full = Signal()
    hidden_by_user = Signal()

    def __init__(self, stats: Stats, extra: Callable[[], dict]):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.stats, self.extra = stats, extra
        self._info: dict = {}
        self._drag = None
        self.resize(270, 150)
        area = QGuiApplication.primaryScreen().availableGeometry()
        self.move(area.right() - self.width() - 16, area.top() + 16)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(1000)

    def _tick(self) -> None:
        if self.isVisible():
            try:
                self._info = self.extra()
            except Exception:
                pass
            self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), 14, 14)
        p.setPen(QPen(QColor(100, 210, 255, 130), 1))
        p.setBrush(QColor(6, 16, 30, 200))
        p.drawPath(path)
        s, info = self.stats, self._info
        p.setPen(TEXT)
        p.setFont(_font(17, True, mono=True))
        p.drawText(QRectF(14, 8, 140, 30), Qt.AlignmentFlag.AlignVCenter, dt.datetime.now().strftime("%H:%M:%S"))
        online = info.get("internet", True)
        p.setBrush(GREEN if online else RED)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(QPointF(self.width() - 22, 23), 5, 5)
        p.setPen(DIM)
        p.setFont(_font(8))
        p.drawText(QRectF(150, 8, self.width() - 180, 30), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                   "ONLINE" if online else "OFFLINE")
        for i, (label, pct) in enumerate((("CPU", s.cpu), ("RAM", s.ram))):
            y = 46 + i * 22
            p.setPen(DIM)
            p.setFont(_font(8, True))
            p.drawText(QRectF(14, y, 34, 14), Qt.AlignmentFlag.AlignVCenter, label)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(100, 210, 255, 40))
            p.drawRoundedRect(QRectF(50, y + 3, 160, 8), 4, 4)
            p.setBrush(level_color(pct))
            p.drawRoundedRect(QRectF(50, y + 3, 160 * min(100.0, pct) / 100, 8), 4, 4)
            p.setPen(TEXT)
            p.setFont(_font(8, mono=True))
            p.drawText(QRectF(214, y, 44, 14), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                       f"{pct:.0f}%")
        p.setPen(TEXT)
        p.setFont(_font(8.5))
        p.drawText(QRectF(14, 94, self.width() - 28, 16), Qt.AlignmentFlag.AlignVCenter,
                   f"↓ {rate(s.down)}   ↑ {rate(s.up)}   C: {s.disk_free:.0f} GB free")
        p.setPen(DIM)
        fm = p.fontMetrics()
        cam = info.get("camera", "")
        alert = (info.get("alerts") or [""])[-1]
        p.drawText(QRectF(14, 114, self.width() - 28, 16), Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(alert or cam.capitalize(), Qt.TextElideMode.ElideRight, self.width() - 28))
        p.end()

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e) -> None:
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, _e) -> None:
        self._drag = None

    def mouseDoubleClickEvent(self, _e) -> None:
        self.open_full.emit()

    def contextMenuEvent(self, e) -> None:
        menu = QMenu(self)
        menu.addAction("Open full HUD", self.open_full.emit)
        menu.addAction("Hide this widget", lambda: (self.hide(), self.hidden_by_user.emit()))
        menu.exec(e.globalPos())
