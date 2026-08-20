import subprocess

from agentic_os import iterm


class _FakeResult:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_open_dir_expands_tilde_and_reports_success(monkeypatch, tmp_path):
    calls = []
    monkeypatch.setattr(iterm.os.path, "expanduser", lambda p: p.replace("~", "/Users/test"))

    def _fake_run(command, **kwargs):
        calls.append(command)
        return _FakeResult()

    monkeypatch.setattr(iterm.subprocess, "run", _fake_run)
    result = iterm.open_dir("~/Projects/vyoma")
    assert result == "Opened iTerm at /Users/test/Projects/vyoma."
    assert calls[0][0] == "osascript"
    script = calls[0][2]
    assert '"/Users/test/Projects/vyoma"' in script
    assert "create window with default profile" in script


def test_open_dir_escapes_quote_in_path(monkeypatch):
    calls = []
    monkeypatch.setattr(iterm.subprocess, "run", lambda command, **kwargs: calls.append(command) or _FakeResult())
    weird = '/tmp/weird"dir'
    result = iterm.open_dir(weird)
    assert result == f"Opened iTerm at {weird}."
    script = calls[0][2]
    assert '\\"' in script


def test_open_dir_timeout_returns_timed_out_message(monkeypatch):
    def _fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(cmd=command, timeout=5.0)

    monkeypatch.setattr(iterm.subprocess, "run", _fake_run)
    result = iterm.open_dir("/tmp/foo")
    assert result == "Timed out opening iTerm at '/tmp/foo'."


def test_open_dir_oserror_returns_graceful_message(monkeypatch):
    monkeypatch.setattr(
        iterm.subprocess, "run", lambda command, **kwargs: (_ for _ in ()).throw(FileNotFoundError())
    )
    result = iterm.open_dir("/tmp/foo")
    assert result == "Could not run osascript."


def test_open_dir_nonzero_returncode_returns_error_message(monkeypatch):
    monkeypatch.setattr(
        iterm.subprocess,
        "run",
        lambda command, **kwargs: _FakeResult(returncode=1, stderr="iTerm not running"),
    )
    result = iterm.open_dir("/tmp/foo")
    assert result == "AppleScript error opening iTerm: iTerm not running"


def test_run_command_sends_applescript_and_reports_success(monkeypatch):
    calls = []

    def _fake_run(command, **kwargs):
        calls.append(command)
        return _FakeResult()

    monkeypatch.setattr(iterm.subprocess, "run", _fake_run)
    result = iterm.run_command("echo hi")
    assert result == "Ran 'echo hi' in a new iTerm window."
    script = calls[0][2]
    assert '"echo hi"' in script
    assert "create window with default profile" in script


def test_run_command_escapes_quotes_and_backslashes(monkeypatch):
    calls = []
    monkeypatch.setattr(iterm.subprocess, "run", lambda command, **kwargs: calls.append(command) or _FakeResult())
    result = iterm.run_command('echo "hi" \\ there')
    assert result == 'Ran \'echo "hi" \\ there\' in a new iTerm window.'
    script = calls[0][2]
    assert '\\\\' in script
    assert '\\"hi\\"' in script


def test_run_command_timeout_returns_timed_out_message(monkeypatch):
    def _fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(cmd=command, timeout=5.0)

    monkeypatch.setattr(iterm.subprocess, "run", _fake_run)
    result = iterm.run_command("ls")
    assert result == "Timed out running command in iTerm."


def test_run_command_oserror_returns_graceful_message(monkeypatch):
    monkeypatch.setattr(
        iterm.subprocess, "run", lambda command, **kwargs: (_ for _ in ()).throw(FileNotFoundError())
    )
    result = iterm.run_command("ls")
    assert result == "Could not run osascript."


def test_run_command_nonzero_returncode_returns_error_message(monkeypatch):
    monkeypatch.setattr(
        iterm.subprocess,
        "run",
        lambda command, **kwargs: _FakeResult(returncode=1, stderr="iTerm not running"),
    )
    result = iterm.run_command("ls")
    assert result == "AppleScript error running command in iTerm: iTerm not running"
