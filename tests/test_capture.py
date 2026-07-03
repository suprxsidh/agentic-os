import subprocess
from datetime import date

import pytest

from agentic_os.capture import submit_capture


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


def test_submit_capture_personal(env):
    """Add a personal task without due date."""
    result = submit_capture("learn Rust", date(2026, 7, 3))
    assert result == "added to personal: learn Rust"
    assert "- [ ] learn Rust" in (env / "tasks" / "personal.md").read_text()


def test_submit_capture_with_due_date(env):
    """Add a work task with due date."""
    result = submit_capture("invoice Acme !2026-07-10 #work", date(2026, 7, 3))
    assert result == "added to work: invoice Acme (due 2026-07-10)"
    assert "- [ ] invoice Acme !2026-07-10" in (env / "tasks" / "work.md").read_text()


def test_submit_capture_freelance(env):
    """Add a freelance task (inferred from @client)."""
    result = submit_capture("proposal for X @acme", date(2026, 7, 3))
    assert result == "added to freelance: proposal for X"
    assert "- [ ] proposal for X @acme" in (env / "tasks" / "freelance.md").read_text()


def test_submit_capture_triggers_debounced_commit(env):
    """Verify that submit_capture triggers a debounced git commit with 'agentd:' prefix."""
    submit_capture("buy milk", date(2026, 7, 3))
    result = subprocess.run(
        ["git", "-C", str(env), "log", "--oneline"],
        capture_output=True,
        text=True,
        check=True
    )
    assert "agentd: add task (personal)" in result.stdout
