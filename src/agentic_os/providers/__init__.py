from __future__ import annotations

import re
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


_URL_RE = re.compile(r"https?://\S+")
_KEY_RE = re.compile(r"""[\w-]*key["']?\s*[=:]\s*(?:"[^"]*"|\S+)""", re.IGNORECASE)
_BEARER_RE = re.compile(r"Bearer\s+\S+", re.IGNORECASE)
_TOKEN_RE = re.compile(r"(?:\bsk-|\bAQ\.)\S*")


def safe_reason(exc: Exception) -> str:
    """One line, max 120 chars, with URLs, key=... values and sk-/AQ. tokens removed."""
    text = _URL_RE.sub("", str(exc))
    text = _KEY_RE.sub("", text)
    text = _BEARER_RE.sub("", text)
    text = _TOKEN_RE.sub("", text)
    return " ".join(text.split())[:120]
