"""Soft iOS-style theme for Nova (light + dark). The whole app is styled from one stylesheet, so the
theme can switch live. Windows 11's acrylic blur shows through the translucent panels."""

from __future__ import annotations

import winreg

# Kept for code that paints directly (orb, charts); these follow the dark palette.
BG = "#000000"
PANEL = "#1c1c1e"
BORDER = "#2c2c2e"
TEXT = "#f2f2f7"
MUTED = "#8e8e93"
ACCENT = "#5e5ce6"      # iOS indigo
ACCENT_2 = "#64d2ff"    # iOS cyan
DANGER = "#ff3b30"
OK = "#34c759"

PALETTES = {
    "dark": {
        "window": "rgba(0, 0, 0, 0.78)",          # over the acrylic blur
        "window_solid": "#000000",                # when blur isn't available
        "card": "rgba(28, 28, 30, 0.94)",         # iOS secondary system background
        "card_hover": "rgba(44, 44, 46, 0.96)",
        "popup": "rgba(28, 28, 30, 0.95)",
        "input": "rgba(118, 118, 128, 0.24)",
        "border": "rgba(255, 255, 255, 0.07)",
        "text": "#f2f2f7",
        "muted": "#8e8e93",
        "bubble_nova": "#2c2c2e",
        "scroll": "rgba(255, 255, 255, 0.18)",
        "accent_soft": "rgba(125, 122, 255, 0.22)",
    },
    "light": {
        "window": "rgba(242, 242, 247, 0.90)",    # iOS grouped background
        "window_solid": "#f2f2f7",
        "card": "rgba(255, 255, 255, 0.97)",
        "card_hover": "#ffffff",
        "popup": "rgba(255, 255, 255, 0.97)",
        "input": "rgba(118, 118, 128, 0.10)",
        "border": "rgba(60, 60, 67, 0.10)",
        "text": "#1c1c1e",
        "muted": "#8e8e93",
        "bubble_nova": "#ffffff",
        "scroll": "rgba(60, 60, 67, 0.25)",
        "accent_soft": "rgba(94, 92, 230, 0.12)",
    },
}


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
    p = PALETTES[resolve(mode)]
    window = p["window"] if glass else p["window_solid"]
    return f"""
* {{ font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 10.5pt; color: {p['text']}; }}
QWidget {{ background: transparent; }}
QWidget#mainWindow {{ background: {window}; }}
QDialog, QMessageBox, QMenu {{ background: {p['window_solid']}; }}
QMenu {{ border: 1px solid {p['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {ACCENT}; color: white; }}

/* sidebar */
QWidget#sidebar {{ background: {p['card']}; border-right: 1px solid {p['border']}; }}
QPushButton#nav {{ text-align: left; padding: 10px 14px; border: none; border-radius: 10px;
                   background: transparent; color: {p['muted']}; font-size: 10.5pt; }}
QPushButton#nav:hover {{ background: {p['card_hover']}; color: {p['text']}; }}
QPushButton#nav:checked {{ background: {p['accent_soft']}; color: {ACCENT}; font-weight: 600; }}
QLabel#brand {{ font-size: 15pt; font-weight: 700; }}

/* cards & text */
QFrame#card, QGroupBox {{ background: {p['card']}; border: 1px solid {p['border']}; border-radius: 20px; }}
QGroupBox {{ margin-top: 14px; padding: 16px 12px 12px 12px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 16px; padding: 0 6px; color: {p['muted']}; }}
QFrame#card:hover {{ background: {p['card_hover']}; border-color: {p['accent_soft']}; }}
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
QLineEdit#chatInput {{ border-radius: 22px; padding: 11px 18px; font-size: 11pt; }}
QComboBox QAbstractItemView {{ background: {p['window_solid']}; border: 1px solid {p['border']};
                               selection-background-color: {ACCENT}; }}
QTableWidget {{ gridline-color: {p['border']}; }}
QHeaderView::section {{ background: transparent; color: {p['muted']}; border: none;
                        border-bottom: 1px solid {p['border']}; padding: 6px; font-weight: 600; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 20px; height: 20px; border-radius: 10px; border: 1px solid {p['border']};
                        background: {p['input']}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}

/* buttons */
QPushButton {{ background: {p['input']}; border: none; border-radius: 14px; padding: 9px 18px; font-weight: 500; }}
QPushButton:hover {{ background: {p['accent_soft']}; color: {ACCENT}; }}
QPushButton:pressed {{ background: {p['accent_soft']}; padding-top: 10px; padding-bottom: 8px; }}
QPushButton#primary {{ background: {ACCENT}; border: none; color: white; font-weight: 600; }}
QPushButton#primary:hover {{ background: #7d7aff; color: white; }}
QPushButton#danger {{ background: {DANGER}; border: none; color: white; font-weight: 600; }}
QPushButton#chip {{ background: {p['accent_soft']}; border: none; border-radius: 14px; padding: 5px 12px;
    color: {p['text']}; font-size: 9pt; }}
QPushButton#chip:hover {{ background: {p['card_hover']}; }}
QPushButton#round[primary="true"] {{ background: {ACCENT}; border: none; color: white; }}
QPushButton#round {{ border-radius: 20px; min-width: 40px; min-height: 40px; max-width: 40px; max-height: 40px;
                     padding: 0; font-size: 13pt; }}
QPushButton#quick {{ text-align: left; padding: 16px; border-radius: 20px; font-size: 10.5pt;
                     background: {p['card']}; border: 1px solid {p['border']}; }}
QPushButton#quick:hover {{ background: {p['card_hover']}; border-color: {p['accent_soft']}; color: {p['text']}; }}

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
