import httpx
import pytest
import anthropic

from agentic_os.providers import ChatMessage, ProviderAuthError, ProviderError, ProviderRateLimitError, ProviderTimeoutError
from agentic_os.providers.anthropic_adapter import AnthropicAdapter
from agentic_os.providers.config import ProviderConfig


def _config():
    return ProviderConfig(
        name="anthropic", api_key="sk-ant-test",
        model_cheap="claude-haiku-4-5", model_smart="claude-sonnet-5",
    )


class _FakeMessages:
    def __init__(self, result):
        self._result = result

    def create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class _FakeClient:
    def __init__(self, result):
        self.messages = _FakeMessages(result)


class _Block:
    def __init__(self, text):
        self.type = "text"
        self.text = text


class _Response:
    def __init__(self, content):
        self.content = content


def _status_error(status_code):
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    response = httpx.Response(status_code, request=request, json={"error": {"message": "boom"}})
    return anthropic.APIStatusError("boom", response=response, body={"error": {"message": "boom"}})


def _timeout_error():
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.APITimeoutError(request=request)


def test_complete_returns_text_and_selects_smart_model(monkeypatch):
    adapter = AnthropicAdapter(_config())
    fake = _FakeClient(_Response([_Block("hello there")]))
    monkeypatch.setattr(adapter, "_client", fake)
    result = adapter.complete("smart", "system prompt", [ChatMessage(role="user", content="hi")])
    assert result == "hello there"
    assert fake.messages.kwargs["model"] == "claude-sonnet-5"


def test_complete_selects_cheap_model(monkeypatch):
    adapter = AnthropicAdapter(_config())
    fake = _FakeClient(_Response([_Block("ok")]))
    monkeypatch.setattr(adapter, "_client", fake)
    adapter.complete("cheap", "system", [ChatMessage(role="user", content="hi")])
    assert fake.messages.kwargs["model"] == "claude-haiku-4-5"


def test_auth_error_maps_to_provider_auth_error(monkeypatch):
    adapter = AnthropicAdapter(_config())
    monkeypatch.setattr(adapter, "_client", _FakeClient(_status_error(401)))
    with pytest.raises(ProviderAuthError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_rate_limit_maps_to_provider_rate_limit_error(monkeypatch):
    adapter = AnthropicAdapter(_config())
    monkeypatch.setattr(adapter, "_client", _FakeClient(_status_error(429)))
    with pytest.raises(ProviderRateLimitError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_timeout_maps_to_provider_timeout_error(monkeypatch):
    adapter = AnthropicAdapter(_config())
    monkeypatch.setattr(adapter, "_client", _FakeClient(_timeout_error()))
    with pytest.raises(ProviderTimeoutError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_other_status_error_maps_to_provider_error(monkeypatch):
    # 5xx must become ProviderError so the chain fails over (2026-07-15 panel 503 bug)
    adapter = AnthropicAdapter(_config())
    monkeypatch.setattr(adapter, "_client", _FakeClient(_status_error(500)))
    with pytest.raises(ProviderError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_connection_error_maps_to_provider_error(monkeypatch):
    adapter = AnthropicAdapter(_config())
    request = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.APIConnectionError(message="boom", request=request)
    monkeypatch.setattr(adapter, "_client", _FakeClient(err))
    with pytest.raises(ProviderError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])
