from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ProviderError(Exception):
    """Base class for provider adapter failures the chain can fall back from."""


class ProviderAuthError(ProviderError):
    pass


class ProviderRateLimitError(ProviderError):
    pass


class ProviderTimeoutError(ProviderError):
    pass


@dataclass
class ChatMessage:
    role: str
    content: str


class ProviderAdapter(Protocol):
    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str: ...
