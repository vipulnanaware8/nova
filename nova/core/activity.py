"""Activity tracker for the daily journal and self-learning (CE-10, CE-5).

Every few seconds, records which app (and window title) is in front, but only while the
user is actually at the PC. Private browser windows and password managers are never
recorded by title. Data stays in %APPDATA%\\Nova\\nova.db and is kept for 30 days.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import datetime as dt
import logging
import re
import threading
import time

import psutil

from nova.core import storage

log = logging.getLogger("nova.activity")

TICK_S = 5
IDLE_AFTER_S = 120  # no keyboard/mouse input for 2 minutes = away
KEEP_DAYS = 30

PRIVATE_TITLE = re.compile(r"InPrivate|Incognito|Private Browsing|private window", re.I)
PRIVATE_APPS = {"1password", "keepass", "keepassxc", "bitwarden", "lastpass", "dashlane"}
IGNORE_APPS = {"lockapp", "searchhost", "shellexperiencehost", "startmenuexperiencehost", "applicationframehost"}
FRIENDLY = {
    "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "code": "VS Code", "winword": "Word",
    "excel": "Excel", "powerpnt": "PowerPoint", "outlook": "Outlook", "ms-teams": "Teams", "teams": "Teams",
    "explorer": "File Explorer", "spotify": "Spotify", "whatsapp": "WhatsApp", "telegram": "Telegram",
    "notepad": "Notepad", "zoom": "Zoom", "acrord32": "Acrobat Reader", "pythonw": "Nova", "python": "Python",
    "windowsterminal": "Terminal", "cmd": "Command Prompt", "powershell": "PowerShell", "vlc": "VLC",
}


class _LastInput(ctypes.Structure):
    _fields_ = [("cbSize", wt.UINT), ("dwTime", wt.DWORD)]


def idle_seconds() -> float:
    info = _LastInput()
    info.cbSize = ctypes.sizeof(info)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000.0


def foreground() -> tuple[str, str] | None:
    """(app process name without .exe, window title) of the window in front."""
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        app = psutil.Process(pid.value).name().lower().removesuffix(".exe")
    except psutil.Error:
        return None
    length = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buf, length + 1)
    return app, buf.value


def clean_title(app: str, title: str) -> str:
    if app in PRIVATE_APPS or PRIVATE_TITLE.search(title):
        return "[private]"
    # "Report.docx - Word" -> "Report.docx"; "YouTube - Google Chrome" -> "YouTube"
    title = re.sub(r"\s+[-–—|]\s+(Google Chrome|Microsoft​? Edge|Mozilla Firefox|Visual Studio Code|Word|Excel|"
                   r"PowerPoint|Notepad|File Explorer)$", "", title.strip())
    return title[:150]


def friendly(app: str) -> str:
    return FRIENDLY.get(app, app.replace("_", " ").title())


def record(app: str, title: str, seconds: int, when: float | None = None) -> None:
    now = when or time.time()
    day = dt.date.fromtimestamp(now).isoformat()
    storage.execute(
        "INSERT INTO app_usage (day, app, title, seconds, first_seen, last_seen) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(day, app, title) DO UPDATE SET seconds = seconds + excluded.seconds, last_seen = excluded.last_seen",
        (day, app, title, seconds, now, now),
    )


class ActivityTracker:
    def __init__(self, enabled=lambda: True):
        self.enabled = enabled
        self._stop = threading.Event()
        self._last_cleanup = 0.0

    def start(self) -> None:
        threading.Thread(target=self._loop, name="activity", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(TICK_S):
            try:
                self.tick()
            except Exception:
                log.exception("activity tick failed")

    def tick(self) -> None:
        if not self.enabled() or idle_seconds() > IDLE_AFTER_S:
            return
        fg = foreground()
        if not fg or fg[0] in IGNORE_APPS:
            return
        app, title = fg
        record(app, clean_title(app, title), TICK_S)
        if time.time() - self._last_cleanup > 86400:
            self._last_cleanup = time.time()
            cutoff = (dt.date.today() - dt.timedelta(days=KEEP_DAYS)).isoformat()
            storage.execute("DELETE FROM app_usage WHERE day < ?", (cutoff,))


def day_summary(day: str) -> dict:
    """Totals for one day: active minutes, per-app minutes, top titles."""
    apps = storage.query(
        "SELECT app, SUM(seconds) AS s, MIN(first_seen) AS first FROM app_usage WHERE day = ? "
        "GROUP BY app ORDER BY s DESC", (day,))
    titles = storage.query(
        "SELECT app, title, seconds FROM app_usage WHERE day = ? AND title NOT IN ('', '[private]') "
        "ORDER BY seconds DESC LIMIT 15", (day,))
    total = sum(r["s"] for r in apps)
    return {
        "day": day,
        "active_minutes": round(total / 60),
        "apps": [{"app": friendly(r["app"]), "minutes": round(r["s"] / 60), "first": r["first"]} for r in apps],
        "titles": [{"app": friendly(r["app"]), "title": r["title"], "minutes": round(r["seconds"] / 60)}
                   for r in titles],
        "first_active": min((r["first"] for r in apps), default=None),
    }
