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
        from agentic_os.obs import get_logger

        log = get_logger()
        last_error: ProviderError | None = None
        for adapter in self._adapters:
            name = getattr(getattr(adapter, "_config", None), "name", type(adapter).__name__)
            try:
                result = adapter.complete(tier, system, messages)
                log.info("provider ok: %s (tier=%s)", name, tier)
                return result
            except ProviderError as exc:
                last_error = exc
                log.warning("provider failover: %s (tier=%s): %s", name, tier, exc)
        log.error("provider chain exhausted (tier=%s): %s", tier, last_error)
        raise last_error
