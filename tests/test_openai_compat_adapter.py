import httpx
import pytest

from agentic_os.providers import ChatMessage, ProviderAuthError, ProviderError, ProviderRateLimitError, ProviderTimeoutError
from agentic_os.providers import openai_compat_adapter as mod
from agentic_os.providers.config import ProviderConfig


def _config():
    return ProviderConfig(
        name="openai_compat", api_key="nvapi-test",
        model_cheap="cheap-model", model_smart="smart-model",
        base_url="https://integrate.api.nvidia.com/v1",
    )


def _response(status_code, payload):
    request = httpx.Request("POST", "https://integrate.api.nvidia.com/v1/chat/completions")
    return httpx.Response(status_code, request=request, json=payload)


def test_complete_returns_text_hits_base_url_and_auth_header(monkeypatch):
    captured = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["headers"] = kwargs["headers"]
        captured["json"] = kwargs["json"]
        return _response(200, {"choices": [{"message": {"content": "hi there"}}]})

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    adapter = mod.OpenAICompatAdapter(_config())
    result = adapter.complete("smart", "system prompt", [ChatMessage(role="user", content="hi")])
    assert result == "hi there"
    assert captured["url"] == "https://integrate.api.nvidia.com/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer nvapi-test"
    assert captured["json"]["model"] == "smart-model"
    assert captured["json"]["messages"][0] == {"role": "system", "content": "system prompt"}


def test_401_maps_to_auth_error(monkeypatch):
    monkeypatch.setattr(mod.httpx, "post", lambda url, **kw: _response(401, {"error": "no"}))
    adapter = mod.OpenAICompatAdapter(_config())
    with pytest.raises(ProviderAuthError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_429_maps_to_rate_limit_error(monkeypatch):
    monkeypatch.setattr(mod.httpx, "post", lambda url, **kw: _response(429, {"error": "slow"}))
    adapter = mod.OpenAICompatAdapter(_config())
    with pytest.raises(ProviderRateLimitError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_timeout_maps_to_provider_timeout_error(monkeypatch):
    def fake_post(url, **kwargs):
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    adapter = mod.OpenAICompatAdapter(_config())
    with pytest.raises(ProviderTimeoutError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_503_maps_to_provider_error_for_chain_failover(monkeypatch):
    monkeypatch.setattr(mod.httpx, "post", lambda url, **kw: _response(503, {"error": "overloaded"}))
    adapter = mod.OpenAICompatAdapter(_config())
    with pytest.raises(ProviderError):
        adapter.complete("cheap", "system", [ChatMessage(role="user", content="hi")])


def test_connect_error_maps_to_provider_error(monkeypatch):
    def fake_post(url, **kw):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    adapter = mod.OpenAICompatAdapter(_config())
    with pytest.raises(ProviderError):
        adapter.complete("cheap", "system", [ChatMessage(role="user", content="hi")])


def test_malformed_success_body_maps_to_provider_error(monkeypatch):
    monkeypatch.setattr(mod.httpx, "post", lambda url, **kw: _response(200, {"choices": []}))
    adapter = mod.OpenAICompatAdapter(_config())
    with pytest.raises(ProviderError):
        adapter.complete("cheap", "system", [ChatMessage(role="user", content="hi")])
