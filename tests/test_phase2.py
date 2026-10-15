"""Phase 2 tests: memory, reminders, clipboard, alerts, Gemini provider, tool availability, phone relay."""

from __future__ import annotations

import datetime as dt
import socket
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from nova.agents import clipboard, memory, reminders
from nova.config import Settings
from nova.core import storage
from nova.core.actionlog import ActionLog
from nova.core.proactive import in_quiet_hours
from nova.core.tools import REGISTRY, load_all_agents

load_all_agents()

# ---------------------------------------------------------------- memory


def test_memory_remember_recall_forget_and_context():
    r = memory.remember("Dad is Suresh, dad@example.com", "contact")
    assert r.ok and r.undo["kind"] == "memory"
    memory.remember("Prefers dark mode", "preference")
    assert "Suresh" in memory.recall("dad").text
    ctx = memory.context_block()
    assert "Things you remember" in ctx and "Prefers dark mode" in ctx
    mid = r.undo["id"]
    assert memory.forget(mid).ok
    assert "Suresh" not in memory.recall("dad").text


def test_memory_injected_once_per_conversation(tmp_path):
    from tests.test_core import FakeClient, msg, text_block
    from nova.core.assistant import Assistant

    memory.remember("User's name is Vipul", "personal")
    a = Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True, lambda *a: None)
    a.provider.client = FakeClient([msg("end_turn", text_block("hi")), msg("end_turn", text_block("ok"))])
    a.handle("hello", "typed")
    a.handle("again", "typed")
    first = a.provider.client.requests[0]["messages"][0]["content"]
    second = a.provider.client.requests[1]["messages"][-1]["content"]
    assert "User's name is Vipul" in first
    assert "Things you remember" not in second


# ------------------------------------------------------------- reminders


def test_reminder_parse_and_due_cycle():
    soon = (dt.datetime.now() + dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
    r = reminders.set_reminder("Call Dad", soon)
    assert r.ok and "Call Dad" not in r.text and "Reminder #" in r.text
    assert "Call Dad" in reminders.list_reminders().text
    assert reminders.due_items() == []
    # Force it due
    storage.execute("UPDATE reminders SET due_at = ?", (time.time() - 1,))
    due = reminders.due_items()
    assert [d["text"] for d in due] == ["Call Dad"]
    assert reminders.due_items() == []  # one-shot is deactivated
    assert "No upcoming" in reminders.list_reminders().text


def test_reminder_rejects_past_and_bad_time():
    assert not reminders.set_reminder("x", "2001-01-01T10:00").ok
    assert not reminders.set_reminder("x", "tomorrow-ish").ok


def test_repeating_reminder_reschedules():
    past = dt.datetime.now() - dt.timedelta(minutes=1)
    rid = reminders._add("Water", past.timestamp(), "hourly", "reminder")
    assert [d["id"] for d in reminders.due_items()] == [rid]
    row = storage.query("SELECT due_at, active FROM reminders WHERE id = ?", (rid,))[0]
    assert row["active"] == 1 and row["due_at"] > time.time()


def test_next_occurrence_weekdays_skips_weekend():
    friday = dt.datetime(2026, 10, 9, 9, 0)  # a Friday in the past relative to 'now' loop
    nxt = dt.datetime.fromtimestamp(reminders.next_occurrence(friday.timestamp(), "weekdays"))
    assert nxt.weekday() < 5 and nxt > dt.datetime.now()


def test_timer():
    r = reminders.set_timer(0.5, "tea")
    assert r.ok
    storage.execute("UPDATE reminders SET due_at = ?", (time.time() - 1,))
    assert "tea" in reminders.due_items()[0]["text"]


# ------------------------------------------------------------- clipboard


@pytest.mark.parametrize("text,secret", [
    ("sk-ant-api03-abcdefghijklmnop", True),
    ("AQ.Fake0Key_-Not4RealUse_xY7zQ9", True),
    ("eyJhbGciOi.eyJzdWIiOiIx.SflKxwRJSMeKKF2QT4fwpM", True),
    ("Tr0ub4dor&3x!", True),
    ("Meeting at 5pm with the design team", False),
    ("https://example.com/page", False),
    ("hello", False),
])
def test_clipboard_secret_filter(text, secret):
    assert clipboard.looks_secret(text) is secret


def test_clipboard_history_records_and_dedupes():
    clipboard.record("first item")
    clipboard.record("first item")
    clipboard.record("sk-ant-api03-shouldnotbestored123")
    clipboard.record("second item")
    out = clipboard.clipboard_history().text
    assert out.index("second item") < out.index("first item")
    assert out.count("first item") == 1 and "sk-ant" not in out
    assert "first" in clipboard.clipboard_history("first").text


# ---------------------------------------------------------------- alerts


@pytest.mark.parametrize("spec,hour,quiet", [
    ("23:00-07:00", 23, True), ("23:00-07:00", 3, True), ("23:00-07:00", 12, False),
    ("13:00-14:00", 13, True), ("", 3, False), ("garbage", 3, False),
])
def test_quiet_hours(spec, hour, quiet):
    assert in_quiet_hours(spec, dt.datetime(2026, 10, 9, hour, 30)) is quiet


def test_proactive_announces_due_reminder():
    from nova.core.proactive import ProactiveService

    said = []
    svc = ProactiveService(Settings(), lambda t, s: said.append((t, s)), lambda p: None)
    reminders._add("Stand up", time.time() - 1, "none", "reminder")
    svc._check_reminders()
    assert said == [("Reminder: Stand up", True)]


def test_briefing_once_per_day():
    from nova.core.proactive import ProactiveService

    s = Settings()
    s.briefing_time = (dt.datetime.now() - dt.timedelta(minutes=1)).strftime("%H:%M")
    prompts = []
    svc = ProactiveService(s, lambda t, sp: None, prompts.append)
    svc._check_briefing()
    svc._check_briefing()
    assert len(prompts) == 1 and "briefing" in prompts[0]


# ------------------------------------------------------- tool availability


def test_unavailable_tools_hidden(tmp_path):
    from nova.core.assistant import Assistant

    a = Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True, lambda *a: None)
    saved = REGISTRY["gmail_search"].available
    REGISTRY["gmail_search"].available = lambda: False
    try:
        assert "gmail_search" not in [t.name for t in a._tools()]
        REGISTRY["gmail_search"].available = lambda: True
        assert "gmail_search" in [t.name for t in a._tools()]
    finally:
        REGISTRY["gmail_search"].available = saved


def test_google_and_microsoft_tools_registered():
    names = set(REGISTRY)
    for n in ["gmail_search", "gmail_send", "gcal_create_event", "gdrive_search", "gcontacts_search",
              "outlook_search_mail", "outlook_send_mail", "outlook_create_event", "onedrive_search",
              "todo_add_task", "set_reminder", "set_timer", "remember", "recall", "clipboard_history"]:
        assert n in names, n
    for risky in ["gmail_send", "gcal_create_event", "outlook_send_mail", "outlook_create_event"]:
        assert REGISTRY[risky].level == "ask"


# ------------------------------------------------------------------ Gemini


def test_gemini_provider_tool_loop(tmp_path):
    from google.genai import types

    from nova.core.assistant import Assistant

    s = Settings()
    s.provider = "gemini"
    calls = []

    def fake_generate(model, contents, config):
        calls.append((model, list(contents), config))
        if len(calls) == 1:
            part = types.Part(function_call=types.FunctionCall(name="remember", id="fc1",
                                                               args={"content": "Likes chai", "category": "preference"}))
        else:
            part = types.Part.from_text(text="Saved that you like chai.")
        return SimpleNamespace(candidates=[SimpleNamespace(content=types.Content(role="model", parts=[part]),
                                                           finish_reason="STOP")], prompt_feedback=None)

    a = Assistant(s, ActionLog(tmp_path / "a.db"), "gemini-key", lambda q: True, lambda *a: None)
    a.provider.client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate))
    assert a.handle("remember I like chai", "typed") == "Saved that you like chai."
    assert calls[0][0] == "gemini-flash-lite-latest"
    decl_names = [d.name for d in calls[0][2].tools[0].function_declarations]
    assert "remember" in decl_names and "web_search" not in decl_names
    fr = calls[1][1][-1].parts[0].function_response
    assert fr.name == "remember" and fr.id == "fc1" and "Remembered" in fr.response["result"]
    assert "Likes chai" in memory.recall("chai").text


# ------------------------------------------------------- phone relay (e2e)


def _free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def test_phone_command_reaches_pc_and_result_returns(tmp_path, monkeypatch):
    import uvicorn
    from fastapi.testclient import TestClient  # noqa: F401  (ensures httpx installed)

    monkeypatch.setenv("NOVA_SYNC_SECRET", "x" * 48)
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
    from nova_sync.main import create_app

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(create_app(str(tmp_path / "sync.db")), host="127.0.0.1",
                                           port=port, log_level="warning"))
    server.install_signal_handlers = lambda: None
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(50):
        if server.started:
            break
        time.sleep(0.1)

    from nova import secrets as nova_secrets
    from nova.sync import client as sync_client

    store: dict[str, str] = {}
    monkeypatch.setattr(nova_secrets, "get", lambda n: store.get(n))
    monkeypatch.setattr(nova_secrets, "set", lambda n, v: store.__setitem__(n, v))
    s = Settings()
    s.sync_server_url = f"http://127.0.0.1:{port}"
    monkeypatch.setattr(Settings, "save", lambda self: None)
    sync_client.register(s, "pc@example.com", "Vipul", "password123")
    assert s.sync_device_id

    # PC side: answer every command with an echo
    got = []
    pc = sync_client.SyncClient(s, on_command=lambda t, f, i: (got.append(t), pc.send_result(f, i, f"done: {t}")),
                                on_status=lambda st: None)
    pc.start()
    for _ in range(50):
        if pc.connected:
            break
        time.sleep(0.1)
    assert pc.connected

    # Phone side: sign in, register, send a command over a raw websocket
    import json

    import requests
    from websockets.sync.client import connect

    tok = requests.post(f"{s.sync_server_url}/auth/login",
                        json={"email": "pc@example.com", "password": "password123"}).json()["token"]
    phone = requests.post(f"{s.sync_server_url}/devices", json={"name": "Phone", "platform": "android"},
                          headers={"Authorization": f"Bearer {tok}"}).json()["id"]
    with connect(f"ws://127.0.0.1:{port}/ws?token={tok}&device_id={phone}") as ws:
        ws.send(json.dumps({"type": "command", "to": s.sync_device_id, "id": "c1", "text": "lock my pc"}))
        msgs = [json.loads(ws.recv(timeout=5)) for _ in range(2)]
    result = next(m for m in msgs if m["type"] == "result")
    assert got == ["lock my pc"] and result["text"] == "done: lock my pc" and result["id"] == "c1"
    pc.stop()
    server.should_exit = True
