import subprocess
from datetime import date, datetime
from datetime import time as time_cls
from pathlib import Path

import pytest

from agentic_os import calendar_write
from agentic_os.actions import ACTIONS, ActionContext, ActionSpec, get_spec, run_action  # noqa: F401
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


def test_calendar_actions_registered_with_policies():
    assert ACTIONS["create_event"].execute == "immediate"
    assert ACTIONS["create_event"].propose is None
    for name in ("update_event", "delete_event"):
        assert ACTIONS[name].execute == "confirm"
        assert ACTIONS[name].propose is not None


def test_create_event_parses_and_calls_calendar_write(env, monkeypatch):
    calls = {}

    def fake_create(title, start, end, calendar_name=None):
        calls.update(title=title, start=start, end=end, calendar_name=calendar_name)
        return "created: Dentist"

    monkeypatch.setattr(calendar_write, "create_event", fake_create)
    result = run_action(_ctx(env), {
        "action": "create_event", "title": "Dentist",
        "start": "2026-07-09 15:00", "end": "2026-07-09 16:00", "calendar": "Personal",
    })
    assert result == "created: Dentist"
    assert calls["start"] == datetime(2026, 7, 9, 15, 0)
    assert calls["end"] == datetime(2026, 7, 9, 16, 0)
    assert calls["calendar_name"] == "Personal"


def test_create_event_missing_end_defaults_to_one_hour(env, monkeypatch):
    calls = {}

    def fake_create(title, start, end, calendar_name=None):
        calls.update(start=start, end=end)
        return "ok"

    monkeypatch.setattr(calendar_write, "create_event", fake_create)
    run_action(_ctx(env), {"action": "create_event", "title": "Call", "start": "2026-07-09 15:00"})
    assert calls["end"] == datetime(2026, 7, 9, 16, 0)


def test_create_event_bad_datetime_raises_value_error(env):
    with pytest.raises(ValueError):
        run_action(_ctx(env), {"action": "create_event", "title": "X", "start": "3pm thursday"})


def test_update_event_propose_validates_match_and_describes(env, monkeypatch):
    def fake_find(title, on_date, start_time=None):
        assert title == "standup"
        assert on_date == date(2026, 7, 7)
        assert start_time == time_cls(9, 30)
        return calendar_write.MatchResult(
            [("Team standup", datetime(2026, 7, 7, 9, 30), "'Team standup' 2026-07-07 09:30 (Work)", None)]
        )

    monkeypatch.setattr(calendar_write, "find_event", fake_find)
    cmd = {"action": "update_event", "title": "standup", "date": "2026-07-07",
           "start_time": "09:30", "new_start": "2026-07-07 14:00"}
    description = ACTIONS["update_event"].propose(_ctx(env), cmd)
    assert "'Team standup' 2026-07-07 09:30 (Work)" in description
    assert "2026-07-07 14:00" in description


def test_update_event_propose_ambiguous_raises(env, monkeypatch):
    two = calendar_write.MatchResult([
        ("Team standup", datetime(2026, 7, 7, 9, 30), "'Team standup' 2026-07-07 09:30", None),
        ("Standup retro", datetime(2026, 7, 7, 14, 0), "'Standup retro' 2026-07-07 14:00", None),
    ])
    monkeypatch.setattr(calendar_write, "find_event", lambda *a, **k: two)
    cmd = {"action": "update_event", "title": "standup", "date": "2026-07-07", "new_title": "x"}
    with pytest.raises(ValueError, match="2 events match"):
        ACTIONS["update_event"].propose(_ctx(env), cmd)


def test_update_event_handler_calls_calendar_write(env, monkeypatch):
    calls = {}

    def fake_update(title, on_date, *, start_time=None, new_title=None, new_start=None, new_end=None):
        calls.update(title=title, on_date=on_date, new_start=new_start)
        return "updated"

    monkeypatch.setattr(calendar_write, "update_event", fake_update)
    result = run_action(_ctx(env), {
        "action": "update_event", "title": "standup", "date": "2026-07-07",
        "new_start": "2026-07-07 14:00",
    })
    assert result == "updated"
    assert calls["on_date"] == date(2026, 7, 7)
    assert calls["new_start"] == datetime(2026, 7, 7, 14, 0)


def test_delete_event_propose_and_handler(env, monkeypatch):
    one = calendar_write.MatchResult(
        [("Dentist", datetime(2026, 7, 9, 15, 0), "'Dentist' 2026-07-09 15:00 (Personal)", None)]
    )
    monkeypatch.setattr(calendar_write, "find_event", lambda *a, **k: one)
    monkeypatch.setattr(calendar_write, "delete_event", lambda *a, **k: "deleted 'Dentist'")
    cmd = {"action": "delete_event", "title": "dentist", "date": "2026-07-09"}
    description = ACTIONS["delete_event"].propose(_ctx(env), cmd)
    assert description.startswith("Cancel ")
    assert run_action(_ctx(env), cmd) == "deleted 'Dentist'"


def test_registry_has_complete_project_action_as_immediate():
    assert ACTIONS["complete_project_action"].execute == "immediate"
    assert ACTIONS["complete_project_action"].propose is None


def test_run_action_complete_project_action_removes_item(env):
    projects = env / "projects"
    projects.mkdir()
    (projects / "blue-ocean.md").write_text("## Next 3 actions\n1. Write Plan 2\n")
    result = run_action(_ctx(env), {
        "action": "complete_project_action", "project": "blue-ocean", "index": 1,
    })
    assert result == "removed from blue-ocean next actions: Write Plan 2"
    assert (projects / "blue-ocean.md").read_text().strip().endswith(
        "1. (update from latest session)"
    )


def test_complete_project_action_unknown_project_raises_value_error(env):
    with pytest.raises(ValueError, match="no project file"):
        run_action(_ctx(env), {
            "action": "complete_project_action", "project": "nope", "index": 1,
        })


def test_mute_loop_action(env):
    from agentic_os.loops import Loop, read_loops, write_loops

    write_loops(env, [Loop("proj-vyoma", "vyoma blocked on API schema")])
    ctx = _ctx(env)
    result = run_action(ctx, {"action": "mute_loop", "key": "vyoma"})
    assert "muted" in result and "vyoma" in result
    assert read_loops(env)[0].status == "muted"


def test_open_app_registered_as_immediate():
    assert ACTIONS["open_app"].execute == "immediate"
    assert ACTIONS["open_app"].propose is None


def test_open_app_action_calls_mac_apps_and_returns_result(env, monkeypatch):
    from agentic_os import mac_apps

    monkeypatch.setattr(mac_apps, "open_app", lambda name: f"opened {name}.")
    ctx = _ctx(env)
    result = run_action(ctx, {"action": "open_app", "name": "Arc"})
    assert result == "opened Arc."
