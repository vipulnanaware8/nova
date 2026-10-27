"""Nova HUD theme (dark + daylight). One stylesheet for the whole app, so the look switches live.

The dark palette is the real one: near-black with a blue cast, panels edged in cyan light, and a
cyan→violet accent that matches the HUD and the orb. "Daylight" is the same design for a bright room.
Windows 11's acrylic blur shows through the translucent panels. The phone app (mobile/src/theme.ts) and
the website use the same colours, so Nova looks like one product everywhere.
"""

from __future__ import annotations

import winreg

# Kept for code that paints directly (orb, HUD, charts); these follow the dark palette.
BG = "#04070f"
PANEL = "#0b1322"
BORDER = "#16263d"
TEXT = "#e9f4ff"
MUTED = "#8099b4"
ACCENT = "#5ad2ff"      # cyan: Nova's own colour
ACCENT_2 = "#8b7cff"    # violet: the second half of every glow
DANGER = "#ff453a"
OK = "#30d158"

PALETTES = {
    "dark": {
        "window": "rgba(4, 7, 15, 0.86)",          # over the acrylic blur
        "window_solid": "#04070f",                 # when blur isn't available
        "card": "rgba(13, 21, 36, 0.78)",
        "card_hover": "rgba(20, 33, 54, 0.90)",
        "popup": "rgba(8, 14, 26, 0.96)",
        "input": "rgba(90, 210, 255, 0.07)",
        "border": "rgba(90, 210, 255, 0.16)",
        "text": "#e9f4ff",
        "muted": "#8099b4",
        "bubble_nova": "rgba(16, 26, 43, 0.92)",
        "scroll": "rgba(90, 210, 255, 0.28)",
        "accent_soft": "rgba(90, 210, 255, 0.16)",
        "accent": ACCENT,
        "accent2": ACCENT_2,
        "glow": "rgba(90, 210, 255, 0.55)",
    },
    "light": {  # daylight HUD: same design, readable in sunlight
        "window": "rgba(240, 245, 251, 0.92)",
        "window_solid": "#f0f5fb",
        "card": "rgba(255, 255, 255, 0.92)",
        "card_hover": "#ffffff",
        "popup": "rgba(255, 255, 255, 0.97)",
        "input": "rgba(10, 110, 170, 0.07)",
        "border": "rgba(10, 110, 170, 0.18)",
        "text": "#0c1a2b",
        "muted": "#5a7184",
        "bubble_nova": "#ffffff",
        "scroll": "rgba(10, 110, 170, 0.30)",
        "accent_soft": "rgba(10, 132, 216, 0.14)",
        "accent": "#0a84d8",    # cyan is too pale on white; this is the same hue, darker
        "accent2": "#6b4bff",
        "glow": "rgba(10, 132, 216, 0.35)",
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
    accent, accent2 = p["accent"], p["accent2"]
    # the house gradient: cyan on the left, violet on the right, like the orb's rings
    sweep = f"qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {accent}, stop:1 {accent2})"
    return f"""
* {{ font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 10.5pt; color: {p['text']}; }}
QWidget {{ background: transparent; }}
QWidget#mainWindow {{ background: {window}; }}
QDialog, QMessageBox, QMenu {{ background: {p['window_solid']}; }}
QMenu {{ border: 1px solid {p['border']}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {p['accent_soft']}; color: {accent}; }}

/* sidebar */
QWidget#sidebar {{ background: {p['card']}; border-right: 1px solid {p['border']}; }}
QPushButton#nav {{ text-align: left; padding: 10px 14px; border: none; border-radius: 10px;
                   background: transparent; color: {p['muted']}; font-size: 10.5pt; }}
QPushButton#nav:hover {{ background: {p['card_hover']}; color: {p['text']}; }}
QPushButton#nav:checked {{ background: {p['accent_soft']}; color: {accent}; font-weight: 600;
                           border-left: 2px solid {accent}; }}
QLabel#brand {{ font-size: 15pt; font-weight: 700; color: {accent}; letter-spacing: 2px; }}

/* cards & text */
QFrame#card, QGroupBox {{ background: {p['card']}; border: 1px solid {p['border']}; border-radius: 16px; }}
QGroupBox {{ margin-top: 14px; padding: 16px 12px 12px 12px; font-weight: 600; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 16px; padding: 0 6px; color: {p['muted']}; }}
QFrame#card:hover {{ background: {p['card_hover']}; border-color: {accent}; }}
QLabel {{ background: transparent; }}
QLabel#muted {{ color: {p['muted']}; }}
QLabel#h1 {{ font-size: 22pt; font-weight: 700; }}
QLabel#h2 {{ font-size: 8.5pt; font-weight: 700; color: {accent}; letter-spacing: 2px;
              font-family: 'Consolas', 'Segoe UI'; }}
QLabel#big {{ font-size: 26pt; font-weight: 700; }}

/* chat bubbles */
QFrame#bubbleUser {{ background: {sweep}; border-radius: 16px; border-bottom-right-radius: 4px; }}
QFrame#bubbleUser QLabel {{ color: white; }}
QFrame#bubbleNova {{ background: {p['bubble_nova']}; border: 1px solid {p['border']}; border-radius: 16px;
                     border-bottom-left-radius: 4px; border-left: 2px solid {accent}; }}
QLabel#bubbleMeta {{ color: {p['muted']}; font-size: 8.5pt; }}

/* inputs */
QLineEdit, QComboBox, QSpinBox, QTextBrowser, QTableWidget, QListWidget {{
    background: {p['input']}; border: 1px solid transparent; border-radius: 12px; padding: 8px 12px;
    selection-background-color: {accent}; selection-color: #04070f; }}
QLineEdit:focus, QComboBox:focus {{ border: 1px solid {accent}; background: {p['accent_soft']}; }}
QLineEdit#chatInput {{ border-radius: 22px; padding: 11px 18px; font-size: 11pt; }}
QComboBox QAbstractItemView {{ background: {p['window_solid']}; border: 1px solid {p['border']};
                               selection-background-color: {accent}; }}
QTableWidget {{ gridline-color: {p['border']}; }}
QHeaderView::section {{ background: transparent; color: {p['muted']}; border: none;
                        border-bottom: 1px solid {p['border']}; padding: 6px; font-weight: 600; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 20px; height: 20px; border-radius: 10px; border: 1px solid {p['border']};
                        background: {p['input']}; }}
QCheckBox::indicator:checked {{ background: {sweep}; border-color: {accent}; }}

/* buttons */
QPushButton {{ background: {p['input']}; border: none; border-radius: 14px; padding: 9px 18px; font-weight: 500; }}
QPushButton:hover {{ background: {p['accent_soft']}; color: {accent}; }}
QPushButton:pressed {{ background: {p['accent_soft']}; padding-top: 10px; padding-bottom: 8px; }}
QPushButton#primary {{ background: {sweep}; border: none; color: #04070f; font-weight: 700;
                       letter-spacing: 0.5px; }}
QPushButton#primary:hover {{ background: {accent}; color: #04070f; }}
QPushButton#danger {{ background: {DANGER}; border: none; color: white; font-weight: 600; }}
QPushButton#chip {{ background: {p['accent_soft']}; border: none; border-radius: 14px; padding: 5px 12px;
    color: {p['text']}; font-size: 9pt; }}
QPushButton#chip:hover {{ background: {p['card_hover']}; }}
QPushButton#round[primary="true"] {{ background: {sweep}; border: none; color: #04070f; }}
QPushButton#round {{ border-radius: 20px; min-width: 40px; min-height: 40px; max-width: 40px; max-height: 40px;
                     padding: 0; font-size: 13pt; }}
QPushButton#quick {{ text-align: left; padding: 16px; border-radius: 20px; font-size: 10.5pt;
                     background: {p['card']}; border: 1px solid {p['border']}; }}
QPushButton#quick:hover {{ background: {p['card_hover']}; border-color: {accent}; color: {p['text']}; }}

/* pop-ups (command bar, confirm, task board, suggestion, interpreter) */
QFrame#popup {{ background: {p['popup']}; border: 1px solid {p['border']}; border-radius: 18px; }}
QFrame#popupAccent {{ background: {p['popup']}; border: 1px solid {accent}; border-radius: 18px; }}
QFrame#popupWarn {{ background: {p['popup']}; border: 1px solid #ff9f0a; border-radius: 18px; }}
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
