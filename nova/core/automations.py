"""Automation engine: watches triggers and runs automations (SRS 3.8).

State-change triggers (apps, audio device, Wi-Fi, USB, charger, battery) are
detected by polling and comparing with the previous poll; the first poll only
records the current state, so nothing fires just because Nova started.
"""

from __future__ import annotations

import datetime as dt
import logging
import re
import subprocess
import threading
import time
from typing import Callable

import psutil

from nova.agents import automations as autos

log = logging.getLogger("nova.automations")

TICK_S = 5
SLOW_EVERY_S = 30  # Wi-Fi / audio device polling
MAIL_EVERY_S = 300
COOLDOWN_S = 60  # minimum time between two runs of the same event-triggered automation


def current_ssid() -> str:
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True,
                             timeout=10, creationflags=subprocess.CREATE_NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return ""
    if not re.search(r"^\s*State\s*:\s*connected", out, re.M):
        return ""
    m = re.search(r"^\s*SSID\s*:\s*(.+)$", out, re.M)
    return m.group(1).strip() if m else ""


def default_speaker() -> str:
    try:
        import soundcard as sc

        return sc.default_speaker().name
    except Exception:
        return ""


def process_names() -> set[str]:
    names = set()
    for p in psutil.process_iter(["name"]):
        n = (p.info["name"] or "").lower()
        if n:
            names.add(n.removesuffix(".exe"))
    return names


def removable_drives() -> set[str]:
    return {p.device for p in psutil.disk_partitions(all=False) if "removable" in p.opts}


def _app_matches(app: str, names: set[str]) -> bool:
    from nova.agents.system import KNOWN_APPS

    alias = KNOWN_APPS.get(app, "").removesuffix(":").lower()
    key = app.replace(" ", "")
    return any(key in n or (alias and alias == n) for n in names)


class AutomationEngine:
    def __init__(self, run: Callable[[dict, str], None]):
        """run(automation, reason) executes one automation (the app queues it)."""
        self.run = run
        self._stop = threading.Event()
        self._state: dict = {}
        self._seen_mail: dict[int, set[str]] = {}
        self._schedule_fired: dict[int, str] = {}
        self._last_slow = 0.0
        self._last_mail = 0.0

    def start(self) -> None:
        threading.Thread(target=self._loop, name="automations", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    # ---------------------------------------------------------------- events

    def phone_notification(self, app: str, title: str, text: str) -> None:
        blob = f"{title} {text}".lower()
        for a in autos.all_automations(enabled_only=True):
            t = a["trigger"]
            if t["type"] != "phone_notification":
                continue
            if t.get("app_name") and t["app_name"].lower() not in app.lower():
                continue
            if t.get("contains") and t["contains"].lower() not in blob:
                continue
            self._fire(a, f"phone notification from {app}: {title}")

    # ------------------------------------------------------------------ loop

    def _loop(self) -> None:
        first = True
        while not self._stop.is_set():
            try:
                self.check(first)
            except Exception:
                log.exception("automation check failed")
            if first:
                for a in autos.all_automations(enabled_only=True):
                    if a["trigger"]["type"] == "nova_started":
                        self._fire(a, "Nova started")
            first = False
            self._stop.wait(TICK_S)

    def check(self, seed: bool = False, now: dt.datetime | None = None) -> None:
        """One polling pass. `seed` records state without firing."""
        now = now or dt.datetime.now()
        active = autos.all_automations(enabled_only=True)
        types = {a["trigger"]["type"] for a in active}
        prev = dict(self._state)

        # Always keep state current, so a newly added automation compares against fresh state
        self._state["procs"] = process_names()
        bat = psutil.sensors_battery()
        self._state["battery"] = (bat.percent, bat.power_plugged) if bat else None
        self._state["usb"] = removable_drives()
        if seed or time.monotonic() - self._last_slow >= SLOW_EVERY_S:
            self._last_slow = time.monotonic()
            self._state["ssid"] = current_ssid()
            self._state["speaker"] = default_speaker()
        if seed:
            return

        for a in active:
            reason = self._triggered(a, prev, now)
            if reason:
                self._fire(a, reason)

        if "email_from" in types and time.monotonic() - self._last_mail >= MAIL_EVERY_S:
            self._last_mail = time.monotonic()
            for a in active:
                if a["trigger"]["type"] == "email_from":
                    self._check_mail(a)

    def _triggered(self, a: dict, prev: dict, now: dt.datetime) -> str | None:
        t = a["trigger"]
        kind = t["type"]
        cur = self._state

        if kind == "once":
            h, m = map(int, t["time"].split(":"))
            due = dt.datetime.combine(dt.date.fromisoformat(t["date"]), dt.time(h, m))
            # fires once when due (also when Nova was off at that minute, up to a day late); then it switches off
            if a["last_run"] or not (due <= now < due + dt.timedelta(days=1)):
                return None
            return f"scheduled {t['date']} {t['time']}"
        if kind == "schedule":
            h, m = map(int, t["time"].split(":"))
            days = t.get("days") or autos.DAYS
            if autos.DAYS[now.weekday()] not in days or (now.hour, now.minute) != (h, m):
                return None
            # once per scheduled minute (the loop polls several times a minute)
            minute = now.strftime("%Y-%m-%d %H:%M")
            if self._schedule_fired.get(a["id"]) == minute:
                return None
            self._schedule_fired[a["id"]] = minute
            return f"scheduled {t['time']}"
        if kind == "interval":
            return "interval" if time.time() - a["last_run"] >= int(t["minutes"]) * 60 else None

        if kind in ("app_opened", "app_closed") and "procs" in prev:
            before, after = _app_matches(t["app"], prev["procs"]), _app_matches(t["app"], cur["procs"])
            if kind == "app_opened" and after and not before:
                return f"{t['app']} opened"
            if kind == "app_closed" and before and not after:
                return f"{t['app']} closed"
        if kind == "audio_device" and prev.get("speaker") is not None and cur.get("speaker") != prev.get("speaker"):
            if t["device"].lower() in (cur.get("speaker") or "").lower():
                return f"audio device {cur['speaker']} connected"
        if kind == "usb_drive" and "usb" in prev and cur["usb"] - prev["usb"]:
            return f"USB drive {', '.join(sorted(cur['usb'] - prev['usb']))} connected"
        if kind in ("wifi_connected", "wifi_disconnected") and "ssid" in prev and cur.get("ssid") != prev["ssid"]:
            want = (t.get("ssid") or "").lower()
            if kind == "wifi_connected" and cur["ssid"] and (not want or want == cur["ssid"].lower()):
                return f"connected to Wi-Fi {cur['ssid']}"
            if kind == "wifi_disconnected" and prev["ssid"] and (not want or want == prev["ssid"].lower()):
                return f"disconnected from Wi-Fi {prev['ssid']}"
        if kind in ("battery_below", "charger_connected", "charger_disconnected") and prev.get("battery") and cur.get("battery"):
            (p_pct, p_plug), (c_pct, c_plug) = prev["battery"], cur["battery"]
            if kind == "battery_below" and not c_plug and c_pct < t["percent"] <= p_pct:
                return f"battery at {c_pct:.0f}%"
            if kind == "charger_connected" and c_plug and not p_plug:
                return "charger connected"
            if kind == "charger_disconnected" and p_plug and not c_plug:
                return "charger disconnected"
        return None

    def _check_mail(self, a: dict) -> None:
        sender = a["trigger"]["sender"]
        found: dict[str, str] = {}
        try:
            from nova.accounts import google_account as ga

            if ga.is_linked():
                res = ga.service("gmail", "v1").users().messages().list(
                    userId="me", q=f"is:unread from:({sender}) newer_than:1d", maxResults=5).execute()
                for m in res.get("messages", []):
                    found["g" + m["id"]] = "Gmail"
        except Exception as e:
            log.info("automation gmail check skipped: %s", e)
        try:
            from nova.accounts import microsoft_account as ms

            if ms.is_linked():
                data = ms.graph("GET", "/me/mailFolders/inbox/messages", params={
                    "$search": f'"from:{sender}"', "$top": 10, "$select": "id,isRead"})
                for m in data.get("value", []):
                    if not m["isRead"]:
                        found["m" + m["id"]] = "Outlook"
        except Exception as e:
            log.info("automation outlook check skipped: %s", e)
        seen = self._seen_mail.get(a["id"])
        self._seen_mail[a["id"]] = (seen or set()) | set(found)
        if seen is None:
            return  # first check: don't fire for mail that was already there
        new = [k for k in found if k not in seen]
        if new:
            self._fire(a, f"new email from {sender}")

    def _fire(self, a: dict, reason: str) -> None:
        if a["trigger"]["type"] not in ("once", "schedule", "interval") and time.time() - a["last_run"] < COOLDOWN_S:
            return
        autos.mark_run(a["id"], f"started ({reason})")
        if a["trigger"]["type"] == "once":
            autos.storage.execute("UPDATE automations SET enabled = 0 WHERE id = ?", (a["id"],))
        a["last_run"] = time.time()
        log.info("automation %s fired: %s", a["name"], reason)
        self.run(a, reason)
