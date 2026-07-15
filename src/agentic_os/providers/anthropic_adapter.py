from __future__ import annotations

import anthropic

from . import ChatMessage, ProviderAuthError, ProviderError, ProviderRateLimitError, ProviderTimeoutError
from .config import ProviderConfig


class AnthropicAdapter:
    def __init__(self, config: ProviderConfig):
        self._config = config
        self._client = anthropic.Anthropic(api_key=config.api_key)

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        model = self._config.model_smart if tier == "smart" else self._config.model_cheap
        try:
            response = self._client.messages.create(
                model=model,
                max_tokens=1024,
                system=system,
                messages=[{"role": m.role, "content": m.content} for m in messages],
            )
        except anthropic.APITimeoutError as exc:
            raise ProviderTimeoutError(str(exc)) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code == 401:
                raise ProviderAuthError(str(exc)) from exc
            if exc.status_code == 429:
                raise ProviderRateLimitError(str(exc)) from exc
            raise ProviderError(str(exc)) from exc
        except anthropic.APIConnectionError as exc:
            raise ProviderError(str(exc)) from exc
        return "".join(block.text for block in response.content if block.type == "text")
