"""Line icons (24x24 outlines) drawn in the theme's colours, so they match the text and stay sharp at any scale."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel, QPushButton

from nova.ui import theme

SHAPES = {
    "home": '<path d="M3.5 11 12 4l8.5 7"/><path d="M5.5 9.5V20h13V9.5"/><path d="M10 20v-5.5h4V20"/>',
    "chat": '<path d="M5 5h14a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 19 17h-8l-4.5 3.5V17H5a1.5 1.5 0 0 1-1.5-1.5v-9'
            'A1.5 1.5 0 0 1 5 5z"/><path d="M8 9.5h8M8 12.8h5"/>',
    "activity": '<path d="M3 12h4l3-7 4 14 3-7h4"/>',
    "bolt": '<path d="M13 3 5 13.5h6L10 21l8.5-11h-6z"/>',
    "user": '<circle cx="12" cy="8" r="4"/><path d="M4.5 20.5c.8-4 3.8-6 7.5-6s6.7 2 7.5 6"/>',
    "plug": '<path d="M9 3v5M15 3v5"/><path d="M6.5 8h11v3.5a5.5 5.5 0 0 1-11 0z"/><path d="M12 17v4"/>',
    "settings": '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
    "theme": '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 1 0 17z" fill="COLOR"/>',
    "mic": '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3"/>',
    "clip": '<path d="m20 11.5-8 8a5 5 0 0 1-7-7l8.5-8.5a3.3 3.3 0 0 1 4.7 4.7l-8.5 8.5a1.7 1.7 0 0 1-2.4-2.4'
            'l7.7-7.7"/>',
    "send": '<path d="M12 20V5M5.5 11.5 12 5l6.5 6.5"/>',
    "stop": '<rect x="6.5" y="6.5" width="11" height="11" rx="2"/>',
    "calendar": '<rect x="4" y="5.5" width="16" height="15" rx="2.5"/><path d="M4 10.5h16M8.5 3v4M15.5 3v4"/>',
    "list": '<path d="M9 6.5h11M9 12h11M9 17.5h11"/><path d="m3.5 6.5 1 1 2-2M3.5 12l1 1 2-2M3.5 17.5l1 1 2-2"/>',
    "music": '<circle cx="7" cy="17.5" r="2.8"/><circle cx="17" cy="15.5" r="2.8"/><path d="M9.8 17.5V6l10-2v11.5"/>',
    "pause": '<path d="M8.5 5.5v13M15.5 5.5v13"/>',
    "play": '<path d="M7.5 5v14l11-7z"/>',
    "lock": '<rect x="5" y="10.5" width="14" height="10" rx="2.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
    "wave": '<path d="M4 10.5v3M8 7.5v9M12 4v16M16 7.5v9M20 10.5v3"/>',
    "moon": '<path d="M20 14.5A8.5 8.5 0 0 1 9.5 4a8.5 8.5 0 1 0 10.5 10.5z"/>',
    "clock": '<circle cx="12" cy="12" r="8.5"/><path d="M12 7v5l3.5 2"/>',
    "refresh": '<path d="M20 12a8 8 0 1 1-2.5-5.8"/><path d="M20.5 3.5v4h-4"/>',
    "undo": '<path d="M4.5 9.5H15a5 5 0 0 1 0 10H9"/><path d="m8.5 5.5-4 4 4 4"/>',
    "trash": '<path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13"/>',
    "file": '<path d="M6 3.5h8l4.5 4.5v12.5H6z"/><path d="M14 3.5V8h4.5"/>',
    "text": '<path d="M6 3.5h8l4.5 4.5v12.5H6z"/><path d="M14 3.5V8h4.5M9 12.5h6.5M9 16h6.5"/>',
    "image": '<rect x="3.5" y="5" width="17" height="14" rx="2.5"/><circle cx="9" cy="10" r="1.5"/>'
             '<path d="m4.5 17.5 5-4.5 3.5 3 3-2.5 4 3.5"/>',
    "table": '<rect x="4" y="4.5" width="16" height="15" rx="2"/><path d="M4 9.5h16M4 14.5h16M10 9.5v10"/>',
    "slides": '<rect x="3.5" y="4.5" width="17" height="11.5" rx="2"/><path d="M12 16v4M8.5 20h7"/>',
    "video": '<rect x="3.5" y="6.5" width="12" height="11" rx="2.5"/><path d="m15.5 11 5-3v8l-5-3"/>',
}


def pixmap(name: str, color: str, size: int, ratio: float = 1.0) -> QPixmap:
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="COLOR" stroke-width="1.7" '
           f'stroke-linecap="round" stroke-linejoin="round">{SHAPES[name]}</svg>').replace("COLOR", color)
    pix = QPixmap(QSize(round(size * ratio), round(size * ratio)))
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(pix.rect()))
    p.end()
    pix.setDevicePixelRatio(ratio)
    return pix


class IconButton(QPushButton):
    """Button with a line icon that follows the theme and its checked state."""

    def __init__(self, icon: str, text: str = "", size: int = 20, **kw):
        super().__init__(text, **kw)
        self.icon_name = icon
        self.setIconSize(QSize(size, size))
        self.toggled.connect(lambda _on: self.refresh_icon())
        self.refresh_icon()

    def _color(self) -> str:
        p = theme.palette()
        if self.objectName() == "primary" or self.property("primary"):
            return "#ffffff"
        if self.objectName() == "nav":
            return p["accent_text"] if self.isChecked() else p["muted"]
        return p["accent_text"] if self.objectName() == "quick" else p["text"]

    def refresh_icon(self) -> None:
        self._drawn = (self._color(), self.devicePixelRatioF())
        self.setIcon(QIcon(pixmap(self.icon_name, self._drawn[0], self.iconSize().width(), self._drawn[1])))

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.Type.StyleChange:
            self.refresh_icon()

    def paintEvent(self, e) -> None:
        if self._drawn != (self._color(), self.devicePixelRatioF()):  # moved to another screen, or made primary
            self.refresh_icon()
        super().paintEvent(e)


class IconLabel(QLabel):
    """A line icon in the colour of the text around it."""

    def __init__(self, icon: str, size: int = 18, color: str = ""):
        super().__init__()
        self.icon_name, self.side, self.color = icon, size, color
        self.setFixedSize(size, size)
        self.refresh_icon()

    def refresh_icon(self) -> None:
        self.setPixmap(pixmap(self.icon_name, self.color or theme.palette()["text"], self.side, self.devicePixelRatioF()))

    def changeEvent(self, e) -> None:
        super().changeEvent(e)
        if e.type() == QEvent.Type.StyleChange:
            self.refresh_icon()
