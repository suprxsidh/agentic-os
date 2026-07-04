import pytest

from agentic_os.providers import ChatMessage, ProviderAuthError, ProviderError
from agentic_os.providers.chain import ProviderChain
from agentic_os.providers.config import ProviderConfig


class _StubAdapter:
    def __init__(self, result):
        self._result = result
        self.calls = 0

    def complete(self, tier, system, messages):
        self.calls += 1
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


def test_first_adapter_succeeds_no_fallback():
    a = _StubAdapter("reply from a")
    b = _StubAdapter("reply from b")
    chain = ProviderChain.from_adapters([a, b])
    assert chain.complete("smart", "sys", [ChatMessage(role="user", content="hi")]) == "reply from a"
    assert b.calls == 0


def test_falls_back_to_next_adapter_on_provider_error():
    a = _StubAdapter(ProviderAuthError("bad key"))
    b = _StubAdapter("reply from b")
    chain = ProviderChain.from_adapters([a, b])
    assert chain.complete("smart", "sys", [ChatMessage(role="user", content="hi")]) == "reply from b"


def test_raises_last_error_when_all_adapters_fail():
    a = _StubAdapter(ProviderAuthError("bad key a"))
    b = _StubAdapter(ProviderAuthError("bad key b"))
    chain = ProviderChain.from_adapters([a, b])
    with pytest.raises(ProviderError, match="bad key b"):
        chain.complete("smart", "sys", [ChatMessage(role="user", content="hi")])


def test_empty_config_raises_value_error():
    with pytest.raises(ValueError):
        ProviderChain([])


def test_builds_real_adapters_from_config():
    config = ProviderConfig(name="anthropic", api_key="k", model_cheap="c", model_smart="s")
    chain = ProviderChain([config])
    assert len(chain._adapters) == 1
    assert type(chain._adapters[0]).__name__ == "AnthropicAdapter"
