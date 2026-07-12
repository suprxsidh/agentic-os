"""Live provider health checks, born from work-key gateway's two quirks:
literal-text completion caching (echo check: fresh nonce must come back)
tool-injection hijack (plain_text check: statement-of-fact message
still produce non-empty text). Run configured providers before
trusting PROVIDER_ORDER swap."""

from __future__ import annotations

from dataclasses import dataclass

from .providers import ChatMessage, ProviderError

_ECHO_SYSTEM = "Reply exactly the token user sends. Nothing else."
_PLAIN_SYSTEM = "You are a helpful assistant. Reply in one short sentence."
_PLAIN_MESSAGE = "remember favorite color is teal"


@dataclass
class CanaryResult:
    provider: str
    check: str  # "echo" | "plain_text"
    passed: bool
    detail: str = ""


def _check(adapter, system: str, message: str) -> tuple[str, str]:
    """(reply, error_detail) never raises; ProviderError becomes detail."""
    try:
        return adapter.complete("cheap", system, [ChatMessage(role="user", content=message)]), ""
    except ProviderError as exc:
        return "", str(exc)


def run_canary(adapters: dict[str, object], nonce: str) -> list[CanaryResult]:
    results: list[CanaryResult] = []
    for name, adapter in adapters.items():
        reply, err = _check(adapter, _ECHO_SYSTEM, nonce)
        results.append(
            CanaryResult(name, "echo", passed=nonce in reply, detail=err or reply[:80])
        )
        reply, err = _check(adapter, _PLAIN_SYSTEM, _PLAIN_MESSAGE)
        results.append(
            CanaryResult(name, "plain_text", passed=bool(reply.strip()), detail=err or reply[:80])
        )
    return results
