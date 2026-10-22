"""Live Agent: real answers for things that change - weather, news and web search - with no API key.

Google Search grounding has no free quota on the owner's keys (429), so without these Nova could only open a
browser search. Sources: Open-Meteo (weather + place lookup), Google News RSS (headlines), Bing results page +
Wikipedia API (web search). The model reads the results and answers; web_fetch (plug-in) can open a page.
"""

from __future__ import annotations

import datetime as dt
import html
import logging
import re
import xml.etree.ElementTree as ET
from urllib.parse import quote

import requests

from nova.core.tools import ToolResult, tool

log = logging.getLogger("nova.live")

AGENT = "web"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/130.0 Safari/537.36", "Accept-Language": "en-IN,en;q=0.9"}
WIKI_UA = {"User-Agent": "NovaAssistant/1.0 (personal voice assistant)"}
TIMEOUT = 15

_STOP = {"the", "and", "for", "what", "who", "when", "where", "which", "how", "is", "are", "was", "were", "of", "in",
         "on", "a", "an", "to", "today", "latest", "current", "price", "now"}


WMO = {0: "clear sky", 1: "mainly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "freezing fog",
       51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
       61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
       71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "light showers", 81: "showers",
       82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorm",
       96: "thunderstorm with hail", 99: "thunderstorm with heavy hail"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<.*?>", "", s or ""))).strip()


def _here() -> str:
    """The PC's city from its public IP (used when no place is named)."""
    try:
        return requests.get("https://ipapi.co/json/", headers=UA, timeout=8).json().get("city") or ""
    except (requests.RequestException, ValueError):
        return ""


def _place(name: str) -> dict | None:
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": name, "count": 5, "language": "en"}, timeout=TIMEOUT)
    results = r.json().get("results") or []
    if not results:
        return None
    india = [p for p in results if p.get("country_code") == "IN"]  # the owner is in India: prefer Indian places
    return (india or results)[0]


@tool(
    "get_weather",
    AGENT,
    "Current weather and the forecast for today and the next days, for any city or place (default: where the "
    "PC is). Use for weather, temperature, rain, 'should I take an umbrella', mausam.",
    {"place": {"type": "string", "description": "City or place, e.g. Pune; empty = the user's current city"},
     "days": {"type": "integer", "description": "Forecast days, 1-7 (default 3)"}},
    logged=False,
)
def get_weather(place: str = "", days: int = 3) -> ToolResult:
    try:
        name = place.strip() or _here() or "Pune"
        p = _place(name)
        if p is None:
            return ToolResult(f"I couldn't find a place called {name}.", ok=False)
        r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=TIMEOUT, params={
            "latitude": p["latitude"], "longitude": p["longitude"], "timezone": "auto",
            "forecast_days": max(1, min(int(days or 3), 7)),
            "current": "temperature_2m,apparent_temperature,relative_humidity_2m,weather_code,wind_speed_10m,precipitation",
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,sunrise,sunset",
        })
        w = r.json()
    except (requests.RequestException, ValueError) as e:
        return ToolResult(f"Weather service unreachable ({type(e).__name__}).", ok=False)
    c, d = w["current"], w["daily"]
    where = ", ".join(x for x in (p.get("name"), p.get("admin1"), p.get("country")) if x)
    lines = [f"Weather in {where} (now, {c['time'].replace('T', ' ')} local): {WMO.get(c['weather_code'], 'unknown')}, "
             f"{c['temperature_2m']}°C (feels {c['apparent_temperature']}°C), humidity {c['relative_humidity_2m']}%, "
             f"wind {c['wind_speed_10m']} km/h, rain now {c['precipitation']} mm."]
    for i, day in enumerate(d["time"]):
        label = "Today" if i == 0 else "Tomorrow" if i == 1 else dt.date.fromisoformat(day).strftime("%A %d %b")
        lines.append(f"{label}: {WMO.get(d['weather_code'][i], '?')}, {d['temperature_2m_min'][i]}–"
                     f"{d['temperature_2m_max'][i]}°C, rain chance {d['precipitation_probability_max'][i]}%"
                     + (f", sunrise {d['sunrise'][i][-5:]}, sunset {d['sunset'][i][-5:]}" if i == 0 else ""))
    return ToolResult("\n".join(lines) + "\n(source: Open-Meteo)")


@tool(
    "get_news",
    AGENT,
    "Today's real news headlines from Google News (India). Optionally on a topic (cricket, ISRO, stock market, a "
    "city, a company). Use for news, headlines, khabar, samachar, 'what's happening'.",
    {"topic": {"type": "string", "description": "Topic or empty for top stories"},
     "hindi": {"type": "boolean", "description": "Hindi headlines"}},
    logged=False,
)
def get_news(topic: str = "", hindi: bool = False) -> ToolResult:
    lang = "hl=hi&gl=IN&ceid=IN:hi" if hindi else "hl=en-IN&gl=IN&ceid=IN:en"
    url = (f"https://news.google.com/rss/search?q={quote(topic.strip())}&{lang}" if topic.strip()
           else f"https://news.google.com/rss?{lang}")
    try:
        root = ET.fromstring(requests.get(url, headers=UA, timeout=TIMEOUT).content)
    except (requests.RequestException, ET.ParseError) as e:
        return ToolResult(f"News service unreachable ({type(e).__name__}).", ok=False)
    items = []
    for it in root.iter("item"):
        title, when = it.findtext("title") or "", it.findtext("pubDate") or ""
        try:
            age = dt.datetime.now(dt.timezone.utc) - dt.datetime.strptime(when, "%a, %d %b %Y %H:%M:%S %Z").replace(
                tzinfo=dt.timezone.utc)
        except ValueError:
            age = dt.timedelta(0)
        items.append((age, title, when))
    if not items:
        return ToolResult("No headlines found.")
    fresh = [i for i in items if i[0] < dt.timedelta(days=2)]
    pick = (fresh if len(fresh) >= 3 else items)[:12]
    return ToolResult(f"Headlines ({'topic: ' + topic if topic.strip() else 'top stories'}, Google News):\n"
                      + "\n".join(f"{n}. {t} ({w})" for n, (_, t, w) in enumerate(pick, 1)))


def _real_url(url: str) -> str:
    """Bing wraps results as bing.com/ck/a?...&u=a1<base64url of the real address>."""
    import base64
    from urllib.parse import parse_qs, urlparse

    u = parse_qs(urlparse(url).query).get("u", [""])[0]
    if u.startswith("a1"):
        try:
            b = u[2:]
            return base64.urlsafe_b64decode(b + "=" * (-len(b) % 4)).decode("utf-8")
        except (ValueError, UnicodeDecodeError):
            pass
    return url


def duckduckgo(query: str, limit: int = 6) -> list[dict]:
    """DuckDuckGo's results page read through r.jina.ai (free reader; DuckDuckGo blocks direct scripted requests)."""
    from urllib.parse import unquote

    r = requests.get("https://r.jina.ai/https://html.duckduckgo.com/html/?q=" + quote(query), timeout=40)
    r.raise_for_status()
    out = []
    for block in r.text.split("\n## [")[1:]:
        if "](" not in block:
            continue
        m = re.search(r"uddg=([^&)\s]+)", block)
        snippets = [ln[1:ln.rfind("](")] for ln in block.splitlines()
                    if ln.startswith("[") and not ln.startswith(("[!", "[]")) and "](" in ln]
        if m:
            out.append({"title": block[:block.index("](")].replace("**", "").strip(), "url": unquote(m.group(1)),
                        "snippet": (snippets[-1] if snippets else "").replace("**", "")})
        if len(out) >= limit:
            break
    return out


def _on_topic(query: str, results: list[dict]) -> list[dict]:
    """Bing sometimes answers scripted requests with unrelated pages ("Area 51" for an EV question) - drop those."""
    words = {w for w in re.findall(r"\w+", query.lower()) if len(w) > 2 and w not in _STOP}
    if not words:
        return results
    need = 1 if len(words) < 3 else 2
    return [r for r in results if len(words & set(re.findall(r"\w+", (r["title"] + " " + r["snippet"]).lower()))) >= need]


def search(query: str, limit: int = 6) -> list[dict]:
    """Best available web results: DuckDuckGo first, Bing (on-topic results only) as the fallback."""
    try:
        results = duckduckgo(query, limit)
        if results:
            return results
    except requests.RequestException as e:
        log.info("duckduckgo search failed: %s", e)
    return _on_topic(query, bing(query, limit))


def bing(query: str, limit: int = 6) -> list[dict]:
    r = requests.get(f"https://www.bing.com/search?q={quote(query)}&form=QBLH&setlang=en-IN&cc=IN", headers=UA,
                     timeout=TIMEOUT)
    out = []
    for block in r.text.split('<li class="b_algo"')[1:]:
        a = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        p = re.search(r"<p[^>]*>(.*?)</p>", block, re.S) or re.search(r'class="b_lineclamp\d"[^>]*>(.*?)</', block, re.S)
        if a:
            out.append({"title": _clean(a.group(2)), "url": _real_url(html.unescape(a.group(1))),
                        "snippet": _clean(p.group(1) if p else "")})
        if len(out) >= limit:
            break
    return out




def excerpt(url: str, query: str, sentences: int = 5) -> str:
    """The sentences of a page that share the most words with the query (so one search is usually enough)."""
    r = requests.get(url, headers=UA, timeout=8)
    if "html" not in r.headers.get("content-type", ""):
        return ""
    text = re.sub(r"(?is)<(script|style|noscript|svg|header|footer|nav)[^>]*>.*?</\1>", " ", r.text)
    text = _clean(re.sub(r"(?i)<br\s*/?>|</(p|div|li|h\d|tr)>", ". ", text))
    words = {w for w in re.findall(r"\w+", query.lower()) if len(w) > 2 and w not in _STOP}
    parts = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text) if 30 < len(s.strip()) < 400]
    scored = sorted(((len(words & set(re.findall(r"\w+", s.lower()))), i) for i, s in enumerate(parts)), reverse=True)
    keep = sorted(i for score, i in scored[:sentences] if score >= max(1, len(words) // 2))
    return " ".join(parts[i] for i in keep)[:1200]


def wikipedia(query: str) -> str:
    s = requests.get("https://en.wikipedia.org/w/api.php", headers=WIKI_UA, timeout=TIMEOUT, params={
        "action": "query", "list": "search", "srsearch": query, "format": "json", "srlimit": 1}).json()
    hits = s.get("query", {}).get("search") or []
    if not hits:
        return ""
    title = hits[0]["title"]
    e = requests.get(f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(title.replace(' ', '_'))}",
                     headers=WIKI_UA, timeout=TIMEOUT).json()
    return f"{title}: {e.get('extract', '')[:900]}"


@tool(
    "search_web",
    AGENT,
    "Search the internet and get the top results with snippets (Bing) plus a Wikipedia summary. Use for anything "
    "current or factual you aren't sure of: scores and match results, prices (petrol, gold, shares), people, "
    "events, product info, opening hours, 'latest...'. Then answer from the results (use web_fetch to read a "
    "page when the snippets aren't enough). Don't just open a browser search.",
    {"query": {"type": "string", "description": "Search words, e.g. 'IPL 2026 final winner'"}},
    ["query"],
    logged=False,
)
def search_web(query: str) -> ToolResult:
    lines = []
    try:
        results = search(query)
    except requests.RequestException as e:
        results = []
        log.info("web search failed: %s", e)
    for n, r in enumerate(results, 1):
        lines.append(f"{n}. {r['title']} - {r['snippet']} [{r['url']}]")
    from concurrent.futures import ThreadPoolExecutor

    def read(r):
        try:
            return r["url"], excerpt(r["url"], query)
        except requests.RequestException:
            return r["url"], ""
    with ThreadPoolExecutor(max_workers=3) as pool:
        for url, text in pool.map(read, results[:3]):
            if text:
                lines.append(f"From {url}: {text}")
    try:
        wiki = wikipedia(query)
    except (requests.RequestException, ValueError):
        wiki = ""
    if wiki:
        lines.append(f"Wikipedia: {wiki}")
    if not lines:
        return ToolResult("The search found nothing (or the internet is down).", ok=False)
    return ToolResult(f"Search results for '{query}' ({dt.date.today():%d %b %Y}):\n" + "\n".join(lines))
