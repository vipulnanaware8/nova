"""Phase 4 tests: automations, offline mode (Ollama provider + fallback), live interpreter."""

from __future__ import annotations

import datetime as dt
import time
from types import SimpleNamespace

import pytest

from nova.agents import automations as autos
from nova.config import Settings
from nova.core import automations as engine_mod
from nova.core.actionlog import ActionLog
from nova.core.providers import ProviderError
from nova.core.tools import REGISTRY, load_all_agents
from tests.test_core import FakeClient, msg, text_block

load_all_agents()

# ------------------------------------------------------------- automations


def test_create_list_validate_automation():
    r = autos.create_automation("Headphones → Spotify", {"type": "audio_device", "device": "Headphones"},
                                "Open Spotify and play my liked songs", True)
    assert r.ok and "when 'Headphones' audio connects" in r.text
    assert not autos.create_automation("bad", {"type": "schedule"}, "x").ok
    assert not autos.create_automation("bad", {"type": "schedule", "time": "25:00"}, "x").ok
    assert not autos.create_automation("bad", {"type": "interval", "minutes": 1}, "x").ok
    assert not autos.create_automation("bad", {"type": "phone_notification"}, "x").ok
    listing = autos.list_automations().text
    assert "Headphones → Spotify" in listing and "Open Spotify" in listing
    aid = r.undo["id"]
    autos.set_automation_enabled(aid, False)
    assert autos.all_automations(enabled_only=True) == []
    assert autos.delete_automation(aid).ok and autos.all_automations() == []


@pytest.mark.parametrize("trigger,text", [
    ({"type": "schedule", "time": "18:00", "days": ["fri"]}, "Fri at 18:00"),
    ({"type": "schedule", "time": "09:30"}, "every day at 09:30"),
    ({"type": "battery_below", "percent": 20}, "below 20%"),
    ({"type": "phone_notification", "app_name": "WhatsApp", "contains": "urgent"}, "from WhatsApp contains 'urgent'"),
])
def test_describe(trigger, text):
    assert text in autos.describe(trigger)


@pytest.fixture
def engine(monkeypatch):
    fired = []
    state = {"procs": {"explorer"}, "speaker": "Speakers (Realtek)", "ssid": "Office", "battery": (50, True),
             "usb": set()}
    monkeypatch.setattr(engine_mod, "process_names", lambda: set(state["procs"]))
    monkeypatch.setattr(engine_mod, "default_speaker", lambda: state["speaker"])
    monkeypatch.setattr(engine_mod, "current_ssid", lambda: state["ssid"])
    monkeypatch.setattr(engine_mod, "removable_drives", lambda: set(state["usb"]))
    monkeypatch.setattr(engine_mod.psutil, "sensors_battery",
                        lambda: SimpleNamespace(percent=state["battery"][0], power_plugged=state["battery"][1]))
    monkeypatch.setattr(engine_mod, "SLOW_EVERY_S", 0)
    e = engine_mod.AutomationEngine(lambda a, reason: fired.append((a["name"], reason)))
    return e, state, fired


def test_engine_state_triggers(engine):
    e, state, fired = engine
    autos.create_automation("spotify", {"type": "app_opened", "app": "spotify"}, "x")
    autos.create_automation("phones", {"type": "audio_device", "device": "headphones"}, "x")
    autos.create_automation("home", {"type": "wifi_connected", "ssid": "Home"}, "x")
    autos.create_automation("low", {"type": "battery_below", "percent": 20}, "x")
    autos.create_automation("usb", {"type": "usb_drive"}, "x")
    e.check(seed=True)
    e.check()
    assert fired == []  # nothing changed since seeding
    state["procs"].add("spotify")
    state["speaker"] = "Headphones (boAt Rockerz)"
    state["ssid"] = "Home"
    state["usb"] = {"E:\\"}
    e.check()
    assert {f[0] for f in fired} == {"spotify", "phones", "home", "usb"}
    fired.clear()
    state["battery"] = (25, False)
    e.check()
    state["battery"] = (19, False)
    e.check()
    assert [f[0] for f in fired] == ["low"]


def test_engine_cooldown(engine):
    e, state, fired = engine
    autos.create_automation("spotify", {"type": "app_opened", "app": "spotify"}, "x")
    e.check(seed=True)
    state["procs"].add("spotify")
    e.check()
    state["procs"].discard("spotify")
    e.check()
    state["procs"].add("spotify")
    e.check()
    assert len(fired) == 1  # re-opened within the cooldown


def test_engine_schedule_fires_once_per_minute(engine):
    e, _state, fired = engine
    autos.create_automation("friday", {"type": "schedule", "time": "18:00", "days": ["fri"]}, "x")
    e.check(seed=True)
    friday_6pm = dt.datetime(2026, 10, 9, 18, 0, 10)  # a Friday
    e.check(now=friday_6pm)
    e.check(now=friday_6pm + dt.timedelta(seconds=20))
    e.check(now=dt.datetime(2026, 10, 8, 18, 0, 5))  # Thursday
    assert [f[0] for f in fired] == ["friday"]


def test_engine_phone_notification(engine):
    e, _state, fired = engine
    autos.create_automation("urgent", {"type": "phone_notification", "app_name": "WhatsApp", "contains": "urgent"}, "x")
    e.phone_notification("Telegram", "Boss", "urgent!")
    e.phone_notification("WhatsApp", "Mom", "dinner?")
    e.phone_notification("WhatsApp", "Boss", "This is URGENT")
    assert [f[0] for f in fired] == ["urgent"]


# ---------------------------------------------------------------- offline


def ollama_reply(content="", calls=None):
    return SimpleNamespace(status_code=200, text="", json=lambda: {"message": {
        "role": "assistant", "content": content,
        "tool_calls": [{"function": {"name": n, "arguments": a}} for n, a in (calls or [])]}})


def test_ollama_provider_tool_loop(tmp_path, monkeypatch):
    from nova.core.assistant import Assistant
    from nova.core.providers import ollama

    s = Settings()
    s.provider = "offline"
    bodies = []
    replies = [ollama_reply(calls=[("set_timer", {"minutes": 5, "label": "tea"})]),
               ollama_reply("Timer set for 5 minutes.")]

    def fake_post(url, json, timeout):
        bodies.append(json)
        return replies.pop(0)
    monkeypatch.setattr(ollama.requests, "post", fake_post)
    a = Assistant(s, ActionLog(tmp_path / "a.db"), "local", lambda q: True, lambda *a: None)
    assert a.handle("set a 5 minute tea timer", "voice") == "Timer set for 5 minutes."
    tool_names = {t["function"]["name"] for t in bodies[0]["tools"]}
    assert "set_timer" in tool_names and "gmail_search" not in tool_names and "look_at_screen" not in tool_names
    assert bodies[0]["model"] == "qwen2.5:3b" and bodies[0]["messages"][0]["role"] == "system"
    assert bodies[1]["messages"][-1] == {"role": "tool", "tool_name": "set_timer",
                                         "content": bodies[1]["messages"][-1]["content"]}
    assert "Timer #" in bodies[1]["messages"][-1]["content"]


def test_cloud_failure_falls_back_to_offline(tmp_path, monkeypatch):
    from nova.core.assistant import Assistant
    from nova.core.providers import ollama

    events = []
    a = Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True,
                  lambda kind, data: events.append(kind))

    def offline_cloud(**kwargs):
        raise ProviderError("connection", "no internet")
    a.provider.step = lambda system, tools, computer=False: offline_cloud()
    monkeypatch.setattr(ollama, "is_available", lambda url, model, timeout=1.5: True)
    monkeypatch.setattr(ollama.requests, "post", lambda url, json, timeout: ollama_reply("It looks sunny today."))
    assert a.handle("how should I plan my evening", "voice") == "It looks sunny today."
    assert "offline" in events
    assert a.provider.name == "claude"  # back to the cloud model for the next request


def test_no_fallback_when_disabled(tmp_path, monkeypatch):
    from nova.core.assistant import Assistant

    s = Settings()
    s.offline_enabled = False
    a = Assistant(s, ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True, lambda *a: None)
    a.provider.step = lambda *args, **kw: (_ for _ in ()).throw(ProviderError("connection", "x"))
    assert "can't reach the internet" in a.handle("hi", "typed")


# ------------------------------------------------------------- interpreter


def test_translate_routes_offline(monkeypatch):
    from nova.core import translate

    s = Settings()
    s.provider = "offline"
    seen = {}

    def fake_post(url, timeout, json):
        seen.update(json)
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"message": {"content": "नमस्ते"}})
    monkeypatch.setattr(translate.requests, "post", fake_post)
    assert translate.translate("Hello", "en", "hi", s) == "नमस्ते"
    assert "Hindi" in seen["messages"][0]["content"] and "Devanagari" in seen["messages"][0]["content"]


def test_translate_cloud_failure_uses_local(monkeypatch):
    from nova.core import translate

    s = Settings()
    monkeypatch.setattr(translate, "_claude", lambda *a: (_ for _ in ()).throw(ConnectionError("down")))
    monkeypatch.setattr(translate, "_ollama", lambda text, src, tgt, settings: "local translation")
    assert translate.translate("x", "hi", "en", s) == "local translation"


def test_interpreter_tools(monkeypatch):
    from nova.agents import interpreter

    calls = []
    interpreter.set_controls(lambda a, b: calls.append(("start", a, b)), lambda: calls.append(("stop",)))
    try:
        assert REGISTRY["start_interpreter"].is_available()
        assert interpreter.start_interpreter("en", "mr").ok
        assert not interpreter.start_interpreter("hi", "hi").ok
        assert interpreter.stop_interpreter().ok
        assert calls == [("start", "en", "mr"), ("stop",)]
    finally:
        interpreter.set_controls(None, None)


def test_voice_engine_continuous_flags():
    from nova.voice.engine import VoiceEngine

    v = VoiceEngine(Settings(), lambda *a: None, lambda: None, lambda s: None, lambda l: None, lambda: False)
    handler = lambda t, l: None  # noqa: E731
    v.set_continuous(True, {"en", "hi"}, handler)
    assert v.continuous and v.allowed_languages == {"en", "hi"} and v.on_continuous is handler
    v.set_continuous(False)
    assert not v.continuous and v.allowed_languages is None


# ------------------------------------------------------- Gemini overloaded


def _gemini_assistant(tmp_path, fake_generate, monkeypatch):
    from nova.core.assistant import Assistant
    from nova.core.providers import gemini

    monkeypatch.setattr(gemini.time, "sleep", lambda s: None)
    s = Settings()
    s.provider = "gemini"
    a = Assistant(s, ActionLog(tmp_path / "a.db"), "key", lambda q: True, lambda *x: None)
    a.provider.client = SimpleNamespace(models=SimpleNamespace(generate_content=fake_generate))
    return a


def _text_response(text):
    from google.genai import types

    return SimpleNamespace(candidates=[SimpleNamespace(
        content=types.Content(role="model", parts=[types.Part.from_text(text=text)]), finish_reason="STOP")],
        prompt_feedback=None)


def test_gemini_503_retries_then_succeeds(tmp_path, monkeypatch):
    from google.genai import errors

    calls = []

    def fake(model, contents, config):
        calls.append(model)
        if len(calls) < 3:
            raise errors.ServerError(503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}})
        return _text_response("Hello!")
    a = _gemini_assistant(tmp_path, fake, monkeypatch)
    assert a.handle("hi", "typed") == "Hello!"
    # two quick tries on the busy model, then the next (working) one
    assert calls == ["gemini-flash-lite-latest", "gemini-flash-lite-latest", "gemini-3.5-flash-lite"]


def test_gemini_503_falls_back_then_reports_busy(tmp_path, monkeypatch):
    from google.genai import errors

    calls = []

    def always_busy(model, contents, config):
        calls.append(model)
        raise errors.ServerError(503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}})
    a = _gemini_assistant(tmp_path, always_busy, monkeypatch)
    assert "busy" in a.handle("hi", "typed")
    assert calls[-2:] == ["gemini-3.5-flash-lite", "gemini-flash-latest"]


# ------------------------------------------------------- instant commands


@pytest.mark.parametrize("text,expected", [
    ("set volume to 30", ("set_volume", {"level": 30})),
    ("Hey Nova, volume 40 please", ("set_volume", {"level": 40})),
    ("awaaz kam karo", ("set_volume", {"change": -10})),
    ("mute", ("mute", {"muted": True})),
    ("lock my pc", ("lock_pc", {})),
    ("open chrome", ("open_app", {"name": "chrome"})),
    ("youtube kholo", ("open_app", {"name": "youtube"})),
    ("next song", ("media_control", {"action": "next"})),
    ("set a timer for 5 minutes", ("set_timer", {"minutes": 5})),
    ("dark mode on", ("set_dark_mode", {"enabled": True})),
    ("brightness 70", ("set_brightness", {"level": 70})),
])
def test_quick_commands(text, expected):
    from nova.core.quick import match

    assert match(text) == expected


@pytest.mark.parametrize("text", [
    "open my resume and email it to Priya",
    "set volume to 30 and then play some music on spotify",
    "what's the weather in Pune",
    "remind me to call dad at 7",
    "open the latest pdf",
    "play arijit singh on youtube",
])
def test_quick_leaves_complex_requests_to_the_model(text):
    from nova.core.quick import match

    assert match(text) is None


def test_quick_time_answer_and_execution(tmp_path, monkeypatch):
    from nova.core.assistant import Assistant
    from nova.core.quick import match

    assert match("what time is it").startswith("It's ")
    a = Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-x", lambda q: True, lambda *x: None)
    a.provider.client = FakeClient([])  # any model call would fail the test
    assert a.handle("set a timer for 2 minutes", "voice").startswith("Timer #")
    assert a.provider.client.requests == []


def test_split_for_speech():
    from nova.voice.tts import split_for_speech

    parts = split_for_speech("Hi. I set it. Your meeting with Priya starts at five in the evening today. Anything else?")
    assert parts[0].startswith("Hi. I set it.") and len(parts) >= 2
    assert " ".join(parts).count("Anything else?") == 1


# ------------------------------------------------- speech recognition / endpointing


@pytest.mark.parametrize("reply,allowed,expected", [
    ("en|Set volume to 30.", {"en", "hi", "mr"}, ("Set volume to 30.", "en")),
    ("hi|कल सुबह जिम याद दिलाना", {"en", "hi", "mr"}, ("कल सुबह जिम याद दिलाना", "hi")),
    ("कल सुबह जिम", {"en", "hi", "mr"}, ("कल सुबह जिम", "hi")),  # model ignored the format
    ("en|", {"en", "hi", "mr"}, ("", "en")),
    ("mr|उद्या भेटू", {"en", "hi"}, ("उद्या भेटू", "en")),  # outside the interpreter pair
])
def test_parse_cloud_reply(reply, allowed, expected):
    from nova.voice.stt import parse_cloud_reply

    assert parse_cloud_reply(reply, allowed) == expected


def test_hybrid_stt_falls_back_to_local(monkeypatch):
    import numpy as np

    from nova.voice import stt

    s = Settings()
    h = stt.HybridSpeechToText(s)
    monkeypatch.setattr(h, "_cloud_engine", lambda: SimpleNamespace(
        transcribe=lambda *a, **k: (_ for _ in ()).throw(TimeoutError("offline"))))
    monkeypatch.setattr(h.local, "transcribe", lambda audio, hint="", allowed=None: ("local words", "en"))
    assert h.transcribe(np.zeros(16000, np.float32)) == ("local words", "en")
    assert h.last_engine == "local"
    monkeypatch.setattr(h, "_cloud_engine", lambda: SimpleNamespace(transcribe=lambda *a, **k: ("cloud words", "hi")))
    assert h.transcribe(np.zeros(16000, np.float32)) == ("cloud words", "hi")
    s.stt_engine = "local"
    h2 = stt.HybridSpeechToText(s)
    assert h2._cloud_engine() is None


def _block(level: float, rng) -> bytes:
    import numpy as np

    from nova.voice.engine import BLOCK

    return (rng.normal(0, level, BLOCK) * 32767).clip(-32767, 32767).astype("int16").tobytes()


def test_endpointing_ignores_chime_and_background_noise():
    import numpy as np

    from nova.voice.engine import BLOCK_S, VoiceEngine

    rng = np.random.default_rng(0)
    v = VoiceEngine(Settings(), lambda *a: None, lambda: None, lambda s: None, lambda l: None, lambda: False)
    v._running = True
    for _ in range(300):  # 30 s idle in a room with a fan: Nova learns the background level
        v._update_noise(0.03)
    assert 0.02 < v._noise < 0.04
    blocks = ([_block(0.3, rng)] * 3            # Nova's chime picked up by the mic
              + [_block(0.03, rng)] * 6         # loud-ish background (fan), above the fixed threshold
              + [_block(0.25, rng)] * 12        # the user speaking for 1.2 s
              + [_block(0.03, rng)] * 60)       # background continues for 6 s
    for b in blocks:
        v._q.put(b)
    frames, started, elapsed = v._capture_utterance(None, ignore_s=0.3, max_s=15)
    assert started
    assert elapsed < 0.3 + (6 + 12) * BLOCK_S + 1.5   # stopped soon after speech, not after 6 s of fan noise
    assert len(frames) <= 3 + 12 + 10                 # pre-roll + speech + end-of-speech tail; no chime or fan prelude


def test_waking_nova_makes_no_sound(monkeypatch):
    """Owner: the tone after "Hey Nova" sounded like a notification."""
    import numpy as np
    import sounddevice as sd

    from nova.voice.engine import RECORD, VoiceEngine

    played, states, commands = [], [], []
    monkeypatch.setattr(sd, "play", lambda *a, **k: played.append(a))
    v = VoiceEngine(Settings(), lambda text, *a: commands.append(text), lambda: None, states.append,
                    lambda l: None, lambda: False)
    v._running = True
    v.stt = type("Stt", (), {"transcribe": lambda self, audio, allowed=None: ("open chrome", "en")})()
    rng = np.random.default_rng(2)
    for level in [0.002] * 5 + [0.25] * 10 + [0.002] * 30:
        v._q.put(_block(level, rng))
    v._record(RECORD)
    assert commands == ["open chrome"] and "listening" in states
    assert played == []


def test_endpointing_gives_up_on_noise_alone():
    import numpy as np

    from nova.voice.engine import VoiceEngine

    rng = np.random.default_rng(1)
    v = VoiceEngine(Settings(), lambda *a: None, lambda: None, lambda s: None, lambda l: None, lambda: False)
    v._running = True
    for _ in range(300):
        v._update_noise(0.03)
    for b in [_block(0.03, rng)] * 80:  # nobody speaks after the wake word
        v._q.put(b)
    frames, started, elapsed = v._capture_utterance(None, ignore_s=0.3, max_s=15)
    assert not started and elapsed <= 5.5  # gives up after the no-speech timeout, not 15 s


def test_gemini_strong_request_falls_back_to_strong_model_first(tmp_path, monkeypatch):
    # regression: agent jobs on the overloaded strong model fell back to the lite model, which invented numbers
    # (said 173 GB free when C: had 0.2 GB) and took 45 s; now another strong model is tried first
    from google.genai import errors

    calls = []

    def fake(model, contents, config):
        calls.append(model)
        if model == "gemini-flash-latest":
            raise errors.ServerError(503, {"error": {"code": 503, "message": "overloaded", "status": "UNAVAILABLE"}})
        return _text_response("Done.")
    a = _gemini_assistant(tmp_path, fake, monkeypatch)
    a.settings.gemini_strong_model = "gemini-flash-latest"
    a.provider.model_override = "gemini-flash-latest"
    a.provider.add_user("x")
    a.provider._generate(None)
    assert calls == ["gemini-flash-latest", "gemini-3.5-flash"]
