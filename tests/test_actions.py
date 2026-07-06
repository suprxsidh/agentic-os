import subprocess
from datetime import date
from pathlib import Path

import pytest

from agentic_os.actions import ACTIONS, ActionContext, get_spec, run_action
from agentic_os.brain import BrainStore

TODAY = date(2026, 7, 6)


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


def _ctx(brain: Path) -> ActionContext:
    return ActionContext(store=BrainStore(brain), brain_root=brain, today=TODAY)


def test_registry_has_existing_actions_as_immediate():
    for name in ("add_task", "complete_task", "save_fact"):
        assert ACTIONS[name].execute == "immediate"
        assert ACTIONS[name].propose is None


def test_get_spec_unknown_action_raises_value_error():
    with pytest.raises(ValueError, match="unknown action"):
        get_spec({"action": "reticulate_splines"})


def test_get_spec_missing_action_key_raises_key_error():
    with pytest.raises(KeyError):
        get_spec({"text": "no action key"})


def test_run_action_add_task_creates_task(env):
    result = run_action(_ctx(env), {"action": "add_task", "text": "buy milk #personal"})
    assert "buy milk" in result
    assert "buy milk" in (env / "tasks" / "personal.md").read_text()


def test_run_action_complete_task(env):
    (env / "tasks").mkdir(exist_ok=True)
    (env / "tasks" / "personal.md").write_text("- [ ] pay rent\n")
    result = run_action(_ctx(env), {"action": "complete_task", "category": "personal", "index": 1})
    assert result == "completed: pay rent"


def test_run_action_save_fact_appends_to_memories(env):
    result = run_action(_ctx(env), {"action": "save_fact", "content": "gym is closed Sundays"})
    assert result == "saved fact: gym is closed Sundays"
    assert "- gym is closed Sundays" in (env / "memories" / "chat_facts.md").read_text()
