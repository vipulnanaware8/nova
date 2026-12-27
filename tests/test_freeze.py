"""The PC froze while Nova was running (2026-11): Nova must stay light when memory is short."""

import asyncio
import sys
import threading
import time
import types

import numpy as np
import pytest

from nova.core import guardian, hotkeys, load, mcp_host, sentry
from nova.voice import stt


# ---------- hotkeys: no hook on every key press ----------

@pytest.mark.parametrize("text, expected", [
    ("ctrl+alt+x", (3, ord("X"))), ("windows+alt+space", (9, 0x20)), ("Ctrl + Shift + F5", (6, 0x74)),
])
def test_hotkey_text_is_understood(text, expected):
    assert hotkeys.parse(text) == expected


@pytest.mark.parametrize("text", ["", "x", "ctrl", "ctrl+a+b", "ctrl+nonsense"])
def test_wrong_hotkeys_are_refused(text):
    with pytest.raises(ValueError):
        hotkeys.parse(text)


def test_default_hotkeys_can_be_registered_without_the_keyboard_hook():
    import inspect

    from nova import app
    from nova.config import Settings

    s = Settings()
    for text in (s.hotkey_text, s.hotkey_talk, s.hotkey_stop, s.hotkey_teach_stop, s.hotkey_hud, s.hotkey_hud_widget):
        hotkeys.parse(text)
    assert "add_hotkey" not in inspect.getsource(app)


def test_a_pressed_hotkey_runs_its_action_and_a_bad_one_is_reported():
    import ctypes

    hit = threading.Event()
    h = hotkeys.Hotkeys([("ctrl+alt+shift+f24", hit.set), ("nonsense", hit.set)])
    assert h.start() == ["nonsense"]
    ctypes.windll.user32.PostThreadMessageW(h._thread_id, hotkeys.WM_HOTKEY, 1, 0)
    assert hit.wait(2)
    h.stop()
    assert not h._thread.is_alive()


def test_a_hotkey_owned_by_another_program_moves_to_ctrl_alt():
    other = hotkeys.Hotkeys([("ctrl+shift+f23", lambda: None)])
    assert other.start() == []
    nova = hotkeys.Hotkeys([("ctrl+shift+f23", lambda: None)])
    try:
        assert nova.start() == [] and nova.moved == {"ctrl+shift+f23": "ctrl+alt+f23"}
    finally:
        nova.stop()
        other.stop()


# ---------- speech recognition ----------

@pytest.fixture
def whisper(monkeypatch):
    """Records which models are opened; only 'small' and 'medium' are on the disk."""
    opened = []

    class Model:
        def __init__(self, size, device, compute_type, local_files_only=False):
            if local_files_only and size not in ("small", "medium"):
                raise RuntimeError("not downloaded")
            opened.append((size, local_files_only))

        def transcribe(self, audio, **_):
            return [types.SimpleNamespace(text=" hello ")], types.SimpleNamespace(language="en",
                                                                                  all_language_probs=[])

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))
    monkeypatch.setattr(stt.SpeechToText, "_watch", lambda self: None)
    return opened


@pytest.mark.parametrize("free, size", [(8.0, "medium"), (2.0, "small"), (0.3, "medium")])
def test_whisper_uses_a_smaller_downloaded_model_when_memory_is_short(whisper, monkeypatch, free, size):
    monkeypatch.setattr(load, "free_gb", lambda: free)
    stt.SpeechToText("medium").load()
    assert whisper == [(size, True)]  # and no internet check


def test_whisper_still_downloads_a_model_that_is_missing(whisper, monkeypatch):
    monkeypatch.setattr(load, "free_gb", lambda: 8.0)
    stt.SpeechToText("base").load()
    assert whisper == [("base", False)]


def test_whisper_gives_memory_back_only_when_unused_and_memory_is_tight(whisper, monkeypatch):
    monkeypatch.setattr(load, "free_gb", lambda: 8.0)
    s = stt.SpeechToText("small")
    s.load()
    s._used = time.monotonic() - stt.UNLOAD_AFTER_S
    s.release_if_unused()
    assert s._model is not None  # enough memory: keep it, it's faster
    monkeypatch.setattr(load, "tight", lambda: True)
    s.release_if_unused()
    assert s._model is None
    assert s.transcribe(np.zeros(16000, dtype=np.float32))[0] == "hello"  # comes back by itself
    s.release_if_unused()
    assert s._model is not None  # just used


def test_whisper_is_not_preloaded_when_memory_is_tight(whisper, monkeypatch):
    from nova.config import Settings

    monkeypatch.setattr(load, "tight", lambda: True)
    stt.HybridSpeechToText(Settings(stt_engine="local", stt_model="medium")).load()
    assert whisper == []


# ---------- plug-ins ----------

def _states(n):
    return [mcp_host.ServerState(name=f"p{i}", config={}) for i in range(n)]


def test_plugins_start_one_after_another(monkeypatch):
    starting, most, connected = 0, 0, []

    async def run_once(st, final=False):
        nonlocal starting, most
        starting += 1
        most = max(most, starting)
        await asyncio.sleep(0.02)
        starting -= 1
        connected.append(st.name)
        st.settled.set()
        await st.stop.wait()  # stays connected
        return True

    async def go():
        states = _states(4)
        tasks = [asyncio.create_task(mcp_host._run_server(s)) for s in states]
        await asyncio.sleep(0.4)
        for s in states:
            s.stop.set()
        await asyncio.wait_for(asyncio.gather(*tasks), 2)

    monkeypatch.setattr(mcp_host, "_run_once", run_once)
    monkeypatch.setattr(mcp_host, "_turn", None)
    asyncio.run(go())
    assert most == 1 and connected == ["p0", "p1", "p2", "p3"]


def test_a_stuck_plugin_does_not_block_the_others(monkeypatch):
    done = []

    async def run_once(st, final=False):
        if st.name != "p0":
            done.append(st.name)
            return True
        await st.stop.wait()
        return False

    async def go():
        states = _states(2)
        tasks = [asyncio.create_task(mcp_host._run_server(s)) for s in states]
        await asyncio.sleep(0.3)
        states[0].stop.set()
        await asyncio.wait_for(asyncio.gather(*tasks), 2)

    monkeypatch.setattr(mcp_host, "_run_once", run_once)
    monkeypatch.setattr(mcp_host, "_turn", None)
    monkeypatch.setattr(mcp_host, "START_TURN_S", 0.05)
    asyncio.run(go())
    assert done == ["p1"]


# ---------- webcam ----------

def test_webcam_stays_off_while_the_owner_is_typing():
    here, away = sentry.Presence(), sentry.Presence()
    here.present, away.present = True, False
    off = dict(idle=2, locked=False, has_profile=False)
    assert not sentry.needs_camera(here, **off)
    assert sentry.needs_camera(here, **{**off, "idle": 60})  # may have left
    assert sentry.needs_camera(here, **{**off, "locked": True})
    assert sentry.needs_camera(here, **{**off, "has_profile": True})  # must check who is typing
    assert sentry.needs_camera(away, **off)  # welcome back


# ---------- Windows' own processes ----------

def test_nova_never_closes_windows_itself(monkeypatch):
    import psutil

    from nova.agents import system

    monkeypatch.setattr(psutil, "process_iter", lambda *a, **k: pytest.fail("looked for a process to close"))
    for name in ("dwm.exe", "Explorer", "csrss"):
        assert not system.close_app(name).ok


def test_memory_moved_to_disk_still_counts():
    leak = types.SimpleNamespace(rss=38 * 2**20, private=14 * 2**30)
    assert guardian._committed(leak) == 14 * 2**30
    assert guardian._committed(types.SimpleNamespace(rss=5)) == 5


# ---------- the owner's own settings ----------

def test_tests_cannot_reach_the_live_settings(tmp_path):
    from nova import config

    config.Settings().save()
    assert config.SETTINGS_FILE.parent == tmp_path and config.SETTINGS_FILE.exists()


def test_nova_starts_with_the_light_maths_settings():
    import os
    import subprocess

    env = {k: v for k, v in os.environ.items() if k not in ("CT2_USE_MKL", "OPENBLAS_NUM_THREADS")}
    code = "import nova.__main__, os; print(os.environ['CT2_USE_MKL'], os.environ['OPENBLAS_NUM_THREADS'])"
    assert subprocess.run([sys.executable, "-c", code], env=env, capture_output=True, text=True).stdout.split() == ["0", "1"]
