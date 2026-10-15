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
    settings_version: int = 4
    user_name: str = ""
    assistant_name: str = "Nova"
    # Desktop login (Continue with Google). The first account to sign in owns this Nova.
    login_email: str = ""
    owner_email: str = ""
    # Firebase web config (public identifiers, not secrets) for the ChatGPT-style login page
    firebase_config: dict = field(default_factory=dict)
    # Personality (CE-7): friendly | formal | funny | crisp
    persona: str = "friendly"

    # AI provider: "claude", "gemini" or "offline" (local Ollama model only)
    provider: str = "claude"
    # Fast: answers in about a second. Smart ("gemini-flash-latest") is stronger but often far slower.
    gemini_model: str = "gemini-flash-lite-latest"
    # Smart routing & cost (CE-9): easy requests on the fast model, hard ones on the strong model
    smart_routing: bool = True
    gemini_strong_model: str = "gemini-flash-latest"
    claude_fast_model: str = "claude-haiku-5-5"
    monthly_budget_inr: float = 0.0  # 0 = no cap; over the cap Nova only uses the cheap model
    gemini_free_tier: bool = True  # free-tier Gemini calls cost nothing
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
    model: str = "claude-opus-5-5"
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
    theme: str = "system"  # "system" (follow Windows) | "light" | "dark"

    # Accounts
    ms_client_id: str = ""  # Azure app registration (Application ID)

    # Proactive alerts (SRS agent 18)
    proactive_enabled: bool = True
    proactive_voice: bool = True  # speak alerts, not just show them
    briefing_time: str = "08:30"  # "" disables the morning briefing
    meeting_alert_minutes: int = 10
    battery_alert_percent: int = 15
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
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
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
