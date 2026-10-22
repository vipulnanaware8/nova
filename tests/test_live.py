"""Live answers without API keys: weather (Open-Meteo), news (Google News RSS), web search (Bing + Wikipedia)."""

from __future__ import annotations

import base64
from types import SimpleNamespace

from nova.agents import live
from nova.config import Settings
from nova.core.actionlog import ActionLog
from tests.test_core import FakeClient, msg, text_block, tool_block


def resp(json=None, text="", content=b"", ctype="text/html"):
    return SimpleNamespace(json=lambda: json, text=text, content=content, headers={"content-type": ctype},
                           raise_for_status=lambda: None)


def test_weather_prefers_indian_place(monkeypatch):
    def get(url, params=None, **k):
        if "geocoding" in url:
            return resp({"results": [{"name": "Pune", "country_code": "US", "latitude": 1, "longitude": 1},
                                     {"name": "Pune", "admin1": "Maharashtra", "country": "India",
                                      "country_code": "IN", "latitude": 18.5, "longitude": 73.8}]})
        assert params["latitude"] == 18.5
        return resp({"current": {"time": "2026-10-16T12:30", "temperature_2m": 32.6, "apparent_temperature": 34,
                                 "relative_humidity_2m": 29, "weather_code": 3, "wind_speed_10m": 6, "precipitation": 0},
                     "daily": {"time": ["2026-10-16", "2026-10-17"], "weather_code": [3, 61],
                               "temperature_2m_min": [23, 22], "temperature_2m_max": [33, 31],
                               "precipitation_probability_max": [0, 70], "sunrise": ["2026-10-16T06:28"] * 2,
                               "sunset": ["2026-10-16T18:11"] * 2}})
    monkeypatch.setattr(live.requests, "get", get)
    out = live.get_weather("Pune", 2).text
    assert "Maharashtra" in out and "32.6°C" in out and "overcast" in out
    assert "Tomorrow: light rain" in out and "70%" in out


def test_news_parses_google_rss(monkeypatch):
    rss = (b"<rss><channel><item><title>India wins series - BBC</title><pubDate>Fri, 16 Oct 2026 04:04:38 GMT"
           b"</pubDate></item><item><title>Sensex up - ET</title><pubDate>bad date</pubDate></item></channel></rss>")
    seen = {}
    monkeypatch.setattr(live.requests, "get", lambda url, **k: (seen.setdefault("url", url), resp(content=rss))[1])
    out = live.get_news("cricket").text
    assert "1. India wins series - BBC" in out and "Sensex up" in out
    assert "rss/search?q=cricket" in seen["url"]


def test_search_web_decodes_bing_links_and_reads_pages(monkeypatch):
    real = "https://www.cricbuzz.com/ipl-2026-final"
    link = "https://www.bing.com/ck/a?!&&p=x&u=a1" + base64.urlsafe_b64encode(real.encode()).decode().rstrip("=")
    bing_html = (f'<li class="b_algo"><h2><a href="{link}">IPL 2026 final</a></h2><p>RCB beat GT</p></li>'
                 '<li class="b_algo"><h2><a href="https://example.com/x">Other</a></h2><p>stuff</p></li>')
    page = ("<html><script>junk()</script><p>Royal Challengers Bengaluru won the IPL 2026 final against Gujarat "
            "Titans by five wickets in Ahmedabad.</p><p>Unrelated sentence about the weather and the stadium food.</p>")

    def get(url, params=None, headers=None, timeout=None):
        if "bing.com" in url:
            return resp(text=bing_html)
        if "w/api.php" in url:
            return resp({"query": {"search": [{"title": "2026 Indian Premier League"}]}})
        if "rest_v1" in url:
            return resp({"extract": "The 2026 IPL was the 19th edition."})
        return resp(text=page)
    monkeypatch.setattr(live.requests, "get", get)
    out = live.search_web("IPL 2026 final winner").text
    assert f"[{real}]" in out and "RCB beat GT" in out
    assert f"From {real}: Royal Challengers Bengaluru won the IPL 2026 final" in out and "junk" not in out
    assert "Wikipedia: 2026 Indian Premier League: The 2026 IPL was the 19th edition." in out


def test_search_is_capped_per_question(tmp_path, monkeypatch):
    # regression: the lite model re-searched 7-11 times for one question (54-65 s)
    from nova.core.assistant import Assistant

    calls = []
    from nova.core.tools import REGISTRY
    monkeypatch.setattr(REGISTRY["search_web"], "fn", lambda query: (calls.append(query), "results")[1])
    a = Assistant(Settings(), ActionLog(tmp_path / "a.db"), "sk-ant-test", lambda q: True, lambda *x: None)
    a.provider.client = FakeClient([msg("tool_use", tool_block("search_web", {"query": f"q{i}"}, f"t{i}"))
                                    for i in range(5)] + [msg("end_turn", text_block("Petrol is ₹105."))])
    assert a.handle("petrol price in Pune today", "typed") == "Petrol is ₹105."
    assert calls == ["q0", "q1", "q2"]
    last = a.provider.client.requests[-1]["messages"][-1]["content"][0]
    assert "Search limit reached" in last["content"]


def test_prompt_says_answer_instead_of_opening_browser(tmp_path):
    from nova.core.assistant import Assistant

    a = Assistant(Settings(provider="gemini"), ActionLog(tmp_path / "a.db"), "AIza-test", lambda q: True,
                  lambda *x: None)
    system = a._system()
    assert "search_web" in system and "get_weather" in system and "never just open a browser search" in system


def test_duckduckgo_first_and_off_topic_bing_dropped(monkeypatch):
    # regression: Bing answered an EV-scooter search with "Area 51" / ChatGPT pages after many scripted requests
    ddg_md = ("Title: x\n\n## [Best EV scooters under 1.5 lakh](https://duckduckgo.com/l/?uddg=https%3A%2F%2Fwww.zigwheels.com%2Fev&rut=1)\n\n"
              "[![Image 1](https://ico)](https://duckduckgo.com/l/?uddg=x)\n\n[Ather, Ola and TVS compared **2026**](https://duckduckgo.com/l/?uddg=x)\n")
    monkeypatch.setattr(live.requests, "get", lambda url, **k: resp(text=ddg_md))
    out = live.search("best electric scooters under 1.5 lakh")
    assert out == [{"title": "Best EV scooters under 1.5 lakh", "url": "https://www.zigwheels.com/ev",
                    "snippet": "Ather, Ola and TVS compared 2026"}]
    junk = [{"title": "Area 51 - Wikipedia", "url": "u", "snippet": "a military base"},
            {"title": "Electric scooters under 1.5 lakh", "url": "v", "snippet": "best picks"}]
    assert [r["url"] for r in live._on_topic("best electric scooters under 1.5 lakh", junk)] == ["v"]
