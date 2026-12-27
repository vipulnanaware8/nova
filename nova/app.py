"""Nova desktop app: tray icon, hotkeys, voice loop, orb, alerts, accounts, phone link."""

from __future__ import annotations

import logging
import re
import sys
import threading
import time

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QIcon, QPainter, QPixmap, QRadialGradient
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from nova import autostart, secrets
from nova.config import DB_FILE, Settings, set_current
from nova.core.actionlog import ActionLog
from nova.core.assistant import Assistant
from nova.core.proactive import ProactiveService
from nova.core.tools import load_all_agents
from nova.ui.confirm import ConfirmCard
from nova.ui.interpreter import InterpreterPanel
from nova.ui.suggestion import SuggestionCard
from nova.ui.taskboard import TaskBoard
from nova.ui.mainwindow import MainWindow
from nova.ui.orb import OrbOverlay
from nova.ui.particles import ClapBurst
from nova.ui.quickinput import QuickInput
from nova.ui import glass, particles, theme
from nova.voice.tts import TextToSpeech

log = logging.getLogger("nova.app")

INSTANCE_NAME = "NovaAssistantInstance"
RESTART_CODE = 3  # tells the supervisor (nova/__main__.py) to start Nova again
STATUS_TEXT = {"thinking": "Thinking...", "listening": "Listening...", "transcribing": "Understanding..."}
SPOKEN_SOURCES = ("voice", "alert")
# "live mode", "start live conversation", "let's talk live" -> Gemini Live instead of one question
# "show HUD", "JARVIS mode", "hide the HUD" -> the full-screen status display, no model call
HUD_WORDS = re.compile(r"^(?:hey nova[, ]*)?(?:(show|open|start|display|close|hide|exit)\s+(?:the |my )?)?"
                       r"(hud|heads[- ]up display|status display|jarvis mode)[.! ]*$")
# "set up my face", "learn my face", "scan my face" -> camera guard face set-up, no model call
FACE_WORDS = re.compile(r"^(?:hey nova[, ]*)?(?:please )?(?:set ?up|setup|learn|scan|register|add|save|remember) "
                        r"(?:my |the )?face(?: id| recognition)?[.! ]*$")
LIVE_WORDS = re.compile(r"^(?:hey nova[, ]*)?(?:start |go |switch to |open |begin )?(?:live (?:mode|conversation|chat|talk|voice)|talk live|let'?s talk live)[.! ]*$")


MAX_SPOKEN_CHARS = 450


def spoken_version(text: str) -> str:
    """Typed answers can be long: speak the first few sentences and point to the screen."""
    import re

    from nova.voice.tts import clean_for_speech

    clean = clean_for_speech(text)
    if len(clean) <= MAX_SPOKEN_CHARS:
        return clean
    sentences = re.split(r"(?<=[.!?।])\s+", clean)
    out = ""
    for s in sentences:
        if len(out) + len(s) > MAX_SPOKEN_CHARS:
            break
        out += s + " "
    out = out.strip() or clean[:MAX_SPOKEN_CHARS]
    tail = "बाकी स्क्रीन पर है।" if re.search(r"[ऀ-ॿ]", clean) else "The rest is on screen."
    return f"{out} {tail}"


def make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QRadialGradient(24, 22, 40)
    g.setColorAt(0, QColor("#ffffff"))
    g.setColorAt(0.3, QColor("#22d3ee"))
    g.setColorAt(1, QColor("#7c5cff"))
    p.setBrush(g)
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(4, 4, 56, 56)
    p.end()
    return QIcon(pm)


class Controller(QObject):
    # Signals let worker/voice/hotkey/network threads update the UI safely
    sig_orb = Signal(str)
    sig_clap = Signal()
    sig_level = Signal(float)
    sig_status = Signal(str)
    sig_user = Signal(str, str)
    sig_reply = Signal(str, str)
    sig_confirm = Signal(str)
    sig_confirm_hide = Signal()
    sig_voice_command = Signal(str, str, object)  # text, language, owner (True/False/None)
    sig_step = Signal(str, object)  # task board: ("start", tool name) / ("done", ok) / ("end", None)
    sig_suggest = Signal(object)
    sig_teach_stop = Signal()
    sig_enroll = Signal(str, object)
    sig_remote_command = Signal(str, str, str)
    sig_hotkey_text = Signal()
    sig_hotkey_talk = Signal()
    sig_stop = Signal()
    sig_notify = Signal(str)
    sig_alert = Signal(str, bool)
    sig_alert_prompt = Signal(str)
    sig_accounts = Signal()
    sig_cloud_status = Signal(str)
    sig_error = Signal(str)
    sig_key_result = Signal(dict)
    sig_files = Signal(str, list)  # who ("user" / "nova"), file paths
    sig_phone_event = Signal(dict)
    sig_telegram = Signal(str)
    sig_interp_open = Signal(str, str)
    sig_interp_close = Signal()
    sig_interp_update = Signal(str, str, str)
    sig_automations_changed = Signal()
    sig_tg_command = Signal(object, str, list)  # telegram chat id, text, attachment paths
    sig_tg_status = Signal(str)
    sig_wa_command = Signal(str, str, list)  # whatsapp number, text, attachment paths
    sig_wa_status = Signal(str)
    sig_relay_command = Signal(str, str, str)  # message id, text, origin ("web" | "phone")
    sig_relay_status = Signal(str)
    sig_live_text = Signal(str, str)  # who ("user" | "nova"), text
    sig_live_state = Signal(str)
    sig_hud = Signal(bool)  # open / close the full-screen HUD
    sig_hud_toggle = Signal()
    sig_face = Signal(str)  # face set-up progress / result
    sig_home_status = Signal(str)
    sig_gesture = Signal(str)
    sig_curtain = Signal(bool)  # raise / lift the face curtain
    sig_hud_widget_toggle = Signal()  # show / hide the small corner panel

    def __init__(self, app: QApplication):
        super().__init__()
        self.app = app
        self.settings = Settings.load()
        set_current(self.settings)
        self.action_log = ActionLog(DB_FILE)
        self.icon = make_icon()
        self.tts = TextToSpeech(self.settings.tts_voices, self.settings.tts_rate)
        self.assistant: Assistant | None = None
        self.voice = None
        self.sync = None
        self._gen = 0
        self._source = "typed"
        self._lang = "en"
        self._remote: tuple[str, str] | None = None  # (phone device id, message id)
        self._tg: int | None = None  # Telegram chat the current request came from
        self._wa: str | None = None  # WhatsApp number the current request came from
        self._relay_id: str | None = None  # website / phone-app request (through Firebase) being handled
        self._confirm_event = threading.Event()
        self._confirm_answer: bool | None = None
        self._confirm_pending = False  # an Allow/Deny card is on screen (thumbs up/down can answer it)

        load_all_agents()
        self._build_ui()
        self._connect()
        self._init_assistant()
        self.window.populate_permissions()
        self._register_hotkeys()
        self._refresh_accounts()
        self._start_sync()
        from nova.core.activity import ActivityTracker
        from nova.voice.voiceid import VoiceID

        self.voice_id = VoiceID(self.settings)
        self.activity = ActivityTracker(enabled=lambda: self.settings.activity_tracking)
        self.activity.start()
        self._suggestion = None
        self._refresh_voice_id()
        self.proactive = ProactiveService(self.settings, self.sig_alert.emit, self.sig_alert_prompt.emit,
                                          suggest=self.sig_suggest.emit)
        self.proactive.start()
        self._start_plugins()
        self._interp_pair: tuple[str, str] | None = None
        self._interp_busy = False
        from nova.agents import interpreter
        from nova.core.automations import AutomationEngine

        interpreter.set_controls(self.sig_interp_open.emit, self.sig_interp_close.emit)
        self.automation_engine = AutomationEngine(self._queue_automation)
        self.automation_engine.start()
        from nova.core.telegram_bot import TelegramBot

        self.tg_bot = TelegramBot(self.settings, self._tg_message, self.sig_tg_status.emit)
        self.tg_bot.start()
        self.window.set_tg_bot_status(self.tg_bot.status_text())
        from nova.core.whatsapp_bot import WhatsAppBot

        self.wa_bot = WhatsAppBot(self.settings, self._wa_message, self.sig_wa_status.emit)
        self.wa_bot.start()
        self.window.set_wa_status(self.wa_bot.status_text(), self.settings)
        from nova.core.relay import Relay

        from nova.core import relay as relay_mod

        self.relay = Relay(self.settings, lambda i, t, o: self.sig_relay_command.emit(i, t, o), self.sig_relay_status.emit)
        relay_mod.ACTIVE = self.relay
        self.relay.start()
        self.window.set_relay_status(self.relay.status_text(), self.relay.linked)
        self._start_jarvis()
        self._link_nonce: str | None = None
        from nova.agents import demos
        from nova.sync import dashboard

        demos.set_notifier(lambda m: self.sig_alert.emit(m, False))
        dashboard.set_command_handler(self._dashboard_command)
        from collections import deque

        from nova.sync import devapi

        self._history: deque = deque(maxlen=200)  # recent conversation (dashboard handoff, developer API)
        self.sig_user.connect(lambda t, s: self._history.append({"who": "user", "text": t, "source": s, "at": time.time()}))
        self.sig_reply.connect(lambda t, s: self._history.append({"who": "nova", "text": t, "source": s, "at": time.time()}))
        dashboard.set_history_provider(lambda n: list(self._history)[-n:])
        devapi.configure(
            lambda: self.settings.dev_api_enabled,
            command=self._api_command,
            speak=lambda t: self._background(self.tts.speak, t, "en"),
            notify=lambda t: self.sig_notify.emit(t[:250]),
            history=lambda n: list(self._history)[-n:],
            status=lambda: {"assistant": self.settings.assistant_name, "busy": self._busy(),
                            "provider": self.settings.provider, "ready": self.assistant is not None},
        )
        w = self.window
        w.voice_preview.connect(lambda v: self._background(self._preview_voice, v))
        w.family_add.connect(lambda n, k: self.enroll_voice(member=(n, k)))
        w.family_remove.connect(self._family_remove)
        w.dev_key_new.connect(self._new_dev_key)
        w.web_code.connect(self._show_web_code)
        w.skill_install.connect(self._skill_install)
        w.skill_import.connect(self._skill_import)
        w.skill_export.connect(self._skill_export)
        w.plugin_add.connect(self._plugin_add)
        w.set_family(self.voice_id.members())
        w.set_dev_key(devapi.current_key() or "")
        self._refresh_usage()
        threading.Thread(target=self._start_voice, name="voice-init", daemon=True).start()
        self._apply_glass()

    # -------------------------------------------------------------------- setup

    def _build_ui(self) -> None:
        particles.enabled = self.settings.particles
        self.clap_burst = ClapBurst()
        self.orb = OrbOverlay(speaking_level=lambda: self.tts.level)
        self.quick = QuickInput()
        self.confirm_card = ConfirmCard()
        self.interp_panel = InterpreterPanel()
        self.task_board = TaskBoard()
        self.suggestion_card = SuggestionCard()
        self.window = MainWindow(self.settings, self.action_log, self.icon)
        self.orb.mirror(self.window.home.orb)
        self.window.theme_toggled.connect(self.toggle_theme)
        self._glass_applied = False
        self.window.set_autostart_checked(autostart.is_enabled())

        self.tray = QSystemTrayIcon(self.icon)
        self.tray.setToolTip("Nova - say \"Hey Nova\"")
        menu = QMenu()
        for text, slot in [
            ("Open Nova", self.show_window),
            ("Type a command", self.quick.open),
            ("Talk", self.talk),
            ("Stop", self.stop),
            ("Undo last action", self.undo),
            ("Open web dashboard", self.open_dashboard),
            ("Set up Voice ID", self.enroll_voice),
            ("Live conversation", lambda: self.start_live()),
            (f"HUD full screen ({self.settings.hotkey_hud})", lambda: self.sig_hud_toggle.emit()),
            ("Set up my face", lambda: self._face_setup()),
        ]:
            menu.addAction(text, slot)
        self.widget_action = QAction(f"Status widget ({self.settings.hotkey_hud_widget})", menu, checkable=True)
        self.widget_action.setChecked(self.settings.hud_widget)
        self.widget_action.toggled.connect(lambda on: self._set_hud_widget(on) if hasattr(self, "hud_widget") else None)
        menu.addAction(self.widget_action)
        self.pause_action = QAction("Pause listening", menu, checkable=True)
        self.pause_action.toggled.connect(self._toggle_pause)
        menu.addAction(self.pause_action)
        menu.addSeparator()
        menu.addAction("Sign out", lambda: self.sign_out())
        menu.addAction("Quit Nova", lambda: self.quit())
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda r: r == QSystemTrayIcon.ActivationReason.Trigger and self.show_window()
        )
        self.tray.show()
        self._menu = menu

    def _connect(self) -> None:
        w = self.window
        self.sig_orb.connect(self._set_orb)
        self.sig_clap.connect(self._clap)
        self.sig_level.connect(self.orb.set_level)
        self.sig_status.connect(self._set_status)
        self.sig_user.connect(lambda t, s: w.add_message("user", t, s))
        self.sig_reply.connect(self._show_reply)
        self.sig_confirm.connect(self._show_confirm)
        self.sig_confirm_hide.connect(self.confirm_card.hide)
        self.sig_voice_command.connect(lambda t, l, who: self.submit(t, "voice", l, speaker=who))
        self.sig_step.connect(self._task_step)
        self.sig_suggest.connect(self._show_suggestion)
        self.suggestion_card.answered.connect(self._suggestion_answered)
        self.sig_teach_stop.connect(self._finish_teaching)
        self.sig_enroll.connect(self._enroll_ui)
        self.sig_remote_command.connect(self._remote_command)
        self.sig_hotkey_text.connect(self.quick.open)
        self.sig_hotkey_talk.connect(self.talk)
        self.sig_stop.connect(self.stop)
        self.sig_notify.connect(lambda m: self.tray.showMessage("Nova", m, self.icon, 5000))
        self.sig_alert.connect(self._alert)
        self.sig_alert_prompt.connect(lambda p: self.submit(p, "alert", echo=False))
        self.sig_accounts.connect(self._refresh_accounts)
        self.sig_cloud_status.connect(self._cloud_status)
        self.sig_error.connect(lambda m: QMessageBox.warning(self.window, "Nova", m))

        self.orb.clicked.connect(self.stop)
        self.quick.submitted.connect(lambda t: self.submit(t, "typed"))
        self.confirm_card.answered.connect(self._on_confirm_click)
        w.send_text.connect(lambda t: self.submit(t, "typed"))
        w.send_message.connect(lambda t, files: self.submit(t, "typed", attachments=files))
        self.sig_files.connect(w.add_files)
        w.mic_clicked.connect(self.talk)
        w.stop_clicked.connect(self.stop)
        w.undo_clicked.connect(self.undo)
        w.settings_saved.connect(self._save_settings)
        w.api_key_added.connect(self._add_key)
        w.api_key_removed.connect(self._remove_key)
        w.api_key_promoted.connect(self._promote_key)
        self.sig_key_result.connect(self._key_added)
        w.google_import.connect(self._google_import)
        w.google_connect.connect(lambda: self._background(self._google_link))
        w.google_disconnect.connect(self._google_unlink)
        w.ms_connect.connect(lambda cid: self._background(self._ms_link, cid))
        w.ms_disconnect.connect(self._ms_unlink)
        w.cloud_sign_in.connect(lambda u, e, p: self._background(self._cloud_auth, u, e, "", p, False))
        w.cloud_register.connect(lambda u, e, n, p: self._background(self._cloud_auth, u, e, n, p, True))
        w.cloud_sign_out.connect(self._cloud_sign_out)
        w.cloud_google.connect(lambda u, cid: self._background(self._cloud_google, u, cid))
        w.cloud_google_id_changed.connect(self._set_google_client_id)
        w.telegram_send_code.connect(lambda i, h, ph: self._background(self._telegram_send_code, i, h, ph))
        w.telegram_verify.connect(lambda c, pw: self._background(self._telegram_verify, c, pw))
        w.telegram_disconnect.connect(self._telegram_disconnect)
        w.plugins_saved.connect(self._save_plugins)
        w.voice_setup.connect(self.enroll_voice)
        w.voice_reset.connect(lambda: (self.voice_id.reset(), self._refresh_voice_id()))
        self.sig_phone_event.connect(self._phone_event)
        self.sig_interp_open.connect(self._interpreter_on)
        self.sig_interp_close.connect(self._interpreter_off)
        self.sig_interp_update.connect(self.interp_panel.update_text)
        self.interp_panel.stop_clicked.connect(self._interpreter_off)
        self.sig_automations_changed.connect(w.refresh_automations)
        w.automation_toggled.connect(self._automation_toggled)
        w.automation_deleted.connect(self._automation_deleted)
        w.automation_run.connect(self._automation_run_now)
        self.sig_telegram.connect(w.set_telegram_status)
        self.sig_tg_status.connect(w.set_tg_bot_status)
        self.sig_tg_command.connect(lambda chat, t, files: self.submit(t, "telegram", telegram=chat,
                                                                       attachments=files or None))
        w.tg_bot_connect.connect(lambda token: self._background(self._tg_bot_connect, token))
        w.tg_bot_disconnect.connect(self._tg_bot_disconnect)
        self.sig_wa_status.connect(lambda t: w.set_wa_status(t, self.settings))
        self.sig_wa_command.connect(lambda wa, t, files: self.submit(t, "whatsapp", whatsapp=wa,
                                                                     attachments=files or None))
        w.wa_connect.connect(lambda values: self._background(self._wa_connect, values))
        w.home_connect.connect(lambda values: self._background(self._home_connect, values))
        w.wa_disconnect.connect(self._wa_disconnect)
        self.sig_relay_status.connect(lambda t: w.set_relay_status(t, self.relay.linked))
        self.sig_live_text.connect(lambda who, t: w.add_message(who, t, "live"))
        self.sig_live_state.connect(self._live_state)
        self.sig_relay_command.connect(lambda i, t, o: self.submit(t, "phone" if o == "phone" else "web", relay=i))
        w.relay_link.connect(self._relay_link)
        w.relay_unlink.connect(self._relay_unlink)

        self.app.clipboard().dataChanged.connect(self._clipboard_changed)

    def _init_assistant(self) -> None:
        from nova.core import aikeys

        chain = aikeys.entries(self.settings)
        self.window.set_ai_keys(self._key_rows(chain))
        if self.settings.provider == "offline":
            self.assistant = Assistant(self.settings, self.action_log, "local", self._confirm, self._on_event)
            return
        if not chain:
            self.assistant = None
            self.window.show_tab(MainWindow.TAB_SETTINGS)
            self.window.add_message(
                "nova", "Welcome! Paste an API key from any AI company (OpenAI, Claude, Gemini, Groq, NVIDIA, "
                        "OpenRouter, Grok, DeepSeek, Mistral...) in Settings > AI keys to get started.")
            return
        if self.settings.provider != chain[0]["provider"]:
            self.settings.provider = chain[0]["provider"]
            self.settings.save()
        self.assistant = Assistant(self.settings, self.action_log, chain[0]["key"], self._confirm, self._on_event,
                                   chain=chain)

    @staticmethod
    def _key_rows(chain: list[dict]) -> list[dict]:
        from nova.core import aikeys

        return [{"provider": e["provider"], "name": aikeys.SPECS[e["provider"]].name, "model": e["model"],
                 "masked": aikeys.mask(e["key"])} for e in chain]

    def _register_hotkeys(self) -> None:
        from nova.core.hotkeys import Hotkeys

        self.hotkeys = Hotkeys([(hotkey, signal.emit) for hotkey, signal in [
            (self.settings.hotkey_text, self.sig_hotkey_text),
            (self.settings.hotkey_talk, self.sig_hotkey_talk),
            (self.settings.hotkey_stop, self.sig_stop),
            (self.settings.hotkey_teach_stop, self.sig_teach_stop),
            (self.settings.hotkey_hud, self.sig_hud_toggle),
            (self.settings.hotkey_hud_widget, self.sig_hud_widget_toggle),
        ]])
        failed = self.hotkeys.start()
        if failed:
            self.sig_notify.emit("Another program already uses " + ", ".join(failed) + ", so that Nova hotkey is off.")
        from nova.core import storage

        self.window.show_hotkeys(self.hotkeys.moved)
        for old, new in self.hotkeys.moved.items():
            if storage.get_kv("hotkey_moved_" + old) != new:  # say it once, not at every start
                storage.set_kv("hotkey_moved_" + old, new)
                self.sig_notify.emit(f"Another program already uses {old}, so Nova uses {new} instead.")

    def _start_voice(self) -> None:
        from nova.voice.engine import VoiceEngine
        from nova.voice.models import ensure_vosk_model

        model_path = None
        if self.settings.wake_word_enabled:
            try:
                model_path = ensure_vosk_model()
            except Exception as e:
                log.warning("Wake-word model unavailable: %s", e)
                self.sig_notify.emit("Couldn't download the wake-word model. Use the Talk hotkey for now.")
        try:
            self.voice = VoiceEngine(
                self.settings,
                on_command=lambda t, l, owner=None: self.sig_voice_command.emit(t, l, owner),
                on_stop=self.sig_stop.emit,
                on_state=self._on_voice_state,
                on_level=self.sig_level.emit,
                is_busy=self._busy,
                is_speaking=lambda: self.tts.speaking,
                voice_id=self.voice_id,
                on_clap=self.sig_clap.emit,
            )
            self.voice.start(model_path)
            if model_path:
                self.sig_notify.emit("Nova is ready. Say \"Hey Nova\".")
        except Exception as e:
            log.exception("Voice engine failed to start")
            self.voice = None
            self.sig_notify.emit(f"Microphone unavailable ({e}). Typing still works.")

    def _start_sync(self) -> None:
        from nova.sync import client as sync_client
        from nova.sync import host

        phone_url = ""
        if self.settings.host_sync_server:
            host.configure_google(self.settings.google_signin_client_id)
            if host.start():
                phone_url = f"http://{host.lan_ip()}:{host.PORT}"
        self.window.set_cloud_status("", phone_url or self.settings.sync_server_url)
        self.sync = sync_client.SyncClient(
            self.settings,
            on_command=lambda t, f, i: self.sig_remote_command.emit(t, f, i),
            on_status=self.sig_cloud_status.emit,
            on_audio=lambda b, ext, f, i, wake=False: self._background(self._remote_audio, b, ext, f, i, wake),
            on_phone_event=self.sig_phone_event.emit,
        )
        from nova.agents import phone

        phone.set_client(self.sync)
        if sync_client.is_signed_in(self.settings):
            self.sync.start()
        else:
            self._cloud_status("not signed in")

    # ------------------------------------------------------------------ actions

    def show_window(self) -> None:
        self.window.show_tab(self.window.tabs.currentIndex())
        self._apply_glass()

    # ------------------------------------------------------------------ theme

    def _dark(self) -> bool:
        return theme.resolve(self.settings.theme) == "dark"

    def _apply_glass(self) -> None:
        """Acrylic blur behind the main window and pop-ups (Windows 11); falls back to solid colours."""
        dark = self._dark()
        ok = glass.apply_glass(self.window, dark)
        for popup in (self.quick, self.confirm_card, self.suggestion_card, self.task_board, self.interp_panel):
            glass.apply_glass(popup, dark, rounded=True)
        if ok != self._glass_applied or not self._glass_applied:
            self._glass_applied = ok
            self.app.setStyleSheet(theme.stylesheet(self.settings.theme, glass=ok))

    def toggle_theme(self) -> None:
        order = ["dark", "light"]
        current = theme.resolve(self.settings.theme)
        self.settings.theme = order[(order.index(current) + 1) % 2]
        self.settings.save()
        self.app.setStyleSheet(theme.stylesheet(self.settings.theme, glass=self._glass_applied))
        self._glass_applied = False
        self._apply_glass()

    def talk(self) -> None:
        if self.voice is None:
            self.sig_notify.emit("The microphone isn't ready yet.")
            return
        self.stop(silent=True)
        self.voice.push_to_talk()

    def stop(self, silent: bool = False) -> None:
        from nova.agents import demos

        demos.stop_replay()
        """Kill switch: cancel the model, any tool chain, confirmation and speech."""
        if getattr(self, "live", None) is not None and self.live.running:
            self.live.stop()
        was_busy = bool(self.assistant and self.assistant.busy)
        self._gen += 1
        if self.assistant:
            self.assistant.cancel()
        self.tts.stop()
        self._confirm_answer = False
        self._confirm_event.set()
        self.confirm_card.hide()
        self._set_orb("hidden")
        self._set_status("")
        if not silent and was_busy:
            self.window.add_message("nova", "Stopped.")

    def undo(self) -> None:
        message = self.action_log.undo_last()
        self.window.add_message("nova", message)
        self.window.refresh_activity()
        self.sig_notify.emit(message)

    def submit(self, text: str, source: str, lang: str = "en", echo: bool = True,
               remote: tuple[str, str] | None = None, guest: bool = False, speaker: dict | None = None,
               attachments: list[str] | None = None, telegram: int | None = None,
               whatsapp: str | None = None, relay: str | None = None) -> None:
        if self.assistant is None:
            if relay is not None:
                self.relay.reply(relay, "Nova on the PC isn't set up yet (no AI key).")
                return
            if telegram is not None:
                self.tg_bot.send(telegram, "Nova on the PC isn't set up yet (no AI key).")
                return
            if whatsapp is not None:
                self.wa_bot.send(whatsapp, "Nova on the PC isn't set up yet (no AI key).")
                return
            if remote and self.sync:
                self.sync.send_result(remote[0], remote[1], "Nova on the PC isn't set up yet (no AI key).")
                return
            message = "I need an AI key before I can answer. Please add one in Settings."
            self.window.show_tab(MainWindow.TAB_SETTINGS)
            self.window.add_message("nova", message)
            if self.settings.tts_enabled:
                self._background(self.tts.speak, message, "en")  # say it, don't fail silently
            return
        if FACE_WORDS.match(text.strip().lower()) and not (remote or telegram or whatsapp or relay):
            self.window.add_message("user", text)
            self._face_setup()
            return
        hud = HUD_WORDS.match(text.strip().lower())
        if hud and not (remote or telegram or whatsapp or relay):
            self.sig_hud.emit(hud.group(1) not in ("close", "hide", "exit"))
            return
        if LIVE_WORDS.match(text.strip().lower()) and not (remote or telegram or whatsapp or relay):
            self.start_live()
            return
        self.stop(silent=True)
        self._gen += 1
        gen = self._gen
        self._source, self._lang, self._remote, self._tg, self._wa = source, lang, remote, telegram, whatsapp
        self._relay_id = relay
        self._relay_agents: list[str] = []
        if echo:
            kind = (speaker or {}).get("kind")
            tag = "  (guest voice)" if guest or kind == "guest" else \
                f"  ({speaker['name']})" if kind in ("adult", "kid") and speaker.get("name") else ""
            if text or not attachments:
                self.sig_user.emit(text + tag, source)
            if attachments:
                self.sig_files.emit("user", list(attachments))
        self.sig_step.emit("reset", None)
        threading.Thread(target=self._work, args=(gen, text, source, lang, remote, guest, speaker, attachments,
                                                 telegram, whatsapp, relay), daemon=True).start()

    def finish_google_login(self, id_token: str) -> None:
        """After the desktop Google login, also sign this PC in to Nova Sync (phone link, web page)."""
        from nova.sync import client as sync_client

        if sync_client.is_signed_in(self.settings):
            return

        def work():
            for _ in range(20):  # the in-app sync server may still be starting
                try:
                    who = sync_client.sign_in_google(self.settings, id_token)
                    self.sig_cloud_status.emit(f"signed in as {who}")
                    self.sync.start()
                    return
                except sync_client.SyncError as e:
                    last = str(e)
                    time.sleep(1.5)
            log.warning("Nova Sync sign-in with Google failed: %s", last)

        threading.Thread(target=work, daemon=True).start()

    def sign_out(self) -> None:
        """Back to the login screen."""
        from nova.sync import client as sync_client

        if self.sync:
            self.sync.stop()
        try:
            sync_client.sign_out(self.settings)
        except Exception:
            pass
        self.settings.login_email = ""
        self.settings.save()
        self.quit(code=RESTART_CODE)

    def quit(self, code: int = 0) -> None:
        from nova.core import mcp_host

        self.stop(silent=True)
        self.hotkeys.stop()
        self.proactive.stop()
        self.automation_engine.stop()
        self.tg_bot.stop()
        self.wa_bot.stop()
        self.relay.stop()
        self.activity.stop()
        mcp_host.stop_all()
        if self.sync:
            self.sync.stop()
        if self.voice:
            self.voice.shutdown()
        self.tray.hide()
        self.app.exit(code)

    # ----------------------------------------------------------- worker thread

    def _work(self, gen: int, text: str, source: str, lang: str, remote, guest: bool = False,
              speaker: dict | None = None, attachments: list[str] | None = None,
              telegram: int | None = None, whatsapp: str | None = None, relay: str | None = None) -> None:
        if source in SPOKEN_SOURCES:
            self.sig_orb.emit("thinking")
        if attachments:
            self.sig_status.emit(f"Reading {len(attachments)} file(s)...")
        reply = self.assistant.handle(text, source, guest=guest, speaker=speaker, attachments=attachments)
        self.sig_step.emit("end", None)
        if remote and self.sync:
            self.sync.send_result(remote[0], remote[1], reply or "Stopped.")
        if telegram is not None:
            self.tg_bot.send(telegram, reply or "Stopped.")
        if whatsapp is not None:
            self.wa_bot.send(whatsapp, reply or "Stopped.")
        if relay is not None:
            self.relay.reply(relay, reply or "Stopped.", list(getattr(self, "_relay_agents", [])))
        if gen != self._gen:
            return  # superseded or stopped
        if not reply:
            self.sig_orb.emit("hidden")
            self.sig_status.emit("")
            return
        self.sig_reply.emit(reply, source)
        speak = (source == "voice" and self.settings.tts_enabled) or \
                (source == "typed" and self.settings.tts_enabled and self.settings.speak_typed_replies) or \
                (source == "alert" and self.proactive_voice_ok())
        if speak:
            self._warn_if_muted()
            self.sig_orb.emit("speaking")
            self.tts.speak(spoken_version(reply), lang)
        if gen == self._gen:
            self.sig_orb.emit("hidden")

    # ------------------------------------------------------- phase 5 features

    def _task_step(self, kind: str, data) -> None:
        if not self.settings.task_board:
            return
        if kind == "reset":
            self.task_board.reset()
        elif kind == "start":
            self.task_board.step_started(data)
        elif kind == "done":
            self.task_board.step_finished(bool(data))
        elif kind == "end":
            self.task_board.finished()

    def _show_suggestion(self, suggestion) -> None:
        self._suggestion = suggestion
        self.suggestion_card.ask(suggestion.text)
        glass.fade_in(self.suggestion_card)
        self.tray.showMessage("Nova", suggestion.text, self.icon, 8000)

    def _suggestion_answered(self, accepted: bool) -> None:
        from nova.core import learning

        s, self._suggestion = self._suggestion, None
        if s is None:
            return
        if accepted:
            msg = learning.accept(s)
            self.window.add_message("nova", msg)
            self.window.refresh_automations()
        else:
            learning.dismiss(s.key)
            self.window.add_message("nova", "Okay, I won't suggest that again.")

    def _finish_teaching(self) -> None:
        from nova.agents import demos

        if demos._recorder is not None:
            self.window.add_message("nova", demos.finish_recording())

    def open_dashboard(self) -> None:
        import webbrowser

        from nova.sync import host

        webbrowser.open(f"http://localhost:{host.PORT}/dashboard")

    def _api_command(self, text: str, speak: bool = False) -> str:
        """Developer API: run a request like a typed one (server thread)."""
        reply = self._dashboard_command(text, tag="  (API)")
        if speak and reply and self.settings.tts_enabled:
            self.tts.speak(reply)
        return reply

    def _preview_voice(self, voice: str) -> None:
        from nova.voice.tts import TextToSpeech

        sample = {"hi": "नमस्ते, मैं आपकी सहायक हूँ।", "mr": "नमस्कार, मी तुमची सहाय्यक आहे."}.get(voice[:2],
                  f"Hi, I'm {self.settings.assistant_name}. This is how I sound.")
        lang = voice[:2] if voice[:2] in ("hi", "mr") else "en"
        TextToSpeech({"en": voice, "hi": voice, "mr": voice}, self.settings.tts_rate).speak(sample, lang)

    def _family_remove(self, member_id: str) -> None:
        self.voice_id.remove_member(member_id)
        self.window.set_family(self.voice_id.members())
        self._refresh_voice_id()

    def _show_web_code(self) -> None:
        """One-time code + QR so the web page can be opened on the phone without a password."""
        import io

        import qrcode
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import QMessageBox

        from nova.sync import client as sync_client
        from nova.sync import dashboard, host

        if not sync_client.is_signed_in(self.settings):
            self.sig_error.emit("Sign this PC in first (it happens automatically after the Google login).")
            return
        code = dashboard.new_login_code()
        url = f"http://{host.lan_ip()}:{host.PORT}/dashboard#code={code}"
        buf = io.BytesIO()
        qrcode.make(url).save(buf, format="PNG")
        pix = QPixmap()
        pix.loadFromData(buf.getvalue())
        box = QMessageBox(self.window)
        box.setWindowTitle("Sign in to Nova's web page")
        box.setIconPixmap(pix.scaled(220, 220))
        box.setText(f"Scan with your phone's camera, or open <b>http://{host.lan_ip()}:{host.PORT}/dashboard</b> "
                    f"and enter<br><br><span style='font-size:28px;letter-spacing:6px'><b>{code}</b></span><br><br>"
                    "Valid for 5 minutes, one use.")
        box.show()
        self._web_code_box = box

    def _new_dev_key(self) -> None:
        from nova.sync import devapi

        self.window.set_dev_key(devapi.new_key())
        self.window.add_message("nova", "New developer API key created (Settings → Developer API key → Copy). "
                                        "Turn on the Developer API and save settings to use it.")

    def _skill_install(self, name: str) -> None:
        from nova.agents import skills

        try:
            msg = skills.install_from_catalog(name)
        except KeyError:
            msg = f"There's no skill called {name}."
        self.window.add_message("nova", msg)
        self.window.refresh_automations()

    def _skill_import(self, path: str) -> None:
        from nova.agents import skills

        try:
            bundle = skills.read_skill(path)
        except Exception as e:
            self.sig_error.emit(f"Couldn't read that skill: {e}")
            return
        what = "\n".join([f"• {a['name']}: {a['instruction']}" for a in bundle.get("automations", [])]
                         + [f"• taught task: {d['name']}" for d in bundle.get("demos", [])])
        from PySide6.QtWidgets import QMessageBox

        ok = QMessageBox.question(self.window, "Install skill",
                                  f"Install “{bundle.get('name', 'skill')}”? Only install skills from people you trust.\n\n{what}")
        if ok == QMessageBox.StandardButton.Yes:
            self.window.add_message("nova", skills.install(bundle, enabled=False))
            self.window.refresh_automations()

    def _skill_export(self, path: str) -> None:
        from nova.agents import skills

        b = skills.export_skill(path, name=f"{self.settings.user_name or 'My'} skills".strip())
        self.window.add_message("nova", f"Exported {len(b['automations'])} automation(s) and {len(b['demos'])} "
                                        f"taught task(s) to {path}.")

    def _refresh_usage(self) -> None:
        from nova.core import usage

        try:
            s = usage.summary(self.settings)
        except Exception:
            return
        calls = sum(m["calls"] for m in s["models"])
        self.window.set_usage_text(f"This month: about ₹{s['cost_inr']:.2f} · {calls} AI calls"
                                   + (" · over the cap, using the cheap model" if s["over_cap"] else ""))

    def _dashboard_command(self, text: str, tag: str = "  (web)") -> str:
        """Called from the web dashboard (server thread). Waits for Nova to be free."""
        import time as _time

        if self.assistant is None:
            return "Nova on the PC has no AI key yet."
        deadline = _time.monotonic() + 60
        while self._busy() and _time.monotonic() < deadline:
            _time.sleep(0.5)
        self.sig_user.emit(text + tag, "typed")
        reply = self.assistant.handle(text, "typed") or "Stopped."
        self.sig_reply.emit(reply, "web")
        return reply

    def enroll_voice(self, member: tuple[str, str] | None = None) -> None:
        """member=(name, adult|kid) enrolls a family member instead of the owner."""
        from nova.ui.voiceenroll import VoiceEnrollDialog

        if self.voice is None:
            self.sig_notify.emit("The microphone isn't ready yet.")
            return
        self._enroll_dialog = VoiceEnrollDialog(self.window)
        if member:
            self._enroll_dialog.setWindowTitle(f"Set up {member[0]}'s voice")
        self._enroll_dialog.start_requested.connect(lambda: self._background(self._enroll_worker, member))
        self._enroll_dialog.show()

    def _enroll_worker(self, member: tuple[str, str] | None = None) -> None:
        from nova.voice.voiceid import ENROLL_SENTENCES

        clips = []
        try:
            self.sig_enroll.emit("status", "Getting ready (first time downloads a 27 MB voice model)…")
            self.voice_id._load()
            for i in range(len(ENROLL_SENTENCES)):
                self.sig_enroll.emit("sentence", i)
                audio = self.voice.record_sample()
                if audio is not None and len(audio) > 16000:
                    clips.append(audio)
            if member:
                consistency = self.voice_id.enroll_member(member[0], member[1], clips)
                self.settings.voice_id_enabled = True
                self.settings.save()
                kids = " in kids mode" if member[1] == "kid" else ""
                self.sig_enroll.emit("done", f"Done! Nova now knows {member[0]}'s voice{kids} "
                                             f"(match quality {consistency:.0%}).")
                return
            consistency = self.voice_id.enroll(clips)
            self.settings.voice_id_enabled = True
            self.settings.save()
            self.sig_enroll.emit("done", f"Done! Nova now knows your voice (match quality {consistency:.0%}). "
                                         "Other voices will get guest mode.")
        except Exception as e:
            log.exception("voice enrollment failed")
            self.sig_enroll.emit("done", f"Couldn't finish: {e}")

    def _enroll_ui(self, kind: str, data) -> None:
        dlg = getattr(self, "_enroll_dialog", None)
        if dlg is None:
            return
        if kind == "sentence":
            dlg.show_sentence(int(data))
        else:
            dlg.show_status(str(data), done=kind == "done")
            if kind == "done":
                self._refresh_voice_id()
                self.window.set_family(self.voice_id.members())

    def _refresh_voice_id(self) -> None:
        text = ("Voice ID: on (your voice is set up)" if self.voice_id.active else
                "Voice ID: set up — turned off in Settings" if self.voice_id.enrolled else
                "Voice ID: not set up")
        self.window.set_voice_id_status(text)

    def _warn_if_muted(self) -> None:
        """Nova talking into a muted PC looks like she's broken - say so on screen."""
        try:
            from nova.agents.system import _endpoint_volume

            vol = _endpoint_volume()
            if vol.GetMute() or vol.GetMasterVolumeLevelScalar() < 0.05:
                self.sig_notify.emit("Your PC sound is muted, so you can't hear Nova. "
                                     "Unmute it, or say \"Nova, unmute\".")
        except Exception:
            pass  # no audio device info: just try to speak

    def proactive_voice_ok(self) -> bool:
        from nova.core.proactive import in_quiet_hours

        return self.settings.proactive_voice and not in_quiet_hours(self.settings.quiet_hours)

    def _on_event(self, kind: str, data) -> None:
        if kind == "tool" and self._relay_id is not None:
            from nova.ui.taskboard import step_label

            agent = str(data.get("agent", "")).replace("_", " ").title()
            if agent and agent not in self._relay_agents:
                self._relay_agents.append(agent)
            self.relay.progress(self._relay_id, step_label(data["name"]) + "…")
        if kind == "thinking":
            self.sig_status.emit("Thinking...")
        elif kind == "tool":
            self.sig_status.emit(f"{data['agent'].title()} agent: {data['name'].replace('_', ' ')}...")
            self.sig_step.emit("start", data["name"])
        elif kind == "tool_done":
            self.sig_step.emit("done", data["ok"])
        elif kind == "offline":
            self.sig_status.emit("No internet - using the offline model...")
        elif kind == "research":
            self.sig_status.emit(f"Deep Research: {data}")
            if self._relay_id is not None:
                self.relay.progress(self._relay_id, f"Deep Research: {data}")
        elif kind == "file":
            self.sig_files.emit("nova", [data["path"]])
            if self._tg is not None:
                self.tg_bot.send_file(self._tg, data["path"])
            if self._wa is not None:
                self.wa_bot.send_file(self._wa, data["path"])
        elif kind == "provider_switch":
            from nova.core import aikeys

            self.sig_status.emit(f"{aikeys.SPECS[data['from']].name} isn't working - switching to "
                                 f"{aikeys.SPECS[data['to']].name}...")
        elif kind == "computer":
            self.sig_status.emit(f"Controlling the PC: {data.replace('_', ' ')}...  (Ctrl+Alt+X to stop)")
            self.sig_orb.emit("controlling")

    def _confirm(self, question: str) -> bool:
        """Called from the worker thread when a tool needs permission."""
        if self._remote and self.sync:
            # Command came from the phone: ask there, where the user is
            return self.sync.ask_phone(self._remote[0], question)
        if self._tg is not None:
            return self.tg_bot.ask(self._tg, question)
        if self._wa is not None:
            return self.wa_bot.ask(self._wa, question)
        if self._relay_id is not None:
            return self.relay.ask(self._relay_id, question)
        self._confirm_event.clear()
        self._confirm_answer = None
        self.sig_confirm.emit(question)
        if self._source == "voice" and self.voice is not None:
            threading.Thread(target=self._voice_confirm, args=(question,), daemon=True).start()
        self._confirm_pending = True
        try:
            self._confirm_event.wait(90)
        finally:
            self._confirm_pending = False
        self.sig_confirm_hide.emit()
        self.sig_orb.emit("thinking" if self._source in SPOKEN_SOURCES else "hidden")
        return bool(self._confirm_answer)

    def _voice_confirm(self, question: str) -> None:
        if self.settings.tts_enabled:
            self.tts.speak(question, self._lang)
        if self._confirm_event.is_set():
            return
        answer = self.voice.ask()
        if answer is not None and not self._confirm_event.is_set():
            self._confirm_answer = answer
            self._confirm_event.set()

    def _on_confirm_click(self, ok: bool) -> None:
        self._confirm_answer = ok
        self._confirm_event.set()

    def _on_voice_state(self, state: str) -> None:
        if state in ("listening", "transcribing"):
            self.sig_orb.emit("listening" if state == "listening" else "thinking")
            self.sig_status.emit(STATUS_TEXT[state])
        elif not self._busy():
            self.sig_orb.emit("hidden")
            self.sig_status.emit("")

    def _busy(self) -> bool:
        return bool(self.assistant and self.assistant.busy) or self.tts.speaking or self._interp_busy

    # ------------------------------------------------------------ alerts/phone

    def _alert(self, text: str, speak: bool) -> None:
        self.window.add_message("nova", "🔔 " + text)
        self.tray.showMessage("Nova", text, self.icon, 10000)
        if speak and not self._busy():
            def run():
                self.sig_orb.emit("speaking")
                self.tts.speak(text, "hi" if any("ऀ" <= c <= "ॿ" for c in text) else "en")
                self.sig_orb.emit("hidden")
            threading.Thread(target=run, daemon=True).start()

    def _remote_command(self, text: str, from_device: str, message_id: str) -> None:
        self.submit(text, "phone", remote=(from_device, message_id))

    def _remote_audio(self, audio_b64: str, ext: str, from_device: str, message_id: str,
                      wake: bool | str = False) -> None:
        """Voice message from the phone. With wake=True (hands-free mode) it only counts if it starts
        with "Hey Nova"; anything else is ignored."""
        import base64
        import os
        import tempfile

        from nova.voice.stt import decode_file, shared

        stt = shared(self.settings.stt_model, self.settings.stt_language)
        fd, path = tempfile.mkstemp(suffix="." + "".join(c for c in ext if c.isalnum())[:5])
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(base64.b64decode(audio_b64))
            text, _lang = stt.transcribe(decode_file(path))
        except Exception as e:
            log.exception("phone audio transcription failed")
            self.sync.send_result(from_device, message_id, f"Sorry, I couldn't process that audio ({e}).")
            return
        finally:
            os.unlink(path)
        from nova.voice.engine import _strip_wake, split_wake

        names = {self.settings.assistant_name.lower(), "nova"}
        if wake:
            rest = split_wake(text, names, max_lead=3 if wake == "kws" else 0)
            if rest is None:  # not addressed to Nova: tell the phone to keep listening
                self.sync.send({"type": "event", "subtype": "wake_ignored", "to": from_device, "id": message_id})
                return
            if not rest:  # just "Hey Nova": the phone records the actual command next
                self.sync.send({"type": "event", "subtype": "wake_heard", "to": from_device, "id": message_id})
                return
            text = rest
        else:
            text = _strip_wake(text, names)
        if not text:
            self.sync.send_result(from_device, message_id, "I didn't catch that. Please try again.")
            return
        self.sync.send_transcript(from_device, message_id, text)
        self.sig_remote_command.emit(text, from_device, message_id)

    def _phone_event(self, msg: dict) -> None:
        from nova.agents import phone

        kind = msg.get("subtype")
        if kind == "notification":
            phone.record_notification(msg.get("app", ""), msg.get("title", ""), msg.get("text", ""))
            self.automation_engine.phone_notification(msg.get("app", ""), msg.get("title", ""), msg.get("text", ""))
            if self.settings.phone_notification_toasts:
                self.tray.showMessage(f"📱 {msg.get('app', 'Phone')}: {msg.get('title', '')}",
                                      msg.get("text", "")[:200], self.icon, 6000)
        elif kind == "file" and msg.get("file_id"):
            def fetch():
                try:
                    path = phone.receive_file(msg["file_id"])
                    self.sig_alert.emit(f"Received {msg.get('name', 'a file')} from your phone. Saved to {path}",
                                        False)
                except Exception as e:
                    log.exception("phone file download failed")
                    self.sig_notify.emit(f"Couldn't download the file from your phone: {e}")
            self._background(fetch)

    # -------------------------------------------------------------- automations

    def _queue_automation(self, automation: dict, reason: str) -> None:
        """Called by the engine thread; runs when Nova is free so it never interrupts the user."""
        self._background(self._run_automation, automation, reason)

    def _run_automation(self, automation: dict, reason: str) -> None:
        import time as _time

        from nova.agents.automations import mark_run

        if self.assistant is None:
            mark_run(automation["id"], "skipped: no AI model set up")
            return
        deadline = _time.monotonic() + 300
        while self._busy() and _time.monotonic() < deadline:
            _time.sleep(1)
        prompt = f"Automation '{automation['name']}' ({reason}).\n{automation['instruction']}"
        reply = self.assistant.handle(prompt, "automation") or "Stopped."
        mark_run(automation["id"], reply)
        speak = bool(automation["speak"]) and self.proactive_voice_ok()
        if automation.get("deliver") == "telegram":
            if self.tg_bot.send_owner(f"⚙ {automation['name']}\n{reply}"):
                speak = False
            else:
                reply += "  (Couldn't send it to Telegram: connect the Telegram bot in Accounts.)"
        elif automation.get("deliver") == "whatsapp":
            if self.wa_bot.send_owner(f"⚙ {automation['name']}\n{reply}"):
                speak = False
            else:
                reply += ("  (Couldn't send it to WhatsApp: connect it in Accounts, and message Nova once a day - "
                          "WhatsApp only lets businesses message you within 24 h of your last message.)")
        self.sig_alert.emit(f"⚙ {automation['name']}: {reply}", speak)
        self.sig_automations_changed.emit()

    def _automation_toggled(self, automation_id: int, enabled: bool) -> None:
        from nova.agents.automations import set_automation_enabled

        set_automation_enabled(automation_id, enabled)

    def _automation_deleted(self, automation_id: int) -> None:
        from nova.agents.automations import delete_automation

        out = delete_automation(automation_id)
        if out.undo:
            self.action_log.record("delete_automation", {"automation_id": automation_id}, out.text, True, out.undo)
        self.window.refresh_automations()

    def _automation_run_now(self, automation_id: int) -> None:
        from nova.agents.automations import all_automations

        for a in all_automations():
            if a["id"] == automation_id:
                self._queue_automation(a, "run manually")

    # -------------------------------------------------------------- interpreter

    STOP_PHRASES = ("stop interpreter", "stop translating", "stop translation", "nova stop", "stop nova",
                    "band karo", "बंद करो", "थांबव", "थांबा")

    def _interpreter_on(self, a: str, b: str) -> None:
        if self.voice is None:
            self.sig_notify.emit("The microphone isn't ready, so the interpreter can't start.")
            return
        self._interp_pair = (a, b)
        self.interp_panel.open(a, b)
        # Start listening once Nova has finished announcing it
        def begin():
            import time as _time

            while self._busy():
                _time.sleep(0.2)
            if self._interp_pair == (a, b):
                self.voice.set_continuous(True, {a, b}, self._interpret)
        self._background(begin)

    def _interpreter_off(self) -> None:
        self._interp_pair = None
        if self.voice is not None:
            self.voice.set_continuous(False)
        self.interp_panel.hide()
        self.tts.stop()

    def _interpret(self, text: str, lang: str) -> None:
        """Voice thread: translate one utterance into the other language and speak it."""
        from nova.core.translate import translate

        pair = self._interp_pair
        if not pair:
            return
        if any(p in text.lower() for p in self.STOP_PHRASES):
            self.sig_interp_close.emit()
            return
        src = lang if lang in pair else pair[0]
        tgt = pair[1] if src == pair[0] else pair[0]
        self._interp_busy = True
        try:
            self.sig_interp_update.emit(text, "…", "Translating…")
            try:
                result = translate(text, src, tgt, self.settings)
            except Exception as e:
                log.exception("translation failed")
                self.sig_interp_update.emit(text, "", f"Translation failed: {e}")
                return
            self.sig_interp_update.emit(text, result, "Speaking…")
            self.tts.speak(result, tgt)
            self.sig_interp_update.emit(text, result, "Listening…")
        finally:
            self._interp_busy = False

    # ------------------------------------------------------------------ plugins

    def _start_plugins(self) -> None:
        from nova.core import mcp_host, plugin_catalog

        if not self.settings.plugin_catalog_added and plugin_catalog.node_ready():
            # first time: switch on the catalog plug-ins that need no account
            self.settings.mcp_servers = plugin_catalog.default_configs(self.settings.mcp_servers)
            self.settings.plugin_catalog_added = True
            self.settings.save()
            self.window.reload_plugins()
        if self.settings.mcp_servers:
            mcp_host.start(self.settings.mcp_servers)
        self._plugin_timer = QTimer(self, interval=3000, timeout=self._refresh_plugins)
        self._plugin_timer.start()

    def _refresh_plugins(self) -> None:
        from nova.core import mcp_host

        statuses = mcp_host.status()
        self.window.set_plugin_status(statuses)
        if statuses != getattr(self, "_last_plugin_status", None):
            self._last_plugin_status = statuses
            self.window.populate_permissions()  # newly connected plug-in tools

    def _save_plugins(self, configs: list) -> None:
        from nova.core import mcp_host

        old = {c.get("name"): c for c in self.settings.mcp_servers}
        for cfg in configs:  # the table doesn't show catalog details (secret keys) - keep them
            for k in ("secret_env", "arg_from_secret", "catalog"):
                if k in old.get(cfg["name"], {}):
                    cfg[k] = old[cfg["name"]][k]
        self.settings.mcp_servers = configs
        self.settings.save()
        mcp_host.start(configs)
        self.window.add_message("nova", f"Plug-ins saved. Connecting {sum(c['enabled'] for c in configs)}...")

    def _plugin_add(self, name: str) -> None:
        """Add a catalog plug-in; asks once for any key it needs (stored in Credential Manager)."""
        from PySide6.QtWidgets import QInputDialog, QLineEdit

        from nova import secrets
        from nova.core import mcp_host, plugin_catalog

        entry = plugin_catalog.find(name)
        if entry is None:
            return
        if "npx" in entry["command"]() and not plugin_catalog.node_ready():
            self.sig_error.emit("This plug-in needs Node.js (nodejs.org).")
            return
        for key in plugin_catalog.missing_keys(entry):
            value, ok = QInputDialog.getText(self.window, f"{entry['title']} key",
                                             f"{key}\n\nWhere to get it: {entry.get('key_help', '')}\n"
                                             "It is stored in Windows Credential Manager.",
                                             QLineEdit.EchoMode.Password)
            if not ok or not value.strip():
                self.window.add_message("nova", f"{entry['title']} not added (no {key}).")
                return
            secrets.set(plugin_catalog.secret_name(entry["name"], key), value.strip())
        configs = [c for c in self.settings.mcp_servers if c.get("name") != entry["name"]]
        configs.append(plugin_catalog.config_for(entry))
        self.settings.mcp_servers = configs
        self.settings.save()
        self.window.reload_plugins()
        mcp_host.start(configs)
        self.window.add_message("nova", f"{entry['title']} plug-in added — connecting (first start can take a minute).")

    # ----------------------------------------------------------------- telegram

    # ----------------------------------------------------------- telegram bot

    # ------------------------------------------------ live conversation (voice)

    def start_live(self) -> None:
        """Gemini Live: stream the mic to a native-audio model and play its voice; interrupt any time."""
        from nova import secrets as _secrets
        from nova.core import aikeys
        from nova.voice.live import LiveConversation

        if getattr(self, "live", None) is not None and self.live.running:
            self.live.stop()
            return
        key = next((e["key"] for e in aikeys.entries(self.settings) if e["provider"] == "gemini"), None) \
            or _secrets.get_gemini_key()
        if self.assistant is None or not key:
            self.window.add_message("nova", "Live conversation needs a Gemini key (Settings › AI keys).")
            return
        self.stop(silent=True)
        self._live_paused_voice = self.voice is not None
        if self.voice is not None:
            self.voice.shutdown()  # one microphone user at a time
            self.voice = None
        self.live = LiveConversation(key, self.assistant, self.settings.assistant_name,
                                     on_text=self.sig_live_text.emit, on_state=self.sig_live_state.emit,
                                     on_level=self.sig_level.emit)
        self.live.start()
        self.window.add_message("nova", "🎙️ Live conversation started — just talk. Say \"stop live mode\" or press "
                                        "Ctrl+Alt+X to end.")

    def _live_state(self, state: str) -> None:
        if state == "live":
            self._set_orb("listening")
            self._set_status(f"Live conversation ({self.live.model}) - talk any time, interrupt whenever you like")
        elif state.startswith("tool:"):
            from nova.ui.taskboard import step_label

            self._set_status(step_label(state[5:]) + "…")
        elif state == "ended":
            self._set_orb("hidden")
            self._set_status("")
            self.window.add_message("nova", "Live conversation ended.")
            if getattr(self, "_live_paused_voice", False):
                threading.Thread(target=self._start_voice, name="voice-init", daemon=True).start()

    # ------------------------------------------- JARVIS: guardian, camera guard, HUD

    def _start_jarvis(self) -> None:
        from nova.core import guardian, sentry
        from nova.ui.curtain import Curtain
        from nova.ui.hud import Feeds, HudOverlay, HudWidget, Stats

        self.guardian = guardian.Guardian(self.settings, self.sig_alert.emit, send_phone=self._send_phone)
        guardian.ACTIVE = self.guardian
        self.guardian.start()
        self.curtain = Curtain(lambda: self.settings.assistant_name, self._curtain_status)
        self.curtain.dismissed.connect(lambda: self.sentry.dismiss_curtain())
        self.sig_curtain.connect(lambda up: self.curtain.raise_curtain() if up else self.curtain.lift())
        self.sentry = sentry.Sentry(self.settings, self.sig_alert.emit,
                                    send_photo=lambda caption, path: self._send_phone(caption, photo=path),
                                    greet=self._greet, curtain=self.sig_curtain.emit)
        sentry.ACTIVE = self.sentry
        self.sentry.start()
        self.hud_stats, self.hud_feeds = Stats(), Feeds()
        self.hud = HudOverlay(self.hud_stats, self.hud_feeds, self._hud_info, lambda: self.tts.level,
                              lambda: self.settings.assistant_name)
        self.hud_widget = HudWidget(self.hud_stats, self._hud_info)
        self.hud_widget.open_full.connect(self.hud.open_hud)
        self.hud_widget.hidden_by_user.connect(self._hud_widget_hidden)
        self.hud_widget.setVisible(self.settings.hud_widget)
        self.sig_hud.connect(lambda on: self.hud.open_hud() if on else self.hud.close_hud())
        self.sig_hud_toggle.connect(self.hud.toggle)
        self.sig_hud_widget_toggle.connect(self._toggle_hud_widget)
        guardian.HUD = self.sig_hud.emit
        self.sig_face.connect(self._face_ui)
        self.sig_home_status.connect(self.window.set_home_status)
        from nova.core import gestures

        self._media = (0.0, False)  # (checked at, something playing)
        self._gesture_paused_until = 0.0  # a gesture paused the music: keep watching so a gesture can resume it
        self.sig_gesture.connect(self._on_gesture)
        self.gestures = gestures.GestureWatcher(self.settings, self._gesture_active, self.sig_gesture.emit,
                                                camera_busy=lambda busy: setattr(self.sentry, "paused", busy))
        self.gestures.start()
        from nova.agents import smartdevices

        if smartdevices.configured():
            self._background(lambda: self.sig_home_status.emit(smartdevices.test_connection()))
        self.window.face_setup.connect(self._face_setup)
        self.window.face_forget.connect(self._face_forget)
        self.window.set_face_status(self._face_status())

    def _curtain_status(self) -> str:
        """The line under the clock on the face curtain."""
        from nova.core import sentry

        if not sentry.enrolled():
            return "SHOW YOUR FACE TO COME BACK"
        who = self.settings.user_title.strip() or self.settings.user_name.strip()
        return f"LOOKING FOR YOU{', ' + who.upper() if who else ''}"

    def _gesture_active(self) -> bool:
        """Gesture thread: is watching the camera useful right now?"""
        from nova.core import gestures

        now = time.monotonic()
        if getattr(self, "sentry", None) is not None and self.sentry.state.curtained:
            return False  # the camera guard needs the camera to see you and lift the curtain
        if self._confirm_pending or self.tts.speaking or now < self._gesture_paused_until:
            return True
        if now - self._media[0] > 2:
            try:
                playing = gestures.media_playing()
            except Exception:
                playing = False
            self._media = (now, playing)
        return self._media[1]

    def _on_gesture(self, gesture: str) -> None:
        from nova.core import gestures

        if gesture in ("thumbs_up", "thumbs_down") and self._confirm_pending:
            self._set_status("👍 Allowed" if gesture == "thumbs_up" else "👎 Denied")
            self._on_confirm_click(gesture == "thumbs_up")
        elif gesture == "palm" and (self.tts.speaking or (self.assistant and self.assistant.busy)):
            self.stop()
            self._set_status("✋ Stopped")
        elif gesture in ("wave", "palm") and (self._media[1] or time.monotonic() < self._gesture_paused_until):
            resume = not self._media[1]
            gestures.play_pause()
            # paused by a gesture: keep the camera on a minute so the same gesture can start it again
            self._gesture_paused_until = 0.0 if resume else time.monotonic() + 60
            self._media = (time.monotonic(), resume)
            self._set_status("▶ Playing" if resume else "⏸ Paused — show your palm again to resume")

    def _home_connect(self, values: dict) -> None:
        """Accounts › Smart home: save the details (secrets to Credential Manager) and count the devices."""
        from nova import secrets as _secrets
        from nova.agents import smartdevices

        self.settings.tuya_region = values["tuya_region"]
        self.settings.tuya_access_id = values["tuya_access_id"]
        self.settings.ha_url = values["ha_url"]
        self.settings.save()
        if values["tuya_secret"]:
            _secrets.set(smartdevices.TUYA_SECRET, values["tuya_secret"])
        if values["ha_token"]:
            _secrets.set(smartdevices.HA_TOKEN, values["ha_token"])
        status = smartdevices.test_connection()
        log.info("smart home: %s", status.replace("\n", " | "))
        self.sig_home_status.emit(status)

    def _send_phone(self, text: str, photo: str | None = None) -> bool:
        """Serious alerts to every connected chat (WhatsApp, Telegram). True if one got it."""
        from nova.core.whatsapp_bot import digits

        sent = False
        if self.wa_bot.send_owner(text):
            sent = True
            if photo:
                self.wa_bot.send_file(digits(self.settings.whatsapp_owner), photo)
        if self.tg_bot.send_owner(text):
            sent = True
            if photo:
                self.tg_bot.send_file(self.settings.telegram_bot_chat_id, photo)
        return sent

    def _greet(self) -> str:
        who = self.settings.user_title.strip() or self.settings.user_name.strip()
        hour = time.localtime().tm_hour
        hello = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"
        text = f"{hello}{', ' + who if who else ''}. Welcome back."
        missed = [t for at, t in self.guardian.alerts if time.time() - at < 3 * 3600]
        if missed:
            text += f" While you were away: {missed[-1]}"
        return text

    def _hud_info(self) -> dict:
        from nova.agents.reminders import list_reminders

        reminders = [ln.split(" ", 1)[-1] for ln in list_reminders().text.splitlines() if ln.startswith("#")]
        return {"internet": self.guardian.online, "camera": self.sentry.status_text(),
                "alerts": [t for at, t in self.guardian.alerts if time.time() - at < 24 * 3600][-3:],
                "reminders": reminders[:3],
                "provider": self.assistant.provider.name if self.assistant else "not set up"}

    def _toggle_hud_widget(self) -> None:
        """Hotkey / tray: peek at the corner panel, and remember the choice."""
        self._set_hud_widget(not self.hud_widget.isVisible())

    def _set_hud_widget(self, on: bool) -> None:
        self.hud_widget.setVisible(on)
        self.settings.hud_widget = on
        self.settings.save()
        self.window.f_hud_widget.setChecked(on)
        if hasattr(self, "widget_action"):
            self.widget_action.setChecked(on)

    def _hud_widget_hidden(self) -> None:
        self._set_hud_widget(False)

    def _face_status(self) -> str:
        from nova.core import sentry

        if not sentry.models_ready():
            return "Face models missing (%APPDATA%\\Nova\\models)."
        return ("Your face is set up — strangers trigger intruder alerts." if sentry.enrolled()
                else "Not set up: presence works with any face; set up your face for intruder alerts.")

    def _face_setup(self) -> None:
        from nova.core import sentry

        def work():
            self.sentry.paused = True
            try:
                self.sig_face.emit("Look at the camera for a few seconds…")
                self.sig_alert.emit("Setting up your face: look at the camera for about 8 seconds and turn your "
                                    "head a little.", True)
                n = sentry.enroll(progress=self.sig_face.emit)
                self.sentry.reload()
                self.sig_face.emit(f"done:Got your face ({n} samples). I'll know it's you from now on.")
            except Exception as e:
                log.warning("face set-up failed: %s", e)
                self.sig_face.emit(f"done:{e}")
            finally:
                self.sentry.paused = False
        self._background(work)

    def _face_forget(self) -> None:
        from nova.core import sentry

        sentry.forget()
        self.sentry.reload()
        self.window.set_face_status(self._face_status())
        self.window.add_message("nova", "I've forgotten your face.")

    def _face_ui(self, text: str) -> None:
        if text.startswith("done:"):
            self.window.add_message("nova", text[5:])
            self.window.set_face_status(self._face_status())
        else:
            self.window.set_face_status(text)

    # ------------------------------------------------- one brain everywhere (relay)

    def _relay_link(self) -> None:
        """Opens the login page; when the owner signs in there, this PC answers their website and phone app."""
        import webbrowser

        from nova.sync import host, login_page

        if not self.settings.firebase_config:
            self.window.set_relay_status("Firebase login isn't set up on this PC.", False)
            return
        host.start()
        self._link_nonce = login_page.begin_desktop_login()
        webbrowser.open(f"http://localhost:{host.PORT}/login?desktop={self._link_nonce}")
        self.window.set_relay_status("Log in in the browser window with the same account you use on the phone and website…",
                                     False)
        self._link_tries = 0
        from PySide6.QtCore import QTimer

        self._link_timer = QTimer(self, interval=1000)
        self._link_timer.timeout.connect(self._relay_link_poll)
        self._link_timer.start()

    def _relay_link_poll(self) -> None:
        from nova.sync import login_page

        self._link_tries += 1
        result = login_page.desktop_result(self._link_nonce) if self._link_nonce else None
        if result is None and self._link_tries < 600:
            return
        self._link_timer.stop()
        if not result or not result.get("refresh_token"):
            self.window.set_relay_status("Linking didn't finish. Try again.", False)
            return
        self.relay.stop()
        self.relay.link(result["uid"], result.get("email", ""), result["refresh_token"])
        self.relay.start()
        self.window.set_relay_status(self.relay.status_text(), True)

    def _relay_unlink(self) -> None:
        self.relay.unlink()
        self.window.set_relay_status(self.relay.status_text(), False)

    def _wa_message(self, wa: str, text: str, files: list[str], voice: bool) -> None:
        """From the WhatsApp webhook thread: a message from the owner's number."""
        if text == "/stop":
            self.sig_stop.emit()
            return
        if voice:
            heard = self._transcribe_note(files[0], lambda m: self.wa_bot.send(wa, m))
            if heard is None:
                return
            self.wa_bot.send(wa, f"🎤 {heard}")
            text, files = heard, []
        self.sig_wa_command.emit(wa, text, files)

    def _transcribe_note(self, path: str, reply) -> str | None:
        from nova.voice.stt import decode_file, shared

        try:
            heard, _lang = shared(self.settings.stt_model, self.settings.stt_language).transcribe(decode_file(path))
        except Exception as e:
            log.exception("voice note transcription failed")
            reply(f"Sorry, I couldn't understand that voice note ({type(e).__name__}).")
            return None
        if not heard.strip():
            reply("I didn't catch anything in that voice note.")
            return None
        return heard

    def _wa_connect(self, values: dict) -> None:
        from nova import secrets
        from nova.core.whatsapp_bot import SECRET_NAME, TOKEN_NAME, WhatsAppError, digits

        s = self.settings
        s.whatsapp_phone_number_id = values["phone_number_id"].strip()
        s.whatsapp_app_id = values["app_id"].strip()
        s.whatsapp_owner = digits(values["owner"])
        if values.get("token"):
            secrets.set(TOKEN_NAME, values["token"].strip())
        if values.get("app_secret"):
            secrets.set(SECRET_NAME, values["app_secret"].strip())
        s.save()
        if not self.wa_bot.configured:
            self.sig_wa_status.emit("Fill in every field (token and app secret too).")
            return
        try:
            number = self.wa_bot.check()
        except WhatsAppError as e:
            self.sig_wa_status.emit(f"Meta didn't accept these details ({e})")
            return
        self.sig_wa_status.emit(f"Details OK (Nova's number {number}). Starting…")
        self.wa_bot.stop()
        self.wa_bot.start()

    def _wa_disconnect(self) -> None:
        from nova import secrets
        from nova.core.whatsapp_bot import SECRET_NAME, TOKEN_NAME

        self.wa_bot.stop()
        secrets.delete(TOKEN_NAME)
        secrets.delete(SECRET_NAME)
        self.settings.whatsapp_owner = ""
        self.settings.save()
        self.window.set_wa_status(self.wa_bot.status_text(), self.settings)

    def _tg_message(self, chat: int, text: str, files: list[str], voice: bool) -> None:
        """From the bot thread: a message from the paired owner."""
        if text == "/stop":
            self.sig_stop.emit()
            return
        if voice:
            from nova.voice.stt import decode_file, shared

            try:
                heard, _lang = shared(self.settings.stt_model, self.settings.stt_language).transcribe(
                    decode_file(files[0]))
            except Exception as e:
                log.exception("telegram voice note transcription failed")
                self.tg_bot.send(chat, f"Sorry, I couldn't understand that voice note ({type(e).__name__}).")
                return
            if not heard.strip():
                self.tg_bot.send(chat, "I didn't catch anything in that voice note.")
                return
            self.tg_bot.send(chat, f"🎤 {heard}")
            text, files = heard, []
        self.sig_tg_command.emit(chat, text, files)

    def _tg_bot_connect(self, token: str) -> None:
        from nova import secrets
        from nova.core.telegram_bot import TOKEN_NAME, TelegramError

        try:
            name = self.tg_bot.check_token(token)
        except TelegramError as e:
            self.sig_tg_status.emit(f"Telegram didn't accept that token ({e})")
            return
        secrets.set(TOKEN_NAME, token.strip())
        self.tg_bot.stop()
        deadline = time.monotonic() + 50
        while self.tg_bot.running and time.monotonic() < deadline:  # the old poll ends within its 30 s wait
            time.sleep(0.5)
        self.tg_bot.username = name
        self.tg_bot.start(token)
        self.sig_tg_status.emit(self.tg_bot.status_text())

    def _tg_bot_disconnect(self) -> None:
        from nova import secrets
        from nova.core.telegram_bot import TOKEN_NAME

        self.tg_bot.stop()
        self.tg_bot.token = ""
        secrets.delete(TOKEN_NAME)
        self.settings.telegram_bot_chat_id = 0
        self.settings.telegram_bot_owner = ""
        self.settings.save()
        self.window.set_tg_bot_status(self.tg_bot.status_text())

    def _telegram_send_code(self, api_id: str, api_hash: str, phone: str) -> None:
        from nova.accounts import telegram_account as tg

        if not (api_id.isdigit() and api_hash and phone):
            self.sig_error.emit("Enter the API ID (a number), API hash and your phone number.")
            return
        try:
            tg.send_code(int(api_id), api_hash, phone)
            self.sig_telegram.emit("Code sent. Check Telegram, enter it and click Connect.")
        except Exception as e:
            log.exception("telegram send code failed")
            self.sig_error.emit(f"Telegram: {e}")

    def _telegram_verify(self, code: str, password: str) -> None:
        from nova.accounts import telegram_account as tg

        try:
            name = tg.verify(code, password)
            self.sig_telegram.emit(f"Connected as {name}")
            self.sig_notify.emit(f"Telegram connected: {name}")
        except Exception as e:
            log.exception("telegram verify failed")
            self.sig_error.emit(f"Telegram: {e}")

    def _telegram_disconnect(self) -> None:
        from nova.accounts import telegram_account as tg

        self._background(tg.unlink)
        self.window.set_telegram_status("Not connected.")

    def _clipboard_changed(self) -> None:
        if not self.settings.clipboard_history:
            return
        from nova.agents.clipboard import record

        try:
            record(self.app.clipboard().text())
        except Exception:
            log.exception("clipboard record failed")

    # ----------------------------------------------------------------- accounts

    def _background(self, fn, *args) -> None:
        threading.Thread(target=fn, args=args, daemon=True).start()

    def _refresh_accounts(self) -> None:
        from nova.accounts import google_account as ga
        from nova.accounts import microsoft_account as ms

        if ga.is_linked():
            self.window.set_google_status(f"Connected: {ga.linked_email() or 'Google account'}", True)
        elif ga.has_client_file():
            self.window.set_google_status("Client file imported. Click Connect.", False)
        else:
            self.window.set_google_status("Not connected. Import your OAuth client file first.", False)
        if ms.is_linked():
            self.window.set_ms_status(f"Connected: {ms.linked_email() or 'Microsoft account'}", True)
        else:
            self.window.set_ms_status("Not connected.", False)
        from nova.accounts import telegram_account as tg

        self.window.set_telegram_status(f"Connected as {tg.linked_name()}" if tg.is_linked() else "Not connected.")

    def _google_import(self, path: str) -> None:
        from nova.accounts import google_account as ga

        try:
            ga.import_client_file(path)
        except (ValueError, OSError) as e:
            self.sig_error.emit(str(e))
        self._refresh_accounts()

    def _google_link(self) -> None:
        from nova.accounts import google_account as ga

        try:
            email = ga.link()
            self.sig_notify.emit(f"Google connected: {email}")
        except Exception as e:
            log.exception("Google link failed")
            self.sig_error.emit(f"Couldn't connect Google: {e}")
        self.sig_accounts.emit()

    def _google_unlink(self) -> None:
        from nova.accounts import google_account as ga

        ga.unlink()
        self._refresh_accounts()

    def _ms_link(self, client_id: str) -> None:
        from nova.accounts import microsoft_account as ms

        if not client_id:
            self.sig_error.emit("Enter your Azure app's client ID first (see docs/SETUP.md).")
            return
        self.settings.ms_client_id = client_id
        self.settings.save()
        try:
            user = ms.link(client_id)
            self.sig_notify.emit(f"Microsoft connected: {user}")
        except Exception as e:
            log.exception("Microsoft link failed")
            self.sig_error.emit(f"Couldn't connect Microsoft: {e}")
        self.sig_accounts.emit()

    def _ms_unlink(self) -> None:
        from nova.accounts import microsoft_account as ms

        ms.unlink()
        self._refresh_accounts()

    def _cloud_auth(self, url: str, email: str, name: str, password: str, create: bool) -> None:
        from nova.sync import client as sync_client

        if url:
            self.settings.sync_server_url = url
            self.settings.save()
        try:
            if create:
                who = sync_client.register(self.settings, email, name, password)
            else:
                who = sync_client.sign_in(self.settings, email, password)
            self.sig_cloud_status.emit(f"signed in as {who}")
            self.sync.start()
        except sync_client.SyncError as e:
            self.sig_cloud_status.emit("sign-in failed")
            self.sig_error.emit(f"Phone link: {e}")

    def _set_google_client_id(self, client_id: str) -> None:
        """The phone's "Continue with Google" needs this Web client ID (served by /auth/google/config)."""
        from nova.sync import host

        if client_id == self.settings.google_signin_client_id:
            return
        self.settings.google_signin_client_id = client_id
        self.settings.save()
        host.configure_google(client_id)

    def _cloud_google(self, url: str, client_id: str) -> None:
        from nova.sync import client as sync_client

        if url:
            self.settings.sync_server_url = url
            self.settings.save()
        self._set_google_client_id(client_id)
        self.sig_cloud_status.emit("waiting for Google in your browser…")
        try:
            who = sync_client.sign_in_google(self.settings)
            self.sig_cloud_status.emit(f"signed in as {who}")
            self.sync.start()
        except sync_client.SyncError as e:
            self.sig_cloud_status.emit("sign-in failed")
            self.sig_error.emit(f"Phone link: {e}")

    def _cloud_sign_out(self) -> None:
        from nova.sync import client as sync_client

        self.sync.stop()
        sync_client.sign_out(self.settings)
        self._cloud_status("not signed in")

    def _cloud_status(self, text: str) -> None:
        self.window.set_cloud_status(f"Status: {text}")

    # ---------------------------------------------------------------- UI slots

    def _clap(self) -> None:
        """Double clap: particles fly over the screen and gather into the orb, which is already listening."""
        self.clap_burst.play(self.orb.place(), self.orb.orb.height() * 0.27)

    def _set_orb(self, state: str) -> None:
        if not self.settings.show_orb and state != "hidden":
            return
        self.orb.set_state(state)

    def _set_status(self, text: str) -> None:
        self.window.set_status(text)
        self.quick.set_status(text)

    def _show_reply(self, text: str, source: str) -> None:
        self._set_status("")
        self.window.add_message("nova", text)
        if self.quick.isVisible():
            self.quick.show_reply(text)
        elif source in ("typed", "alert") and not self.window.isVisible():
            self.sig_notify.emit(text[:250])

    def _show_confirm(self, question: str) -> None:
        self._set_orb("confirm")
        self.confirm_card.ask(question)
        glass.fade_in(self.confirm_card)

    def _toggle_pause(self, paused: bool) -> None:
        if self.voice is None:
            return
        if paused:
            self.voice.shutdown()
            self.tray.setToolTip("Nova - listening paused")
        else:
            threading.Thread(target=self._start_voice, daemon=True).start()
            self.tray.setToolTip("Nova - say \"Hey Nova\"")

    def _add_key(self, key: str) -> None:
        """Settings > AI keys > Connect: identify the key online (worker thread), then use it first."""
        from nova.core import aikeys

        def work():
            try:
                added = aikeys.add(self.settings, key)
            except aikeys.KeyError_ as e:
                self.sig_key_result.emit({"error": str(e)})
            except Exception as e:
                log.exception("adding AI key failed")
                self.sig_key_result.emit({"error": f"Couldn't check the key ({type(e).__name__})."})
            else:
                self.sig_key_result.emit(added)

        self._background(work)

    def _key_added(self, result: dict) -> None:
        if result.get("error"):
            self.window.key_status(result["error"])
            return
        self._init_assistant()
        self.window.populate_permissions()
        model = f" ({result['model']})" if result.get("model") else ""
        self.window.key_status(f"Connected to {result['name']}{model}.")
        self.window.add_message("nova", f"{result['name']} connected{model}. I'm ready - try \"what can you do?\"")

    def _remove_key(self, provider: str) -> None:
        from nova.core import aikeys

        aikeys.remove(self.settings, provider)
        self._init_assistant()

    def _promote_key(self, provider: str) -> None:
        from nova.core import aikeys

        aikeys.promote(self.settings, provider)
        self._init_assistant()
        self.window.add_message("nova", f"Now using {aikeys.SPECS[provider].name} first.")

    def _save_settings(self, values: dict) -> None:
        autostart.set_enabled(values.pop("_autostart"))
        if values.get("provider") == "auto":  # online: the first saved AI key
            from nova.core import aikeys

            chain = aikeys.entries(self.settings)
            values["provider"] = chain[0]["provider"] if chain else (
                self.settings.provider if self.settings.provider != "offline" else "gemini")
        provider_changed = values.get("provider") != self.settings.provider
        name = values.get("assistant_name", self.settings.assistant_name).strip() or "Nova"
        if name.lower() != self.settings.assistant_name.lower():
            values["wake_phrases"] = [f"hey {name.lower()}"]
            self.window.add_message("nova", f"My name is now {name}. Say \"Hey {name}\" after restarting Nova.")
        for k, v in values.items():
            setattr(self.settings, k, v)
        self.tts.voices = dict(self.settings.tts_voices)
        particles.enabled = self.settings.particles
        if hasattr(self, "hud_widget"):
            self.hud_widget.setVisible(self.settings.hud_widget)
        self._refresh_usage()
        self.settings.save()
        if provider_changed:
            self._init_assistant()
        self._glass_applied = False
        self._apply_glass()  # theme may have changed
        self.window.home.refresh()
        self.window.add_message("nova", "Settings saved.")


def run() -> int:
    import ctypes

    # Show "Nova" (not "Python") in notifications and the taskbar
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Nova.Assistant")
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("Nova")
    from nova.config import Settings as _S

    app.setStyleSheet(theme.stylesheet(_S.load().theme, glass=False))

    # Single instance: a second launch just opens the existing window
    probe = QLocalSocket()
    probe.connectToServer(INSTANCE_NAME)
    if probe.waitForConnected(300):
        probe.write(b"show")
        probe.flush()
        probe.waitForBytesWritten(300)
        return 0
    QLocalServer.removeServer(INSTANCE_NAME)
    server = QLocalServer()
    server.listen(INSTANCE_NAME)

    # First screen: ChatGPT-style login (remembered until "Sign out")
    login_info = None
    settings = _S.load()
    from nova.sync import host, login_page

    login_page.configure(settings.firebase_config)
    if not settings.login_email:
        from nova.ui.login import LoginDialog

        if settings.host_sync_server:
            host.start()  # serves the login page
        dlg = LoginDialog(settings, dark=theme.resolve(settings.theme) == "dark", port=host.PORT)
        if dlg.exec() != LoginDialog.DialogCode.Accepted or not dlg.result_info:
            return 0
        login_info = dlg.result_info
        settings = _S.load()
        # "local" = used without an account; tray › Sign out brings the login screen back
        settings.login_email = login_info.get("email") or "local"
        settings.owner_email = settings.owner_email or login_info.get("email", "")
        if not settings.user_name and login_info.get("name"):
            settings.user_name = login_info["name"].split()[0]
        settings.save()
        if login_info.get("uid") and login_info.get("refresh_token"):
            from nova.core.relay import Relay

            Relay(settings, lambda *a: None).link(login_info["uid"], login_info.get("email", ""),
                                                  login_info["refresh_token"])
        if login_info.get("token"):
            # the login also signs this PC in to Nova Sync (phone link, web page)
            from nova import secrets as _secrets
            from nova.sync import client as _sync

            try:
                _secrets.set(_secrets.SYNC_TOKEN, login_info["token"])
                settings.sync_server_url = f"http://localhost:{host.PORT}"
                _sync._register_device(settings, login_info["token"])
            except Exception:
                log.exception("Nova Sync sign-in after login failed")

    # After sign-in: "Connect your AI" (paste a key from any AI company) if no key is saved yet
    from nova.core import aikeys

    if not aikeys.entries(settings) and (login_info or not settings.ai_key_prompt_done):
        from nova.ui.keydialog import KeyDialog

        KeyDialog(settings, dark=theme.resolve(settings.theme) == "dark").exec()
        settings.ai_key_prompt_done = True
        settings.save()

    controller = Controller(app)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), controller.show_window()))

    if not controller.settings.first_run_done and "--no-autostart" not in sys.argv:
        # Start with Windows by default so Nova keeps listening after a reboot (SRS 1.3)
        autostart.set_enabled(True)
        controller.window.set_autostart_checked(True)
        controller.settings.first_run_done = True
        controller.settings.save()

    return app.exec()
