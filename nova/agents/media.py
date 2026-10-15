"""Media Agent: system media keys, YouTube and Spotify playback."""

from __future__ import annotations

import ctypes
import os
import re
import webbrowser
from urllib.parse import quote, quote_plus

import requests

from nova.core.tools import ToolResult, tool

AGENT = "media"

_VK = {"play_pause": 0xB3, "next": 0xB0, "previous": 0xB1, "stop": 0xB2}
_KEYEVENTF_KEYUP = 0x0002


def _press(vk: int) -> None:
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk, 0, _KEYEVENTF_KEYUP, 0)


@tool(
    "media_control",
    AGENT,
    "Control whatever media is playing (Spotify, YouTube in browser, any player) using media keys.",
    {"action": {"type": "string", "enum": sorted(_VK)}},
    ["action"],
)
def media_control(action: str) -> ToolResult:
    _press(_VK[action])
    return ToolResult(f"Sent {action.replace('_', '/')}.")


@tool(
    "play_on_youtube",
    AGENT,
    "Find a song or video on YouTube and start playing the top result in the browser.",
    {"query": {"type": "string"}},
    ["query"],
)
def play_on_youtube(query: str) -> ToolResult:
    try:
        html = requests.get(
            f"https://www.youtube.com/results?search_query={quote_plus(query)}",
            headers={"Accept-Language": "en"},
            timeout=8,
        ).text
        m = re.search(r'"videoId":"([\w-]{11})"', html)
    except requests.RequestException:
        m = None
    if m:
        webbrowser.open(f"https://www.youtube.com/watch?v={m.group(1)}")
        return ToolResult(f"Playing '{query}' on YouTube.")
    webbrowser.open(f"https://www.youtube.com/results?search_query={quote_plus(query)}")
    return ToolResult(f"Opened YouTube results for '{query}'.")


@tool(
    "play_on_spotify",
    AGENT,
    "Open Spotify search for a song, artist or playlist (requires the Spotify app).",
    {"query": {"type": "string"}},
    ["query"],
)
def play_on_spotify(query: str) -> ToolResult:
    try:
        os.startfile(f"spotify:search:{quote(query)}")
        return ToolResult(f"Searching Spotify for '{query}'. Press play or say 'play' to start.")
    except OSError:
        webbrowser.open(f"https://open.spotify.com/search/{quote(query)}")
        return ToolResult(f"Opened Spotify web search for '{query}'.")
