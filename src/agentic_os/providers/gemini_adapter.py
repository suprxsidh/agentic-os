from __future__ import annotations

import httpx

from agentic_os.providers import ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
from agentic_os.providers.config import ProviderConfig

_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class GeminiAdapter:
    def __init__(self, config: ProviderConfig):
        self._config = config

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        model = self._config.model_smart if tier == "smart" else self._config.model_cheap
        contents = [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]}
            for m in messages
        ]

        payload = {"contents": contents, "systemInstruction": {"parts": [{"text": system}]}}
        try:
            response = httpx.post(
                _URL.format(model=model),
                params={"key": self._config.api_key},
                json=payload,
                timeout=30.0,
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(str(exc)) from exc
        if response.status_code in (401, 403):
            raise ProviderAuthError(response.text)
        if response.status_code == 429:
            raise ProviderRateLimitError(response.text)
        response.raise_for_status()
        data = response.json()
        return data["candidates"][0]["content"]["parts"][0]["text"]
