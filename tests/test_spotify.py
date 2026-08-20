import subprocess

from agentic_os import spotify


class _FakeResult:
    def __init__(self, returncode=0, stdout="", stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_control_play_sends_applescript_and_reports_playing(monkeypatch):
    calls = []

    def _fake_run(command, **kwargs):
        calls.append(command)
        return _FakeResult()

    monkeypatch.setattr(spotify.subprocess, "run", _fake_run)
    result = spotify.control("play")
    assert result == "Playing on Spotify."
    assert calls == [["osascript", "-e", 'tell application "Spotify" to play']]


def test_control_pause_sends_applescript_and_reports_paused(monkeypatch):
    calls = []
    monkeypatch.setattr(
        spotify.subprocess, "run", lambda command, **kwargs: calls.append(command) or _FakeResult()
    )
    result = spotify.control("pause")
    assert result == "Paused on Spotify."
    assert calls == [["osascript", "-e", 'tell application "Spotify" to pause']]


def test_control_next_sends_applescript_and_reports_skipped(monkeypatch):
    calls = []
    monkeypatch.setattr(
        spotify.subprocess, "run", lambda command, **kwargs: calls.append(command) or _FakeResult()
    )
    result = spotify.control("next")
    assert result == "Skipped to next track on Spotify."
    assert calls == [["osascript", "-e", 'tell application "Spotify" to next track']]


def test_control_is_case_and_whitespace_insensitive(monkeypatch):
    calls = []
    monkeypatch.setattr(
        spotify.subprocess, "run", lambda command, **kwargs: calls.append(command) or _FakeResult()
    )
    result = spotify.control("  PLAY  ")
    assert result == "Playing on Spotify."
    assert calls == [["osascript", "-e", 'tell application "Spotify" to play']]


def test_control_unknown_action_returns_message_without_calling_subprocess(monkeypatch):
    calls = []
    monkeypatch.setattr(spotify.subprocess, "run", lambda command, **kwargs: calls.append(command))
    result = spotify.control("shuffle")
    assert result == "Unknown Spotify action: 'shuffle'. Use play, pause, next, or search."
    assert calls == []


def test_control_applescript_nonzero_returncode_returns_error(monkeypatch):
    monkeypatch.setattr(
        spotify.subprocess,
        "run",
        lambda command, **kwargs: _FakeResult(returncode=1, stderr="not running"),
    )
    result = spotify.control("play")
    assert result == "Spotify AppleScript error: not running"


def test_control_osascript_timeout_returns_timed_out_message(monkeypatch):
    def _fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(cmd=command, timeout=5.0)

    monkeypatch.setattr(spotify.subprocess, "run", _fake_run)
    result = spotify.control("next")
    assert result == "Timed out sending 'next' to Spotify."


def test_control_osascript_oserror_returns_graceful_message(monkeypatch):
    monkeypatch.setattr(
        spotify.subprocess, "run", lambda command, **kwargs: (_ for _ in ()).throw(FileNotFoundError())
    )
    result = spotify.control("play")
    assert result == "Could not run osascript."


def test_control_search_without_query_asks_for_one(monkeypatch):
    calls = []
    monkeypatch.setattr(spotify.subprocess, "run", lambda command, **kwargs: calls.append(command))
    result = spotify.control("search")
    assert result == "Search requires a query. What should I search for?"
    assert calls == []


def test_control_search_opens_uri_and_autoplays(monkeypatch):
    calls = []

    def _fake_run(command, **kwargs):
        calls.append(command)
        return _FakeResult()

    monkeypatch.setattr(spotify.subprocess, "run", _fake_run)
    monkeypatch.setattr(spotify.time, "sleep", lambda seconds: None)
    result = spotify.control("search", query="daft punk")
    assert result == "Playing top result for 'daft punk' on Spotify."
    assert calls[0] == ["open", "spotify:search:daft%20punk"]
    assert calls[1][0] == "osascript"


def test_control_search_open_timeout_returns_timed_out_message(monkeypatch):
    def _fake_run(command, **kwargs):
        if command[0] == "open":
            raise subprocess.TimeoutExpired(cmd=command, timeout=5.0)
        raise AssertionError(f"unexpected command: {command}")

    monkeypatch.setattr(spotify.subprocess, "run", _fake_run)
    result = spotify.control("search", query="daft punk")
    assert result == "Timed out opening Spotify search."


def test_control_search_autoplay_failure_is_swallowed(monkeypatch):
    calls = []

    def _fake_run(command, **kwargs):
        calls.append(command)
        if command[0] == "open":
            return _FakeResult()
        raise OSError("no accessibility access")

    monkeypatch.setattr(spotify.subprocess, "run", _fake_run)
    monkeypatch.setattr(spotify.time, "sleep", lambda seconds: None)
    result = spotify.control("search", query="daft punk")
    assert result == "Playing top result for 'daft punk' on Spotify."
