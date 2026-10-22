"""Proactive Alerts (agent 18): Nova speaks up without being asked.

- due reminders, alarms and timers (every few seconds)
- meetings starting soon (Google + Outlook calendars)
- low battery
- new important email (Gmail 'important', Outlook high importance)
- a daily morning briefing (built from real data: calendar, mail, reminders, weather, PC, headlines)
- butler nudges: a break after a long stretch at the PC, charge before a meeting, it's very late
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
        self._working_since = 0.0  # monotonic start of the current stretch at the PC (0 = away)
        self._nudged: set[str] = set()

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
                    if self.settings.butler_nudges:
                        self._check_break()
                        self._check_meeting_battery()
                        self._check_late()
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
        found = important_mail()
        if self._seen_mail is None:
            self._seen_mail = set(found)  # first poll: don't announce mail that was already there
            return
        new = [k for k in found if k not in self._seen_mail]
        self._seen_mail |= set(found)
        if new:
            text = found[new[0]] if len(new) == 1 else f"You have {len(new)} new important emails. " + found[new[0]]
            self.announce(text, self._voice_ok())

    # ------------------------------------------------------------ butler nudges

    def _check_break(self, idle: float | None = None, now: float | None = None) -> None:
        """After break_after_min of use without a 5-minute pause, suggest a break (once per stretch)."""
        from nova.core.guardian import idle_seconds

        idle = idle_seconds() if idle is None else idle
        now = time.monotonic() if now is None else now
        if idle >= 300:
            self._working_since = 0.0
            self._nudged.discard("break")
            return
        if not self._working_since:
            self._working_since = now - idle
            return
        mins = (now - self._working_since) / 60
        if mins >= self.settings.break_after_min and "break" not in self._nudged:
            self._nudged.add("break")
            hours = mins / 60
            self.announce(f"You've been at the computer for {hours:.0f} hour{'s' if round(hours) != 1 else ''} "
                          f"without a break. Perhaps stretch your legs and rest your eyes for five minutes.",
                          self._voice_ok())

    def _check_meeting_battery(self) -> None:
        """A meeting within 30 minutes and the battery won't last: say so while there's time to charge."""
        bat = psutil.sensors_battery()
        if not bat or bat.power_plugged or bat.percent > 40:
            return
        from nova.agents.google import upcoming_google_events
        from nova.agents.microsoft import upcoming_outlook_events

        for fetch in (upcoming_google_events, upcoming_outlook_events):
            try:
                events = fetch(30)
            except Exception:
                continue
            for ev in events:
                key = "battery:" + ev["id"]
                if key not in self._nudged:
                    self._nudged.add(key)
                    self.announce(f"{ev['title']} starts soon and the battery is at {bat.percent:.0f}%. "
                                  f"Plug in now so it lasts the meeting.", self._voice_ok())
                    return

    def _check_late(self, now: dt.datetime | None = None) -> None:
        """Still working after 1 am: one gentle nudge a night (spoken even in quiet hours, they're awake)."""
        from nova.core.guardian import idle_seconds

        now = now or dt.datetime.now()
        key = "late:" + now.date().isoformat()
        if not (1 <= now.hour < 4) or key in self._nudged or idle_seconds() > 120:
            return
        self._nudged.add(key)
        self.announce(f"It's {now:%H:%M}. Shall I set an alarm for the morning before you call it a night?",
                      self.settings.proactive_voice)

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
        self.run_prompt(briefing_prompt(briefing_facts()))


def important_mail() -> dict[str, str]:
    """New important unread mail from the linked accounts: {"g<id>" / "m<id>": "Important email from X: subject"}."""
    found: dict[str, str] = {}
    try:
        from nova.accounts import google_account as ga

        if ga.is_linked():
            gm = ga.service("gmail", "v1")
            res = gm.users().messages().list(userId="me", q="is:unread is:important newer_than:1d",
                                             maxResults=10).execute()
            for m in res.get("messages", []):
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
    return found


def briefing_facts(now: dt.datetime | None = None) -> dict[str, list[str]]:
    """Real data for the morning briefing, section -> lines. Sections with nothing (or an account that isn't
    linked) are left out, so the model never has to invent '[events]' placeholders."""
    now = now or dt.datetime.now()
    facts: dict[str, list[str]] = {}
    end = dt.datetime.combine(now.date(), dt.time(23, 59))
    minutes = max(1, int((end - now).total_seconds() // 60))
    events = []
    try:
        from nova.agents.google import upcoming_google_events
        from nova.agents.microsoft import upcoming_outlook_events

        for fetch in (upcoming_google_events, upcoming_outlook_events):
            try:
                events += fetch(minutes)
            except Exception as e:
                log.info("briefing calendar skipped: %s", e)
    except Exception:
        pass
    if events:
        facts["calendar"] = [f"{dt.datetime.fromisoformat(e['start']).astimezone():%H:%M} {e['title']}"
                             for e in sorted(events, key=lambda e: e["start"])[:6]]
    mail = list(important_mail().values())
    if mail:
        facts["important email"] = mail[:3]
    try:
        rows = storage.query("SELECT text, due_at, kind FROM reminders WHERE active = 1 AND due_at <= ? "
                             "ORDER BY due_at LIMIT 6", (end.timestamp(),))
        if rows:
            facts["reminders today"] = [f"{dt.datetime.fromtimestamp(r['due_at']):%H:%M} {r['text']}" for r in rows]
    except Exception as e:
        log.info("briefing reminders skipped: %s", e)
    try:
        from nova.agents import live

        lines = live.get_weather("", 1).text.splitlines()
        facts["weather"] = [ln for ln in lines if ln and not ln.startswith("(source")][:2]
        news = live.get_news("").text.splitlines()[1:4]
        facts["headlines"] = [n.split(". ", 1)[-1].rsplit(" (", 1)[0] for n in news if n.strip()]
    except Exception as e:
        log.info("briefing weather/news skipped: %s", e)
    try:
        from nova.core import guardian

        if guardian.ACTIVE is not None:
            facts["pc"] = [guardian.ACTIVE.report()]
    except Exception:
        pass
    return {k: v for k, v in facts.items() if v}


def briefing_prompt(facts: dict[str, list[str]]) -> str:
    body = "\n".join(f"{name}:\n" + "\n".join(f"- {line}" for line in lines) for name, lines in facts.items())
    return ("Give me my morning briefing, spoken, under 45 seconds: greet me, then the day's plan (calendar and "
            "reminders), important email, the weather, anything worth knowing about the PC (only problems), and "
            "one or two headlines. Use ONLY the facts below; skip anything not listed and never write "
            "placeholders in brackets. If there are no events or reminders, say the day looks clear.\n"
            f"[briefing facts]\n{body or '(no data available)'}")
