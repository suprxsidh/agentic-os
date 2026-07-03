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
    assert "added personal: learn Rust" in result


def test_submit_capture_with_due_date(env):
    """Add a work task with due date."""
    result = submit_capture("invoice Acme !2026-07-10 #work", date(2026, 7, 3))
    assert "added work: invoice Acme (due 2026-07-10)" in result


def test_submit_capture_freelance(env):
    """Add a freelance task (inferred from @client)."""
    result = submit_capture("proposal for X @acme", date(2026, 7, 3))
    assert "added freelance: proposal for X" in result
