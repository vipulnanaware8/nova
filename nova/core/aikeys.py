"""Paste any AI key: work out which company it belongs to, check it online, pick a model, and keep
every saved key in a priority list so Nova can switch to the next one when a service fails.

Keys themselves live in Windows Credential Manager (nova.secrets); settings.ai_keys only holds
[{"provider": id, "model": model}] in priority order.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

import requests

from nova import secrets

log = logging.getLogger("nova.aikeys")


@dataclass(frozen=True)
class Spec:
    id: str
    name: str
    kind: str  # "openai" (OpenAI-compatible chat API) | "claude" | "gemini"
    base_url: str = ""
    prefixes: tuple[str, ...] = ()
    # Preferred models, best first (fast + good at tool calling); matched against the key's model list
    models: tuple[str, ...] = ()
    site: str = ""
    tools: bool = True  # the API supports function calling
    check_url: str = ""  # endpoint that validates the key (default: base_url + /models)
    vision: bool = False  # the default models accept images
    extra: dict = field(default_factory=dict)


SPECS: dict[str, Spec] = {s.id: s for s in [
    Spec("claude", "Claude (Anthropic)", "claude", "https://api.anthropic.com/v1", ("sk-ant-",),
         site="console.anthropic.com"),
    Spec("gemini", "Gemini (Google)", "gemini", "https://generativelanguage.googleapis.com/v1beta",
         ("AIza", "AQ."), site="aistudio.google.com"),
    Spec("openai", "OpenAI (ChatGPT)", "openai", "https://api.openai.com/v1",
         ("sk-proj-", "sk-svcacct-", "sk-admin-"),
         ("gpt-6-luna", "gpt-5.6-luna", "gpt-5-mini", "gpt-4.1-mini", "gpt-4o-mini", "gpt-5", "gpt-4.1", "gpt-4o"), "platform.openai.com",
         vision=True),
    Spec("openrouter", "OpenRouter", "openai", "https://openrouter.ai/api/v1", ("sk-or-",),
         ("openai/gpt-6-luna", "deepseek/deepseek-v4.1-flash", "google/gemini-3.5-flash-lite",
          "nvidia/nemotron-3.5-super-vl:free"), "openrouter.ai",
         check_url="https://openrouter.ai/api/v1/key", vision=True),
    Spec("nvidia", "NVIDIA", "openai", "https://integrate.api.nvidia.com/v1", ("nvapi-",),
         # measured with the owner's free key (2026-10-18): Super VL 4-5 s + tools + vision; Lightning 7-11 s;
         # GLM-5.3-flash 65 s, GPT-OSS-20B 18-77 s; GLM-5.3 / DeepSeek V4.1 timed out; Kimi K2.6 404 on free keys
         ("nvidia/nemotron-3.5-super-vl-120b-a12b", "nvidia/nemotron-3.5-lightning-30b-a3b", "z-ai/glm-5.3-flash",
          "qwen/qwen4-35b-a3b"),
         "build.nvidia.com"),
    Spec("groq", "Groq", "openai", "https://api.groq.com/openai/v1", ("gsk_",),
         ("openai/gpt-oss-120b", "qwen/qwen3.6-27b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile"), "console.groq.com"),
    Spec("xai", "xAI Grok", "openai", "https://api.x.ai/v1", ("xai-",),
         ("grok-4.7", "grok-4.6", "grok-4.5", "grok-4.3"), "console.x.ai", vision=True),
    Spec("perplexity", "Perplexity", "openai", "https://api.perplexity.ai", ("pplx-",),
         ("sonar", "sonar-pro"), "perplexity.ai", tools=False),
    Spec("cerebras", "Cerebras", "openai", "https://api.cerebras.ai/v1", ("csk-",),
         ("gpt-oss-120b", "qwen-3.8-27b", "inkling-2-small"), "cloud.cerebras.ai"),
    Spec("huggingface", "Hugging Face", "openai", "https://router.huggingface.co/v1", ("hf_",),
         ("deepseek-ai/DeepSeek-V4.1-Flash", "Qwen/Qwen4-35B-A3B", "openai/gpt-oss-120b",
          "meta-llama/Llama-3.3-70B-Instruct"), "huggingface.co"),
    Spec("fireworks", "Fireworks AI", "openai", "https://api.fireworks.ai/inference/v1", ("fw_",),
         ("accounts/fireworks/models/llama-v3p3-70b-instruct", "accounts/fireworks/models/qwen3-235b-a22b"),
         "fireworks.ai"),
    Spec("together", "Together AI", "openai", "https://api.together.xyz/v1", ("tgp_v1_",),
         ("meta-llama/Llama-3.3-70B-Instruct-Turbo", "Qwen/Qwen2.5-72B-Instruct-Turbo"), "together.ai"),
    Spec("deepseek", "DeepSeek", "openai", "https://api.deepseek.com/v1", (),
         ("deepseek-flash", "deepseek-v4-flash", "deepseek-chat"), "platform.deepseek.com"),
    Spec("mistral", "Mistral", "openai", "https://api.mistral.ai/v1", (),
         ("mistral-small-latest", "mistral-medium-latest", "mistral-large-latest"), "console.mistral.ai"),
]}

# Keys stored under the names older Nova versions used
LEGACY_NAMES = {"claude": secrets.ANTHROPIC, "gemini": secrets.GEMINI, "nvidia": secrets.NVIDIA}


class KeyError_(ValueError):
    """The key isn't recognised or doesn't work. Message is user-facing."""


def secret_name(provider: str) -> str:
    return LEGACY_NAMES.get(provider, f"{provider}_api_key")


def get_key(provider: str) -> str | None:
    if provider == "claude":
        return secrets.get_anthropic_key()
    if provider == "gemini":
        return secrets.get_gemini_key()
    if provider == "nvidia":
        return secrets.get_nvidia_key()
    return secrets.get(secret_name(provider))


def candidates(key: str) -> list[str]:
    """Providers this key could belong to, judged by its format only (most likely first)."""
    key = key.strip()
    by_prefix = sorted(((p, s.id) for s in SPECS.values() for p in s.prefixes), key=lambda x: -len(x[0]))
    for prefix, pid in by_prefix:
        if key.startswith(prefix):
            return [pid]
    if key.startswith("sk-"):
        return ["openai", "deepseek"]  # both use plain sk-...
    if re.fullmatch(r"[0-9a-f]{64}", key):
        return ["together", "mistral"]
    if re.fullmatch(r"[A-Za-z0-9]{32}", key):
        return ["mistral", "together"]
    return ["mistral", "together", "deepseek", "openai"]


def _list_models(spec: Spec, key: str, timeout: float = 12) -> list[str] | None:
    """Model ids the key can use; [] if the key works but the list is unavailable; None if rejected."""
    try:
        if spec.kind == "gemini":
            r = requests.get(spec.base_url + "/models", params={"key": key, "pageSize": 200}, timeout=timeout)
        elif spec.kind == "claude":
            r = requests.get(spec.base_url + "/models", timeout=timeout,
                             headers={"x-api-key": key, "anthropic-version": "2026-10-21"})
        else:
            headers = {"Authorization": f"Bearer {key}"}
            if spec.check_url:
                c = requests.get(spec.check_url, headers=headers, timeout=timeout)
                if c.status_code in (401, 403):
                    return None
            r = requests.get(spec.base_url + "/models", headers=headers, timeout=timeout)
    except requests.RequestException as e:
        raise KeyError_(f"Couldn't reach {spec.name} to check the key ({type(e).__name__}). "
                        "Check the internet and try again.") from e
    if r.status_code in (400, 401, 403) and not spec.check_url:
        return None
    if r.status_code != 200:
        return []  # e.g. no /models endpoint: the key may still be fine
    try:
        data = r.json()
    except ValueError:
        return []
    items = data.get("data") or data.get("models") or []
    return [str(m.get("id") or m.get("name", "")).removeprefix("models/") for m in items if isinstance(m, dict)]


def choose_model(spec: Spec, available: list[str]) -> str:
    if not spec.models:
        return ""
    if available:
        for want in spec.models:  # in preference order: the exact id or a dated version (gpt-5-mini-2025-08-07)
            if want in available:
                return want
            dated = sorted((h for h in available if h.startswith(want + "-20")), reverse=True)
            if dated:
                return dated[0]
    return spec.models[0]


def identify(key: str) -> tuple[str, str]:
    """(provider id, model) for a key, checked online. Raises KeyError_ with a friendly message."""
    key = key.strip()
    if len(key) < 16 or any(c.isspace() for c in key):
        raise KeyError_("That doesn't look like an API key.")
    tried = []
    for pid in candidates(key):
        spec = SPECS[pid]
        tried.append(spec.name)
        models = _list_models(spec, key)
        if models is None:
            continue
        return pid, choose_model(spec, models)
    raise KeyError_(f"{' / '.join(tried)} didn't accept this key. Check that it was copied completely "
                    "and is still active.")


def entries(settings) -> list[dict]:
    """Saved keys in priority order: [{"provider", "model", "key"}]. Includes keys saved by older versions."""
    order = [e.get("provider") for e in settings.ai_keys]
    models = {e.get("provider"): e.get("model", "") for e in settings.ai_keys}
    if settings.provider in SPECS:
        order.append(settings.provider)
    order += ["claude", "gemini", "nvidia"]
    out, seen = [], set()
    for pid in order:
        if pid in seen or pid not in SPECS:
            continue
        seen.add(pid)
        key = get_key(pid)
        if key:
            out.append({"provider": pid, "model": models.get(pid) or choose_model(SPECS[pid], []), "key": key})
    return out


def add(settings, key: str) -> dict:
    """Identify, store and make the key the first choice. Returns the new entry (without the key)."""
    pid, model = identify(key)
    secrets.set(secret_name(pid), key.strip())
    settings.ai_keys = [{"provider": pid, "model": model}] + [e for e in settings.ai_keys if e.get("provider") != pid]
    if settings.provider != "offline":
        settings.provider = pid
    settings.save()
    log.info("AI key added: %s (%s)", pid, model)
    return {"provider": pid, "model": model, "name": SPECS[pid].name}


def remove(settings, provider: str) -> None:
    secrets.delete(secret_name(provider))
    settings.ai_keys = [e for e in settings.ai_keys if e.get("provider") != provider]
    if settings.provider == provider:
        rest = entries(settings)
        settings.provider = rest[0]["provider"] if rest else "gemini"
    settings.save()


def promote(settings, provider: str) -> None:
    """Make a saved key the first choice."""
    current = {e["provider"]: e for e in entries(settings)}
    if provider not in current:
        return
    rest = [{"provider": p, "model": e["model"]} for p, e in current.items() if p != provider]
    settings.ai_keys = [{"provider": provider, "model": current[provider]["model"]}] + rest
    if settings.provider != "offline":
        settings.provider = provider
    settings.save()


def mask(key: str) -> str:
    return key[:6] + "…" + key[-4:] if len(key) > 12 else "…"
