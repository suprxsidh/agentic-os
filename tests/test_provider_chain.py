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
    a = _StubAdapter(ProviderAuthError("bad key a"))
    b = _StubAdapter("ok")
    chain = ProviderChain.from_adapters([a, b], sleep=lambda s: None)
    chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert chain.failures == [("_StubAdapter", "bad key a")]
    ok_chain = ProviderChain.from_adapters([b], sleep=lambda s: None)
    ok_chain.failures = [("old", "stale")]
    ok_chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert ok_chain.failures == []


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


_SECRETS = ("abc", "https://", "sk-ant-1234")


def test_logs_and_raised_error_leak_no_secrets(caplog):
    import logging

    err = ProviderError("HTTP 401 key=abc https://x/y?key=abc sk-ant-1234")
    chain = ProviderChain.from_adapters([_StubAdapter(err), _StubAdapter(err)], sleep=lambda s: None)
    with caplog.at_level(logging.DEBUG):
        with pytest.raises(ProviderError) as e:
            chain.complete("smart", "s", [ChatMessage("user", "hi")])
    text = str(e.value) + "\n".join(r.getMessage() for r in caplog.records)
    for secret in _SECRETS:
        assert secret not in text
    assert "HTTP 401" in str(e.value)


def test_raised_error_keeps_auth_subclass_with_safe_text():
    err = ProviderAuthError("401 key=abc")
    chain = ProviderChain.from_adapters([_StubAdapter(err)], sleep=lambda s: None)
    with pytest.raises(ProviderAuthError) as e:
        chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert "abc" not in str(e.value)


def test_deadline_stops_before_next_provider():
    clock = iter([0.0, 0.0, 100.0, 100.0, 100.0])
    a = _StubAdapter(ProviderError("first failed"))
    b = _StubAdapter("never")
    chain = ProviderChain.from_adapters([a, b], sleep=lambda s: None, deadline_s=90,
                                        monotonic=lambda: next(clock))
    with pytest.raises(ProviderError, match="took too long") as e:
        chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert b.calls == 0
    assert "first failed" in str(e.value)
    assert chain.failures == [("_StubAdapter", "first failed"), ("chain", "took too long")]


def test_deadline_stops_before_retry():
    clock = iter([0.0, 0.0, 100.0, 100.0, 100.0])
    a = _FlakyAdapter(ProviderError("HTTP 503: down"))
    chain = ProviderChain.from_adapters([a], sleep=lambda s: None, deadline_s=90,
                                        monotonic=lambda: next(clock))
    with pytest.raises(ProviderError, match="took too long"):
        chain.complete("smart", "s", [ChatMessage("user", "hi")])
    assert a.calls == 1
    assert chain.failures[-1] == ("chain", "took too long")
    assert [n for n, _ in chain.failures].count("chain") == 1


@pytest.mark.parametrize("raw,leak", [
    ("api_key=sk123abc fail", "sk123abc"),
    ("apikey=zzz999 fail", "zzz999"),
    ("x-goog-api-key: hdr777 fail", "hdr777"),
    ('{"key":"quoted888"} fail', "quoted888"),
    ('{"api_key": "two words secret"} fail', "secret"),
    ("Authorization: Bearer tok555 fail", "tok555"),
    ("KEY=Upper444 fail", "Upper444"),
])
def test_safe_reason_redacts_more_secret_shapes(raw, leak):
    from agentic_os.providers import safe_reason

    out = safe_reason(ProviderError(raw))
    assert leak not in out
    assert "fail" in out
