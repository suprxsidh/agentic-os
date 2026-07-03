import subprocess

import pytest

from agentic_os import cli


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
