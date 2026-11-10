import json
import subprocess
from types import SimpleNamespace

import pytest

from agentic_os.providers import ChatMessage, ProviderError
from agentic_os.providers.claude_cli_adapter import ClaudeCliAdapter
from agentic_os.providers.config import ProviderConfig

CFG = ProviderConfig(name="claude_cli", api_key="", model_cheap="haiku", model_smart="sonnet")


class _Runner:
    def __init__(self, stdout=None, returncode=0, stderr="", exc=None):
        self.stdout = json.dumps({"is_error": False, "result": "hello"}) if stdout is None else stdout
        self.returncode, self.stderr, self.exc = returncode, stderr, exc
        self.argv = self.kwargs = None

    def __call__(self, argv, **kwargs):
        self.argv, self.kwargs = argv, kwargs
        if self.exc:
            raise self.exc
        return SimpleNamespace(stdout=self.stdout, stderr=self.stderr, returncode=self.returncode)


def _run(runner, tier="cheap", system="sys", messages=None):
    msgs = messages or [ChatMessage(role="user", content="hi there")]
    return ClaudeCliAdapter(CFG, runner=runner).complete(tier, system, msgs)


def test_good_run_returns_result_and_argv():
    r = _Runner()
    assert _run(r) == "hello"
    a = r.argv
    assert a[:3] == ["claude", "-p", "hi there"]
    for flag in ("--setting-sources", "--disable-slash-commands", "--strict-mcp-config",
                 "--no-session-persistence"):
        assert flag in a
    assert a[a.index("--setting-sources") + 1] == ""
    assert a[a.index("--output-format") + 1] == "json"
    assert a[a.index("--model") + 1] == "haiku"
    assert a[a.index("--system-prompt") + 1] == "sys"
    assert a[a.index("--max-budget-usd") + 1] == "0.10"
    assert a[a.index("--tools") + 1] == ""


def test_smart_tier_uses_sonnet():
    r = _Runner()
    _run(r, tier="smart")
    assert r.argv[r.argv.index("--model") + 1] == "sonnet"


def test_run_options_and_env(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret")
    monkeypatch.setenv("GEMINI_API_KEY", "g-secret")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    r = _Runner()
    _run(r)
    kw = r.kwargs
    assert kw["timeout"] == 60
    assert kw["stdin"] == subprocess.DEVNULL
    assert kw["cwd"]
    env = kw["env"]
    for bad in ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "ANTHROPIC_BASE_URL"):
        assert bad not in env
    assert set(env) <= {"HOME", "USER", "LOGNAME", "SHELL", "TMPDIR", "LANG", "LC_ALL", "TERM", "PATH"}
    assert env["PATH"].split(":")[1] == "/opt/homebrew/bin"
    assert env["PATH"].split(":")[0].endswith(".local/bin")


def test_cwd_is_fresh_temp_dir_each_call():
    r1, r2 = _Runner(), _Runner()
    _run(r1)
    _run(r2)
    assert r1.kwargs["cwd"] != r2.kwargs["cwd"]


def test_multi_message_joined_as_role_lines():
    r = _Runner()
    _run(r, messages=[ChatMessage("user", "a"), ChatMessage("assistant", "b"), ChatMessage("user", "c")])
    assert r.argv[2] == "user: a\nassistant: b\nuser: c"


def test_is_error_raises_with_clipped_result():
    out = json.dumps({"is_error": True, "result": "Not logged in " + "x" * 300})
    with pytest.raises(ProviderError) as e:
        _run(_Runner(stdout=out))
    assert str(e.value).startswith("Not logged in")
    assert len(str(e.value)) <= 120


def test_nonzero_exit_raises():
    with pytest.raises(ProviderError, match="boom"):
        _run(_Runner(stdout="", returncode=1, stderr="boom"))


def test_invalid_json_raises():
    with pytest.raises(ProviderError, match="not valid JSON"):
        _run(_Runner(stdout="garbage"))


def test_timeout_raises():
    with pytest.raises(ProviderError, match="timed out"):
        _run(_Runner(exc=subprocess.TimeoutExpired("claude", 60)))


def test_missing_binary_raises():
    with pytest.raises(ProviderError, match="not found"):
        _run(_Runner(exc=FileNotFoundError()))
