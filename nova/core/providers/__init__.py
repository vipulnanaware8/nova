"""LLM providers. Each keeps its own conversation history in its native format."""

from __future__ import annotations

from nova.core.providers.base import Provider, ProviderError, Step, ToolCall


def create_provider(settings, api_key: str, check_cancel, provider: str | None = None, model: str = "") -> Provider:
    """provider: an id from nova.core.aikeys.SPECS or "offline" (default: settings.provider)."""
    from nova.core.aikeys import SPECS

    provider = provider or settings.provider
    if provider == "offline":
        from nova.core.providers.ollama import OllamaProvider

        return OllamaProvider(settings, api_key, check_cancel)
    spec = SPECS.get(provider)
    if spec is not None and spec.kind == "openai":
        from nova.core.providers.openai_compat import OpenAICompatProvider

        return OpenAICompatProvider(settings, api_key, check_cancel, spec, model)
    if provider == "gemini":
        from nova.core.providers.gemini import GeminiProvider

        return GeminiProvider(settings, api_key, check_cancel)
    from nova.core.providers.claude import ClaudeProvider

    return ClaudeProvider(settings, api_key, check_cancel)


__all__ = ["Provider", "ProviderError", "Step", "ToolCall", "create_provider"]
