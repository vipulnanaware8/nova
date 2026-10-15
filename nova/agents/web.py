"""Web/Browser Agent.

Web search and page reading use Claude's server-side web_search / web_fetch tools
(declared in the orchestrator); this module covers opening things in the browser.
"""

from __future__ import annotations

import webbrowser
from urllib.parse import quote_plus

from nova.core.tools import ToolResult, tool

AGENT = "web"


@tool(
    "open_url",
    AGENT,
    "Open a web page in the user's default browser.",
    {"url": {"type": "string"}},
    ["url"],
)
def open_url(url: str) -> ToolResult:
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    webbrowser.open(url)
    return ToolResult(f"Opened {url}.")


@tool(
    "open_web_search",
    AGENT,
    "Open a search results page in the browser (Google, YouTube, Maps, Amazon, Wikipedia) "
    "when the user wants to see the results themselves.",
    {
        "query": {"type": "string"},
        "site": {"type": "string", "enum": ["google", "youtube", "maps", "amazon", "wikipedia"]},
    },
    ["query", "site"],
)
def open_web_search(query: str, site: str) -> ToolResult:
    q = quote_plus(query)
    urls = {
        "google": f"https://www.google.com/search?q={q}",
        "youtube": f"https://www.youtube.com/results?search_query={q}",
        "maps": f"https://www.google.com/maps/search/{q}",
        "amazon": f"https://www.amazon.in/s?k={q}",
        "wikipedia": f"https://en.wikipedia.org/w/index.php?search={q}",
    }
    webbrowser.open(urls[site])
    return ToolResult(f"Opened {site} results for '{query}'.")
