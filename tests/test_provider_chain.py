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


def test_failures_recorded_and_reset():
    from agentic_os.providers.chain import safe_reason  # noqa: F401

    a = _StubAdapter(ProviderAuthError("bad key a"))
    b = _StubAdapter("ok")
    chain = ProviderChain.from_adapters([a, b], sleep=lambda s: None)
    chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert chain.failures == [("_StubAdapter", "bad key a")]
    chain.from_adapters  # noqa: B018
    chain._adapters = [b]
    chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert chain.failures == []


class _FlakyAdapter:
    def __init__(self, first_error, then="ok"):
        self.first_error, self.then, self.calls = first_error, then, 0

    def complete(self, tier, system, messages):
        self.calls += 1
        if self.calls == 1:
            raise self.first_error
        return self.then


@pytest.mark.parametrize("code", [429, 500, 502, 503, 504])
def test_retries_once_on_transient_http_error(code):
    sleeps = []
    a = _FlakyAdapter(ProviderError(f"HTTP {code}: busy"))
    chain = ProviderChain.from_adapters([a], sleep=sleeps.append)
    assert chain.complete("smart", "s", [ChatMessage("user", "hi")]) == "ok"
    assert a.calls == 2
    assert sleeps == [1.5]
    assert chain.failures == []


def test_no_retry_on_other_errors_and_retry_only_once():
    sleeps = []
    a = _FlakyAdapter(ProviderError("HTTP 400: bad"))
    chain = ProviderChain.from_adapters([a], sleep=sleeps.append)
    with pytest.raises(ProviderError):
        chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert a.calls == 1 and sleeps == []

    class Always:
        calls = 0

        def complete(self, *args):
            Always.calls += 1
            raise ProviderError("HTTP 503: down")

    chain = ProviderChain.from_adapters([Always()], sleep=sleeps.append)
    with pytest.raises(ProviderError):
        chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert Always.calls == 2
    assert chain.failures == [("Always", "HTTP 503: down")]


def test_safe_reason_strips_secrets_and_clips():
    from agentic_os.providers.chain import safe_reason

    msg = ("bad\nthing key=abc123 at https://x.googleapis.com/v1?key=SECRET and sk-ant-xyz "
           "plus AQ.Ab8RN6 end")
    out = safe_reason(ProviderError(msg))
    assert "\n" not in out
    for leak in ("abc123", "SECRET", "https://", "sk-ant", "AQ.Ab8"):
        assert leak not in out
    assert len(safe_reason(ProviderError("y" * 500))) == 120


def test_chain_builds_claude_cli_from_config():
    chain = ProviderChain([ProviderConfig(name="claude_cli", api_key="", model_cheap="haiku", model_smart="sonnet")])
    assert type(chain._adapters[0]).__name__ == "ClaudeCliAdapter"
