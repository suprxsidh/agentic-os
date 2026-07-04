import subprocess
from datetime import date

import pytest

from agentic_os.brain import BrainStore
from agentic_os.chat import handle_chat_message

TODAY = date(2026, 7, 4)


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


class _FakeChain:
    def __init__(self, reply):
        self._reply = reply

    def complete(self, tier, system, messages):
        return self._reply


def test_plain_reply_with_no_actions_passes_through(env):
    store = BrainStore(env)
    chain = _FakeChain("Sure, here's the answer.")
    result = handle_chat_message(store, env, chain, [], "what's up?", TODAY)
    assert result.reply == "Sure, here's the answer."
    assert result.actions_taken == []


def test_add_task_action_creates_task_and_strips_block(env):
    store = BrainStore(env)
    reply = (
        "Sure, adding that.\n```actions\n"
        '[{"action": "add_task", "text": "buy milk #personal"}]\n```'
    )
    chain = _FakeChain(reply)
    result = handle_chat_message(store, env, chain, [], "add buy milk", TODAY)
    assert result.reply == "Sure, adding that."
    # NOTE: brief assumed "added personal: buy milk"; real submit_capture() (Phase 1,
    # confirmed against tests/test_capture.py and tests/test_cli.py) returns
    # "added to {category}: {text}" — adjusted to match the real interface.
    assert result.actions_taken == ["added to personal: buy milk"]
    assert "- [ ] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_complete_task_action(env):
    store = BrainStore(env)
    from agentic_os.task_model import Task
    store.add(Task(text="buy milk"), "personal")
    chain = _FakeChain(
        'Done.\n```actions\n[{"action": "complete_task", "category": "personal", "index": 1}]\n```'
    )
    result = handle_chat_message(store, env, chain, [], "mark it done", TODAY)
    assert result.actions_taken == ["completed: buy milk"]
    assert "- [x] buy milk" in (env / "tasks" / "personal.md").read_text()


def test_save_fact_action_writes_memories_file(env):
    store = BrainStore(env)
    chain = _FakeChain(
        'Got it.\n```actions\n[{"action": "save_fact", "content": "wifi password is on the router"}]\n```'
    )
    result = handle_chat_message(store, env, chain, [], "remember the wifi password", TODAY)
    assert result.actions_taken == ["saved fact: wifi password is on the router"]
    assert "wifi password is on the router" in (env / "memories" / "chat_facts.md").read_text()


def test_malformed_actions_json_reports_error_without_crashing(env):
    store = BrainStore(env)
    chain = _FakeChain("Sure.\n```actions\nnot json\n```")
    result = handle_chat_message(store, env, chain, [], "hi", TODAY)
    assert result.actions_taken
    assert "error" in result.actions_taken[0].lower()


def test_complete_task_with_bad_index_reports_error_without_crashing(env):
    store = BrainStore(env)
    from agentic_os.task_model import Task
    store.add(Task(text="buy milk"), "personal")
    chain = _FakeChain(
        'Done.\n```actions\n'
        '[{"action": "complete_task", "category": "personal", "index": 99}]\n```'
    )
    result = handle_chat_message(store, env, chain, [], "mark it done", TODAY)
    assert result.actions_taken
    assert "error" in result.actions_taken[0].lower()


def test_actions_block_bare_object_reports_error_without_crashing(env):
    store = BrainStore(env)
    chain = _FakeChain(
        'Sure.\n```actions\n{"action": "add_task", "text": "buy milk"}\n```'
    )
    result = handle_chat_message(store, env, chain, [], "add buy milk", TODAY)
    assert result.actions_taken
    assert "error" in result.actions_taken[0].lower()
