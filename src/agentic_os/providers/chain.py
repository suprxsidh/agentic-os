from __future__ import annotations

import time

from . import ChatMessage, ProviderError, safe_reason
from .anthropic_adapter import AnthropicAdapter
from .claude_cli_adapter import ClaudeCliAdapter
from .config import ProviderConfig
from .gemini_adapter import GeminiAdapter
from .openai_compat_adapter import OpenAICompatAdapter

_ADAPTERS = {
    "anthropic": AnthropicAdapter,
    "claude_cli": ClaudeCliAdapter,
    "gemini": GeminiAdapter,
    "openai_compat": OpenAICompatAdapter,
}

_RETRY_PREFIXES = ("HTTP 429", "HTTP 500", "HTTP 502", "HTTP 503", "HTTP 504")
_RETRY_DELAY_S = 1.5


class ProviderChain:
    def __init__(self, configs: list[ProviderConfig], sleep=time.sleep):
        if not configs:
            raise ValueError("no providers configured, set at least one API key in .env")
        self._adapters = [_ADAPTERS[c.name](c) for c in configs]
        self._sleep = sleep
        self.failures: list[tuple[str, str]] = []

    @classmethod
    def from_adapters(cls, adapters: list, sleep=time.sleep) -> "ProviderChain":
        chain = cls.__new__(cls)
        chain._adapters = adapters
        chain._sleep = sleep
        chain.failures = []
        return chain

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        from agentic_os.obs import get_logger

        log = get_logger()
        last_error: ProviderError | None = None
        self.failures = []
        for adapter in self._adapters:
            name = getattr(getattr(adapter, "_config", None), "name", type(adapter).__name__)
            try:
                try:
                    result = adapter.complete(tier, system, messages)
                except ProviderError as exc:
                    if not str(exc).startswith(_RETRY_PREFIXES):
                        raise
                    log.warning("provider retry: %s (tier=%s): %s", name, tier, safe_reason(exc))
                    self._sleep(_RETRY_DELAY_S)
                    result = adapter.complete(tier, system, messages)
                log.info("provider ok: %s (tier=%s)", name, tier)
                return result
            except ProviderError as exc:
                last_error = exc
                self.failures.append((name, safe_reason(exc)))
                log.warning("provider failover: %s (tier=%s): %s", name, tier, exc)
        log.error("provider chain exhausted (tier=%s): %s", tier, last_error)
        raise last_error
