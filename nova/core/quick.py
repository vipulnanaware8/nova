"""Instant commands: common requests handled locally in milliseconds, without the AI model.

Only short, unambiguous commands match (the whole sentence must fit a pattern), so
anything more complex still goes to the model. Covers English and simple Hinglish.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import Any, Callable

NUM = r"(\d{1,3})"
WORDS = {"zero": 0, "ten": 10, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
         "seventy": 70, "eighty": 80, "ninety": 90, "hundred": 100, "full": 100, "max": 100, "maximum": 100}


@dataclass
class Quick:
    pattern: re.Pattern
    build: Callable[[re.Match], tuple[str, dict[str, Any]] | str | None]


def _norm(text: str) -> str:
    t = text.lower().strip()
    t = re.sub(r"^(hey |hi |ok |okay )?(nova)[,!. ]*", "", t)
    t = re.sub(r"\b(please|plz|pls|kindly|now|for me|na|jara|zara)\b", " ", t)
    for w, n in WORDS.items():
        t = re.sub(rf"\b{w}\b", str(n), t)
    t = t.replace("%", " ").replace("percent", " ")
    return re.sub(r"[.!?,]+$", "", re.sub(r"\s+", " ", t)).strip()


def _q(regex: str, build) -> Quick:
    return Quick(re.compile(rf"^(?:{regex})$"), build)


def _now_text(kind: str) -> str:
    now = dt.datetime.now()
    if kind == "time":
        return f"It's {now.strftime('%I:%M %p').lstrip('0')}."
    return f"Today is {now.strftime('%A, %d %B %Y')}."


RULES: list[Quick] = [
    # volume
    _q(rf"(?:set |turn |change )?(?:the )?volume (?:to |at )?{NUM}|volume {NUM} (?:karo|kar do|kr do)",
       lambda m: ("set_volume", {"level": int(m.group(1) or m.group(2))})),
    _q(r"(?:turn |make )?(?:the )?volume up|increase (?:the )?volume|louder|awaaz badhao|volume badhao|awaz badhao",
       lambda m: ("set_volume", {"change": 10})),
    _q(r"(?:turn |make )?(?:the )?volume down|decrease (?:the )?volume|lower (?:the )?volume|quieter|awaaz kam karo|"
       r"awaz kam karo|volume kam karo|awaaz kam kar|awaz kam kar",
       lambda m: ("set_volume", {"change": -10})),
    _q(r"mute|mute (?:the )?(?:sound|audio|volume|pc)|awaaz band karo|awaz band karo",
       lambda m: ("mute", {"muted": True})),
    _q(r"unmute|unmute (?:the )?(?:sound|audio|volume|pc)", lambda m: ("mute", {"muted": False})),
    # brightness
    _q(rf"(?:set |turn |change )?(?:the )?brightness (?:to |at )?{NUM}", lambda m: ("set_brightness", {"level": int(m.group(1))})),
    _q(r"(?:increase|raise) (?:the )?brightness|brightness up|brighter", lambda m: ("set_brightness", {"change": 15})),
    _q(r"(?:decrease|lower|reduce) (?:the )?brightness|brightness down|dimmer|dim (?:the )?screen",
       lambda m: ("set_brightness", {"change": -15})),
    # theme
    _q(r"(?:turn on |enable |switch to )?dark mode(?: on)?|dark mode karo", lambda m: ("set_dark_mode", {"enabled": True})),
    _q(r"(?:turn on |enable |switch to )?light mode(?: on)?|dark mode off|turn off dark mode",
       lambda m: ("set_dark_mode", {"enabled": False})),
    # power
    _q(r"lock (?:my |the )?(?:pc|computer|laptop|screen)|lock it|pc lock karo|lock karo", lambda m: ("lock_pc", {})),
    _q(r"take (?:a )?screenshot|screenshot (?:lo|le lo|karo)", lambda m: ("take_screenshot", {})),
    # media
    _q(r"pause|pause (?:the )?(?:music|song|video|media)|stop (?:the )?(?:music|song)|gaana (?:roko|band karo)",
       lambda m: ("media_control", {"action": "play_pause"})),
    _q(r"play|resume|play (?:the )?music|resume (?:the )?(?:music|song|video)", lambda m: ("media_control", {"action": "play_pause"})),
    _q(r"next|next (?:song|track|video)|skip(?: this)?(?: song)?|agla gaana", lambda m: ("media_control", {"action": "next"})),
    _q(r"previous|previous (?:song|track)|go back a song|pichla gaana", lambda m: ("media_control", {"action": "previous"})),
    # apps
    _q(r"open ([a-z][a-z0-9 .+-]{1,30})|([a-z][a-z0-9 .+-]{1,30}) (?:kholo|khol do|open karo)",
       lambda m: _open(m.group(1) or m.group(2))),
    # time / date
    _q(r"what(?:'s| is) the time|what time is it|time (?:kya hai|batao)|kitne baje (?:hai|hain)|current time|time",
       lambda m: _now_text("time")),
    _q(r"what(?:'s| is) (?:the )?(?:date|day) (?:today)?|what(?:'s| is) today(?:'s date)?|today's date|aaj (?:kya )?date "
       r"(?:kya )?hai|date batao",
       lambda m: _now_text("date")),
    # timers
    _q(rf"(?:set |start )?(?:a )?timer (?:for )?{NUM} (?:min|mins|minute|minutes)|{NUM} (?:min|minute) (?:ka )?timer(?: lagao)?",
       lambda m: ("set_timer", {"minutes": int(m.group(1) or m.group(2))})),
    # undo / stop
    _q(r"undo|undo that|undo (?:it|the last action)|wapas karo", lambda m: ("undo_last_action", {})),
]

# Words that make "open X" mean something other than launching an app
_NOT_APPS = {"file", "folder", "the file", "my file", "link", "website", "site", "email", "mail", "chat", "it", "this"}


def _open(name: str):
    name = name.strip()
    if name in _NOT_APPS or any(name.startswith(w + " ") for w in ("my", "the latest", "latest", "that", "this")):
        return None  # e.g. "open my resume" - let the model find the file
    if len(name.split()) > 3:
        return None
    return ("open_app", {"name": name})


def match(text: str) -> tuple[str, dict[str, Any]] | str | None:
    """Returns (tool_name, args), a direct text answer, or None if the model should handle it."""
    t = _norm(text)
    if not t or len(t.split()) > 8:
        return None
    for rule in RULES:
        m = rule.pattern.match(t)
        if m:
            return rule.build(m)
    return None
