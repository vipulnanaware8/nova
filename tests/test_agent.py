"""Hermes-style agent powers on the PC: terminal commands, Python scripts, parallel helper sub-agents."""

from __future__ import annotations

import sys
import threading

import pytest

from nova.agents import terminal
from nova.config import Settings
from nova.core import usage
from nova.core.actionlog import ActionLog
from nova.core.tools import REGISTRY, ToolResult, tool
from tests.test_core import FakeClient, msg, text_block, tool_block

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows shells")


def test_run_command_powershell_and_cmd(tmp_path):
    r = terminal.run_command("Write-Output (6*7)", cwd=str(tmp_path))
    assert r.ok and "42" in r.text and "Exit code 0" in r.text
    r = terminal.run_command("echo hello-cmd", shell="cmd", cwd=str(tmp_path))
    assert r.ok and "hello-cmd" in r.text
    bad = terminal.run_command("exit 3", cwd=str(tmp_path))
    assert not bad.ok and "Exit code 3" in bad.text
    assert not terminal.run_command("dir", cwd=str(tmp_path / "missing")).ok


def test_run_python_output_errors_and_timeout(tmp_path, monkeypatch):
    monkeypatch.setattr(terminal, "SCRIPTS_DIR", tmp_path / "scripts")
    r = terminal.run_python("print(sum(range(10)), 'नमस्ते')", cwd=str(tmp_path))
    assert r.ok and "45 नमस्ते" in r.text and "script:" in r.text
    err = terminal.run_python("raise ValueError('boom')", cwd=str(tmp_path))
    assert not err.ok and "ValueError: boom" in err.text
    slow = terminal.run_python("import time; time.sleep(30)", cwd=str(tmp_path), timeout_s=5)
    assert not slow.ok and "Timed out" in slow.text


def test_terminal_tools_ask_first_and_owner_only():
    from nova.core.assistant import OWNER_ONLY_AGENTS

    assert REGISTRY["run_command"].level == "ask" and REGISTRY["run_python"].level == "ask"
    assert "Get-Date" in REGISTRY["run_command"].confirm({"command": "Get-Date"})
    assert "terminal" in OWNER_ONLY_AGENTS


def test_long_output_is_clipped():
    text = terminal._clip("x" * 20000)
    assert len(text) < 6200 and "characters cut" in text


@tool("helper_fact", "test", "Look up a fact for tests", {"topic": {"type": "string"}}, ["topic"])
def _helper_fact(topic: str) -> ToolResult:
    return ToolResult(f"fact about {topic}")


@tool("helper_risky", "test", "Needs permission", level="ask")
def _helper_risky() -> ToolResult:
    raise AssertionError("helpers must never run ask-level tools")


def test_delegate_runs_helpers_in_parallel_with_safe_tools_only(tmp_path):
    from nova.core.assistant import Assistant

    a = Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-test", lambda q: True, lambda *x: None)
    started = threading.Barrier(2, timeout=10)  # both helpers must be running at the same time

    def spawn():
        started.wait()
        topic = threading.current_thread().name
        p = a._spawn_provider.__wrapped__()
        p.client = FakeClient([
            msg("tool_use", tool_block("helper_risky", {}, "r1"), tool_block("helper_fact", {"topic": topic}, "f1")),
            msg("end_turn", text_block("helper done")),
        ])
        return p

    real = a._spawn_provider
    spawn.__wrapped__ = real
    a._spawn_provider = spawn
    out = a.delegate(["find fact A", "find fact B", "  "])
    assert out.count("Result: helper done") == 2 and "Sub-task 2: find fact B" in out
    assert "Sub-task 3" not in out


def test_agent_jobs_use_the_strong_model():
    assert usage.is_hard("organize my downloads folder by file type")
    assert usage.is_hard("install vlc using the terminal")
    assert not usage.is_hard("play some music")
