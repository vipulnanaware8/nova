"""Dark space glass theme for Nova (and a matching light one). The whole app is styled from one stylesheet, so the
theme can switch live. Windows 11's acrylic blur shows through the translucent panels."""

from __future__ import annotations

import winreg
from pathlib import Path

_HERE = Path(__file__).parent.as_posix()

# Kept for code that paints directly (orb, charts); these follow the dark palette.
BG = "#050914"
PANEL = "#0d1526"
BORDER = "#22304a"
TEXT = "#eaf2ff"
MUTED = "#8fa3c2"
ACCENT = "#2a6ff0"      # blue, readable under white text
ACCENT_HOVER = "#4b8bff"
ACCENT_2 = "#5fd4ff"    # cyan of the particle core
DANGER = "#ff3b30"
OK = "#34c759"

PALETTES = {
    "dark": {
        "window_solid": "#0a1122",                # dialogs and menus
        "card": "rgba(120, 170, 255, 0.07)",      # see-through, the stars shine through
        "card_hover": "rgba(120, 180, 255, 0.13)",
        "sidebar": "rgba(6, 12, 26, 0.55)",
        "popup": "rgba(10, 17, 34, 0.95)",
        "input": "rgba(130, 175, 255, 0.10)",
        "border": "rgba(125, 190, 255, 0.17)",
        "text": "#eaf2ff",
        "muted": "#8fa3c2",
        "bubble_nova": "rgba(120, 170, 255, 0.10)",
        "scroll": "rgba(140, 190, 255, 0.25)",
        "accent_soft": "rgba(70, 150, 255, 0.20)",
        "accent_text": "#7fdcff",
    },
    "light": {
        "window_solid": "#f1f5fc",
        "card": "rgba(255, 255, 255, 0.80)",
        "card_hover": "#ffffff",
        "sidebar": "rgba(255, 255, 255, 0.60)",
        "popup": "rgba(255, 255, 255, 0.97)",
        "input": "rgba(60, 100, 170, 0.09)",
        "border": "rgba(40, 90, 170, 0.15)",
        "text": "#12203a",
        "muted": "#5c6d8a",
        "bubble_nova": "#ffffff",
        "scroll": "rgba(40, 80, 150, 0.28)",
        "accent_soft": "rgba(42, 111, 240, 0.12)",
        "accent_text": "#1d5fd8",
    },
}

current = "dark"   # what the last stylesheet was made for; widgets that paint themselves follow it
glass_on = False


def palette() -> dict:
    return PALETTES[current]


def system_is_dark() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except OSError:
        return True


def resolve(mode: str) -> str:
    """'system' | 'light' | 'dark' -> 'light' | 'dark'"""
    if mode in ("light", "dark"):
        return mode
    return "dark" if system_is_dark() else "light"


def stylesheet(mode: str, glass: bool = True) -> str:
    global current, glass_on
    current, glass_on = resolve(mode), glass
    p = PALETTES[current]
    return f"""
* {{ font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 10.5pt; color: {p['text']}; }}
QWidget {{ background: transparent; }}
QDialog, QMessageBox, QMenu {{ background: {p['window_solid']}; }}
QMenu {{ border: 1px solid {p['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ACCENT}; color: white; }}

/* sidebar */
QWidget#sidebar {{ background: {p['sidebar']}; border-right: 1px solid {p['border']}; }}
QPushButton#nav {{ text-align: left; padding: 10px 12px; border: 1px solid transparent; border-radius: 12px;
                   background: transparent; color: {p['muted']}; font-size: 10.5pt; }}
QPushButton#nav:hover {{ background: {p['card_hover']}; color: {p['text']}; }}
QPushButton#nav:checked {{ background: {p['accent_soft']}; color: {p['accent_text']}; font-weight: 600;
                           border: 1px solid {p['border']}; }}
QLabel#brand {{ font-size: 15pt; font-weight: 700; }}

/* cards & text */
QFrame#card, QGroupBox {{ background: {p['card']}; border: 1px solid {p['border']}; border-radius: 20px; }}
QGroupBox {{ margin-top: 14px; padding: 16px 12px 12px 12px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 16px; padding: 0 6px; color: {p['muted']}; }}
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {p['muted']}; }}
QLabel#h1 {{ font-size: 22pt; font-weight: 700; }}
QLabel#h2 {{ font-size: 9pt; font-weight: 600; color: {p['muted']}; letter-spacing: 1px; }}
QLabel#big {{ font-size: 26pt; font-weight: 700; }}

/* chat bubbles */
QFrame#bubbleUser {{ background: {ACCENT}; border-radius: 18px; border-bottom-right-radius: 5px; }}
QFrame#bubbleUser QLabel {{ color: white; }}
QFrame#bubbleNova {{ background: {p['bubble_nova']}; border: 1px solid {p['border']}; border-radius: 18px;
                     border-bottom-left-radius: 5px; }}
QLabel#bubbleMeta {{ color: {p['muted']}; font-size: 8.5pt; }}

/* inputs */
QLineEdit, QComboBox, QSpinBox, QTextBrowser, QTableWidget, QListWidget {{
    background: {p['input']}; border: 1px solid transparent; border-radius: 12px; padding: 8px 12px;
    selection-background-color: {ACCENT}; selection-color: white; }}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid {ACCENT}; }}
QLineEdit#chatInput {{ border: 1px solid {p['border']}; border-radius: 22px; padding: 11px 18px; font-size: 11pt; }}
QComboBox::drop-down {{ border: none; width: 30px; }}
QComboBox::down-arrow {{ image: url("{_HERE}/chevron.svg"); width: 16px; height: 16px; }}
QComboBox QAbstractItemView {{ background: {p['window_solid']}; border: 1px solid {p['border']};
                               selection-background-color: {ACCENT}; }}
QTableWidget {{ gridline-color: transparent; background: {p['card']}; border: 1px solid {p['border']};
                border-radius: 16px; padding: 6px; outline: none; }}
QTableWidget::item {{ padding: 8px 6px; border-bottom: 1px solid {p['border']}; }}
QTableWidget::item:selected {{ background: {p['accent_soft']}; color: {p['text']}; }}
QTableCornerButton::section, QHeaderView {{ background: transparent; border: none; }}
QHeaderView::section {{ background: transparent; color: {p['muted']}; border: none;
                        border-bottom: 1px solid {p['border']}; padding: 6px 8px; font-weight: 600; text-align: left; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 20px; height: 20px; border-radius: 10px; border: 1px solid {p['border']};
                        background: {p['input']}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{_HERE}/check.svg"); }}

/* buttons */
QPushButton {{ background: {p['input']}; border: none; border-radius: 14px; padding: 9px 18px; font-weight: 500; }}
QPushButton:hover {{ background: {p['accent_soft']}; color: {p['accent_text']}; }}
QPushButton:pressed {{ background: {p['accent_soft']}; padding-top: 10px; padding-bottom: 8px; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: {ACCENT_HOVER}; color: white; }}
QPushButton#danger {{ background: {DANGER}; border: none; color: white; font-weight: 600; }}
QPushButton#chip {{ background: {p['accent_soft']}; border: none; border-radius: 11px; padding: 5px 12px;
    color: {p['text']}; font-size: 9pt; }}
QPushButton#chip:hover {{ background: {p['card_hover']}; }}
QPushButton#round[primary="true"] {{ background: {ACCENT}; border: none; color: white; }}
QPushButton#round {{ border: none; border-radius: 20px; min-width: 40px; min-height: 40px; max-width: 40px; max-height: 40px;
                     padding: 0; font-size: 13pt; }}
QPushButton#quick {{ text-align: left; padding: 13px 16px; border-radius: 16px; font-size: 10.5pt;
                     background: {p['card']}; border: 1px solid {p['border']}; }}
QPushButton#quick:hover {{ background: {p['card_hover']}; border-color: {p['accent_text']}; color: {p['text']}; }}

/* pop-ups (command bar, confirm, task board, suggestion, interpreter) */
QFrame#popup {{ background: {p['popup']}; border: 1px solid {p['border']}; border-radius: 22px; }}
QFrame#popupAccent {{ background: {p['popup']}; border: 1px solid {ACCENT}; border-radius: 22px; }}
QFrame#popupWarn {{ background: {p['popup']}; border: 1px solid #ff9f0a; border-radius: 22px; }}
QLineEdit#bare {{ background: transparent; border: none; font-size: 14pt; padding: 10px; }}

/* scrollbars */
QScrollArea {{ border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px; }}
QScrollBar::handle:vertical {{ background: {p['scroll']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QScrollBar:horizontal {{ height: 0; }}
QToolTip {{ background: {p['window_solid']}; color: {p['text']}; border: 1px solid {p['border']};
            border-radius: 8px; padding: 6px; }}
"""


# Backwards compatible default
STYLESHEET = stylesheet("system")
