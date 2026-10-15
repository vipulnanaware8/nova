"""Proactive Alerts (agent 18): Nova speaks up without being asked.

- due reminders, alarms and timers (every few seconds)
- meetings starting soon (Google + Outlook calendars)
- low battery
- new important email (Gmail 'important', Outlook high importance)
- a daily morning briefing
Quiet hours silence everything except reminders the user set themselves.
"""

from __future__ import annotations

import datetime as dt
import logging
import threading
import time
from typing import Callable

import psutil

from nova.config import Settings
from nova.core import storage

log = logging.getLogger("nova.proactive")

TICK_S = 5
SLOW_EVERY_S = 60
MAIL_EVERY_S = 300


def in_quiet_hours(spec: str, now: dt.datetime | None = None) -> bool:
    """spec like '23:00-07:00' (may wrap midnight). Empty = never quiet."""
    if not spec or "-" not in spec:
        return False
    now = now or dt.datetime.now()
    try:
        a, b = (dt.time.fromisoformat(x.strip()) for x in spec.split("-", 1))
    except ValueError:
        return False
    t = now.time()
    return a <= t < b if a <= b else (t >= a or t < b)


class ProactiveService:
    def __init__(
        self,
        settings: Settings,
        announce: Callable[[str, bool], None],
        run_prompt: Callable[[str], None],
        suggest: Callable[[object], None] | None = None,
    ):
        """announce(text, speak) shows a notification and optionally speaks it.
        run_prompt(text) sends a request to the assistant (used for the briefing)."""
        self.settings = settings
        self.announce = announce
        self.run_prompt = run_prompt
        self.suggest = suggest
        self._last_suggest_check = 0.0
        self._stop = threading.Event()
        self._alerted_events: set[str] = set()
        self._seen_mail: set[str] | None = None  # None until first poll seeds it
        self._battery_alerted = False
        self._last_slow = 0.0
        self._last_mail = 0.0

    def start(self) -> None:
        threading.Thread(target=self._loop, name="proactive", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    # ----------------------------------------------------------------- loop

    def _loop(self) -> None:
        while not self._stop.wait(TICK_S):
            try:
                self._check_reminders()
                if not self.settings.proactive_enabled:
                    continue
                now = time.monotonic()
                if now - self._last_slow >= SLOW_EVERY_S:
                    self._last_slow = now
                    self._check_battery()
                    self._check_meetings()
                    self._check_briefing()
                    self._check_journal()
                    self._check_suggestion()
                if self.settings.important_mail_alerts and now - self._last_mail >= MAIL_EVERY_S:
                    self._last_mail = now
                    self._check_mail()
            except Exception:
                log.exception("proactive check failed")

    def _voice_ok(self) -> bool:
        return self.settings.proactive_voice and not in_quiet_hours(self.settings.quiet_hours)

    # --------------------------------------------------------------- checks

    def _check_reminders(self) -> None:
        from nova.agents.reminders import due_items

        for r in due_items():
            label = {"alarm": "Alarm", "timer": "Timer"}.get(r["kind"], "Reminder")
            text = r["text"] if r["kind"] == "timer" else f"{label}: {r['text']}"
            self.announce(text, True)  # the user asked for these, so always speak

    def _check_battery(self) -> None:
        bat = psutil.sensors_battery()
        if not bat:
            return
        low = bat.percent <= self.settings.battery_alert_percent and not bat.power_plugged
        if low and not self._battery_alerted:
            self._battery_alerted = True
            self.announce(f"Battery is at {bat.percent:.0f}%. Please plug in your charger.", self._voice_ok())
        elif not low:
            self._battery_alerted = False

    def _check_meetings(self) -> None:
        from nova.agents.google import upcoming_google_events
        from nova.agents.microsoft import upcoming_outlook_events

        minutes = self.settings.meeting_alert_minutes
        events = []
        for fetch in (upcoming_google_events, upcoming_outlook_events):
            try:
                events += fetch(minutes)
            except Exception as e:  # account expired or offline: skip quietly
                log.info("calendar check skipped: %s", e)
        for ev in events:
            if ev["id"] in self._alerted_events:
                continue
            self._alerted_events.add(ev["id"])
            start = dt.datetime.fromisoformat(ev["start"]).astimezone()
            mins = max(0, round((start - dt.datetime.now().astimezone()).total_seconds() / 60))
            when = "now" if mins == 0 else f"in {mins} minute{'s' if mins != 1 else ''}"
            self.announce(f"{ev['title']} starts {when}.", self._voice_ok())

    def _check_mail(self) -> None:
        found: dict[str, str] = {}
        try:
            from nova.accounts import google_account as ga

            if ga.is_linked():
                gm = ga.service("gmail", "v1")
                res = gm.users().messages().list(userId="me", q="is:unread is:important newer_than:1d",
                                                 maxResults=10).execute()
                for m in res.get("messages", []):
                    if self._seen_mail is None or "g" + m["id"] not in self._seen_mail:
                        meta = gm.users().messages().get(userId="me", id=m["id"], format="metadata",
                                                         metadataHeaders=["From", "Subject"]).execute()
                        hdr = {h["name"]: h["value"] for h in meta["payload"]["headers"]}
                        sender = hdr.get("From", "someone").split("<")[0].strip().strip('"')
                        found["g" + m["id"]] = f"Important email from {sender}: {hdr.get('Subject', '')}"
        except Exception as e:
            log.info("gmail check skipped: %s", e)
        try:
            from nova.accounts import microsoft_account as ms

            if ms.is_linked():
                data = ms.graph("GET", "/me/mailFolders/inbox/messages", params={
                    "$filter": "isRead eq false and importance eq 'high'", "$top": 10,
                    "$select": "id,from,subject"})
                for m in data.get("value", []):
                    sender = (m.get("from") or {}).get("emailAddress", {}).get("name", "someone")
                    found["m" + m["id"]] = f"Important email from {sender}: {m.get('subject', '')}"
        except Exception as e:
            log.info("outlook check skipped: %s", e)

        if self._seen_mail is None:
            self._seen_mail = set(found)  # first poll: don't announce mail that was already there
            return
        new = [k for k in found if k not in self._seen_mail]
        self._seen_mail |= set(found)
        if new:
            text = found[new[0]] if len(new) == 1 else f"You have {len(new)} new important emails. " + found[new[0]]
            self.announce(text, self._voice_ok())

    def _check_journal(self) -> None:
        """Evening summary of the day (daily journal), once a day at journal_time."""
        spec = self.settings.journal_time.strip()
        if not spec or not self.settings.activity_tracking:
            return
        try:
            at = dt.time.fromisoformat(spec)
        except ValueError:
            return
        now = dt.datetime.now()
        start = dt.datetime.combine(now.date(), at)
        if not (start <= now < start + dt.timedelta(hours=2)):
            return
        if storage.get_kv("last_journal") == now.date().isoformat():
            return
        storage.set_kv("last_journal", now.date().isoformat())
        self.run_prompt("Give me my daily journal for today: a short, friendly spoken summary of what I did - "
                        "highlights first, then where my time went. Keep it under a minute.")

    def _check_suggestion(self) -> None:
        """At most one self-learning suggestion a day (checked hourly, not during quiet hours)."""
        if not (self.suggest and self.settings.learning_suggestions) or in_quiet_hours(self.settings.quiet_hours):
            return
        if time.monotonic() - self._last_suggest_check < 3600:
            return
        self._last_suggest_check = time.monotonic()
        from nova.core.learning import next_suggestion

        s = next_suggestion()
        if s is not None:
            self.suggest(s)

    def _check_briefing(self) -> None:
        spec = self.settings.briefing_time.strip()
        if not spec:
            return
        try:
            at = dt.time.fromisoformat(spec)
        except ValueError:
            return
        now = dt.datetime.now()
        today = now.date().isoformat()
        # Fire once a day, any time in the 3 hours after the briefing time (e.g. PC turned on late)
        start = dt.datetime.combine(now.date(), at)
        if not (start <= now < start + dt.timedelta(hours=3)):
            return
        if storage.get_kv("last_briefing") == today:
            return
        storage.set_kv("last_briefing", today)
        self.run_prompt(
            "Give me my morning briefing: greet me, today's calendar events, important unread emails, "
            "and today's reminders. Mention the weather only if you can look it up. Keep it brief."
        )
