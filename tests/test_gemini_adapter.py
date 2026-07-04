import httpx
import pytest

from agentic_os.providers import ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
from agentic_os.providers import gemini_adapter as mod
from agentic_os.providers.config import ProviderConfig


def _config():
    return ProviderConfig(name="gemini", api_key="g-test", model_cheap="cheap-model", model_smart="smart-model")


def _response(status_code, payload):
    request = httpx.Request("POST", "https://generativelanguage.googleapis.com/x")
    return httpx.Response(status_code, request=request, json=payload)


def test_complete_returns_text_and_uses_smart_model(monkeypatch):
    captured = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured["kwargs"] = kwargs
        return _response(200, {"candidates": [{"content": {"parts": [{"text": "hi there"}]}}]})

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    adapter = mod.GeminiAdapter(_config())
    result = adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])
    assert result == "hi there"
    assert "smart-model" in captured["url"]


def test_assistant_role_mapped_to_model(monkeypatch):
    captured = {}

    def fake_post(url, **kwargs):
        captured["json"] = kwargs["json"]
        return _response(200, {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    adapter = mod.GeminiAdapter(_config())
    adapter.complete(
        "cheap", "system",
        [ChatMessage(role="user", content="hi"), ChatMessage(role="assistant", content="prior reply")],
    )
    roles = [c["role"] for c in captured["json"]["contents"]]
    assert roles == ["user", "model"]


def test_401_maps_to_auth_error(monkeypatch):
    monkeypatch.setattr(mod.httpx, "post", lambda url, **kw: _response(401, {"error": "no"}))
    adapter = mod.GeminiAdapter(_config())
    with pytest.raises(ProviderAuthError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_429_maps_to_rate_limit_error(monkeypatch):
    monkeypatch.setattr(mod.httpx, "post", lambda url, **kw: _response(429, {"error": "slow down"}))
    adapter = mod.GeminiAdapter(_config())
    with pytest.raises(ProviderRateLimitError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])


def test_timeout_maps_to_provider_timeout_error(monkeypatch):
    def fake_post(url, **kwargs):
        raise httpx.TimeoutException("timed out")

    monkeypatch.setattr(mod.httpx, "post", fake_post)
    adapter = mod.GeminiAdapter(_config())
    with pytest.raises(ProviderTimeoutError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])
