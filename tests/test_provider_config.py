import pytest

from agentic_os.providers.config import provider_chain_config


def _clear(monkeypatch):
    for key in [
        "PROVIDER_ORDER",
        "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL_CHEAP", "ANTHROPIC_MODEL_SMART",
        "GEMINI_API_KEY", "GEMINI_MODEL_CHEAP", "GEMINI_MODEL_SMART",
        "OPENAI_COMPAT_API_KEY", "OPENAI_COMPAT_BASE_URL",
        "OPENAI_COMPAT_MODEL_CHEAP", "OPENAI_COMPAT_MODEL_SMART",
        "CLAUDE_CLI_MODEL_CHEAP", "CLAUDE_CLI_MODEL_SMART",
    ]:
        monkeypatch.delenv(key, raising=False)
    # key-based tests use the key-only order; claude_cli (no key) is covered below
    monkeypatch.setenv("PROVIDER_ORDER", "anthropic,gemini,openai_compat")


def test_no_keys_set_returns_empty_list(monkeypatch):
    _clear(monkeypatch)
    assert provider_chain_config() == []


def test_anthropic_only_uses_defaults(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    configs = provider_chain_config()
    assert len(configs) == 1
    assert configs[0].name == "anthropic"
    assert configs[0].api_key == "sk-ant-test"
    assert configs[0].model_cheap == "claude-haiku-4-5"
    assert configs[0].model_smart == "claude-sonnet-5"
    assert configs[0].base_url is None


def test_respects_provider_order(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("PROVIDER_ORDER", "gemini,anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    monkeypatch.setenv("GEMINI_MODEL_CHEAP", "gemini-cheap")
    monkeypatch.setenv("GEMINI_MODEL_SMART", "gemini-smart")
    configs = provider_chain_config()
    assert [c.name for c in configs] == ["gemini", "anthropic"]


def test_missing_key_is_skipped_not_erroring(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    # GEMINI_API_KEY unset — gemini silently absent from the chain, no error.
    configs = provider_chain_config()
    assert [c.name for c in configs] == ["anthropic"]


def test_gemini_requires_explicit_model_names(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("GEMINI_API_KEY", "g-test")
    with pytest.raises(KeyError):
        provider_chain_config()


def test_openai_compat_defaults_to_nvidia_base_url(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("OPENAI_COMPAT_API_KEY", "nvapi-test")
    monkeypatch.setenv("OPENAI_COMPAT_MODEL_CHEAP", "some/model")
    monkeypatch.setenv("OPENAI_COMPAT_MODEL_SMART", "some/model")
    configs = provider_chain_config()
    assert configs[0].base_url == "https://integrate.api.nvidia.com/v1"


def test_default_order_starts_with_claude_cli_without_any_key(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.delenv("PROVIDER_ORDER")
    configs = provider_chain_config()
    assert [c.name for c in configs] == ["claude_cli"]
    assert configs[0].api_key == ""
    assert (configs[0].model_cheap, configs[0].model_smart) == ("haiku", "sonnet")


def test_claude_cli_model_overrides(monkeypatch):
    _clear(monkeypatch)
    monkeypatch.setenv("PROVIDER_ORDER", "claude_cli")
    monkeypatch.setenv("CLAUDE_CLI_MODEL_CHEAP", "h2")
    monkeypatch.setenv("CLAUDE_CLI_MODEL_SMART", "s2")
    configs = provider_chain_config()
    assert [(c.name, c.model_cheap, c.model_smart) for c in configs] == [("claude_cli", "h2", "s2")]
