"""Paste-any-key: detection, online check, OpenAI-compatible provider, and switching to the next key."""

from __future__ import annotations

import json

import pytest
import requests

from nova.config import Settings
from nova.core import aikeys
from nova.core.providers import ProviderError, create_provider
from nova.core.providers import openai_compat
from nova.core.providers.base import Step
from nova.core.tools import ToolResult


class FakeResp:
    def __init__(self, status: int, data: dict | None = None, text: str = ""):
        self.status_code = status
        self._data = data or {}
        self.text = text or json.dumps(self._data)

    def json(self):
        return self._data


def _reply(content="", calls=None):
    msg = {"role": "assistant", "content": content}
    if calls:
        msg["tool_calls"] = calls
    return FakeResp(200, {"choices": [{"message": msg, "finish_reason": "stop"}],
                          "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


@pytest.fixture
def store(monkeypatch):
    """Fake Credential Manager (never touches the real keys)."""
    vault: dict[str, str] = {}
    monkeypatch.setattr(aikeys.secrets, "get", lambda n: vault.get(n))
    monkeypatch.setattr(aikeys.secrets, "set", lambda n, v: vault.__setitem__(n, v))
    monkeypatch.setattr(aikeys.secrets, "delete", lambda n: vault.pop(n, None))
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    return vault


@pytest.fixture
def settings(monkeypatch):
    s = Settings()
    s.provider = "gemini"
    s.save = lambda: None  # never write the real settings.json
    monkeypatch.setattr("nova.core.usage.record", lambda *a, **k: None)
    monkeypatch.setattr(openai_compat.time, "sleep", lambda s: None)
    return s


# ---------------------------------------------------------------- detection

@pytest.mark.parametrize("key,provider", [
    ("sk-ant-api03-abcdefghijklmnop", "claude"),
    ("AIzaSyAbcdefghijklmnopqrstuvw", "gemini"),
    ("AQ.Ab8RN6abcdefghijklmnop", "gemini"),
    ("sk-proj-abcdefghijklmnopqrst", "openai"),
    ("sk-or-v1-abcdefghijklmnopqrst", "openrouter"),
    ("nvapi-abcdefghijklmnopqrst", "nvidia"),
    ("gsk_abcdefghijklmnopqrstuv", "groq"),
    ("xai-abcdefghijklmnopqrstuv", "xai"),
    ("pplx-abcdefghijklmnopqrstu", "perplexity"),
    ("csk-abcdefghijklmnopqrstuv", "cerebras"),
    ("hf_abcdefghijklmnopqrstuvw", "huggingface"),
    ("fw_abcdefghijklmnopqrstuvw", "fireworks"),
    ("tgp_v1_abcdefghijklmnopqrst", "together"),
])
def test_key_format_detection(key, provider):
    assert aikeys.candidates(key)[0] == provider


def test_ambiguous_sk_key_is_checked_online(monkeypatch):
    """Plain sk-... is OpenAI or DeepSeek: the one that accepts the key wins."""
    def get(url, headers=None, params=None, timeout=None):
        if "openai.com" in url:
            return FakeResp(401, text="bad key")
        return FakeResp(200, {"data": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]})

    monkeypatch.setattr(aikeys.requests, "get", get)
    assert aikeys.identify("sk-0123456789abcdef0123456789abcdef") == ("deepseek", "deepseek-chat")


def test_rejected_key_gives_friendly_error(monkeypatch):
    monkeypatch.setattr(aikeys.requests, "get", lambda *a, **k: FakeResp(401, text="no"))
    with pytest.raises(aikeys.KeyError_, match="didn't accept"):
        aikeys.identify("gsk_abcdefghijklmnopqrstuvwxyz")


def test_no_internet_while_checking(monkeypatch):
    def get(*a, **k):
        raise requests.ConnectionError("down")

    monkeypatch.setattr(aikeys.requests, "get", get)
    with pytest.raises(aikeys.KeyError_, match="internet"):
        aikeys.identify("gsk_abcdefghijklmnopqrstuvwxyz")


def test_model_choice_prefers_list_order_and_dated_ids():
    spec = aikeys.SPECS["openai"]
    assert aikeys.choose_model(spec, ["gpt-4o", "gpt-4.1-mini-2025-04-14"]) == "gpt-4.1-mini-2025-04-14"
    assert aikeys.choose_model(spec, []) == spec.models[0]


def test_add_remove_promote_order(store, settings, monkeypatch):
    models = {"groq.com": [{"id": "llama-3.3-70b-versatile"}], "nvidia.com": [{"id": "meta/llama-3.3-70b-instruct"}]}
    monkeypatch.setattr(aikeys.requests, "get", lambda url, **k: FakeResp(
        200, {"data": next(v for h, v in models.items() if h in url)}))
    store[aikeys.secret_name("gemini")] = "AIzaOldKey0123456789"  # key saved by an older Nova
    aikeys.add(settings, "nvapi-abcdefghijklmnopqrst")
    aikeys.add(settings, "gsk_abcdefghijklmnopqrstuvwx")
    order = [e["provider"] for e in aikeys.entries(settings)]
    assert order == ["groq", "nvidia", "gemini"] and settings.provider == "groq"
    aikeys.promote(settings, "gemini")
    assert [e["provider"] for e in aikeys.entries(settings)][0] == "gemini"
    aikeys.remove(settings, "gemini")
    assert [e["provider"] for e in aikeys.entries(settings)] == ["groq", "nvidia"]
    assert settings.provider == "groq"


# ---------------------------------------------------------------- OpenAI-compatible provider

def test_create_provider_for_openai_style_keys(settings):
    p = create_provider(settings, "gsk_x", lambda: None, "groq", "llama-3.3-70b-versatile")
    assert isinstance(p, openai_compat.OpenAICompatProvider)
    assert p.name == "groq" and p.spec.base_url.startswith("https://api.groq.com")


def test_tool_call_round_trip(settings, monkeypatch):
    sent = []
    replies = [_reply(calls=[{"id": "c1", "type": "function",
                              "function": {"name": "get_time", "arguments": "{\"zone\": \"IST\"}"}}]),
               _reply("It's 5 pm.")]

    def post(url, json=None, headers=None, timeout=None):
        sent.append(json)
        assert url == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert headers["Authorization"] == "Bearer nvapi-x"
        return replies.pop(0)

    monkeypatch.setattr(openai_compat.requests, "post", post)
    p = openai_compat.OpenAICompatProvider(settings, "nvapi-x", spec=aikeys.SPECS["nvidia"])
    p.add_user("what time is it")
    step = p.step("sys", [])
    assert step.tool_calls[0].name == "get_time" and step.tool_calls[0].args == {"zone": "IST"}
    p.add_tool_results([(step.tool_calls[0], ToolResult("17:00"))])
    step = p.step("sys", [])
    assert step.text == "It's 5 pm."
    last = sent[1]["messages"]
    assert last[0] == {"role": "system", "content": "sys"}
    assert last[-1] == {"role": "tool", "tool_call_id": "c1", "content": "17:00"}
    assert last[-2]["tool_calls"][0]["id"] == "c1"


def test_unavailable_model_falls_through(settings, monkeypatch):
    models = []
    spec = aikeys.SPECS["nvidia"]

    def post(url, json=None, headers=None, timeout=None):
        models.append(json["model"])
        if json["model"] == spec.models[0]:
            return FakeResp(404, text="model not found")
        return _reply("hi")

    monkeypatch.setattr(openai_compat.requests, "post", post)
    p = openai_compat.OpenAICompatProvider(settings, "nvapi-x", spec=spec)
    p.add_user("hi")
    assert p.step("sys", []).text == "hi"
    assert models[0] == spec.models[0] and models.count(spec.models[0]) == 1


@pytest.mark.parametrize("status,kind", [(401, "auth"), (402, "rate_limit"), (429, "rate_limit")])
def test_errors_map_to_kinds(settings, monkeypatch, status, kind):
    monkeypatch.setattr(openai_compat.requests, "post", lambda *a, **k: FakeResp(status, text="no"))
    p = openai_compat.OpenAICompatProvider(settings, "k", spec=aikeys.SPECS["groq"])
    p.add_user("hi")
    with pytest.raises(ProviderError) as e:
        p.step("sys", [])
    assert e.value.kind == kind


def test_network_drop_is_connection_error(settings, monkeypatch):
    def post(*a, **k):
        raise requests.ConnectionError("wifi gone")

    monkeypatch.setattr(openai_compat.requests, "post", post)
    p = openai_compat.OpenAICompatProvider(settings, "k", spec=aikeys.SPECS["groq"])
    p.add_user("hi")
    with pytest.raises(ProviderError) as e:
        p.step("sys", [])
    assert e.value.kind == "connection"


def test_no_tools_sent_to_providers_without_function_calling(settings, monkeypatch):
    from nova.core.tools import REGISTRY, load_all_agents

    load_all_agents()
    sent = []
    monkeypatch.setattr(openai_compat.requests, "post",
                        lambda url, json=None, **k: (sent.append(json), _reply("ok"))[1])
    p = openai_compat.OpenAICompatProvider(settings, "pplx-x", spec=aikeys.SPECS["perplexity"])
    p.add_user("hi")
    p.step("sys", list(REGISTRY.values())[:3])
    assert "tools" not in sent[0]


def test_nvidia_usage_is_free(settings):
    from nova.core import usage

    assert usage.cost_inr("meta/llama-3.3-70b-instruct", 1000, 1000, settings) == 0.0


# ---------------------------------------------------------------- switching to the next key

class ScriptedProvider:
    """Stands in for a real provider: fails with `error` or answers `text`."""

    def __init__(self, name, error=None, text=""):
        self.name, self.error, self.text = name, error, text
        self.messages = []
        self.model_override = None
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


def _assistant(tmp_path, monkeypatch, settings, behaviour):
    from nova.core import assistant as assistant_mod
    from nova.core.actionlog import ActionLog

    made = []

    def fake_create(s, key, check_cancel, provider=None, model=""):
        p = ScriptedProvider(provider or "?", *behaviour[provider or "?"])
        made.append(p.name)
        return p

    monkeypatch.setattr(assistant_mod, "create_provider", fake_create)
    settings.instant_commands = False
    settings.provider = "groq"
    events = []
    chain = [{"provider": p, "model": "", "key": "k-" + p} for p in behaviour]
    a = assistant_mod.Assistant(settings, ActionLog(tmp_path / "a.db"), "k", lambda q: True,
                                lambda kind, data: events.append((kind, data)), chain=chain)
    return a, made, events


@pytest.mark.parametrize("kind", ["auth", "rate_limit", "overloaded", "other"])
def test_failing_key_switches_to_next(tmp_path, monkeypatch, settings, kind):
    a, made, events = _assistant(tmp_path, monkeypatch, settings,
                                 {"groq": (kind,), "nvidia": (None, "Hello from NVIDIA")})
    assert a.handle("tell me a joke about cats please") == "Hello from NVIDIA"
    assert made == ["groq", "nvidia"]
    assert ("provider_switch", {"from": "groq", "to": "nvidia"}) in events


def test_all_keys_failing_gives_message(tmp_path, monkeypatch, settings):
    a, made, _ = _assistant(tmp_path, monkeypatch, settings, {"groq": ("rate_limit",), "nvidia": ("auth",)})
    reply = a.handle("tell me a joke about cats please")
    assert made == ["groq", "nvidia"] and "invalid" in reply.lower()


def test_no_internet_does_not_burn_through_keys(tmp_path, monkeypatch, settings):
    settings.offline_enabled = False
    a, made, _ = _assistant(tmp_path, monkeypatch, settings, {"groq": ("connection",), "nvidia": (None, "x")})
    reply = a.handle("tell me a joke about cats please")
    assert made == ["groq"] and "internet" in reply.lower()


# ---------------------------------------------------------------- earlier regression

def test_tts_stop_closes_edge_stream(monkeypatch):
    """Regression: stopping speech mid-stream left edge-tts's session open (asyncio errors in nova.log)."""
    import asyncio
    import sys
    import types

    from nova.voice.tts import TextToSpeech

    closed = []

    class FakeCommunicate:
        def __init__(self, *a, **k):
            pass

        async def stream(self):
            try:
                yield {"type": "audio", "data": b"x"}
                yield {"type": "audio", "data": b"y"}
            finally:
                closed.append(True)

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=FakeCommunicate))
    monkeypatch.setitem(sys.modules, "miniaudio", types.SimpleNamespace(
        SampleFormat=types.SimpleNamespace(SIGNED16=1),
        decode=lambda *a, **k: types.SimpleNamespace(samples=b"")))
    tts = TextToSpeech({"en": "v"})
    tts._stop.set()
    asyncio.run(tts._edge_synthesize("hi", "v"))
    assert closed == [True]


def test_nvidia_uses_current_nim_models_and_routes_hard_jobs(monkeypatch):
    # regression: the llama-3.x NIMs Nova preferred were retired from build.nvidia.com
    from nova.config import Settings
    from nova.core import aikeys as ak
    from nova.core import usage

    models = ak.SPECS["nvidia"].models
    assert models[0] == "nvidia/nemotron-3.5-super-vl-120b-a12b" and "nvidia/nemotron-3.5-lightning-30b-a3b" in models
    assert not any(m.startswith("meta/llama-3") for m in models)
    import importlib

    usage = importlib.reload(usage)  # conftest swaps pick_model out; a reload gives the real one back
    monkeypatch.setattr(usage, "over_budget", lambda settings: False)
    s = Settings(smart_routing=True)
    assert usage.pick_model(s, "nvidia", "research the best phones and make a report") == \
        "nvidia/nemotron-3.5-super-vl-120b-a12b"
    assert usage.pick_model(s, "nvidia", "what time is it") is None  # everyday: the key's fast default model


def test_retired_model_names_are_not_first_choice():
    # Groq shut down llama-3.3-70b-versatile (Aug 2026) and DeepSeek deepseek-chat (Jul 2026)
    first = {pid: spec.models[0] for pid, spec in aikeys.SPECS.items() if spec.models}
    assert first["groq"] == "openai/gpt-oss-120b" and first["deepseek"] == "deepseek-flash"
    assert first["cerebras"] == "gpt-oss-120b" and first["xai"] == "grok-4.7"


def test_only_one_place_opens_gemini_clients():
    from pathlib import Path

    import nova

    users = [p.name for p in Path(nova.__file__).parent.rglob("*.py") if "genai.Client(" in p.read_text("utf-8")]
    assert users == ["gemini_client.py"]
