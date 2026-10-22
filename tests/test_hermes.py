"""Hermes-style features: past-chat search, self-made skills, scheduled jobs delivered to Telegram, Telegram bot."""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from types import SimpleNamespace

import pytest

from nova.agents import automations as autos
from nova.config import Settings
from nova.core import automations as engine_mod
from nova.core import history, learned, storage
from nova.core import telegram_bot as tg_mod
from nova.core.telegram_bot import TelegramBot

# ------------------------------------------------------------------ past chats


def test_history_search_by_keyword_day_and_profile():
    history.record("user", "What is the IFSC code of my SBI bank branch?", "voice")
    history.record("nova", "Your SBI branch IFSC is SBIN0001234.", "voice")
    history.record("user", "Play some lo-fi music", "typed")
    history.record("user", "my secret bank note", "voice", profile="kid1")
    rows = history.search("sbi")
    assert history.search("bank")[0]["profile"] == "owner" and len(history.search("bank")) == 1
    assert len(rows) == 2 and all(r["profile"] == "owner" for r in rows)
    assert {r["who"] for r in rows} == {"user", "nova"}
    assert len(history.search("", day="today")) == 3
    assert history.search("", day="yesterday") == []
    out = history.search_past_chats("ifsc").text
    assert "SBIN0001234" in out and "User" in out
    assert not history.search_past_chats().ok  # needs keywords or a day


def test_history_clear():
    history.record("user", "hello there", "typed")
    assert history.clear_chat_history().ok
    assert history.search("hello") == [] and history.search("", day="today") == []


# ------------------------------------------------------------- learned skills

TRACE = [
    {"name": "search_files", "args": {"query": "invoice"}, "ok": True},
    {"name": "remember", "args": {"content": "x"}, "ok": True},  # bookkeeping: not part of the skill
    {"name": "send_email", "args": {"to": "ca@example.com", "attach": "C:/inv.pdf"}, "ok": True},
]


def test_learn_and_reuse_skill():
    sid = learned.learn("email the latest invoice pdf to my accountant", TRACE)
    assert sid
    s = learned.all_skills()[0]
    assert [x["tool"] for x in s["steps"]] == ["search_files", "send_email"]
    hint = learned.hint_for("Please email the latest invoice to my accountant again")
    assert "[learned skill" in hint and "send_email" in hint
    assert learned.hint_for("what's the weather in Pune") == ""
    # a similar request refines the same skill instead of making a new one
    assert learned.learn("email latest invoice pdf to accountant", TRACE[:1] + TRACE[2:]) == sid
    assert learned.all_skills()[0]["uses"] == 2 and len(learned.all_skills()) == 1
    assert "used 2x" in learned.list_learned_skills().text
    assert learned.forget_learned_skill(sid).ok and learned.all_skills() == []


def test_learn_ignores_single_steps_and_failures():
    assert learned.learn("open chrome now please", TRACE[:1]) is None
    failed = TRACE[:1] + [{"name": "send_email", "args": {}, "ok": False}]
    assert learned.learn("email the invoice to accountant", failed) is None


def test_assistant_learns_from_multi_step_request_and_records_history(make_assistant):
    from tests.test_core import msg, text_block, tool_block

    a = make_assistant([
        msg("tool_use", tool_block("echo_test", {"x": "a"}, "t1")),
        msg("tool_use", tool_block("echo_test", {"x": "b"}, "t2")),
        msg("end_turn", text_block("Echoed twice.")),
        msg("end_turn", text_block("Done again.")),
    ])
    assert a.handle("echo alpha then echo beta twice", "typed") == "Echoed twice."
    assert len(learned.all_skills()) == 1
    assert history.search("alpha")[0]["text"] == "echo alpha then echo beta twice"
    a.reset()
    a.handle("echo alpha then echo beta twice again", "typed")
    first_msg = a.provider.client.requests[-1]["messages"][0]["content"]
    assert "[learned skill" in first_msg and "echo_test" in first_msg


def test_guest_requests_not_recorded(make_assistant):
    from tests.test_core import msg, text_block

    a = make_assistant([msg("end_turn", text_block("hi"))])
    a.handle("tell me a secret thing", "voice", guest=True)
    assert history.search("secret") == []


@pytest.fixture
def make_assistant(tmp_path):
    from nova.core import assistant as assistant_mod
    from nova.core.actionlog import ActionLog
    from tests.test_core import FakeClient

    def factory(responses, settings=None):
        a = assistant_mod.Assistant(settings or Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-test",
                                    lambda q: True, lambda *x: None)
        a.provider.client = FakeClient(responses)
        return a
    return factory


# ------------------------------------------------------- scheduled jobs (once)


def test_once_trigger_fires_once_and_switches_off(monkeypatch):
    for name, value in [("process_names", set()), ("default_speaker", ""), ("current_ssid", ""),
                        ("removable_drives", set())]:
        monkeypatch.setattr(engine_mod, name, lambda v=value: v)
    monkeypatch.setattr(engine_mod.psutil, "sensors_battery", lambda: None)
    fired = []
    e = engine_mod.AutomationEngine(lambda a, reason: fired.append(a))
    res = autos.create_automation("news", {"type": "once", "date": "2026-10-17", "time": "07:30"},
                                  "Summarise today's news", deliver="telegram")
    assert res.ok and "Telegram" in res.text
    assert autos.all_automations()[0]["deliver"] == "telegram"
    e.check(seed=True)
    e.check(now=dt.datetime(2026, 10, 17, 7, 29))
    assert fired == []
    e.check(now=dt.datetime(2026, 10, 17, 9, 0))  # Nova was busy/off at 07:30: still runs, a bit late
    e.check(now=dt.datetime(2026, 10, 17, 9, 1))
    assert len(fired) == 1 and fired[0]["deliver"] == "telegram"
    assert autos.all_automations()[0]["enabled"] == 0
    assert not autos.create_automation("bad", {"type": "once", "date": "tomorrow", "time": "07:30"}, "x").ok


def test_skill_export_keeps_delivery(tmp_path):
    from nova.agents import skills

    autos.create_automation("brief", {"type": "schedule", "time": "08:00"}, "brief me", deliver="telegram")
    bundle = skills.export_skill(tmp_path / "s.nova", "mine")
    assert bundle["automations"][0]["deliver"] == "telegram"
    storage.execute("DELETE FROM automations")
    skills.install(bundle)
    assert autos.all_automations()[0]["deliver"] == "telegram"


# ------------------------------------------------------------------ Telegram bot


class FakeHTTP:
    def __init__(self):
        self.calls = []
        self.files = {}

    def post(self, url, json=None, timeout=None, data=None, files=None):
        method = url.rsplit("/", 1)[1]
        self.calls.append((method, json or data))
        result = {"getMe": {"username": "my_nova_bot"}, "sendMessage": {"message_id": 7},
                  "getFile": {"file_path": "voice/f.ogg", "file_size": 10}}.get(method, True)
        return SimpleNamespace(status_code=200, json=lambda: {"ok": True, "result": result})

    def get(self, url, timeout=None):
        return SimpleNamespace(content=b"OggS...", raise_for_status=lambda: None)

    def sent(self):
        return [p["text"] for m, p in self.calls if m == "sendMessage"]


@pytest.fixture
def bot(monkeypatch, tmp_path):
    s = Settings()
    monkeypatch.setattr(Settings, "save", lambda self: None)
    monkeypatch.setattr(tg_mod, "FILES_DIR", tmp_path / "tg")
    got = []
    b = TelegramBot(s, lambda chat, text, files, voice: got.append((chat, text, files, voice)), session=FakeHTTP())
    b.token = "123:abc"
    return b, s, got


def update(chat, text=None, **extra):
    m = {"chat": {"id": chat, "type": "private"}, "from": {"first_name": "Vipul"}, **extra}
    if text is not None:
        m["text"] = text
    return {"update_id": 1, "message": m}


def test_bot_pairs_only_with_code_and_ignores_strangers(bot):
    b, s, got = bot
    b.handle_update(update(111, "hello"))
    assert got == [] and "code" in b.http.sent()[-1]
    b.handle_update(update(111, f"/start {b.pair_code}"))
    assert s.telegram_bot_chat_id == 111 and s.telegram_bot_owner == "Vipul"
    b.handle_update(update(222, b.pair_code))  # someone else, even with the code
    assert s.telegram_bot_chat_id == 111 and b.http.sent()[-1] == "This Nova is private."
    b.handle_update(update(111, "what's on my calendar?"))
    assert got == [(111, "what's on my calendar?", [], False)]
    b.handle_update({"update_id": 2, "message": {"chat": {"id": 111, "type": "group"}, "text": "hi"}})
    assert len(got) == 1  # groups are ignored


def test_bot_voice_note_downloaded(bot):
    b, s, got = bot
    s.telegram_bot_chat_id = 5
    b.handle_update(update(5, voice={"file_id": "F1"}))
    chat, text, files, voice = got[0]
    assert voice and files and open(files[0], "rb").read() == b"OggS..."


def test_bot_ask_allow_deny_and_long_messages(bot):
    b, s, got = bot
    s.telegram_bot_chat_id = 5
    answer = {}
    t = threading.Thread(target=lambda: answer.setdefault("v", b.ask(5, "Send the email?", timeout=5)))
    t.start()
    for _ in range(100):
        if b._asks:
            break
        time.sleep(0.02)
    key = next(iter(b._asks))
    b.handle_update({"update_id": 3, "callback_query": {"id": "q", "data": f"ok:{key}",
                                                        "message": {"chat": {"id": 999}}}})  # wrong chat: ignored
    assert t.is_alive()
    b.handle_update({"update_id": 4, "callback_query": {"id": "q", "data": f"ok:{key}",
                                                        "message": {"chat": {"id": 5}}}})
    t.join(2)
    assert answer["v"] is True
    b.send(5, "x" * 9000)
    assert [len(x) for x in b.http.sent()[-3:]] == [4000, 4000, 1000]
    assert b.send_owner("hi") and b.http.sent()[-1] == "hi"


def test_create_automation_schema_has_delivery():
    from nova.core.tools import REGISTRY

    props = REGISTRY["create_automation"].properties
    assert props["deliver"]["enum"] == ["pc", "telegram", "whatsapp"]
    assert "once" in props["trigger"]["properties"]["type"]["enum"]
    json.dumps(props)
