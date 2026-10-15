"""Smart Home Agent (agent 14) for Alexa / Google Home households.

Neither Alexa nor Google Home offers a public API for controlling devices from a
PC, so Nova speaks the command out loud to the speaker ("Alexa, turn off the
bedroom light"). The PC volume is raised for the request and restored after.
"""

from __future__ import annotations

from nova.core.tools import ToolResult, tool

AGENT = "smarthome"
WAKE = {"alexa": "Alexa", "google": "Hey Google"}
# Clear, slightly slower English voice that both assistants recognise well
VOICE = "en-IN-NeerjaNeural"


def _settings():
    from nova.config import current

    return current()


def _enabled() -> bool:
    return _settings().smart_home_speaker in WAKE


@tool(
    "smart_home",
    AGENT,
    "Control smart home devices (lights, plugs, fans, AC, TV, routines) by speaking the command to the "
    "user's Alexa or Google Home speaker. Phrase `command` the way you'd say it to that speaker, in "
    "English, without the wake word, e.g. 'turn off the bedroom light', 'set the AC to 24 degrees'.",
    {"command": {"type": "string"}},
    ["command"],
    available=_enabled,
)
def smart_home(command: str) -> ToolResult:
    from nova.agents.system import _set_volume, get_volume
    from nova.voice.tts import TextToSpeech

    s = _settings()
    wake = WAKE.get(s.smart_home_speaker)
    if not wake:
        return ToolResult("Smart home is turned off in Settings.", ok=False)
    previous = None
    try:
        previous = get_volume()
        if previous < s.smart_home_min_volume:
            _set_volume(s.smart_home_min_volume)
    except Exception:
        previous = None  # volume control unavailable; speak anyway
    try:
        TextToSpeech({"en": VOICE}, rate="-5%").speak(f"{wake}, {command.strip().rstrip('.')}.", "en")
    finally:
        if previous is not None and previous < s.smart_home_min_volume:
            _set_volume(previous)
    name = "Alexa" if s.smart_home_speaker == "alexa" else "Google"
    return ToolResult(f"Asked {name}: '{command}'. (I can't see whether the device responded.)")
