from __future__ import annotations

from . import ChatMessage, ProviderError
from .anthropic_adapter import AnthropicAdapter
from .config import ProviderConfig
from .gemini_adapter import GeminiAdapter
from .openai_compat_adapter import OpenAICompatAdapter

_ADAPTERS = {
    "anthropic": AnthropicAdapter,
    "gemini": GeminiAdapter,
    "openai_compat": OpenAICompatAdapter,
}


class ProviderChain:
    def __init__(self, configs: list[ProviderConfig]):
        if not configs:
            raise ValueError("no providers configured, set at least one API key in .env")
        self._adapters = [_ADAPTERS[c.name](c) for c in configs]

    @classmethod
    def from_adapters(cls, adapters: list) -> "ProviderChain":
        chain = cls.__new__(cls)
        chain._adapters = adapters
        return chain

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        last_error: ProviderError | None = None
        for adapter in self._adapters:
            try:
                return adapter.complete(tier, system, messages)
            except ProviderError as exc:
                last_error = exc
        raise last_error
