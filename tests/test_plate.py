from datetime import date, datetime

from agentic_os.brain import BrainStore
from agentic_os.calendar_types import CalendarEvent
from agentic_os.plate import build_plate, render_plate
from agentic_os.task_model import Task

TODAY = date(2026, 7, 4)


def _store(tmp_path):
    return BrainStore(tmp_path)


def test_build_plate_splits_overdue_and_due_today(tmp_path):
    store = _store(tmp_path)
    store.add(Task(text="renew license", due=date(2026, 7, 1)), "personal")
    store.add(Task(text="standup notes", due=TODAY), "work")
    store.add(Task(text="someday task"), "personal")

    plate = build_plate(store, tmp_path, events=[], today=TODAY)

    assert [t.text for _, _, t in plate.overdue] == ["renew license"]
    assert [t.text for _, _, t in plate.due_today] == ["standup notes"]


def test_build_plate_sorts_events_by_start_time(tmp_path):
    store = _store(tmp_path)
    late = CalendarEvent(
        title="Dentist",
        start=datetime(2026, 7, 4, 14, 0),
        end=datetime(2026, 7, 4, 15, 0),
        calendar_name="Personal",
    )
    early = CalendarEvent(
        title="Standup",
        start=datetime(2026, 7, 4, 9, 0),
        end=datetime(2026, 7, 4, 9, 30),
        calendar_name="Work",
    )
    plate = build_plate(store, tmp_path, events=[late, early], today=TODAY)
    assert [e.title for e in plate.events] == ["Standup", "Dentist"]


def test_build_plate_includes_project_actions(tmp_path):
    projects = tmp_path / "projects"
    projects.mkdir()
    (projects / "agentic-os.md").write_text("## Next 3 actions\n1. Merge PR\n")
    store = _store(tmp_path)
    plate = build_plate(store, tmp_path, events=[], today=TODAY)
    assert plate.project_actions == [("agentic-os", ["Merge PR"])]


def test_render_plate_shows_none_for_empty_sections():
    from agentic_os.plate import Plate

    out = render_plate(Plate(overdue=[], due_today=[], events=[], project_actions=[]), TODAY)
    assert "2026-07-04" in out
    assert "(none)" in out


def test_render_plate_shows_populated_sections(tmp_path):
    store = _store(tmp_path)
    store.add(Task(text="renew license", due=date(2026, 7, 1)), "personal")
    event = CalendarEvent(
        title="Standup",
        start=datetime(2026, 7, 4, 9, 0),
        end=datetime(2026, 7, 4, 9, 30),
        calendar_name="Work",
    )
    plate = build_plate(store, tmp_path, events=[event], today=TODAY)
    out = render_plate(plate, TODAY)
    assert "renew license" in out
    assert "09:00" in out
    assert "Standup" in out
    assert "Work" in out
