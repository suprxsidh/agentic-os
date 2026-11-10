from __future__ import annotations

import time

from . import ChatMessage, ProviderAuthError, ProviderError, ProviderRateLimitError, ProviderTimeoutError, safe_reason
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
_SUBCLASSES = (ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError)
_TOO_LONG = "model providers took too long"


class ProviderChain:
    def __init__(self, configs: list[ProviderConfig], sleep=time.sleep, deadline_s: float = 90,
                 monotonic=time.monotonic):
        if not configs:
            raise ValueError("no providers configured, set at least one API key in .env")
        self._adapters = [_ADAPTERS[c.name](c) for c in configs]
        self._sleep = sleep
        self._deadline_s = deadline_s
        self._monotonic = monotonic
        self.failures: list[tuple[str, str]] = []

    @classmethod
    def from_adapters(cls, adapters: list, sleep=time.sleep, deadline_s: float = 90,
                     monotonic=time.monotonic) -> "ProviderChain":
        chain = cls.__new__(cls)
        chain._adapters = adapters
        chain._sleep = sleep
        chain._deadline_s = deadline_s
        chain._monotonic = monotonic
        chain.failures = []
        return chain

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        from agentic_os.obs import get_logger

        log = get_logger()
        last_error: ProviderError | None = None
        self.failures = []
        start = self._monotonic()
        timed_out = False
        for adapter in self._adapters:
            if self._past_deadline(start):
                log.error("provider chain deadline passed (tier=%s)", tier)
                msg = self._joined(_TOO_LONG)
                self.failures.append(("chain", "took too long"))
                raise ProviderError(msg)
            name = getattr(getattr(adapter, "_config", None), "name", type(adapter).__name__)
            try:
                try:
                    result = adapter.complete(tier, system, messages)
                except ProviderError as exc:
                    if not str(exc).startswith(_RETRY_PREFIXES):
                        raise
                    if self._past_deadline(start):
                        timed_out = True
                        raise
                    log.warning("provider retry: %s (tier=%s): %s", name, tier, safe_reason(exc))
                    self._sleep(_RETRY_DELAY_S)
                    result = adapter.complete(tier, system, messages)
                log.info("provider ok: %s (tier=%s)", name, tier)
                return result
            except ProviderError as exc:
                last_error = exc
                self.failures.append((name, safe_reason(exc)))
                log.warning("provider failover: %s (tier=%s): %s", name, tier, safe_reason(exc))
        reasons = self._joined(_TOO_LONG if timed_out else "")
        if timed_out:
            self.failures.append(("chain", "took too long"))
        log.error("provider chain exhausted (tier=%s): %s", tier, reasons)
        cls = type(last_error) if type(last_error) in _SUBCLASSES and not timed_out else ProviderError
        raise cls(reasons)

    def _past_deadline(self, start: float) -> bool:
        return self._monotonic() - start > self._deadline_s

    def _joined(self, prefix: str) -> str:
        parts = [f"{n}: {r}" for n, r in self.failures]
        return "; ".join(([prefix] if prefix else []) + parts)
