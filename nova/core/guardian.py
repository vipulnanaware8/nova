"""Guardian: Nova watches the PC and warns before problems bite (JARVIS-style).

- PC health: CPU or memory pegged for minutes (names the hungriest app), a drive almost full,
  the app in front not responding
- Internet: connection dropped / back online (and for how long it was down)
- Security: a USB device never seen before, a new program set to start with Windows,
  Windows Defender finding a threat. (Failed Windows logins need admin rights to read; the camera guard
  in core/sentry.py covers strangers at the PC instead.)

Serious warnings also go to the owner's WhatsApp / Telegram (send_phone) when that's switched on.
Each kind of warning has a cooldown so Nova doesn't nag.
"""

from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import socket
import threading
import time
import winreg
from pathlib import Path
from typing import Callable

import psutil

from nova.config import Settings
from nova.core import storage
from nova.core.proactive import in_quiet_hours
from nova.core.tools import ToolResult, tool

log = logging.getLogger("nova.guardian")

ACTIVE: "Guardian | None" = None
HUD: "Callable[[bool], None] | None" = None  # set by the app: HUD(True) opens the full-screen HUD, False closes it

TICK_S = 5
CPU_LIMIT, RAM_LIMIT = 90.0, 95.0
PEGGED_S = 180  # CPU / memory must stay above the limit this long
DISK_MIN_GB, DISK_MIN_PCT = 5.0, 5.0
COOLDOWN = {"cpu": 2 * 3600, "ram": 2 * 3600, "disk": 6 * 3600, "hung": 30 * 60}
NET_HOSTS = (("1.1.1.1", 443), ("8.8.8.8", 53), ("208.67.222.222", 443))
DEFENDER_LOG = "Microsoft-Windows-Windows Defender/Operational"
RUN_KEYS = [(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run"),
            (winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\Run"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\Microsoft\Windows\CurrentVersion\RunOnce"),
            (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Run")]
SKIP_USB = re.compile(r"root hub|composite device|generic usb hub|usb hub", re.I)
USB_ENUM = r"SYSTEM\CurrentControlSet\Enum\USB"
VIDPID = re.compile(r"VID_[0-9A-F]{4}&PID_[0-9A-F]{4}", re.I)
USB_KV = "guardian_usb2"  # v2: the list now comes from the registry, so the old snapshot is re-seeded


def internet_up() -> bool:
    for host, port in NET_HOSTS:
        try:
            with socket.create_connection((host, port), timeout=3):
                return True
        except OSError:
            continue
    return False


def idle_seconds() -> float:
    """Seconds since the last keyboard / mouse input on this PC."""

    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]

    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
        return 0.0
    return max(0.0, (ctypes.windll.kernel32.GetTickCount() - info.dwTime) / 1000)


def pc_locked() -> bool:
    """True while the Windows lock screen is up (no input desktop for this session)."""
    user32 = ctypes.windll.user32
    desk = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
    if not desk:
        return True
    ok = user32.SwitchDesktop(desk)
    user32.CloseDesktop(desk)
    return not ok


def hung_foreground() -> str | None:
    """Name of the foreground app if Windows says it's not responding."""
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd or not user32.IsHungAppWindow(hwnd):
        return None
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name()
    except psutil.Error:
        return "An app"


# Closing these takes the desktop down or restarts the PC, so Nova never offers it
WINDOWS_PARTS = {"dwm", "explorer", "csrss", "winlogon", "wininit", "services", "lsass", "smss", "svchost", "system",
                 "sihost", "fontdrvhost"}


def _committed(m) -> int:
    """Memory a process has claimed, also what Windows moved to the disk: a leaking Wi-Fi driver process held 14 GB
    but showed only 38 MB of it in use."""
    return getattr(m, "private", 0) or m.rss


def top_process(key: str) -> str:
    """The app using the most CPU ('cpu') or memory ('ram'), as 'name (x)'; an app's processes are added up."""
    totals: dict[str, float] = {}
    if key == "cpu":  # a process's CPU % needs two samples
        for p in psutil.process_iter():
            try:
                p.cpu_percent(None)
            except psutil.Error:
                pass
        time.sleep(0.5)
    for p in psutil.process_iter(["name", "memory_info"]):
        try:
            v = p.cpu_percent(None) if key == "cpu" else _committed(p.info["memory_info"])
        except (psutil.Error, AttributeError):
            continue
        name = p.info["name"] or ""
        if name not in ("", "System Idle Process", "System", "Memory Compression"):
            totals[name] = totals.get(name, 0.0) + v
    if not totals:
        return ""
    best, val = max(totals.items(), key=lambda kv: kv[1])
    return f"{best} ({val / psutil.cpu_count():.0f}%)" if key == "cpu" else f"{best} ({val / 2**30:.1f} GB)"


def low_disks() -> list[str]:
    out = []
    for part in psutil.disk_partitions(all=False):
        if "fixed" not in part.opts:
            continue
        try:
            u = psutil.disk_usage(part.mountpoint)
        except OSError:
            continue
        free_gb = u.free / 2**30
        if free_gb < DISK_MIN_GB or 100 - u.percent < DISK_MIN_PCT:
            out.append(f"{part.mountpoint.rstrip(chr(92))} has only {free_gb:.1f} GB free")
    return out


def startup_entries() -> dict[str, str]:
    """Programs that start with Windows: {"name": "command"} from the Run keys and Startup folders."""
    out = {}
    for root, path in RUN_KEYS:
        try:
            with winreg.OpenKey(root, path) as k:
                for i in range(winreg.QueryInfoKey(k)[1]):
                    name, value, _ = winreg.EnumValue(k, i)
                    out[name] = str(value)
        except OSError:
            continue
    folders = [Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\Startup",
               Path(os.environ.get("PROGRAMDATA", "")) / r"Microsoft\Windows\Start Menu\Programs\StartUp"]
    for folder in folders:
        try:
            for f in folder.iterdir():
                if f.name.lower() != "desktop.ini":
                    out[f.stem] = str(f)
        except OSError:
            continue
    return out


def usb_devices() -> dict[str, str]:
    """USB devices this PC knows {"VID_xxxx&PID_yyyy": "friendly name"} (hubs left out), from the registry.

    This used to ask WMI, which meant COM objects created on the guardian thread and released by Python's
    garbage collector on whichever thread happened to run it - Windows logged "exception releasing IUnknown"
    and the process heap was corrupted (two crashes, exit 0xC0000374/0xC0000409). The registry needs no COM.
    Windows writes a key the first time a device is plugged in, so a device never seen before shows up here.
    """
    out: dict[str, str] = {}
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, USB_ENUM)
    except OSError:
        return out
    with root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            key = winreg.EnumKey(root, i)
            m = VIDPID.match(key)
            if not m:
                continue
            name = ""
            try:
                with winreg.OpenKey(root, key) as device:
                    for j in range(winreg.QueryInfoKey(device)[0]):
                        with winreg.OpenKey(device, winreg.EnumKey(device, j)) as instance:
                            for value in ("FriendlyName", "DeviceDesc"):
                                try:  # "@usbvideo.inf,%desc%;USB Video Device" -> "USB Video Device"
                                    text = str(winreg.QueryValueEx(instance, value)[0]).split(";")[-1].strip()
                                except OSError:
                                    continue
                                if text and not SKIP_USB.search(text):
                                    name = text
                                    break
                        if name:
                            break
            except OSError:
                continue
            if name:
                out[m.group(0).upper()] = name
    return out


def defender_threats(after_id: int) -> tuple[list[str], int]:
    """Threats Windows Defender reported after event record after_id -> (["Threat name: file"], newest id)."""
    import win32evtlog

    h = win32evtlog.EvtQuery(DEFENDER_LOG, win32evtlog.EvtQueryReverseDirection,
                             "*[System[(EventID=1116 or EventID=1006 or EventID=1015)]]")
    found, newest = [], after_id
    for ev in win32evtlog.EvtNext(h, 10):
        xml = win32evtlog.EvtRender(ev, win32evtlog.EvtRenderEventXml)
        rid = int(re.search(r"<EventRecordID>(\d+)", xml).group(1))
        if rid <= after_id:
            break
        newest = max(newest, rid)
        name = re.search(r"<Data Name='Threat Name'>([^<]*)", xml) or re.search(r'<Data Name="Threat Name">([^<]*)', xml)
        path = re.search(r"<Data Name=.Path.>([^<]*)", xml)
        found.append((name.group(1) if name else "Unknown threat") + (f": {path.group(1)[:120]}" if path else ""))
    return found, newest


def defender_latest_id() -> int:
    import win32evtlog

    h = win32evtlog.EvtQuery(DEFENDER_LOG, win32evtlog.EvtQueryReverseDirection, "*")
    ev = win32evtlog.EvtNext(h, 1)
    if not ev:
        return 0
    return int(re.search(r"<EventRecordID>(\d+)", win32evtlog.EvtRender(ev[0], win32evtlog.EvtRenderEventXml)).group(1))


class Guardian:
    def __init__(self, settings: Settings, announce: Callable[[str, bool], None],
                 send_phone: Callable[[str], bool] | None = None):
        """announce(text, speak) shows (and maybe speaks) an alert; send_phone(text) -> sent to WhatsApp/Telegram."""
        self.settings = settings
        self.announce = announce
        self.send_phone = send_phone
        self._stop = threading.Event()
        self._last: dict[str, float] = {}
        self._above = {"cpu": 0.0, "ram": 0.0}  # since when (monotonic) the limit is exceeded, 0 = not
        self.online = True
        self._down_since = 0.0
        self._net_fails = 0
        self.alerts: list[tuple[float, str]] = []  # recent warnings (HUD / status report)
        self._hung: str | None = None

    def start(self) -> None:
        threading.Thread(target=self._loop, name="guardian", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    # ----------------------------------------------------------------- alerts

    def warn(self, kind: str, text: str, serious: bool = False, key: str | None = None) -> bool:
        """Show one warning unless the same one was shown within its cooldown. serious -> also to the phone."""
        key = key or kind
        now = time.monotonic()
        if now - self._last.get(key, -1e9) < COOLDOWN.get(kind, 0):
            return False
        self._last[key] = now
        self.alerts = (self.alerts + [(time.time(), text)])[-20:]
        log.info("guardian %s: %s", kind, text)
        speak = self.settings.proactive_voice and not in_quiet_hours(self.settings.quiet_hours)
        self.announce(("🛡️ " if serious else "") + text, speak)
        if serious and self.settings.guardian_phone_alerts and self.send_phone:
            try:
                self.send_phone(f"🛡️ Nova: {text}")
            except Exception:
                log.exception("phone alert failed")
        return True

    # ------------------------------------------------------------------- loop

    def _loop(self) -> None:
        tick = 0
        while not self._stop.wait(TICK_S):
            tick += 1
            for every, check, on in ((2, self.check_internet, "guardian_internet"),
                                     (2, self.check_hung, "guardian_health"),
                                     (6, self.check_load, "guardian_health"),
                                     (6, self.check_usb, "guardian_security"),
                                     (60, self.check_disk, "guardian_health"),
                                     (12, self.check_startup, "guardian_security"),
                                     (60, self.check_defender, "guardian_security")):
                if tick % every == 0 and getattr(self.settings, on):
                    try:
                        check()
                    except Exception:
                        log.exception("guardian check %s failed", check.__name__)

    # ----------------------------------------------------------------- checks

    def check_internet(self) -> None:
        if internet_up():
            if not self.online and self._down_since:
                mins = (time.monotonic() - self._down_since) / 60
                if mins >= 0.5:
                    self.warn("net_up", f"Back online. The internet was down for {_minutes(mins)}.")
            self.online, self._net_fails, self._down_since = True, 0, 0.0
            return
        self._net_fails += 1
        if self.online and self._net_fails >= 2:  # two misses in a row (~20 s): really down
            self.online = False
            self._down_since = time.monotonic() - 4 * TICK_S  # the first miss was two checks ago
            self.warn("net_down", "The internet connection dropped. I'll tell you when it's back.")

    def check_load(self) -> None:
        now = time.monotonic()
        values = {"cpu": psutil.cpu_percent(None), "ram": psutil.virtual_memory().percent}
        limits = {"cpu": CPU_LIMIT, "ram": RAM_LIMIT}
        for kind, value in values.items():
            if value < limits[kind]:
                self._above[kind] = 0.0
                continue
            self._above[kind] = self._above[kind] or now
            if now - self._above[kind] >= PEGGED_S:
                top = top_process(kind)
                what = "The processor" if kind == "cpu" else "Memory"
                self.warn(kind, f"{what} has been at {value:.0f}% for a few minutes"
                                + (f"; {top} is using the most." if top else "."))

    def check_hung(self) -> None:
        name = hung_foreground()
        if name and name == self._hung:  # still not responding 10 s later
            if name.lower().removesuffix(".exe") in WINDOWS_PARTS:
                self.warn("hung", "Windows itself is responding slowly, often because memory is full. Closing a few "
                                  "browser tabs or big apps helps.", key="hung:windows")
                return
            self.warn("hung", f"{name} is not responding. Say \"close {name.removesuffix('.exe')}\" if you want "
                              f"me to end it.", key=f"hung:{name}")
        self._hung = name

    def check_disk(self) -> None:
        for text in low_disks():
            self.warn("disk", f"Storage is almost full: {text}.", serious=True, key="disk:" + text[:3])

    def check_usb(self) -> None:
        devices = usb_devices()
        known = set(json.loads(storage.get_kv(USB_KV, "[]") or "[]"))
        if not known:  # first run: everything connected now is the owner's
            storage.set_kv(USB_KV, json.dumps(sorted(devices)))
            return
        new = {k: v for k, v in devices.items() if k not in known}
        if new:
            storage.set_kv(USB_KV, json.dumps(sorted(known | set(new))))
            for vp, name in new.items():
                away = pc_locked() or idle_seconds() > 300
                self.warn("usb", f"A USB device I've never seen before was connected: {name}."
                                 + (" Nobody seems to be at the PC." if away else ""),
                          serious=away, key="usb:" + vp)

    def check_startup(self) -> None:
        now = startup_entries()
        saved = storage.get_kv("guardian_startup", "")
        storage.set_kv("guardian_startup", json.dumps(now))
        if not saved:
            return
        before = json.loads(saved)
        for name, cmd in now.items():
            if name not in before and "nova" not in name.lower():
                self.warn("startup", f"A new program was set to start with Windows: {name} ({cmd[:100]}). "
                                     f"If you didn't install something just now, check it.",
                          serious=True, key="startup:" + name)

    def check_defender(self) -> None:
        last = int(storage.get_kv("guardian_defender", "0") or 0)
        if not last:
            storage.set_kv("guardian_defender", str(defender_latest_id()))
            return
        threats, newest = defender_threats(last)
        if newest > last:
            storage.set_kv("guardian_defender", str(newest))
        for t in threats:
            self.warn("defender", f"Windows Defender found a threat: {t}.", serious=True, key="defender:" + t[:60])

    # ----------------------------------------------------------------- report

    def report(self) -> str:
        vm, cpu = psutil.virtual_memory(), psutil.cpu_percent(0.3)
        parts = [f"CPU {cpu:.0f}%", f"memory {vm.percent:.0f}% ({vm.available / 2**30:.1f} GB free)"]
        for part in psutil.disk_partitions(all=False):
            try:
                u = psutil.disk_usage(part.mountpoint)
                parts.append(f"{part.mountpoint.rstrip(chr(92))} {u.free / 2**30:.0f} GB free")
            except OSError:
                continue
        bat = psutil.sensors_battery()
        if bat:
            parts.append(f"battery {bat.percent:.0f}%" + (" charging" if bat.power_plugged else ""))
        parts.append("internet " + ("OK" if self.online else "DOWN"))
        up = time.time() - psutil.boot_time()
        parts.append(f"up {_minutes(up / 60)}")
        from nova.core import sentry

        if sentry.ACTIVE is not None:
            parts.append(sentry.ACTIVE.status_text())
        top = top_process("ram")
        text = "PC status: " + ", ".join(parts) + "." + (f" Biggest memory user: {top}." if top else "")
        recent = [t for at, t in self.alerts if time.time() - at < 24 * 3600][-5:]
        if recent:
            text += " Warnings today: " + " | ".join(recent)
        return text


def _minutes(mins: float) -> str:
    if mins < 1.5:
        return "a minute"
    if mins < 90:
        return f"{mins:.0f} minutes"
    return f"{mins / 60:.1f} hours"


@tool(
    "pc_health_report",
    "system",
    "Full status of this PC like JARVIS: CPU, memory, free disk space, battery, internet, uptime, the app using the "
    "most memory, and today's guardian warnings (internet drops, new USB devices, startup programs, Defender "
    "threats). Use for 'system status', 'how is my PC', 'diagnostics', 'anything wrong with my computer'.",
    logged=False,
)
def pc_health_report() -> ToolResult:
    g = ACTIVE or Guardian(Settings(), lambda t, s: None)
    return ToolResult(g.report())


@tool(
    "show_hud",
    "system",
    "Open or close the full-screen JARVIS-style HUD (live CPU, memory, disk, network, weather, headlines, "
    "reminders, guardian warnings). Use for 'show HUD', 'status display', 'JARVIS mode', 'show me the dashboard "
    "on screen'.",
    {"open": {"type": "boolean", "description": "true = open (default), false = close"}},
    logged=False,
    available=lambda: HUD is not None,
)
def show_hud(open: bool = True) -> ToolResult:  # noqa: A002 - the model's argument name
    HUD(bool(open))
    return ToolResult("HUD opened." if open else "HUD closed.")
