"""Space glass look: line icons, theme switching and page headings."""

import re
from pathlib import Path

import pytest

from nova.ui import icons, theme, widgets

UI = Path(widgets.__file__).parent


@pytest.fixture(scope="module")
def app():
    from PySide6.QtWidgets import QApplication

    a = QApplication.instance() or QApplication([])
    yield a
    a.setStyleSheet("")
    theme.stylesheet("dark")


def ink(pix):
    image = pix.toImage()
    return {image.pixelColor(x, y).name() for x in range(image.width()) for y in range(image.height())
            if image.pixelColor(x, y).alpha() > 200}


def near(colors, expected):
    """Smoothed edges round to a step or two beside the exact colour."""
    from PySide6.QtGui import QColor

    e = QColor(expected).getRgb()
    return bool(colors) and all(abs(x - y) <= 3 for c in colors for x, y in zip(QColor(c).getRgb(), e))


@pytest.mark.parametrize("name", icons.SHAPES)
def test_every_icon_draws(app, name):
    assert ink(icons.pixmap(name, "#ff0000", 48)) == {"#ff0000"}


def test_icons_used_in_the_app_exist():
    used = {a[0] for a in widgets.QUICK_ACTIONS}
    used |= {widgets.file_icon("a" + e) for e in (".png", ".pdf", ".csv", ".pptx", ".mp3", ".mp4", ".zip")}
    for f in UI.glob("*.py"):
        text = f.read_text(encoding="utf8")
        used |= set(re.findall(r'IconButton\("(\w+)"', text)) | set(re.findall(r'addTab\(.*, "\w+", "(\w+)"', text))
    assert len(used) > 20 and used <= set(icons.SHAPES)


def test_icons_follow_a_live_theme_switch(app):
    app.setStyleSheet(theme.stylesheet("dark"))
    b = icons.IconButton("home", "Home")
    b.show()
    app.processEvents()
    dark = ink(b.icon().pixmap(48, 48))
    app.setStyleSheet(theme.stylesheet("light"))
    app.processEvents()
    light = ink(b.icon().pixmap(48, 48))
    assert near(dark, theme.PALETTES["dark"]["text"]) and near(light, theme.PALETTES["light"]["text"])


def test_pages_get_a_heading_and_keep_their_index(app):
    from PySide6.QtWidgets import QLabel, QWidget

    tabs = widgets.NavTabs()
    assert tabs.addTab(QWidget(), "Home", "home") == 0
    assert tabs.addTab(QWidget(), "Chat", "chat", "Type here") == 1
    tabs.setCurrentIndex(1)
    assert [x.text() for x in tabs.stack.currentWidget().findChildren(QLabel)] == ["Chat", "Type here"]


def test_background_is_drawn_once_per_size_and_theme(app):
    theme.stylesheet("dark", glass=False)
    w = widgets.SpaceBackground()
    w.resize(300, 200)
    first = w.grab().toImage()
    sky = w._sky[1]
    w.grab()
    assert w._sky[1] is sky and first.pixelColor(5, 5).lightness() < 60
    theme.stylesheet("light", glass=False)
    assert w.grab().toImage().pixelColor(5, 5).lightness() > 200


def test_theme_images_exist():
    for path in re.findall(r'url\("([^"]+)"\)', theme.stylesheet("dark")):
        assert Path(path).is_file()
