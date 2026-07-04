# Phase 4: Chat + Provider Chain Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Free-form chat with persistent memory, backed by a provider-swappable LLM layer (Anthropic → Gemini → OpenAI-compatible, config-ordered fallback on auth/rate-limit/timeout). Chat replies can carry structured JSON "actions" (add task, complete task, save fact) that the app executes against `~/brain/` — never raw text mutation by the model. Ships as `agentic chat "message"` on the CLI (same "usable day one" precedent as Phases 1–3), and — per the Phase 3 plan's deferred commitment — wired into the `agentd` menu-bar panel alongside a `/plate` view, both running on a background thread so the hotkey-summoned panel never freezes on a network call.

**Architecture:** A new `providers/` package holds one adapter module per provider behind a single `ProviderAdapter` protocol (`complete(tier, system, messages) -> str`), a `ProviderChain` that tries adapters in config order and falls through on `ProviderError`, and a `config.py` that reads `.env`-sourced environment variables into `ProviderConfig` objects — adding a provider later is one adapter module + one `if` branch in `provider_chain_config()`. The Anthropic adapter wraps the official `anthropic` SDK (hard rule for Claude API calls); Gemini and OpenAI-compat adapters call their REST endpoints directly via `httpx` (no official-SDK requirement for non-Anthropic providers, and it keeps the dependency list small). A new `context_pack.py` builds the token-frugal prompt context (today's plate + keyword-grepped brain notes, capped at 20 hits) and a new `chat.py` owns the system prompt, the `` ```actions ``` `` JSON parsing, and executing each command against `BrainStore`/`submit_capture`/a new `memories/chat_facts.md` writer — with a debounced git commit afterward, same as every other brain mutation in this app. `cli.py` gets a `chat` subcommand; `ui/panel.py` gets a taller output view, an `/plate` command, and `?`-prefixed chat, both dispatched to a background thread with the result marshaled back via `performSelectorOnMainThread_withObject_waitUntilDone_`.

**Tech Stack:** Python 3.12+, `anthropic` SDK (new core dependency, official-SDK requirement for Claude calls), `httpx` (new core dependency, used directly for Gemini/OpenAI-compat and transitively by the `anthropic` SDK), pytest with monkeypatched HTTP/SDK calls — no real network access in the test suite.

**Model tiers (fill in `.env`, see Task 1):** Anthropic defaults to `claude-haiku-4-5` (cheap) / `claude-sonnet-5` (smart) if unset — current, verified model IDs, chosen over Opus for this cost-sensitive personal daemon (project is explicitly "token-frugal by design" and the work API key funding it dies 2026-07-31). Gemini and OpenAI-compat have **no hardcoded model defaults** — their env vars are required when that provider's API key is set, because Gemini's model names (`gemini-3.5-flash`, `gemini-3.1-pro-preview`, etc.) and NVIDIA's free-tier catalog both churn too fast to bake in a guess that might already be stale by the time this runs. Check `https://ai.google.dev/gemini-api/docs/models` and `https://build.nvidia.com/models` when filling in `.env`.

## Global Constraints

- LLM layer must stay provider-agnostic: Anthropic → Gemini → OpenAI-compatible behind one interface, config-ordered fallback on 401/429/timeout. Work Anthropic key dies 2026-07-31. (spec, "Hard constraints"; CLAUDE.md)
- Anthropic calls specifically go through the official `anthropic` SDK, not raw HTTP — a hard rule for Claude API code, orthogonal to the spec's general "httpx for the adapter" framing. Gemini/OpenAI-compat have no such requirement and use `httpx` directly. (session decision, resolves a spec/rule conflict — see plan intro)
- Keys in `.env` only — never inline in code, commands, or chat. `.env` lives at `~/agentic-os/.env` (fixed path, out of `~/brain/`); runtime state stays in `~/.config/agentic-os/`. (CLAUDE.md, "Hard constraints" / "App config stays out of brain")
- Chat data flow: message + context pack (today's plate + keyword-grepped brain files) → provider adapter → reply. Actions (add/complete task, save fact) come back as structured JSON commands the app executes — the model never writes to `~/brain/` directly. (spec, "Data flow")
- Durable chat-learned facts → `~/brain/memories/`; brain git commits are debounced (≤1 per 15 min, `agentd:` prefix), never per-mutation. (CLAUDE.md, "Second brain")
- Capture/plate view must keep working offline with zero LLM calls — chat is new and additive, it must not put an LLM call in the path of existing capture/plate/list/done commands. (spec, "Data flow"; CLAUDE.md, "Hard constraints")
- Core CLI must stay dependency-light per the project's RAM discipline, but `anthropic`/`httpx` are core (not `ui`-extra) dependencies here because chat needs them from both the CLI and the daemon — justify the RAM in Task 10's smoke test rather than assuming the ~5MB spec estimate holds. (spec, "Hard constraints": "Justify new dependency RAM")
- Panels/daemon: a hotkey-summoned `NSPanel` must never block the main thread on a network call — the existing EventKit permission wait (`calendar_source.fetch_todays_events`) can already take up to 30s on first grant, and an LLM round-trip adds another blocking call; both must run off the main thread with results marshaled back via `performSelectorOnMainThread_withObject_waitUntilDone_`. (this phase's own design constraint, informed by Phase 3's EventKit smoke-test findings)
- PyObjC selector naming: any `NSObject` subclass method taking one or more arguments must end in a trailing underscore per argument, or PyObjC raises `BadPrototypeError` at class-definition (import) time. (CLAUDE.md, caught in Phase 2)
- pytest for parser/brain-I/O/merge/provider-adapter logic (mocked HTTP/SDK); manual smoke checklist for UI/EventKit/real-provider calls. Never claim done without running the real app end-to-end. (CLAUDE.md, "Conventions"; spec, "Testing")
- Tests never touch the real brain or make real network calls: `tmp_path`/`AGENTIC_BRAIN`/`AGENTIC_STATE` env vars, monkeypatched HTTP/SDK calls only. (existing test convention, `tests/test_cli.py`, `tests/test_capture.py`)

---

### Task 1: Provider core types, `.env` loading, provider config

**Files:**
- Create: `src/agentic_os/providers/__init__.py`
- Create: `src/agentic_os/providers/config.py`
- Modify: `src/agentic_os/config.py` (add `load_env`)
- Modify: `pyproject.toml` (add `anthropic`, `httpx` to core `dependencies`)
- Create: `.env.example`
- Test: `tests/test_config.py` (add `load_env` cases), `tests/test_provider_config.py`

**Interfaces:**
- Consumes: nothing from other Phase 4 tasks (stdlib + `os`/`pathlib` only).
- Produces: `agentic_os.providers.ChatMessage` (dataclass: `role: str`, `content: str`); `agentic_os.providers.ProviderError` and subclasses `ProviderAuthError`, `ProviderRateLimitError`, `ProviderTimeoutError`; `agentic_os.providers.ProviderAdapter` (Protocol: `complete(tier: str, system: str, messages: list[ChatMessage]) -> str`); `agentic_os.providers.config.ProviderConfig` (dataclass: `name`, `api_key`, `model_cheap`, `model_smart`, `base_url: str | None`); `agentic_os.providers.config.provider_chain_config() -> list[ProviderConfig]`; `agentic_os.config.load_env(path: Path | None = None) -> None`. Used by every later task in this phase.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_config.py — append
from agentic_os.config import load_env


def test_load_env_sets_missing_vars(tmp_path, monkeypatch):
    monkeypatch.delenv("TEST_PHASE4_KEY", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\n\nTEST_PHASE4_KEY=abc123\n")
    load_env(env_file)
    assert os.environ["TEST_PHASE4_KEY"] == "abc123"
    monkeypatch.delenv("TEST_PHASE4_KEY", raising=False)


def test_load_env_does_not_override_existing_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TEST_PHASE4_KEY", "from-shell")
    env_file = tmp_path / ".env"
    env_file.write_text("TEST_PHASE4_KEY=from-file\n")
    load_env(env_file)
    assert os.environ["TEST_PHASE4_KEY"] == "from-shell"


def test_load_env_missing_file_is_a_noop(tmp_path):
    load_env(tmp_path / "nope.env")
```

Add `import os` to the top of `tests/test_config.py` if not already present.

```python
# tests/test_provider_config.py
import pytest

from agentic_os.providers.config import provider_chain_config


def _clear(monkeypatch):
    for key in [
        "PROVIDER_ORDER",
        "ANTHROPIC_API_KEY", "ANTHROPIC_MODEL_CHEAP", "ANTHROPIC_MODEL_SMART",
        "GEMINI_API_KEY", "GEMINI_MODEL_CHEAP", "GEMINI_MODEL_SMART",
        "OPENAI_COMPAT_API_KEY", "OPENAI_COMPAT_BASE_URL",
        "OPENAI_COMPAT_MODEL_CHEAP", "OPENAI_COMPAT_MODEL_SMART",
    ]:
        monkeypatch.delenv(key, raising=False)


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_config.py tests/test_provider_config.py -v`
Expected: FAIL — `ImportError: cannot import name 'load_env'` / `ModuleNotFoundError: No module named 'agentic_os.providers'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/config.py — add below the existing functions
def load_env(path: Path | None = None) -> None:
    """Load KEY=VALUE lines from .env into os.environ, without overriding real env vars."""
    env_path = path or (Path.home() / "agentic-os" / ".env")
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())
```

```python
# src/agentic_os/providers/__init__.py
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class ProviderError(Exception):
    """Base class for provider adapter failures the chain can fall back from."""


class ProviderAuthError(ProviderError):
    pass


class ProviderRateLimitError(ProviderError):
    pass


class ProviderTimeoutError(ProviderError):
    pass


@dataclass
class ChatMessage:
    role: str
    content: str


class ProviderAdapter(Protocol):
    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str: ...
```

```python
# src/agentic_os/providers/config.py
from __future__ import annotations

import os
from dataclasses import dataclass

_DEFAULT_ORDER = "anthropic,gemini,openai_compat"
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
```

In `pyproject.toml`, change:

```toml
dependencies = []
```

to:

```toml
dependencies = ["anthropic>=0.40", "httpx>=0.27"]
```

```bash
# .env.example
# Copy to ~/agentic-os/.env (never commit the real file — already in .gitignore).
# Provider chain tries these in PROVIDER_ORDER, falling through on auth/rate-limit/timeout.
PROVIDER_ORDER=anthropic,gemini,openai_compat

# Work key — dies 2026-07-31. Model defaults are baked in below if you leave these unset.
ANTHROPIC_API_KEY=
# ANTHROPIC_MODEL_CHEAP=claude-haiku-4-5
# ANTHROPIC_MODEL_SMART=claude-sonnet-5

# Free tier. Check https://ai.google.dev/gemini-api/docs/models for current model IDs —
# names churn fast, no default is baked in on purpose.
GEMINI_API_KEY=
GEMINI_MODEL_CHEAP=
GEMINI_MODEL_SMART=

# e.g. a free NVIDIA NIM endpoint. Check https://build.nvidia.com/models for current models.
OPENAI_COMPAT_API_KEY=
# OPENAI_COMPAT_BASE_URL=https://integrate.api.nvidia.com/v1
OPENAI_COMPAT_MODEL_CHEAP=
OPENAI_COMPAT_MODEL_SMART=
```

- [ ] **Step 4: Sync dependencies**

Run: `uv sync`
Expected: `anthropic` and `httpx` (and their transitive deps) installed into `.venv`

- [ ] **Step 5: Run tests to verify they pass**

Run: `uv run pytest tests/test_config.py tests/test_provider_config.py -v`
Expected: all passed

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/config.py src/agentic_os/providers/__init__.py src/agentic_os/providers/config.py pyproject.toml uv.lock .env.example
git commit -m "feat: add provider core types, .env loading, provider chain config"
```

---

### Task 2: Anthropic adapter (official SDK)

**Files:**
- Create: `src/agentic_os/providers/anthropic_adapter.py`
- Test: `tests/test_anthropic_adapter.py`

**Interfaces:**
- Consumes: `agentic_os.providers.{ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError}`, `agentic_os.providers.config.ProviderConfig` (Task 1).
- Produces: `agentic_os.providers.anthropic_adapter.AnthropicAdapter` (constructed with a `ProviderConfig`; implements `ProviderAdapter`). Used by Task 5's chain.

**Note for the executing agent:** the test below constructs real `anthropic.APIStatusError`/`APITimeoutError` instances via `httpx.Response`/`httpx.Request`, matching the SDK's documented error hierarchy (`APIStatusError(message, *, response, body)`, subclasses distinguished by `response.status_code`). If the installed `anthropic` version's constructor signature differs, Step 2/4 will fail loudly with a `TypeError` — check `python -c "import anthropic, inspect; print(inspect.signature(anthropic.APIStatusError.__init__))"` and adjust the test fixture, not the adapter's catch clauses (catching the base `APIStatusError` and branching on `status_code` is deliberately more robust than catching each named subclass).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_anthropic_adapter.py
import httpx
import pytest
import anthropic

from agentic_os.providers import ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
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


def test_other_status_error_propagates_unmapped(monkeypatch):
    adapter = AnthropicAdapter(_config())
    monkeypatch.setattr(adapter, "_client", _FakeClient(_status_error(500)))
    with pytest.raises(anthropic.APIStatusError):
        adapter.complete("smart", "system", [ChatMessage(role="user", content="hi")])
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_anthropic_adapter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.providers.anthropic_adapter'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/providers/anthropic_adapter.py
from __future__ import annotations

import anthropic

from . import ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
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
            raise
        return "".join(block.text for block in response.content if block.type == "text")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_anthropic_adapter.py -v`
Expected: 7 passed (if the SDK's error constructors don't match, see the note above)

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/providers/anthropic_adapter.py tests/test_anthropic_adapter.py
git commit -m "feat: add Anthropic provider adapter over the official SDK"
```

---

### Task 3: Gemini adapter (httpx)

**Files:**
- Create: `src/agentic_os/providers/gemini_adapter.py`
- Test: `tests/test_gemini_adapter.py`

**Interfaces:**
- Consumes: `agentic_os.providers.{ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError}`, `agentic_os.providers.config.ProviderConfig` (Task 1).
- Produces: `agentic_os.providers.gemini_adapter.GeminiAdapter`. Used by Task 5's chain.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_gemini_adapter.py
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_gemini_adapter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.providers.gemini_adapter'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/providers/gemini_adapter.py
from __future__ import annotations

import httpx

from . import ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
from .config import ProviderConfig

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
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_gemini_adapter.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/providers/gemini_adapter.py tests/test_gemini_adapter.py
git commit -m "feat: add Gemini provider adapter over httpx"
```

---

### Task 4: OpenAI-compatible adapter (httpx, NVIDIA-compatible)

**Files:**
- Create: `src/agentic_os/providers/openai_compat_adapter.py`
- Test: `tests/test_openai_compat_adapter.py`

**Interfaces:**
- Consumes: `agentic_os.providers.{ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError}`, `agentic_os.providers.config.ProviderConfig` (Task 1).
- Produces: `agentic_os.providers.openai_compat_adapter.OpenAICompatAdapter`. Used by Task 5's chain.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_openai_compat_adapter.py
import httpx
import pytest

from agentic_os.providers import ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_openai_compat_adapter.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.providers.openai_compat_adapter'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/providers/openai_compat_adapter.py
from __future__ import annotations

import httpx

from . import ChatMessage, ProviderAuthError, ProviderRateLimitError, ProviderTimeoutError
from .config import ProviderConfig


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
        if response.status_code == 401:
            raise ProviderAuthError(response.text)
        if response.status_code == 429:
            raise ProviderRateLimitError(response.text)
        response.raise_for_status()
        data = response.json()
        return data["choices"][0]["message"]["content"]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_openai_compat_adapter.py -v`
Expected: 4 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/providers/openai_compat_adapter.py tests/test_openai_compat_adapter.py
git commit -m "feat: add OpenAI-compatible provider adapter (NVIDIA-ready) over httpx"
```

---

### Task 5: Provider chain (config-ordered fallback)

**Files:**
- Create: `src/agentic_os/providers/chain.py`
- Test: `tests/test_provider_chain.py`

**Interfaces:**
- Consumes: `agentic_os.providers.{ChatMessage, ProviderError}`, `agentic_os.providers.config.ProviderConfig` (Task 1), the three adapters (Tasks 2–4).
- Produces: `agentic_os.providers.chain.ProviderChain` — construct with `ProviderChain(configs: list[ProviderConfig])`; `.complete(tier, system, messages) -> str` tries each adapter in order, moving to the next on `ProviderError`, re-raising the last error if all fail. A `ProviderChain.from_adapters(adapters)` classmethod exists purely as a test seam (bypasses config→adapter construction). Used by Task 7's chat handler, Task 8's CLI wiring, Task 9's panel wiring.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_provider_chain.py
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_provider_chain.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.providers.chain'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/providers/chain.py
from __future__ import annotations

from . import ChatMessage, ProviderError
from .anthropic_adapter import AnthropicAdapter
from .config import ProviderConfig
from .gemini_adapter import GeminiAdapter
from .openai_compat_adapter import OpenAICompatAdapter

_ADAPTERS = {
    "anthropic": AnthropicAdapter,
    "gemini": GeminiAdapter,
    "openai_compat": OpenAICompatAdapter,
}


class ProviderChain:
    def __init__(self, configs: list[ProviderConfig]):
        if not configs:
            raise ValueError("no providers configured — set at least one API key in .env")
        self._adapters = [_ADAPTERS[c.name](c) for c in configs]

    @classmethod
    def from_adapters(cls, adapters: list) -> "ProviderChain":
        chain = cls.__new__(cls)
        chain._adapters = adapters
        return chain

    def complete(self, tier: str, system: str, messages: list[ChatMessage]) -> str:
        last_error: ProviderError | None = None
        for adapter in self._adapters:
            try:
                return adapter.complete(tier, system, messages)
            except ProviderError as exc:
                last_error = exc
        raise last_error
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_provider_chain.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/providers/chain.py tests/test_provider_chain.py
git commit -m "feat: add provider chain with config-ordered fallback"
```

---

### Task 6: Context pack builder

**Files:**
- Create: `src/agentic_os/context_pack.py`
- Test: `tests/test_context_pack.py`

**Interfaces:**
- Consumes: `agentic_os.brain.BrainStore`, `agentic_os.plate.{build_plate, render_plate}`, `agentic_os.calendar_types.CalendarEvent` (Phase 3, existing).
- Produces: `agentic_os.context_pack.build_context_pack(store: BrainStore, brain_root: Path, events: list[CalendarEvent], today: date, message: str) -> str`. Used by Task 7's chat handler.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_context_pack.py
from datetime import date

from agentic_os.brain import BrainStore
from agentic_os.context_pack import build_context_pack
from agentic_os.task_model import Task

TODAY = date(2026, 7, 4)


def test_context_pack_includes_plate_render(tmp_path):
    store = BrainStore(tmp_path)
    store.add(Task(text="renew license", due=TODAY), "personal")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="hello")
    assert "What's on your plate" in pack
    assert "renew license" in pack


def test_context_pack_greps_matching_brain_notes(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("Remember: the wifi password is on the router sticker.\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="what's the wifi password?")
    assert "Relevant notes" in pack
    assert "wifi password" in pack


def test_context_pack_ignores_short_words_as_keywords(tmp_path):
    store = BrainStore(tmp_path)
    (tmp_path / "notes.md").write_text("a a a the the\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="a the")
    assert "Relevant notes" not in pack


def test_context_pack_caps_grep_hits(tmp_path):
    store = BrainStore(tmp_path)
    lines = "\n".join(f"lunchbox item {i}" for i in range(25))
    (tmp_path / "notes.md").write_text(lines + "\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="lunchbox")
    assert pack.count("lunchbox item") == 20


def test_context_pack_skips_git_directory(tmp_path):
    store = BrainStore(tmp_path)
    git_dir = tmp_path / ".git" / "refs"
    git_dir.mkdir(parents=True)
    (git_dir / "weird.md").write_text("lunchbox secret\n")
    pack = build_context_pack(store, tmp_path, events=[], today=TODAY, message="lunchbox")
    assert "Relevant notes" not in pack
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_context_pack.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.context_pack'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/context_pack.py
from __future__ import annotations

from datetime import date
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .plate import build_plate, render_plate

_MAX_GREP_HITS = 20
_MIN_KEYWORD_LEN = 4


def build_context_pack(
    store: BrainStore,
    brain_root: Path,
    events: list[CalendarEvent],
    today: date,
    message: str,
) -> str:
    plate = build_plate(store, brain_root, events, today)
    parts = [render_plate(plate, today)]

    keywords = {w.strip(".,!?\"'").lower() for w in message.split() if len(w) >= _MIN_KEYWORD_LEN}
    if keywords:
        hits = _grep_brain(brain_root, keywords)
        if hits:
            parts.append("\nRelevant notes:\n" + hits)
    return "".join(parts)


def _grep_brain(brain_root: Path, keywords: set[str]) -> str:
    hits: list[str] = []
    for path in sorted(brain_root.rglob("*.md")):
        if ".git" in path.parts:
            continue
        try:
            text = path.read_text()
        except OSError:
            continue
        for line in text.splitlines():
            lower = line.lower()
            if any(k in lower for k in keywords):
                hits.append(f"{path.relative_to(brain_root)}: {line.strip()}")
                if len(hits) >= _MAX_GREP_HITS:
                    return "\n".join(hits)
    return "\n".join(hits)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_context_pack.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/context_pack.py tests/test_context_pack.py
git commit -m "feat: add token-frugal context pack (plate + keyword-grepped brain notes)"
```

---

### Task 7: Chat handler — system prompt, action parsing, execution

**Files:**
- Create: `src/agentic_os/chat.py`
- Test: `tests/test_chat.py`

**Interfaces:**
- Consumes: `agentic_os.brain.BrainStore`, `agentic_os.capture.submit_capture`, `agentic_os.context_pack.build_context_pack` (Task 6), `agentic_os.providers.ChatMessage`, `agentic_os.providers.chain.ProviderChain` (Task 5), `agentic_os.config.state_dir`, `agentic_os.gitops.maybe_commit` (existing).
- Produces: `agentic_os.chat.ChatResult` (dataclass: `reply: str`, `actions_taken: list[str]`); `agentic_os.chat.handle_chat_message(store: BrainStore, brain_root: Path, chain: ProviderChain, events: list[CalendarEvent], message: str, today: date) -> ChatResult`. Used by Task 8's CLI wiring, Task 9's panel wiring.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_chat.py
import subprocess
from datetime import date

import pytest

from agentic_os.brain import BrainStore
from agentic_os.chat import handle_chat_message

TODAY = date(2026, 7, 4)


@pytest.fixture
def env(monkeypatch, tmp_path):
    brain = tmp_path / "brain"
    brain.mkdir()
    subprocess.run(["git", "init", "-q", str(brain)], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.name", "t"], check=True)
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    return brain


class _FakeChain:
    def __init__(self, reply):
        self._reply = reply

    def complete(self, tier, system, messages):
        return self._reply


def test_plain_reply_with_no_actions_passes_through(env):
    store = BrainStore(env)
    chain = _FakeChain("Sure, here's the answer.")
    result = handle_chat_message(store, env, chain, [], "what's up?", TODAY)
    assert result.reply == "Sure, here's the answer."
    assert result.actions_taken == []


def test_add_task_action_creates_task_and_strips_block(env):
    store = BrainStore(env)
    reply = (
        "Sure, adding that.\n```actions\n"
        '[{"action": "add_task", "text": "buy milk #personal"}]\n```'
    )
    chain = _FakeChain(reply)
    result = handle_chat_message(store, env, chain, [], "add buy milk", TODAY)
    assert result.reply == "Sure, adding that."
    assert result.actions_taken == ["added personal: buy milk"]
    assert "- [ ] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_complete_task_action(env):
    store = BrainStore(env)
    from agentic_os.task_model import Task
    store.add(Task(text="buy milk"), "personal")
    chain = _FakeChain(
        'Done.\n```actions\n[{"action": "complete_task", "category": "personal", "index": 1}]\n```'
    )
    result = handle_chat_message(store, env, chain, [], "mark it done", TODAY)
    assert result.actions_taken == ["completed: buy milk"]
    assert "- [x] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_save_fact_action_writes_memories_file(env):
    store = BrainStore(env)
    chain = _FakeChain(
        'Got it.\n```actions\n[{"action": "save_fact", "content": "wifi password is on the router"}]\n```'
    )
    result = handle_chat_message(store, env, chain, [], "remember the wifi password", TODAY)
    assert result.actions_taken == ["saved fact: wifi password is on the router"]
    assert "wifi password is on the router" in (env / "memories" / "chat_facts.md").read_text()


def test_malformed_actions_json_reports_error_without_crashing(env):
    store = BrainStore(env)
    chain = _FakeChain("Sure.\n```actions\nnot json\n```")
    result = handle_chat_message(store, env, chain, [], "hi", TODAY)
    assert result.actions_taken
    assert "error" in result.actions_taken[0].lower()
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_chat.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agentic_os.chat'`

- [ ] **Step 3: Write the implementation**

```python
# src/agentic_os/chat.py
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from .brain import BrainStore
from .calendar_types import CalendarEvent
from .capture import submit_capture
from .config import state_dir
from .context_pack import build_context_pack
from .gitops import maybe_commit
from .providers import ChatMessage
from .providers.chain import ProviderChain

_ACTIONS_RE = re.compile(r"```actions\s*\n(.*?)\n```", re.DOTALL)

_SYSTEM_TEMPLATE = """You are Suprasidh's personal assistant, chatting inside his always-on \
menu-bar app. Answer using the context below. Keep replies short.

If (and only if) the user wants to add a task, complete a task, or save a durable fact, \
append a fenced block after your reply:
```actions
[{{"action": "add_task", "text": "task text !YYYY-MM-DD @client #tag"}}]
```
Supported commands:
- {{"action": "add_task", "text": "..."}} — text uses the same capture syntax as the CLI \
(!date, @client, #personal|#work|#freelance tags; no tag defaults to personal).
- {{"action": "complete_task", "category": "personal|work|freelance", "index": 1}} — index \
is the 1-based number shown for that category in the plate/list view.
- {{"action": "save_fact", "content": "the fact to remember"}}
Omit the ```actions block entirely when no action is requested.

Context:
{context}
"""


@dataclass
class ChatResult:
    reply: str
    actions_taken: list[str] = field(default_factory=list)


def handle_chat_message(
    store: BrainStore,
    brain_root: Path,
    chain: ProviderChain,
    events: list[CalendarEvent],
    message: str,
    today: date,
) -> ChatResult:
    context = build_context_pack(store, brain_root, events, today, message)
    system = _SYSTEM_TEMPLATE.format(context=context)
    reply = chain.complete("smart", system, [ChatMessage(role="user", content=message)])

    match = _ACTIONS_RE.search(reply)
    if not match:
        return ChatResult(reply=reply.strip())

    visible_reply = (reply[: match.start()] + reply[match.end() :]).strip()
    actions_taken: list[str] = []
    try:
        commands = json.loads(match.group(1))
        for cmd in commands:
            actions_taken.append(_execute_command(store, brain_root, today, cmd))
    except (KeyError, ValueError, json.JSONDecodeError) as exc:
        actions_taken.append(f"error executing action: {exc}")

    if actions_taken:
        maybe_commit(
            brain_root, state_dir() / "last_commit", "agentd: chat actions",
            paths=("tasks", "memories"),
        )
    return ChatResult(reply=visible_reply, actions_taken=actions_taken)


def _execute_command(store: BrainStore, brain_root: Path, today: date, cmd: dict) -> str:
    action = cmd["action"]
    if action == "add_task":
        return submit_capture(cmd["text"], today=today)
    if action == "complete_task":
        task = store.complete(cmd["category"], cmd["index"])
        return f"completed: {task.text}"
    if action == "save_fact":
        _save_fact(brain_root, cmd["content"])
        return f"saved fact: {cmd['content']}"
    raise ValueError(f"unknown action: {action!r}")


def _save_fact(brain_root: Path, content: str) -> None:
    memories_dir = brain_root / "memories"
    memories_dir.mkdir(parents=True, exist_ok=True)
    path = memories_dir / "chat_facts.md"
    existing = path.read_text() if path.exists() else "# Chat-learned facts\n\n"
    if not existing.endswith("\n"):
        existing += "\n"
    path.write_text(existing + f"- {content}\n")
```

**Note:** `submit_capture` (Phase 1) writes through `BrainStore(brain_root())` using the *global* `config.brain_root()`, not the `store`/`brain_root` parameters passed into `handle_chat_message` — this only lines up in tests because the `env` fixture points `AGENTIC_BRAIN` at the same `tmp_path` used to construct `store`. This mirrors the existing `cli.py` `add` command, which has the same property; it's not a new inconsistency introduced by this task.

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_chat.py -v`
Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add src/agentic_os/chat.py tests/test_chat.py
git commit -m "feat: add chat handler with structured action-command execution"
```

---

### Task 8: Wire `agentic chat` CLI command

**Files:**
- Modify: `src/agentic_os/cli.py`
- Test: `tests/test_cli.py` (add cases)

**Interfaces:**
- Consumes: `agentic_os.chat.handle_chat_message` (Task 7), `agentic_os.providers.chain.ProviderChain`, `agentic_os.providers.config.provider_chain_config` (Task 5/1), `agentic_os.config.load_env` (Task 1).
- Produces: `agentic_os.cli._events_for_chat(today: date) -> list[CalendarEvent]` and `agentic_os.cli._build_chain() -> ProviderChain` — seam functions tests monkeypatch. `agentic` gains a `chat` subcommand taking the message as trailing positional args (`agentic chat "what's on my plate"`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_cli.py — append
from agentic_os import cli as cli_mod  # noqa: F401 (reuse existing `cli` import already in file)


class _FakeChain:
    def __init__(self, reply):
        self._reply = reply

    def complete(self, tier, system, messages):
        return self._reply


def test_chat_prints_reply_and_runs_actions(env, capsys, monkeypatch):
    reply = (
        "Sure, adding that.\n```actions\n"
        '[{"action": "add_task", "text": "buy milk"}]\n```'
    )
    monkeypatch.setattr(cli, "_events_for_chat", lambda today: [])
    monkeypatch.setattr(cli, "_build_chain", lambda: _FakeChain(reply))
    assert cli.main(["chat", "what", "should", "I", "buy?"]) == 0
    out = capsys.readouterr().out
    assert "Sure, adding that." in out
    assert "added personal: buy milk" in out
    assert "- [ ] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_chat_with_no_actions_prints_reply_only(env, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_events_for_chat", lambda today: [])
    monkeypatch.setattr(cli, "_build_chain", lambda: _FakeChain("Just an answer, no actions."))
    assert cli.main(["chat", "hello"]) == 0
    out = capsys.readouterr().out
    assert "Just an answer, no actions." in out
```

Remove the redundant `from agentic_os import cli as cli_mod` line above if `tests/test_cli.py` already imports `cli` at module scope (it does — reuse that import, don't add a second one).

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_cli.py -k chat -v`
Expected: FAIL with `argparse` error (`invalid choice: 'chat'`) since the subcommand doesn't exist yet

- [ ] **Step 3: Wire the command**

In `src/agentic_os/cli.py`, add imports:

```python
from .chat import handle_chat_message
from .config import brain_root, load_env, state_dir
from .providers.chain import ProviderChain
from .providers.config import provider_chain_config
```

Add near `_fetch_calendar_events`:

```python
def _events_for_chat(today):
    try:
        from .calendar_source import CalendarAccessDenied

        try:
            return _fetch_calendar_events(today)
        except CalendarAccessDenied:
            return []
    except ImportError:
        return []


def _build_chain():
    load_env()
    return ProviderChain(provider_chain_config())
```

Add the subparser registration:

```python
p_chat = sub.add_parser("chat", help="chat with your assistant")
p_chat.add_argument("message", nargs="+")
```

Add the branch handling:

```python
elif args.cmd == "chat":
    events = _events_for_chat(date.today())
    chain = _build_chain()
    result = handle_chat_message(
        store, brain_root(), chain, events, " ".join(args.message), date.today()
    )
    print(result.reply)
    for action in result.actions_taken:
        print(f"  -> {action}")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `uv run pytest tests/test_cli.py -v`
Expected: all `test_cli.py` tests pass, including the two new `chat` tests

- [ ] **Step 5: Run the full suite**

Run: `uv run pytest -q`
Expected: all tests pass (Phases 1–4 so far)

- [ ] **Step 6: Commit**

```bash
git add src/agentic_os/cli.py tests/test_cli.py
git commit -m "feat: wire agentic chat CLI command over provider chain + chat handler"
```

---

### Task 9: Wire chat + plate into the `agentd` panel

**Files:**
- Modify: `src/agentic_os/ui/panel.py`

**Interfaces:**
- Consumes: `agentic_os.chat.handle_chat_message`, `agentic_os.providers.chain.ProviderChain`, `agentic_os.providers.config.provider_chain_config`, `agentic_os.config.{brain_root, load_env, state_dir}`, `agentic_os.plate.{build_plate, render_plate}`, `agentic_os.brain.BrainStore` (existing/Phase 4).
- Produces: `CapturePanel` now dispatches typed input three ways — plain text → existing capture flow; `/plate` → renders today's plate; `?`-prefixed text → chat, run on a background thread so the panel never freezes on the network call. No pytest here — this is AppKit/EventKit/network glue with no macOS test harness, exactly like the rest of `ui/`; verified by the manual smoke checklist in Task 10.

- [ ] **Step 1: Resize the panel and replace the one-line status label with a scrollable output view**

In `src/agentic_os/ui/panel.py`, update the imports:

```python
from __future__ import annotations

import threading

from AppKit import (
    NSApplication,
    NSBackingStoreBuffered,
    NSMakeRect,
    NSPanel,
    NSScrollView,
    NSStatusWindowLevel,
    NSTextField,
    NSTextView,
    NSWindowCollectionBehaviorCanJoinAllSpaces,
    NSWindowCollectionBehaviorFullScreenAuxiliary,
    NSWindowStyleMaskTitled,
)
from Foundation import NSObject

from .geometry import compute_panel_origin

_NSReturnTextMovement = 0x10
```

(`from ..capture import submit_capture` moves down into `_capture`, imported lazily alongside the other Phase-4 lazy imports — see Step 2 — to keep the top of the file matching the existing lazy-import style used for `calendar_source` elsewhere in this project.)

Replace `setup_`:

```python
class CapturePanel(NSObject):
    def setup_(self, anchor_button) -> None:
        self.anchor_button = anchor_button
        self.panel = NSPanel.alloc().initWithContentRect_styleMask_backing_defer_(
            NSMakeRect(0, 0, 420, 300),
            NSWindowStyleMaskTitled,
            NSBackingStoreBuffered,
            False,
        )
        self.panel.setTitle_("agentic-os")

        self.input = NSTextField.alloc().initWithFrame_(NSMakeRect(16, 260, 388, 24))
        self.input.setPlaceholderString_("capture, /plate, or ?ask a question…")
        self.input.setDelegate_(self)
        self.panel.contentView().addSubview_(self.input)

        self.output_scroll = NSScrollView.alloc().initWithFrame_(NSMakeRect(16, 14, 388, 236))
        self.output_scroll.setHasVerticalScroller_(True)
        self.output_view = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, 388, 236))
        self.output_view.setEditable_(False)
        self.output_view.setString_("")
        self.output_scroll.setDocumentView_(self.output_view)
        self.panel.contentView().addSubview_(self.output_scroll)

        # Show over maximized/fullscreen apps, on every Space.
        self.panel.setLevel_(NSStatusWindowLevel)
        self.panel.setCollectionBehavior_(
            NSWindowCollectionBehaviorCanJoinAllSpaces
            | NSWindowCollectionBehaviorFullScreenAuxiliary
        )
        # NSPanel defaults hidesOnDeactivate to YES; without this an
        # Accessory-policy app's panel opens then immediately hides itself.
        self.panel.setHidesOnDeactivate_(False)
```

- [ ] **Step 2: Dispatch typed input to capture / plate / chat**

Replace `controlTextDidEndEditing_` and everything after it with:

```python
    def controlTextDidEndEditing_(self, notification):
        # Only submit on Return — end-of-editing also fires on Tab/click-away,
        # which would otherwise resubmit stale text when the panel hides.
        movement = notification.userInfo().get("NSTextMovement")
        if movement != _NSReturnTextMovement:
            return
        raw = self.input.stringValue().strip()
        if not raw:
            return
        self.input.setStringValue_("")
        if raw == "/plate":
            threading.Thread(target=self._run_plate, daemon=True).start()
        elif raw.startswith("?"):
            question = raw[1:].strip()
            if question:
                self.output_view.setString_("thinking…")
                threading.Thread(target=self._run_chat, args=(question,), daemon=True).start()
        else:
            self._capture(raw)

    def _capture(self, raw: str) -> None:
        from ..capture import submit_capture

        try:
            message = submit_capture(raw)
        except Exception as exc:  # capture failures surface to the user, not a crash
            message = f"error: {exc}"
        self.output_view.setString_(message)

    def _fetch_events(self):
        try:
            from ..calendar_source import CalendarAccessDenied, fetch_todays_events
            from datetime import date

            try:
                return fetch_todays_events(date.today())
            except CalendarAccessDenied:
                return []
        except ImportError:
            return []

    def _run_plate(self) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..config import brain_root
        from ..plate import build_plate, render_plate

        events = self._fetch_events()
        store = BrainStore(brain_root())
        plate = build_plate(store, brain_root(), events, date.today())
        text = render_plate(plate, date.today())
        self.performSelectorOnMainThread_withObject_waitUntilDone_("setOutput_", text, False)

    def _run_chat(self, question: str) -> None:
        from datetime import date

        from ..brain import BrainStore
        from ..chat import handle_chat_message
        from ..config import brain_root, load_env
        from ..providers.chain import ProviderChain
        from ..providers.config import provider_chain_config

        events = self._fetch_events()
        try:
            load_env()
            chain = ProviderChain(provider_chain_config())
            store = BrainStore(brain_root())
            result = handle_chat_message(store, brain_root(), chain, events, question, date.today())
            text = result.reply
            if result.actions_taken:
                text += "\n\n" + "\n".join(result.actions_taken)
        except Exception as exc:  # any provider/config failure surfaces to the panel, not a crash
            text = f"error: {exc}"
        self.performSelectorOnMainThread_withObject_waitUntilDone_("setOutput_", text, False)

    def setOutput_(self, text) -> None:
        self.output_view.setString_(text)
```

- [ ] **Step 3: Sanity-import check (not pytest — this needs a real macOS session)**

Run: `uv run python -c "from agentic_os.ui.panel import CapturePanel; print('import ok')"`
Expected: `import ok` (no `ImportError`, no `BadPrototypeError` — the latter would mean a selector is missing its trailing underscore; every method taking an argument above (`setup_`, `controlTextDidEndEditing_`, `setOutput_`) already follows the convention, but double-check if this fails)

- [ ] **Step 4: Commit**

```bash
git add src/agentic_os/ui/panel.py
git commit -m "feat: wire chat and plate into the agentd panel, off the main thread"
```

---

### Task 10: Manual smoke test, RSS re-check, docs update

**Files:**
- Modify: `docs/RAM_GATE.md` (append a Phase 4 note)
- Modify: `BUILD_PLAN.md` (mark Phase 4 done)

No new pytest — this is the "never claim done without running it end-to-end" verification the project's standing rule requires, plus this phase's own constraint that a background-threaded network call must not freeze the panel, and a fresh RSS check now that the daemon imports `httpx`/`anthropic`.

- [ ] **Step 1: Fill in real `.env`**

Copy `.env.example` to `~/agentic-os/.env` and fill in at least one provider's API key (the Anthropic work key, per the spec, expiring 2026-07-31). If testing the fallback chain, fill in a second provider too (Gemini free tier or an NVIDIA NIM key) — check current model names at the URLs noted in `.env.example` before filling in `GEMINI_MODEL_*`/`OPENAI_COMPAT_MODEL_*`, since no default is baked in.

- [ ] **Step 2: CLI smoke checklist (perform each, note pass/fail)**

1. `uv run agentic chat "what's on my plate today?"` — expect a real reply referencing your actual overdue/due-today tasks and calendar (context pack is working).
2. `uv run agentic chat "add a task: call the dentist tomorrow #personal"` — expect a reply plus an `-> added personal: call the dentist (due ...)` action line; confirm with `uv run agentic list personal`.
3. `uv run agentic chat "remember that my locker combination is 12-34-56"` — expect a `-> saved fact: ...` action line; confirm `~/brain/memories/chat_facts.md` contains it.
4. `uv run agentic done personal <index>` to clean up the test task from step 2.
5. Temporarily rename `~/agentic-os/.env` (or unset the primary provider's key) and rerun step 1's command with a second provider configured — confirm the chain falls through and still answers. Restore `.env` afterward.

- [ ] **Step 3: Panel smoke checklist (perform each, note pass/fail)**

1. Launch `uv run agentd`, hit ⌥Space to open the panel.
2. Type `/plate`, hit Return — expect the plate text to appear in the output view within ~1s (local, no network).
3. Type `?what's on my plate today` (chat, not `/plate`), hit Return — expect "thinking…" to appear immediately, then the real reply within a few seconds. Confirm the menu bar / hotkey stays responsive while waiting (click elsewhere, come back — panel shouldn't have been frozen).
4. Type a plain capture string (no `/` or `?` prefix) — confirm existing capture behavior still works unchanged.
5. Type `?add a task: buy milk` — confirm both the chat reply and the resulting task appear (check `~/brain/tasks/personal.md`), then clean up with `agentic done`.

- [ ] **Step 4: Re-measure idle and active RSS**

With `agentd` running (Step 3's session), sample RSS via `ps -o rss= -p <pid>` idle, and again right after a chat round-trip (peak, while `httpx`/`anthropic` objects are alive). Compare against Phase 2's 108.3MB baseline and the spec's ~200MB peak budget.

- [ ] **Step 5: Update `docs/RAM_GATE.md`**

Append a section:

```markdown
## Phase 4 chat + provider chain smoke test

CLI smoke checklist (docs/superpowers/plans/2026-07-03-phase4-chat-provider-chain.md, Task 10): <pass/fail per item>. Provider fallback (primary key removed, second provider answers) confirmed: <pass/fail>.

Panel smoke checklist: <pass/fail per item>. Background-thread chat confirmed non-blocking: <pass/fail>.

Idle RSS: <value> MB (Phase 2 baseline: 108.3MB). Peak RSS during a chat round-trip: <value> MB (spec budget: ~200MB).

**Verdict:** <GO/NO-GO based on results>.
```

- [ ] **Step 6: Update `BUILD_PLAN.md`**

Change the Phase 4 line from:

```
7. ⬜ Phase 4: chat + provider chain (Anthropic → Gemini → OpenAI-compat; work key dies 2026-07-31)
```

to:

```
7. ✅ Phase 4: chat + provider chain (Anthropic SDK / Gemini+OpenAI-compat via httpx, config-ordered fallback) + `agentic chat` CLI + panel chat/plate, off the main thread (docs/RAM_GATE.md)
```

- [ ] **Step 7: Commit**

```bash
git add docs/RAM_GATE.md BUILD_PLAN.md
git commit -m "docs: record Phase 4 chat/provider-chain smoke test"
```
