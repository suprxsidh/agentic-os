import subprocess
from datetime import datetime, time

import pytest

from agentic_os import cli
from agentic_os.calendar_types import CalendarEvent


@pytest.fixture
def env(monkeypatch, tmp_path):
    brain = tmp_path / "brain"
    brain.mkdir()
    subprocess.run(["git", "init", "-q", str(brain)], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.name", "t"], check=True)
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    return brain


def test_add_writes_brain_file(env, capsys):
    assert cli.main(["add", "invoice Acme !2026-07-10 @acme"]) == 0
    out = capsys.readouterr().out
    assert "added to freelance: invoice Acme (due 2026-07-10)" in out
    assert "- [ ] invoice Acme !2026-07-10 @acme" in (env / "tasks" / "freelance.md").read_text()


def test_list_shows_open_tasks(env, capsys):
    cli.main(["add", "buy milk"])
    capsys.readouterr()
    cli.main(["list"])
    out = capsys.readouterr().out
    assert "[ ] personal:1  buy milk" in out


def test_done_completes(env, capsys):
    cli.main(["add", "buy milk"])
    capsys.readouterr()
    assert cli.main(["done", "personal", "1"]) == 0
    assert "done: buy milk" in capsys.readouterr().out
    assert "- [x] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_sync_commits(env, capsys):
    cli.main(["add", "buy milk"])
    capsys.readouterr()
    cli.main(["sync"])  # add may have already committed (debounce state fresh) — sync then no-ops
    log = subprocess.run(
        ["git", "-C", str(env), "log", "--oneline"], capture_output=True, text=True
    ).stdout
    assert "agentd:" in log


def test_empty_list(env, capsys):
    cli.main(["list"])
    assert "no open tasks" in capsys.readouterr().out


def test_plate_shows_overdue_due_today_and_events(env, capsys, monkeypatch):
    def _fake_events(today):
        return [
            CalendarEvent(
                title="Standup",
                start=datetime.combine(today, time(9, 0)),
                end=datetime.combine(today, time(9, 30)),
                calendar_name="Work",
            )
        ]

    monkeypatch.setattr(cli, "_fetch_calendar_events", _fake_events)
    cli.main(["add", "buy milk"])
    capsys.readouterr()
    assert cli.main(["plate"]) == 0
    out = capsys.readouterr().out
    assert "What's on your plate" in out
    assert "Standup" in out
    assert "Work" in out


def test_plate_falls_back_to_no_events_when_calendar_unavailable(env, capsys, monkeypatch):
    def _raise(today):
        raise ImportError("no pyobjc")

    monkeypatch.setattr(cli, "_fetch_calendar_events", _raise)
    assert cli.main(["plate"]) == 0
    out = capsys.readouterr().out
    assert "calendar unavailable" in out


def test_plate_shows_access_not_granted_message(env, capsys, monkeypatch):
    from agentic_os.calendar_source import CalendarAccessDenied

    def _raise(today):
        raise CalendarAccessDenied()

    monkeypatch.setattr(cli, "_fetch_calendar_events", _raise)
    assert cli.main(["plate"]) == 0
    out = capsys.readouterr().out
    assert "calendar access not granted" in out
    assert "System Settings" in out
    assert "What's on your plate" in out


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
    assert "added to personal: buy milk" in out
    assert "- [ ] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_chat_with_no_actions_prints_reply_only(env, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_events_for_chat", lambda today: [])
    monkeypatch.setattr(cli, "_build_chain", lambda: _FakeChain("Just an answer, no actions."))
    assert cli.main(["chat", "hello"]) == 0
    out = capsys.readouterr().out
    assert "Just an answer, no actions." in out


def test_chat_shows_clean_error_when_no_providers_configured(env, capsys, monkeypatch):
    monkeypatch.setattr(cli, "_events_for_chat", lambda today: [])

    def _raise():
        raise ValueError("no providers configured, set at least one API key in .env")

    monkeypatch.setattr(cli, "_build_chain", _raise)
    assert cli.main(["chat", "hello"]) == 1
    out = capsys.readouterr().out
    assert "error: no providers configured" in out
