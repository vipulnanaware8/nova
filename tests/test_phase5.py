"""Tests: activity tracking, daily journal, self-learning, Voice ID + guest mode, barge-in mode,
teach by demonstration, task board labels, web dashboard."""

from __future__ import annotations

import datetime as dt
import os
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from nova.config import Settings
from nova.core import activity, learning, storage
from nova.core.actionlog import ActionLog
from nova.core.tools import REGISTRY, load_all_agents
from tests.test_core import FakeClient, msg, text_block

load_all_agents()


# ---------------------------------------------------------------- activity


@pytest.mark.parametrize("app,title,expected", [
    ("chrome", "YouTube - Google Chrome", "YouTube"),
    ("winword", "Report.docx - Word", "Report.docx"),
    ("msedge", "Bank - Personal - Microsoft​ Edge", "Bank - Personal"),
    ("chrome", "New Incognito tab - Google Chrome", "[private]"),
    ("keepass", "Database.kdbx", "[private]"),
])
def test_clean_title(app, title, expected):
    assert activity.clean_title(app, title) == expected


def test_record_and_day_summary():
    t = dt.datetime(2026, 10, 9, 9, 5).timestamp()
    activity.record("code", "nova/app.py", 1800, when=t)
    activity.record("code", "nova/app.py", 600, when=t + 2000)
    activity.record("chrome", "YouTube", 900, when=t + 100)
    s = activity.day_summary("2026-10-09")
    assert s["active_minutes"] == 55
    assert s["apps"][0] == {"app": "VS Code", "minutes": 40, "first": t}
    assert s["titles"][0]["title"] == "nova/app.py" and s["titles"][0]["minutes"] == 40


# ----------------------------------------------------------------- journal


def test_daily_journal_collects_facts():
    from nova.agents import journal
    from nova.agents.reminders import _add

    today = dt.date.today()
    base = dt.datetime.combine(today, dt.time(10, 0)).timestamp()
    activity.record("winword", "Thesis.docx", 3600, when=base)
    activity.record("chrome", "[private]", 600, when=base)
    _add("Call Dad", base + 3600, "none", "reminder")
    out = journal.daily_journal("today").text
    assert "Active at the PC: 1 h 10 min" in out
    assert "Word 60 min" in out and "Thesis.docx" in out
    assert "[private]" not in out
    assert "Call Dad" in out
    assert not journal.daily_journal("not a date").ok


# ------------------------------------------------------------ self-learning


def _usage_on(day: dt.date, app: str, hh: int, mm: int):
    activity.record(app, "x", 600, when=dt.datetime.combine(day, dt.time(hh, mm)).timestamp())


def test_morning_routine_suggestion_and_dismiss():
    today = dt.date(2026, 10, 12)  # a Monday
    for back in range(1, 15):
        d = today - dt.timedelta(days=back)
        if d.weekday() >= 5:
            continue
        _usage_on(d, "chrome", 9, 5 + back % 3)
        _usage_on(d, "code", 9, 12)
        _usage_on(d, "spotify", 9, 20)
        _usage_on(d, "notepad", 15, back * 2 % 50)  # irregular
    s = learning.next_suggestion(today)
    assert s is not None
    assert s.trigger == {"type": "schedule", "time": "09:00", "days": ["mon", "tue", "wed", "thu", "fri"]}
    assert "Chrome" in s.instruction and "VS Code" in s.instruction and "Spotify" in s.instruction
    assert "Notepad" not in s.instruction
    assert learning.next_suggestion(today) is None  # max one a day
    learning.dismiss(s.key)
    storage.set_kv("last_suggestion_day", "")
    assert learning.next_suggestion(today) is None  # dismissed for good
    storage.set_kv("dismissed_suggestions", "[]")
    assert "created" in learning.accept(s)
    storage.set_kv("last_suggestion_day", "")
    assert learning.next_suggestion(today) is None  # already automated


def test_no_suggestion_without_a_pattern():
    today = dt.date(2026, 10, 12)
    _usage_on(today - dt.timedelta(days=1), "chrome", 9, 0)
    assert learning.next_suggestion(today) is None


# --------------------------------------------------------- voice id / guest


def test_voice_id_threshold_and_enroll(monkeypatch):
    from nova import secure_store
    from nova.voice import voiceid

    saved = {}
    monkeypatch.setattr(secure_store, "save", lambda name, data: saved.__setitem__(name, data))
    monkeypatch.setattr(secure_store, "load", lambda name: saved.get(name))
    monkeypatch.setattr(secure_store, "delete", lambda name: saved.pop(name, None))
    s = Settings()
    v = voiceid.VoiceID(s)
    assert not v.enrolled and v.is_owner(np.zeros(32000, np.float32)) is None

    owner = np.array([1.0, 0.0, 0.0], np.float32)
    other = np.array([0.4, 0.9, 0.0], np.float32) / np.linalg.norm([0.4, 0.9, 0.0])
    voices = {1: owner, 2: owner * 0.98 + np.array([0, 0.2, 0], np.float32), 3: other}
    monkeypatch.setattr(v, "embed", lambda audio: None if len(audio) < 16000 else
                        voices[int(audio[0])] / np.linalg.norm(voices[int(audio[0])]))
    clip = lambda k, n=32000: np.full(n, k, np.float32)  # noqa: E731
    assert v.enroll([clip(1), clip(2)]) > 0.95
    assert v.enrolled and "voice_profile" in saved
    assert v.is_owner(clip(1)) is True
    assert v.is_owner(clip(3)) is False
    assert v.is_owner(clip(1, 8000)) is None  # too short to tell
    s.voice_id_enabled = False
    assert v.is_owner(clip(3)) is None
    with pytest.raises(ValueError):
        v.enroll([clip(1, 100)])
    v.reset()
    assert not v.enrolled


def test_guest_mode_limits_tools_and_resets(tmp_path):
    from nova.core.assistant import Assistant

    a = Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True, lambda *x: None)
    a.provider.client = FakeClient([msg("end_turn", text_block("hi owner")), msg("end_turn", text_block("hi guest")),
                                    msg("end_turn", text_block("only the owner can do that"))])
    a.handle("hello", "voice")
    a.handle("what's playing", "voice", guest=True)
    guest_req = a.provider.client.requests[1]
    names = {t.get("name") for t in guest_req["tools"]}
    assert "media_control" in names and "gmail_search" not in names and "delete_path" not in names
    assert {"type": "computer_toolset_20260801"} not in guest_req["tools"]
    assert len(guest_req["messages"]) == 1  # fresh conversation, not the owner's
    assert "[guest]" in guest_req["messages"][0]["content"]
    # instant commands: harmless ones work for guests, personal ones go to the (restricted) model
    assert a.handle("lock my pc", "voice", guest=True) == "only the owner can do that"
    assert a.handle("what time is it", "voice", guest=True).startswith("It's ")


def test_barge_in_modes(monkeypatch):
    from nova.voice import engine

    s = Settings()
    v = engine.VoiceEngine(s, lambda *a: None, lambda: None, lambda st: None, lambda l: None, lambda: False)
    s.barge_in = "any"
    assert v._barge_any()
    s.barge_in = "name"
    assert not v._barge_any()
    s.barge_in = "auto"
    monkeypatch.setattr(engine, "uses_headphones", lambda: True)
    assert v._barge_any()
    v._headphones = (0.0, False)
    monkeypatch.setattr(engine, "uses_headphones", lambda: False)
    assert not v._barge_any()


# ------------------------------------------------- teach by demonstration


def test_strip_stop_hotkey():
    from nova.agents.demos import strip_hotkey

    events = [{"t": 0.1, "type": "down", "x": 1, "y": 1, "button": "left"},
              {"t": 0.2, "type": "key_down", "key": "c:a"}, {"t": 0.3, "type": "key_up", "key": "c:a"},
              {"t": 1.0, "type": "key_down", "key": "Key.ctrl_l"}, {"t": 1.1, "type": "key_down", "key": "Key.alt_l"},
              {"t": 1.2, "type": "key_down", "key": "vk:82"}]
    assert strip_hotkey(events, "ctrl+alt+r") == events[:3]


def test_demo_save_list_replay_forget(monkeypatch):
    from nova.agents import demos

    events = [{"t": 0.0, "type": "down", "x": 10, "y": 20, "button": "left"},
              {"t": 0.1, "type": "up", "x": 10, "y": 20, "button": "left"},
              {"t": 0.2, "type": "key_down", "key": "c:h"}, {"t": 0.25, "type": "key_up", "key": "c:h"}]
    demos.save("Fill Form", events)
    assert "fill form" in demos.list_taught_tasks().text

    log = []

    class FakeMouse:
        position = (5, 5)

        def press(self, b): log.append(("press", b, self.position))
        def release(self, b): log.append(("release", b))
        def scroll(self, dx, dy): log.append(("scroll", dx, dy))

    class FakeKeyboard:
        def press(self, k): log.append(("kpress", k))
        def release(self, k): log.append(("krelease", k))

    fake_mouse = SimpleNamespace(Controller=FakeMouse, Button=SimpleNamespace(left="LEFT"))
    fake_kb = SimpleNamespace(Controller=FakeKeyboard, Key=SimpleNamespace(), KeyCode=SimpleNamespace())
    import pynput

    monkeypatch.setattr(pynput, "mouse", fake_mouse)
    monkeypatch.setattr(pynput, "keyboard", fake_kb)
    monkeypatch.setattr(demos.time, "sleep", lambda s: None)
    assert demos.do_taught_task("fill form").ok
    assert ("press", "LEFT", (10, 20)) in log and ("kpress", "h") in log and ("krelease", "h") in log
    assert REGISTRY["do_taught_task"].level == "ask"
    assert not demos.do_taught_task("unknown").ok
    assert demos.forget_taught_task("Fill Form").ok


# ---------------------------------------------------------------- task board


def test_task_board_labels():
    from nova.ui.taskboard import step_label

    assert step_label("gmail_search") == "Checking Gmail"
    assert step_label("mcp_github_create_issue") == "Plug-in: create issue"
    assert step_label("set_dark_mode") == "Set dark mode"


# -------------------------------------------------------------- dashboard


def test_dashboard_owner_only(tmp_path, monkeypatch):
    monkeypatch.setenv("NOVA_SYNC_SECRET", "x" * 48)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    from fastapi.testclient import TestClient
    from nova_sync.main import create_app

    from nova.sync import dashboard

    app = create_app(str(tmp_path / "sync.db"))
    app.include_router(dashboard.router)
    c = TestClient(app)
    owner = c.post("/auth/register", json={"email": "me@x.com", "name": "Me", "password": "password123"}).json()
    other = c.post("/auth/register", json={"email": "o@x.com", "name": "O", "password": "password123"}).json()
    monkeypatch.setattr(dashboard, "_pc_user", lambda: owner["user_id"])
    dashboard.set_command_handler(lambda text: f"echo: {text}")
    h = {"Authorization": f"Bearer {owner['token']}"}

    assert "Nova Dashboard" in c.get("/dashboard").text
    assert c.get("/api/dash/summary", headers={"Authorization": f"Bearer {other['token']}"}).status_code == 401
    activity.record("code", "app.py", 600)
    storage.execute("INSERT INTO memories (content, category, created_at) VALUES ('Likes chai', 'preference', 0)")
    d = c.get("/api/dash/summary", headers=h).json()
    assert d["active_minutes"] == 10 and d["apps"][0]["app"] == "VS Code"
    assert d["memories"][0]["content"] == "Likes chai"
    assert c.post("/api/dash/command", json={"text": "hi"}, headers=h).json() == {"reply": "echo: hi"}
    mid = d["memories"][0]["id"]
    assert c.delete(f"/api/dash/memories/{mid}", headers=h).status_code == 200
    monkeypatch.setattr(dashboard, "_pc_user", lambda: None)
    assert c.get("/api/dash/summary", headers=h).status_code == 409


# ------------------------------------------------------- wake word: only "Hey Nova"


def _w(word, start, end, conf=1.0):
    return {"word": word, "start": start, "end": end, "conf": conf}


@pytest.mark.parametrize("words,woke", [
    ([_w("hey", 0.0, 0.3), _w("nova", 0.35, 0.8)], True),
    ([_w("hey", 0.0, 0.3), _w("nova", 0.35, 0.8), _w("[unk]", 1.0, 2.0)], True),
    ([_w("nova", 0.35, 0.8)], False),                                    # name alone
    ([_w("[unk]", 0.0, 0.5), _w("nova", 0.6, 1.0)], False),
    ([_w("hey", 0.0, 0.3), _w("[unk]", 0.4, 1.0), _w("nova", 1.1, 1.5)], False),  # not together
    ([_w("hey", 0.0, 0.3), _w("nova", 2.0, 2.4)], False),                # long pause between
    ([_w("hey", 0.0, 0.3, 0.5), _w("nova", 0.35, 0.8)], False),          # "hey" unclear
])
def test_find_wake(words, woke):
    from nova.voice.engine import find_wake

    assert (find_wake(words, {"nova"}) is not None) is woke


def test_on_final_wakes_only_on_hey_nova(monkeypatch):
    from nova.voice.engine import VoiceEngine

    stops, records = [], []
    busy = {"v": False}
    v = VoiceEngine(Settings(), lambda *a: None, lambda: stops.append(1), lambda s: None, lambda l: None,
                    lambda: busy["v"])
    monkeypatch.setattr(v, "_record", lambda mode, first=None: records.append(mode))
    v._on_final({"result": [_w("nova", 0.1, 0.5)]}, [])
    assert records == [] and stops == []                    # idle + "Nova" alone: stays asleep
    v._on_final({"result": [_w("hey", 0.0, 0.3), _w("nova", 0.35, 0.8)]}, [])
    assert records == ["record"]                            # "Hey Nova" wakes her
    busy["v"] = True
    v._on_final({"result": [_w("nova", 0.1, 0.5), _w("stop", 0.6, 0.9)]}, [])
    assert stops == [1] and records == ["record"]           # "Nova stop" while busy: stop only
    v._on_final({"result": [_w("nova", 0.1, 0.5)]}, [])
    assert stops == [1, 1] and records == ["record", "record"]  # "Nova" while busy: interrupt + listen


@pytest.mark.parametrize("text,rest", [
    ("Hey Nova, open Chrome.", "open Chrome."),
    ("hey noah what time is it", "what time is it"),
    ("Hi Nova", ""),
    ("हे नोवा यूट्यूब खोलो", "यूट्यूब खोलो"),
    ("Nova open chrome", None),              # phone hands-free needs the full "Hey Nova"
    ("hey mom are you coming", None),
    ("I was telling him about Nova", None),
    ("hey", None),
])
def test_split_wake_for_phone(text, rest):
    from nova.voice.engine import split_wake

    assert split_wake(text, {"nova"}) == rest


@pytest.mark.parametrize("text,rest", [
    ("ok thanks. Hey Nova, what's the time?", "what's the time?"),   # tail of an earlier sentence
    ("Hey Nova", ""),
    ("so I told her hey nova is great", None),                       # more than 3 words before it
    ("we went there yesterday", None),
])
def test_split_wake_background_listener(text, rest):
    """Clips from the phone's always-on listener include ~2 s from before the wake word."""
    from nova.voice.engine import split_wake

    assert split_wake(text, {"nova"}, max_lead=3) == rest
    assert split_wake("ok thanks. Hey Nova, what's the time?", {"nova"}) is None  # app listener stays strict


def test_configure_google_signin(tmp_path, monkeypatch):
    """The in-app sync server accepts the phone's Web client and this PC's Desktop client."""
    import json

    from nova.accounts import google_account
    from nova.sync import host

    client_file = tmp_path / "google_client_secret.json"
    client_file.write_text(json.dumps({"installed": {"client_id": "desktop-1.apps.googleusercontent.com"}}))
    monkeypatch.setattr(google_account, "CLIENT_FILE", client_file)
    monkeypatch.delenv("NOVA_GOOGLE_WEB_CLIENT_ID", raising=False)
    monkeypatch.delenv("NOVA_GOOGLE_CLIENT_IDS", raising=False)
    host.configure_google(" web-1.apps.googleusercontent.com ")
    import os

    assert os.environ["NOVA_GOOGLE_WEB_CLIENT_ID"] == "web-1.apps.googleusercontent.com"
    assert os.environ["NOVA_GOOGLE_CLIENT_IDS"] == "desktop-1.apps.googleusercontent.com"
