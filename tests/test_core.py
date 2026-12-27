"""Core tests: orchestrator loop (with a fake Claude), permissions, action log and undo."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from nova.config import Settings
from nova.core import assistant as assistant_mod
from nova.core.actionlog import ActionLog
from nova.core.tools import REGISTRY, ToolResult, tool
from nova.voice.engine import _strip_wake, classify_answer

# ---------------------------------------------------------------- fake Claude


def text_block(t):
    return SimpleNamespace(type="text", text=t)


def tool_block(name, args, id_="tu_1"):
    return SimpleNamespace(type="tool_use", name=name, input=args, id=id_)


class FakeStream:
    def __init__(self, message):
        self.message = message

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter([1, 2, 3])

    def get_final_message(self):
        return self.message


class FakeClient:
    """Returns scripted responses and records each request."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self._stream))

    def _stream(self, **kwargs):
        self.requests.append({**kwargs, "messages": list(kwargs["messages"])})
        return FakeStream(self.responses.pop(0))


def msg(stop_reason, *blocks):
    return SimpleNamespace(stop_reason=stop_reason, content=list(blocks))


@tool("echo_test", "test", "Echo for tests", {"x": {"type": "string"}}, ["x"])
def _echo(x: str) -> ToolResult:
    return ToolResult(f"echo {x}", undo={"kind": "test_undo", "x": x})


@tool("risky_test", "test", "Needs confirmation", level="ask", confirm=lambda a: "Do risky thing?")
def _risky() -> ToolResult:
    return ToolResult("risky done")


@pytest.fixture
def make_assistant(tmp_path, monkeypatch):
    def factory(responses, confirm=lambda q: True, settings=None):
        log = ActionLog(tmp_path / "test.db")
        a = assistant_mod.Assistant(settings or Settings(), log, "sk-ant-test", confirm, lambda *a: None)
        a.provider.client = FakeClient(responses)
        return a
    return factory


# ---------------------------------------------------------------------- tests


def test_tool_loop_runs_tool_and_returns_text(make_assistant):
    a = make_assistant([
        msg("tool_use", text_block("On it."), tool_block("echo_test", {"x": "hi"})),
        msg("end_turn", text_block("Done: echoed hi.")),
    ])
    assert a.handle("echo hi", "voice") == "Done: echoed hi."
    second = a.provider.client.requests[1]["messages"]
    tool_result = second[-1]["content"][0]
    assert tool_result["type"] == "tool_result" and tool_result["content"] == "echo hi"
    assert a.action_log.recent(1)[0].tool == "echo_test"


def test_request_shape(make_assistant):
    a = make_assistant([msg("end_turn", text_block("hi"))])
    a.handle("hello", "typed")
    req = a.provider.client.requests[0]
    assert req["model"] == "claude-opus-5-6"
    assert req["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in req["betas"]
    names = [t.get("name") for t in req["tools"]]
    assert "web_search" in names and "open_app" in names
    assert req["messages"][0]["content"].startswith("[typed]")
    # tool order must be stable across requests for prompt caching
    custom = [n for n in names if n and n not in ("web_search", "web_fetch")]
    assert custom == sorted(custom)


def test_prompt_change_mid_conversation_is_allowed(make_assistant):
    """Opus 5.6 rejects old thinking blocks after a system/tools change unless drop_block is set."""
    s = Settings()
    a = make_assistant([msg("end_turn", text_block("one")), msg("end_turn", text_block("two"))], settings=s)
    a.handle("hello", "typed")
    s.persona = "butler"
    a.handle("hello again", "typed")
    first, second = a.provider.client.requests
    assert first["system"] != second["system"] and len(second["messages"]) == 3
    for req in (first, second):
        assert req["thinking"]["block_binding"] == {"prefix_mismatch_behavior": "drop_block"}
        assert "thinking-binding-controls-2026-08-01" in req["betas"]


def test_haiku_gets_no_fallbacks(make_assistant):
    s = Settings()
    s.model = s.claude_fast_model
    a = make_assistant([msg("end_turn", text_block("hi"))], settings=s)
    a.handle("hello", "typed")
    req = a.provider.client.requests[0]
    assert "fallbacks" not in req and "server-side-fallback-2026-07-01" not in req["betas"]


def test_ask_tool_declined(make_assistant):
    a = make_assistant([
        msg("tool_use", tool_block("risky_test", {})),
        msg("end_turn", text_block("Okay, I won't.")),
    ], confirm=lambda q: False)
    assert a.handle("do risky", "typed") == "Okay, I won't."
    result = a.provider.client.requests[1]["messages"][-1]["content"][0]
    assert "declined" in result["content"]


def test_blocked_tool_hidden_and_refused(make_assistant):
    s = Settings()
    s.permissions = {"echo_test": "blocked"}
    a = make_assistant([
        msg("tool_use", tool_block("echo_test", {"x": "a"})),
        msg("end_turn", text_block("Blocked.")),
    ], settings=s)
    a.handle("echo", "typed")
    assert "echo_test" not in [t.get("name") for t in a.provider.client.requests[0]["tools"]]
    result = a.provider.client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] is True


def test_cancel_resets_conversation(make_assistant):
    a = make_assistant([msg("end_turn", text_block("never"))])
    a.provider.client.beta.messages.stream = lambda **k: (a.cancel(), FakeStream(msg("end_turn")))[1]
    assert a.handle("hi", "voice") == ""
    assert a.provider.is_empty


def test_refusal(make_assistant):
    a = make_assistant([msg("refusal")])
    assert "can't help" in a.handle("x", "typed")
    assert a.provider.is_empty


def test_undo_move(tmp_path, make_assistant):
    from nova.agents import files

    src = tmp_path / "a.txt"
    src.write_text("x")
    dest = tmp_path / "sub"
    dest.mkdir()
    a = make_assistant([
        msg("tool_use", tool_block("move_or_rename", {"source": str(src), "destination": str(dest)})),
        msg("end_turn", text_block("Moved.")),
    ])
    a.handle("move it", "typed")
    assert (dest / "a.txt").exists() and not src.exists()
    print(a.action_log.undo_last())
    assert src.exists() and not (dest / "a.txt").exists()
    assert files  # imported for registration


def test_tool_exception_reported_not_raised(make_assistant):
    @tool("boom_test", "test", "Raises")
    def _boom():
        raise RuntimeError("kaboom")

    a = make_assistant([
        msg("tool_use", tool_block("boom_test", {})),
        msg("end_turn", text_block("It failed.")),
    ])
    assert a.handle("boom", "typed") == "It failed."
    result = a.provider.client.requests[1]["messages"][-1]["content"][0]
    assert result["is_error"] and "kaboom" in result["content"]
    del REGISTRY["boom_test"]


@pytest.mark.parametrize("text,expected", [
    ("yes please", True), ("haan kar do", True), ("ho", True),
    ("no", False), ("नहीं", False), ("nako", False), ("hmm what", None),
])
def test_classify_answer(text, expected):
    assert classify_answer(text) is expected


@pytest.mark.parametrize("text,expected", [
    ("Hey Nova, open Chrome.", "open Chrome."),
    ("nova what's the time", "what's the time"),
    ("नोवा यूट्यूब खोलो", "यूट्यूब खोलो"),
    ("open notepad", "open notepad"),
])
def test_strip_wake(text, expected):
    assert _strip_wake(text, {"nova"}) == expected
