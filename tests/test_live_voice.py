"""Live conversation (Gemini Live): trigger phrases, tool subset, tool calls through the Assistant."""

from __future__ import annotations

from nova.config import Settings
from nova.core.actionlog import ActionLog


def test_live_trigger_phrases():
    from nova.app import LIVE_WORDS

    for t in ("live mode", "start live conversation", "hey nova, live mode", "let's talk live", "talk live"):
        assert LIVE_WORDS.match(t), t
    for t in ("what is live mode?", "live score of the match", "play live music"):
        assert not LIVE_WORDS.match(t), t


def test_live_tools_and_end_call(tmp_path):
    from nova.core.assistant import Assistant
    from nova.voice import live

    a = Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-test", lambda q: True, lambda *x: None)
    conv = live.LiveConversation("key", a)
    names = {d.name for d in conv._declarations()[0].function_declarations}
    assert {"get_weather", "search_web", "remember", "set_reminder", "end_live_conversation"} <= names
    assert "run_command" not in names and "computer_control" not in names  # no terminal / mouse in live voice
    assert "Unknown tool" in conv._run_tool("no_such_tool", {})
    assert conv._run_tool("end_live_conversation", {}) == "Ending the conversation." and conv._stop.is_set()
