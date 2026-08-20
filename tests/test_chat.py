import subprocess
from datetime import date, datetime

import pytest

from agentic_os import calendar_write
from agentic_os.brain import BrainStore
from agentic_os.chat import PendingAction, execute_pending, handle_chat_message
from agentic_os.providers import ChatMessage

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


class _RecordingChain:
    def __init__(self, reply):
        self._reply = reply
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, list(messages)))
        return self._reply


def test_history_is_threaded_into_provider_call(env):
    store = BrainStore(env)
    chain = _RecordingChain("sure")
    history = [
        ChatMessage(role="user", content="add dentist tomorrow"),
        ChatMessage(role="assistant", content="what time?"),
    ]
    handle_chat_message(store, env, chain, [], "3pm", TODAY, history=history)
    tier, system, messages = chain.calls[0]
    assert tier == "smart"
    assert [m.content for m in messages] == ["add dentist tomorrow", "what time?", "3pm"]
    assert messages[-1].role == "user"


def test_system_prompt_states_today(env):
    chain = _RecordingChain("hi")
    handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    _, system, _ = chain.calls[0]
    assert "2026-07-04" in system


def test_persona_file_reaches_system_prompt(tmp_path, monkeypatch):
    brain = tmp_path / "brain"
    (brain / "kai").mkdir(parents=True)
    (brain / "kai" / "persona.md").write_text("You are my custom persona.")
    subprocess.run(["git", "init", "-q", str(brain)], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(brain), "config", "user.name", "t"], check=True)
    monkeypatch.setenv("AGENTIC_BRAIN", str(brain))
    monkeypatch.setenv("AGENTIC_STATE", str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    chain = _RecordingChain("hi")
    handle_chat_message(BrainStore(brain), brain, chain, [], "hello", TODAY)
    _, system, _ = chain.calls[0]
    assert "You are my custom persona." in system


def test_no_history_still_works(env):
    chain = _RecordingChain("hi")
    result = handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    assert result.reply == "hi"
    assert result.pending == []


def test_create_event_action_executes_immediately(env, monkeypatch):
    monkeypatch.setattr(calendar_write, "create_event", lambda *a, **k: "created: Dentist")
    reply = (
        'ok\n```actions\n[{"action": "create_event", "title": "Dentist", '
        '"start": "2026-07-09 15:00"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert result.actions_taken == ["created: Dentist"]
    assert result.pending == []


def test_update_event_action_becomes_pending_not_executed(env, monkeypatch):
    one = calendar_write.MatchResult(
        [("Standup", datetime(2026, 7, 7, 9, 30), "'Standup' 2026-07-07 09:30 (Work)", None)]
    )
    monkeypatch.setattr(calendar_write, "find_event", lambda *a, **k: one)
    executed = []
    monkeypatch.setattr(calendar_write, "update_event", lambda *a, **k: executed.append(1))
    reply = (
        'ok\n```actions\n[{"action": "update_event", "title": "standup", '
        '"date": "2026-07-07", "new_start": "2026-07-07 14:00"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert executed == []  # confirm policy: proposed, never executed inline
    assert len(result.pending) == 1
    assert result.pending[0].id == 1
    assert "'Standup' 2026-07-07 09:30 (Work)" in result.pending[0].description
    assert result.pending[0].command["action"] == "update_event"
    assert result.actions_taken == [f"proposed: {result.pending[0].description}"]


def test_ambiguous_match_surfaces_error_line(env, monkeypatch):
    two = calendar_write.MatchResult([
        ("A standup", datetime(2026, 7, 7, 9, 0), "'A standup' 09:00", None),
        ("B standup", datetime(2026, 7, 7, 10, 0), "'B standup' 10:00", None),
    ])
    monkeypatch.setattr(calendar_write, "find_event", lambda *a, **k: two)
    reply = (
        'ok\n```actions\n[{"action": "delete_event", "title": "standup", '
        '"date": "2026-07-07"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert result.pending == []
    assert len(result.actions_taken) == 1
    assert result.actions_taken[0].startswith("error executing action:")
    assert "2 events match" in result.actions_taken[0]


def test_calendar_write_denied_surfaces_friendly_line(env, monkeypatch):
    def raise_denied(*a, **k):
        raise calendar_write.CalendarWriteDenied()

    monkeypatch.setattr(calendar_write, "create_event", raise_denied)
    reply = (
        'ok\n```actions\n[{"action": "create_event", "title": "X", '
        '"start": "2026-07-09 15:00"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert result.actions_taken == [
        "calendar write access needed — grant Full Calendar Access in "
        "System Settings → Privacy & Security"
    ]


def test_one_bad_action_does_not_kill_the_rest(env, monkeypatch):
    monkeypatch.setattr(calendar_write, "create_event", lambda *a, **k: "created: Y")
    reply = (
        'ok\n```actions\n[{"action": "bogus"}, {"action": "create_event", '
        '"title": "Y", "start": "2026-07-09 15:00"}]\n```'
    )
    result = handle_chat_message(BrainStore(env), env, _RecordingChain(reply), [], "x", TODAY)
    assert result.actions_taken[0].startswith("error executing action:")
    assert result.actions_taken[1] == "created: Y"


def test_execute_pending_runs_the_command(env, monkeypatch):
    monkeypatch.setattr(calendar_write, "delete_event", lambda *a, **k: "deleted 'Dentist'")
    pending = PendingAction(
        id=1, description="Cancel 'Dentist'",
        command={"action": "delete_event", "title": "dentist", "date": "2026-07-09"},
    )
    assert execute_pending(BrainStore(env), env, TODAY, pending) == "deleted 'Dentist'"


def test_execute_pending_surfaces_errors_without_raising(env, monkeypatch):
    def raise_gone(*a, **k):
        raise ValueError("no matching event")

    monkeypatch.setattr(calendar_write, "delete_event", raise_gone)
    pending = PendingAction(
        id=1, description="Cancel 'Dentist'",
        command={"action": "delete_event", "title": "dentist", "date": "2026-07-09"},
    )
    result = execute_pending(BrainStore(env), env, TODAY, pending)
    assert result == "error executing action: no matching event"


def test_complete_project_action_edits_project_file_and_strips_block(env):
    store = BrainStore(env)
    projects = env / "projects"
    projects.mkdir()
    (projects / "blue-ocean.md").write_text("## Next 3 actions\n1. Write Plan 2\n")
    reply = (
        "Nice, marking that done.\n```actions\n"
        '[{"action": "complete_project_action", "project": "blue-ocean", "index": 1}]\n```'
    )
    chain = _FakeChain(reply)
    result = handle_chat_message(store, env, chain, [], "blue-ocean plan 2 is done", TODAY)
    assert result.reply == "Nice, marking that done."
    assert result.actions_taken == ["removed from blue-ocean next actions: Write Plan 2"]
    assert "1. (update from latest session)" in (projects / "blue-ocean.md").read_text()


def test_complete_project_action_commits_the_projects_dir(env):
    store = BrainStore(env)
    projects = env / "projects"
    projects.mkdir()
    (projects / "blue-ocean.md").write_text("## Next 3 actions\n1. Write Plan 2\n")
    # commit the seed file first — in the real brain repo project files are
    # tracked and clean when a chat turn starts, so the action's edit is the
    # only delta the before/after snapshot sees.
    subprocess.run(["git", "-C", str(env), "add", "."], check=True)
    subprocess.run(["git", "-C", str(env), "commit", "-q", "-m", "seed"], check=True)
    reply = (
        'ok\n```actions\n'
        '[{"action": "complete_project_action", "project": "blue-ocean", "index": 1}]\n```'
    )
    handle_chat_message(store, env, _FakeChain(reply), [], "done", TODAY)
    status = subprocess.run(
        ["git", "-C", str(env), "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    # the edited project file was committed (no longer dirty)...
    assert "projects/blue-ocean.md" not in status
    # ...but an unrelated untracked dir the action never touched is NOT swept in
    assert "tasks/" in status
    log = subprocess.run(
        ["git", "-C", str(env), "log", "--oneline"], capture_output=True, text=True
    ).stdout
    assert "agentd: chat actions" in log


def test_upcoming_events_reach_the_system_prompt(env):
    from agentic_os.calendar_types import CalendarEvent

    chain = _RecordingChain("hi")
    upcoming = [
        CalendarEvent("B1 smoke", datetime(2026, 7, 5, 15), datetime(2026, 7, 5, 16), "Personal"),
    ]
    handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY, upcoming=upcoming)
    _, system, _ = chain.calls[0]
    assert "Upcoming events" in system
    assert "B1 smoke" in system


def test_system_prompt_lists_real_capabilities_from_registry(env):
    from agentic_os.actions import ACTIONS

    chain = _RecordingChain("hi")
    handle_chat_message(BrainStore(env), env, chain, [], "what can you do?", TODAY)
    _, system, _ = chain.calls[0]
    for name in ACTIONS:
        assert name in system


def test_system_prompt_includes_directives_placeholder_when_none(env):
    chain = _RecordingChain("hi")
    handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    _, system, _ = chain.calls[0]
    assert "(none yet)" in system


def test_system_prompt_includes_saved_directives(env):
    from agentic_os.directives import append_directive

    append_directive(env, "always separate work from personal", when=TODAY)
    chain = _RecordingChain("hi")
    handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    _, system, _ = chain.calls[0]
    assert "always separate work from personal" in system


# --- Never-Silent Contract ---------------------------------------------


class _SequenceChain:
    """Returns each reply in `replies` in order, one per .complete() call;
    records the messages it was called with."""

    def __init__(self, replies):
        self._replies = list(replies)
        self.calls = []

    def complete(self, tier, system, messages):
        self.calls.append((tier, system, list(messages)))
        return self._replies.pop(0)


def test_empty_completion_retries_once_and_succeeds(env):
    chain = _SequenceChain(["", "second attempt worked"])
    result = handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    assert result.reply == "second attempt worked"
    assert len(chain.calls) == 2


def test_empty_completion_retry_uses_reworded_not_literal_prompt(env):
    chain = _SequenceChain(["", "ok now"])
    handle_chat_message(BrainStore(env), env, chain, [], "hello there", TODAY)
    first_messages = chain.calls[0][2]
    second_messages = chain.calls[1][2]
    first_user_text = first_messages[-1].content
    second_user_text = second_messages[-1].content
    assert first_user_text == "hello there"
    assert second_user_text != first_user_text
    assert "hello there" in second_user_text  # original intent preserved


def test_empty_completion_twice_returns_persona_voiced_fallback_not_silence(env):
    chain = _SequenceChain(["", ""])
    result = handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    assert result.reply.strip() != ""
    assert "Suprasidh" in result.reply
    assert len(chain.calls) == 2


def test_whitespace_only_completion_counts_as_empty(env):
    chain = _SequenceChain(["   \n  ", "real reply"])
    result = handle_chat_message(BrainStore(env), env, chain, [], "hello", TODAY)
    assert result.reply == "real reply"
