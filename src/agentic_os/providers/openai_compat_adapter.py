import httpx

from agentic_os.providers import (
    ChatMessage,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from agentic_os.providers.config import ProviderConfig


class OpenAICompatAdapter:
    def __init__(self, config: ProviderConfig):
        self._config = config

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        model = self._config.model_smart if tier == "smart" else self._config.model_cheap
        payload_messages = [{"role": "system", "content": system}]
        payload_messages += [{"role": m.role, "content": m.content} for m in messages]
        try:
            response = httpx.post(
                f"{self._config.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._config.api_key}"},
                json={"model": model, "messages": payload_messages, "max_tokens": 1024},
                timeout=30.0,
            )
        except httpx.TimeoutException as exc:
            raise ProviderTimeoutError(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(str(exc)) from exc
        if response.status_code == 401:
            raise ProviderAuthError(response.text)
        if response.status_code == 429:
            raise ProviderRateLimitError(response.text)
        if response.status_code >= 400:
            raise ProviderError(f"HTTP {response.status_code}: {response.text[:500]}")
        try:
            data = response.json()
            return data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise ProviderError(f"unexpected response shape: {response.text[:500]}") from exc
