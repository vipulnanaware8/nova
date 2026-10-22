"""Fast one-shot translation for the live interpreter (cloud model, local model as fallback)."""

from __future__ import annotations

import logging

import requests

from nova import secrets

log = logging.getLogger("nova.translate")

NAMES = {"en": "English", "hi": "Hindi", "mr": "Marathi"}

PROMPT = (
    "You are a live interpreter between two people talking face to face. Translate the user's message "
    "from {src} to {tgt}. Keep the speaker's tone and meaning, use natural everyday {tgt}"
    "{script}. Output only the translation - no notes, quotes or explanations."
)


def _prompt(src: str, tgt: str) -> str:
    script = " in Devanagari script" if tgt in ("hi", "mr") else ""
    return PROMPT.format(src=NAMES.get(src, src), tgt=NAMES.get(tgt, tgt), script=script)


def translate(text: str, src: str, tgt: str, settings) -> str:
    """Translate with the user's chosen model; fall back to the local model if the internet is down."""
    try:
        if settings.provider == "claude":
            return _claude(text, src, tgt, settings)
        if settings.provider == "gemini":
            return _gemini(text, src, tgt, settings)
        if settings.provider != "offline":
            return _openai_compat(text, src, tgt, settings)
    except Exception as e:  # network down, quota, etc.
        log.warning("cloud translation failed (%s); trying the local model", e)
        if not settings.offline_enabled:
            raise
    return _ollama(text, src, tgt, settings)


def _claude(text: str, src: str, tgt: str, settings) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=secrets.get_anthropic_key(), max_retries=1, timeout=20)
    msg = client.messages.create(
        model=settings.model,
        max_tokens=2048,
        system=_prompt(src, tgt),
        output_config={"effort": "low"},  # interpreting needs speed, not deep reasoning
        messages=[{"role": "user", "content": text}],
    )
    if msg.stop_reason == "refusal":
        raise RuntimeError("translation refused")
    return "".join(b.text for b in msg.content if b.type == "text").strip()


def _gemini(text: str, src: str, tgt: str, settings) -> str:
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=secrets.get_gemini_key(), http_options=types.HttpOptions(timeout=20_000))
    r = client.models.generate_content(
        model=settings.gemini_model, contents=text,
        config=types.GenerateContentConfig(system_instruction=_prompt(src, tgt)),
    )
    return (r.text or "").strip()


def _openai_compat(text: str, src: str, tgt: str, settings) -> str:
    from nova.core import aikeys

    entry = next((e for e in aikeys.entries(settings) if e["provider"] == settings.provider), None)
    spec = aikeys.SPECS.get(settings.provider)
    if entry is None or spec is None or spec.kind != "openai":
        raise RuntimeError(f"no key for {settings.provider}")
    r = requests.post(spec.base_url + "/chat/completions", timeout=20,
                      headers={"Authorization": f"Bearer {entry['key']}"}, json={
        "model": entry["model"], "temperature": 0.2, "max_tokens": 1024,
        "messages": [{"role": "system", "content": _prompt(src, tgt)}, {"role": "user", "content": text}],
    })
    r.raise_for_status()
    return (r.json()["choices"][0]["message"].get("content") or "").strip()


def _ollama(text: str, src: str, tgt: str, settings) -> str:
    # Generous timeout: on a PC short on memory the local model can take a while to load
    r = requests.post(settings.ollama_url.rstrip("/") + "/api/chat", timeout=180, json={
        "model": settings.offline_model,
        "messages": [{"role": "system", "content": _prompt(src, tgt)}, {"role": "user", "content": text}],
        "stream": False,
        "keep_alive": "10m",
        "options": {"temperature": 0.2},
    })
    r.raise_for_status()
    return (r.json().get("message", {}).get("content") or "").strip()
