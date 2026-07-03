from pathlib import Path

from agentic_os import config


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
