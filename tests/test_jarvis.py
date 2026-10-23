"""JARVIS features: speed fallback, guardian, camera guard logic, HUD, butler persona."""

import json
import os
import time
from pathlib import Path

import pytest

from nova.config import Settings
from nova.core import guardian, sentry, speed, storage
from nova.core.providers import ProviderError
from nova.core.providers.base import Step

# ------------------------------------------------------------------ speed


def _chain(*names):
    return [{"provider": n, "model": "", "key": "k-" + n} for n in names]


def test_speed_keeps_owner_order_unless_first_is_slow():
    chain = _chain("nvidia", "gemini")
    assert speed.order(chain) == chain  # nothing measured yet
    speed.record("nvidia", 5.0)
    speed.record("gemini", 1.0)
    assert speed.order(chain) == chain  # 5 s is fine
    for _ in range(5):
        speed.record("nvidia", 40.0)  # e.g. GLM flash took 65 s per answer
    assert [e["provider"] for e in speed.order(chain)] == ["gemini", "nvidia"]


def test_speed_forgets_old_samples(monkeypatch):
    chain = _chain("nvidia", "gemini")
    speed.failed("nvidia")
    speed.record("gemini", 1.0)
    assert speed.order(chain)[0]["provider"] == "gemini"
    later = time.time() + speed.STALE_S + 5
    monkeypatch.setattr(speed.time, "time", lambda: later)
    assert speed.order(chain) == chain  # the first choice gets another chance
    assert speed.needs_probe(chain) == []


class ScriptedProvider:
    def __init__(self, name, error=None, text="", delay=0.0):
        self.name, self.error, self.text, self.delay = name, error, text, delay
        self.messages, self.model_override = [], None
        self.supports_web_search = self.supports_computer_use = False

    def reset(self):
        self.messages = []

    @property
    def is_empty(self):
        return not self.messages

    def add_user(self, text, attachments=None):
        self.messages.append(text)

    def step(self, system, tools, computer=False):
        if self.error:
            raise ProviderError(self.error, "boom")
        return Step(text=self.text)

    def add_tool_results(self, results):
        pass


def test_new_conversation_starts_on_faster_ai_when_first_is_slow(tmp_path, monkeypatch):
    from nova.core import assistant as assistant_mod
    from nova.core.actionlog import ActionLog

    behaviour = {"nvidia": "from NVIDIA", "gemini": "from Gemini"}
    made = []

    def fake_create(s, key, check_cancel, provider=None, model=""):
        made.append(provider)
        return ScriptedProvider(provider, text=behaviour[provider])

    monkeypatch.setattr(assistant_mod, "create_provider", fake_create)
    s = Settings()
    s.instant_commands, s.provider = False, "nvidia"
    a = assistant_mod.Assistant(s, ActionLog(tmp_path / "a.db"), "k", lambda q: True, lambda k, d: None,
                                chain=_chain("nvidia", "gemini"))
    assert a.handle("tell me a joke about cats please") == "from NVIDIA"
    for _ in range(5):
        speed.record("nvidia", 40.0)
    speed.record("gemini", 1.5)
    a.reset()  # new conversation
    assert a.handle("tell me another joke about dogs") == "from Gemini"
    assert made[-1] == "gemini"
    s.auto_fastest = False  # switched off: the owner's order always
    a.reset()
    assert a.handle("one more joke about birds") == "from Gemini"  # same provider object stays
    assert made[-1] == "gemini"


def test_failure_counts_as_slow(tmp_path):
    speed.failed("groq")
    assert speed.typical("groq") == speed.FAIL_S


# --------------------------------------------------------------- guardian


@pytest.fixture
def g(monkeypatch):
    s = Settings()
    s.quiet_hours = ""
    said, phone = [], []
    gd = guardian.Guardian(s, lambda t, speak: said.append(t), send_phone=lambda t: phone.append(t) or True)
    return gd, said, phone


def test_warn_cooldown_and_serious_to_phone(g):
    gd, said, phone = g
    assert gd.warn("disk", "C: almost full", serious=True)
    assert not gd.warn("disk", "C: almost full", serious=True)  # cooldown
    assert len(said) == 1 and phone == ["🛡️ Nova: C: almost full"]
    gd.settings.guardian_phone_alerts = False
    gd.warn("startup", "new thing", serious=True, key="x")
    assert len(phone) == 1


def test_internet_drop_and_back(g, monkeypatch):
    gd, said, _ = g
    state = {"up": False}
    monkeypatch.setattr(guardian, "internet_up", lambda: state["up"])
    gd.check_internet()
    assert gd.online and not said  # one miss isn't an outage
    gd.check_internet()
    assert not gd.online and "dropped" in said[-1]
    gd._down_since -= 300  # five minutes later
    state["up"] = True
    gd.check_internet()
    assert gd.online and "Back online" in said[-1] and "minutes" in said[-1]


def test_cpu_pegged_for_minutes_names_the_app(g, monkeypatch):
    gd, said, _ = g
    monkeypatch.setattr(guardian.psutil, "cpu_percent", lambda *a: 97.0)
    monkeypatch.setattr(guardian, "top_process", lambda kind: "chrome.exe (60%)")
    gd.check_load()
    assert not said  # just started
    gd._above["cpu"] -= guardian.PEGGED_S + 1
    gd.check_load()
    assert "97%" in said[-1] and "chrome.exe" in said[-1]


def test_new_usb_device_and_startup_program(g, monkeypatch):
    gd, said, phone = g
    devices = {"VID_0001&PID_0001": "My mouse"}
    monkeypatch.setattr(guardian, "usb_devices", lambda: dict(devices))
    monkeypatch.setattr(guardian, "pc_locked", lambda: True)
    gd.check_usb()
    assert not said  # first run: everything plugged in now is the owner's
    devices["VID_DEAD&PID_BEEF"] = "USB Keyboard"
    gd.check_usb()
    assert "USB Keyboard" in said[-1] and phone  # nobody at the PC -> phone too
    gd.check_usb()
    assert len([t for t in said if "USB Keyboard" in t]) == 1  # known now

    entries = {"OneDrive": "onedrive.exe"}
    monkeypatch.setattr(guardian, "startup_entries", lambda: dict(entries))
    gd.check_startup()
    entries["Updater"] = r"C:\Users\x\AppData\evil.exe"
    entries["Nova"] = "pythonw Nova.pyw"  # Nova's own autostart is never reported
    gd.check_startup()
    assert any("Updater" in t for t in said) and not any("Nova (" in t for t in said)


def test_defender_threats_reported_once(g, monkeypatch):
    gd, said, phone = g
    monkeypatch.setattr(guardian, "defender_latest_id", lambda: 100)
    gd.check_defender()
    monkeypatch.setattr(guardian, "defender_threats", lambda after: (["Trojan:Win32/X: C:\\a.exe"], 105))
    gd.check_defender()
    assert "Trojan" in said[-1] and phone
    assert storage.get_kv("guardian_defender") == "105"


def test_health_report_reads_real_pc():
    text = guardian.Guardian(Settings(), lambda t, s: None).report()
    assert text.startswith("PC status: CPU") and "memory" in text and "internet" in text


def test_hud_tool_only_when_app_running(monkeypatch):
    from nova.core.tools import REGISTRY

    assert not REGISTRY["show_hud"].is_available()
    calls = []
    monkeypatch.setattr(guardian, "HUD", calls.append)
    assert REGISTRY["show_hud"].is_available()
    assert guardian.show_hud(False).text == "HUD closed." and calls == [False]


# ------------------------------------------------------------ camera guard


def _obs(p, faces, now, idle=0.0, locked=False, fullscreen=False, profile=True):
    return sentry.observe(p, faces, idle=idle, locked=locked, fullscreen=fullscreen, has_profile=profile,
                          away_s=90, lock_when_away=True, intruder_on=True, now=now)


ME = {"owner": True, "big": True, "score": 0.7}
STRANGER = {"owner": False, "big": True, "score": 0.1}


def test_locks_when_away_and_welcomes_back():
    p = sentry.Presence()
    assert _obs(p, [ME], 0) == []
    assert _obs(p, [], 60, idle=60) == []  # 60 s: not yet
    assert _obs(p, [], 100, idle=30) == []  # typing without being seen (looking down): no lock
    assert _obs(p, [], 100, idle=100) == ["lock"]
    assert _obs(p, [ME], 200) == []  # back after 100 s: too short to greet
    _obs(p, [], 400, idle=400)
    assert _obs(p, [ME], 400 + sentry.WELCOME_AFTER_S + 1) == ["welcome"]


def test_never_locks_during_full_screen_film():
    p = sentry.Presence()
    _obs(p, [ME], 0)
    assert _obs(p, [], 500, idle=500, fullscreen=True) == []


def test_intruder_needs_repeated_sighting_and_cooldown():
    p = sentry.Presence()
    assert _obs(p, [STRANGER], 0, idle=1) == []
    assert _obs(p, [STRANGER], 4, idle=1) == ["intruder"]
    assert _obs(p, [STRANGER], 8, idle=1) == []  # cooldown
    q = sentry.Presence()
    for t in (0, 4, 8):  # owner with a friend: fine
        assert _obs(q, [ME, STRANGER], t, idle=1) == []
    r = sentry.Presence()
    for t in (0, 4, 8):  # someone walking past while nobody uses the PC: fine
        assert _obs(r, [STRANGER], t, idle=120) == []
    z = sentry.Presence()
    assert _obs(z, [STRANGER], 0, locked=True) == [] and _obs(z, [STRANGER], 8, locked=True) == ["intruder"]


def test_without_face_profile_any_face_counts_and_no_intruder_alerts():
    p = sentry.Presence()
    for t in (0, 4, 8):
        assert _obs(p, [STRANGER], t, idle=1, profile=False) == []
    assert p.present


def test_camera_busy_changes_nothing():
    p = sentry.Presence()
    _obs(p, [ME], 0)
    assert _obs(p, None, 500, idle=500) == [] and p.present


def test_face_profile_roundtrip(monkeypatch):
    store = {}
    monkeypatch.setattr(sentry.secure_store, "save", store.__setitem__)
    monkeypatch.setattr(sentry.secure_store, "load", store.get)
    monkeypatch.setattr(sentry.secure_store, "delete", lambda k: store.pop(k, None))
    assert not sentry.enrolled()
    store[sentry.PROFILE] = {"features": [[0.1] * 128]}
    assert sentry.enrolled()
    sentry.forget()
    assert not sentry.enrolled()


@pytest.mark.skipif(not sentry.models_ready(), reason="face models not downloaded")
def test_face_models_load_and_match_same_face():
    import numpy as np

    f = sentry.Faces()
    f.owner = [np.ones(128, dtype=np.float32)]
    assert f.score(np.ones(128, dtype=np.float32)) > 0.99
    assert f.look(np.zeros((480, 640, 3), dtype=np.uint8)) == []  # black frame: nobody


# ---------------------------------------------------------- HUD + persona


def test_hud_words():
    from nova.app import HUD_WORDS

    for text, opens in (("show hud", "show"), ("Hey Nova, open the HUD", "open"), ("jarvis mode", None),
                        ("hide the hud", "hide"), ("status display", None)):
        m = HUD_WORDS.match(text.lower())
        assert m and m.group(1) == opens, text
    for text in ("what is a hud", "show me the weather", "hudson river"):
        assert not HUD_WORDS.match(text)


def test_hud_renders_offscreen(monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication

    from nova.ui import hud

    app = QApplication.instance() or QApplication([])
    stats, feeds = hud.Stats(), hud.Feeds()
    feeds.weather, feeds.news = "Pune: clear sky, 31°C\nToday 22-32°C", ["Headline one", "Headline two"]
    feeds._at = time.monotonic()
    info = lambda: {"internet": False, "camera": "camera: you're here", "alerts": ["The internet connection dropped."],
                    "reminders": ["reminder: call mom - 18:00"], "provider": "nvidia"}
    overlay = hud.HudOverlay(stats, feeds, info, lambda: 0.5, lambda: "Nova")
    overlay._refresh_info()
    overlay.resize(1280, 720)
    assert not overlay.grab().isNull()
    widget = hud.HudWidget(stats, info)
    widget._info = info()
    assert not widget.grab().isNull()
    stats.timer.stop()
    app.processEvents()


def test_butler_persona_uses_title(tmp_path):
    from nova.core.assistant import PERSONAS, Assistant
    from nova.core.actionlog import ActionLog

    s = Settings()
    s.persona, s.user_title, s.provider = "butler", "Ma'am", "offline"
    a = Assistant(s, ActionLog(tmp_path / "a.db"), "", lambda q: True, lambda k, d: None)
    system = a._system()
    assert "British butler" in system and "Address the user as Ma'am" in system
    s.user_title, s.user_name = "", "Asha"
    assert "Address the user as Asha" in a._system()
    s.persona = "friendly"
    assert "{title}" not in a._system() and set(PERSONAS) >= {"friendly", "butler"}


def test_settings_file_with_bom_loads(tmp_path, monkeypatch):
    # regression: settings.json saved by PowerShell (UTF-8 with BOM) crashed Nova at start
    from nova import config

    f = tmp_path / "settings.json"
    f.write_text(json.dumps({"persona": "butler"}), encoding="utf-8-sig")
    monkeypatch.setattr(config, "SETTINGS_FILE", f)
    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    assert config.Settings.load().persona == "butler"


def test_face_words():
    from nova.app import FACE_WORDS

    for text in ("set up my face", "Hey Nova, setup my face", "learn my face", "scan my face id", "register face"):
        assert FACE_WORDS.match(text.lower()), text
    for text in ("what is my face shape", "face the music", "set up my phone"):
        assert not FACE_WORDS.match(text)


# ------------------------------------------------------------ face curtain


def _obsc(p, faces, now, idle=0.0, locked=False, profile=True, lock_after=600.0):
    """observe() with the face curtain on."""
    return sentry.observe(p, faces, idle=idle, locked=locked, fullscreen=False, has_profile=profile,
                          away_s=90, lock_when_away=True, intruder_on=True, now=now,
                          curtain=True, curtain_lock_s=lock_after)


def test_curtain_hides_on_leaving_and_lifts_on_your_face():
    p = sentry.Presence()
    assert _obsc(p, [ME], 0) == []
    assert _obsc(p, [], 100, idle=100) == ["curtain"]  # curtain instead of locking Windows
    assert p.curtained and p.status == "screen hidden"
    assert _obsc(p, [], 140, idle=140) == []  # still away: no repeat
    assert _obsc(p, [ME], 200) == ["uncurtain"]
    assert not p.curtained and p.present


def test_curtain_stays_up_for_a_stranger_and_hands_over_to_windows_lock():
    p = sentry.Presence()
    _obsc(p, [ME], 0)
    assert _obsc(p, [], 100, idle=100) == ["curtain"]
    assert "uncurtain" not in _obsc(p, [STRANGER], 104, idle=1)  # someone else: the curtain stays
    assert p.curtained
    assert _obsc(p, [], 100 + 601, idle=700, lock_after=600) == ["lock"]  # long absence -> real lock screen
    assert not p.curtained


def test_curtain_lifts_when_the_camera_cannot_be_read():
    # never trap the user: a camera another app grabbed would otherwise keep the curtain up for ever
    p = sentry.Presence()
    _obsc(p, [ME], 0)
    _obsc(p, [], 100, idle=100)
    assert _obsc(p, None, 110) == [] and p.curtained
    assert _obsc(p, None, 110 + sentry.BLIND_LIFT_S + 1) == ["uncurtain"]
    assert not p.curtained


def test_windows_lock_screen_replaces_the_curtain():
    p = sentry.Presence()
    _obsc(p, [ME], 0)
    _obsc(p, [], 100, idle=100)
    assert p.curtained
    _obsc(p, [], 120, locked=True)  # user pressed Win+L themselves
    assert not p.curtained


def test_curtain_off_still_locks():
    p = sentry.Presence()
    _obs(p, [ME], 0)
    assert _obs(p, [], 100, idle=100) == ["lock"]  # curtain=False in _obs


def test_dismiss_curtain_marks_the_user_present(monkeypatch):
    s = Settings()
    sent = sentry.Sentry(s, lambda t, speak: None, curtain=lambda up: None)
    sent.state.curtained, sent.state.present = True, False
    sent.dismiss_curtain()
    assert not sent.state.curtained and sent.state.present and sent.state.status == "you're here"


@pytest.mark.skipif(not os.environ.get("QT_QPA_PLATFORM", "offscreen"), reason="no Qt")
def test_curtain_renders_and_esc_dismisses():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtWidgets import QApplication

    from nova.ui.curtain import Curtain

    app = QApplication.instance() or QApplication([])
    c = Curtain(lambda: "Nova", lambda: "LOOKING FOR YOU, SIR")
    c.raise_curtain()
    c.resize(1280, 720)
    assert c.isVisible() and not c.grab().isNull()
    quit_calls = []
    c.dismissed.connect(lambda: quit_calls.append(True))
    c.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, Qt.Key.Key_Escape, Qt.KeyboardModifier.NoModifier))
    assert quit_calls and not c.isVisible()
    app.processEvents()


def test_face_login_app_detection(monkeypatch):
    # a face-login program (Rohos) signs the user in at the lock screen with the same webcam:
    # only one program can hold the camera, so Nova must recognise it and keep away
    assert sentry.FACE_LOGIN_APPS.search("Rohos Face Logon free")
    assert sentry.FACE_LOGIN_APPS.search("Luxand Blink!")
    for innocent in ("Google Chrome", "Facebook Messenger", "Nova", "Intel Graphics"):
        assert not sentry.FACE_LOGIN_APPS.search(innocent), innocent
    sentry._login_app = (0.0, "")
    assert isinstance(sentry.face_login_app(), str)  # reads the real registry without raising
    sentry._login_app = (time.monotonic(), "Rohos Face Logon")
    assert sentry.face_login_app() == "Rohos Face Logon"  # cached for a minute
    sentry._login_app = (0.0, "")


def test_sentry_leaves_the_camera_to_the_face_login_app():
    src = (Path(__file__).parents[1] / "nova" / "core" / "sentry.py").read_text(encoding="utf-8")
    assert "if locked and face_login_app():" in src and "camera left to" in src


def test_status_widget_is_off_by_default_with_a_hotkey():
    # the owner didn't want the corner panel on screen all the time: hidden unless asked for
    s = Settings()
    assert s.hud_widget is False and s.hotkey_hud_widget == "ctrl+alt+w"
    src = (Path(__file__).parents[1] / "nova" / "app.py").read_text(encoding="utf-8")
    assert "(self.settings.hotkey_hud_widget, self.sig_hud_widget_toggle)," in src
    assert "def _toggle_hud_widget" in src and "self.widget_action" in src


def test_toggling_the_widget_saves_the_choice(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from nova.app import Controller
    from nova import config

    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.json")
    monkeypatch.setattr(config, "APP_DIR", tmp_path)
    shown = []
    c = SimpleNamespace(settings=Settings(),
                        hud_widget=SimpleNamespace(isVisible=lambda: bool(shown and shown[-1]),
                                                   setVisible=shown.append),
                        window=SimpleNamespace(f_hud_widget=SimpleNamespace(setChecked=lambda on: None)),
                        widget_action=SimpleNamespace(setChecked=lambda on: None))
    c._set_hud_widget = lambda on: Controller._set_hud_widget(c, on)
    Controller._toggle_hud_widget(c)
    assert shown == [True] and c.settings.hud_widget is True
    Controller._toggle_hud_widget(c)
    assert shown == [True, False] and c.settings.hud_widget is False
