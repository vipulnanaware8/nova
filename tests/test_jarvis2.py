"""JARVIS round 2: morning briefing from real data, butler nudges, direct smart home, gestures."""

import datetime as dt
import hashlib
import hmac
import json
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from nova.config import Settings
from nova.core import gestures, proactive

# ------------------------------------------------------------- briefing


def test_briefing_prompt_has_no_placeholders_for_missing_data():
    # regression: with Google not linked the briefing said "[events]" and "[unread_emails]"
    prompt = proactive.briefing_prompt({"weather": ["Pune: clear sky, 31°C"], "headlines": ["ISRO launch today"]})
    assert "calendar:" not in prompt and "important email:" not in prompt
    assert "- Pune: clear sky, 31°C" in prompt and "never write placeholders" in prompt
    assert "(no data available)" in proactive.briefing_prompt({})


def test_briefing_facts_skip_unlinked_accounts(monkeypatch):
    from nova.agents import google, live, microsoft

    monkeypatch.setattr(google, "upcoming_google_events", lambda m: [])
    monkeypatch.setattr(microsoft, "upcoming_outlook_events",
                        lambda m: [{"id": "m:1", "title": "Standup", "start": "2026-10-20T10:00:00+05:30"}])
    monkeypatch.setattr(proactive, "important_mail", lambda: {})
    monkeypatch.setattr(live, "get_weather", lambda p, d: SimpleNamespace(text="Weather in Pune: 30°C\n(source: x)"))
    monkeypatch.setattr(live, "get_news", lambda t: SimpleNamespace(text="Headlines:\n1. Big news - Paper (Mon)"))
    facts = proactive.briefing_facts(dt.datetime(2026, 10, 20, 8, 30))
    assert facts["calendar"] == ["10:00 Standup"]
    assert "important email" not in facts and facts["weather"] == ["Weather in Pune: 30°C"]
    assert facts["headlines"] == ["Big news - Paper"]


# --------------------------------------------------------- butler nudges


@pytest.fixture
def svc():
    s = Settings()
    s.quiet_hours, s.break_after_min = "", 120
    said = []
    return proactive.ProactiveService(s, lambda t, speak: said.append(t), lambda p: None), said


def test_break_nudge_once_per_stretch(svc):
    p, said = svc
    p._check_break(idle=1, now=0)
    p._check_break(idle=1, now=60 * 119)
    assert not said
    p._check_break(idle=1, now=60 * 121)
    p._check_break(idle=1, now=60 * 150)
    assert len(said) == 1 and "2 hours" in said[0]
    p._check_break(idle=400, now=60 * 160)  # a real break resets the stretch
    p._check_break(idle=1, now=60 * 170)
    p._check_break(idle=1, now=60 * 171)
    assert len(said) == 1


def test_late_night_nudge_once(svc, monkeypatch):
    from nova.core import guardian

    p, said = svc
    monkeypatch.setattr(guardian, "idle_seconds", lambda: 10)
    p._check_late(dt.datetime(2026, 10, 20, 23, 30))
    assert not said
    p._check_late(dt.datetime(2026, 10, 21, 1, 15))
    p._check_late(dt.datetime(2026, 10, 21, 1, 45))
    assert len(said) == 1 and "01:15" in said[0]


def test_meeting_battery_nudge(svc, monkeypatch):
    from nova.agents import google, microsoft

    p, said = svc
    monkeypatch.setattr(proactive.psutil, "sensors_battery", lambda: SimpleNamespace(percent=25, power_plugged=False))
    monkeypatch.setattr(google, "upcoming_google_events", lambda m: [{"id": "g:1", "title": "Client call"}])
    monkeypatch.setattr(microsoft, "upcoming_outlook_events", lambda m: [])
    p._check_meeting_battery()
    p._check_meeting_battery()
    assert len(said) == 1 and "Client call" in said[0] and "25%" in said[0]


# ------------------------------------------------------------ smart home


def test_tuya_signature_matches_spec():
    from nova.agents.smartdevices import Tuya

    t = Tuya("in", "abc", "secret")
    sig = t._sign("GET", "/v1.0/token?grant_type=1", "", "1700000000000")
    empty = hashlib.sha256(b"").hexdigest()
    expected = hmac.new(b"secret", f"abc1700000000000GET\n{empty}\n\n/v1.0/token?grant_type=1".encode(),
                        hashlib.sha256).hexdigest().upper()
    assert sig == expected and t.base == "https://openapi.tuyain.com"


class FakeHttp:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def request(self, method, url, data=None, headers=None, timeout=None, json=None):
        self.calls.append((method, url, data if data is not None else json, headers))
        for key, body in self.routes.items():
            if key in url:
                return SimpleNamespace(json=lambda b=body: b, status_code=200, content=b"x")
        raise AssertionError(url)


def test_tuya_lists_and_switches_devices():
    from nova.agents.smartdevices import Tuya, tuya_commands

    http = FakeHttp({"/v1.0/token": {"success": True, "result": {"access_token": "tok", "expire_time": 7200}},
                     "associated-users/devices": {"success": True, "result": {"has_more": False, "devices": [
                         {"id": "d1", "name": "Bedroom Light", "online": True, "category": "dj",
                          "status": [{"code": "switch_led", "value": False}, {"code": "bright_value_v2", "value": 500}]}]}},
                     "/commands": {"success": True, "result": True}})
    t = Tuya("in", "abc", "secret", http=http)
    devices = t.devices()
    assert devices[0]["name"] == "Bedroom Light" and devices[0]["status"]["switch_led"] is False
    t.send("d1", tuya_commands(devices[0]["status"], "brightness", "50"))
    method, url, body, headers = http.calls[-1]
    assert method == "POST" and url.endswith("/v1.0/devices/d1/commands") and headers["access_token"] == "tok"
    assert json.loads(body)["commands"] == [{"code": "switch_led", "value": True}, {"code": "bright_value_v2", "value": 505}]
    assert tuya_commands({"switch_1": True}, "toggle") == [{"code": "switch_1", "value": False}]


def test_home_assistant_services():
    from nova.agents.smartdevices import HomeAssistant

    http = FakeHttp({"/api/services": [], "/api/states": [
        {"entity_id": "light.kitchen", "state": "on", "attributes": {"friendly_name": "Kitchen Light"}},
        {"entity_id": "sensor.temp", "state": "21", "attributes": {}}]})
    ha = HomeAssistant("http://ha.local:8123/", "tok", http=http)
    assert [d["name"] for d in ha.devices()] == ["Kitchen Light"]  # sensors aren't controllable
    ha.act("light.kitchen", "brightness", "30")
    assert http.calls[-1][1] == "http://ha.local:8123/api/services/light/turn_on"
    assert http.calls[-1][2] == {"entity_id": "light.kitchen", "brightness_pct": 30}
    ha.act("climate.ac", "temperature", "24")
    assert http.calls[-1][1].endswith("/climate/set_temperature") and http.calls[-1][2]["temperature"] == 24.0


def test_control_device_matches_names_and_falls_back_to_alexa(monkeypatch):
    from nova.agents import smartdevices as sd
    from nova.agents import smarthome

    devices = [{"backend": "ha", "id": "light.bedroom", "name": "Bedroom Light", "online": True, "status": {},
                "category": "light"},
               {"backend": "ha", "id": "fan.hall", "name": "Hall Fan", "online": True, "status": {}, "category": "fan"}]
    acted = []
    fake_ha = sd.HomeAssistant("http://x", "t", http=None)
    fake_ha.act = lambda entity, action, value=None: acted.append((entity, action, value))
    monkeypatch.setattr(sd, "all_devices", lambda fresh=False: (devices, []))
    monkeypatch.setattr(sd, "backends", lambda: [fake_ha])
    assert sd.find(devices, "bedroom light")[0]["id"] == "light.bedroom"
    assert sd.find(devices, "the fan")[0]["id"] == "fan.hall"
    assert sd.find(devices, "bedrom light")[0]["id"] == "light.bedroom"  # mis-heard
    r = sd.control_device("bedroom", "off")
    assert r.ok and acted == [("light.bedroom", "off", "")] and "turned off" in r.text
    monkeypatch.setattr(sd, "_speaker_fallback", lambda: True)
    monkeypatch.setattr(smarthome, "smart_home", lambda cmd: SimpleNamespace(ok=True, text="Asked Alexa: " + cmd))
    assert sd.control_device("garage door", "on").text == "Asked Alexa: turn on garage door"


# ------------------------------------------------------------- gestures


def _hand(extended: set[str], thumb: str = "in") -> np.ndarray:
    """Synthetic upright hand (wrist at the bottom, y grows downwards)."""
    p = np.zeros((21, 3), dtype=np.float32)
    p[0] = [100, 200, 0]
    for i, (name, x) in enumerate((("index", 80), ("middle", 100), ("ring", 120), ("pinky", 140))):
        mcp, pip, tip = gestures.FINGERS[i]
        p[mcp] = [x, 140, 0]
        p[pip] = [x, 115, 0]
        p[tip] = [x, 70, 0] if name in extended else [x, 150, 0]
    p[1], p[2], p[3] = [85, 185, 0], [70, 170, 0], [62, 160, 0]
    p[4] = {"in": [78, 150, 0], "up": [60, 100, 0], "down": [60, 240, 0], "out": [30, 165, 0]}[thumb]
    return p


def test_classify_poses():
    all4 = {"index", "middle", "ring", "pinky"}
    assert gestures.classify(_hand(all4, "out")) == "palm"
    assert gestures.classify(_hand(set(), "up")) == "thumbs_up"
    assert gestures.classify(_hand(set(), "down")) == "thumbs_down"
    assert gestures.classify(_hand(set(), "in")) == "fist"
    assert gestures.classify(_hand({"index", "middle"})) is None  # peace sign: nothing


def test_recognizer_hold_wave_and_cooldown():
    r = gestures.Recognizer()
    assert r.feed("palm", 0.5, 0.0) is None and r.feed("palm", 0.5, 0.1) is None
    assert r.feed("palm", 0.5, 0.2) == "palm"
    assert r.feed("palm", 0.5, 0.3) is None and r.feed("palm", 0.5, 2.0) is None  # cooldown
    w = gestures.Recognizer()
    out = [w.feed("palm", x, i * 0.12) for i, x in enumerate([0.3, 0.45, 0.6, 0.45, 0.3, 0.45, 0.6])]
    assert "wave" in out and "palm" not in out
    t = gestures.Recognizer()
    assert [t.feed(p, None, i * 0.1) for i, p in enumerate(["thumbs_up", None, "thumbs_up", "thumbs_up"])][-1] is None
    assert t.feed("thumbs_up", None, 0.5) == "thumbs_up"


def test_palm_anchor_layout():
    a = gestures.palm_anchors()
    assert a.shape == (2016, 2) and np.allclose(a[0], [0.5 / 24, 0.5 / 24]) and np.allclose(a[-1], [11.5 / 12] * 2)


@pytest.mark.skipif(not gestures.models_ready(), reason="hand models not downloaded")
def test_hand_models_run_on_empty_frame():
    assert gestures.HandModels().look(np.zeros((480, 640, 3), dtype=np.uint8)) == (None, None)


def test_gesture_actions_in_controller():
    src = open("nova/app.py", encoding="utf-8").read()
    assert 'gesture in ("thumbs_up", "thumbs_down") and self._confirm_pending' in src
    assert "self._confirm_pending = True" in src and "gestures.play_pause()" in src
    # regression: a wave that began as a still palm fired "palm", which did nothing while only music played
    assert 'gesture in ("wave", "palm") and (self._media[1] or time.monotonic() < self._gesture_paused_until)' in src
    # regression: after a gesture paused the music the camera switched off, so it couldn't be resumed
    assert "now < self._gesture_paused_until" in src and "time.monotonic() + 60" in src


def test_quick_wave_counts():
    # regression: a short left-right wave (one turn) wasn't recognised
    w = gestures.Recognizer()
    out = [w.feed("palm", x, i * 0.12) for i, x in enumerate([0.35, 0.5, 0.62, 0.48])]
    assert out[-1] == "wave"


def test_palm_pauses_then_resumes_music(monkeypatch):
    # regression: the palm paused YouTube, the camera switched off (nothing playing), so it couldn't resume
    from nova.app import Controller

    keys = []
    monkeypatch.setattr(gestures, "play_pause", lambda: keys.append("pp"))
    playing = {"now": True}
    monkeypatch.setattr(gestures, "media_playing", lambda: playing["now"])
    c = SimpleNamespace(_confirm_pending=False, tts=SimpleNamespace(speaking=False), assistant=None,
                        _media=(0.0, False), _gesture_paused_until=0.0, status=[])
    c._set_status = c.status.append
    assert Controller._gesture_active(c)  # music playing -> watch
    Controller._on_gesture(c, "palm")
    assert keys == ["pp"] and "Paused" in c.status[-1]
    playing["now"] = False
    c._media = (0.0, False)
    assert Controller._gesture_active(c)  # still watching although nothing plays now
    Controller._on_gesture(c, "wave")
    assert keys == ["pp", "pp"] and c.status[-1] == "▶ Playing" and c._gesture_paused_until == 0.0


# ------------------------------------------------- crash fix: COM out of the hot paths


def test_usb_devices_come_from_the_registry_not_wmi():
    # Nova died twice with a corrupted heap (0xC0000374 / 0xC0000409 in ntdll) seconds after the guardian ran.
    # WMI handed back COM objects that Python's GC could free on another thread; the registry needs no COM.
    from nova.core import guardian

    src = (Path(__file__).parents[1] / "nova" / "core" / "guardian.py").read_text(encoding="utf-8")
    assert "pythoncom" not in src and "win32com" not in src
    devices = guardian.usb_devices()
    assert isinstance(devices, dict) and devices, "this PC has USB devices in the registry"
    for vidpid, name in devices.items():
        assert guardian.VIDPID.fullmatch(vidpid), vidpid
        assert name and not guardian.SKIP_USB.search(name)  # hubs and bare composite devices are left out
    assert guardian.USB_KV == "guardian_usb2"  # new source of truth -> re-seeded, no alert storm on first run


def test_audio_session_meters_are_reused(monkeypatch):
    # the same COM-on-the-wrong-thread risk: the meters are built once every few seconds, not per check
    from nova.core import gestures

    src = (Path(__file__).parents[1] / "nova" / "core" / "gestures.py").read_text(encoding="utf-8")
    assert "comtypes.CoInitialize()" in src and src.count("CoInitialize") == 1  # once per thread, never per call

    class FakeMeter:
        def __init__(self, peak):
            self.peak, self.reads = peak, 0

        def GetPeakValue(self):
            self.reads += 1
            return self.peak

    loud, quiet = FakeMeter(0.4), FakeMeter(0.0)
    gestures._audio.meters, gestures._audio.at = [quiet, loud], time.monotonic()
    assert gestures.media_playing() is True
    assert gestures.media_playing() is True
    assert gestures._audio.meters == [quiet, loud]  # reused, nothing rebuilt
    gestures._audio.meters = [quiet]
    assert gestures.media_playing() is False

    class Gone(FakeMeter):
        def GetPeakValue(self):
            raise OSError("that app closed")

    gestures._audio.meters = [Gone(0)]
    assert gestures.media_playing() is False and gestures._audio.meters is None  # rebuilt next time


def test_offline_voice_speaks_on_one_owned_thread(monkeypatch):
    # three crashes (0xC0000374 / 0xC0000409 in ntdll) each came seconds after the internet dropped and Edge
    # TTS fell back to the Windows voice: pyttsx3 handed the same cached SAPI engine to every worker thread,
    # and a COM object used across threads corrupts the heap. One thread owns the voice now.
    import threading as _threading

    from nova.voice import tts

    src = (Path(__file__).parents[1] / "nova" / "voice" / "tts.py").read_text(encoding="utf-8")
    assert "import pyttsx3" not in src and "pyttsx3.init" not in src  # only named in the comment explaining why
    assert 'name="tts-offline"' in src and "pythoncom.CoInitialize()" in src

    spoken, threads = [], set()

    class FakeVoice:
        def Speak(self, text, flags=0):  # noqa: N802 - the COM method's own name
            threads.add(_threading.current_thread().name)
            if text:
                spoken.append(text)
            return 1

        def WaitUntilDone(self, ms):  # noqa: N802
            return True

    monkeypatch.setattr(tts, "_offline_q", None)
    import comtypes.client

    monkeypatch.setattr(comtypes.client, "CreateObject", lambda name: FakeVoice())
    speaker = tts.TextToSpeech({"en": "en-GB-SoniaNeural"})
    speaker._stop.clear()
    speaker._speak_offline("First sentence here, long enough to stand alone. Second one follows it.")
    done = _threading.Event()
    _threading.Thread(target=lambda: (speaker._speak_offline("From another thread entirely."), done.set())).start()
    assert done.wait(20)
    assert spoken, "nothing was spoken"
    assert threads == {"tts-offline"}, f"SAPI was touched from {threads}"
    monkeypatch.setattr(tts, "_offline_q", None)
