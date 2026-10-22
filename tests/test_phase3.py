"""Phase 3 tests: computer use, screen vision, messaging, smart home, meetings, MCP plug-ins, phone link."""

from __future__ import annotations

import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from nova.config import Settings, set_current
from nova.core.actionlog import ActionLog
from nova.core.tools import REGISTRY, ToolResult, load_all_agents
from tests.test_core import FakeClient, msg, text_block

load_all_agents()


def computer_block(member, args, id_):
    return SimpleNamespace(type="tool_use", name=member, input=args, id=id_, toolset_name="computer")


@pytest.fixture
def assistant(tmp_path):
    from nova.core.assistant import Assistant

    asked = []

    def make(responses, approve=True, settings=None):
        a = Assistant(settings or Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-x",
                      lambda q: (asked.append(q), approve)[1], lambda *a: None)
        a.provider.client = FakeClient(responses)
        return a, asked
    return make


class FakeComputer:
    def __init__(self, fail_on=None):
        self.calls = []
        self.fail_on = fail_on

    def execute(self, member, args):
        self.calls.append((member, args))
        if member == self.fail_on:
            return ToolResult("Error: boom", ok=False)
        if member == "screenshot":
            return ToolResult("Screenshot", image_png=b"\x89PNG fake")
        return ToolResult("OK")


# ------------------------------------------------------------ computer use


def test_computer_toolset_sent_and_results_echo_toolset(assistant):
    a, asked = assistant([
        msg("tool_use", computer_block("screenshot", {}, "t1"), computer_block("left_click", {"coordinate": [10, 20]}, "t2"),
            computer_block("type", {"text": "hi"}, "t3")),
        msg("end_turn", text_block("Done.")),
    ])
    a._computer = FakeComputer()
    assert a.handle("type hi in notepad", "typed") == "Done."
    req = a.provider.client.requests[0]
    assert {"type": "computer_toolset_20260801"} in req["tools"]
    results = a.provider.client.requests[1]["messages"][-1]["content"]
    assert [r["toolset_name"] for r in results] == ["computer"] * 3
    assert results[0]["content"][0]["type"] == "image"
    assert len(asked) == 1 and "mouse and keyboard" in asked[0]  # asked once per request
    assert [c[0] for c in a._computer.calls] == ["screenshot", "left_click", "type"]
    assert a.action_log.recent(5)[0].tool == "computer.type"


def test_computer_declined_and_batch_halt(assistant):
    a, _ = assistant([
        msg("tool_use", computer_block("left_click", {"coordinate": [1, 1]}, "t1"),
            computer_block("type", {"text": "x"}, "t2")),
        msg("end_turn", text_block("OK, I won't.")),
    ], approve=False)
    a._computer = FakeComputer()
    a.handle("click", "typed")
    results = a.provider.client.requests[1]["messages"][-1]["content"]
    assert "declined" in results[0]["content"] and results[0]["is_error"]
    assert "Not executed" in results[1]["content"]
    assert a._computer.calls == []


def test_computer_failure_halts_rest_of_batch(assistant):
    a, _ = assistant([
        msg("tool_use", computer_block("left_click", {"coordinate": [1, 1]}, "t1"),
            computer_block("type", {"text": "x"}, "t2")),
        msg("end_turn", text_block("It failed.")),
    ])
    a._computer = FakeComputer(fail_on="left_click")
    a.handle("click", "typed")
    results = a.provider.client.requests[1]["messages"][-1]["content"]
    assert results[0]["is_error"] and "Not executed" in results[1]["content"]
    assert [c[0] for c in a._computer.calls] == ["left_click"]


def test_computer_disabled_by_setting(assistant):
    s = Settings()
    s.computer_use_enabled = False
    a, _ = assistant([msg("end_turn", text_block("hi"))], settings=s)
    a.handle("hi", "typed")
    assert {"type": "computer_toolset_20260801"} not in a.provider.client.requests[0]["tools"]
    assert "computer_control" not in [t.get("name") for t in a.provider.client.requests[0]["tools"]]


def test_controller_scales_coordinates(monkeypatch):
    from nova.agents import screen

    clicks = []
    fake_pg = SimpleNamespace(
        FAILSAFE=True, PAUSE=0, click=lambda x, y, **k: clicks.append((x, y, k)),
        position=lambda: (0, 0), keyDown=lambda k: clicks.append(("down", k)), keyUp=lambda k: clicks.append(("up", k)),
    )
    monkeypatch.setitem(sys.modules, "pyautogui", fake_pg)
    c = screen.ComputerController()
    c.scale = 0.5  # screenshots were sent at half size
    c.execute("left_click", {"coordinate": [100, 50], "text": "ctrl"})
    assert ("down", "ctrl") in clicks and (200, 100) == clicks[1][:2] and ("up", "ctrl") in clicks


def test_key_names():
    from nova.agents.screen import _keys

    assert _keys("ctrl+s") == ["ctrl", "s"]
    assert _keys("Return") == ["enter"]
    assert _keys("super+e") == ["win", "e"]
    assert _keys("alt+Tab") == ["alt", "tab"]


def test_look_at_screen_returns_image():
    out = REGISTRY["look_at_screen"].fn()
    assert out.image_png and out.image_png[:4] == b"\x89PNG"


# --------------------------------------------------------------- messaging


@pytest.mark.parametrize("raw,expected", [
    ("9876543210", "919876543210"), ("+91 98765-43210", "919876543210"), ("09876543210", "919876543210"),
    ("+1 415 555 0100", "14155550100"),
])
def test_normalize_phone(raw, expected):
    from nova.agents.messaging import normalize_phone

    assert normalize_phone(raw, "91") == expected


def test_messaging_send_tools_ask_first():
    for name in ["whatsapp_send", "telegram_send", "send_sms", "call_number", "start_meeting_notes"]:
        assert REGISTRY[name].level == "ask", name


# -------------------------------------------------------------- smart home


def test_smart_home_speaks_to_alexa_and_restores_volume(monkeypatch):
    from nova.agents import smarthome, system
    from nova.voice import tts

    s = Settings()
    s.smart_home_speaker = "alexa"
    s.smart_home_min_volume = 60
    set_current(s)
    said, volumes = [], []
    monkeypatch.setattr(system, "get_volume", lambda: 20)
    monkeypatch.setattr(system, "_set_volume", volumes.append)
    monkeypatch.setattr(tts.TextToSpeech, "speak", lambda self, text, lang="en": said.append(text))
    out = smarthome.smart_home("turn off the bedroom light")
    assert said == ["Alexa, turn off the bedroom light."]
    assert volumes == [60, 20] and out.ok
    s.smart_home_speaker = ""
    assert not REGISTRY["smart_home"].is_available()
    set_current(Settings())


# ---------------------------------------------------------------- meetings


def test_meeting_mix_and_transcript(tmp_path, monkeypatch):
    from nova.agents import meetings
    from nova.voice import stt

    monkeypatch.setattr(meetings, "MEETINGS_DIR", tmp_path)
    rec = meetings.MeetingRecorder("Weekly sync", capture_mic=True)
    rec._buffers["call"].append(np.full(16000 * 2, 0.4, np.float32))
    rec._buffers["mic"].append(np.full(16000, 0.8, np.float32))
    mix = rec._take_audio()
    assert len(mix) == 32000 and mix.max() <= 1.0
    fake = SimpleNamespace(transcribe=lambda audio, hint="": ("Let's ship on Friday.", "en"))
    monkeypatch.setattr(stt, "shared", lambda *a, **k: fake)
    rec._buffers["call"].append(np.full(16000 * 2, 0.2, np.float32))
    rec._flush()
    assert "Let's ship on Friday." in rec.transcript()
    rec._buffers["call"].append(np.zeros(16000 * 2, np.float32))
    rec._flush()  # silence is skipped
    assert rec.segments == 1
    meetings._last_path = rec.path
    monkeypatch.setattr("os.startfile", lambda p: None, raising=False)
    assert meetings.save_meeting_summary("- Ship Friday (Priya)").ok
    text = rec.path.read_text(encoding="utf-8")
    assert text.index("## Summary") < text.index("## Transcript")


# ------------------------------------------------------------- MCP plug-ins


def test_split_command():
    from nova.core.mcp_host import split_command

    assert split_command(r'npx -y server "C:\My Docs\x"') == ["npx", "-y", "server", r"C:\My Docs\x"]


def test_mcp_plugin_end_to_end():
    from nova.core import mcp_host

    server = Path(__file__).with_name("mcp_echo_server.py")
    mcp_host.start([{"name": "Echo Test", "command": f'"{sys.executable}" "{server}"', "enabled": True}])
    try:
        for _ in range(150):
            if "connected" in mcp_host.status().get("Echo Test", ""):
                break
            time.sleep(0.1)
        assert "connected (2 tools)" == mcp_host.status()["Echo Test"], mcp_host.status()
        tool = REGISTRY["mcp_echo_test_shout"]
        assert tool.level == "ask" and tool.agent == "mcp:Echo Test"
        assert tool.schema()["properties"]["text"]["type"] == "string"
        assert tool.fn(text="hello").text == "HELLO"
        assert REGISTRY["mcp_echo_test_add"].fn(a=2, b=3).text == "5"
    finally:
        mcp_host.stop_all()
    assert "mcp_echo_test_shout" not in REGISTRY


# --------------------------------------------------------------- phone link


class FakeSync:
    connected = True

    def __init__(self):
        self.requests = []

    def phones(self):
        return [{"id": "phone1", "platform": "android", "online": True}]

    def request_phone(self, to, action, params=None, timeout=30):
        self.requests.append((to, action, params))
        return {"ok": True, "result": f"{action} done"}


def test_phone_tools_route_to_phone(monkeypatch):
    from nova.agents import phone

    fake = FakeSync()
    phone.set_client(fake)
    monkeypatch.setattr(phone, "_phones_cache", (0.0, []))
    try:
        assert REGISTRY["find_my_phone"].is_available()
        assert phone.find_my_phone().text == "ring done"
        assert phone.send_sms("98765", "hi").ok
        assert fake.requests[-1] == ("phone1", "send_sms", {"number": "98765", "message": "hi"})
        phone.record_notification("WhatsApp", "Dad", "Call me")
        assert "Call me" in phone.phone_notifications("whats").text
    finally:
        phone.set_client(None)
        monkeypatch.setattr(phone, "_phones_cache", (0.0, []))
    assert not REGISTRY["find_my_phone"].is_available()


def test_mcp_plugin_retries_failed_start(tmp_path, monkeypatch):
    """Regression: a plug-in that crashed once at startup (npx hiccup on flaky internet) stayed off."""
    from nova.core import mcp_host

    monkeypatch.setattr(mcp_host, "RETRY_DELAY_S", 0.1)
    server = Path(__file__).with_name("mcp_echo_server.py")
    flag = tmp_path / "started_once"
    flaky = tmp_path / "flaky.py"
    flaky.write_text(
        "import pathlib, runpy, sys\n"
        f"flag = pathlib.Path({str(flag)!r})\n"
        "if not flag.exists():\n"
        "    flag.write_text('x')\n"
        "    sys.exit(1)\n"
        f"runpy.run_path({str(server)!r}, run_name='__main__')\n", encoding="utf-8")
    mcp_host.start([{"name": "Flaky Test", "command": f'"{sys.executable}" "{flaky}"', "enabled": True}])
    try:
        for _ in range(200):
            if "connected" in mcp_host.status().get("Flaky Test", ""):
                break
            time.sleep(0.1)
        assert flag.exists()
        assert "connected (2 tools)" == mcp_host.status()["Flaky Test"], mcp_host.status()
    finally:
        mcp_host.stop_all()
