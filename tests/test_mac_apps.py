import subprocess

from agentic_os import mac_apps


class _FakeResult:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def _fake_run_factory(app_paths, osascript_calls):
    def _fake_run(command, **kwargs):
        if command[0] == "mdfind":
            return _FakeResult(returncode=0, stdout="\n".join(app_paths))
        if command[0] == "osascript":
            osascript_calls.append(command)
            return _FakeResult(returncode=0, stdout="", stderr="")
        raise AssertionError(f"unexpected command: {command}")

    return _fake_run


def test_open_app_exact_match_activates_and_reports_success(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(["/Applications/Arc.app", "/Applications/iTerm.app"], calls),
    )
    result = mac_apps.open_app("Arc")
    assert result == "opened Arc."
    assert calls == [["osascript", "-e", 'tell application "Arc" to activate']]


def test_open_app_matches_case_insensitively(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(["/Applications/Arc.app", "/Applications/iTerm.app"], calls),
    )
    result = mac_apps.open_app("arc")
    assert result == "opened Arc."
    assert calls == [["osascript", "-e", 'tell application "Arc" to activate']]


def test_open_app_fuzzy_partial_name_matches_full_app_name(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(["/Applications/System Settings.app", "/Applications/iTerm.app"], calls),
    )
    result = mac_apps.open_app("settings")
    assert result == "opened System Settings."
    assert calls == [["osascript", "-e", 'tell application "System Settings" to activate']]


def test_open_app_fuzzy_match_does_not_pick_unrelated_short_word(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(
            ["/Applications/Google Chrome.app", "/Applications/Home.app"], calls
        ),
    )
    result = mac_apps.open_app("chrome")
    assert result == "opened Google Chrome."
    assert calls == [["osascript", "-e", 'tell application "Google Chrome" to activate']]


def test_open_app_no_match_returns_not_found_without_calling_osascript(monkeypatch):
    calls = []
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory(["/Applications/Arc.app"], calls),
    )
    result = mac_apps.open_app("some totally unrelated app name")
    assert result == "No installed application matching 'some totally unrelated app name'."
    assert calls == []


def test_open_app_mdfind_empty_returns_graceful_message(monkeypatch):
    def _fake_run(command, **kwargs):
        assert command[0] == "mdfind"
        return _FakeResult(returncode=0, stdout="")

    monkeypatch.setattr(mac_apps.subprocess, "run", _fake_run)
    result = mac_apps.open_app("Arc")
    assert result == "Could not index installed applications (Spotlight unavailable)."


def test_open_app_mdfind_nonzero_returncode_returns_graceful_message(monkeypatch):
    def _fake_run(command, **kwargs):
        assert command[0] == "mdfind"
        return _FakeResult(returncode=1, stdout="", stderr="boom")

    monkeypatch.setattr(mac_apps.subprocess, "run", _fake_run)
    result = mac_apps.open_app("Arc")
    assert result == "Could not index installed applications (Spotlight unavailable)."


def test_open_app_escapes_quote_in_matched_name(monkeypatch):
    calls = []
    weird_name = 'Weird"App'
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory([f"/Applications/{weird_name}.app"], calls),
    )
    result = mac_apps.open_app(weird_name)
    assert result == f"opened {weird_name}."
    assert calls == [["osascript", "-e", 'tell application "Weird\\"App" to activate']]


def test_open_app_escapes_backslash_in_matched_name(monkeypatch):
    calls = []
    weird_name = "Weird\\App"
    monkeypatch.setattr(
        mac_apps.subprocess,
        "run",
        _fake_run_factory([f"/Applications/{weird_name}.app"], calls),
    )
    result = mac_apps.open_app(weird_name)
    assert result == f"opened {weird_name}."
    assert calls == [["osascript", "-e", 'tell application "Weird\\\\App" to activate']]


def test_open_app_index_applications_oserror_returns_graceful_message(monkeypatch):
    def _fake_run(command, **kwargs):
        assert command[0] == "mdfind"
        raise PermissionError("mdfind not executable")

    monkeypatch.setattr(mac_apps.subprocess, "run", _fake_run)
    result = mac_apps.open_app("Arc")
    assert result == "Could not index installed applications (Spotlight unavailable)."


def test_open_app_osascript_timeout_returns_timed_out_message(monkeypatch):
    def _fake_run(command, **kwargs):
        if command[0] == "mdfind":
            return _FakeResult(returncode=0, stdout="/Applications/Arc.app")
        if command[0] == "osascript":
            raise subprocess.TimeoutExpired(cmd=command, timeout=5.0)
        raise AssertionError(f"unexpected command: {command}")

    monkeypatch.setattr(mac_apps.subprocess, "run", _fake_run)
    result = mac_apps.open_app("Arc")
    assert result == "Timed out opening 'Arc'."


def test_open_app_osascript_oserror_returns_graceful_message(monkeypatch):
    def _fake_run(command, **kwargs):
        if command[0] == "mdfind":
            return _FakeResult(returncode=0, stdout="/Applications/Arc.app")
        if command[0] == "osascript":
            raise FileNotFoundError("osascript missing")
        raise AssertionError(f"unexpected command: {command}")

    monkeypatch.setattr(mac_apps.subprocess, "run", _fake_run)
    result = mac_apps.open_app("Arc")
    assert result == "Could not run osascript."


def test_open_app_osascript_nonzero_returncode_returns_error_message(monkeypatch):
    def _fake_run(command, **kwargs):
        if command[0] == "mdfind":
            return _FakeResult(returncode=0, stdout="/Applications/Arc.app")
        if command[0] == "osascript":
            return _FakeResult(returncode=1, stdout="", stderr="not authorized")
        raise AssertionError(f"unexpected command: {command}")

    monkeypatch.setattr(mac_apps.subprocess, "run", _fake_run)
    result = mac_apps.open_app("Arc")
    assert result == "AppleScript error opening 'Arc': not authorized"
