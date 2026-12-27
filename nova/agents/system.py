"""System Control Agent: apps, volume, brightness, theme, power, screenshots."""

from __future__ import annotations

import ctypes
import datetime as dt
import os
import subprocess
import winreg
from pathlib import Path

import psutil

from nova.core.actionlog import register_undo
from nova.core.tools import ASK, ToolResult, tool

AGENT = "system"

# Common spoken names -> launch targets (exe on PATH, URI, or shell command)
KNOWN_APPS = {
    "notepad": "notepad",
    "calculator": "calc",
    "calc": "calc",
    "paint": "mspaint",
    "file explorer": "explorer",
    "explorer": "explorer",
    "command prompt": "cmd",
    "cmd": "cmd",
    "terminal": "wt",
    "powershell": "powershell",
    "task manager": "taskmgr",
    "control panel": "control",
    "settings": "ms-settings:",
    "vs code": "code",
    "vscode": "code",
    "visual studio code": "code",
    "chrome": "chrome",
    "google chrome": "chrome",
    "edge": "msedge",
    "microsoft edge": "msedge",
    "firefox": "firefox",
    "word": "winword",
    "excel": "excel",
    "powerpoint": "powerpnt",
    "outlook": "outlook",
    "teams": "ms-teams:",
    "spotify": "spotify:",
    "whatsapp": "whatsapp:",
    "camera": "microsoft.windows.camera:",
    "store": "ms-windows-store:",
}

SETTINGS_PAGES = {
    "wifi": "ms-settings:network-wifi",
    "bluetooth": "ms-settings:bluetooth",
    "display": "ms-settings:display",
    "sound": "ms-settings:sound",
    "battery": "ms-settings:batterysaver",
    "updates": "ms-settings:windowsupdate",
    "apps": "ms-settings:appsfeatures",
    "notifications": "ms-settings:notifications",
    "personalization": "ms-settings:personalization",
    "network": "ms-settings:network",
}


def _start_menu_shortcuts() -> list[Path]:
    roots = [
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
        Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
    ]
    found: list[Path] = []
    for root in roots:
        if root.exists():
            found.extend(root.rglob("*.lnk"))
    return found


def _launch(target: str) -> None:
    # `start` resolves PATH entries, App Paths registry entries and URIs alike
    subprocess.Popen(["cmd", "/c", "start", "", target], creationflags=subprocess.CREATE_NO_WINDOW)


@tool(
    "open_app",
    AGENT,
    "Open an application on the PC by its common name (e.g. 'chrome', 'vs code', 'spotify', "
    "'calculator'). Searches the Start Menu if the name is not a known app.",
    {"name": {"type": "string", "description": "App name as the user said it"}},
    ["name"],
)
def open_app(name: str) -> ToolResult:
    key = name.strip().lower()
    if key in KNOWN_APPS:
        _launch(KNOWN_APPS[key])
        return ToolResult(f"Opened {name}.")
    words = key.split()
    matches = [p for p in _start_menu_shortcuts() if all(w in p.stem.lower() for w in words)]
    if matches:
        best = min(matches, key=lambda p: len(p.stem))
        os.startfile(best)
        return ToolResult(f"Opened {best.stem}.")
    try:
        _launch(key)
        return ToolResult(f"Tried to open '{name}' directly; I could not find it in the Start Menu.")
    except OSError as e:
        return ToolResult(f"Could not open {name}: {e}", ok=False)


def _matching_processes(name: str) -> list[psutil.Process]:
    key = name.lower().replace(" ", "")
    alias = KNOWN_APPS.get(name.lower(), "")
    out = []
    for p in psutil.process_iter(["name"]):
        pname = (p.info["name"] or "").lower()
        if not pname.endswith(".exe"):
            continue
        stem = pname[:-4]
        if key in stem or (alias and alias == stem):
            out.append(p)
    return out


@tool(
    "close_app",
    AGENT,
    "Close a running application by name. Unsaved work in that app may be lost.",
    {"name": {"type": "string", "description": "App or process name, e.g. 'chrome', 'notepad'"}},
    ["name"],
    level=ASK,
    confirm=lambda a: f"Close {a['name']}? Unsaved work may be lost.",
)
def close_app(name: str) -> ToolResult:
    from nova.core.guardian import WINDOWS_PARTS

    if name.strip().lower().removesuffix(".exe") in WINDOWS_PARTS:
        return ToolResult(f"{name} is part of Windows. Closing it could take the desktop down, so I won't.", ok=False)
    procs = _matching_processes(name)
    if not procs:
        return ToolResult(f"{name} is not running.", ok=False)
    for p in procs:
        try:
            p.terminate()
        except psutil.Error:
            pass
    return ToolResult(f"Closed {name} ({len(procs)} process{'es' if len(procs) > 1 else ''}).")


@tool(
    "list_running_apps",
    AGENT,
    "List the applications currently running that have open windows.",
    logged=False,
)
def list_running_apps() -> ToolResult:
    names = set()
    for p in psutil.process_iter(["name", "username"]):
        if p.info["username"] and p.info["name"]:
            names.add(p.info["name"].removesuffix(".exe"))
    return ToolResult(", ".join(sorted(names, key=str.lower)))


# ---------- Volume ----------

def _endpoint_volume():
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

    comtypes.CoInitialize()
    speakers = AudioUtilities.GetSpeakers()
    if hasattr(speakers, "EndpointVolume"):  # pycaw >= 20240316
        return speakers.EndpointVolume
    from comtypes import CLSCTX_ALL
    from ctypes import POINTER, cast

    iface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
    return cast(iface, POINTER(IAudioEndpointVolume))


def get_volume() -> int:
    return round(_endpoint_volume().GetMasterVolumeLevelScalar() * 100)


def _set_volume(level: int) -> None:
    _endpoint_volume().SetMasterVolumeLevelScalar(max(0, min(100, level)) / 100, None)


@register_undo("volume")
def _undo_volume(data) -> str:
    _set_volume(data["previous"])
    return f"Volume restored to {data['previous']}%."


@tool(
    "set_volume",
    AGENT,
    "Set the system volume to an absolute level, or change it relatively.",
    {
        "level": {"type": "integer", "description": "Absolute volume 0-100"},
        "change": {"type": "integer", "description": "Relative change, e.g. 10 or -20"},
    },
)
def set_volume(level: int | None = None, change: int | None = None) -> ToolResult:
    previous = get_volume()
    target = level if level is not None else previous + (change or 0)
    target = max(0, min(100, target))
    _set_volume(target)
    return ToolResult(f"Volume set to {target}%.", undo={"kind": "volume", "previous": previous})


@tool(
    "mute",
    AGENT,
    "Mute or unmute the system audio.",
    {"muted": {"type": "boolean"}},
    ["muted"],
)
def mute(muted: bool) -> ToolResult:
    _endpoint_volume().SetMute(int(muted), None)
    return ToolResult("Muted." if muted else "Unmuted.")


# ---------- Brightness ----------

@register_undo("brightness")
def _undo_brightness(data) -> str:
    import screen_brightness_control as sbc

    sbc.set_brightness(data["previous"])
    return f"Brightness restored to {data['previous']}%."


@tool(
    "set_brightness",
    AGENT,
    "Set the screen brightness (works on laptops and supported monitors).",
    {
        "level": {"type": "integer", "description": "Absolute brightness 0-100"},
        "change": {"type": "integer", "description": "Relative change, e.g. 10 or -20"},
    },
)
def set_brightness(level: int | None = None, change: int | None = None) -> ToolResult:
    import screen_brightness_control as sbc

    try:
        previous = sbc.get_brightness(display=0)[0]
    except Exception as e:  # library raises various errors on unsupported displays
        return ToolResult(f"This display doesn't support brightness control ({e}).", ok=False)
    target = max(0, min(100, level if level is not None else previous + (change or 0)))
    sbc.set_brightness(target, display=0)
    return ToolResult(f"Brightness set to {target}%.", undo={"kind": "brightness", "previous": previous})


# ---------- Theme ----------

_THEME_KEY = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def _is_dark_mode() -> bool:
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME_KEY) as k:
        return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0


def _apply_dark_mode(enabled: bool) -> None:
    light = 0 if enabled else 1
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME_KEY, 0, winreg.KEY_SET_VALUE) as k:
        winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, light)
        winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, light)
    # Tell open windows the theme changed
    HWND_BROADCAST, WM_SETTINGCHANGE = 0xFFFF, 0x001A
    ctypes.windll.user32.SendMessageTimeoutW(
        HWND_BROADCAST, WM_SETTINGCHANGE, 0, "ImmersiveColorSet", 0x0002, 1000, None
    )


@register_undo("dark_mode")
def _undo_dark_mode(data) -> str:
    _apply_dark_mode(data["previous"])
    return "Theme restored."


@tool(
    "set_dark_mode",
    AGENT,
    "Switch Windows between dark mode and light mode.",
    {"enabled": {"type": "boolean", "description": "true = dark mode, false = light mode"}},
    ["enabled"],
)
def set_dark_mode(enabled: bool) -> ToolResult:
    previous = _is_dark_mode()
    _apply_dark_mode(enabled)
    return ToolResult(
        f"{'Dark' if enabled else 'Light'} mode on.",
        undo={"kind": "dark_mode", "previous": previous},
    )


# ---------- Settings pages ----------

@tool(
    "open_settings_page",
    AGENT,
    "Open a Windows Settings page so the user can toggle Wi-Fi, Bluetooth, display, sound, etc.",
    {"page": {"type": "string", "enum": sorted(SETTINGS_PAGES)}},
    ["page"],
)
def open_settings_page(page: str) -> ToolResult:
    _launch(SETTINGS_PAGES[page])
    return ToolResult(f"Opened {page} settings.")


# ---------- Power ----------

@tool("lock_pc", AGENT, "Lock the computer.")
def lock_pc() -> ToolResult:
    ctypes.windll.user32.LockWorkStation()
    return ToolResult("Locked.")


@tool(
    "sleep_pc",
    AGENT,
    "Put the computer to sleep.",
    level=ASK,
    confirm=lambda a: "Put the computer to sleep now?",
)
def sleep_pc() -> ToolResult:
    subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
    return ToolResult("Going to sleep.")


@tool(
    "shutdown_pc",
    AGENT,
    "Shut down or restart the computer after a delay. Can be cancelled with cancel_shutdown.",
    {
        "restart": {"type": "boolean", "description": "true to restart instead of shut down"},
        "delay_seconds": {"type": "integer", "description": "Delay before shutting down, default 30"},
    },
    level=ASK,
    confirm=lambda a: f"{'Restart' if a.get('restart') else 'Shut down'} the computer"
    f" in {a.get('delay_seconds', 30)} seconds?",
)
def shutdown_pc(restart: bool = False, delay_seconds: int = 30) -> ToolResult:
    delay = max(5, delay_seconds)
    subprocess.run(["shutdown", "/r" if restart else "/s", "/t", str(delay)], check=False)
    return ToolResult(f"{'Restarting' if restart else 'Shutting down'} in {delay} seconds. Say 'cancel shutdown' to stop it.")


@tool("cancel_shutdown", AGENT, "Cancel a pending shutdown or restart.")
def cancel_shutdown() -> ToolResult:
    r = subprocess.run(["shutdown", "/a"], capture_output=True, text=True)
    return ToolResult("Shutdown cancelled." if r.returncode == 0 else "No shutdown was pending.")


# ---------- Info & screenshots ----------

@tool(
    "get_system_status",
    AGENT,
    "Get current date/time, battery, CPU and memory usage, and volume.",
    logged=False,
)
def get_system_status() -> ToolResult:
    parts = [f"Time: {dt.datetime.now():%A %d %B %Y, %I:%M %p}"]
    bat = psutil.sensors_battery()
    if bat:
        parts.append(f"Battery: {bat.percent:.0f}% ({'charging' if bat.power_plugged else 'on battery'})")
    parts.append(f"CPU: {psutil.cpu_percent(interval=0.3):.0f}%")
    parts.append(f"Memory: {psutil.virtual_memory().percent:.0f}% used")
    try:
        parts.append(f"Volume: {get_volume()}%")
    except Exception:
        pass
    return ToolResult("; ".join(parts))


@tool(
    "take_screenshot",
    AGENT,
    "Take a screenshot of the whole screen and save it to Pictures\\Nova Screenshots.",
)
def take_screenshot() -> ToolResult:
    from PIL import ImageGrab

    folder = Path.home() / "Pictures" / "Nova Screenshots"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"screenshot_{dt.datetime.now():%Y%m%d_%H%M%S}.png"
    ImageGrab.grab(all_screens=True).save(path)
    return ToolResult(f"Screenshot saved to {path}")
