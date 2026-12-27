"""User settings, stored as JSON in %APPDATA%\\Nova\\settings.json."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

APP_DIR = Path(os.environ.get("APPDATA", Path.home())) / "Nova"
SETTINGS_FILE = APP_DIR / "settings.json"
DB_FILE = APP_DIR / "nova.db"
MODELS_DIR = APP_DIR / "models"
LOG_FILE = APP_DIR / "nova.log"


@dataclass
class Settings:
    first_run_done: bool = False
    settings_version: int = 6
    user_name: str = ""
    assistant_name: str = "Nova"
    # Desktop login (Continue with Google). The first account to sign in owns this Nova.
    login_email: str = ""
    owner_email: str = ""
    # Firebase web config (public identifiers, not secrets) for the ChatGPT-style login page
    firebase_config: dict = field(default_factory=dict)
    # Personality (CE-7): friendly | formal | funny | crisp | butler (JARVIS-style)
    persona: str = "friendly"
    user_title: str = ""  # how the butler persona addresses the user ("Sir", "Ma'am", a name); "" = their name

    # AI provider: an id from core/aikeys.SPECS (claude, gemini, openai, groq, nvidia, ...) or "offline"
    provider: str = "claude"
    # Fast: answers in about a second. Smart ("gemini-flash-latest") is stronger but often far slower.
    gemini_model: str = "gemini-flash-lite-latest"
    # Smart routing & cost (CE-9): easy requests on the fast model, hard ones on the strong model
    smart_routing: bool = True
    gemini_strong_model: str = "gemini-3.5-flash"
    # NVIDIA NIM: hard / agent requests go to this model (best tool use in the catalog)
    nvidia_strong_model: str = "nvidia/nemotron-3.5-super-vl-120b-a12b"
    claude_fast_model: str = "claude-haiku-5-5"
    monthly_budget_inr: float = 0.0  # 0 = no cap; over the cap Nova only uses the cheap model
    gemini_free_tier: bool = True  # free-tier Gemini calls cost nothing
    # Speed: when the first AI is clearly slow or failing lately, answer with a faster saved one (core/speed.py)
    auto_fastest: bool = True
    # Saved AI keys in priority order [{"provider", "model"}] (keys in Credential Manager, see core/aikeys.py).
    # Nova uses the first and switches to the next when a service fails.
    ai_keys: list = field(default_factory=list)
    ai_key_prompt_done: bool = False  # the "Connect your AI" step after sign-in was shown
    # Pictures: when no saved key can make images, use the free Pollinations service (no account)
    image_free_fallback: bool = True
    nvidia_free_tier: bool = True
    usd_to_inr: float = 84.0
    # Common commands (volume, open app, time, timers...) run instantly without the AI model
    instant_commands: bool = True

    # Offline mode: fall back to a local model (Ollama) when the internet is down
    offline_enabled: bool = True
    offline_model: str = "qwen2.5:3b"
    ollama_url: str = "http://127.0.0.1:11434"

    # Live interpreter (face to face)
    interpreter_languages: list[str] = field(default_factory=lambda: ["en", "hi"])

    # Claude
    model: str = "claude-opus-5-6"
    # Voice replies need to be quick; raise to "medium"/"high" for harder reasoning.
    effort: str = "low"
    # Start a fresh conversation after this many idle seconds.
    conversation_timeout_s: int = 300

    # Voice input
    wake_word_enabled: bool = True
    wake_phrases: list[str] = field(default_factory=lambda: ["hey nova"])  # only the full phrase wakes Nova
    # Speech recognition: "cloud" (Gemini - faster and much better at Hindi/Marathi/Hinglish, falls back
    # to local when offline) or "local" (Whisper on this PC - private, slower)
    stt_engine: str = "cloud"
    stt_cloud_model: str = "gemini-flash-lite-latest"
    stt_model: str = "small"  # local faster-whisper size: tiny | base | small | medium
    stt_language: str = ""  # "" = auto-detect (en / hi / mr)
    silence_timeout_s: float = 0.7
    max_record_s: float = 15.0

    # Voice output
    tts_enabled: bool = True
    speak_typed_replies: bool = True  # also speak answers to typed commands
    tts_voices: dict[str, str] = field(
        default_factory=lambda: {
            "en": "en-IN-NeerjaNeural",
            "hi": "hi-IN-SwaraNeural",
            "mr": "mr-IN-AarohiNeural",
        }
    )
    tts_rate: str = "+0%"

    # Hotkeys (syntax of the `keyboard` library)
    hotkey_text: str = "windows+alt+n"
    hotkey_talk: str = "windows+alt+space"
    hotkey_stop: str = "ctrl+alt+x"

    # UI
    show_orb: bool = True
    particles: bool = True  # particle core drawn by the graphics card; off = the simple orb
    clap_wake: bool = True  # clapping twice works like "Hey Nova"
    theme: str = "dark"  # "system" (follow Windows) | "light" | "dark"

    # Accounts
    ms_client_id: str = ""  # Azure app registration (Application ID)

    # Proactive alerts (SRS agent 18)
    proactive_enabled: bool = True
    proactive_voice: bool = True  # speak alerts, not just show them
    briefing_time: str = "08:30"  # "" disables the morning briefing
    meeting_alert_minutes: int = 10
    battery_alert_percent: int = 15
    # Proactive butler: break after long stretches at the PC, battery before a meeting, late-night nudge
    butler_nudges: bool = True
    break_after_min: int = 120
    important_mail_alerts: bool = True
    quiet_hours: str = "23:00-07:00"

    # Clipboard history
    clipboard_history: bool = True

    # Computer-Use (Claude only; each task still asks permission unless set to "safe")
    computer_use_enabled: bool = True

    # Messaging
    default_country_code: str = "91"  # for 10-digit numbers without a country code

    # Smart home: Nova speaks commands to a nearby Alexa / Google speaker
    smart_home_speaker: str = "alexa"  # "alexa" | "google" | "" (off)
    smart_home_min_volume: int = 60  # raise PC volume to at least this while speaking to the speaker
    # Direct control (agents/smartdevices.py): Tuya / Smart Life cloud project + Home Assistant (secrets in
    # Credential Manager: tuya_access_secret, home_assistant_token)
    tuya_region: str = "in"  # in | eu | us | cn (the data centre chosen in the Tuya IoT project)
    tuya_access_id: str = ""
    ha_url: str = ""  # e.g. http://homeassistant.local:8123

    # Meeting notes
    meeting_capture_mic: bool = True  # also record your own voice, not just the call audio

    # Phone link
    phone_notification_toasts: bool = True  # show phone notifications on the PC

    # Barge-in: "auto" (any speech with headphones, "Nova" with speakers), "any" or "name"
    barge_in: str = "auto"

    # Voice ID: guests (unrecognised voices) only get harmless commands
    voice_id_enabled: bool = True
    voice_id_threshold: float = 0.62  # owner ~0.8, other voices ~0.5 in tests

    # Daily journal + self-learning (activity tracking stays on this PC)
    activity_tracking: bool = True
    journal_time: str = "21:00"  # "" = no automatic evening summary
    learning_suggestions: bool = True

    # Hermes-style learning: keep past chats searchable, save facts on its own, learn skills from multi-step tasks
    chat_history: bool = True
    auto_memory: bool = True
    learned_skills: bool = True
    # Telegram bot (chat with Nova from anywhere): token in Credential Manager, only the paired chat is answered
    telegram_bot_chat_id: int = 0
    telegram_bot_owner: str = ""
    # WhatsApp (Meta's official Cloud API): token + app secret in Credential Manager; only whatsapp_owner is answered
    whatsapp_phone_number_id: str = ""
    whatsapp_app_id: str = ""
    whatsapp_owner: str = ""  # the owner's own WhatsApp number, e.g. 919876543210
    whatsapp_verify_token: str = ""
    # One brain everywhere: the website and phone app reach this PC through Firebase (nova/core/relay.py)
    firebase_uid: str = ""
    firebase_email: str = ""

    # Guardian (core/guardian.py): warn about PC health, internet drops and security events
    guardian_health: bool = True
    guardian_internet: bool = True
    guardian_security: bool = True
    guardian_phone_alerts: bool = True  # serious warnings also go to WhatsApp / Telegram
    # Camera guard (core/sentry.py, stays on this PC): greet on arrival, lock when away, catch intruders
    camera_presence: bool = True
    camera_lock_when_away: bool = True
    camera_away_s: int = 90  # no face AND no keyboard/mouse for this long -> curtain (or lock)
    camera_intruder: bool = True
    # Face curtain (ui/curtain.py): hide the screen when you leave and lift it when the camera sees you again.
    # Windows itself can only be unlocked by its own lock screen (fingerprint/PIN), so after a long absence
    # Nova hands over to that.
    camera_curtain: bool = True
    curtain_lock_after_min: int = 10  # curtained and still away this long -> real Windows lock
    # Gestures (core/gestures.py): palm = stop Nova, wave = play/pause, thumbs up/down = Allow/Deny.
    # The camera is only on while Nova speaks, media plays or an Allow/Deny question is shown.
    gestures: bool = True
    # HUD (ui/hud.py): full-screen status display on a hotkey / "show HUD", and a small corner widget
    hud_widget: bool = False  # off by default: the corner panel is a peek, not wallpaper
    hotkey_hud: str = "ctrl+alt+h"  # full-screen HUD
    hotkey_hud_widget: str = "ctrl+alt+w"  # small corner panel on / off

    # Live task board for multi-step requests
    task_board: bool = True

    # Teach by demonstration
    hotkey_teach_stop: str = "ctrl+alt+r"

    # MCP plug-ins: [{"name", "command", "args": [...], "env": {...}, "url", "enabled"}]
    mcp_servers: list[dict] = field(default_factory=list)
    plugin_catalog_added: bool = False  # the no-login catalog plug-ins were switched on once

    # Nova Cloud sync (PC <-> phone)
    sync_server_url: str = "http://localhost:8765"
    host_sync_server: bool = True  # run the sync server inside this app (phone connects over Wi-Fi)
    sync_device_id: str = ""
    # Developer API (CE-14): local REST API at /api/v1 for your own scripts (key in Credential Manager)
    dev_api_enabled: bool = False
    # "Continue with Google" for Nova Sync: the Web-application OAuth client ID the phone app uses
    google_signin_client_id: str = ""

    # Safety: per-tool overrides of the default level ("safe" | "ask" | "blocked")
    permissions: dict[str, str] = field(default_factory=dict)

    @classmethod
    def load(cls) -> "Settings":
        APP_DIR.mkdir(parents=True, exist_ok=True)
        if not SETTINGS_FILE.exists():
            s = cls()
            s.save()
            return s
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8-sig"))  # BOM: file saved by PowerShell/Notepad
        known = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        settings = cls(**known)
        if data.get("settings_version", 1) < 2:
            # v2: faster defaults (fast Gemini model, shorter end-of-speech pause)
            if settings.gemini_model == "gemini-flash-latest":
                settings.gemini_model = "gemini-flash-lite-latest"
            if settings.silence_timeout_s >= 1.0:
                settings.silence_timeout_s = 0.7
            settings.settings_version = 2
            settings.save()
        if data.get("settings_version", 1) < 3:
            # v3: only "Hey Nova" wakes Nova (a lone "Nova" caused false wake-ups)
            settings.wake_phrases = [p for p in settings.wake_phrases if len(p.split()) > 1] or ["hey nova"]
            settings.settings_version = 3
            settings.save()
        if data.get("settings_version", 1) < 4:
            # v4: Google retired the 2.5 models (404 "no longer available") - use the -latest aliases
            retired = {"gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro"}
            if settings.gemini_model in retired:
                settings.gemini_model = "gemini-flash-lite-latest"
            if settings.gemini_strong_model in retired:
                settings.gemini_strong_model = "gemini-flash-latest"
            if settings.stt_cloud_model in retired:
                settings.stt_cloud_model = "gemini-flash-lite-latest"
            settings.settings_version = 4
            settings.save()
        if data.get("settings_version", 1) < 5:
            # v5: gemini-flash-latest is overloaded (503, 15-40 s); gemini-3.5-flash is as smart and answers in ~2 s.
            # Agent jobs (terminal, scripts) go to the strong model - the lite model got real numbers wrong.
            if settings.gemini_strong_model in ("gemini-flash-latest", "gemini-2.5-flash"):
                settings.gemini_strong_model = "gemini-3.5-flash"
            settings.settings_version = 5
            settings.save()
        if data.get("settings_version", 1) < 6:
            # v6: Claude Opus 5.6 replaces 5.5 at the same price; a model the owner picked themselves is kept
            if settings.model == "claude-opus-5-5":
                settings.model = "claude-opus-5-6"
            # ... and the space look the owner chose is dark; Light / Follow Windows stay in Settings
            if settings.theme == "system":
                settings.theme = "dark"
            settings.settings_version = 6
            settings.save()
        return settings

    def save(self) -> None:
        APP_DIR.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8"
        )


_current: Settings | None = None


def current() -> Settings:
    """The app's live Settings object (agents read options from here)."""
    global _current
    if _current is None:
        _current = Settings.load()
    return _current


def set_current(settings: Settings) -> None:
    global _current
    _current = settings
