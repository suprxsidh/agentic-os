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
    assert a[:2] == ["claude", "-p"]
    assert "hi there" not in a
    assert r.kwargs["input"] == "hi there"
    assert a[a.index("--settings") + 1] == '{"disableAllHooks":true}'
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
    assert "stdin" not in kw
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
    assert r.kwargs["input"] == "user: a\nassistant: b\nuser: c"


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


def test_dash_leading_message_is_not_in_argv():
    r = _Runner()
    _run(r, messages=[ChatMessage("user", "--help me")])
    assert "--help me" not in r.argv
    assert r.kwargs["input"] == "--help me"


@pytest.mark.parametrize("result", ["", "   "])
def test_empty_result_raises(result):
    with pytest.raises(ProviderError, match="no text"):
        _run(_Runner(stdout=json.dumps({"is_error": False, "result": result})))


def test_run_until_json_returns_before_slow_exit():
    import sys
    import time

    from agentic_os.providers.claude_cli_adapter import _run_until_json

    code = "import sys,time,json;sys.stdin.read();print(json.dumps({'result':'ok'}),flush=True);time.sleep(30)"
    start = time.monotonic()
    done = _run_until_json([sys.executable, "-c", code], input="hi", cwd=None, timeout=20, env=None)
    assert time.monotonic() - start < 5
    assert json.loads(done.stdout) == {"result": "ok"} and done.returncode == 0


def test_run_until_json_times_out_and_kills():
    import subprocess
    import sys

    import pytest

    from agentic_os.providers.claude_cli_adapter import _run_until_json

    with pytest.raises(subprocess.TimeoutExpired):
        _run_until_json([sys.executable, "-c", "import time;time.sleep(30)"], input="", cwd=None, timeout=1, env=None)
