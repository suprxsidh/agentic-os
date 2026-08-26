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


def test_control_spotify_registered_as_immediate():
    assert ACTIONS["control_spotify"].execute == "immediate"
    assert ACTIONS["control_spotify"].propose is None


def test_control_spotify_action_calls_spotify_module_and_returns_result(env, monkeypatch):
    from agentic_os import spotify

    calls = []
    monkeypatch.setattr(
        spotify, "control", lambda action, query=None: calls.append((action, query)) or "Playing on Spotify."
    )
    ctx = _ctx(env)
    result = run_action(ctx, {"action": "control_spotify", "spotify_action": "play"})
    assert result == "Playing on Spotify."
    assert calls == [("play", None)]


def test_control_spotify_action_passes_query_through(env, monkeypatch):
    from agentic_os import spotify

    calls = []
    monkeypatch.setattr(
        spotify, "control", lambda action, query=None: calls.append((action, query)) or "ok"
    )
    ctx = _ctx(env)
    run_action(ctx, {"action": "control_spotify", "spotify_action": "search", "query": "daft punk"})
    assert calls == [("search", "daft punk")]


def test_open_terminal_dir_registered_as_immediate():
    assert ACTIONS["open_terminal_dir"].execute == "immediate"
    assert ACTIONS["open_terminal_dir"].propose is None


def test_open_terminal_dir_action_calls_iterm_module_and_returns_result(env, monkeypatch):
    from agentic_os import iterm

    monkeypatch.setattr(iterm, "open_dir", lambda path: f"Opened iTerm at {path}.")
    ctx = _ctx(env)
    result = run_action(ctx, {"action": "open_terminal_dir", "path": "~/coding-projects/agentic-os"})
    assert result == "Opened iTerm at ~/coding-projects/agentic-os."


def test_run_terminal_command_registered_as_confirm():
    assert ACTIONS["run_terminal_command"].execute == "confirm"
    assert ACTIONS["run_terminal_command"].propose is not None


def test_run_terminal_command_propose_describes_command_without_running_it(env, monkeypatch):
    from agentic_os import iterm

    calls = []
    monkeypatch.setattr(iterm, "run_command", lambda command: calls.append(command) or "ran it")
    description = ACTIONS["run_terminal_command"].propose(_ctx(env), {"command": "echo hi"})
    assert description == "Run in a new iTerm window: echo hi"
    assert calls == []  # propose must never execute the command


def test_run_terminal_command_propose_missing_command_raises_value_error(env):
    with pytest.raises(ValueError, match="run_terminal_command needs"):
        ACTIONS["run_terminal_command"].propose(_ctx(env), {})


def test_run_terminal_command_action_calls_iterm_module_and_returns_result(env, monkeypatch):
    from agentic_os import iterm

    calls = []
    monkeypatch.setattr(
        iterm, "run_command", lambda command: calls.append(command) or f"Ran '{command}' in a new iTerm window."
    )
    ctx = _ctx(env)
    result = run_action(ctx, {"action": "run_terminal_command", "command": "echo hi"})
    assert result == "Ran 'echo hi' in a new iTerm window."
    assert calls == ["echo hi"]


# --- list_events / delete_events / save_directive (never-silent calendar --
# degradation + durable directives) ----------------------------------------


def test_registry_has_list_events_as_immediate_and_delete_events_as_confirm():
    assert ACTIONS["list_events"].execute == "immediate"
    assert ACTIONS["delete_events"].execute == "confirm"
    assert ACTIONS["save_directive"].execute == "immediate"


def test_list_events_reports_found_events(env, monkeypatch):
    from agentic_os import calendar_source
    from agentic_os.calendar_types import CalendarEvent

    events = [
        CalendarEvent("GN5008 lecture", datetime(2026, 7, 7, 9, 0), datetime(2026, 7, 7, 10, 0), "University"),
        CalendarEvent("Standup", datetime(2026, 7, 7, 9, 30), datetime(2026, 7, 7, 10, 0), "Work"),
    ]
    monkeypatch.setattr(calendar_source, "fetch_events_range", lambda start, days=30: events)
    result = run_action(_ctx(env), {"action": "list_events", "calendar": "University"})
    assert "found 1 events" in result
    assert "GN5008 lecture" in result
    assert "Standup" not in result


def test_list_events_reports_zero_found(env, monkeypatch):
    from agentic_os import calendar_source

    monkeypatch.setattr(calendar_source, "fetch_events_range", lambda start, days=30: [])
    result = run_action(_ctx(env), {"action": "list_events", "calendar": "University"})
    assert "found 0 events" in result
    assert "University" in result


def test_delete_events_propose_covers_multiple_with_one_description(env, monkeypatch):
    def fake_find_event(title, on_date, start_time=None):
        return calendar_write.MatchResult(
            [(title, datetime(2026, 7, 7, 9, 0), f"'{title}' 2026-07-07 09:00", None)]
        )

    monkeypatch.setattr(calendar_write, "find_event", fake_find_event)
    cmd = {
        "action": "delete_events",
        "events": [
            {"title": "GN5008", "date": "2026-07-07"},
            {"title": "GN5009", "date": "2026-07-07"},
        ],
    }
    description = ACTIONS["delete_events"].propose(_ctx(env), cmd)
    assert description.startswith("Cancel 2 events")
    assert "GN5008" in description and "GN5009" in description


def test_delete_events_propose_missing_events_raises(env):
    with pytest.raises(ValueError, match="delete_events needs"):
        ACTIONS["delete_events"].propose(_ctx(env), {"events": []})


def test_delete_events_executes_each_and_reports_verified_count(env, monkeypatch):
    deleted = []
    monkeypatch.setattr(
        calendar_write, "delete_event",
        lambda title, on_date, start_time=None: deleted.append(title) or f"deleted '{title}'",
    )
    monkeypatch.setattr(
        calendar_write, "find_event",
        lambda title, on_date, start_time=None: calendar_write.MatchResult([]),
    )
    cmd = {
        "action": "delete_events",
        "events": [
            {"title": "GN5008", "date": "2026-07-07"},
            {"title": "GN5009", "date": "2026-07-07"},
        ],
    }
    result = run_action(_ctx(env), cmd)
    assert deleted == ["GN5008", "GN5009"]
    assert result == "gone — 2 events, re-checked, it's clean"


def test_delete_events_reports_when_recheck_finds_leftovers(env, monkeypatch):
    monkeypatch.setattr(calendar_write, "delete_event", lambda *a, **k: "deleted")
    monkeypatch.setattr(
        calendar_write, "find_event",
        lambda title, on_date, start_time=None: calendar_write.MatchResult(
            [(title, datetime(2026, 7, 7, 9, 0), f"'{title}' still there", None)]
        ),
    )
    cmd = {"action": "delete_events", "events": [{"title": "GN5008", "date": "2026-07-07"}]}
    result = run_action(_ctx(env), cmd)
    assert "still there" in result or "GN5008" in result
    assert "deleted 1 events, but re-checked" in result


def test_save_directive_action_persists_to_directives_md(env):
    from agentic_os.directives import read_directives

    result = run_action(
        _ctx(env), {"action": "save_directive", "text": "always separate work from personal"}
    )
    assert "saved durably" in result
    assert "always separate work from personal" in read_directives(env)[0]


def test_capability_names_matches_registry():
    from agentic_os.actions import capability_names

    names = capability_names()
    assert names == sorted(ACTIONS)
    assert "list_events" in names
    assert "delete_events" in names
    assert "save_directive" in names
    assert "resume_project" in names
    assert "append_project_note" in names
    assert "log_project" in names


# --- project verbs (resume_project / append_project_note / log_project) ----


def _write_project(brain: Path, stem: str, body: str) -> None:
    projects = brain / "projects"
    projects.mkdir(exist_ok=True)
    (projects / f"{stem}.md").write_text(body)


def test_resume_project_registered_as_immediate():
    assert ACTIONS["resume_project"].execute == "immediate"
    assert ACTIONS["resume_project"].propose is None


def test_resume_project_opens_iterm_and_reports_next_actions(env, monkeypatch):
    from agentic_os import iterm

    _write_project(
        env, "agentic-os",
        "# 🚀 Agentic OS\n\n**Path:** ~/agentic-os\n\n## Next 3 actions\n1. Ship the panel port\n",
    )
    calls = []
    monkeypatch.setattr(iterm, "open_dir", lambda path: calls.append(path) or f"Opened iTerm at {path}.")
    result = run_action(_ctx(env), {"action": "resume_project", "project": "agentic-os"})
    assert calls == ["~/agentic-os"]
    assert "resumed 🚀 Agentic OS" in result
    assert "Opened iTerm at ~/agentic-os." in result
    assert "Ship the panel port" in result


def test_resume_project_without_path_line_skips_iterm(env, monkeypatch):
    from agentic_os import iterm

    _write_project(env, "deck", "# Deck\n\n## Next 3 actions\n1. Finish slides\n")
    monkeypatch.setattr(iterm, "open_dir", lambda path: pytest.fail("should not be called"))
    result = run_action(_ctx(env), {"action": "resume_project", "project": "deck"})
    assert "no Path:" in result
    assert "Finish slides" in result


def test_resume_project_no_next_actions_says_so(env, monkeypatch):
    from agentic_os import iterm

    _write_project(env, "deck", "# Deck\n\n**Path:** ~/deck\n")
    monkeypatch.setattr(iterm, "open_dir", lambda path: "Opened iTerm.")
    result = run_action(_ctx(env), {"action": "resume_project", "project": "deck"})
    assert "no next actions listed" in result


def test_resume_project_unknown_project_raises(env):
    with pytest.raises(ValueError):
        run_action(_ctx(env), {"action": "resume_project", "project": "nope"})


def test_append_project_note_registered_as_immediate():
    assert ACTIONS["append_project_note"].execute == "immediate"
    assert ACTIONS["append_project_note"].propose is None


def test_append_project_note_action_writes_to_project_file(env):
    _write_project(env, "vyoma", "# Vyoma\n\n## Next 3 actions\n1. Revive it\n")
    result = run_action(
        _ctx(env), {"action": "append_project_note", "project": "vyoma", "text": "check domain renewal"}
    )
    assert "noted on vyoma" in result
    assert "check domain renewal" in result
    text = (env / "projects" / "vyoma.md").read_text()
    assert "## Notes" in text
    assert "check domain renewal" in text


def test_log_project_registered_as_immediate():
    assert ACTIONS["log_project"].execute == "immediate"
    assert ACTIONS["log_project"].propose is None


def test_log_project_action_prepends_dated_update(env):
    _write_project(env, "agentic-os", "# 🚀 Agentic OS\n\n**Path:** ~/agentic-os\n\nold body\n")
    result = run_action(
        _ctx(env), {"action": "log_project", "project": "agentic-os", "text": "shipped panel port"}
    )
    assert "logged on agentic-os" in result
    text = (env / "projects" / "agentic-os.md").read_text()
    assert f"**Update {TODAY.isoformat()}: shipped panel port**" in text
    assert text.index("**Update") < text.index("old body")


# --- dispatch actions (propose_dispatch / answer_dispatch / dispatch_status) ----

def test_propose_dispatch_registered_as_confirm():
    assert ACTIONS["propose_dispatch"].execute == "confirm"
    assert ACTIONS["propose_dispatch"].propose is not None


def test_propose_dispatch_describes_task_without_starting_it(env, monkeypatch):
    from agentic_os import dispatch

    calls = []
    monkeypatch.setattr(dispatch, "start_dispatch", lambda *a, **k: calls.append(1))
    description = ACTIONS["propose_dispatch"].propose(
        _ctx(env), {"project": "FinTrack", "task": "fix the SMS parser"}
    )
    assert "FinTrack" in description
    assert "fix the SMS parser" in description
    assert calls == []


def test_dispatch_status_reports_active_dispatch(env, monkeypatch):
    from agentic_os import dispatch

    record = dispatch.DispatchRecord(
        "d1", "FinTrack", "fix it", "sesn_1", "/tmp/wt", "paused_needs_input",
        "2026-08-23T00:00:00", "Should I rename the class?", "sevt_1",
    )
    monkeypatch.setattr(dispatch, "active_dispatch", lambda: record)
    result = run_action(_ctx(env), {"action": "dispatch_status"})
    assert "FinTrack" in result
    assert "Should I rename the class?" in result
    # cancel_dispatch(dispatch_id) is otherwise unreachable: nothing else
    # surfaces the id back into the conversation once it scrolls out of context.
    assert "d1" in result


def test_dispatch_status_reports_nothing_active(env, monkeypatch):
    from agentic_os import dispatch

    monkeypatch.setattr(dispatch, "active_dispatch", lambda: None)
    result = run_action(_ctx(env), {"action": "dispatch_status"})
    assert "no active dispatch" in result.lower()


def test_cancel_dispatch_registered_as_immediate():
    assert ACTIONS["cancel_dispatch"].execute == "immediate"


def test_cancel_dispatch_action_calls_dispatch_module(env, monkeypatch):
    from agentic_os import dispatch

    record = dispatch.DispatchRecord(
        "d1", "FinTrack", "fix it", "sesn_1", "/tmp/wt", "cancelled",
        "2026-08-23T00:00:00", None, None,
    )
    calls = []
    monkeypatch.setattr(
        dispatch, "cancel_dispatch", lambda dispatch_id: calls.append(dispatch_id) or record
    )
    result = run_action(_ctx(env), {"action": "cancel_dispatch", "dispatch_id": "d1"})
    assert calls == ["d1"]
    assert "cancelled dispatch d1" in result


def test_start_dispatch_resolves_project_name_via_read_project_path(env, monkeypatch):
    """Verify _start_dispatch_action uses read_project_path (not Path.expanduser)
    to resolve project names, matching the pattern used by _resume_project."""
    from agentic_os import dispatch

    calls = []

    def mock_read_project_path(brain_root, project_name):
        calls.append(("read_project_path", brain_root, project_name))
        return "~/opencode-projects/FinTrack"

    def mock_start_dispatch(client, project_path, task):
        calls.append(("start_dispatch", str(project_path), task))
        return dispatch.DispatchRecord(
            "d1", "FinTrack", task, "sesn_1", project_path, "running",
            "2026-08-23T00:00:00", None, "sevt_1",
        )

    monkeypatch.setattr("agentic_os.actions.read_project_path", mock_read_project_path)
    monkeypatch.setattr(dispatch, "start_dispatch", mock_start_dispatch)

    result = ACTIONS["propose_dispatch"].handler(_ctx(env), {"project": "FinTrack", "task": "fix parser"})
    assert "dispatch d1" in result
    assert ("read_project_path", env, "FinTrack") in calls
    # The resolved path should be passed to start_dispatch, not the bare project name
    assert any("start_dispatch" in str(c) and "FinTrack" not in str(c).split("start_dispatch")[1].split(")")[0] for c in calls)


def test_start_dispatch_raises_on_project_with_no_path_line(env, monkeypatch):
    """Verify _start_dispatch_action raises ValueError if project has no Path: line."""
    from agentic_os import dispatch

    def mock_read_project_path(brain_root, project_name):
        return None

    monkeypatch.setattr("agentic_os.actions.read_project_path", mock_read_project_path)

    with pytest.raises(ValueError, match="has no Path: line"):
        ACTIONS["propose_dispatch"].handler(_ctx(env), {"project": "NoPath", "task": "fix it"})
