import os
from datetime import time
from pathlib import Path

from agentic_os import config
from agentic_os.config import load_env


def test_brain_root_default(monkeypatch):
    monkeypatch.delenv("AGENTIC_BRAIN", raising=False)
    assert config.brain_root() == Path.home() / "brain"


def test_brain_root_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTIC_BRAIN", str(tmp_path / "fakebrain"))
    assert config.brain_root() == tmp_path / "fakebrain"


def test_state_dir_created(monkeypatch, tmp_path):
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    d = config.state_dir()
    assert d == tmp_path / "state"
    assert d.is_dir()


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


def test_digest_time_default(monkeypatch):
    monkeypatch.delenv("DIGEST_TIME", raising=False)
    assert config.digest_time() == time(8, 0)


def test_digest_time_env_override(monkeypatch):
    monkeypatch.setenv("DIGEST_TIME", "07:30")
    assert config.digest_time() == time(7, 30)
