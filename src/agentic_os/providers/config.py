from __future__ import annotations

import os
from dataclasses import dataclass

_DEFAULT_ORDER = "claude_cli,gemini,openai_compat"
_DEFAULT_NVIDIA_BASE_URL = "https://integrate.api.nvidia.com/v1"


@dataclass
class ProviderConfig:
    name: str
    api_key: str
    model_cheap: str
    model_smart: str
    base_url: str | None = None


def provider_chain_config() -> list[ProviderConfig]:
    order = [p.strip() for p in os.environ.get("PROVIDER_ORDER", _DEFAULT_ORDER).split(",") if p.strip()]
    available: dict[str, ProviderConfig] = {}

    # login-based: no key needed, only used when named in PROVIDER_ORDER (or the default order)
    available["claude_cli"] = ProviderConfig(
        name="claude_cli",
        api_key="",
        model_cheap=os.environ.get("CLAUDE_CLI_MODEL_CHEAP", "haiku"),
        model_smart=os.environ.get("CLAUDE_CLI_MODEL_SMART", "sonnet"),
    )
    if os.environ.get("ANTHROPIC_API_KEY"):
        available["anthropic"] = ProviderConfig(
            name="anthropic",
            api_key=os.environ["ANTHROPIC_API_KEY"],
            model_cheap=os.environ.get("ANTHROPIC_MODEL_CHEAP", "claude-haiku-4-5"),
            model_smart=os.environ.get("ANTHROPIC_MODEL_SMART", "claude-sonnet-5"),
        )
    if os.environ.get("GEMINI_API_KEY"):
        available["gemini"] = ProviderConfig(
            name="gemini",
            api_key=os.environ["GEMINI_API_KEY"],
            model_cheap=os.environ["GEMINI_MODEL_CHEAP"],
            model_smart=os.environ["GEMINI_MODEL_SMART"],
        )
    if os.environ.get("OPENAI_COMPAT_API_KEY"):
        available["openai_compat"] = ProviderConfig(
            name="openai_compat",
            api_key=os.environ["OPENAI_COMPAT_API_KEY"],
            model_cheap=os.environ["OPENAI_COMPAT_MODEL_CHEAP"],
            model_smart=os.environ["OPENAI_COMPAT_MODEL_SMART"],
            base_url=os.environ.get("OPENAI_COMPAT_BASE_URL", _DEFAULT_NVIDIA_BASE_URL),
        )
    return [available[name] for name in order if name in available]
