"""Smart devices, controlled directly (no speaker in between): Tuya / Smart Life cloud and Home Assistant.

- Tuya: a free Tuya IoT cloud project with the owner's Smart Life app account linked (iot.tuya.com).
  Settings: tuya_region (in | eu | us | cn), tuya_access_id; the Access Secret is in Credential Manager.
- Home Assistant: settings.ha_url + a long-lived access token in Credential Manager.
Devices from both are matched by name ("bedroom light", "fan"). When nothing matches and an Alexa / Google
speaker is set up, the command is spoken to the speaker instead (agents/smarthome.py).
"""

from __future__ import annotations

import difflib
import hashlib
import hmac
import json
import logging
import re
import threading
import time
from urllib.parse import urlencode

import requests

from nova import secrets
from nova.core.tools import ToolResult, tool

log = logging.getLogger("nova.smarthome")

AGENT = "smarthome"
TUYA_SECRET = "tuya_access_secret"
HA_TOKEN = "home_assistant_token"
TUYA_HOSTS = {"in": "https://openapi.tuyain.com", "eu": "https://openapi.tuyaeu.com",
              "us": "https://openapi.tuyaus.com", "cn": "https://openapi.tuyacn.com"}
HA_DOMAINS = ("light", "switch", "fan", "climate", "cover", "media_player", "scene", "script", "input_boolean",
              "humidifier", "vacuum")
COLOURS = {"red": 0, "orange": 30, "yellow": 60, "green": 120, "cyan": 180, "blue": 240, "purple": 280,
           "pink": 320, "white": None, "warm": None}
CACHE_S = 60


class SmartHomeError(Exception):
    pass


def _settings():
    from nova.config import current

    return current()


# ------------------------------------------------------------------- Tuya


class Tuya:
    """Minimal Tuya OpenAPI client (HMAC-SHA256 request signing, token cached until it expires)."""

    def __init__(self, region: str, access_id: str, secret: str, http=None):
        self.base = TUYA_HOSTS.get(region, TUYA_HOSTS["in"])
        self.access_id, self.secret = access_id, secret
        self.http = http or requests.Session()
        self._token, self._expires = "", 0.0

    def _sign(self, method: str, path: str, body: str, t: str, token: str = "") -> str:
        content_hash = hashlib.sha256(body.encode()).hexdigest()
        string_to_sign = f"{method}\n{content_hash}\n\n{path}"
        message = self.access_id + token + t + string_to_sign
        return hmac.new(self.secret.encode(), message.encode(), hashlib.sha256).hexdigest().upper()

    def _request(self, method: str, path: str, params: dict | None = None, body: dict | None = None,
                 auth: bool = True) -> dict:
        if params:
            path = f"{path}?{urlencode(sorted(params.items()))}"
        token = self.token() if auth else ""
        data = json.dumps(body) if body is not None else ""
        t = str(int(time.time() * 1000))
        headers = {"client_id": self.access_id, "t": t, "sign_method": "HMAC-SHA256", "nonce": "",
                   "sign": self._sign(method, path, data, t, token), "Content-Type": "application/json"}
        if token:
            headers["access_token"] = token
        try:
            r = self.http.request(method, self.base + path, data=data or None, headers=headers, timeout=15)
            out = r.json()
        except (requests.RequestException, ValueError) as e:
            raise SmartHomeError(f"Tuya didn't answer ({type(e).__name__})") from e
        if not out.get("success"):
            raise SmartHomeError(f"Tuya: {out.get('msg') or out.get('code')}")
        return out.get("result")

    def token(self) -> str:
        if self._token and time.time() < self._expires - 60:
            return self._token
        res = self._request("GET", "/v1.0/token", {"grant_type": 1}, auth=False)
        self._token, self._expires = res["access_token"], time.time() + int(res.get("expire_time", 3600))
        return self._token

    def devices(self) -> list[dict]:
        out, last = [], ""
        for _ in range(10):
            params = {"size": 100} | ({"last_row_key": last} if last else {})
            res = self._request("GET", "/v1.0/iot-01/associated-users/devices", params)
            out += res.get("devices", [])
            last = res.get("last_row_key", "")
            if not res.get("has_more"):
                break
        return [{"backend": "tuya", "id": d["id"], "name": d.get("name", d["id"]), "online": d.get("online", True),
                 "status": {s["code"]: s["value"] for s in d.get("status", [])}, "category": d.get("category", "")}
                for d in out]

    def send(self, device_id: str, commands: list[dict]) -> None:
        self._request("POST", f"/v1.0/devices/{device_id}/commands", body={"commands": commands})


def tuya_commands(status: dict, action: str, value=None) -> list[dict]:
    """Tuya data-point commands for an action on a device with this status."""
    switch = next((c for c in ("switch_led", "switch_1", "switch", "switch_fan", "power") if c in status), None)
    if action in ("on", "off", "toggle"):
        if not switch:
            raise SmartHomeError("this device has no on/off switch")
        on = (not status.get(switch)) if action == "toggle" else action == "on"
        return [{"code": switch, "value": on}]
    if action == "brightness":
        code = next((c for c in ("bright_value_v2", "bright_value") if c in status), None)
        if not code:
            raise SmartHomeError("this device can't dim")
        lo, hi = (10, 1000) if code.endswith("v2") else (25, 255)
        pct = max(1, min(100, int(value)))
        cmds = [{"code": code, "value": int(lo + (hi - lo) * pct / 100)}]
        return ([{"code": switch, "value": True}] if switch else []) + cmds
    if action == "colour":
        name = str(value).lower().strip()
        if name not in COLOURS:
            raise SmartHomeError(f"I know these colours: {', '.join(COLOURS)}")
        if COLOURS[name] is None:
            return [{"code": "work_mode", "value": "white"}]
        code = "colour_data_v2" if "colour_data_v2" in status else "colour_data"
        scale = 1000 if code.endswith("v2") else 255
        return [{"code": "work_mode", "value": "colour"},
                {"code": code, "value": {"h": COLOURS[name], "s": scale, "v": scale}}]
    if action == "temperature":
        code = next((c for c in ("temp_set", "temp_set_f") if c in status), None)
        if not code:
            raise SmartHomeError("this device has no temperature setting")
        return [{"code": code, "value": int(value)}]
    if action == "speed":
        code = next((c for c in ("fan_speed_percent", "fan_speed") if c in status), None)
        if not code:
            raise SmartHomeError("this device has no speed setting")
        return [{"code": code, "value": int(value) if code == "fan_speed_percent" else str(value)}]
    raise SmartHomeError(f"unknown action {action}")


# --------------------------------------------------------- Home Assistant


class HomeAssistant:
    def __init__(self, url: str, token: str, http=None):
        self.url, self.http = url.rstrip("/"), http or requests.Session()
        self.headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

    def _call(self, method: str, path: str, body: dict | None = None):
        try:
            r = self.http.request(method, self.url + path, headers=self.headers, json=body, timeout=15)
        except requests.RequestException as e:
            raise SmartHomeError(f"Home Assistant isn't reachable at {self.url}") from e
        if r.status_code == 401:
            raise SmartHomeError("Home Assistant refused the token")
        if r.status_code >= 400:
            raise SmartHomeError(f"Home Assistant error {r.status_code}")
        return r.json() if r.content else None

    def devices(self) -> list[dict]:
        out = []
        for s in self._call("GET", "/api/states") or []:
            domain = s["entity_id"].split(".")[0]
            if domain in HA_DOMAINS:
                out.append({"backend": "ha", "id": s["entity_id"],
                            "name": s.get("attributes", {}).get("friendly_name") or s["entity_id"],
                            "online": s.get("state") != "unavailable", "status": {"state": s.get("state")},
                            "category": domain})
        return out

    def act(self, entity: str, action: str, value=None) -> None:
        domain = entity.split(".")[0]
        data: dict = {"entity_id": entity}
        if domain in ("scene", "script"):
            service = "turn_on"
        elif action in ("on", "off", "toggle"):
            service = {"on": "turn_on", "off": "turn_off", "toggle": "toggle"}[action]
            if domain == "cover":
                service = {"on": "open_cover", "off": "close_cover", "toggle": "toggle"}[action]
        elif action == "brightness":
            service, data["brightness_pct"] = "turn_on", max(1, min(100, int(value)))
        elif action == "colour":
            name = str(value).lower().strip()
            service = "turn_on"
            if name in ("white", "warm"):
                data["color_temp_kelvin"] = 2700 if name == "warm" else 5000
            else:
                data["color_name"] = name
        elif action == "temperature":
            domain, service, data["temperature"] = "climate", "set_temperature", float(value)
        elif action == "speed":
            domain, service, data["percentage"] = "fan", "set_percentage", int(value)
        else:
            raise SmartHomeError(f"unknown action {action}")
        self._call("POST", f"/api/services/{domain}/{service}", data)


# ------------------------------------------------------------- the agent

_cache: dict = {"at": 0.0, "devices": []}
_lock = threading.Lock()


def backends() -> list:
    s = _settings()
    out = []
    secret = secrets.get(TUYA_SECRET)
    if s.tuya_access_id and secret:
        out.append(Tuya(s.tuya_region, s.tuya_access_id, secret))
    token = secrets.get(HA_TOKEN)
    if s.ha_url and token:
        out.append(HomeAssistant(s.ha_url, token))
    return out


def configured() -> bool:
    s = _settings()
    return bool((s.tuya_access_id and secrets.get(TUYA_SECRET)) or (s.ha_url and secrets.get(HA_TOKEN)))


def all_devices(fresh: bool = False) -> tuple[list[dict], list[str]]:
    """(devices from every connected backend, problems)."""
    with _lock:
        if not fresh and _cache["devices"] and time.monotonic() - _cache["at"] < CACHE_S:
            return _cache["devices"], []
        devices, problems = [], []
        for b in backends():
            try:
                devices += b.devices()
            except SmartHomeError as e:
                problems.append(str(e))
        _cache.update(at=time.monotonic(), devices=devices)
        return devices, problems


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower())) - {"the", "my", "a", "light", "lights", "lamp"}


def find(devices: list[dict], name: str) -> list[dict]:
    """Devices matching a spoken name: exact, then all words contained, then close spelling."""
    want = name.lower().strip()
    exact = [d for d in devices if d["name"].lower() == want]
    if exact:
        return exact
    words = set(re.findall(r"[a-z0-9]+", want))
    contained = [d for d in devices if words and words <= set(re.findall(r"[a-z0-9]+", d["name"].lower()))]
    if contained:
        return contained
    core = _words(want)
    if core:
        partial = [d for d in devices if core <= _words(d["name"]) | set(re.findall(r"[a-z0-9]+", d["category"]))]
        if partial:
            return partial
    names = [d["name"].lower() for d in devices]
    close = difflib.get_close_matches(want, names, n=1, cutoff=0.6)
    return [d for d in devices if d["name"].lower() in close]


def _describe(d: dict) -> str:
    st = d["status"]
    on = st.get("state") if d["backend"] == "ha" else next(
        (("on" if st[c] else "off") for c in ("switch_led", "switch_1", "switch", "switch_fan", "power") if c in st), "")
    return f"{d['name']}{' - ' + str(on) if on else ''}{'' if d['online'] else ' (offline)'}"


@tool(
    "list_smart_devices",
    AGENT,
    "List the user's smart home devices (Tuya / Smart Life and Home Assistant) with their on/off state.",
    logged=False,
    available=configured,
)
def list_smart_devices() -> ToolResult:
    devices, problems = all_devices(fresh=True)
    if not devices:
        return ToolResult("No devices found." + (" " + "; ".join(problems) if problems else ""), ok=not problems)
    return ToolResult("\n".join(_describe(d) for d in devices) + ("\n" + "; ".join(problems) if problems else ""))


@tool(
    "control_device",
    AGENT,
    "Control a smart home device directly (lights, plugs, fans, AC, curtains, scenes): turn on/off/toggle, "
    "brightness 1-100, colour (red, blue, green, warm, white...), temperature, fan speed. `device` is the name "
    "the user says ('bedroom light', 'fan', 'all lights'). Use this before the speaker-based smart_home tool.",
    {"device": {"type": "string"},
     "action": {"type": "string", "enum": ["on", "off", "toggle", "brightness", "colour", "temperature", "speed"]},
     "value": {"type": "string", "description": "brightness %, colour name, temperature or speed"}},
    ["device", "action"],
    available=configured,
)
def control_device(device: str, action: str, value: str = "") -> ToolResult:
    devices, problems = all_devices()
    everything = device.lower().strip() in ("all lights", "all the lights", "every light", "lights")
    matches = ([d for d in devices if d["category"] in ("light", "dj", "dd", "fwd", "dc", "xdd")] if everything
               else find(devices, device))
    if not matches:
        if _speaker_fallback():
            from nova.agents.smarthome import smart_home

            return smart_home(f"{'turn ' + action if action in ('on', 'off') else action} {device} {value}".strip())
        names = ", ".join(d["name"] for d in devices[:15])
        return ToolResult(f"I couldn't find a device called '{device}'."
                          + (f" Devices: {names}." if names else "")
                          + (" " + "; ".join(problems) if problems else ""), ok=False)
    if len(matches) > 1 and not everything and len({d["name"] for d in matches}) > 1 and action != "off":
        return ToolResult(f"Which one: {', '.join(d['name'] for d in matches[:8])}?", ok=False)
    by = {b.__class__.__name__: b for b in backends()}
    done, failed = [], []
    for d in matches:
        try:
            if d["backend"] == "tuya":
                by["Tuya"].send(d["id"], tuya_commands(d["status"], action, value))
            else:
                by["HomeAssistant"].act(d["id"], action, value)
            done.append(d["name"])
        except (SmartHomeError, KeyError, ValueError) as e:
            failed.append(f"{d['name']}: {e}")
    _cache["at"] = 0.0  # states changed
    what = {"on": "turned on", "off": "turned off", "toggle": "switched", "brightness": f"set to {value}%",
            "colour": f"set to {value}", "temperature": f"set to {value}°", "speed": f"set to speed {value}"}[action]
    text = (f"{', '.join(done)} {what}." if done else "") + (" Failed: " + "; ".join(failed) if failed else "")
    return ToolResult(text.strip(), ok=bool(done))


def _speaker_fallback() -> bool:
    from nova.agents.smarthome import WAKE

    return _settings().smart_home_speaker in WAKE


def test_connection() -> str:
    """For the Accounts tab: how many devices each backend sees."""
    lines = []
    for b in backends():
        name = "Tuya / Smart Life" if isinstance(b, Tuya) else "Home Assistant"
        try:
            lines.append(f"{name}: connected, {len(b.devices())} devices")
        except SmartHomeError as e:
            lines.append(f"{name}: {e}")
    _cache["at"] = 0.0
    return "\n".join(lines) or "Not connected."
